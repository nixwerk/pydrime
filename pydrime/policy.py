"""Local execution policy and profile context for Drime commands."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from .exceptions import DrimePolicyError


class Action(str, Enum):
    """Actions that local profiles can permit or deny."""

    READ = "read"
    WRITE = "write"
    MKDIR = "mkdir"
    MOVE = "move"
    RENAME = "rename"
    DELETE = "delete"
    DELETE_FOREVER = "delete_forever"
    SHARE = "share"
    WORKSPACE_ADMIN = "workspace_admin"
    VAULT = "vault"
    GLOBAL_VIEW = "global_view"


ALL_ACTIONS = frozenset(Action)


def get_root_folder_id(policy: Any) -> int | None:
    """Return an integer root folder ID from an execution policy-like object."""
    root_folder_id = getattr(policy, "root_folder_id", None)
    return root_folder_id if type(root_folder_id) is int else None


def parse_action(value: str) -> Action:
    """Parse an action name, accepting the CLI's hyphenated spelling."""
    try:
        return Action(value.strip().lower().replace("-", "_"))
    except ValueError as exc:
        raise ValueError(f"Unknown policy action: {value}") from exc


@dataclass(frozen=True)
class ExecutionPolicy:
    """Effective local permissions and workspace boundaries for one profile."""

    profile_name: str
    workspace_id: int
    root_folder_id: int | None
    cwd_folder_id: int | None
    locked: bool
    allowed_actions: frozenset[Action]
    allow_workspace_discovery: bool
    allow_global_views: bool

    @classmethod
    def from_profile(
        cls,
        profile_name: str,
        profile: dict[str, Any],
        legacy_workspace_id: int | None,
        legacy_cwd_folder_id: int | None,
    ) -> ExecutionPolicy:
        """Build policy from profile data and legacy defaults."""
        locked = bool(profile.get("locked", False))
        workspace_id = profile.get("workspace_id", legacy_workspace_id)
        cwd_folder_id = profile.get("cwd_folder_id", legacy_cwd_folder_id)
        policy = profile.get("policy", {})
        if locked:
            allowed = frozenset(
                action for action in Action if bool(policy.get(action.value, False))
            )
        else:
            allowed = ALL_ACTIONS
        return cls(
            profile_name=profile_name,
            workspace_id=0 if workspace_id is None else int(workspace_id),
            root_folder_id=profile.get("root_folder_id"),
            cwd_folder_id=cwd_folder_id,
            locked=locked,
            allowed_actions=allowed,
            allow_workspace_discovery=bool(
                profile.get("allow_workspace_discovery", not locked)
            ),
            allow_global_views=bool(profile.get("allow_global_views", not locked)),
        )

    @property
    def denied_actions(self) -> frozenset[Action]:
        """Return actions denied by this policy."""
        return ALL_ACTIONS - self.allowed_actions

    def allows(self, action: Action | str) -> bool:
        """Return whether the action is allowed by this profile."""
        parsed = parse_action(action) if isinstance(action, str) else action
        return not self.locked or parsed in self.allowed_actions

    def require(self, action: Action | str) -> None:
        """Raise a policy error when a locked profile denies the action."""
        parsed = parse_action(action) if isinstance(action, str) else action
        if not self.allows(parsed):
            raise DrimePolicyError(
                f"Profile '{self.profile_name}' denies action '{parsed.value}'.",
                details={"profile": self.profile_name, "action": parsed.value},
            )

    def resolve_workspace(self, requested: int | None) -> int:
        """Resolve workspace selection, treating locked values as assertions."""
        if requested is None:
            return self.workspace_id
        if self.locked and requested != self.workspace_id:
            raise DrimePolicyError(
                f"Profile '{self.profile_name}' is pinned to workspace "
                f"{self.workspace_id}; requested workspace {requested} is denied.",
                details={
                    "profile": self.profile_name,
                    "workspace_id": self.workspace_id,
                    "requested_workspace_id": requested,
                },
            )
        return requested


@dataclass(frozen=True)
class ExecutionContext:
    """Runtime profile and non-secret credential metadata for a CLI invocation."""

    policy: ExecutionPolicy
    credential_type: str
    credential_source: str
