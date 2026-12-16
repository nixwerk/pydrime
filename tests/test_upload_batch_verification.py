"""Tests for bounded per-file upload verification."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from pydrime import (
    DrimeClient,
    IntegrityEvidenceStore,
    IntegrityStatus,
    VerifiedUploadService,
)
from pydrime.cli import main
from pydrime.exceptions import DrimeAPIError
from pydrime.verified_upload import VerifiedUploadStatus


def _create_files(tmp_path: Path, names: tuple[str, ...]) -> list[tuple[Path, str]]:
    files = []
    for index, name in enumerate(names):
        file_path = tmp_path / name
        file_path.write_bytes(f"content-{index}".encode())
        files.append((file_path, name))
    return files


def test_upload_batch_reports_all_per_file_outcomes_and_exact_ids(
    tmp_path: Path,
) -> None:
    files = _create_files(
        tmp_path,
        ("verified.bin", "mismatch.bin", "unavailable.bin", "error.bin", "failed.bin"),
    )
    entry_ids = {
        "verified.bin": 101,
        "mismatch.bin": 102,
        "unavailable.bin": 103,
        "error.bin": 104,
    }
    client = Mock(spec=DrimeClient)

    def upload_file(*, file_path: Path, **_kwargs: object) -> dict[str, object]:
        if file_path.name == "failed.bin":
            raise DrimeAPIError("upload failed with private request details")
        return {"fileEntry": {"id": entry_ids[file_path.name]}}

    def verify_entry(entry_id: int, expected_sha256: str) -> dict[str, object]:
        if entry_id == 101:
            return {"verified": True, "serverHash": expected_sha256}
        if entry_id == 102:
            return {"verified": False, "serverHash": "f" * 64}
        if entry_id == 103:
            return {"verified": True}
        raise DrimeAPIError("verification URL contains private details")

    client.upload_file.side_effect = upload_file
    client.verify_file_integrity.side_effect = verify_entry

    outcomes = VerifiedUploadService(client).upload_batch(files, workspace_id=8)

    assert [outcome.status for outcome in outcomes] == [
        VerifiedUploadStatus.VERIFIED,
        VerifiedUploadStatus.MISMATCH,
        VerifiedUploadStatus.VERIFICATION_UNAVAILABLE,
        VerifiedUploadStatus.VERIFICATION_UNAVAILABLE,
        VerifiedUploadStatus.UPLOAD_FAILED,
    ]
    assert [outcome.relative_path for outcome in outcomes] == [
        name for _, name in files
    ]
    assert [outcome.entry_id for outcome in outcomes] == [101, 102, 103, 104, None]
    assert [outcome.upload_succeeded for outcome in outcomes] == [
        True,
        True,
        True,
        True,
        False,
    ]
    assert outcomes[0].verification_status == IntegrityStatus.VERIFIED.value
    assert outcomes[1].verification_status == IntegrityStatus.MISMATCH.value
    assert outcomes[2].verification_status == IntegrityStatus.UNVERIFIED.value
    assert outcomes[3].verification_status == "error"
    assert outcomes[3].reason == "Integrity verification request failed after upload."
    assert "private" not in outcomes[3].reason
    assert outcomes[4].verification_status == "not_attempted"
    assert "private" not in outcomes[4].reason
    assert [call.args[0] for call in client.verify_file_integrity.call_args_list] == [
        101,
        102,
        103,
        104,
    ]
    client.delete_file_entries.assert_not_called()


def test_upload_batch_bounds_workers_and_preserves_input_order(tmp_path: Path) -> None:
    files = _create_files(tmp_path, tuple(f"{index}.bin" for index in range(6)))
    client = Mock(spec=DrimeClient)
    lock = threading.Lock()
    active = 0
    maximum_active = 0

    def upload_file(*, file_path: Path, **_kwargs: object) -> dict[str, object]:
        nonlocal active, maximum_active
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return {"fileEntry": {"id": int(file_path.stem) + 1}}

    client.upload_file.side_effect = upload_file
    client.verify_file_integrity.side_effect = lambda entry_id, expected: {
        "verified": True,
        "serverHash": expected,
    }

    outcomes = VerifiedUploadService(client).upload_batch(files, max_workers=2)

    assert maximum_active == 2
    assert [outcome.relative_path for outcome in outcomes] == [
        name for _, name in files
    ]
    assert [outcome.entry_id for outcome in outcomes] == list(range(1, 7))
    assert all(outcome.status is VerifiedUploadStatus.VERIFIED for outcome in outcomes)


@pytest.mark.parametrize("workers", [0, 9, True])
def test_upload_batch_rejects_unbounded_worker_counts(
    tmp_path: Path, workers: int
) -> None:
    files = _create_files(tmp_path, ("file.bin",))
    client = Mock(spec=DrimeClient)

    with pytest.raises(ValueError, match="max_workers"):
        VerifiedUploadService(client).upload_batch(files, max_workers=workers)

    client.upload_file.assert_not_called()


def test_upload_batch_rejects_invalid_file_request(tmp_path: Path) -> None:
    client = Mock(spec=DrimeClient)

    with pytest.raises(ValueError, match="relative path"):
        VerifiedUploadService(client).upload_batch([(tmp_path / "file.bin", " ")])

    client.upload_file.assert_not_called()


def test_cli_verified_service_uses_authenticated_account_for_evidence(
    tmp_path: Path,
) -> None:
    from pydrime.cli.upload_command import _create_verified_upload_service

    content = b"authenticated evidence"
    expected = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "authenticated.bin"
    file_path.write_bytes(content)
    remote_entry = {
        "fileEntry": {
            "id": 800,
            "workspace_id": 9,
            "file_size": len(content),
            "updated_at": "2025-02-01T00:00:00Z",
        }
    }
    client = Mock(spec=DrimeClient)
    client.get_logged_user.return_value = {"user": {"id": 47}}
    client.upload_file.return_value = {"fileEntry": {"id": 800}}
    client.verify_file_integrity.return_value = {
        "verified": True,
        "serverHash": expected,
    }
    client.get_file_entry.return_value = remote_entry
    store = IntegrityEvidenceStore(tmp_path / "cli-evidence.sqlite3")

    with patch("pydrime.cli.upload_command.IntegrityEvidenceStore", return_value=store):
        service = _create_verified_upload_service(client)
        result = service.upload_file(file_path, workspace_id=9)

    assert result.evidence_persisted is True
    assert store.get_trusted("47", 9, 800, remote_entry) is not None
    client.get_logged_user.assert_called_once_with()


def test_directory_cli_emits_deterministic_partial_verification_result(
    tmp_path: Path,
) -> None:
    source = tmp_path / "collection"
    source.mkdir()
    first_file = source / "a.bin"
    second_file = source / "b.bin"
    first_file.write_bytes(b"first")
    second_file.write_bytes(b"second")
    first_sha256 = hashlib.sha256(b"first").hexdigest()
    client = Mock(spec=DrimeClient)
    client.upload_file.side_effect = [
        {"fileEntry": {"id": 201}},
        {"fileEntry": {"id": 202}},
    ]
    client.verify_file_integrity.side_effect = [
        {"verified": True, "serverHash": first_sha256},
        {"verified": False, "serverHash": "e" * 64},
    ]
    client.get_logged_user.return_value = {"user": {"id": 47}}
    remote_entries = {
        201: {
            "fileEntry": {
                "id": 201,
                "workspace_id": 0,
                "file_size": len(b"first"),
                "updated_at": "2025-02-01T00:00:00Z",
            }
        },
        202: {
            "fileEntry": {
                "id": 202,
                "workspace_id": 0,
                "file_size": len(b"second"),
                "updated_at": "2025-02-02T00:00:00Z",
            }
        },
    }
    client.get_file_entry.side_effect = lambda entry_id, workspace_id: remote_entries[
        entry_id
    ]
    evidence_store = IntegrityEvidenceStore(tmp_path / "directory-evidence.sqlite3")
    duplicate_handler = Mock()
    duplicate_handler.files_to_skip = set()
    duplicate_handler.rename_map = {}
    duplicate_handler.force_upload_paths = set()
    duplicate_handler.apply_renames.side_effect = lambda path: path

    with (
        patch("pydrime.cli.upload_command.DrimeClient", return_value=client),
        patch(
            "pydrime.cli.upload_command.IntegrityEvidenceStore",
            return_value=evidence_store,
        ),
        patch("pydrime.auth.config") as auth_config,
        patch("pydrime.cli.upload_command.config") as cli_config,
        patch(
            "pydrime.cli.upload_command.DuplicateHandler",
            return_value=duplicate_handler,
        ),
        patch(
            "pydrime.cli.upload_command.format_workspace_display",
            return_value=("Personal", None),
        ),
        patch(
            "pydrime.cli.upload_command.get_folder_display_name",
            return_value=("/", None),
        ),
        patch("pydrime.cli.upload_command.get_root_folder_id", return_value=None),
    ):
        auth_config.is_configured.return_value = True
        auth_config.api_key = "offline-test-key"
        cli_config.is_configured.return_value = True
        cli_config.get_default_workspace.return_value = 0
        cli_config.get_current_folder.return_value = None
        result = CliRunner().invoke(
            main,
            [
                "--json",
                "upload",
                str(source),
                "--verify-integrity",
                "--on-duplicate",
                "skip",
            ],
        )

    assert result.exit_code == 1, result.output
    payload = json.loads(result.output)
    assert payload["schema"] == "pydrime.cli.v1"
    assert payload["ok"] is False
    assert payload["data"]["success"] == 1
    assert payload["data"]["uploaded"] == 2
    assert payload["data"]["failed"] == 1
    assert payload["data"]["mismatch"] == 1
    assert [record["entry_id"] for record in payload["data"]["files"]] == [201, 202]
    assert [record["status"] for record in payload["data"]["files"]] == [
        "verified",
        "mismatch",
    ]
    assert [record["evidence_persisted"] for record in payload["data"]["files"]] == [
        True,
        True,
    ]
    assert evidence_store.get("47", 0, 201).trusted is True
    assert evidence_store.get("47", 0, 202).status is IntegrityStatus.MISMATCH
    assert [call.args[0] for call in client.verify_file_integrity.call_args_list] == [
        201,
        202,
    ]
    client.delete_file_entries.assert_not_called()
