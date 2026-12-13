"""Compatibility helpers for pydrime's syncengine 0.4 integration."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from syncengine import SyncMode, SyncPair, SyncResult

_MODE_ALIASES = {
    "tw": "twoWay",
    "std": "sourceToDestination",
    "localtocloud": "sourceToDestination",
    "sb": "sourceBackup",
    "localbackup": "sourceBackup",
    "dts": "destinationToSource",
    "cloudtolocal": "destinationToSource",
    "db": "destinationBackup",
    "cloudbackup": "destinationBackup",
}


def parse_sync_mode(value: str) -> SyncMode:
    """Parse a canonical sync mode or a pydrime-documented legacy alias.

    Parameters
    ----------
    value
        Mode name supplied by a pydrime config file or CLI literal.

    Returns
    -------
    SyncMode
        The canonical syncengine mode.

    Raises
    ------
    ValueError
        If the value is not a supported canonical mode or documented alias.
    """
    if not isinstance(value, str):
        raise ValueError("Sync mode must be a string")  # noqa: TRY004

    normalized = _MODE_ALIASES.get(value.lower(), value)
    return SyncMode.from_string(normalized)


def load_sync_pairs_config(path: str | Path) -> list[dict[str, Any]]:
    """Load and validate pydrime's JSON list of sync pair configurations.

    Parameters
    ----------
    path
        Path to the JSON configuration file.

    Returns
    -------
    list of dict
        Validated pair mappings with canonical sync mode values.

    Raises
    ------
    ValueError
        If the file cannot be read, does not contain a list, or contains an
        invalid sync pair.
    """
    config_path = Path(path)
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Could not read sync config {config_path}: {error}"
        ) from error

    if not isinstance(data, list):
        raise ValueError("Sync config must contain a JSON list of sync pairs")  # noqa: TRY004

    normalized_pairs: list[dict[str, Any]] = []
    required_fields = {"local", "remote", "syncMode"}
    allowed_fields = {
        "local",
        "remote",
        "syncMode",
        "storage",
        "workspace",
        "disableLocalTrash",
        "ignore",
        "excludeDotFiles",
    }

    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Sync pair at index {index} must be a JSON object")  # noqa: TRY004

        missing = required_fields - item.keys()
        if missing:
            fields = ", ".join(sorted(missing))
            raise ValueError(
                f"Sync pair at index {index} is missing required fields: {fields}"
            )

        unknown = item.keys() - allowed_fields
        if unknown:
            fields = ", ".join(sorted(unknown))
            raise ValueError(f"Sync pair at index {index} has unknown fields: {fields}")

        if not isinstance(item["local"], str) or not item["local"]:
            raise ValueError(
                f"Sync pair at index {index}: local must be a non-empty string"
            )
        if not isinstance(item["remote"], str):
            raise ValueError(f"Sync pair at index {index}: remote must be a string")  # noqa: TRY004

        pair = dict(item)
        try:
            pair["syncMode"] = parse_sync_mode(item["syncMode"]).value
        except ValueError as error:
            raise ValueError(f"Sync pair at index {index}: {error}") from error

        for field in ("disableLocalTrash", "excludeDotFiles"):
            if field in pair and not isinstance(pair[field], bool):
                raise ValueError(
                    f"Sync pair at index {index}: {field} must be a boolean"
                )

        if "ignore" in pair and (
            not isinstance(pair["ignore"], list)
            or not all(isinstance(pattern, str) for pattern in pair["ignore"])
        ):
            raise ValueError(
                f"Sync pair at index {index}: ignore must be a list of strings"
            )

        for field in ("storage", "workspace"):
            if (
                field in pair
                and pair[field] is not None
                and (
                    isinstance(pair[field], bool)
                    or not isinstance(pair[field], (str, int))
                )
            ):
                raise ValueError(
                    f"Sync pair at index {index}: {field} must be a string or integer"
                )

        normalized_pairs.append(pair)

    return normalized_pairs


def _is_windows_drive_colon(value: str, position: int) -> bool:
    return position == 1 and len(value) > 2 and value[0].isalpha() and value[2] in "\\/"


def parse_sync_pair_literal(value: str) -> SyncPair | None:
    """Parse a documented pydrime sync-pair literal, if one is present.

    The accepted forms are ``local:mode:remote`` and the historical
    ``local:remote`` two-way form. A Windows drive-letter colon is not treated
    as a separator.

    Parameters
    ----------
    value
        CLI path argument to inspect.

    Returns
    -------
    SyncPair or None
        Parsed pair, or ``None`` when the value contains no pair separator.

    Raises
    ------
    ValueError
        If the value looks like a pair but is malformed or has an invalid mode.
    """
    if not isinstance(value, str) or not value:
        return None

    separators = [
        position
        for position, character in enumerate(value)
        if character == ":" and not _is_windows_drive_colon(value, position)
    ]
    if not separators:
        return None

    if len(separators) == 1:
        separator = separators[0]
        source, destination = value[:separator], value[separator + 1 :]
        if not source or not destination:
            raise ValueError("Sync pair must include local and remote paths")
        return SyncPair(Path(source), destination, SyncMode.TWO_WAY)

    for index in range(len(separators) - 1, 0, -1):
        mode_start = separators[index - 1] + 1
        mode_end = separators[index]
        try:
            mode = parse_sync_mode(value[mode_start:mode_end])
        except ValueError:
            continue

        source = value[: separators[index - 1]]
        destination = value[separators[index] + 1 :]
        if not source or not destination:
            raise ValueError("Sync pair must include local and remote paths")
        return SyncPair(Path(source), destination, mode)

    raise ValueError("Sync pair must use 'local:mode:remote' with a supported mode")


def sync_result_to_dict(result: SyncResult | Mapping[str, int]) -> dict[str, int]:
    """Return mutable sync statistics from a syncengine result.

    Parameters
    ----------
    result
        A syncengine result or mapping used by a test double.

    Returns
    -------
    dict of str to int
        Mutable aggregate statistics suitable for CLI augmentation and JSON output.
    """
    if isinstance(result, SyncResult):
        return result.to_dict()
    return dict(result)
