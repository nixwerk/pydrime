"""Tests for pydrime-owned syncengine compatibility helpers."""

import json
from pathlib import Path
from types import MappingProxyType

import pytest
from syncengine import SyncMode, SyncResult

from pydrime.cli.sync_compat import (
    load_sync_pairs_config,
    parse_sync_mode,
    parse_sync_pair_literal,
    sync_result_to_dict,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("twoWay", SyncMode.TWO_WAY),
        ("TW", SyncMode.TWO_WAY),
        ("localToCloud", SyncMode.SOURCE_TO_DESTINATION),
        ("std", SyncMode.SOURCE_TO_DESTINATION),
        ("localBackup", SyncMode.SOURCE_BACKUP),
        ("sb", SyncMode.SOURCE_BACKUP),
        ("cloudToLocal", SyncMode.DESTINATION_TO_SOURCE),
        ("dts", SyncMode.DESTINATION_TO_SOURCE),
        ("cloudBackup", SyncMode.DESTINATION_BACKUP),
        ("db", SyncMode.DESTINATION_BACKUP),
    ],
)
def test_parse_sync_mode_accepts_canonical_modes_and_documented_aliases(
    value: str, expected: SyncMode
) -> None:
    assert parse_sync_mode(value) is expected


def test_parse_sync_mode_rejects_unknown_alias() -> None:
    with pytest.raises(ValueError, match="Invalid sync mode"):
        parse_sync_mode("legacyUnknown")


def test_parse_sync_pair_literal_with_mode() -> None:
    pair = parse_sync_pair_literal("/local/path:tw:/remote/path")

    assert pair is not None
    assert pair.source == Path("/local/path")
    assert pair.destination == "remote/path"
    assert pair.sync_mode is SyncMode.TWO_WAY


def test_parse_sync_pair_literal_supports_windows_drive_letter() -> None:
    pair = parse_sync_pair_literal(r"C:\Users\alice\docs:std:/Documents")

    assert pair is not None
    assert str(pair.source) == r"C:\Users\alice\docs"
    assert pair.destination == "Documents"
    assert pair.sync_mode is SyncMode.SOURCE_TO_DESTINATION


def test_parse_sync_pair_literal_supports_two_part_legacy_form() -> None:
    pair = parse_sync_pair_literal("/local/path:/remote/path")

    assert pair is not None
    assert pair.sync_mode is SyncMode.TWO_WAY
    assert pair.destination == "remote/path"


def test_parse_sync_pair_literal_returns_none_for_windows_path() -> None:
    assert parse_sync_pair_literal(r"C:\Users\alice\docs") is None


def test_parse_sync_pair_literal_rejects_invalid_mode() -> None:
    with pytest.raises(ValueError, match="supported mode"):
        parse_sync_pair_literal("/local/dir:unknown:/remote/dir")


def test_parse_sync_pair_literal_rejects_empty_path() -> None:
    with pytest.raises(ValueError, match="include local and remote paths"):
        parse_sync_pair_literal("/local/dir:tw:")


def test_load_sync_pairs_config_normalizes_modes_and_preserves_options(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "sync.json"
    config_path.write_text(
        json.dumps(
            [
                {
                    "local": "/local/path",
                    "remote": "/remote/path",
                    "syncMode": "std",
                    "workspace": 7,
                    "ignore": ["*.tmp"],
                    "excludeDotFiles": True,
                }
            ]
        ),
        encoding="utf-8",
    )

    pairs = load_sync_pairs_config(config_path)

    assert pairs == [
        {
            "local": "/local/path",
            "remote": "/remote/path",
            "syncMode": "sourceToDestination",
            "workspace": 7,
            "ignore": ["*.tmp"],
            "excludeDotFiles": True,
        }
    ]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, "JSON list"),
        ([None], "JSON object"),
        ([{"local": "/source"}], "missing required fields"),
        (
            [{"local": "/source", "remote": "/dest", "syncMode": "invalid"}],
            "Invalid sync mode",
        ),
        (
            [
                {
                    "local": "/source",
                    "remote": "/dest",
                    "syncMode": "twoWay",
                    "unexpected": True,
                }
            ],
            "unknown fields",
        ),
    ],
)
def test_load_sync_pairs_config_rejects_invalid_input(
    tmp_path: Path, data: object, message: str
) -> None:
    config_path = tmp_path / "sync.json"
    config_path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_sync_pairs_config(config_path)


def test_sync_result_to_dict_returns_mutable_statistics() -> None:
    result = SyncResult(uploads=2)

    stats = sync_result_to_dict(result)
    stats["pair_index"] = 1

    assert stats["uploads"] == 2
    assert stats["pair_index"] == 1
    assert "pair_index" not in result


def test_sync_result_to_dict_accepts_read_only_mapping() -> None:
    stats = sync_result_to_dict(MappingProxyType({"uploads": 1}))

    assert stats == {"uploads": 1}
    stats["pair_index"] = 0
