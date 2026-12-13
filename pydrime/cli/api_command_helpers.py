"""Helpers shared by Drime API CLI commands."""

from __future__ import annotations

import sys
from typing import Any

import click

from ..api import DrimeClient
from ..config import config
from ..exceptions import DrimeInteractionRequiredError
from ..output import OutputFormatter


def reject_json_mode(ctx: Any, out: OutputFormatter, reason: str) -> None:
    """Reject JSON output for commands with a non-JSON stdout protocol."""
    if out.json_output:
        command_path = " ".join(ctx.command_path.split()[1:])
        raise click.UsageError(f"--json is not supported by '{command_path}'; {reason}")


def require_api_client(ctx: Any, out: OutputFormatter) -> DrimeClient:
    """Return an API client or exit with the standard configuration error."""
    api_key = ctx.obj.get("api_key")
    if not config.is_configured() and not api_key:
        out.error("API key not configured.")
        out.info("Run 'pydrime init' to configure your API key")
        ctx.exit(1)
    return DrimeClient(api_key=api_key)


def resolve_workspace_id(workspace_id: int | None) -> int:
    """Resolve a workspace selection through the active profile policy."""
    if workspace_id is None:
        workspace_id = config.get_default_workspace()
    return config.execution_policy.resolve_workspace(workspace_id)


def prompt_secret(
    ctx: Any,
    out: OutputFormatter,
    prompt: str,
    *,
    environment_variable: str | None = None,
    err: bool = False,
) -> str:
    """Prompt for a secret in human mode, rejecting prompts in JSON mode."""
    if out.json_output:
        out.error(
            DrimeInteractionRequiredError(
                "A secret prompt is unavailable in JSON mode.",
                details={"environment_variable": environment_variable},
            )
        )
        ctx.exit(1)
    return click.prompt(prompt, hide_input=True, err=err)


def require_confirmation(
    ctx: Any, out: OutputFormatter, yes: bool, message: str, action: str
) -> bool:
    """Require explicit confirmation, including ``--yes`` for non-interactive use."""
    if yes:
        return True
    if out.json_output:
        out.error(
            DrimeInteractionRequiredError(
                f"--yes is required to {action} in JSON mode.",
                details={"required_option": "--yes"},
            )
        )
        ctx.exit(1)
    if not sys.stdin.isatty():
        out.error(f"--yes is required to {action} in non-interactive mode")
        ctx.exit(1)
    return click.confirm(message, default=False)
