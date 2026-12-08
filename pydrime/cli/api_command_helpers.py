"""Helpers shared by Drime API CLI commands."""

import sys
from typing import Any

import click

from ..api import DrimeClient
from ..config import config
from ..output import OutputFormatter


def require_api_client(ctx: Any, out: OutputFormatter) -> DrimeClient:
    """Return an API client or exit with the standard configuration error."""
    api_key = ctx.obj.get("api_key")
    if not config.is_configured() and not api_key:
        out.error("API key not configured.")
        out.info("Run 'pydrime init' to configure your API key")
        ctx.exit(1)
    return DrimeClient(api_key=api_key)


def resolve_workspace_id(workspace_id: int | None) -> int:
    """Use the configured workspace when a command has no explicit workspace."""
    if workspace_id is not None:
        return workspace_id
    return config.get_default_workspace() or 0


def require_confirmation(
    ctx: Any, out: OutputFormatter, yes: bool, message: str, action: str
) -> bool:
    """Require explicit confirmation, including ``--yes`` for non-interactive use."""
    if yes:
        return True
    if not sys.stdin.isatty():
        out.error(f"--yes is required to {action} in non-interactive mode")
        ctx.exit(1)
    return click.confirm(message, default=False)
