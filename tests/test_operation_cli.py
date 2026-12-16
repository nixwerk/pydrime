"""Tests for deterministic operation discovery CLI output."""

from __future__ import annotations

import json
from typing import Any

from click.testing import CliRunner

from pydrime.capabilities import CAPABILITY_EXEMPT_COMMANDS
from pydrime.cli import main
from pydrime.cli.operations_commands import operations
from pydrime.operations import build_operation_registry
from pydrime.output import OutputFormatter


def _invoke_json(arguments: list[str], secret: str = "private-token-value") -> Any:
    out = OutputFormatter(json_output=True)
    out.add_secret(secret)
    result = CliRunner().invoke(operations, arguments, obj={"out": out})
    return result


def test_operations_list_is_deterministic_and_redacts_secrets() -> None:
    first = _invoke_json(["list"])
    second = _invoke_json(["list"])

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert first.output == second.output
    payload = json.loads(first.output)
    assert payload["schema"] == "pydrime.cli.v1"
    assert payload["ok"] is True
    descriptors = payload["data"]["operations"]
    operation_ids = [item["id"] for item in descriptors]
    assert operation_ids == sorted(operation_ids)
    assert "private-token-value" not in first.output
    assert all("token" not in key.lower() for item in descriptors for key in item)


def test_operations_show_matches_list_descriptor_and_is_registered() -> None:
    listed = json.loads(_invoke_json(["list"]).output)["data"]["operations"]
    selected = listed[0]
    shown = _invoke_json(["show", selected["id"]])

    assert shown.exit_code == 0, shown.output
    payload = json.loads(shown.output)
    assert payload["data"]["operation"] == selected
    assert main.commands["operations"] is operations
    assert {"operations list", "operations show"} <= set(CAPABILITY_EXEMPT_COMMANDS)


def test_unknown_operation_show_returns_redacted_structured_error() -> None:
    secret_operation_id = "private-token-value"
    result = _invoke_json(["show", secret_operation_id], secret=secret_operation_id)

    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert "private-token-value" not in result.output
    assert payload["error"]["message"] == "Unknown operation ID: [REDACTED]"


def test_cli_descriptors_match_registry_order() -> None:
    payload = json.loads(_invoke_json(["list"]).output)
    actual = [item["id"] for item in payload["data"]["operations"]]
    expected = [item.id for item in build_operation_registry()]

    assert actual == expected
