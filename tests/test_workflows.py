"""Tests for typed, policy-enforced Python workflows."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from pydrime import (
    BackupAuditRequest,
    BackupAuditStatus,
    BackupAuditWorkflow,
    CleanupApplyStatus,
    CleanupPlanRequest,
    CleanupPlanWorkflow,
    DrimeClient,
    IndexStore,
    IntegrityEvidenceStore,
    IntegrityStatus,
    IntegrityVerification,
    InventoryEntry,
    UploadVerifyShareRequest,
    UploadVerifyShareStatus,
    UploadVerifyShareWorkflow,
)
from pydrime.exceptions import (
    DrimeAmbiguousMutationError,
    DrimeAPIError,
    DrimeNotFoundError,
    DrimePolicyError,
)
from pydrime.policy import ExecutionContext, ExecutionPolicy


def _context(
    *,
    allow_read: bool = True,
    allow_write: bool = True,
    allow_share: bool = True,
    allow_delete: bool = True,
) -> ExecutionContext:
    policy = ExecutionPolicy.from_profile(
        "workflow",
        {
            "locked": True,
            "workspace_id": 17,
            "root_folder_id": 9,
            "policy": {
                "read": allow_read,
                "write": allow_write,
                "share": allow_share,
                "delete": allow_delete,
            },
        },
        None,
        None,
    )
    return ExecutionContext(policy, credential_type="api_key", credential_source="test")


def _request(
    file_path: Path, *, parent_id: int | None = None
) -> UploadVerifyShareRequest:
    return UploadVerifyShareRequest(
        file_path=file_path,
        relative_path="reports/result.txt",
        emails=("recipient@example.test",),
        workspace_id=17,
        parent_id=parent_id,
    )


def _verified_client(content: bytes, entry_id: int = 812) -> Mock:
    digest = hashlib.sha256(content).hexdigest()
    client = Mock(spec=DrimeClient)
    client.upload_file.return_value = {"fileEntry": {"id": entry_id}}
    client.verify_file_integrity.return_value = {
        "verified": True,
        "serverHash": digest,
    }
    client.share_entry.return_value = {"status": "success", "users": []}
    return client


def test_workflow_shares_the_exact_verified_upload_entry(tmp_path: Path) -> None:
    content = b"workflow report"
    file_path = tmp_path / "result.txt"
    file_path.write_bytes(content)
    client = _verified_client(content, entry_id=812)

    result = UploadVerifyShareWorkflow(client, _context()).run(_request(file_path))

    assert result.status is UploadVerifyShareStatus.SHARED
    assert result.upload.entry_id == 812
    assert result.upload.verification_status == "verified"
    client.upload_file.assert_called_once()
    assert client.upload_file.call_args.kwargs["parent_id"] == 9
    assert client.upload_file.call_args.kwargs["workspace_id"] == 17
    client.verify_file_integrity.assert_called_once_with(
        812, hashlib.sha256(content).hexdigest()
    )
    client.share_entry.assert_called_once_with(
        812, ["recipient@example.test"], ["view"]
    )


@pytest.mark.parametrize(
    ("allow_read", "allow_write", "allow_share", "denied_action"),
    [
        (False, True, True, "read"),
        (True, False, True, "write"),
        (True, True, False, "share"),
    ],
)
def test_workflow_checks_all_policy_actions_before_network_access(
    tmp_path: Path,
    allow_read: bool,
    allow_write: bool,
    allow_share: bool,
    denied_action: str,
) -> None:
    file_path = tmp_path / "result.txt"
    file_path.write_bytes(b"not uploaded")
    client = Mock(spec=DrimeClient)

    with pytest.raises(DrimePolicyError, match=denied_action):
        UploadVerifyShareWorkflow(
            client,
            _context(
                allow_read=allow_read,
                allow_write=allow_write,
                allow_share=allow_share,
            ),
        ).run(_request(file_path))

    client.upload_file.assert_not_called()
    client.verify_file_integrity.assert_not_called()
    client.share_entry.assert_not_called()


def test_workflow_does_not_share_when_exact_entry_verification_fails(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "result.txt"
    file_path.write_bytes(b"workflow report")
    client = _verified_client(b"workflow report", entry_id=813)
    client.verify_file_integrity.return_value = {
        "verified": False,
        "serverHash": "0" * 64,
    }

    result = UploadVerifyShareWorkflow(client, _context()).run(_request(file_path))

    assert result.status is UploadVerifyShareStatus.VERIFICATION_FAILED
    assert result.upload.entry_id == 813
    assert result.upload.verification_status == "mismatch"
    client.share_entry.assert_not_called()


def test_workflow_reports_share_failure_without_losing_verified_upload(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "result.txt"
    file_path.write_bytes(b"workflow report")
    client = _verified_client(b"workflow report", entry_id=814)
    client.share_entry.side_effect = DrimeAPIError(
        "request failed with sensitive response details"
    )

    result = UploadVerifyShareWorkflow(client, _context()).run(_request(file_path))

    assert result.status is UploadVerifyShareStatus.SHARE_FAILED
    assert result.upload.entry_id == 814
    assert result.upload.upload_succeeded is True
    assert result.error_code == "api_error"
    assert "sensitive response details" not in repr(result)
    client.share_entry.assert_called_once_with(
        814, ["recipient@example.test"], ["view"]
    )


def test_workflow_distinguishes_an_ambiguous_share_outcome(tmp_path: Path) -> None:
    file_path = tmp_path / "result.txt"
    file_path.write_bytes(b"workflow report")
    client = _verified_client(b"workflow report", entry_id=815)
    client.share_entry.side_effect = DrimeAmbiguousMutationError(
        "POST", "/file-entries/815/share"
    )

    result = UploadVerifyShareWorkflow(client, _context()).run(_request(file_path))

    assert result.status is UploadVerifyShareStatus.SHARE_OUTCOME_UNKNOWN
    assert result.upload.entry_id == 815
    assert result.error_code == "ambiguous_mutation"


def test_backup_audit_reports_missing_unverified_mismatch_and_verified_entries(
    tmp_path: Path,
) -> None:
    index_store = IndexStore(tmp_path / "index.sqlite3")
    evidence_store = IntegrityEvidenceStore(tmp_path / "evidence.sqlite3")
    account_id = "42"
    workspace_id = 17
    root_folder_id = 9
    updated_at = "2025-01-01T00:00:00Z"

    def remote_entry(entry_id: int) -> dict[str, object]:
        return {
            "fileEntry": {
                "id": entry_id,
                "workspace_id": workspace_id,
                "file_size": entry_id,
                "updated_at": updated_at,
            }
        }

    remote_entries = {entry_id: remote_entry(entry_id) for entry_id in (10, 11, 12)}
    with index_store.scan(account_id, workspace_id, root_folder_id) as scan_id:
        index_store.add_entries(
            scan_id,
            [
                InventoryEntry(
                    entry_id=entry_id,
                    parent_id=root_folder_id,
                    name=f"file-{entry_id}.bin",
                    path=f"file-{entry_id}.bin",
                    kind="file",
                    size=entry_id,
                    remote_updated_at=updated_at,
                )
                for entry_id in remote_entries
            ],
        )

    trusted_hashes = {10: "a" * 64, 11: "b" * 64}
    for entry_id, digest in trusted_hashes.items():
        evidence_store.record_verification(
            IntegrityVerification(
                entry_id=entry_id,
                expected_sha256=digest,
                server_sha256=digest,
                status=IntegrityStatus.VERIFIED,
            ),
            account_id=account_id,
            workspace_id=workspace_id,
            remote_entry=remote_entries[entry_id],
        )

    client = Mock(spec=DrimeClient)
    client.get_logged_user.return_value = {"user": {"id": 42}}

    def get_file_entry(entry_id: int, *, workspace_id: int) -> dict[str, object]:
        assert workspace_id == 17
        if entry_id == 13:
            raise DrimeNotFoundError("entry missing")
        return remote_entries[entry_id]

    client.get_file_entry.side_effect = get_file_entry

    def verify_file_integrity(entry_id: int, expected_sha256: str) -> dict[str, object]:
        if entry_id == 10:
            return {"verified": True, "serverHash": expected_sha256}
        return {"verified": False, "serverHash": "c" * 64}

    client.verify_file_integrity.side_effect = verify_file_integrity
    report = BackupAuditWorkflow(
        client,
        _context(),
        index_store=index_store,
        evidence_store=evidence_store,
    ).run(BackupAuditRequest((10, 11, 12, 13)))

    assert report.inventory_available is True
    assert report.inventory_scan_id == 1
    assert report.inventory_entry_count == 3
    assert [item.status for item in report.items] == [
        BackupAuditStatus.VERIFIED,
        BackupAuditStatus.MISMATCH,
        BackupAuditStatus.UNVERIFIED,
        BackupAuditStatus.MISSING,
    ]
    assert report.counts == {
        "missing": 1,
        "unverified": 1,
        "mismatch": 1,
        "verified": 1,
    }
    assert report.items[0].in_inventory is True
    assert report.items[3].reason == "entry_not_found"
    assert [call.args[0] for call in client.verify_file_integrity.call_args_list] == [
        10,
        11,
    ]
    assert report.to_dict()["sample_count"] == 4


def test_backup_audit_enforces_read_policy_before_account_lookup(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    workflow = BackupAuditWorkflow(
        client,
        _context(allow_read=False),
        index_store=IndexStore(tmp_path / "index.sqlite3"),
        evidence_store=IntegrityEvidenceStore(tmp_path / "evidence.sqlite3"),
    )

    with pytest.raises(DrimePolicyError, match="read"):
        workflow.run(BackupAuditRequest((10,)))

    client.get_logged_user.assert_not_called()
    client.get_file_entry.assert_not_called()
    client.verify_file_integrity.assert_not_called()


def _cleanup_store(tmp_path: Path, client: Mock) -> IndexStore:
    store = IndexStore(tmp_path / "cleanup-index.sqlite3")
    updated_at = "2025-01-01T00:00:00Z"
    with store.scan("42", 17, 9) as scan_id:
        store.add_entries(
            scan_id,
            [
                InventoryEntry(
                    entry_id=901,
                    parent_id=9,
                    name="old.bin",
                    path="archive/old.bin",
                    kind="file",
                    size=10,
                    remote_updated_at=updated_at,
                )
            ],
        )
    client.get_logged_user.return_value = {"user": {"id": 42}}
    client.get_file_entry.return_value = {
        "fileEntry": {
            "id": 901,
            "workspace_id": 17,
            "parent_id": 9,
            "name": "old.bin",
            "type": "file",
            "file_size": 10,
            "updated_at": updated_at,
        }
    }
    return store


def test_cleanup_planning_is_read_only_and_binds_exact_inventory_entries(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    store = _cleanup_store(tmp_path, client)

    plan = CleanupPlanWorkflow(client, _context(), index_store=store).plan(
        CleanupPlanRequest((901,))
    )

    assert plan.inventory_scan_id == 1
    assert plan.items[0].entry_id == 901
    assert plan.items[0].path == "archive/old.bin"
    assert plan.to_dict()["authoritative"] is False
    assert plan.to_dict()["action"] == "move_to_trash"
    client.delete_file_entries.assert_not_called()
    client.get_file_entry.assert_called_once_with(901, workspace_id=17)


def test_cleanup_apply_requires_delete_policy_before_network_access(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    store = _cleanup_store(tmp_path, client)
    plan = CleanupPlanWorkflow(client, _context(), index_store=store).plan(
        CleanupPlanRequest((901,))
    )
    client.get_logged_user.reset_mock()
    client.get_file_entry.reset_mock()

    workflow = CleanupPlanWorkflow(
        client, _context(allow_delete=False), index_store=store
    )
    with pytest.raises(DrimePolicyError, match="delete"):
        workflow.apply(plan)

    client.get_logged_user.assert_not_called()
    client.get_file_entry.assert_not_called()
    client.delete_file_entries.assert_not_called()


def test_cleanup_apply_revalidates_then_moves_only_planned_ids_to_trash(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    store = _cleanup_store(tmp_path, client)
    workflow = CleanupPlanWorkflow(client, _context(), index_store=store)
    plan = workflow.plan(CleanupPlanRequest((901,)))
    client.get_logged_user.reset_mock()
    client.get_file_entry.reset_mock()

    result = workflow.apply(plan)

    assert result.status is CleanupApplyStatus.APPLIED
    assert result.entry_ids == (901,)
    client.delete_file_entries.assert_called_once_with(
        [901], delete_forever=False, workspace_id=17
    )


def test_cleanup_apply_rejects_stale_metadata_without_mutation(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    store = _cleanup_store(tmp_path, client)
    workflow = CleanupPlanWorkflow(client, _context(), index_store=store)
    plan = workflow.plan(CleanupPlanRequest((901,)))
    client.get_logged_user.reset_mock()
    client.get_file_entry.return_value["fileEntry"]["updated_at"] = (
        "2025-02-01T00:00:00Z"
    )

    result = workflow.apply(plan)

    assert result.status is CleanupApplyStatus.STALE
    assert result.error_code == "remote_entry_changed"
    client.delete_file_entries.assert_not_called()


def test_cleanup_apply_preserves_ambiguous_mutation_outcome(
    tmp_path: Path,
) -> None:
    client = Mock(spec=DrimeClient)
    store = _cleanup_store(tmp_path, client)
    workflow = CleanupPlanWorkflow(client, _context(), index_store=store)
    plan = workflow.plan(CleanupPlanRequest((901,)))
    client.delete_file_entries.side_effect = DrimeAmbiguousMutationError(
        "DELETE", "/file-entries"
    )

    result = workflow.apply(plan)

    assert result.status is CleanupApplyStatus.OUTCOME_UNKNOWN
    assert result.error_code == "ambiguous_mutation"
    client.delete_file_entries.assert_called_once()
