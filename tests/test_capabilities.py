"""Tests for the agent-facing command capability contract."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import click
from click.testing import CliRunner

from pydrime.capabilities import (
    CAPABILITY_EXEMPT_COMMANDS,
    COMMAND_REQUIREMENTS,
    build_capabilities,
)
from pydrime.cli import main
from pydrime.cli.security_commands import capabilities
from pydrime.output import OutputFormatter
from pydrime.policy import Action, ExecutionContext, ExecutionPolicy


def _leaf_command_paths(group: click.Group, prefix: tuple[str, ...] = ()) -> set[str]:
    paths: set[str] = set()
    for name, command in group.commands.items():
        path = (*prefix, name)
        if isinstance(command, click.Group):
            paths.update(_leaf_command_paths(command, path))
        else:
            paths.add(" ".join(path))
    return paths


def _execution_context() -> ExecutionContext:
    policy = ExecutionPolicy.from_profile(
        "agent",
        {"locked": True, "workspace_id": 9, "policy": {"read": True}},
        9,
        None,
    )
    return ExecutionContext(policy, "env", "AGENT_TOKEN")


def test_every_click_leaf_has_a_capability_decision() -> None:
    registered = set(COMMAND_REQUIREMENTS)
    exempt = set(CAPABILITY_EXEMPT_COMMANDS)

    assert registered.isdisjoint(exempt)
    assert registered | exempt == _leaf_command_paths(main)


def test_capability_json_uses_exact_command_paths(monkeypatch) -> None:
    monkeypatch.setattr(
        "pydrime.cli.security_commands.config.execution_context", _execution_context()
    )
    output = OutputFormatter(json_output=True)

    result = CliRunner().invoke(capabilities, obj={"out": output})

    assert result.exit_code == 0
    data: dict[str, Any] = json.loads(result.output)["data"]
    assert set(data["commands"]) == set(COMMAND_REQUIREMENTS)
    assert set(data["command_exemptions"]) == set(CAPABILITY_EXEMPT_COMMANDS)
    assert "workspace list/show/stats" not in data["commands"]
    assert "move" not in data["commands"]


def test_shared_mutations_include_folder_requirements() -> None:
    for path in (
        "rename",
        "rm",
        "update-entry",
        "mv",
        "cp",
        "restore",
        "upload",
        "sync",
    ):
        requirements = COMMAND_REQUIREMENTS[path]
        assert "folders.write" in requirements.drime_scopes

    for path in ("rename", "rm", "update-entry", "mv", "cp", "upload", "sync"):
        assert "folders.read" in COMMAND_REQUIREMENTS[path].drime_scopes


def test_workspace_and_global_view_requirements_match_policy() -> None:
    workspace_list = COMMAND_REQUIREMENTS["workspace list"]
    workspace_roles = COMMAND_REQUIREMENTS["workspace roles"]
    workspace_stats = COMMAND_REQUIREMENTS["workspace stats"]

    assert workspace_list.workspace_discovery is True
    assert Action.GLOBAL_VIEW in workspace_list.policy_actions
    assert workspace_roles.workspace_discovery is True
    assert Action.GLOBAL_VIEW in workspace_roles.policy_actions
    assert workspace_stats.global_view is True
    assert Action.GLOBAL_VIEW in workspace_stats.policy_actions
    whoami = COMMAND_REQUIREMENTS["whoami"]
    notifications = COMMAND_REQUIREMENTS["notifications"]

    assert whoami.policy_actions == frozenset({Action.READ})
    assert whoami.global_view is False
    assert notifications.policy_actions == frozenset({Action.GLOBAL_VIEW})
    assert notifications.global_view is True


def test_global_view_capabilities_match_rooted_profile_policy() -> None:
    context = _execution_context()
    global_view_policy = replace(
        context.policy,
        allowed_actions=context.policy.allowed_actions | {Action.GLOBAL_VIEW},
    )
    global_view_context = ExecutionContext(
        global_view_policy, context.credential_type, context.credential_source
    )
    global_view_commands = build_capabilities(global_view_context)["commands"]

    assert global_view_commands["notifications"]["allowed"] is True

    rooted_policy = replace(global_view_policy, root_folder_id=42)
    rooted_context = ExecutionContext(
        rooted_policy, context.credential_type, context.credential_source
    )
    rooted_commands = build_capabilities(rooted_context)["commands"]

    assert rooted_commands["whoami"]["allowed"] is True
    assert rooted_commands["notifications"]["global_view"] is True
    assert rooted_commands["notifications"]["allowed"] is False


def test_locked_profile_reports_allowed_and_denied_commands() -> None:
    report = build_capabilities(_execution_context())
    commands = report["commands"]

    assert commands["file cat"]["allowed"] is True
    assert commands["workspace create"]["allowed"] is False
    assert commands["file duplicates"]["allowed"] is False
    assert commands["workspace list"]["allowed"] is False


def test_capability_report_does_not_include_credential_source() -> None:
    context = _execution_context()
    report = build_capabilities(
        ExecutionContext(context.policy, "env", "private-token-value")
    )

    assert "private-token-value" not in json.dumps(report)
