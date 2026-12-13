"""Adapter classes for syncengine compatibility."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, TypeVar

from syncengine.protocols import (
    StorageCapabilities,
    StorageConflictError,
    StorageError,
    StorageNotFoundError,
    StorageRateLimitError,
    StorageTransientError,
)

from ..config import config
from ..exceptions import (
    DrimeAPIError,
    DrimeNetworkError,
    DrimeNotFoundError,
    DrimeRateLimitError,
)
from ..file_entries_manager import FileEntriesManager
from ..models import FileEntry
from ..policy import Action
from ..utils import DEFAULT_CHUNK_SIZE, DEFAULT_MULTIPART_THRESHOLD

if TYPE_CHECKING:
    from ..api import DrimeClient


T = TypeVar("T")


def _translate_storage_error(error: DrimeAPIError) -> StorageError:
    """Translate a Drime API failure to the syncengine storage error contract."""
    status_code = getattr(error, "status_code", None)
    retry_after = getattr(error, "retry_after", None)
    cause: BaseException | None = error
    while cause is not None:
        response = getattr(cause, "response", None)
        if status_code is None:
            status_code = getattr(response, "status_code", None)
        if retry_after is None and response is not None:
            retry_after_header = getattr(response, "headers", {}).get("Retry-After")
            if retry_after_header:
                try:
                    retry_after = float(retry_after_header)
                except ValueError:
                    pass
        cause = cause.__cause__

    message = str(error)
    if isinstance(error, DrimeNotFoundError) or status_code == 404:
        return StorageNotFoundError(message)
    if status_code in (409, 412):
        return StorageConflictError(message)
    if isinstance(error, DrimeRateLimitError) or status_code == 429:
        return StorageRateLimitError(message, retry_after=retry_after)
    if (
        isinstance(error, DrimeNetworkError)
        or status_code == 408
        or (isinstance(status_code, int) and status_code >= 500)
    ):
        return StorageTransientError(message)
    return StorageError(message)


def _storage_api_call(call: Callable[[], T]) -> T:
    """Run a Drime API call and translate its errors for syncengine."""
    try:
        return call()
    except DrimeAPIError as error:
        raise _translate_storage_error(error) from error


class _SyncFileEntry:
    """Expose Drime entry metadata using syncengine's 0.4 file-entry contract."""

    def __init__(self, entry: FileEntry) -> None:
        self._entry = entry

    @property
    def id(self) -> int:
        return self._entry.id

    @property
    def type(self) -> str:
        return self._entry.type

    @property
    def file_size(self) -> int:
        return self._entry.file_size

    @property
    def hash(self) -> str:
        """Return declared Drime hash metadata; not advertised as verified."""
        return getattr(self._entry, "file_hash", None) or ""

    @property
    def name(self) -> str:
        return self._entry.name

    @property
    def updated_at(self) -> str | None:
        last_modified = self._entry.client_last_modified
        if last_modified is not None:
            return datetime.fromtimestamp(
                last_modified / 1000, tz=timezone.utc
            ).isoformat()
        return None

    @property
    def download_id(self) -> str | None:
        """Return Drime's opaque hash used by its download endpoint."""
        return self._entry.hash or None


class _FileEntriesManagerAdapter:
    """Adapt pydrime's manager to syncengine's FileEntriesManagerProtocol."""

    def __init__(self, manager: FileEntriesManager):
        self._manager = manager

    def find_folder_by_name(
        self, name: str, parent_id: int = 0
    ) -> _SyncFileEntry | None:
        """Find and adapt a folder, translating errors from Drime."""
        actual_parent_id = None if parent_id == 0 else parent_id
        entry = _storage_api_call(
            lambda: self._manager.find_folder_by_name(name, parent_id=actual_parent_id)
        )
        return _SyncFileEntry(entry) if entry is not None else None

    def get_all_recursive(
        self, folder_id: int | None, path_prefix: str
    ) -> list[tuple[_SyncFileEntry, str]]:
        """Return recursively listed entries adapted to syncengine metadata."""
        entries = _storage_api_call(
            lambda: self._manager.get_all_recursive(
                folder_id=folder_id, path_prefix=path_prefix
            )
        )
        return [(_SyncFileEntry(entry), path) for entry, path in entries]

    def iter_all_recursive(
        self, folder_id: int | None, path_prefix: str, batch_size: int
    ) -> Iterator[list[tuple[_SyncFileEntry, str]]]:
        """Iterate recursively listed entries in adapted batches."""
        try:
            for batch in self._manager.iter_all_recursive(
                folder_id=folder_id, path_prefix=path_prefix, batch_size=batch_size
            ):
                yield [(_SyncFileEntry(entry), path) for entry, path in batch]
        except DrimeAPIError as error:
            raise _translate_storage_error(error) from error


class _DrimeClientAdapter:
    """Adapt DrimeClient to syncengine's storage protocol.

    Protocol operations that need a workspace without a per-call ``storage_id``
    use the workspace bound when this adapter is created. ``__getattr__`` remains
    only for non-protocol convenience APIs used by existing CLI flows.
    """

    # FileEntry.file_hash may originate from client-supplied upload metadata.
    # Without provenance, PyDrime cannot advertise it to syncengine as a
    # guaranteed independently verified content hash.
    capabilities = StorageCapabilities(
        content_hash=False,
        content_hash_algorithm=None,
        modification_time=True,
        stable_entry_id=True,
        move=True,
    )

    def __init__(
        self,
        client: DrimeClient,
        workspace_id: int | None = None,
        # Sync uploads avoid provenance-ambiguous, client-declared file hashes.
        calculate_sha256: bool = False,
    ) -> None:
        self._client = client
        self._policy = config.execution_policy
        self._workspace_id = self._policy.resolve_workspace(workspace_id)
        self._calculate_sha256 = calculate_sha256

    def _require_action(self, action: Action) -> None:
        self._policy.require(action)

    def __getattr__(self, name: str) -> Any:
        """Forward non-protocol convenience methods to the wrapped client."""
        return getattr(self._client, name)

    def upload_file(
        self,
        file_path: Path,
        relative_path: str,
        storage_id: int = 0,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        use_multipart_threshold: int = DEFAULT_MULTIPART_THRESHOLD,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Upload a file to the workspace identified by ``storage_id``."""
        self._require_action(Action.WRITE)
        workspace_id = self._policy.resolve_workspace(storage_id)
        return _storage_api_call(
            lambda: self._client.upload_file(
                file_path=file_path,
                relative_path=relative_path,
                workspace_id=workspace_id,
                chunk_size=chunk_size,
                use_multipart_threshold=use_multipart_threshold,
                progress_callback=progress_callback,
                calculate_sha256=self._calculate_sha256,
            )
        )

    def download_file(
        self,
        download_id: str,
        output_path: Path,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Path:
        """Download a file using Drime's opaque hash identifier."""
        self._require_action(Action.READ)
        return _storage_api_call(
            lambda: self._client.download_file(
                hash_value=download_id,
                output_path=output_path,
                progress_callback=progress_callback,
                workspace_id=self._workspace_id,
            )
        )

    def delete_file_entries(
        self, entry_ids: list[int], delete_forever: bool = False
    ) -> Any:
        """Delete entries from the workspace bound to this adapter."""
        self._require_action(Action.DELETE)
        return _storage_api_call(
            lambda: self._client.delete_file_entries(
                entry_ids,
                delete_forever=delete_forever,
                workspace_id=self._workspace_id,
            )
        )

    def create_folder(
        self,
        name: str,
        parent_id: int | None = None,
        storage_id: int = 0,
    ) -> dict[str, Any]:
        """Create a folder and normalize the result for syncengine 0.4."""
        self._require_action(Action.MKDIR)
        workspace_id = self._policy.resolve_workspace(storage_id)
        result = _storage_api_call(
            lambda: self._client.create_folder(
                name=name,
                parent_id=parent_id,
                workspace_id=workspace_id,
            )
        )
        folder = result.get("folder", result)
        return {"status": result.get("status", "success"), "id": folder["id"]}

    def resolve_path_to_id(self, path: str, storage_id: int = 0) -> int | None:
        """Resolve a path in the workspace specified by ``storage_id``."""
        self._require_action(Action.READ)
        workspace_id = self._policy.resolve_workspace(storage_id)
        return _storage_api_call(
            lambda: self._client.resolve_path_to_id(path, workspace_id=workspace_id)
        )

    def move_file_entries(self, entry_ids: list[int], destination_id: int) -> Any:
        """Move entries within the workspace bound to this adapter."""
        self._require_action(Action.MOVE)
        return _storage_api_call(
            lambda: self._client.move_file_entries(
                entry_ids,
                destination_id,
                workspace_id=self._workspace_id,
            )
        )

    def update_file_entry(self, entry_id: int, name: str) -> Any:
        """Rename an entry in the workspace bound to this adapter."""
        self._require_action(Action.RENAME)
        return _storage_api_call(
            lambda: self._client.update_file_entry(
                entry_id,
                name=name,
                workspace_id=self._workspace_id,
            )
        )


def create_entries_manager_factory() -> (
    Callable[[DrimeClient, int], _FileEntriesManagerAdapter]
):
    """Create a workspace-aware factory for adapted file-entry managers."""

    def factory(client: DrimeClient, storage_id: int) -> _FileEntriesManagerAdapter:
        manager = FileEntriesManager(client, workspace_id=storage_id)
        return _FileEntriesManagerAdapter(manager)

    return factory
