"""Optional read-only Model Context Protocol server command."""

from __future__ import annotations

from typing import Any

import click

from ..exceptions import DrimeConfigError
from ..mcp_server import run_stdio_server


@click.command()
@click.pass_context
def mcp(ctx: Any) -> None:
    """Run the read-only MCP server over stdio."""
    try:
        run_stdio_server(ctx.obj["execution_context"])
    except DrimeConfigError as error:
        raise click.ClickException(str(error)) from error
