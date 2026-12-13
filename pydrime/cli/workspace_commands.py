"""Workspace-related commands."""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

import click

from ..api import DrimeClient
from ..config import config
from ..exceptions import DrimeAPIError, DrimePolicyError
from ..output import OutputFormatter
from ..workspace_utils import get_workspace_name
from .api_command_helpers import (
    require_api_client,
    require_confirmation,
    resolve_workspace_id,
)


def _as_dict(value: Any) -> dict[str, Any]:
    """Return a mapping value or an empty mapping for malformed API data."""
    return value if isinstance(value, dict) else {}


def _workspace_rows(result: Any) -> list[dict[str, Any]] | None:
    """Return workspace rows, or ``None`` for an unexpected response shape."""
    if not isinstance(result, dict) or not isinstance(result.get("workspaces"), list):
        return None
    return [row for row in result["workspaces"] if isinstance(row, dict)]


def _workspace_id(value: Any) -> int | None:
    """Return a valid workspace ID from an API row."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _workspace_from_response(result: Any) -> dict[str, Any] | None:
    """Unwrap a documented workspace response, with legacy direct-object support."""
    if not isinstance(result, dict):
        return None
    workspace = result.get("workspace")
    if isinstance(workspace, dict):
        return workspace
    if "id" in result or "name" in result:
        return result
    return None


def _resolve_from_rows(
    identifier: str, rows: list[dict[str, Any]]
) -> tuple[int, str | None]:
    """Resolve a workspace name or ID against one already-fetched workspace list."""
    target = identifier.strip()
    if not target:
        raise ValueError("Workspace identifier must not be empty")
    if target.isdecimal():
        workspace_id = int(target)
        for row in rows:
            if _workspace_id(row.get("id")) == workspace_id:
                name = row.get("name")
                return workspace_id, name if isinstance(name, str) else None
        raise ValueError(f"Workspace {workspace_id} not found or not accessible")

    matches: list[tuple[int, str]] = []
    for row in rows:
        name = row.get("name")
        workspace_id = _workspace_id(row.get("id"))
        if (
            isinstance(name, str)
            and workspace_id is not None
            and name.casefold() == target.casefold()
            and workspace_id not in {match_id for match_id, _ in matches}
        ):
            matches.append((workspace_id, name))

    if len(matches) > 1:
        ids = ", ".join(str(workspace_id) for workspace_id, _ in matches)
        raise ValueError(
            f"Workspace name '{target}' is ambiguous; use an ID instead: {ids}"
        )
    if matches:
        return matches[0]
    raise ValueError(
        f"Workspace '{target}' not found. "
        "Use 'pydrime workspace list' to list available workspaces."
    )


def _resolve_workspace_target(
    client: DrimeClient, identifier: str
) -> tuple[int, str | None]:
    """Resolve a workspace target while enforcing the active profile selection."""
    target = identifier.strip()
    policy = config.execution_policy
    if target.casefold() == "personal" or target == "0":
        return policy.resolve_workspace(0), "Personal"
    if target.isdecimal():
        return policy.resolve_workspace(int(target)), None
    if policy.locked:
        raise DrimePolicyError(
            "A locked profile requires its pinned workspace ID, not a name lookup.",
            details={"profile": policy.profile_name},
        )
    rows = _workspace_rows(client.get_workspaces())
    if rows is None:
        raise ValueError("Could not retrieve workspaces")
    workspace_id, name = _resolve_from_rows(target, rows)
    return policy.resolve_workspace(workspace_id), name


def _workspace_label(workspace_id: int, name: str | None) -> str:
    """Format a workspace name and ID for human-readable output."""
    if workspace_id == 0:
        return "Personal (0)"
    return f"{name} ({workspace_id})" if name else str(workspace_id)


def _output_local_workspace(
    out: OutputFormatter, workspace_id: int, name: str | None
) -> None:
    """Render a local workspace selection in JSON or human-readable form."""
    data = {
        "id": workspace_id,
        "name": "Personal" if workspace_id == 0 else name,
        "personal": workspace_id == 0,
    }
    if out.json_output:
        out.output_json(data)
    else:
        out.info(f"Current workspace: {_workspace_label(workspace_id, name)}")


@click.group(invoke_without_command=True, no_args_is_help=False)
@click.pass_context
def workspace(ctx: Any) -> None:
    """Manage Drime workspaces."""
    if ctx.invoked_subcommand is not None:
        return

    out: OutputFormatter = ctx.obj["out"]
    workspace_id = config.get_default_workspace() or 0
    if workspace_id == 0:
        _output_local_workspace(out, 0, "Personal")
        return

    name = None
    if config.is_configured() or ctx.obj.get("api_key"):
        client = require_api_client(ctx, out)
        name = get_workspace_name(client, workspace_id)
    _output_local_workspace(out, workspace_id, name)


@workspace.command("list")
@click.pass_context
def workspace_list(ctx: Any) -> None:
    """List accessible workspaces."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_workspaces()
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)

    if out.json_output:
        out.output_json(result)
        return

    rows = _workspace_rows(result)
    if rows is None:
        out.warning("Unexpected workspaces response format")
        out.output_json(result)
        return

    default_workspace = config.get_default_workspace() or 0
    table_data = [
        {
            "default": "*" if default_workspace == 0 else "",
            "id": "0",
            "name": "Personal",
            "role": "",
            "owner": "",
            "members": "",
        }
    ]
    for row in rows:
        workspace_id = _workspace_id(row.get("id"))
        current_user = _as_dict(row.get("currentUser"))
        owner = _as_dict(row.get("owner"))
        name = row.get("name")
        table_data.append(
            {
                "default": "*" if workspace_id == default_workspace else "",
                "id": str(workspace_id) if workspace_id is not None else "",
                "name": name if isinstance(name, str) else "",
                "role": current_user.get("role_name", ""),
                "owner": owner.get("email", ""),
                "members": row.get("members_count", ""),
            }
        )
    out.output_table(table_data, ["default", "id", "name", "role", "owner", "members"])


@workspace.command("use")
@click.argument("workspace_target")
@click.pass_context
def workspace_use(ctx: Any, workspace_target: str) -> None:
    """Select a workspace by ID or name, or assert a locked profile's workspace."""
    out: OutputFormatter = ctx.obj["out"]
    target = workspace_target.strip()
    policy = config.execution_policy
    if policy.locked:
        try:
            if target.casefold() == "personal" or target == "0":
                workspace_id, name = policy.resolve_workspace(0), "Personal"
            elif target.isdecimal():
                workspace_id, name = policy.resolve_workspace(int(target)), None
            else:
                raise DrimePolicyError(
                    "A locked profile requires its pinned workspace ID, "
                    "not a name lookup.",
                    details={"profile": policy.profile_name},
                )
        except DrimeAPIError as exc:
            out.error(str(exc))
            ctx.exit(1)
        _output_local_workspace(out, workspace_id, name)
        return

    if target.casefold() == "personal" or target == "0":
        workspace_id, name = 0, "Personal"
    else:
        try:
            client = require_api_client(ctx, out)
            rows = _workspace_rows(client.get_workspaces())
            if rows is None:
                raise ValueError("Could not retrieve workspaces")
            workspace_id, name = _resolve_from_rows(target, rows)
        except (DrimeAPIError, ValueError) as exc:
            out.error(str(exc))
            ctx.exit(1)

    old_workspace = config.get_default_workspace() or 0
    config.save_default_workspace(workspace_id if workspace_id != 0 else None)
    if workspace_id != old_workspace:
        config.save_current_folder(None)

    if out.json_output:
        out.output_json(
            {
                "id": workspace_id,
                "name": "Personal" if workspace_id == 0 else name,
                "personal": workspace_id == 0,
            }
        )
    else:
        out.success(f"Using workspace: {_workspace_label(workspace_id, name)}")


@workspace.command("show")
@click.argument("workspace_target", required=False)
@click.pass_context
def workspace_show(ctx: Any, workspace_target: str | None) -> None:
    """Show workspace details, defaulting to the configured workspace."""
    out: OutputFormatter = ctx.obj["out"]
    if workspace_target is None:
        workspace_id = config.get_default_workspace() or 0
        name = "Personal" if workspace_id == 0 else None
    else:
        target = workspace_target.strip()
        if target.casefold() == "personal" or target == "0":
            workspace_id, name = 0, "Personal"
        else:
            try:
                workspace_id, name = _resolve_workspace_target(
                    require_api_client(ctx, out), target
                )
            except (DrimeAPIError, ValueError) as exc:
                out.error(str(exc))
                ctx.exit(1)

    if workspace_id == 0:
        data = {"id": 0, "name": "Personal", "personal": True}
        if out.json_output:
            out.output_json(data)
        else:
            out.output_table([data], ["id", "name", "personal"])
        return

    try:
        result = require_api_client(ctx, out).get_workspace(workspace_id)
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
        return

    details = _workspace_from_response(result)
    if details is None:
        out.warning("Unexpected workspace response format")
        out.output_json(result)
        return
    current_user = _as_dict(details.get("currentUser"))
    owner = _as_dict(details.get("owner"))
    avatar = details.get("avatar", "")
    if isinstance(avatar, dict):
        avatar = avatar.get("url", avatar.get("path", ""))
    if isinstance(avatar, (list, tuple, set)):
        avatar = ""
    owner_id = details.get("owner_id", owner.get("id", ""))
    data = {
        "id": details.get("id", workspace_id),
        "name": details.get("name", name or ""),
        "members": details.get("members_count", details.get("members", "")),
        "role": current_user.get("role_name", ""),
        "owner_id": owner_id,
        "created_at": details.get("created_at", ""),
        "updated_at": details.get("updated_at", ""),
        "avatar": avatar,
    }
    out.output_table([data], list(data))


@workspace.command("create")
@click.argument("name")
@click.pass_context
def workspace_create(ctx: Any, name: str) -> None:
    """Create a workspace without changing the active selection."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).create_workspace(name)
    except (DrimeAPIError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
        return
    created = _workspace_from_response(result)
    created_id = _workspace_id(created.get("id")) if created else None
    created_name = created.get("name") if created else name
    label = (
        _workspace_label(created_id, created_name) if created_id is not None else name
    )
    out.success(f"Created workspace: {label}")


@workspace.command("rename")
@click.argument("workspace_target")
@click.argument("new_name")
@click.pass_context
def workspace_rename(ctx: Any, workspace_target: str, new_name: str) -> None:
    """Rename a team workspace by ID or name."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        client = require_api_client(ctx, out)
        workspace_id, _ = _resolve_workspace_target(client, workspace_target)
        if workspace_id == 0:
            raise ValueError("Personal workspace cannot be renamed")
        result = client.update_workspace(workspace_id, new_name)
    except (DrimeAPIError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
        return
    updated = _workspace_from_response(result)
    updated_name = updated.get("name") if updated else new_name
    updated_id = _workspace_id(updated.get("id")) if updated else None
    out.success(
        "Renamed workspace: "
        f"{_workspace_label(updated_id or workspace_id, updated_name)}"
    )


@workspace.command("delete")
@click.argument("workspace_target")
@click.option("--yes", "-y", is_flag=True, help="Skip the confirmation prompt")
@click.pass_context
def workspace_delete(ctx: Any, workspace_target: str, yes: bool) -> None:
    """Delete a team workspace after explicit confirmation."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        client = require_api_client(ctx, out)
        workspace_id, name = _resolve_workspace_target(client, workspace_target)
        if workspace_id == 0:
            raise ValueError("Personal workspace cannot be deleted")
        if name is None:
            try:
                rows = _workspace_rows(client.get_workspaces())
            except DrimeAPIError:
                rows = None
            if rows is not None:
                name = next(
                    (
                        row.get("name")
                        for row in rows
                        if _workspace_id(row.get("id")) == workspace_id
                        and isinstance(row.get("name"), str)
                    ),
                    None,
                )
    except (DrimeAPIError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)

    label = f'"{name}" ({workspace_id})' if name else str(workspace_id)
    if not require_confirmation(
        ctx, out, yes, f"Permanently delete workspace {label}?", "delete a workspace"
    ):
        out.warning("Workspace deletion cancelled.")
        return

    try:
        result = client.delete_workspace(workspace_id)
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)

    current_workspace = config.get_default_workspace() or 0
    if workspace_id == current_workspace:
        config.save_default_workspace(None)
        config.save_current_folder(None)

    if out.json_output:
        out.output_json(result)
    elif workspace_id == current_workspace:
        out.success(f"Workspace {label} deleted. Falling back to personal storage.")
    else:
        out.success(f"Workspace {label} deleted")


@workspace.command("avatar")
@click.argument("workspace_target")
@click.argument(
    "image",
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
)
@click.pass_context
def workspace_avatar(ctx: Any, workspace_target: str, image: Path) -> None:
    """Upload a workspace avatar image."""
    out: OutputFormatter = ctx.obj["out"]
    mime_type, _ = mimetypes.guess_type(image.name)
    if not mime_type or not mime_type.startswith("image/"):
        out.error(f"Could not determine an image MIME type for '{image}'")
        ctx.exit(1)
    try:
        client = require_api_client(ctx, out)
        workspace_id, _ = _resolve_workspace_target(client, workspace_target)
        if workspace_id == 0:
            raise ValueError("Personal workspace cannot have an avatar")
        encoded = base64.b64encode(image.read_bytes()).decode("ascii")
        data_url = f"data:{mime_type};base64,{encoded}"
        result = client.upload_workspace_avatar(workspace_id, data_url)
    except (DrimeAPIError, OSError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
    else:
        out.success(f"Avatar uploaded for workspace {workspace_id}")


@workspace.command("roles")
@click.pass_context
def workspace_roles(ctx: Any) -> None:
    """List available workspace roles."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_workspace_roles()
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
        return

    pagination = result.get("pagination") if isinstance(result, dict) else None
    rows = pagination.get("data") if isinstance(pagination, dict) else None
    if rows is None and isinstance(result, dict):
        rows = result.get("data")
    if not isinstance(rows, list):
        out.warning("Unexpected workspace roles response format")
        out.output_json(result)
        return
    rows = [row for row in rows if isinstance(row, dict)]
    if not rows:
        out.warning("No workspace roles found")
        return
    out.output_table(rows, list(rows[0]))


@workspace.command("stats")
@click.argument("workspace_target", required=False)
@click.pass_context
def workspace_stats(ctx: Any, workspace_target: str | None) -> None:
    """Show aggregate file statistics for a workspace."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        client = require_api_client(ctx, out)
        if workspace_target is None:
            workspace_id = config.get_default_workspace() or 0
            name = "Personal" if workspace_id == 0 else None
        else:
            workspace_id, name = _resolve_workspace_target(client, workspace_target)
        result = client.get_workspace_file_stats(workspace_id)
    except (DrimeAPIError, ValueError) as exc:
        out.error(str(exc))
        ctx.exit(1)
    if out.json_output:
        out.output_json(result)
        return
    if not isinstance(result, dict):
        out.warning("Unexpected workspace statistics response format")
        out.output_json(result)
        return

    if workspace_id != 0 and name is None:
        name = get_workspace_name(client, workspace_id)
    data = {
        "Workspace": _workspace_label(workspace_id, name),
        "Files": result.get("files", ""),
        "Size": (
            out.format_size(result["size"])
            if isinstance(result.get("size"), int)
            else result.get("size", "")
        ),
    }
    out.output_table([data], list(data))


@click.command(name="list")
@click.option(
    "--workspace",
    "-w",
    type=int,
    default=None,
    help="Workspace ID (defaults to the configured workspace)",
)
@click.pass_context
def folders(ctx: Any, workspace: int | None) -> None:
    """List all folders in a workspace."""
    api_key = ctx.obj.get("api_key")
    out: OutputFormatter = ctx.obj["out"]
    workspace = (
        config.get_default_workspace() or 0
        if workspace is None
        else resolve_workspace_id(workspace)
    )
    if not config.is_configured() and not api_key:
        out.error("API key not configured.")
        out.info("Run 'pydrime init' to configure your API key")
        ctx.exit(1)

    try:
        client = DrimeClient(api_key=api_key)
        user_info = client.get_logged_user()
        if not user_info or not user_info.get("user"):
            out.error("Failed to get user information")
            ctx.exit(1)
        user_id = user_info["user"].get("id")
        if not user_id:
            out.error("User ID not found in response")
            ctx.exit(1)
        result = client.get_user_folders(user_id, workspace)
        if out.json_output:
            out.output_json(result)
            return
        if isinstance(result, dict) and "folders" in result:
            folders_list = result["folders"]
            if not folders_list:
                out.warning("No folders found")
                return
            table_data = [
                {
                    "id": str(folder.get("id", "")),
                    "name": folder.get("name", ""),
                    "parent_id": str(folder.get("parent_id") or "root"),
                    "path": folder.get("path", "/"),
                }
                for folder in folders_list
            ]
            out.output_table(
                table_data,
                ["id", "name", "parent_id", "path"],
                {
                    "id": "ID",
                    "name": "Name",
                    "parent_id": "Parent",
                    "path": "Path",
                },
            )
        else:
            out.warning("Unexpected response format")
            out.output_json(result)
    except DrimeAPIError as exc:
        out.error(str(exc))
        ctx.exit(1)
