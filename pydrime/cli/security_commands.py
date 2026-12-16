"""Profile and capability inspection commands for agent execution."""

from __future__ import annotations

from typing import Any

import click

from ..config import config
from ..operations import OperationRunner
from ..output import OutputFormatter
from ..policy import Action, parse_action


@click.command()
@click.pass_context
def capabilities(ctx: Any) -> None:
    """Show command requirements and the active profile's safe capabilities."""
    out: OutputFormatter = ctx.obj["out"]
    report = OperationRunner(config.execution_context).run("agent.capabilities")
    if out.json_output:
        out.output_json(report)
    else:
        out.print_summary(
            "Capabilities",
            [
                ("Profile", str(report["profile"])),
                ("Credential type", str(report["credential_type"])),
                ("Workspace", str(report["workspace_id"])),
                ("Root folder", str(report["root_folder_id"])),
                ("Locked", str(report["locked"])),
            ],
        )
        out.output_table(
            [
                {
                    "command": name,
                    "drime_scopes": ", ".join(item["drime_scopes"]),
                    "policy_actions": ", ".join(item["policy_actions"]),
                }
                for name, item in report["commands"].items()
            ],
            ["command", "drime_scopes", "policy_actions"],
        )


@click.group()
def profile() -> None:
    """Inspect and manage named execution profiles."""


@profile.command("show")
@click.pass_context
def profile_show(ctx: Any) -> None:
    """Show active profile metadata without credential values."""
    out: OutputFormatter = ctx.obj["out"]
    info = config.get_profile_info()
    if out.json_output:
        out.output_json(info)
    else:
        out.print_summary(
            f"Profile: {info['name']}",
            [
                (key.replace("_", " ").title(), str(value))
                for key, value in info.items()
                if key != "name"
            ],
        )


@profile.command("list")
@click.pass_context
def profile_list(ctx: Any) -> None:
    """List available profile names and the active default."""
    out: OutputFormatter = ctx.obj["out"]
    data = {
        "default_profile": config.default_profile,
        "active_profile": config.profile_name,
        "profiles": config.list_profiles(),
    }
    if out.json_output:
        out.output_json(data)
    else:
        out.output_table(
            [{"name": name} for name in data["profiles"]],
            ["name"],
        )


@profile.command("create")
@click.argument("name")
@click.option("--workspace", type=int, required=True, help="Pinned workspace ID")
@click.option(
    "--root-folder",
    type=int,
    default=None,
    help="Optional contained root folder ID",
)
@click.option(
    "--credential",
    default="config:default",
    help="config:default or env:VARIABLE_NAME",
)
@click.option(
    "--allow",
    "allow_actions",
    default="read",
    help="Comma-separated policy actions",
)
@click.option(
    "--deny",
    "deny_actions",
    default="delete,delete-forever,share,workspace-admin,vault",
    help="Comma-separated policy actions to deny",
)
@click.option(
    "--activate",
    is_flag=True,
    help="Make this the default and active profile",
)
@click.pass_context
def profile_create(
    ctx: Any,
    name: str,
    workspace: int,
    root_folder: int | None,
    credential: str,
    allow_actions: str,
    deny_actions: str,
    activate: bool,
) -> None:
    """Create a locked profile with a pinned workspace and explicit actions."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        allowed = _parse_actions(allow_actions)
        denied = _parse_actions(deny_actions)
        config.create_profile(
            name,
            credential=credential,
            workspace_id=workspace,
            root_folder_id=root_folder,
            allowed_actions=allowed,
            denied_actions=denied,
            activate=activate,
        )
        result = {"created": name, "active": activate}
        if out.json_output:
            out.output_json(result)
        else:
            out.success(f"Created profile '{name}'.")
    except (ValueError, click.BadParameter) as exc:
        out.error(str(exc))
        ctx.exit(1)


@profile.command("use")
@click.argument("name")
@click.pass_context
def profile_use(ctx: Any, name: str) -> None:
    """Set the profile used when --profile is not supplied."""
    out: OutputFormatter = ctx.obj["out"]
    try:
        config.set_default_profile(name)
        result = {"default_profile": name}
        if out.json_output:
            out.output_json(result)
        else:
            out.success(f"Default profile is now '{name}'.")
    except ValueError as exc:
        out.error(str(exc))
        ctx.exit(1)


@click.group()
def auth() -> None:
    """Inspect local token configuration."""


@auth.command("status")
@click.pass_context
def auth_status(ctx: Any) -> None:
    """Show token configuration without exposing credentials."""
    out: OutputFormatter = ctx.obj["out"]
    data = {
        "configured": config.is_configured(),
        "credential_type": config.execution_context.credential_type,
        "credential_source": config.execution_context.credential_source,
        "account_id": None,
        "oauth_scopes": None,
        "oauth_scope_status": "not_introspectable",
        "profile": config.profile_name,
    }
    if out.json_output:
        out.output_json(data)
    else:
        out.print_summary(
            "Authentication Status",
            [
                (key.replace("_", " ").title(), str(value))
                for key, value in data.items()
            ],
        )


def _parse_actions(value: str) -> set[Action]:
    """Parse a comma-separated policy action list."""
    if not value.strip():
        return set()
    return {parse_action(item) for item in value.split(",") if item.strip()}
