"""PyDrime CLI - Modular command-line interface for Drime Cloud."""

from typing import Any

import click

from ..config import config
from ..policy import get_root_folder_id
from ..logging import setup_logging
from ..exceptions import DrimeAPIError
from ..models import SchemaValidationWarning
from ..output import OutputFormatter

# Import command modules
from .download_command import download
from .files_api_commands import (
    available_name,
    backups,
    convert,
    cp,
    extract,
    file_update,
    folder_count,
    folder_path,
    hash_check,
    metadata,
    mv,
    restore,
    tags,
    verify_integrity,
)
from .file_management_commands import mkdir, rename, rm, share
from .info_commands import pwd, stat
from .init_command import init
from .list_commands import du, ls
from .read_commands import cat, head, tail
from .server_commands import server
from .special_views_commands import recent, starred, trash
from .sync_command import sync
from .upload_command import upload
from .utility_commands import cd, find_duplicates, status, usage, validate
from .vault_commands import vault
from .workspace_commands import folders, workspace
from .workspace_api_commands import notifications, whoami
from .security_commands import auth, capabilities, profile


@click.group()
@click.option(
    "--token",
    "--api-key",
    "-k",
    "api_key",
    envvar=["DRIME_API_TOKEN", "DRIME_API_KEY"],
    help="Personal access token (legacy --api-key alias supported)",
)
@click.option(
    "--profile",
    "profile_name",
    envvar="PYDRIME_PROFILE",
    help="Named execution profile",
)
@click.option(
    "--load-dotenv",
    "dotenv_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Explicitly load credentials from a dotenv file (unlocked profiles only)",
)
@click.option("--quiet", "-q", is_flag=True, help="Suppress non-essential output")
@click.option("--json", is_flag=True, help="Output in JSON format")
@click.option(
    "--validate-schema",
    is_flag=True,
    help="Enable API schema validation warnings (for debugging)",
)
@click.option(
    "--log-level",
    type=click.Choice(["error", "warning", "info", "debug", "api"]),
    envvar="PYDRIME_LOG_LEVEL",
    help="Log level (enables logging to console, or file if --log-file is set)",
)
@click.option(
    "--log-file",
    type=click.Path(),
    envvar="PYDRIME_LOG_FILE",
    help="Log to file instead of console (default: ~/.config/pydrime/logs/pydrime.log)",
)
@click.version_option()
@click.pass_context
def main(
    ctx: Any,
    api_key: str | None,
    profile_name: str | None,
    dotenv_path: str | None,
    quiet: bool,
    json: bool,
    validate_schema: bool,
    log_level: str | None,
    log_file: str | None,
) -> None:
    """PyDrime - Upload and download files with profile-aware local policy."""
    ctx.ensure_object(dict)
    out = OutputFormatter(json_output=json, quiet=quiet)
    out.add_secret(api_key)
    ctx.obj["out"] = out
    try:
        config.activate_profile(
            profile_name=profile_name,
            token_override=api_key,
            dotenv_path=dotenv_path,
        )
    except DrimeAPIError as exc:
        out.error(exc)
        ctx.exit(1)

    out.add_secret(config.token)
    out.set_context(
        profile=config.profile_name,
        workspace_id=config.get_default_workspace(),
        root_folder_id=get_root_folder_id(config.execution_policy),
    )
    ctx.obj["api_key"] = config.token
    ctx.obj["profile"] = config.profile_name
    ctx.obj["policy"] = config.execution_policy
    ctx.obj["execution_context"] = config.execution_context
    ctx.obj["config"] = config
    ctx.obj["validate_schema"] = validate_schema
    ctx.obj["log_level"] = log_level

    setup_logging(log_level=log_level, log_file=log_file)
    if validate_schema:
        SchemaValidationWarning.enable()
        SchemaValidationWarning.clear_warnings()


# Register commands
# Core commands
main.add_command(init)
main.add_command(status)
main.add_command(usage)
main.add_command(capabilities)
main.add_command(profile)
main.add_command(auth)

# Navigation commands
main.add_command(cd)
main.add_command(pwd)

# List commands
main.add_command(ls)
main.add_command(du)

# File reading commands
main.add_command(cat)
main.add_command(head)
main.add_command(tail)

# Info commands
main.add_command(stat)

# Special views
main.add_command(recent)
main.add_command(trash)
main.add_command(starred)

# Workspace commands
main.add_command(workspace)
main.add_command(whoami)
main.add_command(notifications)
main.add_command(folders)
# File management commands
main.add_command(mkdir)
main.add_command(rename)
main.add_command(rm)
main.add_command(share)
main.add_command(file_update)
main.add_command(metadata)
main.add_command(mv)
main.add_command(cp)
main.add_command(restore)
main.add_command(hash_check)
main.add_command(verify_integrity)
main.add_command(extract)
main.add_command(folder_count)
main.add_command(folder_path)
main.add_command(available_name)
main.add_command(tags)
main.add_command(backups)
main.add_command(convert)

# Upload/download/sync commands
main.add_command(upload)
main.add_command(download)
main.add_command(sync)

# Validation and duplicate commands
main.add_command(validate)
main.add_command(find_duplicates)

# Command groups
main.add_command(vault)
main.add_command(server)


if __name__ == "__main__":
    main()
