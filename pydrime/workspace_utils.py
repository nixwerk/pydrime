"""Workspace resolution and display utilities."""

from __future__ import annotations

from typing import Any

from .api import DrimeClient
from .exceptions import DrimeAPIError, DrimePolicyError
from .policy import ExecutionPolicy


def _workspace_rows(result: Any) -> list[dict[str, Any]]:
    """Return valid workspace mappings from an API response."""
    if not isinstance(result, dict):
        return []
    rows = result.get("workspaces")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _workspace_id(value: Any) -> int | None:
    """Normalize a valid non-negative workspace ID."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def resolve_workspace_identifier(
    client: DrimeClient,
    identifier: int | str | None,
    default_workspace: int | None = None,
    policy: ExecutionPolicy | None = None,
) -> int:
    """Resolve a workspace identifier (ID, name, or None) to an integer ID.

    Parameters
    ----------
    client : DrimeClient
        Client used to retrieve accessible workspaces for name lookups.
    identifier : int, str, or None
        Workspace ID, workspace name, or ``None`` to use the default.
    default_workspace : int, optional
        ID to use when ``identifier`` is ``None``. Defaults to personal storage.
    policy : ExecutionPolicy, optional
        Active profile policy used to assert the selected workspace.

    Returns
    -------
    int
        Resolved workspace ID.

    Raises
    ------
    ValueError
        If the identifier is invalid, no matching workspace exists, or its name
        is ambiguous.
    DrimePolicyError
        If the selected workspace violates the active profile.
    """
    if identifier is None:
        workspace_id = default_workspace if default_workspace is not None else 0
        return policy.resolve_workspace(workspace_id) if policy else workspace_id

    workspace_id = _workspace_id(identifier)
    if isinstance(identifier, int):
        if workspace_id is not None:
            return policy.resolve_workspace(workspace_id) if policy else workspace_id
        raise ValueError("Workspace ID must be a non-negative integer")
    if not isinstance(identifier, str):
        raise ValueError("Workspace identifier must be an ID or name")  # noqa: TRY004

    identifier = identifier.strip()
    if not identifier:
        raise ValueError("Workspace name must not be empty")
    if identifier.isdecimal():
        workspace_id = int(identifier)
        return policy.resolve_workspace(workspace_id) if policy else workspace_id
    if policy and policy.locked:
        raise DrimePolicyError(
            "A locked profile requires its pinned workspace ID, not a name lookup.",
            details={"profile": policy.profile_name},
        )

    matches: list[tuple[int, str]] = []
    for workspace in _workspace_rows(client.get_workspaces()):
        name = workspace.get("name")
        workspace_id = _workspace_id(workspace.get("id"))
        if (
            isinstance(name, str)
            and workspace_id is not None
            and name.casefold() == identifier.casefold()
        ) and workspace_id not in {match_id for match_id, _ in matches}:
            matches.append((workspace_id, name))

    if len(matches) > 1:
        ids = ", ".join(str(workspace_id) for workspace_id, _ in matches)
        raise ValueError(
            f"Workspace name '{identifier}' is ambiguous; use an ID instead: {ids}"
        )
    if matches:
        workspace_id = matches[0][0]
        return policy.resolve_workspace(workspace_id) if policy else workspace_id

    raise ValueError(
        f"Workspace '{identifier}' not found. "
        "Use 'pydrime workspace list' to list available workspaces."
    )


def get_workspace_name(client: DrimeClient, workspace_id: int) -> str | None:
    """Get a workspace name by ID, returning ``None`` if it cannot be found.

    Parameters
    ----------
    client : DrimeClient
        Client used to retrieve accessible workspaces.
    workspace_id : int
        Workspace ID.

    Returns
    -------
    str or None
        Workspace name if found, otherwise ``None``.
    """
    try:
        result = client.get_workspaces()
    except DrimeAPIError:
        return None

    for workspace in _workspace_rows(result):
        if _workspace_id(workspace.get("id")) == workspace_id:
            name = workspace.get("name")
            return name if isinstance(name, str) else None
    return None


def format_workspace_display(
    client: DrimeClient, workspace_id: int
) -> tuple[str, str | None]:
    """Format workspace for display.

    Args:
        client: Drime API client
        workspace_id: Workspace ID

    Returns:
        Tuple of (display_string, workspace_name)
    """
    if workspace_id == 0:
        return ("Personal (0)", None)

    workspace_name = get_workspace_name(client, workspace_id)
    if workspace_name:
        return (f"{workspace_name} ({workspace_id})", workspace_name)
    return (str(workspace_id), None)


def get_folder_display_name(
    client: DrimeClient,
    folder_id: int | None,
    workspace_id: int = 0,
) -> tuple[str, str | None]:
    """Get folder display name for output in a workspace."""
    if folder_id is None:
        return ("/ (Root, ID: 0)", None)

    try:
        folder_info = client.get_folder_info(folder_id, workspace_id=workspace_id)
        folder_name = folder_info.get("name")
        return (f"/{folder_name} (ID: {folder_id})", folder_name)
    except DrimeAPIError:
        return (f"ID {folder_id}", None)
