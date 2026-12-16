"""Tests for evidence-checked downloads and atomic destination replacement."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from pydrime import (
    DrimeClient,
    IntegrityEvidenceStore,
    IntegrityStatus,
    IntegrityVerification,
    IntegrityVerificationSource,
    VerifiedDownloadRequest,
    VerifiedDownloadStatus,
    VerifiedDownloadWorkflow,
)
from pydrime.exceptions import DrimeDownloadError, DrimePolicyError
from pydrime.policy import ExecutionContext, ExecutionPolicy


def _context(*, allow_read: bool = True) -> ExecutionContext:
    policy = ExecutionPolicy.from_profile(
        "verified-download",
        {
            "locked": True,
            "workspace_id": 17,
            "root_folder_id": 9,
            "policy": {"read": allow_read},
        },
        None,
        None,
    )
    return ExecutionContext(policy, credential_type="api_key", credential_source="test")


def _remote_entry(content: bytes, *, updated_at: str = "2025-01-02T03:04:05Z") -> dict:
    return {
        "id": 812,
        "workspace_id": 17,
        "size": len(content),
        "updated_at": updated_at,
        "type": "file",
        "parent_id": 9,
        "hash": "opaque-download-id-812",
    }


def _client(remote_entry: dict) -> Mock:
    client = Mock(spec=DrimeClient)
    client.get_logged_user.return_value = {"user": {"id": 42}}
    client.get_file_entry.return_value = {"fileEntry": remote_entry}
    return client


def _record_evidence(
    store: IntegrityEvidenceStore,
    content: bytes,
    remote_entry: dict,
) -> None:
    digest = hashlib.sha256(content).hexdigest()
    store.record_verification(
        IntegrityVerification(
            entry_id=812,
            expected_sha256=digest,
            server_sha256=digest,
            status=IntegrityStatus.VERIFIED,
        ),
        account_id="42",
        workspace_id=17,
        remote_entry=remote_entry,
        verification_source=IntegrityVerificationSource.VERIFIED_UPLOAD,
    )


def test_verified_download_atomically_replaces_destination(tmp_path: Path) -> None:
    content = b"verified remote content"
    remote_entry = _remote_entry(content)
    remote_entry["parent_id"] = 10
    client = _client(remote_entry)
    client.get_file_entry.side_effect = [
        {"fileEntry": remote_entry},
        {
            "fileEntry": {
                "id": 10,
                "workspace_id": 17,
                "type": "folder",
                "parent_id": 9,
            }
        },
    ]
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    _record_evidence(store, content, remote_entry)
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"old destination")

    def download(download_id: str, output_path: Path, *, workspace_id: int) -> None:
        assert download_id == "opaque-download-id-812"
        assert workspace_id == 17
        output_path.write_bytes(content)

    client.download_file.side_effect = download
    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination, workspace_id=17)
    )

    assert result.status is VerifiedDownloadStatus.VERIFIED
    assert result.destination_replaced is True
    assert result.temporary_path is None
    assert destination.read_bytes() == content
    temporary_path = client.download_file.call_args.args[1]
    assert temporary_path != destination
    assert temporary_path.parent == destination.parent
    assert not list(tmp_path.glob(".restore.bin.pydrime-*.part"))


def test_mismatch_preserves_destination_and_reports_failed_artifact(
    tmp_path: Path,
) -> None:
    expected = b"expected content"
    remote_entry = _remote_entry(expected)
    client = _client(remote_entry)
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    _record_evidence(store, expected, remote_entry)
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    def download(_download_id: str, path: Path, *, workspace_id: int) -> None:
        path.write_bytes(b"different content")

    client.download_file.side_effect = download

    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination)
    )

    assert result.status is VerifiedDownloadStatus.MISMATCH
    assert result.destination_replaced is False
    assert destination.read_bytes() == b"existing content"
    assert result.temporary_path is not None
    assert result.temporary_path.read_bytes() == b"different content"
    assert result.error_code == "digest_mismatch"


def test_failed_artifact_can_be_removed_explicitly(tmp_path: Path) -> None:
    expected = b"expected content"
    remote_entry = _remote_entry(expected)
    client = _client(remote_entry)
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    _record_evidence(store, expected, remote_entry)
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    def download(_download_id: str, path: Path, *, workspace_id: int) -> None:
        path.write_bytes(b"different content")

    client.download_file.side_effect = download

    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination, preserve_failed_artifact=False)
    )

    assert result.status is VerifiedDownloadStatus.MISMATCH
    assert result.temporary_path is None
    assert destination.read_bytes() == b"existing content"
    assert not list(tmp_path.glob(".restore.bin.pydrime-*.part"))


def test_stale_evidence_prevents_download_and_preserves_destination(
    tmp_path: Path,
) -> None:
    content = b"verified remote content"
    old_entry = _remote_entry(content)
    current_entry = _remote_entry(content, updated_at="2025-02-02T03:04:05Z")
    client = _client(current_entry)
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    _record_evidence(store, content, old_entry)
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination)
    )

    assert result.status is VerifiedDownloadStatus.STALE_EVIDENCE
    assert destination.read_bytes() == b"existing content"
    client.download_file.assert_not_called()


def test_missing_evidence_prevents_download(tmp_path: Path) -> None:
    content = b"remote content"
    client = _client(_remote_entry(content))
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination)
    )

    assert result.status is VerifiedDownloadStatus.MISSING_EVIDENCE
    assert destination.read_bytes() == b"existing content"
    client.download_file.assert_not_called()


def test_download_failure_preserves_partial_artifact_by_default(tmp_path: Path) -> None:
    content = b"verified remote content"
    remote_entry = _remote_entry(content)
    client = _client(remote_entry)
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    _record_evidence(store, content, remote_entry)
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    def fail_after_partial_download(
        _download_id: str, output_path: Path, *, workspace_id: int
    ) -> None:
        output_path.write_bytes(b"partial")
        raise DrimeDownloadError("sensitive provider detail")

    client.download_file.side_effect = fail_after_partial_download
    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination)
    )

    assert result.status is VerifiedDownloadStatus.DOWNLOAD_FAILED
    assert result.error_code == "download_error"
    assert result.temporary_path is not None
    assert result.temporary_path.read_bytes() == b"partial"
    assert "sensitive provider detail" not in str(result.to_dict())
    assert destination.read_bytes() == b"existing content"


def test_entry_outside_policy_root_is_not_downloaded(tmp_path: Path) -> None:
    content = b"remote content"
    remote_entry = _remote_entry(content)
    remote_entry["parent_id"] = 8
    client = _client(remote_entry)
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    destination = tmp_path / "restore.bin"
    destination.write_bytes(b"existing content")

    result = VerifiedDownloadWorkflow(client, _context(), evidence_store=store).run(
        VerifiedDownloadRequest(812, destination)
    )

    assert result.status is VerifiedDownloadStatus.UNVERIFIED
    assert result.error_code == "entry_outside_policy_root"
    assert destination.read_bytes() == b"existing content"
    client.download_file.assert_not_called()


def test_read_policy_denial_precedes_provider_access(tmp_path: Path) -> None:
    client = _client(_remote_entry(b"content"))
    store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    workflow = VerifiedDownloadWorkflow(
        client, _context(allow_read=False), evidence_store=store
    )

    with pytest.raises(DrimePolicyError):
        workflow.run(VerifiedDownloadRequest(812, tmp_path / "restore.bin"))

    client.get_logged_user.assert_not_called()
    client.get_file_entry.assert_not_called()
    client.download_file.assert_not_called()
