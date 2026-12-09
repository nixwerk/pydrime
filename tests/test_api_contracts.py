"""Request contract tests for current Drime API endpoints."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from pydrime.api import DrimeClient


@pytest.fixture
def client() -> DrimeClient:
    """Return a client with request transport mocked."""
    api_client = DrimeClient(api_key="test-key")
    api_client._request = Mock(return_value={})
    return api_client


def test_user_workspace_endpoints(client: DrimeClient) -> None:
    client.get_logged_user()
    client._request.assert_called_once_with("GET", "/users/me")

    client._request.reset_mock()
    client.get_workspaces()
    client._request.assert_called_once_with("GET", "/me/workspaces")

    client._request.reset_mock()
    client.get_space_usage(workspace_id=37)
    client._request.assert_called_once_with(
        "GET", "/user/space-usage", params={"workspaceId": 37}
    )


def test_workspace_management_endpoints(client: DrimeClient) -> None:
    client.create_workspace("Research")
    client._request.assert_called_once_with(
        "POST", "/workspace", json={"name": "Research"}
    )

    client._request.reset_mock()
    client.get_workspace(37)
    client._request.assert_called_once_with("GET", "/workspace/37")

    client._request.reset_mock()
    client.update_workspace(37, "Research 2")
    client._request.assert_called_once_with(
        "PUT", "/workspace/37", json={"name": "Research 2"}
    )

    client._request.reset_mock()
    client.delete_workspace(37)
    client._request.assert_called_once_with(
        "POST", "/workspace/37", params={"_method": "DELETE"}
    )


def test_workspace_avatar_roles_and_stats(client: DrimeClient) -> None:
    client.upload_workspace_avatar(37, "data:image/png;base64,abc")
    client._request.assert_called_once_with(
        "POST",
        "/workspace/37/avatar",
        json={"avatar": "data:image/png;base64,abc"},
    )

    client._request.reset_mock()
    client.get_workspace_roles()
    client._request.assert_called_once_with("GET", "/workspace_roles")

    client._request.reset_mock()
    client.get_workspace_file_stats(workspace_id=37)
    client._request.assert_called_once_with(
        "GET", "/workspace_files", params={"workspaceId": 37}
    )


def test_workspace_and_metadata_validation(client: DrimeClient) -> None:
    with pytest.raises(ValueError, match="Workspace name must not be empty"):
        client.create_workspace(" \t")
    with pytest.raises(ValueError, match="Workspace name must not be empty"):
        client.update_workspace(1, "  ")
    client._request.assert_not_called()

    with pytest.raises(ValueError, match="At least one field"):
        client.update_file_entry(2)
    with pytest.raises(ValueError, match="At least one metadata field"):
        client.set_file_metadata(2)
    client._request.assert_not_called()


def test_notifications_contract(client: DrimeClient) -> None:
    client.get_notifications(per_page=25, page=3)
    client._request.assert_called_once_with(
        "GET", "/notifications", params={"per_page": 25, "page": 3}
    )


def test_list_file_entries_contract(client: DrimeClient) -> None:
    client.get_file_entries(
        per_page=20,
        page=3,
        parent_ids=[41, 42],
        workspace_id=37,
        order_by="name",
        order_dir="asc",
    )
    client._request.assert_called_once_with(
        "GET",
        "/drive/file-entries",
        params={
            "perPage": 20,
            "workspaceId": 37,
            "page": 3,
            "parentIds": [41, 42],
            "orderBy": "name",
            "orderDir": "asc",
        },
    )


def test_file_entry_details_and_update_contract(client: DrimeClient) -> None:
    client.get_file_entry(41, workspace_id=37)
    client._request.assert_called_once_with(
        "GET", "/file-entries/41/model", params={"workspaceId": 37}
    )

    client._request.reset_mock()
    client.update_file_entry(
        41, name="renamed.txt", description="notes", workspace_id=37
    )
    client._request.assert_called_once_with(
        "PUT",
        "/file-entries/41",
        params={"workspaceId": 37},
        json={"name": "renamed.txt", "description": "notes"},
    )


def test_file_metadata_and_integrity_contract(client: DrimeClient) -> None:
    client.set_file_metadata(
        41,
        last_modified=1712345678000,
        exif_data={"camera": "test"},
        live_photo_cid="cid",
    )
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/41/metadata",
        json={
            "lastModified": 1712345678000,
            "exifData": {"camera": "test"},
            "livePhotoCID": "cid",
        },
    )

    digest = "a" * 64
    client._request.reset_mock()
    client.check_file_hash(digest, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/hash/check",
        json={"fileHash": digest, "workspaceId": 37},
    )

    client._request.reset_mock()
    client.verify_file_integrity(41, digest)
    client._request.assert_called_once_with(
        "POST", "/file-entries/41/verify-integrity", json={"sha256": digest}
    )


@pytest.mark.parametrize("digest", ["", "a" * 63, "g" * 64])
def test_hash_endpoints_reject_invalid_sha256(client: DrimeClient, digest: str) -> None:
    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        client.check_file_hash(digest)
    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        client.verify_file_integrity(41, digest)
    client._request.assert_not_called()


def test_delete_file_entries_contract(client: DrimeClient) -> None:
    client.delete_file_entries(
        [], delete_forever=True, workspace_id=37, empty_trash=True
    )
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/delete",
        json={
            "entryIds": [],
            "deleteForever": True,
            "emptyTrash": True,
            "workspaceId": 37,
        },
    )


def test_folder_creation_and_user_folders_contract(client: DrimeClient) -> None:
    client.create_folder("Archive", parent_id=41, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/folders",
        params={"workspaceId": 37},
        json={"name": "Archive", "parentId": 41},
    )

    client._request.reset_mock()
    client.get_user_folders(12, workspace_id=37, vault=True)
    client._request.assert_called_once_with(
        "GET",
        "/users/12/folders",
        params={"workspaceId": 37, "vault": 1},
    )


def test_move_duplicate_and_restore_contracts(client: DrimeClient) -> None:
    client.move_file_entries([4, 5], destination_id=None, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/move",
        params={"workspaceId": 37},
        json={"entryIds": [4, 5], "destinationId": None},
    )

    client._request.reset_mock()
    client.duplicate_file_entries([4], destination_id=41, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/duplicate",
        params={"workspaceId": 37},
        json={"entryIds": [4], "destinationId": 41},
    )

    client._request.reset_mock()
    client.restore_file_entries([4, 5])
    client._request.assert_called_once_with(
        "POST", "/file-entries/restore", json={"entryIds": [4, 5]}
    )


def test_archive_extract_contract(client: DrimeClient) -> None:
    client.extract_archive(41, None, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/file-entries/41/extract",
        params={"workspaceId": 37},
        json={"parentId": 0, "password": None},
    )


def test_folder_and_file_utility_endpoints(client: DrimeClient) -> None:
    client.get_folder_count(41)
    client._request.assert_called_once_with("GET", "/folders/41/count")

    client._request.reset_mock()
    client.get_folder_path("folder-hash", vault_id=9)
    client._request.assert_called_once_with(
        "GET", "/folders/folder-hash/path", params={"vaultId": 9}
    )

    client._request.reset_mock()
    client._request.return_value = {"name": "report (1).pdf"}
    client.get_available_name("report.pdf", parent_id=41, workspace_id=37)
    client._request.assert_called_once_with(
        "POST",
        "/entry/getAvailableName",
        json={"name": "report.pdf", "parentId": 41, "workspaceId": 37},
    )

    client._request.reset_mock()
    client.get_file_tags("project")
    client._request.assert_called_once_with(
        "GET", "/file-entry-tags", params={"query": "project"}
    )

    client._request.reset_mock()
    client.get_file_backup_history(41, workspace_id=37)
    client._request.assert_called_once_with(
        "GET",
        "/file-backup",
        params={"file_id": 41, "workspaceId": 37},
    )

    client._request.reset_mock()
    client.convert_file(
        "https://example.test/report.docx", "report.docx", "pdf", workspace_id=37
    )
    client._request.assert_called_once_with(
        "POST",
        "/entry/convert",
        params={"workspaceId": 37},
        json={
            "url": "https://example.test/report.docx",
            "filename": "report.docx",
            "outputformat": "pdf",
        },
    )
