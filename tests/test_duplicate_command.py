"""Tests for duplicate-search command safety."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from click.testing import CliRunner

from pydrime.cli import utility_commands
from pydrime.output import OutputFormatter


@pytest.fixture
def duplicate_command(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    """Set up the duplicate command with deterministic duplicate entries."""
    client = Mock()
    finder = Mock()
    entries = [SimpleNamespace(id=7)]
    finder.find_duplicates.return_value = {"duplicate.txt": [object(), object()]}
    finder.get_entries_to_delete.return_value = entries

    monkeypatch.setattr(utility_commands.config, "is_configured", lambda: True)
    monkeypatch.setattr(utility_commands.config, "get_default_workspace", lambda: 0)
    monkeypatch.setattr(utility_commands.config, "get_current_folder", lambda: 1)
    monkeypatch.setattr(utility_commands, "DrimeClient", lambda api_key: client)
    monkeypatch.setattr(
        utility_commands, "FileEntriesManager", lambda _client, _workspace: Mock()
    )
    monkeypatch.setattr(
        utility_commands, "DuplicateFileFinder", lambda _manager, _out: finder
    )
    monkeypatch.setattr(
        utility_commands,
        "format_workspace_display",
        lambda _client, _workspace: ("test", None),
    )
    return client, finder


def _invoke_duplicate_command(
    args: list[str],
    *,
    json_output: bool = False,
    quiet: bool = False,
) -> object:
    """Invoke the duplicate command with the requested output mode."""
    output = OutputFormatter(json_output=json_output, quiet=quiet)
    return CliRunner().invoke(
        utility_commands.find_duplicates,
        args,
        obj={"api_key": "test-token", "out": output},
    )


def test_delete_prompts_in_human_mode(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _finder = duplicate_command
    confirm = Mock(return_value=True)
    monkeypatch.setattr(utility_commands.click, "confirm", confirm)

    result = _invoke_duplicate_command(["--delete"])

    assert result.exit_code == 0
    confirm.assert_called_once_with("Continue?", default=False)
    client.delete_file_entries.assert_called_once_with([7], delete_forever=False)


def test_declining_confirmation_does_not_delete(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _finder = duplicate_command
    monkeypatch.setattr(utility_commands.click, "confirm", Mock(return_value=False))

    result = _invoke_duplicate_command(["--delete"])

    assert result.exit_code == 0
    client.delete_file_entries.assert_not_called()


def test_yes_deletes_without_prompt(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _finder = duplicate_command
    confirm = Mock()
    monkeypatch.setattr(utility_commands.click, "confirm", confirm)

    result = _invoke_duplicate_command(["--delete", "--yes"])

    assert result.exit_code == 0
    confirm.assert_not_called()
    client.delete_file_entries.assert_called_once_with([7], delete_forever=False)


def test_json_delete_without_yes_returns_interaction_required(
    duplicate_command: tuple[Mock, Mock],
) -> None:
    client, _finder = duplicate_command

    result = _invoke_duplicate_command(["--delete"], json_output=True)

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "interaction_required"
    assert payload["error"]["details"]["required_option"] == "--yes"
    client.delete_file_entries.assert_not_called()


def test_json_delete_with_yes_emits_only_valid_json(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _finder = duplicate_command
    monkeypatch.setattr(utility_commands.click, "confirm", Mock())

    result = _invoke_duplicate_command(["--delete", "--yes"], json_output=True)

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["data"] == {
        "duplicate_groups": 1,
        "duplicates_to_delete": 1,
        "deleted": 1,
    }
    client.delete_file_entries.assert_called_once_with([7], delete_forever=False)


def test_quiet_delete_without_yes_fails_safely(
    duplicate_command: tuple[Mock, Mock],
) -> None:
    client, _finder = duplicate_command

    result = _invoke_duplicate_command(["--delete"], quiet=True)

    assert result.exit_code == 1
    client.delete_file_entries.assert_not_called()


def test_quiet_delete_with_yes_succeeds(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _finder = duplicate_command
    confirm = Mock()
    monkeypatch.setattr(utility_commands.click, "confirm", confirm)

    result = _invoke_duplicate_command(["--delete", "--yes"], quiet=True)

    assert result.exit_code == 0
    confirm.assert_not_called()
    client.delete_file_entries.assert_called_once_with([7], delete_forever=False)


def test_delete_batches_entries_at_api_limit(
    duplicate_command: tuple[Mock, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, finder = duplicate_command
    ids = list(range(101))
    finder.get_entries_to_delete.return_value = [
        SimpleNamespace(id=entry_id) for entry_id in ids
    ]
    monkeypatch.setattr(utility_commands.click, "confirm", Mock())

    result = _invoke_duplicate_command(["--delete", "--yes"], quiet=True)

    assert result.exit_code == 0
    assert client.delete_file_entries.call_args_list == [
        call(ids[:100], delete_forever=False),
        call(ids[100:], delete_forever=False),
    ]


def test_yes_without_delete_is_rejected(
    duplicate_command: tuple[Mock, Mock],
) -> None:
    client, _finder = duplicate_command

    result = _invoke_duplicate_command(["--yes"])

    assert result.exit_code == 2
    assert "--yes is only valid with --delete" in result.output
    client.delete_file_entries.assert_not_called()
