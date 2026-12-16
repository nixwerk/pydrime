"""CLI discovery commands for stable operation metadata."""

from __future__ import annotations

from typing import Any

import click

from ..operations import OperationDescriptor, build_operation_registry
from ..output import OutputFormatter


@click.group()
def operations() -> None:
    """Discover registered PyDrime operations."""


@operations.command("list")
@click.pass_context
def operations_list(ctx: Any) -> None:
    """List registered operations in stable ID order."""
    out: OutputFormatter = ctx.obj["out"]
    descriptors = build_operation_registry()
    if out.json_output:
        out.output_json({"operations": [item.to_dict() for item in descriptors]})
        return

    out.output_table(
        [_table_row(item) for item in descriptors],
        ["id", "summary", "cli_paths", "drime_scopes", "policy_actions"],
    )


@operations.command("show")
@click.argument("operation_id")
@click.pass_context
def operations_show(ctx: Any, operation_id: str) -> None:
    """Show metadata for one stable operation ID."""
    out: OutputFormatter = ctx.obj["out"]
    descriptor = next(
        (item for item in build_operation_registry() if item.id == operation_id),
        None,
    )
    if descriptor is None:
        out.error(f"Unknown operation ID: {operation_id}")
        ctx.exit(1)

    if out.json_output:
        out.output_json({"operation": descriptor.to_dict()})
        return

    out.print_summary(
        f"Operation: {descriptor.id}",
        _summary_items(descriptor),
    )


def _table_row(descriptor: OperationDescriptor) -> dict[str, str]:
    """Return the compact row used by the human-readable list."""
    metadata = descriptor.to_dict()
    return {
        "id": descriptor.id,
        "summary": descriptor.summary,
        "cli_paths": ", ".join(descriptor.cli_paths),
        "drime_scopes": ", ".join(metadata["drime_scopes"]),
        "policy_actions": ", ".join(metadata["policy_actions"]),
    }


def _summary_items(descriptor: OperationDescriptor) -> list[tuple[str, str]]:
    """Return stable operation metadata for the human-readable detail view."""
    metadata = descriptor.to_dict()
    return [
        ("Summary", descriptor.summary),
        ("CLI paths", ", ".join(descriptor.cli_paths)),
        ("Drime scopes", ", ".join(metadata["drime_scopes"])),
        ("Policy actions", ", ".join(metadata["policy_actions"])),
        ("Contract IDs", ", ".join(descriptor.contract_ids)),
        ("Side effects", ", ".join(metadata["side_effects"])),
        ("Destructive", str(descriptor.destructive)),
        ("External disclosure", str(descriptor.external_disclosure)),
        ("Local filesystem access", ", ".join(metadata["local_fs_access"])),
        ("Replay safety", descriptor.replay_safety.value),
    ]
