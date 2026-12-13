"""Generate the checked-in Click command reference."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import click

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydrime.cli import main

OUTPUT = Path(__file__).with_name("cli-reference.md")


def render() -> str:
    """Render the current Click command tree as Markdown help sections."""
    sections = [
        (
            "# CLI option reference\n\n"
            "> Generated from the Click command tree. Do not edit by hand.\n"
        )
    ]

    def visit(
        command: click.Command,
        name: str,
        parent: click.Context | None,
    ) -> None:
        with click.Context(
            command,
            info_name=name,
            parent=parent,
            terminal_width=88,
        ) as context:
            path = context.command_path
            help_text = command.get_help(context)
            sections.append(f"## `{path}`\n\n```text\n{help_text}\n```\n")

            if isinstance(command, click.Group):
                for child_name in sorted(command.commands):
                    visit(command.commands[child_name], child_name, context)

    visit(main, "pydrime", None)
    return "\n".join(sections)


def run() -> int:
    """Write the reference or check that the checked-in file is current."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    generated = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != generated:
            print(f"{OUTPUT} is out of date", file=sys.stderr)
            return 1
    else:
        OUTPUT.write_text(generated, encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(run())
