"""Regression tests for local workspace and action enforcement."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from pydrime.api import DrimeClient
from pydrime.cli.adapters import _DrimeClientAdapter
from pydrime.config import config
from pydrime.exceptions import DrimePolicyError
from pydrime.policy import Action, ExecutionPolicy


@pytest.fixture
def pinned_policy(monkeypatch: pytest.MonkeyPatch) -> ExecutionPolicy:
    policy = ExecutionPolicy.from_profile(
        "agent",
        {
            "locked": True,
            "workspace_id": 9,
            "policy": {
                "read": True,
                "write": True,
                "mkdir": True,
                "move": True,
                "delete": True,
            },
            "allow_workspace_discovery": False,
            "allow_global_views": False,
        },
        None,
        None,
    )
    monkeypatch.setattr(config, "execution_policy", policy)
    return policy


def _response() -> Mock:
    response = Mock()
    response.headers = {"Content-Type": "application/json"}
    response.content = b"{}"
    response.json.return_value = {"data": []}
    return response


def test_file_entry_requests_default_to_the_pinned_workspace(
    pinned_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    http_client = Mock()
    http_client.request.return_value = _response()

    with patch.object(client, "_get_client", return_value=http_client) as get_client:
        client.get_file_entries(workspace_id=None)

    get_client.assert_called_once()
    assert http_client.request.call_args.kwargs["params"]["workspaceId"] == (
        pinned_policy.workspace_id
    )


def test_matching_workspace_is_allowed_and_mismatch_is_rejected(
    pinned_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    http_client = Mock()
    http_client.request.return_value = _response()

    with patch.object(client, "_get_client", return_value=http_client) as get_client:
        client.get_file_entries(workspace_id=pinned_policy.workspace_id)
        with pytest.raises(DrimePolicyError, match="pinned to workspace 9"):
            client.get_file_entries(workspace_id=0)

    get_client.assert_called_once()
    assert http_client.request.call_args.kwargs["params"]["workspaceId"] == 9


def test_locked_profile_denies_workspace_discovery_and_administration(
    pinned_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")
    with patch.object(client, "_get_client") as get_client:
        with pytest.raises(DrimePolicyError):
            client.get_workspaces()
        with pytest.raises(DrimePolicyError):
            client.create_workspace("New workspace")

    get_client.assert_not_called()


def test_rooted_profile_allows_whoami_and_denies_notifications(
    pinned_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    rooted_policy = replace(
        pinned_policy,
        root_folder_id=42,
        allowed_actions=pinned_policy.allowed_actions | {Action.GLOBAL_VIEW},
        allow_global_views=True,
    )
    monkeypatch.setattr(config, "execution_policy", rooted_policy)
    client = DrimeClient(api_key="test-token")
    http_client = Mock()
    http_client.request.return_value = _response()

    with patch.object(client, "_get_client", return_value=http_client):
        client.get_logged_user()
        with pytest.raises(DrimePolicyError, match="Rooted profiles deny unscoped"):
            client.get_notifications()

    assert http_client.request.call_count == 1
    assert http_client.request.call_args.args[1].endswith("/users/me")


def test_notifications_require_global_view_action(
    pinned_policy: ExecutionPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "execution_policy", pinned_policy)
    client = DrimeClient(api_key="test-token")

    with (
        patch.object(client, "_get_client") as get_client,
        pytest.raises(DrimePolicyError, match="global_view"),
    ):
        client.get_notifications()

    get_client.assert_not_called()


def test_locked_profile_distinguishes_permanent_delete(
    pinned_policy: ExecutionPolicy,
) -> None:
    client = DrimeClient(api_key="test-token")

    client._enforce_local_policy(
        "POST",
        "/file-entries/delete",
        {"json": {"entryIds": [1], "workspaceId": 9}},
    )
    with pytest.raises(DrimePolicyError, match="delete_forever"):
        client._enforce_local_policy(
            "POST",
            "/file-entries/delete",
            {
                "json": {
                    "entryIds": [1],
                    "workspaceId": 9,
                    "deleteForever": True,
                }
            },
        )


def test_sync_adapter_rejects_mismatched_storage_id(
    pinned_policy: ExecutionPolicy, tmp_path: Path
) -> None:
    client = Mock(spec=DrimeClient)
    adapter = _DrimeClientAdapter(client, workspace_id=9)

    with pytest.raises(DrimePolicyError, match="pinned to workspace 9"):
        adapter.upload_file(
            file_path=tmp_path / "file.txt",
            relative_path="file.txt",
            storage_id=0,
        )

    client.upload_file.assert_not_called()
