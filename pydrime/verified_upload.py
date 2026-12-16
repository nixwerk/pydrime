"""High-level uploads verified against the exact returned Drime entry."""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .api import DrimeClient
from .exceptions import (
    DrimeAPIError,
    DrimeFileNotFoundError,
    DrimeInvalidResponseError,
    PostUploadVerificationError,
)
from .hashing import sha256_file
from .integrity import IntegrityService, IntegrityStatus, IntegrityVerification
from .integrity_evidence import (
    IntegrityEvidenceStore,
    IntegrityEvidenceStoreError,
    IntegrityVerificationSource,
)
from .utils import DEFAULT_CHUNK_SIZE, DEFAULT_MULTIPART_THRESHOLD


@dataclass(frozen=True)
class VerifiedUploadResult:
    """Result of an upload followed by exact-entry integrity verification.

    Parameters
    ----------
    entry_id : int
        Exact Drime entry ID returned by the upload operation.
    local_sha256 : str
        Lowercase SHA-256 digest calculated from the local file.
    upload_response : Mapping[str, Any]
        Raw response returned by the upload operation.
    verification : IntegrityVerification
        Semantic result of verifying the exact uploaded entry.
    evidence_persisted : bool or None
        Whether durable exact-entry evidence was recorded.
    evidence_error : str or None
        Generic explanation when durable evidence could not be recorded.
    """

    entry_id: int
    local_sha256: str
    upload_response: Mapping[str, Any]
    verification: IntegrityVerification
    evidence_persisted: bool | None = None
    evidence_error: str | None = None


class VerifiedUploadStatus(str, Enum):
    """Outcome of one file in a verified upload batch."""

    UPLOAD_FAILED = "upload_failed"
    VERIFICATION_UNAVAILABLE = "verification_unavailable"
    MISMATCH = "mismatch"
    VERIFIED = "verified"


@dataclass(frozen=True)
class VerifiedUploadOutcome:
    """Per-file upload and exact-entry integrity result.

    Parameters
    ----------
    relative_path : str
        Remote relative path requested for the upload.
    status : VerifiedUploadStatus
        Explicit outcome for this file.
    entry_id : int or None
        Exact entry ID returned by Drime after a successful upload.
    local_sha256 : str or None
        Local digest calculated for the uploaded file.
    server_sha256 : str or None
        Validated server digest when Drime returned one.
    reason : str or None
        Stable explanation for a non-verified outcome.
    verification_status : str or None
        Integrity outcome reported by the verification operation.
    verification_status : str or None
        Integrity outcome reported by the verification operation.
    evidence_persisted : bool or None
        Whether durable exact-entry evidence was recorded.
    evidence_error : str or None
        Generic explanation when durable evidence could not be recorded.
    error_code : str or None
        Stable error code for upload or verification failures.
    """

    relative_path: str
    status: VerifiedUploadStatus
    entry_id: int | None = None
    local_sha256: str | None = None
    server_sha256: str | None = None
    reason: str | None = None
    verification_status: str | None = None
    evidence_persisted: bool | None = None
    evidence_error: str | None = None
    error_code: str | None = None

    @property
    def upload_succeeded(self) -> bool:
        """Return whether the upload completed, regardless of verification."""
        return self.status is not VerifiedUploadStatus.UPLOAD_FAILED


MAX_VERIFIED_UPLOAD_WORKERS = 8


class VerifiedUploadService:
    """Upload a file without declared hash metadata, then verify its exact entry."""

    def __init__(
        self,
        client: DrimeClient,
        *,
        evidence_store: IntegrityEvidenceStore | None = None,
        account_id: str | None = None,
    ) -> None:
        """Initialize the service with a Drime client and optional evidence store.

        Parameters
        ----------
        client : DrimeClient
            Raw Drime client used for upload and integrity requests.
        evidence_store : IntegrityEvidenceStore or None, optional
            Store used to persist exact-entry verification evidence.
        account_id : str or None, optional
            Authenticated account identifier used to namespace evidence.

        Raises
        ------
        ValueError
            If only one of ``evidence_store`` and ``account_id`` is supplied, or
            if the account identifier is empty.
        """
        if (evidence_store is None) != (account_id is None):
            raise ValueError("evidence_store and account_id must be provided together")
        if account_id is not None and (
            not isinstance(account_id, str) or not account_id.strip()
        ):
            raise ValueError("account_id must be a non-empty authenticated identifier")
        self._client = client
        self._evidence_store = evidence_store
        self._account_id = account_id.strip() if account_id is not None else None

    def upload_file(
        self,
        file_path: Path,
        *,
        relative_path: str | None = None,
        parent_id: int | None = None,
        workspace_id: int = 0,
        use_multipart_threshold: int = DEFAULT_MULTIPART_THRESHOLD,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        progress_callback: Callable[[int, int], None] | None = None,
        last_modified: int | None = None,
        preserve_mtime: bool = True,
    ) -> VerifiedUploadResult:
        """Upload a local file and verify the exact returned Drime entry.

        Parameters
        ----------
        file_path : Path
            Local file to upload.
        relative_path : str or None, optional
            Remote relative path passed to the raw upload method.
        parent_id : int or None, optional
            Parent folder for the upload.
        workspace_id : int, default=0
            Workspace used for both upload and verification.
        use_multipart_threshold : int, default=DEFAULT_MULTIPART_THRESHOLD
            File-size threshold for selecting multipart upload.
        chunk_size : int, default=DEFAULT_CHUNK_SIZE
            Multipart chunk size.
        progress_callback : Callable or None, optional
            Callback for upload progress.
        last_modified : int or None, optional
            Explicit source modification time in epoch milliseconds.
        preserve_mtime : bool, default=True
            Preserve the local modification time when the client supports it.

        Returns
        -------
        VerifiedUploadResult
            Upload response and semantic verification result, including mismatch
            and unverified outcomes.

        Raises
        ------
        DrimeFileNotFoundError
            If the local file does not exist.
        OSError
            If the local file cannot be hashed.
        DrimeInvalidResponseError
            If the upload response does not contain a valid entry ID.
        PostUploadVerificationError
            If verification raises after the upload succeeded. The exception retains
            the entry ID, local digest, upload response, and original cause.
        """
        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))

        local_sha256 = sha256_file(file_path)
        upload_response = self._client.upload_file(
            file_path=file_path,
            parent_id=parent_id,
            relative_path=relative_path,
            workspace_id=workspace_id,
            use_multipart_threshold=use_multipart_threshold,
            chunk_size=chunk_size,
            progress_callback=progress_callback,
            last_modified=last_modified,
            preserve_mtime=preserve_mtime,
            calculate_sha256=False,
        )
        entry_id = _extract_uploaded_entry_id(upload_response)

        try:
            verification = IntegrityService(self._client).verify_entry(
                entry_id, local_sha256
            )
        except Exception as error:
            unavailable = IntegrityVerification(
                entry_id=entry_id,
                expected_sha256=local_sha256,
                server_sha256=None,
                status=IntegrityStatus.UNVERIFIED,
                reason="Integrity verification request failed.",
            )
            evidence_persisted, evidence_error = self._persist_evidence(
                unavailable, workspace_id
            )
            raise PostUploadVerificationError(
                entry_id=entry_id,
                local_sha256=local_sha256,
                upload_response=upload_response,
                cause=error,
                evidence_persisted=evidence_persisted,
                evidence_error=evidence_error,
            ) from error

        evidence_persisted, evidence_error = self._persist_evidence(
            verification, workspace_id
        )
        return VerifiedUploadResult(
            entry_id=entry_id,
            local_sha256=local_sha256,
            upload_response=upload_response,
            verification=verification,
            evidence_persisted=evidence_persisted,
            evidence_error=evidence_error,
        )

    def _persist_evidence(
        self,
        verification: IntegrityVerification,
        workspace_id: int,
    ) -> tuple[bool | None, str | None]:
        """Record evidence against freshly fetched metadata for the exact entry."""
        if self._evidence_store is None or self._account_id is None:
            return None, None
        try:
            remote_entry = self._client.get_file_entry(
                verification.entry_id, workspace_id=workspace_id
            )
            self._evidence_store.record_verification(
                verification,
                account_id=self._account_id,
                workspace_id=workspace_id,
                remote_entry=remote_entry,
                verification_source=IntegrityVerificationSource.VERIFIED_UPLOAD,
            )
        except (
            DrimeAPIError,
            IntegrityEvidenceStoreError,
            OSError,
            TypeError,
            ValueError,
            sqlite3.Error,
        ):
            return False, "Integrity evidence could not be persisted."
        return True, None

    def upload_batch(
        self,
        files: Sequence[tuple[Path, str]],
        *,
        parent_id: int | None = None,
        workspace_id: int = 0,
        max_workers: int = 1,
        start_delay: float = 0.0,
        use_multipart_threshold: int = DEFAULT_MULTIPART_THRESHOLD,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> list[VerifiedUploadOutcome]:
        """Upload and verify a bounded batch, preserving input order.

        Parameters
        ----------
        files : Sequence of (Path, str)
            Local file paths paired with their remote relative paths.
        parent_id : int or None, optional
            Parent folder for all uploads.
        workspace_id : int, default=0
            Workspace used for uploads and integrity checks.
        max_workers : int, default=1
            Concurrent upload limit, from 1 through
            ``MAX_VERIFIED_UPLOAD_WORKERS``.
        start_delay : float, default=0.0
            Minimum delay between submitting uploads, in seconds.
        use_multipart_threshold : int, default=DEFAULT_MULTIPART_THRESHOLD
            File-size threshold for selecting multipart upload.
        chunk_size : int, default=DEFAULT_CHUNK_SIZE
            Multipart chunk size.

        Returns
        -------
        list of VerifiedUploadOutcome
            One result per input file, in the same order as ``files``.

        Raises
        ------
        ValueError
            If the concurrency limit, delay, or file requests are invalid.
        """
        if (
            type(max_workers) is not int
            or not 1 <= max_workers <= MAX_VERIFIED_UPLOAD_WORKERS
        ):
            raise ValueError(
                f"max_workers must be between 1 and {MAX_VERIFIED_UPLOAD_WORKERS}"
            )
        if (
            isinstance(start_delay, bool)
            or not isinstance(start_delay, (int, float))
            or not math.isfinite(start_delay)
            or start_delay < 0
        ):
            raise ValueError("start_delay must be a finite non-negative number")

        requests = tuple(files)
        for file_path, relative_path in requests:
            if not isinstance(file_path, Path):
                raise TypeError("Each batch file path must be a pathlib.Path")
            if not isinstance(relative_path, str):
                raise TypeError("Each batch file must have a string remote path")
            if not relative_path.strip():
                raise ValueError("Each batch file must have a remote relative path")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = []
            for index, (file_path, relative_path) in enumerate(requests):
                futures.append(
                    executor.submit(
                        self._upload_batch_file,
                        file_path,
                        relative_path,
                        parent_id,
                        workspace_id,
                        use_multipart_threshold,
                        chunk_size,
                    )
                )
                if start_delay and index + 1 < len(requests):
                    time.sleep(start_delay)
            return [future.result() for future in futures]

    def _upload_batch_file(
        self,
        file_path: Path,
        relative_path: str,
        parent_id: int | None,
        workspace_id: int,
        use_multipart_threshold: int,
        chunk_size: int,
    ) -> VerifiedUploadOutcome:
        """Run one upload and convert expected failures to safe outcomes."""
        try:
            result = self.upload_file(
                file_path,
                relative_path=relative_path,
                parent_id=parent_id,
                workspace_id=workspace_id,
                use_multipart_threshold=use_multipart_threshold,
                chunk_size=chunk_size,
            )
        except PostUploadVerificationError as error:
            return VerifiedUploadOutcome(
                relative_path=relative_path,
                status=VerifiedUploadStatus.VERIFICATION_UNAVAILABLE,
                entry_id=error.entry_id,
                local_sha256=error.local_sha256,
                reason="Integrity verification request failed after upload.",
                verification_status="error",
                evidence_persisted=error.evidence_persisted,
                evidence_error=error.evidence_error,
                error_code=_safe_error_code(error.cause, "verification_error"),
            )
        except (DrimeAPIError, OSError, ValueError) as error:
            return VerifiedUploadOutcome(
                relative_path=relative_path,
                status=VerifiedUploadStatus.UPLOAD_FAILED,
                reason="Upload failed.",
                verification_status="not_attempted",
                error_code=_safe_error_code(error, "upload_error"),
            )

        verification = result.verification
        if verification.status is IntegrityStatus.VERIFIED:
            status = VerifiedUploadStatus.VERIFIED
        elif verification.status is IntegrityStatus.MISMATCH:
            status = VerifiedUploadStatus.MISMATCH
        else:
            status = VerifiedUploadStatus.VERIFICATION_UNAVAILABLE

        return VerifiedUploadOutcome(
            relative_path=relative_path,
            status=status,
            entry_id=result.entry_id,
            local_sha256=result.local_sha256,
            server_sha256=verification.server_sha256,
            reason=verification.reason,
            verification_status=verification.status.value,
            evidence_persisted=result.evidence_persisted,
            evidence_error=result.evidence_error,
        )


def _safe_error_code(error: BaseException, default: str) -> str:
    """Return a stable error code without exposing exception text."""
    code = getattr(error, "code", None)
    return code if isinstance(code, str) else default


def _extract_uploaded_entry_id(response: object) -> int:
    """Extract the exact entry ID from a documented upload response."""
    if not isinstance(response, Mapping):
        raise DrimeInvalidResponseError("Upload response is not an object")

    file_entry = response.get("fileEntry")
    if not isinstance(file_entry, Mapping):
        raise DrimeInvalidResponseError(
            "Upload response does not contain a fileEntry object"
        )

    entry_id = file_entry.get("id")
    if type(entry_id) is not int or entry_id <= 0:
        raise DrimeInvalidResponseError(
            "Upload response fileEntry.id must be a positive integer"
        )
    return entry_id
