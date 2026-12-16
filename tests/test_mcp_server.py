"""Offline security and routing tests for the optional MCP surface."""

from __future__ import annotations

import builtins
import inspect
import sys
from types import ModuleType
from typing import Any
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from pydrime.cli import main
from pydrime.cli.mcp_commands import mcp
from pydrime.exceptions import (
    DrimeAPIError,
    DrimeConfigError,
    DrimePolicyError,
    DrimeValidationError,
)
from pydrime.mcp_server import MCP_TOOL_OPERATION_IDS, create_mcp_server
from pydrime.operations import OperationRunner
from pydrime.operations.registry import build_operation_registry
from pydrime.policy import Action, ExecutionContext, ExecutionPolicy


class FakeFastMCP:
    """Capture registered tools without requiring the optional SDK."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.tools: dict[str, dict[str, Any]] = {}
        self.run_transport: str | None = None

    def tool(self, *, name: str, description: str, annotations: Any):
        def register(function):
            self.tools[name] = {
                "function": function,
                "description": description,
                "annotations": annotations,
            }
            return function

        return register

    def run(self, *, transport: str) -> None:
        self.run_transport = transport


class FakeToolAnnotations:
    def __init__(
        self,
        *,
        readOnlyHint: bool,
        destructiveHint: bool,
        idempotentHint: bool,
        openWorldHint: bool,
    ) -> None:
        self.readOnlyHint = readOnlyHint
        self.destructiveHint = destructiveHint
        self.idempotentHint = idempotentHint
        self.openWorldHint = openWorldHint


@pytest.fixture
def fake_mcp_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    mcp_package = ModuleType("mcp")
    mcp_package.__path__ = []
    server_package = ModuleType("mcp.server")
    server_package.__path__ = []
    fastmcp_module = ModuleType("mcp.server.fastmcp")
    fastmcp_module.FastMCP = FakeFastMCP
    types_module = ModuleType("mcp.types")
    types_module.ToolAnnotations = FakeToolAnnotations
    mcp_package.server = server_package
    mcp_package.types = types_module
    server_package.fastmcp = fastmcp_module
    for name, module in (
        ("mcp", mcp_package),
        ("mcp.server", server_package),
        ("mcp.server.fastmcp", fastmcp_module),
        ("mcp.types", types_module),
    ):
        monkeypatch.setitem(sys.modules, name, module)


def _context(
    allowed_actions: set[Action] | None = None,
    *,
    root_folder_id: int | None = 42,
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
        "parent_id": 42,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "type": "text",
        "extension": "txt",
        "hash": "opaque-download-id",
        "url": "https://signed.example/download?token=hidden-token",
        "password": "hidden-password",
        "file_hash": "provider-hash-not-verified",
        "workspace_id": 9,
    }


def _client() -> Mock:
    client = Mock()
    client.get_file_entries.return_value = {
        "data": [_entry_response()],
        "current_page": 1,
        "last_page": 1,
        "per_page": 50,
        "total": 1,
    }
    client.get_file_entry.return_value = {"fileEntry": _entry_response()}
    return client


def test_tool_allowlist_maps_to_registered_read_only_operations(fake_mcp_sdk) -> None:
    client = _client()
    runner = OperationRunner(_context(), client)
    server = create_mcp_server(runner=runner)

    assert server.name == "PyDrime"
    assert set(server.tools) == {
        "drime_capabilities",
        "drime_list",
        "drime_search",
        "drime_stat",
    }
    registered_operation_ids = {item.id for item in build_operation_registry()}
    assert set(MCP_TOOL_OPERATION_IDS) == set(server.tools)
    assert set(MCP_TOOL_OPERATION_IDS.values()) <= registered_operation_ids
    expected_parameters = {
        "drime_capabilities": set(),
        "drime_list": {"workspace_id", "parent_id", "entry_type", "page", "per_page"},
        "drime_search": {"query", "workspace_id", "parent_id", "page", "per_page"},
        "drime_stat": {"identifier", "workspace_id", "parent_id"},
    }
    actual_parameters = {
        name: set(inspect.signature(tool["function"]).parameters)
        for name, tool in server.tools.items()
    }
    assert actual_parameters == expected_parameters
    report = server.tools["drime_capabilities"]["function"]()
    assert report["profile"] == "agent"
    assert "private-token-value" not in repr(report)
    client.get_file_entries.assert_not_called()
    for tool in server.tools.values():
        assert tool["annotations"].readOnlyHint is True
        assert tool["annotations"].destructiveHint is False
        assert tool["annotations"].idempotentHint is True


def test_list_and_search_route_through_shared_handler_and_redact_results(
    fake_mcp_sdk,
) -> None:
    client = _client()
    server = create_mcp_server(runner=OperationRunner(_context(), client))

    list_result = server.tools["drime_list"]["function"]()
    client.get_file_entries.assert_called_once_with(
        workspace_id=9,
        per_page=50,
        page=1,
        parent_ids=[42],
    )
    assert list_result["data"][0]["id"] == 17
    client.get_file_entries.reset_mock()

    result = server.tools["drime_search"]["function"](query="report")
    client.get_file_entries.assert_called_once_with(
        query="report",
        workspace_id=9,
        per_page=50,
        page=1,
        parent_ids=[42],
    )
    assert result["data"][0]["id"] == 17
    assert "https://signed.example" not in repr(result)
    assert "hidden-token" not in repr(result)
    assert "hidden-password" not in repr(result)
    assert "provider-hash-not-verified" not in repr(result)


def test_stat_routes_to_shared_handler_and_does_not_expose_signed_urls(
    fake_mcp_sdk,
) -> None:
    client = _client()
    server = create_mcp_server(runner=OperationRunner(_context(), client))

    result = server.tools["drime_stat"]["function"]("17")

    client.get_file_entry.assert_called_once_with(17, workspace_id=9)
    assert result["name"] == "report.txt"
    assert "url" not in result
    assert "password" not in result


def test_profile_policy_denial_and_invalid_inputs_make_no_request(fake_mcp_sdk) -> None:
    client = _client()
    server = create_mcp_server(runner=OperationRunner(_context(set()), client))
    with pytest.raises(DrimePolicyError, match="read"):
        server.tools["drime_list"]["function"]()
    client.get_file_entries.assert_not_called()

    allowed_server = create_mcp_server(runner=OperationRunner(_context(), client))
    with pytest.raises(DrimeValidationError, match="per_page"):
        allowed_server.tools["drime_list"]["function"](per_page=101)
    with pytest.raises(DrimePolicyError, match="pinned to workspace 9"):
        allowed_server.tools["drime_list"]["function"](workspace_id=0)
    client.get_file_entries.assert_not_called()


def test_api_errors_are_sanitized_before_mcp_result(fake_mcp_sdk) -> None:
    client = _client()
    client.get_file_entries.side_effect = DrimeAPIError(
        "Request failed for https://api.example?token=private-token-value"
    )
    server = create_mcp_server(runner=OperationRunner(_context(), client))

    with pytest.raises(DrimeAPIError, match="The Drime API request failed") as error:
        server.tools["drime_list"]["function"]()

    assert "private-token-value" not in str(error.value)


def test_stdio_runner_uses_only_stdio_transport(fake_mcp_sdk, monkeypatch) -> None:
    from pydrime import mcp_server

    context = _context()
    server = create_mcp_server(context)
    monkeypatch.setattr(mcp_server, "create_mcp_server", lambda _context: server)

    mcp_server.run_stdio_server(context)

    assert server.run_transport == "stdio"


def test_cli_registers_optional_mcp_command_and_passes_profile_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = _context()
    run_server = Mock()
    monkeypatch.setattr("pydrime.cli.mcp_commands.run_stdio_server", run_server)
    result = CliRunner().invoke(mcp, obj={"execution_context": context})

    assert result.exit_code == 0
    assert main.commands["mcp"] is mcp
    run_server.assert_called_once_with(context)


def test_missing_optional_dependency_reports_install_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import = builtins.__import__

    def import_without_mcp(name, *args, **kwargs):
        if name == "mcp.server.fastmcp":
            raise ModuleNotFoundError("No module named 'mcp'", name="mcp")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_mcp)
    with pytest.raises(DrimeConfigError, match=r"pydrime\[mcp\]"):
        create_mcp_server(_context())
