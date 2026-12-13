"""Tests for commands that intentionally reject global JSON output."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from pydrime.cli import main


@pytest.mark.parametrize(
    "command",
    [
        "vault unlock",
        "vault lock",
        "server restic",
        "server s3",
        "server webdav",
    ],
)
def test_shell_and_server_commands_reject_json(command: str) -> None:
    result = CliRunner().invoke(main, ["--json", *command.split()])

    assert result.exit_code == 2
    assert f"--json is not supported by '{command}'" in result.output
    if command.startswith("vault"):
        assert "stdout is a shell protocol" in result.output
    else:
        assert "long-running server process" in result.output
    assert not result.output.lstrip().startswith("{")
