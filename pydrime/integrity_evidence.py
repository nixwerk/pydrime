"""Private SQLite persistence for exact-entry Drime integrity evidence."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from .hashing import validate_sha256
from .integrity import IntegrityStatus, IntegrityVerification

_DEFAULT_EVIDENCE_PATH = (
    Path.home() / ".local" / "share" / "pydrime" / "integrity-evidence.sqlite3"
)
_SCHEMA_VERSION = 1


class IntegrityVerificationSource(str, Enum):
    """Allowed non-secret mechanisms recorded with integrity evidence."""

    DRIME_SERVER_INTEGRITY = "drime_server_integrity"
    VERIFIED_UPLOAD = "verified_upload"


class IntegrityEvidenceStoreError(RuntimeError):
    """The local integrity-evidence database is unreadable or unsupported."""


@dataclass(frozen=True)
class IntegrityEvidence:
    """Integrity result bound to one authenticated account and exact remote entry.

    Parameters
    ----------
    account_id : str
        Stable authenticated Drime account identifier, never a credential.
    workspace_id : int
        Workspace containing the entry.
    entry_id : int
        Exact Drime file-entry identifier used by the integrity request.
    expected_sha256 : str
        Lowercase local SHA-256 digest submitted for verification.
    server_sha256 : str or None
        Lowercase provider digest when the response supplied a valid one.
    status : IntegrityStatus
        Semantic outcome returned by the integrity service.
    reason : str or None
        Stable reason when verification did not establish a match.
    remote_size : int
        File size captured from the exact entry after verification.
    remote_updated_at : str
        Provider update timestamp used to invalidate stale evidence.
    verified_at : str
        UTC timestamp at which the verification result was recorded.
    verification_source : str
        Non-secret identifier for the verification mechanism.
    """

    account_id: str
    workspace_id: int
    entry_id: int
    expected_sha256: str
    server_sha256: str | None
    status: IntegrityStatus
    reason: str | None
    remote_size: int
    remote_updated_at: str
    verified_at: str
    verification_source: str

    @property
    def trusted(self) -> bool:
        """Return whether the stored result is a valid matching server verification."""
        try:
            _validate_digest(self.expected_sha256)
            if self.server_sha256 is None:
                return False
            _validate_digest(self.server_sha256)
        except (TypeError, ValueError):
            return False
        return (
            self.status is IntegrityStatus.VERIFIED
            and self.expected_sha256.casefold() == self.server_sha256.casefold()
        )

    def matches_remote_entry(
        self,
        *,
        account_id: str,
        workspace_id: int,
        remote_entry: Mapping[str, Any],
    ) -> bool:
        """Return whether this evidence remains valid for current remote metadata."""
        try:
            _validate_evidence(self)
            _validate_namespace(account_id, workspace_id, self.entry_id)
            entry_id, remote_workspace_id, size, updated_at = _remote_metadata(
                remote_entry
            )
        except (TypeError, ValueError):
            return False
        if not self.trusted:
            return False
        return (
            self.account_id == account_id
            and self.workspace_id == workspace_id
            and entry_id == self.entry_id
            and remote_workspace_id in (None, workspace_id)
            and size == self.remote_size
            and updated_at == self.remote_updated_at
        )


class IntegrityEvidenceStore:
    """Persist validated integrity results in a private, namespaced SQLite store."""

    def __init__(self, path: str | Path | None = None) -> None:
        """Open or create the store at ``path`` or the private user data location."""
        self._private_default_path = path is None
        self.path = Path(path) if path is not None else _DEFAULT_EVIDENCE_PATH
        self._prepare_database()

    def record_verification(
        self,
        verification: IntegrityVerification,
        *,
        account_id: str,
        workspace_id: int,
        remote_entry: Mapping[str, Any],
        verification_source: str | IntegrityVerificationSource = (
            IntegrityVerificationSource.DRIME_SERVER_INTEGRITY
        ),
        verified_at: str | None = None,
    ) -> IntegrityEvidence:
        """Validate and persist one result against matching remote entry metadata.

        Raises
        ------
        ValueError
            If the result, namespace, digest, timestamp, or entry identity is invalid.
        IntegrityEvidenceStoreError
            If the evidence database is corrupt or has an unsupported schema.
        """
        if not isinstance(verification, IntegrityVerification):
            raise TypeError("verification must be an IntegrityVerification")
        _validate_namespace(account_id, workspace_id, verification.entry_id)
        if not isinstance(verification.status, IntegrityStatus):
            raise TypeError("verification has an invalid status")
        _validate_digest(verification.expected_sha256)
        expected = verification.expected_sha256.casefold()
        server = verification.server_sha256
        if server is not None:
            _validate_digest(server)
            server = server.casefold()
        if verification.status is IntegrityStatus.VERIFIED and server != expected:
            raise ValueError("verified evidence must contain matching SHA-256 digests")
        if verification.status is IntegrityStatus.MISMATCH and (
            server is None or server == expected
        ):
            raise ValueError("mismatch evidence must contain different SHA-256 digests")

        entry_id, remote_workspace_id, size, updated_at = _remote_metadata(remote_entry)
        if entry_id != verification.entry_id:
            raise ValueError("remote metadata does not match the verified entry ID")
        if remote_workspace_id not in (None, workspace_id):
            raise ValueError("remote metadata does not match the verified workspace")
        source = _validate_source(verification_source)
        timestamp_value = _utc_now() if verified_at is None else verified_at
        timestamp = _normalize_timestamp(timestamp_value)
        evidence = IntegrityEvidence(
            account_id=account_id.strip(),
            workspace_id=workspace_id,
            entry_id=verification.entry_id,
            expected_sha256=expected,
            server_sha256=server,
            status=verification.status,
            reason=verification.reason,
            remote_size=size,
            remote_updated_at=updated_at,
            verified_at=timestamp,
            verification_source=source,
        )
        self.put(evidence)
        return evidence

    def put(self, evidence: IntegrityEvidence) -> None:
        """Persist one already-formed record after revalidating its invariants."""
        _validate_evidence(evidence)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO verification_evidence (
                    account_id, workspace_id, entry_id, expected_sha256,
                    server_sha256, status, reason, remote_size, remote_updated_at,
                    verified_at, verification_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id, workspace_id, entry_id) DO UPDATE SET
                    expected_sha256=excluded.expected_sha256,
                    server_sha256=excluded.server_sha256,
                    status=excluded.status,
                    reason=excluded.reason,
                    remote_size=excluded.remote_size,
                    remote_updated_at=excluded.remote_updated_at,
                    verified_at=excluded.verified_at,
                    verification_source=excluded.verification_source
                """,
                (
                    evidence.account_id,
                    evidence.workspace_id,
                    evidence.entry_id,
                    evidence.expected_sha256,
                    evidence.server_sha256,
                    evidence.status.value,
                    evidence.reason,
                    evidence.remote_size,
                    evidence.remote_updated_at,
                    evidence.verified_at,
                    evidence.verification_source,
                ),
            )

    def get(
        self,
        account_id: str,
        workspace_id: int,
        entry_id: int,
    ) -> IntegrityEvidence | None:
        """Load evidence only from its exact account/workspace/entry namespace."""
        _validate_namespace(account_id, workspace_id, entry_id)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT account_id, workspace_id, entry_id, expected_sha256,
                    server_sha256, status, reason, remote_size, remote_updated_at,
                    verified_at, verification_source
                FROM verification_evidence
                WHERE account_id=? AND workspace_id=? AND entry_id=?
                """,
                (account_id.strip(), workspace_id, entry_id),
            ).fetchone()
        if row is None:
            return None
        try:
            evidence = IntegrityEvidence(
                account_id=row["account_id"],
                workspace_id=row["workspace_id"],
                entry_id=row["entry_id"],
                expected_sha256=row["expected_sha256"],
                server_sha256=row["server_sha256"],
                status=IntegrityStatus(row["status"]),
                reason=row["reason"],
                remote_size=row["remote_size"],
                remote_updated_at=row["remote_updated_at"],
                verified_at=row["verified_at"],
                verification_source=row["verification_source"],
            )
            _validate_evidence(evidence)
        except (TypeError, ValueError) as error:
            raise IntegrityEvidenceStoreError(
                "Stored integrity evidence failed validation."
            ) from error
        return evidence

    def get_trusted(
        self,
        account_id: str,
        workspace_id: int,
        entry_id: int,
        remote_entry: Mapping[str, Any],
    ) -> IntegrityEvidence | None:
        """Return evidence only when its digests and current metadata still match."""
        evidence = self.get(account_id, workspace_id, entry_id)
        if evidence is None or not evidence.matches_remote_entry(
            account_id=account_id,
            workspace_id=workspace_id,
            remote_entry=remote_entry,
        ):
            return None
        return evidence

    def _prepare_database(self) -> None:
        parent_existed = self.path.parent.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self._private_default_path or not parent_existed:
            os.chmod(self.path.parent, 0o700)
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        os.chmod(self.path, 0o600)
        with self._connect():
            pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(self.path)
            connection.row_factory = sqlite3.Row
            with connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                if version == 0:
                    if tables:
                        raise IntegrityEvidenceStoreError(
                            "Integrity evidence database has an unsupported schema."
                        )
                    connection.execute(
                        """
                        CREATE TABLE verification_evidence (
                            account_id TEXT NOT NULL,
                            workspace_id INTEGER NOT NULL,
                            entry_id INTEGER NOT NULL,
                            expected_sha256 TEXT NOT NULL,
                            server_sha256 TEXT,
                            status TEXT NOT NULL,
                            reason TEXT,
                            remote_size INTEGER NOT NULL,
                            remote_updated_at TEXT NOT NULL,
                            verified_at TEXT NOT NULL,
                            verification_source TEXT NOT NULL,
                            PRIMARY KEY (account_id, workspace_id, entry_id)
                        )
                        """
                    )
                    connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                elif (
                    version != _SCHEMA_VERSION or "verification_evidence" not in tables
                ):
                    raise IntegrityEvidenceStoreError(
                        "Integrity evidence database has an unsupported schema version."
                    )
                yield connection
        except sqlite3.DatabaseError as error:
            raise IntegrityEvidenceStoreError(
                "Integrity evidence database is corrupt or unreadable."
            ) from error
        finally:
            if connection is not None:
                connection.close()


def _validate_digest(value: Any) -> None:
    if not isinstance(value, str):
        raise TypeError("SHA-256 digest must be text")
    validate_sha256(value)


def _validate_namespace(account_id: str, workspace_id: int, entry_id: int) -> None:
    if (
        not isinstance(account_id, str)
        or not account_id.strip()
        or len(account_id) > 256
    ):
        raise ValueError("account_id must be a non-empty identifier")
    if type(workspace_id) is not int or workspace_id < 0:
        raise ValueError("workspace_id must be a non-negative integer")
    if type(entry_id) is not int or entry_id <= 0:
        raise ValueError("entry_id must be a positive integer")


def _remote_metadata(
    remote_entry: Mapping[str, Any],
) -> tuple[int, int | None, int, str]:
    if not isinstance(remote_entry, Mapping):
        raise TypeError("remote_entry must be an object")
    entry = remote_entry.get("fileEntry", remote_entry)
    if not isinstance(entry, Mapping):
        raise TypeError("remote_entry must contain file-entry metadata")
    entry_id = entry.get("id")
    workspace_id = entry.get("workspace_id", entry.get("workspaceId"))
    size = entry.get("file_size", entry.get("size"))
    updated_at = entry.get("updated_at", entry.get("updatedAt"))
    if type(entry_id) is not int or entry_id <= 0:
        raise ValueError("remote entry ID is invalid")
    if workspace_id is not None and (type(workspace_id) is not int or workspace_id < 0):
        raise ValueError("remote workspace ID is invalid")
    if type(size) is not int or size < 0:
        raise ValueError("remote entry size is invalid")
    if not isinstance(updated_at, str) or not updated_at.strip():
        raise ValueError("remote update timestamp is missing")
    _normalize_timestamp(updated_at)
    return entry_id, workspace_id, size, updated_at


def _validate_evidence(evidence: IntegrityEvidence) -> None:
    if not isinstance(evidence, IntegrityEvidence):
        raise TypeError("evidence must be an IntegrityEvidence")
    _validate_namespace(evidence.account_id, evidence.workspace_id, evidence.entry_id)
    if evidence.account_id != evidence.account_id.strip():
        raise ValueError("account_id must be normalized")
    if not isinstance(evidence.status, IntegrityStatus):
        raise TypeError("evidence has an invalid status")
    _validate_digest(evidence.expected_sha256)
    if evidence.expected_sha256 != evidence.expected_sha256.casefold():
        raise ValueError("expected_sha256 must be lowercase")
    if evidence.server_sha256 is not None:
        _validate_digest(evidence.server_sha256)
        if evidence.server_sha256 != evidence.server_sha256.casefold():
            raise ValueError("server_sha256 must be lowercase")
    if evidence.status is IntegrityStatus.VERIFIED and (
        evidence.server_sha256 is None
        or evidence.expected_sha256 != evidence.server_sha256
    ):
        raise ValueError("verified evidence must contain matching SHA-256 digests")
    if evidence.status is IntegrityStatus.MISMATCH and (
        evidence.server_sha256 is None
        or evidence.expected_sha256 == evidence.server_sha256
    ):
        raise ValueError("mismatch evidence must contain different SHA-256 digests")
    if evidence.reason is not None and not isinstance(evidence.reason, str):
        raise ValueError("reason must be text or None")
    if type(evidence.remote_size) is not int or evidence.remote_size < 0:
        raise ValueError("remote_size must be a non-negative integer")
    _normalize_timestamp(evidence.remote_updated_at)
    _normalize_timestamp(evidence.verified_at)
    if _validate_source(evidence.verification_source) != evidence.verification_source:
        raise ValueError("verification_source must be normalized")


def _validate_source(source: str | IntegrityVerificationSource) -> str:
    if isinstance(source, IntegrityVerificationSource):
        return source.value
    if not isinstance(source, str):
        raise TypeError("verification_source must be a supported source")
    try:
        return IntegrityVerificationSource(source).value
    except ValueError as error:
        raise ValueError("verification_source is not supported") from error


def _normalize_timestamp(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("timestamp must be a non-empty ISO-8601 string") from error
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
