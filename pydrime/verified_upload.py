"""High-level uploads verified against the exact returned Drime entry."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .api import DrimeClient
from .exceptions import (
    DrimeFileNotFoundError,
    DrimeInvalidResponseError,
    PostUploadVerificationError,
)
from .hashing import sha256_file
from .integrity import IntegrityService, IntegrityVerification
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
    """

    entry_id: int
    local_sha256: str
    upload_response: Mapping[str, Any]
    verification: IntegrityVerification


class VerifiedUploadService:
    """Upload a file without declared hash metadata, then verify its exact entry."""

    def __init__(self, client: DrimeClient) -> None:
        """Initialize the service with a raw Drime client."""
        self._client = client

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
            raise PostUploadVerificationError(
                entry_id=entry_id,
                local_sha256=local_sha256,
                upload_response=upload_response,
                cause=error,
            ) from error

        return VerifiedUploadResult(
            entry_id=entry_id,
            local_sha256=local_sha256,
            upload_response=upload_response,
            verification=verification,
        )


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
