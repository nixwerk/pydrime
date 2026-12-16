"""CLI tests for transactional inventory build and refresh commands."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from click.testing import CliRunner

from pydrime.cli import main
from pydrime.config import Config, config
from pydrime.exceptions import DrimeAPIError
from pydrime.index_store import IndexStore, InventoryEntry
from pydrime.policy import ExecutionPolicy


def _entry(
    entry_id: int,
    name: str,
    *,
    parent_id: int = 0,
    kind: str = "file",
) -> dict[str, Any]:
    return {
        "id": entry_id,
        "name": name,
        "type": kind,
        "parent_id": parent_id,
        "file_size": 12 if kind == "file" else 0,
        "hash": f"opaque-{entry_id}",
        "file_hash": f"provider-hash-{entry_id}",
        "updated_at": "2025-01-01T00:00:00Z",
    }


def _page(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"data": entries, "current_page": 1, "last_page": 1}


class FakeDrimeClient:
    def __init__(self) -> None:
        self.listings: dict[int, dict[str, Any]] = {
            0: _page([_entry(10, "docs", kind="folder"), _entry(1, "root.txt")]),
            10: _page([_entry(2, "guide.txt", parent_id=10)]),
        }
        self.listing_pages: dict[tuple[int, int], dict[str, Any]] = {}
        self.get_file_entries = Mock(side_effect=self._get_file_entries)
        self.get_logged_user = Mock(return_value={"user": {"id": 42}})

    def _get_file_entries(
        self,
        *,
        parent_ids: list[int],
        workspace_id: int,
        page: int,
        per_page: int,
    ) -> dict[str, Any]:
        assert workspace_id == 0
        assert per_page == 100
        return self.listing_pages.get(
            (parent_ids[0], page), self.listings[parent_ids[0]]
        )


@pytest.fixture(autouse=True)
def isolate_cli_configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRIME_API_TOKEN", raising=False)
    monkeypatch.delenv("DRIME_API_KEY", raising=False)
    config_dir = tmp_path / ".config" / "pydrime"
    monkeypatch.setattr(Config, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(Config, "CONFIG_FILE", config_dir / "config")
    config.__init__()


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def _invoke_index(
    runner: CliRunner,
    command: str,
    database: Path,
    client: FakeDrimeClient,
) -> Any:
    with patch("pydrime.cli.index_commands.require_api_client", return_value=client):
        return runner.invoke(
            main,
            [
                "--api-key",
                "test-token",
                "--json",
                "index",
                command,
                "--database",
                str(database),
            ],
        )


def test_index_build_and_refresh_publish_complete_recursive_generations(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    client = FakeDrimeClient()

    built = _invoke_index(runner, "build", database, client)

    assert built.exit_code == 0, built.output
    build_data = json.loads(built.output)["data"]
    assert build_data["action"] == "build"
    assert build_data["entry_count"] == 3
    assert build_data["complete"] is True
    store = IndexStore(database)
    initial = store.get_entries("42", 0, None)
    assert [(entry.entry_id, entry.path) for entry in initial] == [
        (10, "docs"),
        (2, "docs/guide.txt"),
        (1, "root.txt"),
    ]

    client.listings[0] = _page(
        [_entry(10, "docs", kind="folder"), _entry(3, "new.txt")]
    )
    client.listings[10] = _page([_entry(2, "renamed.txt", parent_id=10)])
    refreshed = _invoke_index(runner, "refresh", database, client)

    assert refreshed.exit_code == 0, refreshed.output
    refresh_data = json.loads(refreshed.output)["data"]
    assert refresh_data["action"] == "refresh"
    assert refresh_data["scan_id"] == build_data["scan_id"] + 1
    assert refresh_data["entry_count"] == 3
    current_entries = store.get_entries("42", 0, None)
    assert [(entry.entry_id, entry.path) for entry in current_entries] == [
        (10, "docs"),
        (2, "docs/renamed.txt"),
        (3, "new.txt"),
    ]


def test_index_build_follows_all_remote_pages(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    client = FakeDrimeClient()
    client.listing_pages[(0, 1)] = {
        "data": [_entry(10, "docs", kind="folder"), _entry(1, "first.txt")],
        "current_page": 1,
        "last_page": 2,
    }
    client.listing_pages[(0, 2)] = {
        "data": [_entry(3, "second.txt")],
        "current_page": 2,
        "last_page": 2,
    }

    result = _invoke_index(runner, "build", database, client)

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["entry_count"] == 4
    root_pages = [
        call.kwargs["page"]
        for call in client.get_file_entries.call_args_list
        if call.kwargs["parent_ids"] == [0]
    ]
    assert root_pages == [1, 2]


def test_interrupted_refresh_retains_previous_complete_generation(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    client = FakeDrimeClient()
    built = _invoke_index(runner, "build", database, client)
    assert built.exit_code == 0, built.output

    previous_entries = IndexStore(database).get_entries("42", 0, None)
    client.listings[0] = _page(
        [_entry(10, "docs", kind="folder"), _entry(3, "new.txt")]
    )
    client.get_file_entries.side_effect = [
        client.listings[0],
        DrimeAPIError("remote response may contain sensitive detail"),
    ]

    refreshed = _invoke_index(runner, "refresh", database, client)

    assert refreshed.exit_code == 1
    assert "previous complete generation was retained" in refreshed.output
    assert "sensitive detail" not in refreshed.output
    store = IndexStore(database)
    assert store.get_entries("42", 0, None) == previous_entries
    scans = store.list_scans("42", 0, None)
    assert scans[0].aborted is True
    assert scans[0].complete is False
    assert scans[1].complete is True


def test_index_scan_requires_read_policy_before_network_access(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeDrimeClient()
    denied_policy = ExecutionPolicy.from_profile(
        "locked",
        {"locked": True, "workspace_id": 0, "policy": {"read": False}},
        None,
        None,
    )
    monkeypatch.setattr(
        "pydrime.cli.index_commands.config",
        Mock(execution_policy=denied_policy),
    )

    with patch("pydrime.cli.index_commands.require_api_client", return_value=client):
        result = runner.invoke(
            main,
            [
                "--api-key",
                "test-token",
                "index",
                "build",
                "--workspace",
                "0",
                "--database",
                str(tmp_path / "index.sqlite3"),
            ],
        )

    assert result.exit_code == 1
    assert client.get_file_entries.call_count == 0
    assert client.get_logged_user.call_count == 0


def test_offline_search_and_status_preserve_namespace_isolation(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    store = IndexStore(database)
    namespaces = [
        ("account-a", 0, None, 1, "alpha.txt", "docs/alpha.txt"),
        ("account-b", 0, None, 2, "beta.txt", "docs/beta.txt"),
        ("account-a", 1, None, 3, "workspace.txt", "workspace.txt"),
        ("account-a", 0, 10, 4, "root.txt", "root.txt"),
    ]
    for account_id, workspace_id, root_id, entry_id, name, path in namespaces:
        entry = InventoryEntry(
            entry_id=entry_id,
            parent_id=None,
            name=name,
            path=path,
            kind="file",
            size=5,
        )
        with store.scan(account_id, workspace_id, root_id) as scan_id:
            store.add_entries(scan_id, [entry])

    status = runner.invoke(
        main,
        ["--json", "index", "status", "--database", str(database)],
    )

    assert status.exit_code == 0, status.output
    status_data = json.loads(status.output)["data"]
    assert [item["account_id"] for item in status_data["namespaces"]] == [
        "account-a",
        "account-b",
    ]
    assert [item["entry_count"] for item in status_data["namespaces"]] == [1, 1]

    search = runner.invoke(
        main,
        [
            "--json",
            "index",
            "search",
            "*.txt",
            "--account-id",
            "account-a",
            "--database",
            str(database),
        ],
    )

    assert search.exit_code == 0, search.output
    search_data = json.loads(search.output)["data"]
    assert search_data["account_id"] == "account-a"
    assert [(entry["entry_id"], entry["path"]) for entry in search_data["entries"]] == [
        (1, "docs/alpha.txt")
    ]

    ambiguous_search = runner.invoke(
        main,
        ["--json", "index", "search", "*.txt", "--database", str(database)],
    )
    assert ambiguous_search.exit_code == 1
    assert "provide --account-id" in ambiguous_search.output


def test_index_diff_reports_generation_changes_without_applying_them(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    store = IndexStore(database)

    def entry(
        entry_id: int,
        name: str,
        path: str,
        *,
        size: int = 12,
        remote_file_hash: str | None = None,
    ) -> InventoryEntry:
        return InventoryEntry(
            entry_id=entry_id,
            parent_id=None,
            name=name,
            path=path,
            kind="file",
            size=size,
            opaque_download_id=f"opaque-{entry_id}",
            remote_file_hash=remote_file_hash or f"hash-{entry_id}",
            remote_updated_at="2025-01-01T00:00:00Z",
        )

    with store.scan("account-a", 0, None) as scan_id:
        store.add_entries(
            scan_id,
            [
                entry(1, "same.txt", "same.txt"),
                entry(2, "removed.txt", "removed.txt"),
                entry(3, "old.txt", "old.txt"),
            ],
        )
    with store.scan("account-a", 0, None) as scan_id:
        store.add_entries(
            scan_id,
            [
                entry(1, "same.txt", "same.txt"),
                entry(3, "renamed.txt", "renamed.txt", size=15),
                entry(4, "added.txt", "added.txt"),
            ],
        )

    result = runner.invoke(
        main,
        ["--json", "index", "diff", "--database", str(database)],
    )

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["baseline_available"] is True
    assert data["authoritative"] is False
    assert [row["entry_id"] for row in data["added"]] == [4]
    assert [row["entry_id"] for row in data["removed"]] == [2]
    assert data["changed"][0]["entry_id"] == 3
    assert data["changed"][0]["fields"] == ["name", "path", "size"]
    assert "apply" not in data
    assert "delete" not in data


def test_index_export_emits_only_the_latest_complete_snapshot(
    tmp_path: Path, runner: CliRunner
) -> None:
    database = tmp_path / "index.sqlite3"
    store = IndexStore(database)
    with store.scan("account-a", 0, None) as scan_id:
        store.add_entries(
            scan_id,
            [
                InventoryEntry(
                    entry_id=6,
                    parent_id=None,
                    name="stale.txt",
                    path="stale.txt",
                    kind="file",
                    size=5,
                )
            ],
        )
    with store.scan("account-a", 0, None) as scan_id:
        store.add_entries(
            scan_id,
            [
                InventoryEntry(
                    entry_id=7,
                    parent_id=None,
                    name="report.txt",
                    path="report.txt",
                    kind="file",
                    size=23,
                    opaque_download_id="opaque-7",
                    remote_file_hash="provider-hash-7",
                )
            ],
        )

    result = runner.invoke(
        main,
        ["index", "export", "--json", "--database", str(database)],
    )

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["schema"] == "pydrime.index.v1"
    assert data["authoritative"] is False
    assert data["account_id"] == "account-a"
    assert data["entries"] == [
        {
            "entry_id": 7,
            "parent_id": None,
            "name": "report.txt",
            "path": "report.txt",
            "kind": "file",
            "size": 23,
            "remote_updated_at": None,
            "opaque_download_id": "opaque-7",
            "remote_file_hash": "provider-hash-7",
            "last_seen_scan_id": 2,
        }
    ]

    output_path = tmp_path / "inventory.json"
    written = runner.invoke(
        main,
        [
            "index",
            "export",
            "--output",
            str(output_path),
            "--database",
            str(database),
        ],
    )
    assert written.exit_code == 0, written.output
    assert json.loads(output_path.read_text(encoding="utf-8")) == data
