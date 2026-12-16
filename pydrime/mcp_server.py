"""Optional read-only MCP server backed by shared PyDrime operations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .exceptions import (
    DrimeAPIError,
    DrimeConfigError,
    DrimeNotFoundError,
    DrimePolicyError,
    DrimeValidationError,
)
from .operations import OperationRunner
from .policy import ExecutionContext

MCP_TOOL_OPERATION_IDS = {
    "drime_capabilities": "agent.capabilities",
    "drime_list": "entry.list",
    "drime_search": "entry.list",
    "drime_stat": "file.stat",
}


def create_mcp_server(
    execution_context: ExecutionContext | None = None,
    runner: OperationRunner | None = None,
) -> Any:
    """Create the stdio-capable server without starting its transport.

    Parameters
    ----------
    execution_context : ExecutionContext or None, optional
        Selected profile policy. Defaults to the active PyDrime configuration.
    runner : OperationRunner or None, optional
        Shared operation runner. Intended for integration and offline testing.

    Returns
    -------
    Any
        An MCP FastMCP server with the approved read-only tool allowlist.

    Raises
    ------
    DrimeConfigError
        If the optional MCP dependency is not installed.
    """
    try:
        from mcp.server.fastmcp import FastMCP
        from mcp.types import ToolAnnotations
    except ImportError as error:
        raise DrimeConfigError(
            "MCP support is optional. Install it with `uv pip install 'pydrime[mcp]'`."
        ) from error

    if runner is None:
        runner = OperationRunner(execution_context)
    server = FastMCP("PyDrime")
    annotations = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    )

    @server.tool(
        name="drime_capabilities",
        description="Report the active profile's policy and supported operations.",
        annotations=annotations,
    )
    def drime_capabilities() -> dict[str, Any]:
        """Return policy-constrained capability metadata without credentials."""
        return _invoke(runner, "drime_capabilities")

    @server.tool(
        name="drime_list",
        description="List entries within the active profile's permitted Drime scope.",
        annotations=annotations,
    )
    def drime_list(
        workspace_id: int | None = None,
        parent_id: int | None = None,
        entry_type: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        """List files and folders, constrained by the active profile."""
        parameters = _without_none(
            workspace_id=workspace_id,
            parent_id=parent_id,
            entry_type=entry_type,
            page=page,
            per_page=per_page,
        )
        return _invoke(runner, "drime_list", parameters)

    @server.tool(
        name="drime_search",
        description="Search entries within the active profile's permitted Drime scope.",
        annotations=annotations,
    )
    def drime_search(
        query: str,
        workspace_id: int | None = None,
        parent_id: int | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        """Search remote entries without exposing global discovery or mutations."""
        parameters = _without_none(
            query=query,
            workspace_id=workspace_id,
            parent_id=parent_id,
            page=page,
            per_page=per_page,
        )
        return _invoke(runner, "drime_search", parameters)

    @server.tool(
        name="drime_stat",
        description="Read metadata for one entry inside the active profile's scope.",
        annotations=annotations,
    )
    def drime_stat(
        identifier: str,
        workspace_id: int | None = None,
        parent_id: int | None = None,
    ) -> dict[str, Any]:
        """Return redacted metadata for an entry identified by ID, hash, or path."""
        parameters = _without_none(
            identifier=identifier,
            workspace_id=workspace_id,
            parent_id=parent_id,
        )
        return _invoke(runner, "drime_stat", parameters)

    return server


def run_stdio_server(execution_context: ExecutionContext | None = None) -> None:
    """Start the optional MCP server using stdio transport only."""
    server = create_mcp_server(execution_context)
    server.run(transport="stdio")


def _invoke(
    runner: OperationRunner,
    tool_name: str,
    parameters: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Route one MCP tool to its registered, policy-enforced operation."""
    operation_id = MCP_TOOL_OPERATION_IDS[tool_name]
    try:
        return runner.run(operation_id, parameters)
    except (
        DrimeConfigError,
        DrimeNotFoundError,
        DrimePolicyError,
        DrimeValidationError,
    ):
        raise
    except DrimeAPIError:
        raise DrimeAPIError("The Drime API request failed.") from None


def _without_none(**parameters: Any) -> dict[str, Any]:
    return {name: value for name, value in parameters.items() if value is not None}
