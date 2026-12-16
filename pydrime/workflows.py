"""Typed, policy-enforced Python workflows built from shared Drime services."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .api import DrimeClient
from .exceptions import (
    DrimeAmbiguousMutationError,
    DrimeAPIError,
    DrimeInvalidResponseError,
    DrimeNotFoundError,
    DrimePolicyError,
)
from .index_store import IndexStore, IndexStoreError, InventoryEntry
from .integrity import IntegrityService, IntegrityStatus
from .integrity_evidence import (
    IntegrityEvidenceStore,
)
from .policy import Action, ExecutionContext
from .sharing import Permission
from .verified_upload import (
    VerifiedUploadOutcome,
    VerifiedUploadService,
    VerifiedUploadStatus,
)


@dataclass(frozen=True)
class UploadVerifyShareRequest:
    """Inputs for uploading one file, verifying it, and sharing its exact entry.

    Parameters
    ----------
    file_path : Path
        Local file to upload.
    relative_path : str
        Relative remote path assigned to the uploaded file.
    emails : tuple of str
        Non-empty recipient email addresses.
    permissions : tuple of Permission, default=("view",)
        Sharing permissions to grant each recipient.
    workspace_id : int or None, optional
        Requested workspace. A locked profile enforces its configured workspace.
    parent_id : int or None, optional
        Requested upload parent. A configured root scope only permits that root.
    """

    file_path: Path
    relative_path: str
    emails: tuple[str, ...]
    permissions: tuple[Permission, ...] = ("view",)
    workspace_id: int | None = None
    parent_id: int | None = None

    def __post_init__(self) -> None:
        """Validate request fields before any policy or network operation."""
        if not isinstance(self.file_path, Path):
            raise TypeError("file_path must be a pathlib.Path")
        if not isinstance(self.relative_path, str) or not self.relative_path.strip():
            raise ValueError("relative_path must be a non-empty string")
        if (
            not isinstance(self.emails, tuple)
            or not self.emails
            or any(
                not isinstance(email, str)
                or not email.strip()
                or email != email.strip()
                for email in self.emails
            )
        ):
            raise ValueError("emails must be a non-empty tuple of trimmed addresses")
        allowed_permissions = {"view", "edit", "download"}
        if (
            not isinstance(self.permissions, tuple)
            or not self.permissions
            or any(
                not isinstance(permission, str) or permission not in allowed_permissions
                for permission in self.permissions
            )
            or len(set(self.permissions)) != len(self.permissions)
        ):
            raise ValueError(
                "permissions must be distinct supported sharing permissions"
            )
        if self.workspace_id is not None and (
            type(self.workspace_id) is not int or self.workspace_id < 0
        ):
            raise ValueError("workspace_id must be a non-negative integer")
        if self.parent_id is not None and (
            type(self.parent_id) is not int or self.parent_id < 0
        ):
            raise ValueError("parent_id must be a non-negative integer")


class UploadVerifyShareStatus(str, Enum):
    """Explicit outcomes for each phase of the upload-and-share workflow."""

    SHARED = "shared"
    UPLOAD_FAILED = "upload_failed"
    VERIFICATION_FAILED = "verification_failed"
    SHARE_FAILED = "share_failed"
    SHARE_OUTCOME_UNKNOWN = "share_outcome_unknown"


@dataclass(frozen=True)
class UploadVerifyShareResult:
    """Workflow status and exact-entry upload result.

    Parameters
    ----------
    status : UploadVerifyShareStatus
        Final workflow status.
    upload : VerifiedUploadOutcome
        Upload and exact-entry verification result.
    share_response : Mapping or None
        Provider response when sharing succeeded.
    error_code : str or None
        Stable error code for a failed or ambiguous sharing result.
    """

    status: UploadVerifyShareStatus
    upload: VerifiedUploadOutcome
    share_response: Mapping[str, Any] | None = None
    error_code: str | None = None


class UploadVerifyShareWorkflow:
    """Upload, verify, then share using the exact returned Drime entry ID.

    Parameters
    ----------
    client : DrimeClient
        Authenticated client used for the share request.
    execution_context : ExecutionContext
        Profile policy and non-secret credential metadata.

    Notes
    -----
    The workflow requires read, write, and share policy actions before upload.
    It shares only when exact-entry integrity verification succeeds. A share
    failure leaves the verified upload in place and is returned as a partial
    result. An ambiguous share mutation is distinguished from a confirmed failure.
    """

    def __init__(
        self,
        client: DrimeClient,
        execution_context: ExecutionContext,
    ) -> None:
        """Bind the workflow to the selected client and profile policy."""
        self._client = client
        self._execution_context = execution_context
        self._verified_upload_service = VerifiedUploadService(client)

    def run(self, request: UploadVerifyShareRequest) -> UploadVerifyShareResult:
        """Execute upload, exact-entry verification, then recipient sharing.

        Parameters
        ----------
        request : UploadVerifyShareRequest
            Validated file, workspace, target, and recipient selection.

        Returns
        -------
        UploadVerifyShareResult
            Final status and explicit upload/verification/share phase results.

        Raises
        ------
        DrimePolicyError
            If the profile denies an action, workspace, or upload parent.
        TypeError or ValueError
            If ``request`` is not a valid workflow request.
        """
        if not isinstance(request, UploadVerifyShareRequest):
            raise TypeError("request must be an UploadVerifyShareRequest")

        policy = self._execution_context.policy
        policy.require(Action.READ)
        policy.require(Action.WRITE)
        policy.require(Action.SHARE)
        workspace_id = policy.resolve_workspace(request.workspace_id)
        parent_id = self._resolve_parent_id(request.parent_id)

        upload = self._verified_upload_service.upload_batch(
            [(request.file_path, request.relative_path)],
            parent_id=parent_id,
            workspace_id=workspace_id,
        )[0]
        if upload.status is VerifiedUploadStatus.UPLOAD_FAILED:
            return UploadVerifyShareResult(
                UploadVerifyShareStatus.UPLOAD_FAILED,
                upload,
                error_code=upload.error_code,
            )
        if (
            upload.status is not VerifiedUploadStatus.VERIFIED
            or upload.entry_id is None
        ):
            return UploadVerifyShareResult(
                UploadVerifyShareStatus.VERIFICATION_FAILED,
                upload,
                error_code=upload.error_code,
            )

        policy.require(Action.SHARE)
        try:
            response = self._client.share_entry(
                upload.entry_id,
                list(request.emails),
                list(request.permissions),
            )
        except DrimeAmbiguousMutationError:
            return UploadVerifyShareResult(
                UploadVerifyShareStatus.SHARE_OUTCOME_UNKNOWN,
                upload,
                error_code=DrimeAmbiguousMutationError.code,
            )
        except DrimeAPIError as error:
            return UploadVerifyShareResult(
                UploadVerifyShareStatus.SHARE_FAILED,
                upload,
                error_code=_error_code(error),
            )

        if not isinstance(response, Mapping):
            return UploadVerifyShareResult(
                UploadVerifyShareStatus.SHARE_FAILED,
                upload,
                error_code="invalid_share_response",
            )
        return UploadVerifyShareResult(
            UploadVerifyShareStatus.SHARED,
            upload,
            share_response=response,
        )

    def _resolve_parent_id(self, requested_parent_id: int | None) -> int | None:
        policy = self._execution_context.policy
        root_folder_id = policy.root_folder_id
        if root_folder_id is not None:
            if (
                requested_parent_id is not None
                and requested_parent_id != root_folder_id
            ):
                raise DrimePolicyError(
                    "The selected upload parent is outside the configured root scope."
                )
            return root_folder_id
        if requested_parent_id is not None:
            return requested_parent_id
        return policy.cwd_folder_id


def _error_code(error: DrimeAPIError) -> str:
    code = getattr(error, "code", None)
    return code if isinstance(code, str) and code else "share_error"


MAX_BACKUP_AUDIT_SAMPLES = 100


@dataclass(frozen=True)
class BackupAuditRequest:
    """Select exact Drime entries for a bounded backup integrity audit.

    Parameters
    ----------
    sample_entry_ids : tuple of int
        Unique positive entry IDs to inspect.
    workspace_id : int or None, optional
        Requested workspace. A locked profile enforces its configured workspace.
    """

    sample_entry_ids: tuple[int, ...]
    workspace_id: int | None = None

    def __post_init__(self) -> None:
        """Validate the bounded sample before any API operation."""
        if (
            not isinstance(self.sample_entry_ids, tuple)
            or not self.sample_entry_ids
            or len(self.sample_entry_ids) > MAX_BACKUP_AUDIT_SAMPLES
            or any(
                type(entry_id) is not int or entry_id <= 0
                for entry_id in self.sample_entry_ids
            )
            or len(set(self.sample_entry_ids)) != len(self.sample_entry_ids)
        ):
            raise ValueError(
                "sample_entry_ids must contain up to 100 unique positive integers"
            )
        if self.workspace_id is not None and (
            type(self.workspace_id) is not int or self.workspace_id < 0
        ):
            raise ValueError("workspace_id must be a non-negative integer")


class BackupAuditStatus(str, Enum):
    """Per-entry outcomes in a backup integrity audit report."""

    MISSING = "missing"
    UNVERIFIED = "unverified"
    MISMATCH = "mismatch"
    VERIFIED = "verified"


@dataclass(frozen=True)
class BackupAuditItem:
    """One selected entry and its current audit result.

    Parameters
    ----------
    entry_id : int
        Exact Drime entry ID inspected.
    status : BackupAuditStatus
        Classified audit outcome.
    path : str or None
        Cached relative path, when present in the inventory.
    in_inventory : bool
        Whether the latest complete local generation contained the entry.
    integrity_status : str or None
        Semantic integrity result when verification ran.
    reason : str or None
        Stable reason for missing or unverified outcomes.
    """

    entry_id: int
    status: BackupAuditStatus
    path: str | None
    in_inventory: bool
    integrity_status: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a deterministic, secret-free item mapping."""
        return {
            "entry_id": self.entry_id,
            "status": self.status.value,
            "path": self.path,
            "in_inventory": self.in_inventory,
            "integrity_status": self.integrity_status,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class BackupAuditReport:
    """Inventory generation metadata and outcomes for selected audit samples.

    Parameters
    ----------
    account_id : str
        Authenticated account namespace identifier.
    workspace_id : int
        Audited workspace.
    root_folder_id : int or None
        Selected profile root scope.
    inventory_scan_id : int or None
        Latest complete local generation used by the report.
    inventory_completed_at : str or None
        Completion timestamp for that generation.
    inventory_available : bool
        Whether a complete generation was available.
    inventory_entry_count : int
        Number of entries in the selected inventory namespace.
    items : tuple of BackupAuditItem
        One result for each requested sample, in request order.
    """

    account_id: str
    workspace_id: int
    root_folder_id: int | None
    inventory_scan_id: int | None
    inventory_completed_at: str | None
    inventory_available: bool
    inventory_entry_count: int
    items: tuple[BackupAuditItem, ...]

    @property
    def counts(self) -> dict[str, int]:
        """Return per-status counts in stable enum order.

        Returns
        -------
        dict of str to int
            Counts for missing, unverified, mismatch, and verified entries.
        """
        return {
            status.value: sum(item.status is status for item in self.items)
            for status in BackupAuditStatus
        }

    def to_dict(self) -> dict[str, Any]:
        """Return the report as deterministic, secret-free data.

        Returns
        -------
        dict of str to Any
            JSON-compatible report data.
        """
        return {
            "account_id": self.account_id,
            "workspace_id": self.workspace_id,
            "root_folder_id": self.root_folder_id,
            "inventory_scan_id": self.inventory_scan_id,
            "inventory_completed_at": self.inventory_completed_at,
            "inventory_available": self.inventory_available,
            "inventory_entry_count": self.inventory_entry_count,
            "sample_count": len(self.items),
            "counts": self.counts,
            "items": [item.to_dict() for item in self.items],
        }


class BackupAuditWorkflow:
    """Audit selected entries using local inventory and trusted evidence.

    The inventory is a browsing cache, not provider authority. Each selected entry
    is checked against live metadata. Integrity verification runs only when exact,
    current evidence supplies a trusted expected SHA-256 digest.

    Parameters
    ----------
    client : DrimeClient
        Authenticated client used for account lookup, metadata, and verification.
    execution_context : ExecutionContext
        Profile policy and non-secret credential metadata.
    index_store : IndexStore or None, optional
        Local inventory database. The private default store is used when omitted.
    evidence_store : IntegrityEvidenceStore or None, optional
        Trusted exact-entry evidence database. Its private default store is used
        when omitted.
    """

    def __init__(
        self,
        client: DrimeClient,
        execution_context: ExecutionContext,
        *,
        index_store: IndexStore | None = None,
        evidence_store: IntegrityEvidenceStore | None = None,
    ) -> None:
        """Bind shared local stores and the selected client and policy context."""
        self._client = client
        self._execution_context = execution_context
        self._index_store = IndexStore() if index_store is None else index_store
        self._evidence_store = (
            IntegrityEvidenceStore() if evidence_store is None else evidence_store
        )

    def run(self, request: BackupAuditRequest) -> BackupAuditReport:
        """Inventory the selected namespace and verify requested exact entries.

        Parameters
        ----------
        request : BackupAuditRequest
            Bounded set of exact entry IDs and optional workspace.

        Returns
        -------
        BackupAuditReport
            Inventory metadata and per-entry missing, unverified, mismatch, or
            verified outcomes.

        Raises
        ------
        DrimePolicyError
            If the profile denies reads or the requested workspace.
        DrimeInvalidResponseError
            If the authenticated account identity cannot be resolved.
        IndexStoreError or IntegrityEvidenceStoreError
            If either local database is corrupt or unavailable.
        """
        if not isinstance(request, BackupAuditRequest):
            raise TypeError("request must be a BackupAuditRequest")
        policy = self._execution_context.policy
        policy.require(Action.READ)
        workspace_id = policy.resolve_workspace(request.workspace_id)
        root_folder_id = policy.root_folder_id
        account_id = _authenticated_account_id(self._client.get_logged_user())
        latest = self._index_store.get_latest_complete_scan(
            account_id, workspace_id, root_folder_id
        )
        inventory = (
            self._index_store.get_entries(account_id, workspace_id, root_folder_id)
            if latest is not None
            else []
        )
        entries_by_id = {entry.entry_id: entry for entry in inventory}
        items = tuple(
            self._audit_entry(
                account_id,
                workspace_id,
                entry_id,
                entries_by_id.get(entry_id),
            )
            for entry_id in request.sample_entry_ids
        )
        return BackupAuditReport(
            account_id=account_id,
            workspace_id=workspace_id,
            root_folder_id=root_folder_id,
            inventory_scan_id=latest.id if latest is not None else None,
            inventory_completed_at=(
                latest.completed_at if latest is not None else None
            ),
            inventory_available=latest is not None,
            inventory_entry_count=len(inventory),
            items=items,
        )

    def _audit_entry(
        self,
        account_id: str,
        workspace_id: int,
        entry_id: int,
        inventory_entry: InventoryEntry | None,
    ) -> BackupAuditItem:
        try:
            remote_entry = self._client.get_file_entry(
                entry_id, workspace_id=workspace_id
            )
        except DrimeNotFoundError:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.MISSING,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                reason="entry_not_found",
            )
        except DrimeAPIError:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.UNVERIFIED,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                reason="remote_metadata_unavailable",
            )

        evidence = self._evidence_store.get_trusted(
            account_id, workspace_id, entry_id, remote_entry
        )
        if evidence is None:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.UNVERIFIED,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                reason="trusted_evidence_unavailable_or_stale",
            )

        try:
            verification = IntegrityService(self._client).verify_entry(
                entry_id, evidence.expected_sha256
            )
        except DrimeAPIError:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.UNVERIFIED,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                reason="integrity_verification_unavailable",
            )
        if verification.status is IntegrityStatus.VERIFIED:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.VERIFIED,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                integrity_status=verification.status.value,
            )
        if verification.status is IntegrityStatus.MISMATCH:
            return BackupAuditItem(
                entry_id,
                BackupAuditStatus.MISMATCH,
                inventory_entry.path if inventory_entry is not None else None,
                inventory_entry is not None,
                integrity_status=verification.status.value,
                reason="digest_mismatch",
            )
        return BackupAuditItem(
            entry_id,
            BackupAuditStatus.UNVERIFIED,
            inventory_entry.path if inventory_entry is not None else None,
            inventory_entry is not None,
            integrity_status=verification.status.value,
            reason="integrity_result_unverified",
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


MAX_CLEANUP_PLAN_ENTRIES = 100


@dataclass(frozen=True)
class CleanupPlanRequest:
    """Select exact cached entries for a bounded move-to-trash plan.

    Parameters
    ----------
    entry_ids : tuple of int
        Unique positive Drime entry IDs selected for cleanup.
    workspace_id : int or None, optional
        Requested workspace. A locked profile enforces its configured workspace.
    """

    entry_ids: tuple[int, ...]
    workspace_id: int | None = None

    def __post_init__(self) -> None:
        """Validate the explicit candidate set before any API operation."""
        if (
            not isinstance(self.entry_ids, tuple)
            or not self.entry_ids
            or len(self.entry_ids) > MAX_CLEANUP_PLAN_ENTRIES
            or any(
                type(entry_id) is not int or entry_id <= 0
                for entry_id in self.entry_ids
            )
            or len(set(self.entry_ids)) != len(self.entry_ids)
        ):
            raise ValueError(
                "entry_ids must contain up to 100 unique positive integers"
            )
        if self.workspace_id is not None and (
            type(self.workspace_id) is not int or self.workspace_id < 0
        ):
            raise ValueError("workspace_id must be a non-negative integer")


@dataclass(frozen=True)
class CleanupPlanItem:
    """Exact entry metadata captured for later cleanup revalidation.

    Parameters
    ----------
    entry_id : int
        Exact Drime entry ID.
    parent_id : int or None
        Current parent entry ID.
    name : str
        Current entry name.
    path : str
        Cached relative path shown during review.
    kind : str
        Drime entry type.
    size : int
        Current remote file size.
    remote_updated_at : str
        Timestamp used to detect stale plans.
    """

    entry_id: int
    parent_id: int | None
    name: str
    path: str
    kind: str
    size: int
    remote_updated_at: str

    def __post_init__(self) -> None:
        """Validate the immutable entry fingerprint."""
        if (
            type(self.entry_id) is not int
            or self.entry_id <= 0
            or (self.parent_id is not None and type(self.parent_id) is not int)
            or any(
                not isinstance(value, str) or not value
                for value in (self.name, self.path, self.kind)
            )
            or type(self.size) is not int
            or self.size < 0
            or not isinstance(self.remote_updated_at, str)
            or not self.remote_updated_at.strip()
        ):
            raise ValueError("cleanup plan entry metadata is invalid")

    def to_dict(self) -> dict[str, Any]:
        """Return deterministic, secret-free entry metadata.

        Returns
        -------
        dict of str to Any
            JSON-compatible entry data.
        """
        return {
            "entry_id": self.entry_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "path": self.path,
            "kind": self.kind,
            "size": self.size,
            "remote_updated_at": self.remote_updated_at,
        }


@dataclass(frozen=True)
class CleanupPlan:
    """Non-mutating cleanup proposal tied to one account and inventory generation.

    Parameters
    ----------
    account_id : str
        Authenticated account namespace identifier.
    workspace_id : int
        Selected workspace.
    root_folder_id : int or None
        Configured inventory root scope.
    inventory_scan_id : int
        Complete local generation used to prepare the proposal.
    items : tuple of CleanupPlanItem
        Exact entries proposed for moving to trash.
    """

    account_id: str
    workspace_id: int
    root_folder_id: int | None
    inventory_scan_id: int
    items: tuple[CleanupPlanItem, ...]

    def __post_init__(self) -> None:
        """Validate plan identity and ensure its candidates are unique and bounded."""
        if (
            not isinstance(self.items, tuple)
            or not self.items
            or len(self.items) > MAX_CLEANUP_PLAN_ENTRIES
            or any(not isinstance(item, CleanupPlanItem) for item in self.items)
        ):
            raise ValueError("cleanup plan identity or entry list is invalid")
        entry_ids = tuple(item.entry_id for item in self.items)
        if (
            not isinstance(self.account_id, str)
            or not self.account_id.strip()
            or type(self.workspace_id) is not int
            or self.workspace_id < 0
            or (
                self.root_folder_id is not None
                and (type(self.root_folder_id) is not int or self.root_folder_id < 0)
            )
            or type(self.inventory_scan_id) is not int
            or self.inventory_scan_id <= 0
            or len(set(entry_ids)) != len(entry_ids)
        ):
            raise ValueError("cleanup plan identity or entry list is invalid")

    def to_dict(self) -> dict[str, Any]:
        """Return a deterministic proposal; it does not authorize or apply cleanup.

        Returns
        -------
        dict of str to Any
            JSON-compatible proposal data.
        """
        return {
            "account_id": self.account_id,
            "workspace_id": self.workspace_id,
            "root_folder_id": self.root_folder_id,
            "inventory_scan_id": self.inventory_scan_id,
            "action": "move_to_trash",
            "authoritative": False,
            "items": [item.to_dict() for item in self.items],
        }


class CleanupApplyStatus(str, Enum):
    """Outcome of an explicit policy-authorized cleanup apply request."""

    APPLIED = "applied"
    STALE = "stale"
    FAILED = "failed"
    OUTCOME_UNKNOWN = "outcome_unknown"


@dataclass(frozen=True)
class CleanupApplyResult:
    """Status of applying one previously reviewed cleanup plan.

    Parameters
    ----------
    status : CleanupApplyStatus
        Explicit apply outcome.
    entry_ids : tuple of int
        Exact IDs from the reviewed plan.
    error_code : str or None
        Stable failure or ambiguity code.
    """

    status: CleanupApplyStatus
    entry_ids: tuple[int, ...]
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return deterministic result data without raw provider responses.

        Returns
        -------
        dict of str to Any
            JSON-compatible apply status and exact entry IDs.
        """
        return {
            "status": self.status.value,
            "entry_ids": list(self.entry_ids),
            "error_code": self.error_code,
            "action": "move_to_trash",
        }


class CleanupPlanWorkflow:
    """Build read-only cleanup plans and apply them only after policy rechecks.

    Parameters
    ----------
    client : DrimeClient
        Authenticated client used for account lookup and exact-entry requests.
    execution_context : ExecutionContext
        Profile policy and non-secret credential metadata.
    index_store : IndexStore or None, optional
        Local complete inventory store. The private default is used when omitted.

    Notes
    -----
    Plans contain exact IDs from one complete local inventory generation. Applying
    revalidates the namespace, generation, and live entry metadata before moving the
    selected IDs to trash. Permanent deletion is not supported by this workflow.
    """

    def __init__(
        self,
        client: DrimeClient,
        execution_context: ExecutionContext,
        *,
        index_store: IndexStore | None = None,
    ) -> None:
        """Bind the workflow to a client, profile policy, and inventory store.

        Parameters
        ----------
        client : DrimeClient
            Authenticated provider client.
        execution_context : ExecutionContext
            Profile policy and credential metadata.
        index_store : IndexStore or None, optional
            Complete local inventory store.
        """
        self._client = client
        self._execution_context = execution_context
        self._index_store = IndexStore() if index_store is None else index_store

    def plan(self, request: CleanupPlanRequest) -> CleanupPlan:
        """Create a no-mutation plan from explicit IDs in the latest complete scan.

        Parameters
        ----------
        request : CleanupPlanRequest
            Exact candidate IDs and optional workspace.

        Returns
        -------
        CleanupPlan
            Snapshot-bound move-to-trash proposal.

        Raises
        ------
        DrimePolicyError
            If the profile denies reads or the requested workspace.
        DrimeAPIError
            If account or selected-entry metadata cannot be read.
        IndexStoreError
            If the inventory is unavailable, corrupt, incomplete, or stale.
        """
        if not isinstance(request, CleanupPlanRequest):
            raise TypeError("request must be a CleanupPlanRequest")
        policy = self._execution_context.policy
        policy.require(Action.READ)
        workspace_id = policy.resolve_workspace(request.workspace_id)
        root_folder_id = policy.root_folder_id
        account_id = _authenticated_account_id(self._client.get_logged_user())
        latest = self._index_store.get_latest_complete_scan(
            account_id, workspace_id, root_folder_id
        )
        if latest is None:
            raise IndexStoreError(
                "A complete inventory generation is required before cleanup planning."
            )
        entries = {
            entry.entry_id: entry
            for entry in self._index_store.get_entries(
                account_id, workspace_id, root_folder_id
            )
        }
        if any(entry_id not in entries for entry_id in request.entry_ids):
            raise DrimeNotFoundError(
                "A selected cleanup entry is not present in the complete inventory."
            )

        items = []
        for entry_id in request.entry_ids:
            inventory_entry = entries[entry_id]
            remote_entry = self._client.get_file_entry(
                entry_id, workspace_id=workspace_id
            )
            remote_metadata = _cleanup_remote_metadata(
                remote_entry, entry_id, workspace_id
            )
            if remote_metadata != _inventory_cleanup_metadata(inventory_entry):
                raise IndexStoreError(
                    "Selected entries changed since the latest complete inventory."
                )
            items.append(
                CleanupPlanItem(
                    entry_id=inventory_entry.entry_id,
                    parent_id=inventory_entry.parent_id,
                    name=inventory_entry.name,
                    path=inventory_entry.path,
                    kind=inventory_entry.kind,
                    size=inventory_entry.size,
                    remote_updated_at=inventory_entry.remote_updated_at,
                )
            )
        return CleanupPlan(
            account_id=account_id,
            workspace_id=workspace_id,
            root_folder_id=root_folder_id,
            inventory_scan_id=latest.id,
            items=tuple(items),
        )

    def apply(self, plan: CleanupPlan) -> CleanupApplyResult:
        """Revalidate and move the reviewed exact IDs to trash.

        Parameters
        ----------
        plan : CleanupPlan
            Proposal previously returned by :meth:`plan`.

        Returns
        -------
        CleanupApplyResult
            Applied, stale, failed, or ambiguous mutation outcome.

        Raises
        ------
        DrimePolicyError
            If read/delete authorization or profile scope is denied.
        TypeError
            If ``plan`` is not a ``CleanupPlan``.
        IndexStoreError
            If the local inventory is corrupt or unavailable.
        """
        if not isinstance(plan, CleanupPlan):
            raise TypeError("plan must be a CleanupPlan")
        policy = self._execution_context.policy
        policy.require(Action.READ)
        policy.require(Action.DELETE)
        workspace_id = policy.resolve_workspace(plan.workspace_id)
        if (
            workspace_id != plan.workspace_id
            or plan.root_folder_id != policy.root_folder_id
        ):
            raise DrimePolicyError(
                "The cleanup plan is outside the configured profile scope."
            )

        entry_ids = tuple(item.entry_id for item in plan.items)
        account_id = _authenticated_account_id(self._client.get_logged_user())
        if account_id != plan.account_id:
            return CleanupApplyResult(
                CleanupApplyStatus.STALE, entry_ids, "account_namespace_changed"
            )
        latest = self._index_store.get_latest_complete_scan(
            account_id, workspace_id, plan.root_folder_id
        )
        if latest is None or latest.id != plan.inventory_scan_id:
            return CleanupApplyResult(
                CleanupApplyStatus.STALE, entry_ids, "inventory_generation_changed"
            )
        entries = {
            entry.entry_id: entry
            for entry in self._index_store.get_entries(
                account_id, workspace_id, plan.root_folder_id
            )
        }
        for item in plan.items:
            inventory_entry = entries.get(item.entry_id)
            if (
                inventory_entry is None
                or inventory_entry.path != item.path
                or _inventory_cleanup_metadata(inventory_entry)
                != _plan_cleanup_metadata(item)
            ):
                return CleanupApplyResult(
                    CleanupApplyStatus.STALE, entry_ids, "inventory_entry_changed"
                )
            try:
                remote_entry = self._client.get_file_entry(
                    item.entry_id, workspace_id=workspace_id
                )
            except DrimeNotFoundError:
                return CleanupApplyResult(
                    CleanupApplyStatus.STALE, entry_ids, "remote_entry_missing"
                )
            except DrimeAPIError as error:
                return CleanupApplyResult(
                    CleanupApplyStatus.FAILED, entry_ids, _error_code(error)
                )
            try:
                remote_metadata = _cleanup_remote_metadata(
                    remote_entry, item.entry_id, workspace_id
                )
            except DrimeInvalidResponseError:
                return CleanupApplyResult(
                    CleanupApplyStatus.STALE, entry_ids, "remote_entry_changed"
                )
            if remote_metadata != _plan_cleanup_metadata(item):
                return CleanupApplyResult(
                    CleanupApplyStatus.STALE, entry_ids, "remote_entry_changed"
                )

        policy.require(Action.DELETE)
        try:
            self._client.delete_file_entries(
                list(entry_ids), delete_forever=False, workspace_id=workspace_id
            )
        except DrimeAmbiguousMutationError:
            return CleanupApplyResult(
                CleanupApplyStatus.OUTCOME_UNKNOWN,
                entry_ids,
                DrimeAmbiguousMutationError.code,
            )
        except DrimeAPIError as error:
            return CleanupApplyResult(
                CleanupApplyStatus.FAILED, entry_ids, _error_code(error)
            )
        return CleanupApplyResult(CleanupApplyStatus.APPLIED, entry_ids)


def _cleanup_remote_metadata(
    response: object, entry_id: int, workspace_id: int
) -> tuple[str, int | None, str, int, str]:
    if not isinstance(response, Mapping):
        raise DrimeInvalidResponseError("Selected entry metadata is invalid.")
    entry = response.get("fileEntry", response)
    if not isinstance(entry, Mapping):
        raise DrimeInvalidResponseError("Selected entry metadata is invalid.")
    remote_id = entry.get("id")
    remote_workspace = entry.get("workspace_id", entry.get("workspaceId"))
    parent_id = entry.get("parent_id", entry.get("parentId"))
    name = entry.get("name")
    kind = entry.get("type", entry.get("kind"))
    size = entry.get("file_size", entry.get("size"))
    updated_at = entry.get("updated_at", entry.get("updatedAt"))
    if (
        type(remote_id) is not int
        or remote_id != entry_id
        or (
            remote_workspace is not None
            and (type(remote_workspace) is not int or remote_workspace != workspace_id)
        )
        or (parent_id is not None and type(parent_id) is not int)
        or not isinstance(name, str)
        or not name
        or not isinstance(kind, str)
        or not kind
        or type(size) is not int
        or size < 0
        or not isinstance(updated_at, str)
        or not updated_at.strip()
    ):
        raise DrimeInvalidResponseError("Selected entry metadata is invalid.")
    normalized_parent_id = None if parent_id == 0 else parent_id
    return name, normalized_parent_id, kind, size, updated_at


def _inventory_cleanup_metadata(
    entry: InventoryEntry,
) -> tuple[str, int | None, str, int, str]:
    if (
        not isinstance(entry.remote_updated_at, str)
        or not entry.remote_updated_at.strip()
    ):
        raise IndexStoreError("Selected entry lacks current metadata for safe cleanup.")
    return (
        entry.name,
        entry.parent_id,
        entry.kind,
        entry.size,
        entry.remote_updated_at,
    )


def _plan_cleanup_metadata(
    item: CleanupPlanItem,
) -> tuple[str, int | None, str, int, str]:
    return item.name, item.parent_id, item.kind, item.size, item.remote_updated_at
