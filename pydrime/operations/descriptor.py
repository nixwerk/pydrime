"""Operation metadata shared by PyDrime surfaces."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..capabilities import CommandRequirements
from ..transport import ReplaySafety


@dataclass(frozen=True)
class OperationDescriptor:
    """Describe one stable operation independently of its CLI spelling.

    Parameters
    ----------
    id : str
        Stable provider/resource-oriented operation identifier.
    cli_paths : tuple[str, ...]
        Existing Click leaf paths that expose this operation.
    summary : str
        Short human-readable operation description.
    requirements : CommandRequirements
        Existing authorization requirements from ``COMMAND_REQUIREMENTS``.
    contract_ids : tuple[str, ...], optional
        API contract operation IDs used by the operation.
    side_effects : frozenset[str], optional
        Remote and local effect categories.
    destructive : bool, optional
        Whether the operation can perform a destructive action.
    external_disclosure : bool, optional
        Whether the operation can disclose user data externally.
    local_fs_access : frozenset[str], optional
        Local filesystem access modes used by the operation.
    replay_safety : ReplaySafety, optional
        Most restrictive replay classification among linked API contracts.
    """

    id: str
    cli_paths: tuple[str, ...]
    summary: str
    requirements: CommandRequirements
    contract_ids: tuple[str, ...] = ()
    side_effects: frozenset[str] = frozenset()
    destructive: bool = False
    external_disclosure: bool = False
    local_fs_access: frozenset[str] = frozenset()
    replay_safety: ReplaySafety = ReplaySafety.UNSAFE

    def to_dict(self) -> dict[str, Any]:
        """Return deterministic, secret-free operation metadata."""
        return {
            "id": self.id,
            "cli_paths": list(self.cli_paths),
            "summary": self.summary,
            "drime_scopes": sorted(self.requirements.drime_scopes),
            "policy_actions": sorted(
                action.value for action in self.requirements.policy_actions
            ),
            "global_view": self.requirements.global_view,
            "workspace_discovery": self.requirements.workspace_discovery,
            "contract_ids": list(self.contract_ids),
            "side_effects": sorted(self.side_effects),
            "destructive": self.destructive,
            "external_disclosure": self.external_disclosure,
            "local_fs_access": sorted(self.local_fs_access),
            "replay_safety": self.replay_safety.value,
        }
