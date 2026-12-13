"""Init command for configuring Drime Cloud API key."""

from __future__ import annotations

import logging
from typing import Any

import click

from ..api import DrimeClient
from ..config import config
from ..exceptions import DrimeAPIError, DrimeInteractionRequiredError
from ..output import OutputFormatter


@click.command()
@click.option(
    "--token",
    "--api-key",
    "-k",
    "api_key",
    envvar=["DRIME_API_TOKEN", "DRIME_API_KEY"],
    help="Personal access token (legacy --api-key alias supported)",
)
@click.pass_context
def init(ctx: Any, api_key: str | None) -> None:
    """Initialize Drime Cloud configuration.

    Stores your API token in ~/.config/pydrime/config for future use.
    """
    out: OutputFormatter = ctx.obj["out"]
    api_key = api_key or ctx.obj.get("api_key")

    try:
        if not api_key:
            if out.json_output:
                out.error(
                    DrimeInteractionRequiredError(
                        "Pass the token with --token in JSON mode.",
                        details={"required_option": "--token"},
                    )
                )
                ctx.exit(1)
            api_key = click.prompt("Enter your Drime Cloud API token", hide_input=True)
        out.add_secret(api_key)

        out.info("Validating API key...")
        client = DrimeClient(api_key=api_key)

        try:
            user_info = client.get_logged_user()
            if not user_info or not user_info.get("user"):
                message = "API key validation failed: Invalid API key"
                if out.json_output:
                    out.error(
                        DrimeInteractionRequiredError(
                            f"{message}. Saving an invalid key requires "
                            "interactive confirmation."
                        )
                    )
                    ctx.exit(1)
                out.error(message)
                if not click.confirm("Save API key anyway?", default=False):
                    out.warning("Configuration cancelled.")
                    ctx.exit(1)
            else:
                out.success("API key is valid")
        except DrimeAPIError as exc:
            if out.json_output:
                out.error(exc)
                ctx.exit(1)
            out.error(f"API key validation failed: {exc}")
            if not click.confirm("Save API key anyway?", default=False):
                out.warning("Configuration cancelled.")
                ctx.exit(1)

        config.save_api_key(api_key)
        config_path = config.get_config_path()
        if out.json_output:
            out.output_json({"configured": True, "config_path": str(config_path)})
        else:
            out.print_summary(
                "Initialization Complete",
                [
                    ("Status", "Configuration saved successfully"),
                    ("Config file", str(config_path)),
                    ("Note", "Use commands without specifying --api-key"),
                ],
            )
    except click.exceptions.Exit:
        raise
    except Exception as exc:
        logging.getLogger(__name__).debug("Initialization failed", exc_info=True)
        out.error(f"Initialization failed: {exc}")
        ctx.exit(1)
