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
    workspace_discovery: bool = False


_NONE = CommandRequirements(frozenset(), frozenset())
_USER_READ = CommandRequirements(frozenset(), frozenset({Action.READ}))
_FILE_READ = CommandRequirements(frozenset({"files.read"}), frozenset({Action.READ}))
_FOLDER_READ = CommandRequirements(
    frozenset({"folders.read"}), frozenset({Action.READ})
)
_ENTRY_READ = CommandRequirements(
    frozenset({"files.read", "folders.read"}), frozenset({Action.READ})
)
_FILE_WRITE = CommandRequirements(frozenset({"files.write"}), frozenset({Action.WRITE}))
_FOLDER_WRITE = CommandRequirements(
    frozenset({"folders.write"}), frozenset({Action.MKDIR})
)
_ENTRY_WRITE = CommandRequirements(
    frozenset({"files.write", "folders.write"}), frozenset({Action.WRITE})
)
_ENTRY_RENAME = CommandRequirements(
    frozenset({"files.read", "folders.read", "files.write", "folders.write"}),
    frozenset({Action.READ, Action.RENAME}),
)
_ENTRY_MOVE = CommandRequirements(
    frozenset({"files.read", "folders.read", "files.write", "folders.write"}),
    frozenset({Action.READ, Action.MOVE}),
)
_ENTRY_DELETE = CommandRequirements(
    frozenset({"files.read", "folders.read", "files.write", "folders.write"}),
    frozenset({Action.READ, Action.DELETE, Action.DELETE_FOREVER}),
)
_WORKSPACE_READ = CommandRequirements(
    frozenset({"workspaces.read"}), frozenset({Action.READ})
)
_WORKSPACE_DISCOVERY = CommandRequirements(
    frozenset({"workspaces.read"}),
    frozenset({Action.GLOBAL_VIEW}),
    workspace_discovery=True,
)
_WORKSPACE_GLOBAL_READ = CommandRequirements(
    frozenset({"workspaces.read"}),
    frozenset({Action.GLOBAL_VIEW}),
    global_view=True,
)
_GLOBAL_FILE_READ = CommandRequirements(
    frozenset({"files.read", "folders.read"}),
    frozenset({Action.GLOBAL_VIEW}),
    global_view=True,
)

# Keys are executable Click leaf paths, serialized with spaces between groups.
COMMAND_REQUIREMENTS: dict[str, CommandRequirements] = {
    "whoami": _USER_READ,
    "status": _USER_READ,
    "usage": CommandRequirements(
        frozenset({"analytics.read"}),
        frozenset({Action.GLOBAL_VIEW}),
        global_view=True,
    ),
    "capabilities": _NONE,
    "cd": _FOLDER_READ,
    "pwd": _FOLDER_READ,
    "ls": _ENTRY_READ,
    "du": _ENTRY_READ,
    "stat": _ENTRY_READ,
    "recent": _GLOBAL_FILE_READ,
    "trash": _GLOBAL_FILE_READ,
    "starred": _GLOBAL_FILE_READ,
    "file cat": _FILE_READ,
    "file head": _FILE_READ,
    "file tail": _FILE_READ,
    "file hash-check": _FILE_READ,
    "file verify-integrity": _FILE_READ,
    "file metadata": _FILE_WRITE,
    "file tags": _FILE_READ,
    "file backups": _FILE_READ,
    "file convert": CommandRequirements(
        frozenset({"files.read", "files.write"}), frozenset({Action.WRITE})
    ),
    "file extract": CommandRequirements(
        frozenset({"files.read", "files.write", "folders.write"}),
        frozenset({Action.WRITE}),
    ),
    "file duplicates": CommandRequirements(
        frozenset({"files.read", "folders.read", "files.write"}),
        frozenset({Action.READ, Action.DELETE}),
    ),
    "folder list": _FOLDER_READ,
    "folder count": _ENTRY_READ,
    "folder path": _FOLDER_READ,
    "folder available-name": CommandRequirements(
        frozenset({"files.write", "folders.write"}), frozenset({Action.WRITE})
    ),
    "workspace list": _WORKSPACE_DISCOVERY,
    "workspace show": _WORKSPACE_READ,
    "workspace create": CommandRequirements(
        frozenset({"workspaces.write"}), frozenset({Action.WORKSPACE_ADMIN})
    ),
    "workspace rename": CommandRequirements(
        frozenset({"workspaces.write"}), frozenset({Action.WORKSPACE_ADMIN})
    ),
    "workspace delete": CommandRequirements(
        frozenset({"workspaces.write"}), frozenset({Action.WORKSPACE_ADMIN})
    ),
    "workspace avatar": CommandRequirements(
        frozenset({"workspaces.write"}), frozenset({Action.WORKSPACE_ADMIN})
    ),
    "workspace roles": _WORKSPACE_DISCOVERY,
    "workspace stats": _WORKSPACE_GLOBAL_READ,
    "notifications": CommandRequirements(
        frozenset({"notifications.read"}),
        frozenset({Action.GLOBAL_VIEW}),
        global_view=True,
    ),
    "mkdir": _FOLDER_WRITE,
    "rename": _ENTRY_RENAME,
    "rm": _ENTRY_DELETE,
    "share": CommandRequirements(
        frozenset({"files.read", "folders.read", "sharing.write"}),
        frozenset({Action.READ, Action.SHARE}),
    ),
    "update-entry": _ENTRY_RENAME,
    "mv": _ENTRY_MOVE,
    "cp": CommandRequirements(
        frozenset({"files.read", "folders.read", "files.write", "folders.write"}),
        frozenset({Action.READ, Action.WRITE}),
    ),
    "restore": _ENTRY_WRITE,
    "upload": CommandRequirements(
        frozenset({"files.read", "folders.read", "files.write", "folders.write"}),
        frozenset({Action.READ, Action.WRITE, Action.MKDIR}),
    ),
    "download": _ENTRY_READ,
    "index build": _ENTRY_READ,
    "index refresh": _ENTRY_READ,
    "index search": _USER_READ,
    "index status": _USER_READ,
    "index diff": _USER_READ,
    "index export": _USER_READ,
    "sync": CommandRequirements(
        frozenset({"files.read", "files.write", "folders.read", "folders.write"}),
        frozenset(
            {Action.READ, Action.WRITE, Action.MKDIR, Action.MOVE, Action.DELETE}
        ),
    ),
    "validate": _ENTRY_READ,
    "vault sync": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault unlock": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault lock": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault show": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault ls": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault download": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault upload": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
    "vault rm": CommandRequirements(frozenset(), frozenset({Action.VAULT})),
}

# These leaves do not have one finite Drime scope/action contract. Reasons are
# included in the capability report so callers do not mistake omission for support.
CAPABILITY_EXEMPT_COMMANDS: dict[str, str] = {
    "init": "Interactive credential setup is outside the runtime capability contract.",
    "operations list": "Operation metadata discovery does not call Drime APIs.",
    "operations show": "Operation metadata discovery does not call Drime APIs.",
    "mcp": "Optional read-only MCP server; tool operations enforce their own policy.",
    "profile create": "Local profile configuration does not call Drime APIs.",
    "profile list": "Local profile inspection does not call Drime APIs.",
    "profile show": "Local profile inspection does not call Drime APIs.",
    "profile use": "Selecting a local profile does not call Drime APIs.",
    "auth status": "Local credential-source inspection does not call Drime APIs.",
    "workspace use": "Selecting the default workspace is a local configuration change.",
    "server restic": "Protocol server; requirements are operation-dependent.",
    "server s3": "Protocol server; requirements are operation-dependent.",
    "server webdav": "Protocol server; requirements are operation-dependent.",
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
            "workspace_discovery": requirements.workspace_discovery,
            "allowed": all(
                policy.allows(action) for action in requirements.policy_actions
            )
            and (
                not requirements.workspace_discovery or policy.allow_workspace_discovery
            )
            and not (
                (requirements.global_view or requirements.workspace_discovery)
                and policy.root_folder_id is not None
            ),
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
        "command_exemptions": dict(CAPABILITY_EXEMPT_COMMANDS),
    }
