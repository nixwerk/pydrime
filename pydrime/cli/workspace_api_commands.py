"""CLI commands for Drime users, workspaces, and notifications."""

from __future__ import annotations

import json
from typing import Any

import click

from ..exceptions import DrimeAPIError
from ..output import OutputFormatter
from .api_command_helpers import require_api_client


def _user_display_name(user: dict[str, Any]) -> str:
    display_name = user.get("display_name")
    if isinstance(display_name, str) and display_name.strip():
        return display_name.strip()

    parts = [
        value.strip()
        for value in (user.get("first_name"), user.get("last_name"))
        if isinstance(value, str) and value.strip()
    ]
    if parts:
        return " ".join(parts)

    username = user.get("username")
    if isinstance(username, str) and username.strip():
        return username.strip()

    email = user.get("email")
    return email if isinstance(email, str) else ""


def _paginated_rows(result: Any) -> list[dict[str, Any]] | None:
    if not isinstance(result, dict):
        return None

    pagination = result.get("pagination")
    if isinstance(pagination, dict):
        rows = pagination.get("data")
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]

    rows = result.get("data")
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, dict)]

    return None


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
                    "name": _user_display_name(user),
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
        rows = _paginated_rows(result)
        if rows is None:
            out.warning("Unexpected notifications response format")
            out.output_json(result)
            return
        if not rows:
            out.warning("No notifications found")
            return
        table_rows = [
            {
                "id": row.get("id", ""),
                "type": row.get("type", ""),
                "created_at": row.get("created_at", ""),
                "read_at": row.get("read_at", ""),
                "data": json.dumps(row.get("data", {}), separators=(",", ":")),
            }
            for row in rows
        ]
        out.output_table(table_rows, ["id", "type", "created_at", "read_at", "data"])
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)
