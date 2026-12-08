"""CLI commands for Drime users, workspaces, and notifications."""

import base64
import mimetypes
from pathlib import Path
from typing import Any

import click

from ..exceptions import DrimeAPIError
from ..output import OutputFormatter
from .api_command_helpers import (
    require_api_client,
    require_confirmation,
    resolve_workspace_id,
)


def _output_result(out: OutputFormatter, result: Any, message: str) -> None:
    if out.json_output:
        out.output_json(result)
    else:
        out.success(message)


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


@click.command(name="workspace-get")
@click.argument("workspace_id", type=int)
@click.pass_context
def workspace_get(ctx: Any, workspace_id: int) -> None:
    """Show details for one workspace."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_workspace(workspace_id)
        if out.json_output:
            out.output_json(result)
        elif isinstance(result, dict):
            out.output_table([result], list(result.keys()))
        else:
            out.print(str(result))
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-create")
@click.argument("name")
@click.pass_context
def workspace_create(ctx: Any, name: str) -> None:
    """Create a workspace."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).create_workspace(name)
        _output_result(out, result, f"Workspace created: {name}")
    except (DrimeAPIError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-update")
@click.argument("workspace_id", type=int)
@click.option("--name", required=True, help="New workspace name")
@click.pass_context
def workspace_update(ctx: Any, workspace_id: int, name: str) -> None:
    """Update a workspace name."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).update_workspace(workspace_id, name)
        _output_result(out, result, f"Workspace {workspace_id} updated: {name}")
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-delete")
@click.argument("workspace_id", type=int)
@click.option("--yes", "-y", is_flag=True, help="Skip the confirmation prompt")
@click.pass_context
def workspace_delete(ctx: Any, workspace_id: int, yes: bool) -> None:
    """Delete a workspace after explicit confirmation."""
    out: OutputFormatter = ctx.obj["out"]
    client = require_api_client(ctx, out)
    if not require_confirmation(
        ctx,
        out,
        yes,
        f"Permanently delete workspace {workspace_id}?",
        "delete a workspace",
    ):
        out.warning("Workspace deletion cancelled.")
        return
    try:
        result = client.delete_workspace(workspace_id)
        _output_result(out, result, f"Workspace {workspace_id} deleted")
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-avatar")
@click.argument("workspace_id", type=int)
@click.argument(
    "image",
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
)
@click.pass_context
def workspace_avatar(ctx: Any, workspace_id: int, image: Path) -> None:
    """Upload a workspace avatar image."""
    out: OutputFormatter = ctx.obj["out"]
    mime_type, _ = mimetypes.guess_type(image.name)
    if not mime_type or not mime_type.startswith("image/"):
        out.error(f"Could not determine an image MIME type for '{image}'")
        ctx.exit(1)
    try:
        encoded = base64.b64encode(image.read_bytes()).decode("ascii")
        data_url = f"data:{mime_type};base64,{encoded}"
        result = require_api_client(ctx, out).upload_workspace_avatar(
            workspace_id, data_url
        )
        _output_result(out, result, f"Avatar uploaded for workspace {workspace_id}")
    except (DrimeAPIError, OSError) as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-roles")
@click.pass_context
def workspace_roles(ctx: Any) -> None:
    """List available workspace roles."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_workspace_roles()
        if out.json_output:
            out.output_json(result)
            return
        rows = result.get("data", []) if isinstance(result, dict) else []
        if not isinstance(rows, list):
            out.warning("Unexpected workspace roles response format")
            out.output_json(result)
            return
        out.output_table(rows, list(rows[0].keys()) if rows else ["name"])
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.command(name="workspace-files")
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def workspace_files(ctx: Any, workspace: int | None) -> None:
    """Show file statistics for a workspace."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        result = require_api_client(ctx, out).get_workspace_file_stats(workspace_id)
        if out.json_output:
            out.output_json(result)
        elif isinstance(result, dict):
            out.output_table([result], list(result.keys()))
        else:
            out.print(str(result))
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
