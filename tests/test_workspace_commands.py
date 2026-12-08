"""Tests for the workspace command group."""

import base64
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from pydrime.cli import main, workspace_commands
from pydrime.exceptions import DrimeAPIError


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def api_client(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    monkeypatch.setattr(
        workspace_commands,
        "require_api_client",
        Mock(return_value=client),
    )
    monkeypatch.setattr(
        workspace_commands.config, "is_configured", Mock(return_value=True)
    )
    monkeypatch.setattr(
        workspace_commands.config, "get_default_workspace", Mock(return_value=None)
    )
    monkeypatch.setattr(workspace_commands.config, "save_default_workspace", Mock())
    monkeypatch.setattr(workspace_commands.config, "save_current_folder", Mock())
    return client


def test_workspace_command_help_and_root_registration(runner: CliRunner) -> None:
    root = runner.invoke(main, ["--help"])
    assert root.exit_code == 0
    assert "workspace" in root.output
    assert "\n  workspaces " not in root.output
    assert "workspace-get" not in root.output
    assert "workspace-create" not in root.output

    group = runner.invoke(main, ["workspace", "--help"])
    assert group.exit_code == 0
    for command in (
        "list",
        "use",
        "show",
        "create",
        "rename",
        "delete",
        "avatar",
        "roles",
        "stats",
    ):
        assert command in group.output


def test_current_personal_workspace_does_not_call_api(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = None

    result = runner.invoke(main, ["workspace"])

    assert result.exit_code == 0
    assert "Current workspace: Personal (0)" in result.output
    workspace_commands.require_api_client.assert_not_called()


def test_current_team_workspace_shows_resolved_name_and_json(
    runner: CliRunner, api_client: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 1873
    monkeypatch.setattr(
        workspace_commands, "get_workspace_name", Mock(return_value="Research")
    )

    result = runner.invoke(main, ["workspace"])
    assert result.exit_code == 0
    assert "Current workspace: Research (1873)" in result.output

    result = runner.invoke(main, ["--json", "workspace"])
    assert result.exit_code == 0
    assert '"id": 1873' in result.output
    assert '"name": "Research"' in result.output
    assert '"personal": false' in result.output


def test_current_team_workspace_falls_back_to_id_on_api_error(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 1873
    api_client.get_workspaces.side_effect = DrimeAPIError("offline")

    result = runner.invoke(main, ["workspace"])

    assert result.exit_code == 0
    assert "Current workspace: 1873" in result.output


def test_workspace_list_is_null_safe_and_includes_default_marker(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 17
    api_client.get_workspaces.return_value = {
        "workspaces": [
            {
                "id": 17,
                "name": "Research",
                "currentUser": None,
                "owner": None,
                "members_count": 3,
            },
            None,
            {"id": 18, "name": "Other", "currentUser": "invalid", "owner": []},
        ],
        "status": "success",
    }

    result = runner.invoke(main, ["workspace", "list"])

    assert result.exit_code == 0
    assert "Research" in result.output
    assert "Other" in result.output
    assert "members" in result.output
    assert "Personal" in result.output


def test_workspace_list_preserves_raw_json(runner: CliRunner, api_client: Mock) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}],
        "status": "success",
    }

    result = runner.invoke(main, ["--json", "workspace", "list"])

    assert result.exit_code == 0
    assert '"workspaces"' in result.output
    assert '"status": "success"' in result.output
    assert '"Personal"' not in result.output


def test_workspace_list_reports_malformed_top_level_response(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {"workspaces": None}

    result = runner.invoke(main, ["workspace", "list"])

    assert result.exit_code == 0
    assert "Unexpected workspaces response format" in result.output


def test_workspace_use_resolves_name_and_resets_folder(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }

    result = runner.invoke(main, ["workspace", "use", "research"])

    assert result.exit_code == 0
    assert "Using workspace: Research (17)" in result.output
    api_client.get_workspaces.assert_called_once_with()
    workspace_commands.config.save_default_workspace.assert_called_once_with(17)
    workspace_commands.config.save_current_folder.assert_called_once_with(None)


def test_workspace_use_does_not_reset_folder_for_current_workspace(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 17
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }

    result = runner.invoke(main, ["workspace", "use", "17"])

    assert result.exit_code == 0
    workspace_commands.config.save_default_workspace.assert_called_once_with(17)
    workspace_commands.config.save_current_folder.assert_not_called()
    api_client.get_workspaces.assert_called_once_with()


def test_workspace_use_personal_alias_needs_no_api(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 17

    result = runner.invoke(main, ["workspace", "use", "personal"])

    assert result.exit_code == 0
    assert "Using workspace: Personal (0)" in result.output
    workspace_commands.require_api_client.assert_not_called()
    workspace_commands.config.save_default_workspace.assert_called_once_with(None)
    workspace_commands.config.save_current_folder.assert_called_once_with(None)


def test_workspace_use_rejects_ambiguous_names(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [
            {"id": 17, "name": "Research"},
            {"id": 42, "name": "RESEARCH"},
        ]
    }

    result = runner.invoke(main, ["workspace", "use", "Research"])

    assert result.exit_code == 1
    assert "ambiguous" in result.output
    assert "17, 42" in result.output
    workspace_commands.config.save_default_workspace.assert_not_called()


def test_workspace_use_handles_casefolded_name_and_malformed_rows(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [None, {"id": 17, "name": "Straße"}]
    }

    result = runner.invoke(main, ["workspace", "use", "STRASSE"])

    assert result.exit_code == 0
    assert "Straße (17)" in result.output


def test_workspace_use_rejects_malformed_list(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {"workspaces": "invalid"}

    result = runner.invoke(main, ["workspace", "use", "Research"])

    assert result.exit_code == 1
    assert "Could not retrieve workspaces" in result.output


def test_workspace_show_unwraps_documented_response(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspace.return_value = {
        "workspace": {
            "id": 7,
            "name": "Team",
            "members_count": 3,
            "currentUser": {"role_name": "Workspace Owner"},
        },
        "status": "success",
    }

    result = runner.invoke(main, ["workspace", "show", "7"])

    assert result.exit_code == 0
    assert "Team" in result.output
    assert "Workspace Owner" in result.output
    assert "{'id':" not in result.output
    api_client.get_workspace.assert_called_once_with(7)


def test_workspace_show_preserves_raw_json_and_personal_is_local(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspace.return_value = {
        "workspace": {"id": 7, "name": "Team"},
        "status": "success",
    }

    result = runner.invoke(main, ["--json", "workspace", "show", "7"])
    assert result.exit_code == 0
    assert '"workspace"' in result.output
    assert '"status": "success"' in result.output

    result = runner.invoke(main, ["workspace", "show", "personal"])
    assert result.exit_code == 0
    assert "Personal" in result.output
    api_client.get_workspace.assert_called_once_with(7)


def test_workspace_create_uses_wrapped_response(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.create_workspace.return_value = {
        "workspace": {"id": 1874, "name": "Research"},
        "status": "success",
    }

    result = runner.invoke(main, ["workspace", "create", "Research"])

    assert result.exit_code == 0
    assert "Created workspace: Research (1874)" in result.output


def test_workspace_rename_resolves_name_and_rejects_personal(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }
    api_client.update_workspace.return_value = {
        "workspace": {"id": 17, "name": "Research Team"},
        "status": "success",
    }

    result = runner.invoke(main, ["workspace", "rename", "Research", "Research Team"])

    assert result.exit_code == 0
    assert "Renamed workspace: Research Team (17)" in result.output
    api_client.update_workspace.assert_called_once_with(17, "Research Team")

    result = runner.invoke(main, ["workspace", "rename", "personal", "Nope"])
    assert result.exit_code == 1
    assert "cannot be renamed" in result.output
    api_client.update_workspace.assert_called_once_with(17, "Research Team")


def test_workspace_delete_confirms_by_name_and_resets_active_state(
    runner: CliRunner, api_client: Mock
) -> None:
    workspace_commands.config.get_default_workspace.return_value = 17
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }
    api_client.delete_workspace.return_value = {"status": "deleted"}

    result = runner.invoke(main, ["workspace", "delete", "Research", "--yes"])

    assert result.exit_code == 0
    assert '"Research" (17)' in result.output
    assert "Falling back to personal storage" in result.output
    api_client.delete_workspace.assert_called_once_with(17)
    workspace_commands.config.save_default_workspace.assert_called_once_with(None)
    workspace_commands.config.save_current_folder.assert_called_once_with(None)


def test_workspace_delete_inactive_json_does_not_change_config(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {"workspaces": []}
    api_client.delete_workspace.return_value = {"status": "deleted"}

    result = runner.invoke(main, ["--json", "workspace", "delete", "42", "--yes"])

    assert result.exit_code == 0
    assert '"status": "deleted"' in result.output
    workspace_commands.config.save_default_workspace.assert_not_called()
    workspace_commands.config.save_current_folder.assert_not_called()


def test_workspace_mutations_reject_personal_storage(
    runner: CliRunner, api_client: Mock, tmp_path
) -> None:
    image = tmp_path / "avatar.png"
    image.write_bytes(b"png")

    rename = runner.invoke(main, ["workspace", "rename", "0", "New"])
    delete = runner.invoke(main, ["workspace", "delete", "personal", "--yes"])
    avatar = runner.invoke(main, ["workspace", "avatar", "0", str(image)])

    assert rename.exit_code == 1 and "cannot be renamed" in rename.output
    assert delete.exit_code == 1 and "cannot be deleted" in delete.output
    assert avatar.exit_code == 1 and "cannot have an avatar" in avatar.output
    api_client.update_workspace.assert_not_called()
    api_client.delete_workspace.assert_not_called()
    api_client.upload_workspace_avatar.assert_not_called()


def test_workspace_delete_requires_yes_in_noninteractive_mode(
    runner: CliRunner, api_client: Mock
) -> None:
    result = runner.invoke(main, ["workspace", "delete", "17"])

    assert result.exit_code == 1
    assert "--yes is required" in result.output
    api_client.delete_workspace.assert_not_called()


def test_workspace_avatar_resolves_name_and_encodes_image(
    runner: CliRunner, api_client: Mock, tmp_path
) -> None:
    image = tmp_path / "avatar.png"
    image.write_bytes(b"png image bytes")
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }
    api_client.upload_workspace_avatar.return_value = {"status": "ok"}

    result = runner.invoke(main, ["workspace", "avatar", "Research", str(image)])

    assert result.exit_code == 0
    encoded = base64.b64encode(image.read_bytes()).decode("ascii")
    api_client.upload_workspace_avatar.assert_called_once_with(
        17, f"data:image/png;base64,{encoded}"
    )


def test_workspace_avatar_rejects_unknown_mime_type(
    runner: CliRunner, api_client: Mock, tmp_path
) -> None:
    image = tmp_path / "avatar.unknown"
    image.write_bytes(b"not an image")

    result = runner.invoke(main, ["workspace", "avatar", "17", str(image)])

    assert result.exit_code == 1
    assert "Could not determine an image MIME type" in result.output
    api_client.upload_workspace_avatar.assert_not_called()


def test_workspace_roles_reads_paginated_data_and_preserves_json(
    runner: CliRunner, api_client: Mock
) -> None:
    response = {
        "pagination": {
            "data": [
                {
                    "id": 1,
                    "name": "Workspace Viewer",
                    "description": "Can view files and folders",
                    "type": "workspace",
                }
            ]
        },
        "status": "success",
    }
    api_client.get_workspace_roles.return_value = response

    result = runner.invoke(main, ["workspace", "roles"])
    assert result.exit_code == 0
    assert "Workspace Viewer" in result.output

    result = runner.invoke(main, ["--json", "workspace", "roles"])
    assert result.exit_code == 0
    assert '"pagination"' in result.output
    assert '"status": "success"' in result.output


def test_workspace_stats_resolves_name_and_formats_size(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspaces.return_value = {
        "workspaces": [{"id": 17, "name": "Research"}]
    }
    api_client.get_workspace_file_stats.return_value = {
        "files": 42,
        "size": 1932735283,
        "status": "success",
    }

    result = runner.invoke(main, ["workspace", "stats", "Research"])

    assert result.exit_code == 0
    assert "Research (17)" in result.output
    assert "42" in result.output
    assert "1.80 GB" in result.output
    api_client.get_workspace_file_stats.assert_called_once_with(17)


def test_workspace_stats_supports_personal_and_preserves_json(
    runner: CliRunner, api_client: Mock
) -> None:
    api_client.get_workspace_file_stats.return_value = {
        "files": 2,
        "size": 1024,
        "status": "success",
    }

    result = runner.invoke(main, ["--json", "workspace", "stats", "personal"])

    assert result.exit_code == 0
    assert '"files": 2' in result.output
    api_client.get_workspace_file_stats.assert_called_once_with(0)
    api_client.get_workspaces.assert_not_called()
