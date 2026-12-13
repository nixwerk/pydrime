"""Regression tests for rooted-profile containment and navigation."""

import re
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from pydrime.api import DrimeClient
from pydrime.cli.info_commands import pwd
from pydrime.cli.utility_commands import cd
from pydrime.config import config
from pydrime.exceptions import DrimePolicyError
from pydrime.file_entries_manager import FileEntriesManager
from pydrime.output import OutputFormatter
from pydrime.policy import ExecutionPolicy


@pytest.fixture
def rooted_policy(monkeypatch: pytest.MonkeyPatch) -> ExecutionPolicy:
    policy = ExecutionPolicy.from_profile(
        "rooted",
        {
            "locked": True,
            "workspace_id": 9,
            "root_folder_id": 10,
            "cwd_folder_id": 10,
            "policy": {
                "read": True,
                "write": True,
                "mkdir": True,
                "move": True,
                "delete": True,
                "delete_forever": True,
                "vault": True,
                "global_view": True,
            },
            "allow_workspace_discovery": False,
            "allow_global_views": True,
        },
        None,
        None,
    )
    monkeypatch.setattr(config, "execution_policy", policy)
    return policy


@pytest.fixture
def read_only_policy(monkeypatch: pytest.MonkeyPatch) -> ExecutionPolicy:
    policy = ExecutionPolicy.from_profile(
        "read-only",
        {"locked": True, "workspace_id": 9, "policy": {"read": True}},
        None,
        None,
    )
    monkeypatch.setattr(config, "execution_policy", policy)
    return policy


def _entry_lookup(parents: dict[int, int | None], hashes: dict[str, int] | None = None):
    def request(method: str, endpoint: str, **kwargs):
        if endpoint == "/drive/file-entries":
            query = kwargs.get("params", {}).get("query")
            entry_id = (hashes or {}).get(query)
            rows = [] if entry_id is None else [{"id": entry_id, "hash": query}]
            return {"data": rows}
        match = re.fullmatch(r"/file-entries/(\d+)/model", endpoint)
        if match:
            entry_id = int(match.group(1))
            return {
                "fileEntry": {
                    "id": entry_id,
                    "parent_id": parents.get(entry_id),
                }
            }
        raise AssertionError(f"Unexpected policy lookup: {method} {endpoint}")

    return request


def test_file_entries_manager_uses_profile_root(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    client.get_file_entries = Mock(return_value={"data": []})
    manager = FileEntriesManager(client, workspace_id=9)

    assert manager.get_all_in_folder() == []
    client.get_file_entries.assert_called_once_with(
        parent_ids=[rooted_policy.root_folder_id],
        workspace_id=9,
        per_page=100,
        page=1,
    )


def test_root_listing_defaults_to_configured_folder(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    request = {"params": {"workspaceId": 9}}

    client._enforce_local_policy("GET", "/drive/file-entries", request)

    assert request["params"]["parentIds"] == [rooted_policy.root_folder_id]


def test_empty_parent_filter_is_replaced_with_root(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    request = {"params": {"workspaceId": 9, "parentIds": []}}

    client._enforce_local_policy("GET", "/drive/file-entries", request)

    assert request["params"]["parentIds"] == [rooted_policy.root_folder_id]


def test_create_folder_defaults_to_configured_root(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    payload = {"name": "New folder", "parentId": None}

    client._enforce_local_policy(
        "POST",
        "/folders",
        {"params": {"workspaceId": 9}, "json": payload},
    )

    assert payload["parentId"] == rooted_policy.root_folder_id
    with pytest.raises(DrimePolicyError, match="pinned to workspace 9"):
        client._enforce_local_policy(
            "POST",
            "/folders",
            {
                "params": {"workspaceId": 9},
                "json": {"name": "Wrong workspace", "workspaceId": 0},
            },
        )


def test_nested_entry_is_allowed_but_outside_id_and_hash_are_denied(
    rooted_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = DrimeClient(api_key="test-token")
    monkeypatch.setattr(
        client,
        "_request",
        _entry_lookup({20: 10, 30: 20, 99: 0}, {"outside-hash": 99}),
    )

    client._enforce_local_policy(
        "GET", "/file-entries/30/model", {"params": {"workspaceId": 9}}
    )
    with pytest.raises(DrimePolicyError, match="outside the configured root"):
        client._enforce_local_policy(
            "GET", "/file-entries/99/model", {"params": {"workspaceId": 9}}
        )
    with pytest.raises(DrimePolicyError, match="outside the configured root"):
        client._enforce_local_policy(
            "GET",
            "/file-entries/download/outside-hash",
            {"params": {"workspaceId": 9}},
        )


def test_read_only_locked_profile_can_verify_entry(
    read_only_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    request = {"json": {"sha256": "a" * 64}}

    client._enforce_local_policy("POST", "/file-entries/41/verify-integrity", request)

    assert request["json"]["workspaceId"] == 9


def test_locked_profile_without_read_cannot_verify_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = ExecutionPolicy.from_profile(
        "no-read",
        {"locked": True, "workspace_id": 9, "policy": {"write": True}},
        None,
        None,
    )
    monkeypatch.setattr(config, "execution_policy", policy)
    client = DrimeClient(api_key="test-token")

    with pytest.raises(DrimePolicyError, match="denies action 'read'"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/41/verify-integrity",
            {"json": {"sha256": "a" * 64}},
        )


def test_read_only_rooted_profile_still_rejects_hash_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = ExecutionPolicy.from_profile(
        "read-only-rooted",
        {
            "locked": True,
            "workspace_id": 9,
            "root_folder_id": 10,
            "policy": {"read": True},
        },
        None,
        None,
    )
    monkeypatch.setattr(config, "execution_policy", policy)
    client = DrimeClient(api_key="test-token")

    with pytest.raises(DrimePolicyError, match="cannot be constrained"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/hash/check",
            {"json": {"fileHash": "a" * 64}},
        )


def test_rooted_profile_allows_integrity_verification_inside_root(
    rooted_policy: ExecutionPolicy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = DrimeClient(api_key="test-token")
    monkeypatch.setattr(client, "_request", _entry_lookup({20: 10, 30: 20}))
    request = {"json": {"sha256": "a" * 64}}

    client._enforce_local_policy("POST", "/file-entries/30/verify-integrity", request)

    assert request["json"]["workspaceId"] == 9


def test_rooted_profile_rejects_integrity_verification_outside_root(
    rooted_policy: ExecutionPolicy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = DrimeClient(api_key="test-token")
    monkeypatch.setattr(client, "_request", _entry_lookup({99: 0}))

    with pytest.raises(DrimePolicyError, match="outside the configured root"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/99/verify-integrity",
            {"json": {"sha256": "a" * 64}},
        )


def test_move_checks_source_and_destination_containment(
    rooted_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = DrimeClient(api_key="test-token")
    monkeypatch.setattr(client, "_request", _entry_lookup({20: 10, 99: 0}))

    with pytest.raises(DrimePolicyError, match="outside the configured root"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/move",
            {
                "params": {"workspaceId": 9},
                "json": {"entryIds": [20], "destinationId": 99},
            },
        )
    with pytest.raises(DrimePolicyError, match="outside the configured root"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/move",
            {
                "params": {"workspaceId": 9},
                "json": {"entryIds": [99], "destinationId": 10},
            },
        )


def test_rooted_profile_rejects_empty_trash_and_global_views(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")

    with pytest.raises(DrimePolicyError, match="global trash"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/delete",
            {
                "json": {
                    "workspaceId": 9,
                    "entryIds": [],
                    "deleteForever": True,
                    "emptyTrash": True,
                }
            },
        )
    with pytest.raises(DrimePolicyError, match="unscoped global operations"):
        client._enforce_local_policy(
            "GET", "/workspace_files", {"params": {"workspaceId": 9}}
        )
    with pytest.raises(DrimePolicyError, match="global file view"):
        client._enforce_local_policy(
            "GET",
            "/drive/file-entries",
            {"params": {"workspaceId": 9, "recentOnly": True}},
        )


def test_rooted_profile_rejects_unscopable_endpoints(
    rooted_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")

    for method, endpoint in (
        ("POST", "/file-entries/hash/check"),
        ("GET", "/vault/file-entries/download/hash"),
    ):
        with pytest.raises(DrimePolicyError, match="cannot be constrained"):
            client._enforce_local_policy(
                method, endpoint, {"params": {"workspaceId": 9}}
            )

    with pytest.raises(DrimePolicyError, match="cannot be constrained"):
        client._enforce_local_policy(
            "POST",
            "/uploads/validate",
            {"params": {"workspaceId": 9}, "json": {"files": []}},
        )
    with pytest.raises(DrimePolicyError, match="cannot be constrained"):
        client._enforce_local_policy(
            "GET",
            "/drive/file-entries",
            {"params": {"workspaceId": 9, "vault": 1}},
        )
    with pytest.raises(DrimePolicyError, match="cannot be constrained"):
        client._enforce_local_policy(
            "POST",
            "/folders",
            {
                "params": {"workspaceId": 9},
                "json": {"name": "Vault folder", "vaultId": 5},
            },
        )


def test_root_folder_is_the_cli_root_and_parent_navigation_stops(
    rooted_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "is_configured", lambda: True)
    monkeypatch.setattr(config, "get_current_folder", lambda: 10)
    save_current_folder = Mock()
    monkeypatch.setattr(config, "save_current_folder", save_current_folder)
    runner = CliRunner()
    context = {"api_key": None, "out": OutputFormatter()}

    parent = runner.invoke(cd, [".."], obj=context)
    assert parent.exit_code == 0
    assert "Already at root directory" in parent.output
    save_current_folder.assert_not_called()

    root = runner.invoke(cd, ["/"], obj=context)
    assert root.exit_code == 0
    save_current_folder.assert_called_once_with(10)


def test_pwd_reports_rooted_folder_as_slash(
    rooted_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "is_configured", lambda: False)
    monkeypatch.setattr(config, "get_current_folder", lambda: None)
    monkeypatch.setattr(config, "get_default_workspace", lambda: 9)

    result = CliRunner().invoke(
        pwd,
        [],
        obj={"api_key": None, "out": OutputFormatter()},
    )

    assert result.exit_code == 0
    assert "/ (ID: 10)" in result.output
