"""Tests for the Drime API CLI commands."""

import base64
import hashlib
import json
from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from pydrime.cli import main
from pydrime.cli.api_command_helpers import require_confirmation
from pydrime.exceptions import DrimeAPIError


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def api_client() -> Iterator[Mock]:
    with (
        patch(
            "pydrime.cli.api_command_helpers.config.is_configured",
            return_value=True,
        ),
        patch(
            "pydrime.cli.api_command_helpers.config.get_default_workspace",
            return_value=9,
        ),
        patch("pydrime.cli.api_command_helpers.DrimeClient") as client_class,
        patch("pydrime.cli.utility_commands.DrimeClient") as utility_client_class,
        patch("pydrime.cli.file_management_commands.DrimeClient") as file_client_class,
    ):
        client = Mock()
        client_class.return_value = client
        utility_client_class.return_value = client
        file_client_class.return_value = client
        yield client


def test_user_workspace_and_notifications_commands(runner, api_client):
    user_response = {
        "user": {
            "id": 15843,
            "email": "user@example.com",
            "display_name": "John Doe",
            "first_name": "John",
            "last_name": "Doe",
        },
        "status": "success",
    }
    api_client.get_logged_user.return_value = user_response
    result = runner.invoke(main, ["--json", "whoami"])
    assert result.exit_code == 0
    assert json.loads(result.output)["data"] == user_response

    api_client.get_workspace.return_value = {"id": 7, "name": "Team"}
    result = runner.invoke(main, ["--json", "workspace", "show", "7"])
    assert result.exit_code == 0
    assert '"name": "Team"' in result.output
    api_client.get_workspace.assert_called_once_with(7)

    api_client.create_workspace.return_value = {"id": 8, "name": "New"}
    result = runner.invoke(main, ["workspace", "create", "New"])
    assert result.exit_code == 0
    api_client.create_workspace.assert_called_once_with("New")

    api_client.update_workspace.return_value = {"id": 8, "name": "Renamed"}
    result = runner.invoke(main, ["workspace", "rename", "8", "Renamed"])
    assert result.exit_code == 0
    api_client.update_workspace.assert_called_once_with(8, "Renamed")

    api_client.get_workspace_roles.return_value = {
        "pagination": {"data": [{"id": 1, "name": "owner"}]}
    }
    result = runner.invoke(main, ["workspace", "roles"])
    assert result.exit_code == 0
    assert "owner" in result.output

    notification_response = {
        "pagination": {
            "current_page": 3,
            "data": [
                {
                    "id": "abc123",
                    "type": "file_shared",
                    "data": {
                        "file_name": "document.pdf",
                        "shared_by": "colleague@example.com",
                    },
                    "read_at": None,
                    "created_at": "2025-01-15T10:30:00.000000Z",
                }
            ],
            "last_page": 3,
            "per_page": 25,
            "total": 1,
        }
    }
    api_client.get_notifications.return_value = notification_response
    result = runner.invoke(main, ["notifications", "--per-page", "25", "--page", "3"])
    assert result.exit_code == 0
    assert "file_shared" in result.output
    assert "document.pdf" in result.output
    assert '"file_name":"document.pdf"' in result.output
    api_client.get_notifications.assert_called_with(25, 3)

    result = runner.invoke(
        main, ["--json", "notifications", "--per-page", "25", "--page", "3"]
    )
    assert result.exit_code == 0
    assert json.loads(result.output)["data"] == notification_response


def test_whoami_human_output_uses_display_name(runner, api_client):
    api_client.get_logged_user.return_value = {
        "user": {
            "id": 15843,
            "email": "user@example.com",
            "display_name": "John Doe",
        },
        "status": "success",
    }

    result = runner.invoke(main, ["whoami"])

    assert result.exit_code == 0
    assert "John Doe" in result.output
    assert "user@example.com" in result.output


@pytest.mark.parametrize(
    ("user", "expected_name"),
    [
        ({"display_name": None, "first_name": "Jane", "last_name": "Doe"}, "Jane Doe"),
        ({"display_name": "", "username": "jdoe"}, "jdoe"),
        ({"email": "user@example.com"}, "user@example.com"),
    ],
)
def test_whoami_human_output_name_fallbacks(runner, api_client, user, expected_name):
    api_client.get_logged_user.return_value = {"user": user}

    result = runner.invoke(main, ["whoami"])

    assert result.exit_code == 0
    assert expected_name in result.output


def test_whoami_malformed_response_keeps_warning(runner, api_client):
    api_client.get_logged_user.return_value = {"user": []}

    result = runner.invoke(main, ["whoami"])

    assert result.exit_code == 0
    assert "Unexpected user response format" in result.output


def test_notifications_supports_legacy_top_level_data(runner, api_client):
    api_client.get_notifications.return_value = {
        "data": [{"id": "old-1", "type": "legacy", "data": {"message": "Updated"}}]
    }

    result = runner.invoke(main, ["notifications"])

    assert result.exit_code == 0
    assert "legacy" in result.output
    assert "Updated" in result.output


def test_notifications_empty_pagination_reports_no_notifications(runner, api_client):
    api_client.get_notifications.return_value = {"pagination": {"data": []}}

    result = runner.invoke(main, ["notifications"])

    assert result.exit_code == 0
    assert "No notifications found" in result.output


def test_notifications_malformed_pagination_reports_unexpected_response(
    runner, api_client
):
    api_client.get_notifications.return_value = {"pagination": {"data": "invalid"}}

    result = runner.invoke(main, ["notifications"])

    assert result.exit_code == 0
    assert "Unexpected notifications response format" in result.output
    assert '"data": "invalid"' in result.output


def test_workspace_delete_confirmation_and_yes(runner, api_client):
    result = runner.invoke(main, ["workspace", "delete", "4"])
    assert result.exit_code == 1
    assert "--yes is required" in result.output
    api_client.delete_workspace.assert_not_called()

    api_client.delete_workspace.return_value = {"status": "deleted"}
    result = runner.invoke(main, ["--json", "workspace", "delete", "4", "--yes"])
    assert result.exit_code == 0
    assert '"status": "deleted"' in result.output
    api_client.delete_workspace.assert_called_once_with(4)


def test_interactive_confirmation_defaults_to_no(monkeypatch):
    stdin = Mock()
    stdin.isatty.return_value = True
    confirm = Mock(return_value=False)
    monkeypatch.setattr("pydrime.cli.api_command_helpers.sys.stdin", stdin)
    monkeypatch.setattr("pydrime.cli.api_command_helpers.click.confirm", confirm)

    assert not require_confirmation(Mock(), Mock(), False, "Delete?", "delete")
    confirm.assert_called_once_with("Delete?", default=False)


def test_workspace_api_error_exits_nonzero(runner, api_client):
    api_client.get_workspace.side_effect = DrimeAPIError("Access denied")

    result = runner.invoke(main, ["workspace", "show", "4"])

    assert result.exit_code == 1
    assert "Access denied" in result.output


def test_workspace_avatar_encodes_image_data_url(runner, api_client, tmp_path):
    image = tmp_path / "avatar.png"
    image.write_bytes(b"png image bytes")
    api_client.upload_workspace_avatar.return_value = {"status": "ok"}

    result = runner.invoke(main, ["workspace", "avatar", "6", str(image)])

    assert result.exit_code == 0
    expected_url = (
        f"data:image/png;base64,{base64.b64encode(image.read_bytes()).decode('ascii')}"
    )
    api_client.upload_workspace_avatar.assert_called_once_with(6, expected_url)


def test_workspace_files_and_usage_use_workspace_context(runner, api_client):
    api_client.get_workspace_file_stats.return_value = {"files": 12, "size": 500}
    result = runner.invoke(main, ["--json", "workspace", "stats"])
    assert result.exit_code == 0
    api_client.get_workspace_file_stats.assert_called_once_with(9)

    api_client.get_space_usage.return_value = {"used": 100, "available": 300}
    result = runner.invoke(main, ["usage"])
    assert result.exit_code == 0
    assert "Total: 400 B" in result.output
    assert "Usage: 25.0%" in result.output
    api_client.get_space_usage.assert_called_once_with(workspace_id=9)


def test_file_commands_and_streamed_hashes(runner, api_client, tmp_path):
    api_client.update_file_entry.return_value = {"id": 10, "name": "renamed"}
    result = runner.invoke(main, ["--json", "update-entry", "10", "--name", "renamed"])
    assert result.exit_code == 0
    api_client.update_file_entry.assert_called_once_with(
        10, name="renamed", description=None, workspace_id=9
    )

    api_client.set_file_metadata.return_value = {"status": "updated"}
    result = runner.invoke(
        main,
        [
            "--json",
            "file",
            "metadata",
            "10",
            "--last-modified",
            "123",
            "--exif-json",
            '{"camera":"x"}',
        ],
    )
    assert result.exit_code == 0
    api_client.set_file_metadata.assert_called_once_with(
        10,
        last_modified=123,
        exif_data={"camera": "x"},
        live_photo_cid=None,
    )

    api_client.move_file_entries.return_value = {"status": "moved"}
    result = runner.invoke(main, ["--json", "mv", "10", "20"])
    assert result.exit_code == 0
    api_client.move_file_entries.assert_called_once_with(
        [10], destination_id=20, workspace_id=9
    )

    api_client.duplicate_file_entries.return_value = {"status": "copied"}
    result = runner.invoke(main, ["--json", "cp", "10", "11", "20"])
    assert result.exit_code == 0
    api_client.duplicate_file_entries.assert_called_once_with(
        [10, 11], destination_id=20, workspace_id=9
    )

    api_client.restore_file_entries.return_value = {"status": "restored"}
    result = runner.invoke(main, ["--json", "restore", "10", "11"])
    assert result.exit_code == 0
    api_client.restore_file_entries.assert_called_once_with([10, 11])

    local_file = tmp_path / "content.bin"
    local_file.write_bytes(b"content" * 1024)
    expected_hash = hashlib.sha256(local_file.read_bytes()).hexdigest()
    api_client.check_file_hash.return_value = {"exists": True}
    result = runner.invoke(main, ["--json", "file", "hash-check", str(local_file)])
    assert result.exit_code == 0
    api_client.check_file_hash.assert_called_once_with(expected_hash, 9)

    api_client.verify_file_integrity.return_value = {
        "status": "success",
        "verified": True,
        "serverHash": expected_hash,
    }
    result = runner.invoke(
        main, ["--json", "file", "verify-integrity", "10", "--file", str(local_file)]
    )
    assert result.exit_code == 0
    file_payload = json.loads(result.output)
    assert file_payload["ok"] is True
    assert file_payload["data"]["status"] == "verified"
    assert file_payload["data"]["entry_id"] == 10
    assert file_payload["data"]["expected_sha256"] == expected_hash
    assert file_payload["data"]["server_sha256"] == expected_hash
    api_client.verify_file_integrity.assert_called_once_with(10, expected_hash)

    api_client.verify_file_integrity.reset_mock()
    result = runner.invoke(
        main,
        ["--json", "file", "verify-integrity", "10", "--sha256", expected_hash],
    )
    assert result.exit_code == 0
    assert json.loads(result.output)["data"]["status"] == "verified"
    api_client.verify_file_integrity.assert_called_once_with(10, expected_hash)


def test_verify_integrity_mismatch_json_preserves_semantic_data(runner, api_client):
    expected_hash = "a" * 64
    server_hash = "b" * 64
    api_client.verify_file_integrity.return_value = {
        "status": "success",
        "verified": False,
        "serverHash": server_hash,
    }

    result = runner.invoke(
        main,
        ["--json", "file", "verify-integrity", "10", "--sha256", expected_hash],
    )

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["data"]["status"] == "mismatch"
    assert payload["data"]["entry_id"] == 10
    assert payload["data"]["expected_sha256"] == expected_hash
    assert payload["data"]["server_sha256"] == server_hash
    assert result.output.strip().endswith("}")


def test_verify_integrity_unverified_json_preserves_reason(runner, api_client):
    expected_hash = "a" * 64
    api_client.verify_file_integrity.return_value = {
        "status": "success",
        "verified": True,
    }

    result = runner.invoke(
        main,
        ["--json", "file", "verify-integrity", "10", "--sha256", expected_hash],
    )

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["data"]["status"] == "unverified"
    assert payload["data"]["reason"] is not None


def test_verify_integrity_human_negative_results(runner, api_client):
    expected_hash = "a" * 64
    server_hash = "b" * 64
    api_client.verify_file_integrity.return_value = {
        "status": "success",
        "verified": False,
        "serverHash": server_hash,
    }

    mismatch = runner.invoke(
        main,
        ["file", "verify-integrity", "10", "--sha256", expected_hash],
    )

    assert mismatch.exit_code == 1
    assert "Integrity mismatch" in mismatch.output
    assert expected_hash in mismatch.output
    assert server_hash in mismatch.output

    api_client.verify_file_integrity.return_value = {"verified": True}
    unverified = runner.invoke(
        main,
        ["file", "verify-integrity", "10", "--sha256", expected_hash],
    )

    assert unverified.exit_code == 1
    assert "Integrity could not be verified" in unverified.output
    assert "Reason:" in unverified.output


def test_verify_integrity_requires_exactly_one_input(runner, api_client, tmp_path):
    local_file = tmp_path / "content.bin"
    local_file.write_bytes(b"content")

    missing = runner.invoke(main, ["file", "verify-integrity", "10"])
    both = runner.invoke(
        main,
        [
            "file",
            "verify-integrity",
            "10",
            "--file",
            str(local_file),
            "--sha256",
            "a" * 64,
        ],
    )

    assert missing.exit_code == 1
    assert both.exit_code == 1
    api_client.verify_file_integrity.assert_not_called()


def test_extract_rejects_password_prompt_in_json_mode(runner, api_client):
    result = runner.invoke(
        main,
        ["--json", "file", "extract", "10", "--parent", "0", "--password"],
        input="archive-secret\n",
    )
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "interaction_required"
    assert "archive-secret" not in result.output
    api_client.extract_archive.assert_not_called()


def test_remaining_file_api_commands(runner, api_client):
    api_client.get_folder_count.return_value = 5
    result = runner.invoke(main, ["--json", "folder", "count", "20"])
    assert result.exit_code == 0
    assert '"count": 5' in result.output
    api_client.get_folder_count.assert_called_once_with(20)

    api_client.get_folder_path.return_value = {"path": [{"id": 20, "name": "Docs"}]}
    result = runner.invoke(main, ["--json", "folder", "path", "opaque-hash"])
    assert result.exit_code == 0
    api_client.get_folder_path.assert_called_once_with("opaque-hash")

    api_client.get_available_name.return_value = "report (1).pdf"
    result = runner.invoke(
        main,
        ["--json", "folder", "available-name", "report.pdf", "--parent", "20"],
    )
    assert result.exit_code == 0
    assert '"name": "report (1).pdf"' in result.output
    api_client.get_available_name.assert_called_once_with(
        "report.pdf", parent_id=20, workspace_id=9
    )

    api_client.get_file_tags.return_value = {"data": [{"id": 2, "name": "work"}]}
    result = runner.invoke(main, ["--json", "file", "tags", "work"])
    assert result.exit_code == 0
    api_client.get_file_tags.assert_called_once_with("work")

    api_client.get_file_backup_history.return_value = {"data": []}
    result = runner.invoke(main, ["--json", "file", "backups", "10"])
    assert result.exit_code == 0
    api_client.get_file_backup_history.assert_called_once_with(10, 9)

    api_client.convert_file.return_value = {"status": "queued"}
    result = runner.invoke(
        main,
        [
            "--json",
            "file",
            "convert",
            "--url",
            "https://example.test/a",
            "--filename",
            "a.doc",
            "--format",
            "pdf",
        ],
    )
    assert result.exit_code == 0
    api_client.convert_file.assert_called_once_with(
        "https://example.test/a", "a.doc", "pdf", 9
    )


def test_cd_parent_uses_the_default_nonzero_workspace(runner, api_client, monkeypatch):
    monkeypatch.setattr(
        "pydrime.cli.utility_commands.config.get_current_folder",
        Mock(return_value=123),
    )
    monkeypatch.setattr(
        "pydrime.cli.utility_commands.config.save_current_folder", Mock()
    )
    api_client.get_folder_info.return_value = {"parent_id": 22}
    api_client.get_file_entries.return_value = {"data": []}

    result = runner.invoke(main, ["cd", ".."])

    assert result.exit_code == 0
    api_client.get_folder_info.assert_called_once_with(123, workspace_id=9)
    api_client.get_file_entries.assert_not_called()


def test_listing_uses_the_default_nonzero_workspace(runner, api_client, monkeypatch):
    monkeypatch.setattr(
        "pydrime.cli.list_commands.DrimeClient", Mock(return_value=api_client)
    )
    api_client.get_file_entries.return_value = {"data": []}

    result = runner.invoke(main, ["--json", "ls"])

    assert result.exit_code == 0
    assert api_client.get_file_entries.call_args.kwargs["workspace_id"] == 9


def test_download_uses_the_default_nonzero_workspace(runner, api_client, monkeypatch):
    monkeypatch.setattr(
        "pydrime.cli.download_command.DrimeClient", Mock(return_value=api_client)
    )
    api_client.resolve_entry_identifier.return_value = 10
    api_client.get_file_entries.return_value = {
        "data": [
            {
                "id": 10,
                "name": "report.txt",
                "type": "file",
                "hash": "opaque-address",
            }
        ]
    }

    result = runner.invoke(main, ["--json", "download", "10", "--no-progress"])

    assert result.exit_code == 0
    assert api_client.resolve_entry_identifier.call_args.kwargs["workspace_id"] == 9
    assert api_client.get_file_entries.call_args.kwargs["workspace_id"] == 9
    assert api_client.download_file.call_args.kwargs["workspace_id"] == 9


def test_rm_empty_trash_and_noninteractive_safety(runner, api_client):
    result = runner.invoke(main, ["rm", "--empty-trash"])
    assert result.exit_code == 1
    assert "--yes is required" in result.output
    api_client.delete_file_entries.return_value = {"status": "ok"}
    api_client.delete_file_entries.assert_not_called()

    result = runner.invoke(main, ["--json", "rm", "--empty-trash", "--yes"])
    assert result.exit_code == 0
    api_client.delete_file_entries.assert_called_once_with(
        [], delete_forever=True, workspace_id=9, empty_trash=True
    )


def test_verify_integrity_reports_local_file_error(
    runner, api_client, tmp_path, monkeypatch
):
    local_file = tmp_path / "content.bin"
    local_file.write_bytes(b"content")
    error = OSError("read failed")
    monkeypatch.setattr("pydrime.integrity.sha256_file", Mock(side_effect=error))

    result = runner.invoke(
        main, ["--json", "file", "verify-integrity", "10", "--file", str(local_file)]
    )

    assert result.exit_code == 1
    assert "read failed" in result.output
    api_client.verify_file_integrity.assert_not_called()


@pytest.mark.parametrize(
    ("options", "name", "description"),
    [
        (["--name", "renamed"], "renamed", None),
        (["--description", "updated"], None, "updated"),
        (["--name", "renamed", "--description", "updated"], "renamed", "updated"),
    ],
)
def test_update_entry_field_combinations(
    runner, api_client, options, name, description
):
    api_client.update_file_entry.return_value = {"id": 10}

    result = runner.invoke(main, ["--json", "update-entry", "10", *options])

    assert result.exit_code == 0
    api_client.update_file_entry.assert_called_once_with(
        10, name=name, description=description, workspace_id=9
    )
    assert json.loads(result.output)["ok"] is True


def test_update_entry_resolves_name_identifier(runner, api_client):
    api_client.resolve_entry_identifier.return_value = 10
    api_client.update_file_entry.return_value = {"id": 10}

    with (
        patch(
            "pydrime.cli.files_api_commands.config.get_current_folder", return_value=42
        ),
        patch("pydrime.cli.files_api_commands.get_root_folder_id", return_value=None),
    ):
        result = runner.invoke(
            main,
            ["--json", "update-entry", "report.txt", "--description", "Updated"],
        )

    assert result.exit_code == 0
    api_client.resolve_entry_identifier.assert_called_once_with(
        identifier="report.txt", parent_id=42, workspace_id=9
    )
    api_client.update_file_entry.assert_called_once_with(
        10, name=None, description="Updated", workspace_id=9
    )


def test_update_entry_requires_an_update_field(runner, api_client):
    result = runner.invoke(main, ["update-entry", "10"])

    assert result.exit_code == 2
    assert "Provide at least one of --name or --description" in result.output
    api_client.update_file_entry.assert_not_called()


def test_update_entry_api_error_uses_json_error_envelope(runner, api_client):
    api_client.update_file_entry.side_effect = DrimeAPIError("Access denied")

    result = runner.invoke(
        main,
        ["--json", "update-entry", "10", "--description", "Updated"],
    )

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["error"]["message"] == "Access denied"
