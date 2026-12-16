"""Transport-level request replay policy types."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .api_contract import APIContract


class ReplaySafety(str, Enum):
    """Provider-specific policy for replaying a request after failure."""

    SAFE = "safe"
    IDEMPOTENT = "idempotent"
    CONDITIONAL = "conditional"
    UNSAFE = "unsafe"

    @property
    def permits_automatic_retry(self) -> bool:
        """Return whether the provider contract permits automatic replay."""
        return self in {ReplaySafety.SAFE, ReplaySafety.IDEMPOTENT}


@dataclass(frozen=True)
class ReconciliationResult:
    """Describe the result of checking an ambiguous conditional mutation.

    Parameters
    ----------
    retry_safe : bool
        Whether reconciliation proved that replaying the request is safe.
    response : Any, optional
        Result to return when reconciliation found that the mutation completed.
    """

    retry_safe: bool
    response: Any = None


class ReplaySafetyRegistry:
    """Resolve replay policy from documented method and path contracts."""

    def __init__(self, contracts: Iterable[APIContract]) -> None:
        self._routes: dict[str, list[tuple[re.Pattern[str], ReplaySafety]]] = {}
        for contract in contracts:
            self._routes.setdefault(contract.method.upper(), []).append(
                (_route_pattern(contract.path), ReplaySafety(contract.replay_safety))
            )

    def resolve(self, method: str, endpoint: str) -> ReplaySafety:
        """Resolve a request's contract policy, defaulting unknown routes to unsafe."""
        path = endpoint.split("?", maxsplit=1)[0].split("#", maxsplit=1)[0]
        if not path.startswith("/"):
            path = f"/{path}"
        if len(path) > 1:
            path = path.rstrip("/")

        for pattern, safety in self._routes.get(method.upper(), ()):
            if pattern.fullmatch(path):
                return safety
        return ReplaySafety.UNSAFE


def _route_pattern(path: str) -> re.Pattern[str]:
    """Compile an API-contract route template into an exact path matcher."""
    normalized = path if path.startswith("/") else f"/{path}"
    segments = normalized.strip("/").split("/")
    pattern = "/" + "/".join(
        "[^/]+"
        if segment.startswith("{") and segment.endswith("}")
        else re.escape(segment)
        for segment in segments
    )
    return re.compile(pattern)
