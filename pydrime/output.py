"""Output formatting utilities for Drime CLI."""

from __future__ import annotations

import json
import re
import shutil
import sys
from typing import Any

import click
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax

from .exceptions import (
    DrimeAPIError,
    DrimeAuthenticationError,
    DrimeConfigError,
    DrimeDownloadError,
    DrimeInteractionRequiredError,
    DrimeNetworkError,
    DrimeNotFoundError,
    DrimeOAuthError,
    DrimePermissionError,
    DrimePolicyError,
    DrimeRateLimitError,
    DrimeUploadError,
    DrimeValidationError,
)
from .utils import format_size as _format_size


class OutputFormatter:
    """Handle human presentation and the versioned machine output contract."""

    def __init__(
        self, json_output: bool = False, quiet: bool = False, no_color: bool = False
    ):
        """Initialize output formatter.

        Args:
            json_output: Output a single versioned JSON result.
            quiet: Suppress non-essential human output.
            no_color: Disable colored human output.
        """
        self.json_output = json_output
        self.quiet = quiet
        self.no_color = no_color or not sys.stdout.isatty()
        self.console = Console(
            stderr=False,
            force_terminal=not self.no_color,
            no_color=self.no_color,
        )
        self.console_err = Console(
            stderr=True,
            force_terminal=not self.no_color,
            no_color=self.no_color,
        )
        self.context: dict[str, Any] = {
            "profile": None,
            "workspace_id": None,
            "root_folder_id": None,
        }
        self.warnings: list[str] = []
        self._secrets: list[str] = []
        self._machine_emitted = False

    def set_context(self, **context: Any) -> None:
        """Update effective execution context included in machine results."""
        self.context.update(context)

    def add_secret(self, secret: str | None) -> None:
        """Register a credential value for output redaction."""
        if secret and secret not in self._secrets:
            self._secrets.append(secret)

    def _redact(self, value: Any) -> Any:
        if isinstance(value, str):
            for secret in self._secrets:
                value = value.replace(secret, "[REDACTED]")
            return re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[REDACTED]", value)
        if isinstance(value, dict):
            return {key: self._redact(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._redact(item) for item in value]
        return value

    def _command_name(self) -> str:
        context = click.get_current_context(silent=True)
        if context is None:
            return "unknown"
        parts = context.command_path.split()
        return " ".join(parts[1:]) if len(parts) > 1 else parts[0]

    def _emit_machine(self, payload: dict[str, Any]) -> None:
        if self._machine_emitted:
            return
        sys.stdout.write(json.dumps(self._redact(payload), indent=2) + "\n")
        self._machine_emitted = True

    def _error_payload(self, error: BaseException | str) -> dict[str, Any]:
        if not isinstance(error, DrimeAPIError):
            return {
                "code": "operation_failed",
                "message": str(error),
                "http_status": None,
                "required_scope": None,
                "retryable": False,
                "retry_after": None,
                "details": None,
            }

        if isinstance(error, DrimeInteractionRequiredError):
            code = "interaction_required"
        elif isinstance(error, DrimePolicyError):
            code = "policy_denied"
        elif isinstance(error, DrimeConfigError):
            code = "not_configured"
        elif isinstance(error, DrimeAuthenticationError):
            code = "authentication_failed"
        elif isinstance(error, DrimePermissionError):
            code = "missing_scope" if error.required_scope else "permission_denied"
        elif isinstance(error, DrimeNotFoundError):
            code = "not_found"
        elif isinstance(error, DrimeValidationError):
            code = "validation_failed"
        elif isinstance(error, DrimeOAuthError):
            code = "oauth_reauth_required"
        elif isinstance(error, DrimeRateLimitError):
            code = "rate_limited"
        elif isinstance(error, DrimeNetworkError):
            code = "network_error"
        elif isinstance(error, DrimeUploadError):
            code = "upload_failed"
        elif isinstance(error, DrimeDownloadError):
            code = "download_failed"
        elif error.status_code is not None and error.status_code >= 500:
            code = "server_error"
        else:
            code = error.code

        details = error.details
        if error.field_errors is not None:
            details = {**(details or {}), "field_errors": error.field_errors}
        return {
            "code": code,
            "message": str(error),
            "http_status": error.status_code,
            "required_scope": error.required_scope,
            "retryable": error.retryable,
            "retry_after": error.retry_after,
            "details": details,
        }

    def print(self, message: str, file: Any = None) -> None:
        """Print a human message unless quiet or machine output is active."""
        if not self.quiet and not self.json_output:
            if file is None:
                self.console.print(message)
            else:
                self.console.print(message, file=file)

    def error(self, message: BaseException | str) -> None:
        """Print a human error or emit a structured machine error."""
        if self.json_output:
            self._emit_machine(
                {
                    "schema": "pydrime.cli.v1",
                    "ok": False,
                    "command": self._command_name(),
                    "context": self.context,
                    "error": self._error_payload(message),
                    "data": None,
                    "warnings": self.warnings,
                }
            )
            return
        self.console_err.print(f"[bold red]Error:[/bold red] {escape(str(message))}")

    def warning(self, message: str) -> None:
        """Record a machine warning or print a human warning."""
        if self.json_output:
            self.warnings.append(message)
        elif not self.quiet:
            self.console_err.print(
                f"[bold yellow]Warning:[/bold yellow] {escape(message)}"
            )

    def success(self, message: str) -> None:
        """Print a human success message."""
        if not self.quiet and not self.json_output:
            self.console.print(f"[bold green]{escape(message)}[/bold green]")

    def info(self, message: str) -> None:
        """Print a human informational message."""
        if not self.quiet and not self.json_output:
            self.console_err.print(f"[cyan]{escape(message)}[/cyan]")

    def output_json(
        self,
        data: Any,
        *,
        ok: bool = True,
        error: BaseException | str | dict[str, Any] | None = None,
    ) -> None:
        """Write one raw ``pydrime.cli.v1`` result to stdout.

        Args:
            data: Command result data.
            ok: Whether the command succeeded.
            error: Optional structured failure information.
        """
        if not self.json_output:
            self.console.print(Syntax(json.dumps(data, indent=2), "json"))
            return

        payload: dict[str, Any] = {
            "schema": "pydrime.cli.v1",
            "ok": ok,
            "command": self._command_name(),
            "context": self.context,
            "data": data,
            "warnings": self.warnings,
        }
        if not ok:
            payload["error"] = (
                error
                if isinstance(error, dict)
                else self._error_payload(error or "Operation failed")
            )
        self._emit_machine(payload)

    def output_table(
        self,
        data: list[dict],
        columns: list[str],
        headers: dict[str, str] | None = None,
    ) -> None:
        """Output data as a machine result or a human-readable table."""
        if not data:
            if self.json_output:
                self.output_json([])
            return

        if self.json_output:
            self.output_json(data)
            return

        self._output_text_simple(data)

    def _output_text_simple(self, data: list[dict]) -> None:
        """Format file listings as compact terminal columns."""
        if not data or "name" not in data[0]:
            self._output_text_columns(data)
            return

        typical_file_keys = {"id", "name", "type", "size", "hash"}
        if set(data[0].keys()) - typical_file_keys:
            self._output_text_columns(data)
            return

        term_width = shutil.get_terminal_size().columns
        names = []
        for row in data:
            name = row.get("name", "")
            file_type = row.get("type", "").lower()
            if file_type in {"folder", "directory"}:
                colored_name = f"[bold blue]{name}[/bold blue]"
            elif name.endswith((".py", ".sh", ".exe", ".bat")):
                colored_name = f"[bold green]{name}[/bold green]"
            else:
                colored_name = name
            names.append(colored_name)

        max_len = max(len(row.get("name", "")) for row in data) if data else 0
        col_width = max_len + 2
        num_cols = max(1, term_width // col_width)
        output_lines = []
        for i in range(0, len(names), num_cols):
            row_names = names[i : i + num_cols]
            padded = []
            for j, colored_name in enumerate(row_names):
                actual_name = data[i + j].get("name", "")
                padding = " " * (col_width - len(actual_name))
                padded.append(colored_name + padding)
            output_lines.append("".join(padded))

        for line in output_lines:
            self.console.print(line.rstrip())

    def _output_text_columns(self, data: list[dict]) -> None:
        """Format dictionaries as a simple terminal table."""
        if not data:
            return

        keys = list(data[0].keys())
        widths = {key: len(str(key)) for key in keys}
        for row in data:
            for key in keys:
                widths[key] = max(widths[key], len(str(row.get(key, ""))))

        header_parts = [str(key).ljust(widths[key]) for key in keys]
        self.console.print("  ".join(header_parts))
        separator_parts = ["-" * widths[key] for key in keys]
        self.console.print("  ".join(separator_parts))
        for row in data:
            row_parts = [str(row.get(key, "")).ljust(widths[key]) for key in keys]
            self.console.print("  ".join(row_parts))

    def format_size(self, size_bytes: int) -> str:
        """Format file size in human-readable format."""
        return _format_size(size_bytes)

    def progress_message(self, message: str) -> None:
        """Print human progress to stderr."""
        if not self.quiet and not self.json_output:
            self.console_err.print(f"[blue]{escape(message)}[/blue]")

    def print_summary(self, title: str, items: list[tuple[str, str]]) -> None:
        """Print a human summary panel."""
        if self.quiet or self.json_output:
            return

        summary_text = "\n".join(
            [f"[bold]{escape(key)}:[/bold] {escape(value)}" for key, value in items]
        )
        panel = Panel(
            summary_text,
            title=f"[bold cyan]{escape(title)}[/bold cyan]",
            border_style="cyan",
            expand=False,
        )
        self.console_err.print(panel)
