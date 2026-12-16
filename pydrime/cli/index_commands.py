"""CLI commands for building and refreshing the local Drime inventory."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from ..config import config
from ..exceptions import DrimeAPIError
from ..index_store import (
    IndexStore,
    IndexStoreError,
    InventoryEntry,
    InventoryScan,
)
from ..models import FileEntriesResult, FileEntry
from ..output import OutputFormatter
from ..policy import Action, get_root_folder_id
from .api_command_helpers import require_api_client, resolve_workspace_id

_PAGE_SIZE = 100


class _IncompleteInventoryResponse(ValueError):
    """The remote response cannot prove that a full folder listing completed."""


@click.group()
def index() -> None:
    """Build and inspect the local, non-authoritative Drime inventory."""


@index.command("build")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def build(ctx: Any, workspace_id: int | None, database: Path | None) -> None:
    """Create or rebuild a complete local inventory generation."""
    _run_scan(ctx, workspace_id, database, action="build")


@index.command("refresh")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def refresh(ctx: Any, workspace_id: int | None, database: Path | None) -> None:
    """Refresh the inventory, publishing only after a complete remote traversal."""
    _run_scan(ctx, workspace_id, database, action="refresh")


@index.command("search")
@click.argument("pattern")
@click.option("--account-id", default=None, help="Select one cached account namespace.")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option("--limit", type=click.IntRange(min=1, max=1000), default=100)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def search(
    ctx: Any,
    pattern: str,
    account_id: str | None,
    workspace_id: int | None,
    limit: int,
    database: Path | None,
) -> None:
    """Search cached entry names and relative paths with a SQLite GLOB pattern."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        if not pattern.strip():
            raise ValueError("pattern must be a non-empty string")
        policy = config.execution_policy
        policy.require(Action.READ)
        resolved_workspace = resolve_workspace_id(workspace_id)
        root_folder_id = get_root_folder_id(policy)
        store = IndexStore(database)
        selected_account = _resolve_offline_account_id(
            store, resolved_workspace, root_folder_id, account_id
        )
        entries = (
            []
            if selected_account is None
            else store.search_entries(
                selected_account,
                resolved_workspace,
                root_folder_id,
                pattern,
                limit=limit,
            )
        )
        out.set_context(workspace_id=resolved_workspace, root_folder_id=root_folder_id)
    except DrimeAPIError as error:
        out.error(error)
        ctx.exit(1)
    except (IndexStoreError, OSError):
        out.error("The local inventory is unavailable or invalid.")
        ctx.exit(1)
    except (TypeError, ValueError) as error:
        out.error(str(error))
        ctx.exit(1)

    rows = [_entry_search_row(entry) for entry in entries]
    result = {
        "pattern": pattern,
        "account_id": selected_account,
        "workspace_id": resolved_workspace,
        "root_folder_id": root_folder_id,
        "entries": rows,
    }
    if out.json_output:
        out.output_json(result)
    elif rows:
        out.output_table(
            rows, ["entry_id", "name", "path", "kind", "size", "remote_updated_at"]
        )
    else:
        out.warning(f"No inventory entries match {pattern!r}.")


@index.command("status")
@click.option("--account-id", default=None, help="Limit status to one cached account.")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def status(
    ctx: Any,
    account_id: str | None,
    workspace_id: int | None,
    database: Path | None,
) -> None:
    """Show complete inventory generations without contacting Drime."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        policy = config.execution_policy
        policy.require(Action.READ)
        resolved_workspace = resolve_workspace_id(workspace_id)
        root_folder_id = get_root_folder_id(policy)
        store = IndexStore(database)
        selected_accounts = (
            [_validate_account_id(account_id)]
            if account_id is not None
            else store.list_account_ids(resolved_workspace, root_folder_id)
        )
        namespaces = [
            _namespace_status(
                store, selected_account, resolved_workspace, root_folder_id
            )
            for selected_account in selected_accounts
        ]
        out.set_context(workspace_id=resolved_workspace, root_folder_id=root_folder_id)
    except DrimeAPIError as error:
        out.error(error)
        ctx.exit(1)
    except (IndexStoreError, OSError):
        out.error("The local inventory is unavailable or invalid.")
        ctx.exit(1)
    except (TypeError, ValueError) as error:
        out.error(str(error))
        ctx.exit(1)

    result = {
        "workspace_id": resolved_workspace,
        "root_folder_id": root_folder_id,
        "namespaces": namespaces,
    }
    if out.json_output:
        out.output_json(result)
    elif namespaces:
        rows = [
            {
                "account_id": item["account_id"],
                "entry_count": item["entry_count"],
                "latest_scan_id": (
                    item["latest_complete_scan"]["id"]
                    if item["latest_complete_scan"]
                    else ""
                ),
                "completed_at": (
                    item["latest_complete_scan"]["completed_at"]
                    if item["latest_complete_scan"]
                    else ""
                ),
            }
            for item in namespaces
        ]
        out.output_table(
            rows, ["account_id", "entry_count", "latest_scan_id", "completed_at"]
        )
    else:
        out.warning("No inventory generations exist for this workspace and root.")


@index.command("diff")
@click.option("--account-id", default=None, help="Select one cached account namespace.")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def diff(
    ctx: Any,
    account_id: str | None,
    workspace_id: int | None,
    database: Path | None,
) -> None:
    """Compare the two latest complete local generations without applying changes."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        policy = config.execution_policy
        policy.require(Action.READ)
        resolved_workspace = resolve_workspace_id(workspace_id)
        root_folder_id = get_root_folder_id(policy)
        store = IndexStore(database)
        selected_account = _resolve_offline_account_id(
            store, resolved_workspace, root_folder_id, account_id
        )
        latest = (
            store.get_latest_complete_scan(
                selected_account, resolved_workspace, root_folder_id
            )
            if selected_account is not None
            else None
        )
        previous = (
            store.get_previous_complete_scan(
                selected_account, resolved_workspace, root_folder_id
            )
            if selected_account is not None
            else None
        )
        result = _diff_result(
            store,
            selected_account,
            resolved_workspace,
            root_folder_id,
            previous,
            latest,
        )
        out.set_context(workspace_id=resolved_workspace, root_folder_id=root_folder_id)
    except DrimeAPIError as error:
        out.error(error)
        ctx.exit(1)
    except (IndexStoreError, OSError):
        out.error("The local inventory is unavailable or invalid.")
        ctx.exit(1)
    except (TypeError, ValueError) as error:
        out.error(str(error))
        ctx.exit(1)

    if out.json_output:
        out.output_json(result)
    elif result["baseline_available"]:
        rows = [
            {"change": "added", "entry_id": row["entry_id"], "path": row["path"]}
            for row in result["added"]
        ]
        rows.extend(
            {"change": "removed", "entry_id": row["entry_id"], "path": row["path"]}
            for row in result["removed"]
        )
        rows.extend(
            {
                "change": "changed",
                "entry_id": row["entry_id"],
                "path": row["after"]["path"],
            }
            for row in result["changed"]
        )
        out.output_table(rows, ["change", "entry_id", "path"])
    else:
        out.warning("A previous complete generation is required to calculate a diff.")


@index.command("export")
@click.option(
    "--json", "json_export", is_flag=True, help="Emit the full snapshot as JSON."
)
@click.option("--account-id", default=None, help="Select one cached account namespace.")
@click.option("--workspace", "workspace_id", type=click.IntRange(min=0), default=None)
@click.option(
    "--output",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Write the JSON snapshot to this path.",
)
@click.option(
    "--database",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="SQLite database path (defaults to the private PyDrime cache).",
)
@click.pass_context
def export(
    ctx: Any,
    json_export: bool,
    account_id: str | None,
    workspace_id: int | None,
    output: Path | None,
    database: Path | None,
) -> None:
    """Export the latest complete local inventory generation."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        policy = config.execution_policy
        policy.require(Action.READ)
        resolved_workspace = resolve_workspace_id(workspace_id)
        root_folder_id = get_root_folder_id(policy)
        store = IndexStore(database)
        selected_account = _resolve_offline_account_id(
            store, resolved_workspace, root_folder_id, account_id
        )
        latest = (
            store.get_latest_complete_scan(
                selected_account, resolved_workspace, root_folder_id
            )
            if selected_account is not None
            else None
        )
        entries = store.get_scan_entries(latest.id) if latest is not None else []
        snapshot = {
            "schema": "pydrime.index.v1",
            "authoritative": False,
            "account_id": selected_account,
            "workspace_id": resolved_workspace,
            "root_folder_id": root_folder_id,
            "scan": _scan_row(latest) if latest is not None else None,
            "entries": [_inventory_export_row(entry) for entry in entries],
        }
        out.set_context(workspace_id=resolved_workspace, root_folder_id=root_folder_id)
        if output is not None:
            output.write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
    except DrimeAPIError as error:
        out.error(error)
        ctx.exit(1)
    except (IndexStoreError, OSError):
        out.error("The local inventory is unavailable or invalid.")
        ctx.exit(1)
    except (TypeError, ValueError) as error:
        out.error(str(error))
        ctx.exit(1)

    if output is not None:
        if out.json_output:
            out.output_json(
                {"output": str(output), "entry_count": len(snapshot["entries"])}
            )
        else:
            out.success(f"Exported {len(snapshot['entries'])} entries to {output}.")
    elif json_export or out.json_output:
        out.output_json(snapshot)
    else:
        out.success(
            f"Inventory contains {len(snapshot['entries'])} entries. "
            "Use --json or --output to export the snapshot."
        )


def _diff_result(
    store: IndexStore,
    account_id: str | None,
    workspace_id: int,
    root_folder_id: int | None,
    previous: InventoryScan | None,
    latest: InventoryScan | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "account_id": account_id,
        "workspace_id": workspace_id,
        "root_folder_id": root_folder_id,
        "from_scan": _scan_row(previous) if previous is not None else None,
        "to_scan": _scan_row(latest) if latest is not None else None,
        "baseline_available": previous is not None and latest is not None,
        "authoritative": False,
        "added": [],
        "removed": [],
        "changed": [],
    }
    if account_id is None or previous is None or latest is None:
        return result

    before_entries = {
        entry.entry_id: entry for entry in store.get_scan_entries(previous.id)
    }
    after_entries = {
        entry.entry_id: entry for entry in store.get_scan_entries(latest.id)
    }
    added_ids = after_entries.keys() - before_entries.keys()
    removed_ids = before_entries.keys() - after_entries.keys()
    shared_ids = before_entries.keys() & after_entries.keys()
    result["added"] = [
        _inventory_summary(after_entries[entry_id])
        for entry_id in sorted(
            added_ids, key=lambda item: (after_entries[item].path, item)
        )
    ]
    result["removed"] = [
        _inventory_summary(before_entries[entry_id])
        for entry_id in sorted(
            removed_ids, key=lambda item: (before_entries[item].path, item)
        )
    ]
    changes = []
    changed_fields = (
        "parent_id",
        "name",
        "path",
        "kind",
        "size",
        "opaque_download_id",
        "remote_file_hash",
        "remote_updated_at",
    )
    for entry_id in shared_ids:
        before = before_entries[entry_id]
        after = after_entries[entry_id]
        fields = [
            field_name
            for field_name in changed_fields
            if getattr(before, field_name) != getattr(after, field_name)
        ]
        if fields:
            changes.append(
                {
                    "entry_id": entry_id,
                    "fields": fields,
                    "before": _inventory_summary(before),
                    "after": _inventory_summary(after),
                }
            )
    result["changed"] = sorted(
        changes, key=lambda item: (item["after"]["path"], item["entry_id"])
    )
    return result


def _inventory_summary(entry: InventoryEntry) -> dict[str, Any]:
    return {
        "entry_id": entry.entry_id,
        "parent_id": entry.parent_id,
        "name": entry.name,
        "path": entry.path,
        "kind": entry.kind,
        "size": entry.size,
        "remote_updated_at": entry.remote_updated_at,
    }


def _inventory_export_row(entry: InventoryEntry) -> dict[str, Any]:
    return {
        **_inventory_summary(entry),
        "opaque_download_id": entry.opaque_download_id,
        "remote_file_hash": entry.remote_file_hash,
        "last_seen_scan_id": entry.last_seen_scan_id,
    }


def _resolve_offline_account_id(
    store: IndexStore,
    workspace_id: int,
    root_folder_id: int | None,
    requested_account_id: str | None,
) -> str | None:
    if requested_account_id is not None:
        return _validate_account_id(requested_account_id)
    account_ids = store.list_account_ids(workspace_id, root_folder_id)
    complete_account_ids = [
        cached_account_id
        for cached_account_id in account_ids
        if store.get_latest_complete_scan(
            cached_account_id, workspace_id, root_folder_id
        )
        is not None
    ]
    if len(complete_account_ids) > 1:
        raise ValueError(
            "Multiple cached account namespaces match; provide --account-id. "
            "Use 'pydrime index status' to inspect them."
        )
    return complete_account_ids[0] if complete_account_ids else None


def _validate_account_id(account_id: str) -> str:
    if not isinstance(account_id, str) or not account_id.strip():
        raise ValueError("account_id must be a non-empty authenticated identifier")
    return account_id.strip()


def _namespace_status(
    store: IndexStore,
    account_id: str,
    workspace_id: int,
    root_folder_id: int | None,
) -> dict[str, Any]:
    latest = store.get_latest_complete_scan(account_id, workspace_id, root_folder_id)
    recent = store.list_scans(account_id, workspace_id, root_folder_id, limit=10)
    return {
        "account_id": account_id,
        "entry_count": len(store.get_entries(account_id, workspace_id, root_folder_id)),
        "latest_complete_scan": _scan_row(latest) if latest is not None else None,
        "recent_scans": [_scan_row(scan) for scan in recent],
    }


def _scan_row(scan: InventoryScan) -> dict[str, Any]:
    return {
        "id": scan.id,
        "started_at": scan.started_at,
        "completed_at": scan.completed_at,
        "complete": scan.complete,
        "aborted": scan.aborted,
    }


def _entry_search_row(entry: InventoryEntry) -> dict[str, Any]:
    return {
        "entry_id": entry.entry_id,
        "name": entry.name,
        "path": entry.path,
        "kind": entry.kind,
        "size": entry.size,
        "remote_updated_at": entry.remote_updated_at,
    }


def _run_scan(
    ctx: Any,
    requested_workspace_id: int | None,
    database: Path | None,
    *,
    action: str,
) -> None:
    out: OutputFormatter = ctx.obj["out"]
    try:
        policy = config.execution_policy
        policy.require(Action.READ)
        workspace_id = resolve_workspace_id(requested_workspace_id)
        root_folder_id = get_root_folder_id(policy)
        store = IndexStore(database)
        client = require_api_client(ctx, out)
        account_id = _authenticated_account_id(client.get_logged_user())
        out.set_context(workspace_id=workspace_id, root_folder_id=root_folder_id)

        with store.scan(account_id, workspace_id, root_folder_id) as scan_id:
            entry_count = _scan_remote_tree(
                client,
                store,
                scan_id,
                workspace_id=workspace_id,
                root_folder_id=root_folder_id,
            )
        completed_scan = store.get_scan(scan_id)
        if completed_scan is None or not completed_scan.complete:
            raise IndexStoreError("The completed inventory generation is unavailable.")
    except (DrimeAPIError, IndexStoreError, OSError, TypeError, ValueError):
        out.error(
            "The inventory scan failed. Any previous complete generation was retained."
        )
        ctx.exit(1)

    result = {
        "action": action,
        "scan_id": completed_scan.id,
        "entry_count": entry_count,
        "workspace_id": workspace_id,
        "root_folder_id": root_folder_id,
        "complete": True,
        "completed_at": completed_scan.completed_at,
    }
    if out.json_output:
        out.output_json(result)
    else:
        out.success(
            f"Inventory {action} completed with {entry_count} entries "
            f"(scan {completed_scan.id})."
        )


def _scan_remote_tree(
    client: Any,
    store: IndexStore,
    scan_id: int,
    *,
    workspace_id: int,
    root_folder_id: int | None,
) -> int:
    pending_folders: list[tuple[int | None, str]] = [(root_folder_id, "")]
    visited_folders = {root_folder_id} if root_folder_id is not None else set()
    entry_count = 0

    while pending_folders:
        folder_id, path_prefix = pending_folders.pop()
        page = 1
        while True:
            response = client.get_file_entries(
                per_page=_PAGE_SIZE,
                page=page,
                parent_ids=[0 if folder_id is None else folder_id],
                workspace_id=workspace_id,
            )
            entries, has_next_page = _read_listing_page(response, page)
            staged_entries = [
                _to_inventory_entry(entry, path_prefix) for entry in entries
            ]
            entry_count += store.add_entries(scan_id, staged_entries)

            for entry in entries:
                if entry.is_folder and entry.id not in visited_folders:
                    visited_folders.add(entry.id)
                    entry_path = _join_path(path_prefix, entry.name)
                    pending_folders.append((entry.id, entry_path))

            if not has_next_page:
                break
            page += 1

    return entry_count


def _read_listing_page(
    response: Any, requested_page: int
) -> tuple[list[FileEntry], bool]:
    if not isinstance(response, dict) or not isinstance(response.get("data"), list):
        raise _IncompleteInventoryResponse(
            "A listing page had an invalid response shape."
        )

    result = FileEntriesResult.from_api_response(response)
    entries = result.entries
    if len(entries) != len(response["data"]):
        raise _IncompleteInventoryResponse("A listing page contained invalid entries.")

    current_page = response.get("current_page")
    last_page = response.get("last_page")
    if current_page is None and last_page is None:
        if len(entries) >= _PAGE_SIZE:
            raise _IncompleteInventoryResponse(
                "A full listing page omitted pagination metadata."
            )
        return entries, False
    if (
        type(current_page) is not int
        or type(last_page) is not int
        or current_page != requested_page
        or last_page < current_page
    ):
        raise _IncompleteInventoryResponse("Listing pagination metadata was invalid.")
    return entries, current_page < last_page


def _to_inventory_entry(entry: FileEntry, path_prefix: str) -> InventoryEntry:
    parent_id = entry.parent_id
    if parent_id is not None and type(parent_id) is not int:
        raise _IncompleteInventoryResponse("A listing entry had an invalid parent ID.")
    if parent_id == 0:
        parent_id = None
    return InventoryEntry(
        entry_id=entry.id,
        parent_id=parent_id,
        name=entry.name,
        path=_join_path(path_prefix, entry.name),
        kind=entry.type,
        size=entry.file_size,
        opaque_download_id=entry.hash or None,
        remote_file_hash=entry.file_hash,
        remote_updated_at=entry.updated_at,
    )


def _join_path(prefix: str, name: str) -> str:
    return f"{prefix}/{name}" if prefix else name


def _authenticated_account_id(response: Any) -> str:
    user = response.get("user") if isinstance(response, dict) else None
    account_id = user.get("id") if isinstance(user, dict) else None
    if type(account_id) is int and account_id > 0:
        return str(account_id)
    if isinstance(account_id, str) and account_id.strip():
        return account_id.strip()
    raise ValueError("The authenticated user response did not contain a stable ID.")
