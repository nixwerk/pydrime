"""Tests for policy-enforced direct operation handlers."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import Mock

import pytest

from pydrime.exceptions import DrimePolicyError, DrimeValidationError
from pydrime.operations import OperationRunner
from pydrime.policy import Action, ExecutionContext, ExecutionPolicy


def _context(
    allowed_actions: set[Action] | None = None,
    *,
    root_folder_id: int | None = None,
) -> ExecutionContext:
    actions = {Action.READ} if allowed_actions is None else allowed_actions
    policy = ExecutionPolicy(
        profile_name="agent",
        workspace_id=9,
        root_folder_id=root_folder_id,
        cwd_folder_id=None,
        locked=True,
        allowed_actions=frozenset(actions),
        allow_workspace_discovery=False,
        allow_global_views=False,
    )
    return ExecutionContext(policy, "env", "private-token-value")


def _entry_response() -> dict[str, Any]:
    return {
        "id": 17,
        "name": "report.txt",
        "file_name": "report.txt",
        "mime": "text/plain",
        "file_size": 12,
        "parent_id": 9,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "type": "text",
        "extension": "txt",
        "hash": "opaque-download-id",
        "url": "https://signed.example/download?token=hidden",
        "password": "hidden-password",
        "file_hash": "provider-hash-not-verified",
        "workspace_id": 9,
    }


def test_list_and_search_use_shared_handler_and_return_sanitized_data() -> None:
    client = Mock()
    client.get_file_entries.return_value = {
        "data": [_entry_response()],
        "current_page": 1,
        "last_page": 1,
        "per_page": 50,
        "total": 1,
    }
    runner = OperationRunner(_context(root_folder_id=42), client)

    result = runner.run("entry.list", {"query": "report"})

    client.get_file_entries.assert_called_once_with(
        query="report",
        workspace_id=9,
        per_page=50,
        page=1,
        parent_ids=[42],
    )
    assert result["data"][0]["id"] == 17
    assert result["total"] == 1
    assert "https://signed.example" not in json.dumps(result)
    assert "hidden-password" not in json.dumps(result)
    assert "provider-hash-not-verified" not in json.dumps(result)


def test_stat_returns_sanitized_entry_metadata() -> None:
    client = Mock()
    client.get_file_entry.return_value = {"fileEntry": _entry_response()}
    runner = OperationRunner(_context(), client)

    result = runner.run("file.stat", {"entry_id": 17})

    client.get_file_entry.assert_called_once_with(17, workspace_id=9)
    assert result["name"] == "report.txt"
    assert "url" not in result
    assert "password" not in result
    assert "file_hash" not in result


def test_denied_read_action_makes_no_request() -> None:
    client = Mock()
    runner = OperationRunner(_context(set()), client)

    with pytest.raises(DrimePolicyError, match="read"):
        runner.run("entry.list")

    client.get_file_entries.assert_not_called()


def test_denied_global_view_makes_no_request() -> None:
    client = Mock()
    runner = OperationRunner(_context(), client)

    with pytest.raises(DrimePolicyError, match="global_view"):
        runner.run("entry.list", {"recent_only": True})

    client.get_file_entries.assert_not_called()


def test_invalid_inputs_and_workspace_mismatch_make_no_request() -> None:
    client = Mock()
    runner = OperationRunner(_context(), client)

    with pytest.raises(DrimeValidationError, match="per_page"):
        runner.run("entry.list", {"per_page": 101})
    with pytest.raises(DrimePolicyError, match="pinned to workspace 9"):
        runner.run("entry.list", {"workspace_id": 0})

    client.get_file_entries.assert_not_called()


def test_stat_by_identifier_resolves_within_profile_scope() -> None:
    client = Mock()
    client.resolve_entry_identifier.return_value = 17
    client.get_file_entry.return_value = {"fileEntry": _entry_response()}
    runner = OperationRunner(_context(root_folder_id=42), client)

    result = runner.run("file.stat", {"identifier": "report.txt"})

    client.resolve_entry_identifier.assert_called_once_with(
        "report.txt", parent_id=42, workspace_id=9
    )
    client.get_file_entry.assert_called_once_with(17, workspace_id=9)
    assert result["id"] == 17


def test_capabilities_operation_does_not_need_a_client_or_expose_secrets() -> None:
    report = OperationRunner(_context()).run("agent.capabilities")

    serialized = json.dumps(report)
    assert report["profile"] == "agent"
    assert "private-token-value" not in serialized
    assert "credential_source" not in report
