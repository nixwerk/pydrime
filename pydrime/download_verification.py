"""Download to a temporary path and replace only after verification."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .api import DrimeClient
from .exceptions import (
    DrimeAPIError,
    DrimeInvalidResponseError,
    DrimeNotFoundError,
)
from .hashing import sha256_file
from .integrity_evidence import IntegrityEvidenceStore
from .policy import Action, ExecutionContext


@dataclass(frozen=True)
class VerifiedDownloadRequest:
    """Inputs for downloading one exact entry against trusted integrity evidence.

    Parameters
    ----------
    entry_id : int
        Exact Drime file-entry identifier.
    destination : Path
        Final local file path, replaced only after a matching SHA-256 check.
    workspace_id : int or None, optional
        Requested workspace. A locked profile enforces its configured workspace.
    preserve_failed_artifact : bool, default=True
        Keep and report a partial or mismatched temporary download.
    """

    entry_id: int
    destination: Path
    workspace_id: int | None = None
    preserve_failed_artifact: bool = True

    def __post_init__(self) -> None:
        """Validate the requested entry, destination, and artifact policy."""
        if type(self.entry_id) is not int or self.entry_id <= 0:
            raise ValueError("entry_id must be a positive integer")
        if not isinstance(self.destination, Path) or not self.destination.name:
            raise ValueError("destination must be a file path")
        if self.workspace_id is not None and (
            type(self.workspace_id) is not int or self.workspace_id < 0
        ):
            raise ValueError("workspace_id must be a non-negative integer")
        if type(self.preserve_failed_artifact) is not bool:
            raise TypeError("preserve_failed_artifact must be a boolean")


class VerifiedDownloadStatus(str, Enum):
    """Explicit outcomes for an evidence-checked download."""

    VERIFIED = "verified"
    MISSING_ENTRY = "missing_entry"
    MISSING_EVIDENCE = "missing_evidence"
    STALE_EVIDENCE = "stale_evidence"
    UNVERIFIED = "unverified"
    MISMATCH = "mismatch"
    DOWNLOAD_FAILED = "download_failed"


@dataclass(frozen=True)
class VerifiedDownloadResult:
    """Download status and temporary-artifact disposition.

    Parameters
    ----------
    entry_id : int
        Exact Drime entry ID checked.
    status : VerifiedDownloadStatus
        Final verification and replacement outcome.
    destination : Path
        Requested final destination.
    destination_replaced : bool
        Whether verified bytes atomically replaced the destination.
    temporary_path : Path or None
        Preserved failed artifact, if any.
    expected_sha256 : str or None
        Trusted digest used for comparison.
    actual_sha256 : str or None
        Digest calculated from downloaded bytes.
    error_code : str or None
        Stable failure code with no raw exception details.
    """

    entry_id: int
    status: VerifiedDownloadStatus
    destination: Path
    destination_replaced: bool
    temporary_path: Path | None = None
    expected_sha256: str | None = None
    actual_sha256: str | None = None
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return deterministic result data without credentials or raw exceptions.

        Returns
        -------
        dict of str to Any
            JSON-compatible download status and artifact paths.
        """
        return {
            "entry_id": self.entry_id,
            "status": self.status.value,
            "destination": str(self.destination),
            "destination_replaced": self.destination_replaced,
            "temporary_path": (
                str(self.temporary_path) if self.temporary_path is not None else None
            ),
            "expected_sha256": self.expected_sha256,
            "actual_sha256": self.actual_sha256,
            "error_code": self.error_code,
        }


class VerifiedDownloadWorkflow:
    """Verify downloaded bytes against current exact-entry trusted evidence.

    Parameters
    ----------
    client : DrimeClient
        Authenticated client used for metadata and opaque-ID download requests.
    execution_context : ExecutionContext
        Profile policy and non-secret credential metadata.
    evidence_store : IntegrityEvidenceStore or None, optional
        Exact-entry evidence store. The private default store is used when omitted.

    Notes
    -----
    The provider's opaque download hash is used only as a download identifier. The
    expected SHA-256 comes only from trusted evidence. Downloaded bytes are hashed
    locally, and the destination is atomically replaced only on a verified match.
    """

    def __init__(
        self,
        client: DrimeClient,
        execution_context: ExecutionContext,
        *,
        evidence_store: IntegrityEvidenceStore | None = None,
    ) -> None:
        """Bind the workflow to the client, policy context, and evidence store.

        Parameters
        ----------
        client : DrimeClient
            Authenticated provider client.
        execution_context : ExecutionContext
            Profile policy and credential metadata.
        evidence_store : IntegrityEvidenceStore or None, optional
            Store containing trusted exact-entry verification evidence.
        """
        self._client = client
        self._execution_context = execution_context
        self._evidence_store = (
            IntegrityEvidenceStore() if evidence_store is None else evidence_store
        )

    def run(self, request: VerifiedDownloadRequest) -> VerifiedDownloadResult:
        """Download, verify, and atomically replace one destination on a match.

        Parameters
        ----------
        request : VerifiedDownloadRequest
            Exact entry, destination, workspace, and failed-artifact policy.

        Returns
        -------
        VerifiedDownloadResult
            Explicit outcome. Unverified or mismatched bytes never replace the target.

        Raises
        ------
        DrimePolicyError
            If the profile denies reads or the requested workspace.
        IntegrityEvidenceStoreError
            If the trusted evidence store is corrupt or unavailable.
        TypeError or ValueError
            If ``request`` is not a valid request.
        """
        if not isinstance(request, VerifiedDownloadRequest):
            raise TypeError("request must be a VerifiedDownloadRequest")
        policy = self._execution_context.policy
        policy.require(Action.READ)
        workspace_id = policy.resolve_workspace(request.workspace_id)
        if not request.destination.parent.is_dir():
            return self._result(
                request,
                VerifiedDownloadStatus.DOWNLOAD_FAILED,
                error_code="destination_directory_unavailable",
            )

        try:
            account_id = _authenticated_account_id(self._client.get_logged_user())
        except DrimeAPIError as error:
            return self._result(
                request,
                VerifiedDownloadStatus.UNVERIFIED,
                error_code=_error_code(error),
            )
        try:
            remote_entry = self._client.get_file_entry(
                request.entry_id, workspace_id=workspace_id
            )
        except DrimeNotFoundError:
            return self._result(
                request,
                VerifiedDownloadStatus.MISSING_ENTRY,
                error_code="entry_not_found",
            )
        except DrimeAPIError as error:
            return self._result(
                request,
                VerifiedDownloadStatus.UNVERIFIED,
                error_code=_error_code(error),
            )

        metadata = _remote_file_metadata(remote_entry, request.entry_id, workspace_id)
        if metadata is None:
            return self._result(
                request,
                VerifiedDownloadStatus.UNVERIFIED,
                error_code="invalid_remote_metadata",
            )
        download_id, file_entry = metadata
        root_folder_id = policy.root_folder_id
        try:
            in_scope = _is_within_policy_root(
                self._client, file_entry, workspace_id, root_folder_id
            )
        except DrimeAPIError:
            return self._result(
                request,
                VerifiedDownloadStatus.UNVERIFIED,
                error_code="entry_scope_unavailable",
            )
        if not in_scope:
            return self._result(
                request,
                VerifiedDownloadStatus.UNVERIFIED,
                error_code="entry_outside_policy_root",
            )
        evidence = self._evidence_store.get(account_id, workspace_id, request.entry_id)
        if evidence is None:
            return self._result(
                request,
                VerifiedDownloadStatus.MISSING_EVIDENCE,
                error_code="integrity_evidence_missing",
            )
        if not evidence.matches_remote_entry(
            account_id=account_id,
            workspace_id=workspace_id,
            remote_entry=file_entry,
        ):
            return self._result(
                request,
                VerifiedDownloadStatus.STALE_EVIDENCE,
                error_code="integrity_evidence_stale",
            )

        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{request.destination.name}.pydrime-",
                suffix=".part",
                dir=request.destination.parent,
            )
            os.close(descriptor)
        except OSError:
            return self._result(
                request,
                VerifiedDownloadStatus.DOWNLOAD_FAILED,
                error_code="temporary_file_unavailable",
            )
        temporary_path = Path(temporary_name)

        try:
            self._client.download_file(
                download_id,
                temporary_path,
                workspace_id=workspace_id,
            )
            actual_sha256 = sha256_file(temporary_path)
        except DrimeAPIError as error:
            return self._failed_download(
                request,
                temporary_path,
                error_code=_error_code(error),
                expected_sha256=evidence.expected_sha256,
            )
        except OSError:
            return self._failed_download(
                request,
                temporary_path,
                error_code="local_io_error",
                expected_sha256=evidence.expected_sha256,
            )

        if actual_sha256 != evidence.expected_sha256:
            return self._failed_download(
                request,
                temporary_path,
                status=VerifiedDownloadStatus.MISMATCH,
                error_code="digest_mismatch",
                expected_sha256=evidence.expected_sha256,
                actual_sha256=actual_sha256,
            )

        try:
            os.replace(temporary_path, request.destination)
        except OSError:
            return self._failed_download(
                request,
                temporary_path,
                error_code="destination_replace_failed",
                expected_sha256=evidence.expected_sha256,
                actual_sha256=actual_sha256,
            )
        return VerifiedDownloadResult(
            entry_id=request.entry_id,
            status=VerifiedDownloadStatus.VERIFIED,
            destination=request.destination,
            destination_replaced=True,
            expected_sha256=evidence.expected_sha256,
            actual_sha256=actual_sha256,
        )

    def _failed_download(
        self,
        request: VerifiedDownloadRequest,
        temporary_path: Path,
        *,
        status: VerifiedDownloadStatus = VerifiedDownloadStatus.DOWNLOAD_FAILED,
        error_code: str,
        expected_sha256: str | None,
        actual_sha256: str | None = None,
    ) -> VerifiedDownloadResult:
        retained_path = temporary_path if request.preserve_failed_artifact else None
        if not request.preserve_failed_artifact:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                retained_path = temporary_path
                error_code = "temporary_file_cleanup_failed"
        return self._result(
            request,
            status,
            temporary_path=retained_path,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            error_code=error_code,
        )

    @staticmethod
    def _result(
        request: VerifiedDownloadRequest,
        status: VerifiedDownloadStatus,
        *,
        temporary_path: Path | None = None,
        expected_sha256: str | None = None,
        actual_sha256: str | None = None,
        error_code: str | None = None,
    ) -> VerifiedDownloadResult:
        return VerifiedDownloadResult(
            entry_id=request.entry_id,
            status=status,
            destination=request.destination,
            destination_replaced=False,
            temporary_path=temporary_path,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            error_code=error_code,
        )


def _authenticated_account_id(response: object) -> str:
    if not isinstance(response, Mapping):
        raise DrimeInvalidResponseError(
            "Authenticated user response is missing a valid account ID."
        )
    user = response.get("user")
    account_id = user.get("id") if isinstance(user, Mapping) else None
    if type(account_id) is not int or account_id <= 0:
        raise DrimeInvalidResponseError(
            "Authenticated user response is missing a valid account ID."
        )
    return str(account_id)


def _is_within_policy_root(
    client: DrimeClient,
    file_entry: Mapping[str, Any],
    workspace_id: int,
    root_folder_id: int | None,
) -> bool:
    if root_folder_id is None:
        return True
    current_id = file_entry.get("id")
    parent_id = file_entry.get("parent_id", file_entry.get("parentId"))
    seen_ids = {current_id}
    for _ in range(64):
        if type(parent_id) is int and parent_id == root_folder_id:
            return True
        if type(parent_id) is not int or parent_id <= 0 or parent_id in seen_ids:
            return False
        response = client.get_file_entry(parent_id, workspace_id=workspace_id)
        if not isinstance(response, Mapping):
            return False
        parent = response.get("fileEntry", response)
        if not isinstance(parent, Mapping):
            return False
        remote_id = parent.get("id")
        remote_workspace = parent.get("workspace_id", parent.get("workspaceId"))
        if (
            type(remote_id) is not int
            or remote_id != parent_id
            or (
                remote_workspace is not None
                and (
                    type(remote_workspace) is not int
                    or remote_workspace != workspace_id
                )
            )
            or parent.get("type", parent.get("kind")) != "folder"
        ):
            return False
        seen_ids.add(remote_id)
        parent_id = parent.get("parent_id", parent.get("parentId"))
    return False


def _remote_file_metadata(
    response: object, entry_id: int, workspace_id: int
) -> tuple[str, Mapping[str, Any]] | None:
    if not isinstance(response, Mapping):
        return None
    file_entry = response.get("fileEntry", response)
    if not isinstance(file_entry, Mapping):
        return None
    remote_id = file_entry.get("id")
    remote_workspace = file_entry.get("workspace_id", file_entry.get("workspaceId"))
    download_id = file_entry.get("hash")
    entry_type = file_entry.get("type", file_entry.get("kind"))
    if (
        type(remote_id) is not int
        or remote_id != entry_id
        or (
            remote_workspace is not None
            and (type(remote_workspace) is not int or remote_workspace != workspace_id)
        )
        or entry_type == "folder"
        or not isinstance(download_id, str)
        or not download_id
    ):
        return None
    return download_id, file_entry


def _error_code(error: DrimeAPIError) -> str:
    code = getattr(error, "code", None)
    if not isinstance(code, str) or not code or code == "api_error":
        return "download_error"
    return code
