"""Tests for the resource-specific CLI command groups."""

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
        "file-update",
        "restore",
        "upload",
        "download",
        "sync",
        "validate",
    ):
        assert f"\n  {command} " in root.output

    for command in (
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
    ):
        assert f"\n  {command} " not in root.output

    folder_help = runner.invoke(main, ["folder", "--help"])
    assert folder_help.exit_code == 0
    for command in ("list", "count", "path"):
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
    ):
        assert f"\n  {command} " in file_help.output
