"""Tests for the resource-specific CLI command groups."""

import pytest
from click.testing import CliRunner

from pydrime.cli import main


def test_file_and_folder_command_groups() -> None:
    runner = CliRunner()
    root = runner.invoke(main, ["--help"])
    assert root.exit_code == 0

    for command in (
        "file",
        "folder",
        "workspace",
        "ls",
        "du",
        "stat",
        "mv",
        "cp",
        "rename",
        "rm",
        "share",
        "update-entry",
        "restore",
        "upload",
        "download",
        "sync",
        "validate",
    ):
        assert f"\n  {command} " in root.output

    for command in ("cd", "pwd", "mkdir"):
        assert f"\n  {command} " in root.output
    folder_help = runner.invoke(main, ["folder", "--help"])
    assert folder_help.exit_code == 0
    for command in ("list", "count", "path", "available-name"):
        assert f"\n  {command} " in folder_help.output
    file_help = runner.invoke(main, ["file", "--help"])
    assert file_help.exit_code == 0
    for command in (
        "cat",
        "head",
        "tail",
        "hash-check",
        "verify-integrity",
        "metadata",
        "tags",
        "backups",
        "convert",
        "extract",
        "duplicates",
    ):
        assert f"\n  {command} " in file_help.output


def test_resource_command_inventories_and_canonical_names() -> None:
    file_group = main.commands["file"]
    folder_group = main.commands["folder"]

    assert set(file_group.commands) == {
        "backups",
        "cat",
        "convert",
        "extract",
        "hash-check",
        "head",
        "metadata",
        "tags",
        "tail",
        "verify-integrity",
        "duplicates",
    }
    assert set(folder_group.commands) == {"available-name", "count", "list", "path"}
    for name in ("available-name", "list", "count", "path"):
        assert folder_group.commands[name].name == name

    duplicate_help = CliRunner().invoke(main, ["file", "duplicates", "--help"])
    assert duplicate_help.exit_code == 0
    assert "--yes" in duplicate_help.output


@pytest.mark.parametrize(
    "legacy",
    [
        "folders",
        "folder-count",
        "folder-path",
        "cat",
        "head",
        "tail",
        "hash-check",
        "verify-integrity",
        "metadata",
        "tags",
        "backups",
        "convert",
        "extract",
        "file-update",
        "available-name",
        "find-duplicates",
    ],
)
def test_legacy_resource_commands_are_removed(legacy: str) -> None:
    result = CliRunner().invoke(main, [legacy, "--help"])

    assert result.exit_code == 2
    assert "No such command" in result.output
