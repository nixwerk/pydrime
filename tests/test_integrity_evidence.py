"""Validation, isolation, and invalidation tests for integrity evidence."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path
from typing import Any

import pytest

from pydrime import (
    IntegrityEvidence,
    IntegrityEvidenceStore,
    IntegrityEvidenceStoreError,
    IntegrityStatus,
    IntegrityVerification,
)

EXPECTED = "a" * 64
OTHER = "b" * 64
VERIFIED_AT = "2026-02-01T10:00:00Z"
REMOTE_UPDATED_AT = "2026-01-31T12:00:00Z"


def _verification(
    *,
    entry_id: int = 41,
    expected: str = EXPECTED,
    server: str | None = EXPECTED,
    status: IntegrityStatus = IntegrityStatus.VERIFIED,
    reason: str | None = None,
) -> IntegrityVerification:
    return IntegrityVerification(
        entry_id=entry_id,
        expected_sha256=expected,
        server_sha256=server,
        status=status,
        reason=reason,
    )


def _remote_entry(
    *,
    entry_id: int = 41,
    workspace_id: int = 9,
    size: int = 128,
    updated_at: str = REMOTE_UPDATED_AT,
) -> dict[str, Any]:
    return {
        "fileEntry": {
            "id": entry_id,
            "workspace_id": workspace_id,
            "file_size": size,
            "updated_at": updated_at,
        }
    }


@pytest.fixture
def store(tmp_path: Path) -> IntegrityEvidenceStore:
    return IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")


def test_verified_evidence_is_persisted_by_account_workspace_and_entry(
    store: IntegrityEvidenceStore,
) -> None:
    evidence = store.record_verification(
        _verification(),
        account_id="drime-user-7",
        workspace_id=9,
        remote_entry=_remote_entry(),
        verified_at=VERIFIED_AT,
    )

    assert evidence.trusted
    assert evidence.verified_at == "2026-02-01T10:00:00+00:00"
    assert evidence.remote_size == 128
    assert evidence.remote_updated_at == REMOTE_UPDATED_AT
    assert store.get("drime-user-7", 9, 41) == evidence
    assert store.get_trusted("drime-user-7", 9, 41, _remote_entry()) == evidence
    assert store.get("other-account", 9, 41) is None
    assert store.get("drime-user-7", 8, 41) is None
    assert store.get("drime-user-7", 9, 42) is None


def test_metadata_changes_or_wrong_identity_invalidate_trust(
    store: IntegrityEvidenceStore,
) -> None:
    store.record_verification(
        _verification(),
        account_id="drime-user-7",
        workspace_id=9,
        remote_entry=_remote_entry(),
        verified_at=VERIFIED_AT,
    )

    assert store.get_trusted("drime-user-7", 9, 41, _remote_entry(size=129)) is None
    assert (
        store.get_trusted(
            "drime-user-7", 9, 41, _remote_entry(updated_at="2026-02-02T00:00:00Z")
        )
        is None
    )
    assert store.get_trusted("drime-user-7", 9, 41, _remote_entry(entry_id=42)) is None
    assert store.get_trusted("other-account", 9, 41, _remote_entry()) is None
    assert (
        store.get_trusted("drime-user-7", 8, 41, _remote_entry(workspace_id=8)) is None
    )


def test_wrong_entry_or_workspace_metadata_is_not_persisted(
    store: IntegrityEvidenceStore,
) -> None:
    with pytest.raises(ValueError, match="entry ID"):
        store.record_verification(
            _verification(),
            account_id="drime-user-7",
            workspace_id=9,
            remote_entry=_remote_entry(entry_id=42),
        )
    with pytest.raises(ValueError, match="workspace"):
        store.record_verification(
            _verification(),
            account_id="drime-user-7",
            workspace_id=9,
            remote_entry=_remote_entry(workspace_id=8),
        )
    assert store.get("drime-user-7", 9, 41) is None


@pytest.mark.parametrize(
    ("verification", "message"),
    [
        (_verification(expected="not-a-digest"), "64 hexadecimal characters"),
        (_verification(server="bad"), "64 hexadecimal characters"),
        (_verification(server=OTHER), "matching SHA-256 digests"),
        (
            _verification(server=EXPECTED, status=IntegrityStatus.MISMATCH),
            "different SHA-256 digests",
        ),
        (_verification(entry_id=True), "positive integer"),
    ],
)
def test_malformed_verification_cannot_be_trusted(
    store: IntegrityEvidenceStore,
    verification: IntegrityVerification,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        store.record_verification(
            verification,
            account_id="drime-user-7",
            workspace_id=9,
            remote_entry=_remote_entry(entry_id=verification.entry_id),
        )
    assert store.get("drime-user-7", 9, 41) is None


def test_nonverified_results_are_durable_but_never_trusted(
    store: IntegrityEvidenceStore,
) -> None:
    mismatch = store.record_verification(
        _verification(
            server=OTHER,
            status=IntegrityStatus.MISMATCH,
        ),
        account_id="drime-user-7",
        workspace_id=9,
        remote_entry=_remote_entry(),
    )
    unverified = store.record_verification(
        _verification(
            server=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="missing serverHash",
        ),
        account_id="drime-user-8",
        workspace_id=9,
        remote_entry=_remote_entry(),
    )

    assert not mismatch.trusted
    assert not unverified.trusted
    assert store.get_trusted("drime-user-7", 9, 41, _remote_entry()) is None
    assert store.get_trusted("drime-user-8", 9, 41, _remote_entry()) is None


def test_direct_records_are_revalidated_before_persistence(
    store: IntegrityEvidenceStore,
) -> None:
    malformed = IntegrityEvidence(
        account_id="drime-user-7",
        workspace_id=9,
        entry_id=41,
        expected_sha256="bad",
        server_sha256="bad",
        status=IntegrityStatus.VERIFIED,
        reason=None,
        remote_size=128,
        remote_updated_at=REMOTE_UPDATED_AT,
        verified_at=VERIFIED_AT,
        verification_source="drime_server_integrity",
    )

    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        store.put(malformed)
    assert store.get("drime-user-7", 9, 41) is None


def test_corrupt_rows_fail_closed_instead_of_becoming_trusted(
    store: IntegrityEvidenceStore,
) -> None:
    store.record_verification(
        _verification(),
        account_id="drime-user-7",
        workspace_id=9,
        remote_entry=_remote_entry(),
        verified_at=VERIFIED_AT,
    )
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE verification_evidence SET expected_sha256='bad' "
            "WHERE account_id='drime-user-7'"
        )

    with pytest.raises(IntegrityEvidenceStoreError, match="failed validation"):
        store.get_trusted("drime-user-7", 9, 41, _remote_entry())


def test_database_files_use_private_permissions(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "private" / "evidence.sqlite3"
    monkeypatch.setattr("pydrime.integrity_evidence._DEFAULT_EVIDENCE_PATH", path)
    store = IntegrityEvidenceStore()

    assert store.path == path
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_corrupt_database_fails_clearly(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.sqlite3"
    path.write_bytes(b"not a SQLite database")

    with pytest.raises(IntegrityEvidenceStoreError, match="corrupt or unreadable"):
        IntegrityEvidenceStore(path)


def test_verification_source_is_an_allowlisted_nonsecret_value(
    store: IntegrityEvidenceStore,
) -> None:
    with pytest.raises(ValueError, match="verification_source is not supported"):
        store.record_verification(
            _verification(),
            account_id="drime-user-7",
            workspace_id=9,
            remote_entry=_remote_entry(),
            verification_source="private-token-value",
        )
    assert store.get("drime-user-7", 9, 41) is None
