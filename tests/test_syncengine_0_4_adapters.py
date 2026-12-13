"""Syncengine 0.4 storage adapter contract tests."""

import base64
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from syncengine import ComparisonMode, SyncConfig, SyncEngine, SyncMode, SyncPair
from syncengine.protocols import (
    FileEntriesManagerProtocol,
    StorageCapabilitiesProvider,
    StorageClientProtocol,
    StorageConflictError,
    StorageError,
    StorageNotFoundError,
    StorageRateLimitError,
    StorageTransientError,
)

from pydrime.api import DrimeClient
from pydrime.cli.adapters import _DrimeClientAdapter, _FileEntriesManagerAdapter
from pydrime.cli.vault_adapters import (
    _VaultClientAdapter,
    _VaultFileEntriesManagerAdapter,
)
from pydrime.exceptions import (
    DrimeAPIError,
    DrimeNetworkError,
    DrimeNotFoundError,
    DrimeRateLimitError,
)
from pydrime.file_entries_manager import FileEntriesManager
from pydrime.models import FileEntry
from pydrime.vault_crypto import VaultKey


def make_entry() -> FileEntry:
    entry = FileEntry(
        id=17,
        name="document.txt",
        file_name="document.txt",
        mime="text/plain",
        file_size=4,
        parent_id=None,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-02T00:00:00Z",
        client_last_modified=1767398400000,
        type="file",
        extension="txt",
        hash="opaque-download-address",
        url="",
    )
    entry.file_hash = "sha256-content-hash"
    return entry


def test_drime_adapter_satisfies_syncengine_04_protocols() -> None:
    client = MagicMock(spec=DrimeClient)
    adapter = _DrimeClientAdapter(client, workspace_id=43)
    manager = _FileEntriesManagerAdapter(MagicMock(spec=FileEntriesManager))

    assert isinstance(adapter, StorageClientProtocol)
    assert isinstance(adapter, StorageCapabilitiesProvider)
    assert isinstance(manager, FileEntriesManagerProtocol)
    assert adapter.capabilities.content_hash is False
    assert adapter.capabilities.content_hash_algorithm is None
    assert adapter.capabilities.modification_time is True
    assert adapter.capabilities.stable_entry_id is True
    assert adapter.capabilities.move is True


def test_drime_file_entry_separates_content_hash_and_download_id() -> None:
    client = MagicMock(spec=FileEntriesManager)
    client.get_all_recursive.return_value = [(make_entry(), "document.txt")]
    manager = _FileEntriesManagerAdapter(client)

    [(entry, path)] = manager.get_all_recursive(None, "")

    assert path == "document.txt"
    assert entry.hash == "sha256-content-hash"
    assert entry.download_id == "opaque-download-address"

    assert entry.updated_at == "2026-01-03T00:00:00+00:00"


def test_default_sync_runs_without_advertised_content_hash(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    client = MagicMock(spec=DrimeClient)
    adapter = _DrimeClientAdapter(client, workspace_id=43)
    manager = MagicMock(spec=FileEntriesManager)
    manager.get_all_recursive.return_value = []

    def entries_manager_factory(_client, storage_id: int) -> _FileEntriesManagerAdapter:
        assert storage_id == 43
        return _FileEntriesManagerAdapter(manager)

    output = MagicMock()
    output.quiet = True
    engine = SyncEngine(
        adapter,
        entries_manager_factory,
        output=output,
        config=SyncConfig(),
    )

    assert engine.config.comparison_mode is ComparisonMode.HASH_THEN_MTIME
    assert engine.storage_capabilities.content_hash is False
    assert engine.content_hash_algorithm is None
    result = engine.sync_pair(
        SyncPair(
            source=source,
            destination="",
            sync_mode=SyncMode.TWO_WAY,
            storage_id=43,
        ),
        dry_run=True,
        use_streaming=False,
    )

    assert result["errors"] == 0
    manager.get_all_recursive.assert_called_once_with(folder_id=None, path_prefix="")


def test_drime_download_accepts_download_id_keyword(tmp_path: Path) -> None:
    client = MagicMock(spec=DrimeClient)
    adapter = _DrimeClientAdapter(client)
    destination = tmp_path / "document.txt"

    adapter.download_file(download_id="opaque-address", output_path=destination)

    client.download_file.assert_called_once_with(
        hash_value="opaque-address",
        output_path=destination,
        progress_callback=None,
        workspace_id=0,
    )


def test_drime_create_folder_normalizes_result() -> None:
    client = MagicMock(spec=DrimeClient)
    client.create_folder.return_value = {"status": "created", "folder": {"id": 71}}
    adapter = _DrimeClientAdapter(client)

    result = adapter.create_folder("Archive", parent_id=9, storage_id=43)

    assert result == {"status": "created", "id": 71}
    client.create_folder.assert_called_once_with(
        name="Archive", parent_id=9, workspace_id=43
    )


def test_drime_path_resolution_uses_storage_id() -> None:
    client = MagicMock(spec=DrimeClient)
    client.resolve_path_to_id.return_value = 81
    adapter = _DrimeClientAdapter(client, workspace_id=43)

    assert adapter.resolve_path_to_id("Projects/Archive", storage_id=43) == 81
    client.resolve_path_to_id.assert_called_once_with(
        "Projects/Archive", workspace_id=43
    )


def test_drime_mutations_use_bound_workspace() -> None:
    client = MagicMock(spec=DrimeClient)
    adapter = _DrimeClientAdapter(client, workspace_id=43)

    adapter.move_file_entries([3], 8)
    adapter.update_file_entry(3, "renamed.txt")
    adapter.delete_file_entries([3], delete_forever=True)

    client.move_file_entries.assert_called_once_with([3], 8, workspace_id=43)
    client.update_file_entry.assert_called_once_with(
        3, name="renamed.txt", workspace_id=43
    )
    client.delete_file_entries.assert_called_once_with(
        [3], delete_forever=True, workspace_id=43
    )


@pytest.mark.parametrize(
    ("error", "storage_error"),
    [
        (DrimeNotFoundError("missing"), StorageNotFoundError),
        (DrimeRateLimitError("slow down", retry_after=2.5), StorageRateLimitError),
        (DrimeNetworkError("connection lost"), StorageTransientError),
        (DrimeAPIError("conflict", status_code=409), StorageConflictError),
        (DrimeAPIError("unavailable", status_code=503), StorageTransientError),
    ],
)
def test_drime_api_errors_are_translated(error, storage_error) -> None:
    client = MagicMock(spec=DrimeClient)
    client.resolve_path_to_id.side_effect = error
    adapter = _DrimeClientAdapter(client)

    with pytest.raises(storage_error) as raised:
        adapter.resolve_path_to_id("missing")

    if isinstance(raised.value, StorageRateLimitError):
        assert raised.value.retry_after == 2.5


def test_http_errors_preserve_status_and_retry_metadata() -> None:
    client = DrimeClient(api_key="test-key")
    request = httpx.Request("GET", "https://example.test/files")
    response = httpx.Response(
        429,
        headers={"Retry-After": "2.5"},
        text="rate limited",
        request=request,
    )
    http_error = httpx.HTTPStatusError(
        "rate limited", request=request, response=response
    )

    error, should_retry = client._handle_http_error(http_error, attempt=0)

    assert isinstance(error, DrimeRateLimitError)
    assert error.status_code == 429
    assert error.response_body == "rate limited"
    assert error.retry_after == 2.5
    assert should_retry is True


def test_drime_api_error_retains_http_metadata() -> None:
    error = DrimeAPIError(
        "service unavailable",
        status_code=503,
        response_body="upstream failure",
        retry_after=3.0,
    )

    assert error.status_code == 503
    assert error.response_body == "upstream failure"
    assert error.retry_after == 3.0


def make_vault_adapter(client: MagicMock) -> _VaultClientAdapter:
    return _VaultClientAdapter(
        client=client,
        vault_id=91,
        vault_key=VaultKey(key=b"k" * 32, salt=b"salt"),
        parent_id=None,
    )


def test_vault_adapter_satisfies_syncengine_04_protocols() -> None:
    client = MagicMock(spec=DrimeClient)
    adapter = make_vault_adapter(client)
    manager = _VaultFileEntriesManagerAdapter(
        client, 91, VaultKey(key=b"k" * 32, salt=b"salt"), None
    )

    assert isinstance(adapter, StorageClientProtocol)
    assert isinstance(adapter, StorageCapabilitiesProvider)
    assert isinstance(manager, FileEntriesManagerProtocol)
    assert adapter.capabilities.content_hash is False
    assert adapter.capabilities.modification_time is False
    assert adapter.capabilities.stable_entry_id is True
    assert adapter.capabilities.move is False


def test_vault_create_folder_returns_protocol_mapping() -> None:
    client = MagicMock(spec=DrimeClient)
    client.create_vault_folder.return_value = {
        "status": "created",
        "folder": {"id": 19},
    }
    adapter = make_vault_adapter(client)

    assert adapter.create_folder("Archive") == {"status": "created", "id": 19}
    client.create_vault_folder.assert_called_once_with(
        name="Archive", vault_id=91, parent_id=None
    )


def test_vault_download_accepts_download_id_keyword(tmp_path: Path) -> None:
    client = MagicMock(spec=DrimeClient)
    adapter = make_vault_adapter(client)
    destination = tmp_path / "plain.txt"
    ciphertext, iv = adapter._vault_key.encrypt(b"plain content")
    adapter._file_iv_cache["opaque-vault-id"] = base64.b64encode(iv).decode("ascii")

    def write_ciphertext(*, hash_value: str, output_path: Path) -> None:
        assert hash_value == "opaque-vault-id"
        output_path.write_bytes(ciphertext)

    client.download_vault_file.side_effect = write_ciphertext
    adapter.download_file(download_id="opaque-vault-id", output_path=destination)

    assert destination.read_bytes() == b"plain content"


def test_vault_update_and_delete_use_vault_endpoints() -> None:
    client = MagicMock(spec=DrimeClient)
    client._request.return_value = {"status": "success"}
    adapter = make_vault_adapter(client)

    adapter.update_file_entry(12, "renamed.txt")
    adapter.delete_file_entries([12], delete_forever=False)

    request = client._request.call_args
    assert request.args == ("POST", "/file-entries/12")
    assert request.kwargs["params"]["vaultId"] == 91
    client.delete_vault_file_entries.assert_called_once_with(
        entry_ids=[12], delete_forever=False
    )


def test_vault_move_is_rejected_when_capability_is_false() -> None:
    adapter = make_vault_adapter(MagicMock(spec=DrimeClient))

    with pytest.raises(StorageError, match="not supported"):
        adapter.move_file_entries([1], 2)


def test_vault_file_entry_keeps_opaque_identifier_out_of_content_hash() -> None:
    client = MagicMock(spec=DrimeClient)
    client.get_vault_file_entries.return_value = {
        "data": [
            {
                "id": 4,
                "type": "file",
                "name": "secret.txt",
                "hash": "opaque-vault-address",
                "size": 24,
            }
        ]
    }
    key = VaultKey(key=b"k" * 32, salt=b"salt")
    manager = _VaultFileEntriesManagerAdapter(client, 91, key, None)

    [(entry, path)] = manager.get_all_recursive(None, "")

    assert path == "secret.txt"
    assert entry.hash == ""
    assert entry.download_id == "opaque-vault-address"
