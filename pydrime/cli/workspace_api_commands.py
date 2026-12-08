"""CLI commands for Drime users, workspaces, and notifications."""

from typing import Any

import click

from ..exceptions import DrimeAPIError
from ..output import OutputFormatter
from .api_command_helpers import require_api_client


@click.command()
@click.pass_context
def whoami(ctx: Any) -> None:
    """Show the authenticated Drime user."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_logged_user()
        if out.json_output:
            out.output_json(result)
            return
        user = result.get("user", {}) if isinstance(result, dict) else {}
        if not isinstance(user, dict) or not user:
            out.warning("Unexpected user response format")
            out.output_json(result)
            return
        out.output_table(
            [
                {
                    "id": user.get("id", ""),
                    "name": user.get("name", ""),
                    "email": user.get("email", ""),
                }
            ],
            ["id", "name", "email"],
        )
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command()
@click.option(
    "--per-page",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Number of notifications per page",
)
@click.option("--page", type=click.IntRange(min=1), default=1, show_default=True)
@click.pass_context
def notifications(ctx: Any, per_page: int, page: int) -> None:
    """List a page of notifications."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_notifications(per_page, page)
        if out.json_output:
            out.output_json(result)
            return
        rows = result.get("data", []) if isinstance(result, dict) else []
        if not isinstance(rows, list):
            out.warning("Unexpected notifications response format")
            out.output_json(result)
            return
        if not rows:
            out.warning("No notifications found")
            return
        columns = list(rows[0].keys())
        out.output_table(rows, columns)
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)
