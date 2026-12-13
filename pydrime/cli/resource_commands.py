"""Resource-specific CLI command groups."""

import click

from .files_api_commands import (
    available_name,
    backups,
    convert,
    extract,
    folder_count,
    folder_path,
    hash_check,
    metadata,
    tags,
    verify_integrity,
)
from .read_commands import cat, head, tail
from .utility_commands import find_duplicates
from .workspace_commands import folders


@click.group()
def file() -> None:
    """File-specific Drime operations."""


file.add_command(cat, name="cat")
file.add_command(head, name="head")
file.add_command(tail, name="tail")
file.add_command(hash_check, name="hash-check")
file.add_command(verify_integrity, name="verify-integrity")
file.add_command(metadata, name="metadata")
file.add_command(tags, name="tags")
file.add_command(backups, name="backups")
file.add_command(convert, name="convert")
file.add_command(extract, name="extract")
file.add_command(find_duplicates, name="duplicates")


@click.group()
def folder() -> None:
    """Folder-specific Drime operations."""


folder.add_command(folders)
folder.add_command(folder_count)
folder.add_command(folder_path)
folder.add_command(available_name)
