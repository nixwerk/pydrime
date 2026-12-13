"""CLI commands for Drime file-entry and folder API operations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from ..config import config
from ..exceptions import DrimeAPIError
from ..hashing import sha256_file
from ..integrity import IntegrityService, IntegrityStatus
from ..output import OutputFormatter
from ..policy import get_root_folder_id
from .api_command_helpers import prompt_secret, require_api_client, resolve_workspace_id


def _render_result(out: OutputFormatter, result: Any) -> None:
    if out.json_output:
        out.output_json(result)
    elif isinstance(result, list):
        columns = (
            list(result[0].keys()) if result and isinstance(result[0], dict) else []
        )
        out.output_table(result, columns)
    elif isinstance(result, dict):
        rows = [
            {
                "field": key,
                "value": (
                    value
                    if isinstance(value, (str, int, float, bool))
                    else json.dumps(value)
                ),
            }
            for key, value in result.items()
        ]
        out.output_table(rows, ["field", "value"])
    else:
        out.print(str(result))


def _resolve_entry_id(client: Any, identifier: str, workspace_id: int) -> int:
    try:
        return int(identifier)
    except ValueError:
        return client.resolve_entry_identifier(
            identifier=identifier,
            parent_id=(
                config.get_current_folder()
                or get_root_folder_id(config.execution_policy)
            ),
            workspace_id=workspace_id,
        )


def _handle_error(ctx: Any, out: OutputFormatter, error: Exception) -> None:
    out.error(str(error))
    ctx.exit(1)


@click.command(name="update-entry")
@click.argument("entry_identifier", type=str)
@click.option("--name", help="New file or folder name")
@click.option("--description", help="New description")
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def update_entry(
    ctx: Any,
    entry_identifier: str,
    name: str | None,
    description: str | None,
    workspace: int | None,
) -> None:
    """Update a file or folder entry by ID or name.

    At least one of ``--name`` or ``--description`` must be provided.
    """
    out: OutputFormatter = ctx.obj["out"]
    if name is None and description is None:
        raise click.UsageError("Provide at least one of --name or --description")

    try:
        client = require_api_client(ctx, out)
        workspace_id = resolve_workspace_id(workspace)
        entry_id = _resolve_entry_id(client, entry_identifier, workspace_id)
        result = client.update_file_entry(
            entry_id,
            name=name,
            description=description,
            workspace_id=workspace_id,
        )
        _render_result(out, result)
    except (DrimeAPIError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("entry_id", type=int)
@click.option(
    "--last-modified",
    type=int,
    help="Original modification time in epoch ms",
)
@click.option("--exif-json", help="EXIF metadata as a JSON object")
@click.option("--live-photo-cid", help="Live Photo content identifier")
@click.pass_context
def metadata(
    ctx: Any,
    entry_id: int,
    last_modified: int | None,
    exif_json: str | None,
    live_photo_cid: str | None,
) -> None:
    """Set file modification time, EXIF data, or Live Photo metadata."""
    out: OutputFormatter = ctx.obj["out"]
    exif_data: dict[str, Any] | None = None
    if exif_json is not None:
        try:
            parsed = json.loads(exif_json)
        except json.JSONDecodeError as exc:
            _handle_error(ctx, out, ValueError(f"Invalid EXIF JSON: {exc.msg}"))
            return
        if not isinstance(parsed, dict):
            _handle_error(ctx, out, ValueError("EXIF JSON must be an object"))
            return
        exif_data = parsed
    try:
        result = require_api_client(ctx, out).set_file_metadata(
            entry_id,
            last_modified=last_modified,
            exif_data=exif_data,
            live_photo_cid=live_photo_cid,
        )
        _render_result(out, result)
    except (DrimeAPIError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("items", nargs=-1, required=True)
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def mv(ctx: Any, items: tuple[str, ...], workspace: int | None) -> None:
    """Move entries to a destination folder. Use 0 for the workspace root."""
    out: OutputFormatter = ctx.obj["out"]
    if len(items) < 2:
        _handle_error(
            ctx, out, ValueError("Provide at least one entry and a destination")
        )
    workspace_id = resolve_workspace_id(workspace)
    try:
        client = require_api_client(ctx, out)
        entry_ids = [
            _resolve_entry_id(client, item, workspace_id) for item in items[:-1]
        ]
        destination_id = _resolve_entry_id(client, items[-1], workspace_id)
        result = client.move_file_entries(
            entry_ids, destination_id=destination_id, workspace_id=workspace_id
        )
        _render_result(out, result)
    except (DrimeAPIError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("items", nargs=-1, required=True)
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def cp(ctx: Any, items: tuple[str, ...], workspace: int | None) -> None:
    """Duplicate entries, optionally specifying a final destination folder."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        client = require_api_client(ctx, out)
        destination_id = None
        source_items = items
        if len(items) > 1:
            source_items = items[:-1]
            destination_id = _resolve_entry_id(client, items[-1], workspace_id)
        entry_ids = [
            _resolve_entry_id(client, item, workspace_id) for item in source_items
        ]
        result = client.duplicate_file_entries(
            entry_ids, destination_id=destination_id, workspace_id=workspace_id
        )
        _render_result(out, result)
    except (DrimeAPIError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("entry_ids", nargs=-1, type=int, required=True)
@click.pass_context
def restore(ctx: Any, entry_ids: tuple[int, ...]) -> None:
    """Restore entries from the trash."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).restore_file_entries(list(entry_ids))
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command(name="hash-check")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def hash_check(ctx: Any, path: Path, workspace: int | None) -> None:
    """Check whether a local file's SHA-256 hash exists in Drime."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        file_hash = sha256_file(path)
        result = require_api_client(ctx, out).check_file_hash(file_hash, workspace_id)
        _render_result(out, result)
    except (DrimeAPIError, OSError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command(name="verify-integrity")
@click.argument("entry_id", type=int)
@click.option(
    "--file",
    "file_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option("--sha256", help="Expected SHA-256 digest")
@click.pass_context
def verify_integrity(
    ctx: Any, entry_id: int, file_path: Path | None, sha256: str | None
) -> None:
    """Verify a remote entry using a local file or SHA-256 digest."""
    out: OutputFormatter = ctx.obj["out"]
    if (file_path is None) == (sha256 is None):
        _handle_error(ctx, out, ValueError("Provide exactly one of --file or --sha256"))
    try:
        client = require_api_client(ctx, out)
        service = IntegrityService(client)
        result = (
            service.verify_file(entry_id, file_path)
            if file_path is not None
            else service.verify_entry(entry_id, sha256 or "")
        )
        payload = {
            "entry_id": result.entry_id,
            "status": result.status.value,
            "expected_sha256": result.expected_sha256,
            "server_sha256": result.server_sha256,
            "reason": result.reason,
        }
        if result.status is IntegrityStatus.VERIFIED:
            if out.json_output:
                out.output_json(payload, ok=True)
            else:
                out.print("Integrity verified")
                out.print(f"  Entry ID: {result.entry_id}")
                out.print(f"  Expected: {result.expected_sha256}")
                out.print(f"  Server:   {result.server_sha256}")
            return

        message = (
            "Integrity mismatch"
            if result.status is IntegrityStatus.MISMATCH
            else "Integrity could not be verified"
        )
        if out.json_output:
            out.output_json(payload, ok=False, error=message)
            ctx.exit(1)

        out.print(message)
        out.print(f"  Entry ID: {result.entry_id}")
        out.print(f"  Expected: {result.expected_sha256}")
        out.print(f"  Server:   {result.server_sha256 or 'unavailable'}")
        if result.reason is not None:
            out.print(f"  Reason:   {result.reason}")
        ctx.exit(1)
    except (DrimeAPIError, OSError, ValueError) as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("entry_id", type=int)
@click.option(
    "--parent",
    "parent_id",
    type=int,
    required=True,
    help="Destination folder ID; use 0 for root",
)
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.option(
    "--password",
    is_flag=True,
    help="Prompt for an archive password without placing it in shell history",
)
@click.pass_context
def extract(
    ctx: Any,
    entry_id: int,
    parent_id: int,
    workspace: int | None,
    password: bool,
) -> None:
    """Extract an archive into a folder, prompting securely when needed."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        client = require_api_client(ctx, out)
        archive_password = (
            prompt_secret(ctx, out, "Archive password", err=True) if password else None
        )
        workspace_id = resolve_workspace_id(workspace)
        result = client.extract_archive(
            entry_id,
            parent_id,
            password=archive_password,
            workspace_id=workspace_id,
        )
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command(name="count")
@click.argument("folder_id", type=int)
@click.pass_context
def folder_count(ctx: Any, folder_id: int) -> None:
    """Show the number of entries in a folder."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_folder_count(folder_id)
        if out.json_output:
            out.output_json({"count": result})
        else:
            out.print(str(result))
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command(name="path")
@click.argument("folder_hash")
@click.pass_context
def folder_path(ctx: Any, folder_hash: str) -> None:
    """Show a folder path by its opaque Drime hash."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_folder_path(folder_hash)
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command(name="available-name")
@click.argument("name")
@click.option("--parent", "parent_id", type=int, default=None, help="Parent folder ID")
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def available_name(
    ctx: Any, name: str, parent_id: int | None, workspace: int | None
) -> None:
    """Get an available name in a folder and workspace."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        result = require_api_client(ctx, out).get_available_name(
            name, parent_id=parent_id, workspace_id=workspace_id
        )
        if out.json_output:
            out.output_json({"name": result})
        else:
            out.print(result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("query", required=False)
@click.pass_context
def tags(ctx: Any, query: str | None) -> None:
    """List file tags, optionally filtered by query text."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        result = require_api_client(ctx, out).get_file_tags(query)
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.argument("file_id", type=int)
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def backups(ctx: Any, file_id: int, workspace: int | None) -> None:
    """Show backup history for a file."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        result = require_api_client(ctx, out).get_file_backup_history(
            file_id, workspace_id
        )
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)


@click.command()
@click.option("--url", required=True, help="Source file URL")
@click.option("--filename", required=True, help="Original filename")
@click.option(
    "--format", "output_format", required=True, help="Requested output format"
)
@click.option("--workspace", type=int, default=None, help="Workspace ID")
@click.pass_context
def convert(
    ctx: Any, url: str, filename: str, output_format: str, workspace: int | None
) -> None:
    """Convert a remote file to another format."""
    out: OutputFormatter = ctx.obj["out"]
    workspace_id = resolve_workspace_id(workspace)
    try:
        result = require_api_client(ctx, out).convert_file(
            url, filename, output_format, workspace_id
        )
        _render_result(out, result)
    except DrimeAPIError as exc:
        _handle_error(ctx, out, exc)
