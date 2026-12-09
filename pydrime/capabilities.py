"""Command requirements and safe runtime capability reporting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .policy import Action, ExecutionContext


@dataclass(frozen=True)
class CommandRequirements:
    """Document Drime scopes and local policy actions needed by a command."""

    drime_scopes: frozenset[str]
    policy_actions: frozenset[Action]
    global_view: bool = False


COMMAND_REQUIREMENTS: dict[str, CommandRequirements] = {
    "whoami": CommandRequirements(frozenset(), frozenset()),
    "ls": CommandRequirements(
        frozenset({"files.read", "folders.read"}), frozenset({Action.READ})
    ),
    "read": CommandRequirements(frozenset({"files.read"}), frozenset({Action.READ})),
    "stat": CommandRequirements(frozenset({"files.read"}), frozenset({Action.READ})),
    "download": CommandRequirements(
        frozenset({"files.read", "folders.read"}), frozenset({Action.READ})
    ),
    "upload": CommandRequirements(
        frozenset({"files.write", "folders.write"}), frozenset({Action.WRITE})
    ),
    "mkdir": CommandRequirements(
        frozenset({"folders.write"}), frozenset({Action.MKDIR})
    ),
    "rename": CommandRequirements(
        frozenset({"files.write"}), frozenset({Action.RENAME})
    ),
    "move": CommandRequirements(
        frozenset({"files.write", "folders.write"}), frozenset({Action.MOVE})
    ),
    "delete": CommandRequirements(
        frozenset({"files.write"}), frozenset({Action.DELETE})
    ),
    "share": CommandRequirements(
        frozenset({"sharing.write"}), frozenset({Action.SHARE})
    ),
    "workspace list/show/stats": CommandRequirements(
        frozenset({"workspaces.read"}),
        frozenset({Action.READ}),
        global_view=True,
    ),
    "workspace create/update/delete": CommandRequirements(
        frozenset({"workspaces.write"}), frozenset({Action.WORKSPACE_ADMIN})
    ),
    "usage": CommandRequirements(
        frozenset({"analytics.read"}), frozenset({Action.GLOBAL_VIEW}), global_view=True
    ),
    "notifications": CommandRequirements(
        frozenset({"notifications.read"}),
        frozenset({Action.GLOBAL_VIEW}),
        global_view=True,
    ),
    "vault": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
}


def build_capabilities(context: ExecutionContext) -> dict[str, Any]:
    """Build a machine-readable, secret-free capability report."""
    policy = context.policy
    commands = {
        name: {
            "drime_scopes": sorted(requirements.drime_scopes),
            "policy_actions": sorted(
                action.value for action in requirements.policy_actions
            ),
            "global_view": requirements.global_view,
        }
        for name, requirements in COMMAND_REQUIREMENTS.items()
    }
    return {
        "credential_type": context.credential_type,
        "account_id": None,
        "oauth_scopes": None,
        "oauth_scope_status": "not_introspectable",
        "profile": policy.profile_name,
        "workspace_id": policy.workspace_id,
        "root_folder_id": policy.root_folder_id,
        "cwd_folder_id": policy.cwd_folder_id,
        "locked": policy.locked,
        "allowed_actions": sorted(action.value for action in policy.allowed_actions),
        "denied_actions": sorted(action.value for action in policy.denied_actions),
        "workspace_discovery": policy.allow_workspace_discovery,
        "global_views": policy.allow_global_views,
        "commands": commands,
    }
