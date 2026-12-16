"""Tests for transactional, namespaced SQLite inventory storage."""

from __future__ import annotations

import sqlite3
import stat
from pathlib import Path

import pytest

from pydrime.index_store import (
    IndexStore,
    IndexStoreError,
    InventoryEntry,
    InventoryScan,
)


def _entry(
    entry_id: int,
    path: str,
    *,
    name: str | None = None,
    parent_id: int | None = None,
    size: int | None = 12,
) -> InventoryEntry:
    return InventoryEntry(
        entry_id=entry_id,
        parent_id=parent_id,
        name=name or Path(path).name,
        path=path,
        kind="file",
        size=size,
        opaque_download_id=f"opaque-{entry_id}",
        remote_file_hash=f"declared-{entry_id}",
        remote_updated_at="2025-01-01T00:00:00Z",
    )


def _publish(
    store: IndexStore,
    entries: list[InventoryEntry],
    *,
    account_id: str = "account-1",
    workspace_id: int = 0,
    root_folder_id: int | None = None,
) -> InventoryScan:
    with store.scan(account_id, workspace_id, root_folder_id) as scan_id:
        store.add_entries(scan_id, entries)
    scan = store.get_scan(scan_id)
    assert scan is not None
    return scan


def test_first_complete_scan_publishes_inventory_and_keeps_metadata_separate(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    entries = [_entry(1, "docs/guide.txt", parent_id=8)]

    scan_id = store.begin_scan("account-1", 4, 8)
    assert store.get_entries("account-1", 4, 8) == []
    assert store.add_entries(scan_id, entries) == 1
    assert store.get_scan(scan_id) == InventoryScan(
        id=scan_id,
        account_id="account-1",
        workspace_id=4,
        root_folder_id=8,
        started_at=store.get_scan(scan_id).started_at,
        completed_at=None,
        complete=False,
        aborted=False,
    )

    completed = store.complete_scan(scan_id)

    assert completed.complete is True
    assert completed.completed_at is not None
    stored = store.get_entries("account-1", 4, 8)
    assert stored == [
        InventoryEntry(
            entry_id=1,
            parent_id=8,
            name="guide.txt",
            path="docs/guide.txt",
            kind="file",
            size=12,
            opaque_download_id="opaque-1",
            remote_file_hash="declared-1",
            remote_updated_at="2025-01-01T00:00:00Z",
            last_seen_scan_id=scan_id,
        )
    ]
    assert store.get_scan_entries(scan_id)[0].entry_id == 1
    assert store.get_latest_complete_scan("account-1", 4, 8) == completed
    assert stored[0].remote_file_hash == "declared-1"


def test_refresh_updates_moves_and_preserves_distinct_duplicate_names(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    _publish(
        store,
        [
            _entry(1, "before/name.txt", name="name.txt"),
            _entry(2, "folder-a/readme.txt", name="readme.txt"),
            _entry(3, "folder-b/readme.txt", name="readme.txt"),
            _entry(4, "removed.txt"),
        ],
    )
    refreshed = _publish(
        store,
        [
            _entry(1, "after/name.txt", name="name.txt", size=30),
            _entry(2, "folder-a/readme.txt", name="readme.txt"),
            _entry(3, "folder-b/readme.txt", name="readme.txt"),
        ],
    )

    current = store.get_entries("account-1", 0, None)
    assert [entry.entry_id for entry in current] == [1, 2, 3]
    assert current[0].path == "after/name.txt"
    assert current[0].size == 30
    assert all(entry.last_seen_scan_id == refreshed.id for entry in current)
    assert [entry.path for entry in store.get_scan_entries(refreshed.id)] == [
        "after/name.txt",
        "folder-a/readme.txt",
        "folder-b/readme.txt",
    ]
    assert [entry.entry_id for entry in store.get_scan_entries(1)] == [1, 2, 3, 4]


def test_interrupted_scan_retains_previous_complete_generation(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    _publish(store, [_entry(1, "existing.txt")])
    scan_id = store.begin_scan("account-1", 0, None)
    store.add_entries(scan_id, [_entry(2, "partial.txt")])

    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [1]
    store.abort_scan(scan_id)

    aborted = store.get_scan(scan_id)
    assert aborted is not None and aborted.aborted and not aborted.complete
    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [1]
    latest_complete = store.get_latest_complete_scan("account-1", 0, None)
    assert latest_complete is not None and latest_complete.id == 1
    with pytest.raises(IndexStoreError, match="Only completed scan"):
        store.get_scan_entries(scan_id)


def test_scan_context_aborts_when_remote_traversal_raises(tmp_path: Path) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    _publish(store, [_entry(1, "existing.txt")])

    with (
        pytest.raises(RuntimeError, match="listing failed"),
        store.scan("account-1", 0, None) as scan_id,
    ):
        store.add_entries(scan_id, [_entry(2, "partial.txt")])
        raise RuntimeError("listing failed")

    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [1]
    latest = store.list_scans("account-1", 0, None)[0]
    assert latest.aborted is True
    assert latest.complete is False


def test_deletions_are_applied_only_after_complete_scan(tmp_path: Path) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    _publish(store, [_entry(1, "keep.txt"), _entry(2, "delete.txt")])
    scan_id = store.begin_scan("account-1", 0, None)
    store.add_entries(scan_id, [_entry(1, "keep.txt")])

    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [
        2,
        1,
    ]
    store.complete_scan(scan_id)
    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [1]

    empty_scan_id = store.begin_scan("account-1", 0, None)
    store.complete_scan(empty_scan_id)
    assert store.get_entries("account-1", 0, None) == []


def test_account_workspace_and_root_namespaces_are_isolated(tmp_path: Path) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    namespaces = [
        ("account-1", 2, 20),
        ("account-1", 2, 21),
        ("account-1", 3, 20),
        ("account-2", 2, 20),
    ]
    for index, (account_id, workspace_id, root_id) in enumerate(namespaces, 1):
        _publish(
            store,
            [_entry(7, f"entry-{index}.txt")],
            account_id=account_id,
            workspace_id=workspace_id,
            root_folder_id=root_id,
        )

    for index, namespace in enumerate(namespaces, 1):
        entries = store.get_entries(*namespace)
        assert [entry.path for entry in entries] == [f"entry-{index}.txt"]


def test_only_one_active_scan_per_namespace_and_other_namespace_can_scan(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    first_scan = store.begin_scan("account-1", 0, None)

    with pytest.raises(IndexStoreError, match="already active"):
        store.begin_scan("account-1", 0, None)

    other_scan = store.begin_scan("account-1", 1, None)
    store.abort_scan(first_scan)
    store.abort_scan(other_scan)


def test_failed_publish_rolls_back_and_keeps_previous_complete_inventory(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    _publish(store, [_entry(1, "existing.txt")])
    scan_id = store.begin_scan("account-1", 0, None)
    store.add_entries(scan_id, [_entry(2, "new.txt")])
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_inventory_entry
            BEFORE INSERT ON entries
            WHEN NEW.entry_id='2'
            BEGIN
                SELECT RAISE(ABORT, 'forced publish failure');
            END
            """
        )

    with pytest.raises(IndexStoreError, match="operation failed"):
        store.complete_scan(scan_id)

    assert [entry.entry_id for entry in store.get_entries("account-1", 0, None)] == [1]
    active = store.get_scan(scan_id)
    assert active is not None and not active.complete and not active.aborted


def test_meta_only_legacy_schema_migrates_without_losing_metadata(
    tmp_path: Path,
) -> None:
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO meta(key, value) VALUES ('legacy', 'preserved')"
        )

    store = IndexStore(path)

    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        metadata = connection.execute(
            "SELECT value FROM meta WHERE key='legacy'"
        ).fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert version == 1
    assert metadata == "preserved"
    assert {"scans", "entries", "scan_entries"}.issubset(tables)
    assert store.get_entries("account-1", 0, None) == []


def test_unsupported_schema_and_corrupt_database_fail_clearly(
    tmp_path: Path,
) -> None:
    unsupported = tmp_path / "unsupported.sqlite3"
    with sqlite3.connect(unsupported) as connection:
        connection.execute("PRAGMA user_version=99")
    with pytest.raises(IndexStoreError, match="version 99 is unsupported"):
        IndexStore(unsupported)

    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a SQLite database")
    with pytest.raises(IndexStoreError, match="corrupt or unreadable"):
        IndexStore(corrupt)


def test_invalid_namespaces_entries_and_scan_limits_are_rejected(
    tmp_path: Path,
) -> None:
    store = IndexStore(tmp_path / "index.sqlite3")
    with pytest.raises(ValueError, match="account_id"):
        store.begin_scan("  ", 0, None)
    with pytest.raises(ValueError, match="workspace_id"):
        store.begin_scan("account-1", True, None)
    with pytest.raises(ValueError, match="root_folder_id"):
        store.begin_scan("account-1", 0, -1)
    with pytest.raises(ValueError, match="limit"):
        store.list_scans("account-1", 0, None, limit=0)

    scan_id = store.begin_scan("account-1", 0, None)
    with pytest.raises(ValueError, match="entry_id"):
        store.add_entries(scan_id, [_entry(0, "invalid.txt")])
    store.abort_scan(scan_id)


def test_default_path_and_new_database_use_private_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_home = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_home))

    store = IndexStore()

    assert store.path == cache_home / "pydrime" / "index.sqlite3"
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700
