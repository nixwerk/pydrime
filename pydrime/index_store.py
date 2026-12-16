"""Transactional SQLite inventory for offline Drime discovery."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA_VERSION = 1
_ROOT_NAMESPACE = "root"


def _default_path() -> Path:
    cache_home = os.environ.get("XDG_CACHE_HOME")
    base = Path(cache_home) if cache_home else Path.home() / ".cache"
    return base / "pydrime" / "index.sqlite3"


class IndexStoreError(RuntimeError):
    """The inventory database is corrupt, unsupported, or inconsistent."""


@dataclass(frozen=True)
class InventoryEntry:
    """Metadata observed for one exact Drime entry.

    Parameters
    ----------
    entry_id : int
        Stable Drime file-entry identifier.
    parent_id : int or None
        Parent folder identifier, or None for the selected root.
    name : str
        Entry name.
    path : str
        Path relative to the selected root.
    kind : str
        Provider entry type, such as ``file`` or ``folder``.
    size : int or None
        Remote file size when available.
    opaque_download_id : str or None
        Drime's opaque identifier used by its download endpoint.
    remote_file_hash : str or None
        Provider-declared hash metadata, not trusted verification evidence.
    remote_updated_at : str or None
        Provider modification timestamp when available.
    last_seen_scan_id : int or None
        Complete inventory generation that last observed this entry.
    """

    entry_id: int
    parent_id: int | None
    name: str
    path: str
    kind: str
    size: int | None = None
    opaque_download_id: str | None = None
    remote_file_hash: str | None = None
    remote_updated_at: str | None = None
    last_seen_scan_id: int | None = None


@dataclass(frozen=True)
class InventoryScan:
    """One scan generation and its namespace.

    Parameters
    ----------
    id : int
        Monotonically increasing scan identifier.
    account_id : str
        Authenticated account identifier.
    workspace_id : int
        Workspace included in the namespace.
    root_folder_id : int or None
        Selected remote root folder.
    started_at : str
        UTC scan start time.
    completed_at : str or None
        UTC completion time for a complete scan.
    complete : bool
        Whether the full remote traversal completed successfully.
    aborted : bool
        Whether the scan was explicitly aborted.
    """

    id: int
    account_id: str
    workspace_id: int
    root_folder_id: int | None
    started_at: str
    completed_at: str | None
    complete: bool
    aborted: bool


class IndexStore:
    """Persist remote inventory snapshots in a private, namespaced SQLite store.

    A scan writes observations to a generation-specific staging table. The current
    inventory changes only when that generation is explicitly completed, so an
    interrupted traversal cannot imply that unseen remote entries were deleted.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        """Open or create the index at ``path`` or its private default location.

        Parameters
        ----------
        path : str or Path or None, optional
            Database path. The default uses ``$XDG_CACHE_HOME`` or ``~/.cache``.

        Raises
        ------
        IndexStoreError
            If the database is corrupt or uses an unsupported schema.
        OSError
            If the database path cannot be created or secured.
        """
        self._private_default_path = path is None
        self.path = Path(path) if path is not None else _default_path()
        self._prepare_database()

    def begin_scan(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
    ) -> int:
        """Start a scan generation and return its identifier.

        Parameters
        ----------
        account_id : str
            Stable identifier from the authenticated user response.
        workspace_id : int
            Workspace being scanned.
        root_folder_id : int or None
            Selected remote root folder.

        Returns
        -------
        int
            New scan identifier.

        Raises
        ------
        ValueError
            If the namespace is invalid.
        IndexStoreError
            If another scan is active for this exact namespace.
        """
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        started_at = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                """
                SELECT id FROM scans
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                    AND complete=0 AND aborted=0
                """,
                (account, workspace, root),
            ).fetchone()
            if active is not None:
                raise IndexStoreError(
                    "An inventory scan is already active for this namespace."
                )
            cursor = connection.execute(
                """
                INSERT INTO scans (
                    account_id, workspace_id, root_folder_id, started_at
                ) VALUES (?, ?, ?, ?)
                """,
                (account, workspace, root, started_at),
            )
            return int(cursor.lastrowid)

    def add_entries(
        self,
        scan_id: int,
        entries: Iterable[InventoryEntry],
    ) -> int:
        """Stage a batch of entries for an active scan.

        Parameters
        ----------
        scan_id : int
            Active scan identifier returned by :meth:`begin_scan`.
        entries : iterable of InventoryEntry
            Remote entries observed by a complete traversal page.

        Returns
        -------
        int
            Number of entry records staged.

        Raises
        ------
        ValueError
            If a scan ID or entry field is invalid.
        IndexStoreError
            If the scan is not active or the database operation fails.
        """
        _validate_scan_id(scan_id)
        batch = tuple(entries)
        for entry in batch:
            _validate_entry(entry)

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            scan = connection.execute(
                "SELECT complete, aborted FROM scans WHERE id=?", (scan_id,)
            ).fetchone()
            if scan is None or scan["complete"] or scan["aborted"]:
                raise IndexStoreError("Inventory entries require an active scan.")
            connection.executemany(
                """
                INSERT INTO scan_entries (
                    scan_id, entry_id, parent_id, name, path, kind, size,
                    opaque_download_id, remote_file_hash, remote_updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(scan_id, entry_id) DO UPDATE SET
                    parent_id=excluded.parent_id,
                    name=excluded.name,
                    path=excluded.path,
                    kind=excluded.kind,
                    size=excluded.size,
                    opaque_download_id=excluded.opaque_download_id,
                    remote_file_hash=excluded.remote_file_hash,
                    remote_updated_at=excluded.remote_updated_at
                """,
                [
                    (
                        scan_id,
                        str(entry.entry_id),
                        _optional_id(entry.parent_id),
                        entry.name,
                        entry.path,
                        entry.kind,
                        entry.size,
                        entry.opaque_download_id,
                        entry.remote_file_hash,
                        entry.remote_updated_at,
                    )
                    for entry in batch
                ],
            )
        return len(batch)

    def complete_scan(self, scan_id: int) -> InventoryScan:
        """Atomically publish a fully traversed scan as the current inventory.

        Rows absent from this completed generation are removed only inside the same
        transaction that publishes its entries and marks its scan complete.

        Parameters
        ----------
        scan_id : int
            Active scan identifier.

        Returns
        -------
        InventoryScan
            Completed scan record.

        Raises
        ------
        ValueError
            If ``scan_id`` is invalid.
        IndexStoreError
            If the scan is not active or the database operation fails.
        """
        _validate_scan_id(scan_id)
        completed_at = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            scan = connection.execute(
                "SELECT * FROM scans WHERE id=?", (scan_id,)
            ).fetchone()
            if scan is None or scan["complete"] or scan["aborted"]:
                raise IndexStoreError("Only an active inventory scan can complete.")

            connection.execute(
                """
                INSERT INTO entries (
                    account_id, workspace_id, root_folder_id, entry_id,
                    parent_id, name, path, kind, size, opaque_download_id,
                    remote_file_hash, remote_updated_at, last_seen_scan_id
                )
                SELECT
                    scans.account_id, scans.workspace_id, scans.root_folder_id,
                    scan_entries.entry_id, scan_entries.parent_id, scan_entries.name,
                    scan_entries.path, scan_entries.kind, scan_entries.size,
                    scan_entries.opaque_download_id, scan_entries.remote_file_hash,
                    scan_entries.remote_updated_at, scan_entries.scan_id
                FROM scan_entries
                JOIN scans ON scans.id=scan_entries.scan_id
                WHERE scan_entries.scan_id=?
                ON CONFLICT(account_id, workspace_id, root_folder_id, entry_id)
                DO UPDATE SET
                    parent_id=excluded.parent_id,
                    name=excluded.name,
                    path=excluded.path,
                    kind=excluded.kind,
                    size=excluded.size,
                    opaque_download_id=excluded.opaque_download_id,
                    remote_file_hash=excluded.remote_file_hash,
                    remote_updated_at=excluded.remote_updated_at,
                    last_seen_scan_id=excluded.last_seen_scan_id
                """,
                (scan_id,),
            )
            connection.execute(
                """
                DELETE FROM entries
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                    AND last_seen_scan_id != ?
                """,
                (
                    scan["account_id"],
                    scan["workspace_id"],
                    scan["root_folder_id"],
                    scan_id,
                ),
            )
            connection.execute(
                "UPDATE scans SET complete=1, completed_at=? WHERE id=?",
                (completed_at, scan_id),
            )
            completed_scan = connection.execute(
                "SELECT * FROM scans WHERE id=?", (scan_id,)
            ).fetchone()
        return _scan_from_row(completed_scan)

    def abort_scan(self, scan_id: int) -> None:
        """Abort an active scan without changing the published inventory.

        Parameters
        ----------
        scan_id : int
            Active scan identifier.

        Raises
        ------
        ValueError
            If ``scan_id`` is invalid.
        IndexStoreError
            If the scan is not active.
        """
        _validate_scan_id(scan_id)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE scans SET aborted=1
                WHERE id=? AND complete=0 AND aborted=0
                """,
                (scan_id,),
            )
            if cursor.rowcount != 1:
                raise IndexStoreError("Only an active inventory scan can be aborted.")
            connection.execute("DELETE FROM scan_entries WHERE scan_id=?", (scan_id,))

    @contextmanager
    def scan(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
    ) -> Iterator[int]:
        """Yield a scan ID, completing it on success and aborting on failure.

        Parameters
        ----------
        account_id : str
            Stable identifier from the authenticated user response.
        workspace_id : int
            Workspace being scanned.
        root_folder_id : int or None
            Selected remote root folder.

        Yields
        ------
        int
            Active scan identifier for calls to :meth:`add_entries`.
        """
        scan_id = self.begin_scan(account_id, workspace_id, root_folder_id)
        try:
            yield scan_id
        except BaseException:
            self.abort_scan(scan_id)
            raise
        else:
            self.complete_scan(scan_id)

    def get_entries(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
    ) -> list[InventoryEntry]:
        """Return the published entries for one exact namespace.

        Parameters
        ----------
        account_id : str
            Stable authenticated account identifier.
        workspace_id : int
            Workspace identifier.
        root_folder_id : int or None
            Selected root folder.

        Returns
        -------
        list of InventoryEntry
            Entries sorted by path and stable entry ID.
        """
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM entries
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                ORDER BY path, entry_id
                """,
                (account, workspace, root),
            ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def search_entries(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
        pattern: str,
        *,
        limit: int = 100,
    ) -> list[InventoryEntry]:
        """Search cached entry names and relative paths using SQLite GLOB syntax.

        Parameters
        ----------
        account_id : str
            Stable authenticated account identifier.
        workspace_id : int
            Workspace identifier.
        root_folder_id : int or None
            Selected root folder.
        pattern : str
            Case-sensitive SQLite GLOB pattern matched against name or path.
        limit : int, default=100
            Maximum number of matches, from 1 through 1000.

        Returns
        -------
        list of InventoryEntry
            Matching entries sorted by path and stable entry ID.

        Raises
        ------
        ValueError
            If the namespace, pattern, or limit is invalid.
        IndexStoreError
            If the database cannot be read.
        """
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        if not isinstance(pattern, str) or not pattern.strip():
            raise ValueError("pattern must be a non-empty string")
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer from 1 through 1000")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM entries
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                    AND (name GLOB ? OR path GLOB ?)
                ORDER BY path, entry_id LIMIT ?
                """,
                (account, workspace, root, pattern, pattern, limit),
            ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def get_scan_entries(self, scan_id: int) -> list[InventoryEntry]:
        """Return the immutable observations from a completed scan generation.

        Parameters
        ----------
        scan_id : int
            Completed scan identifier.

        Returns
        -------
        list of InventoryEntry
            Entries sorted by path and stable entry ID.

        Raises
        ------
        ValueError
            If ``scan_id`` is invalid.
        IndexStoreError
            If the scan is missing or incomplete.
        """
        _validate_scan_id(scan_id)
        with self._connect() as connection:
            scan = connection.execute(
                "SELECT complete FROM scans WHERE id=?", (scan_id,)
            ).fetchone()
            if scan is None or not scan["complete"]:
                raise IndexStoreError("Only completed scan generations are readable.")
            rows = connection.execute(
                """
                SELECT * FROM scan_entries WHERE scan_id=?
                ORDER BY path, entry_id
                """,
                (scan_id,),
            ).fetchall()
        return [_entry_from_row(row, scan_id=scan_id) for row in rows]

    def get_scan(self, scan_id: int) -> InventoryScan | None:
        """Return a scan record by ID, including incomplete or aborted scans.

        Parameters
        ----------
        scan_id : int
            Scan identifier.

        Returns
        -------
        InventoryScan or None
            The scan record, or None if it does not exist.

        Raises
        ------
        ValueError
            If ``scan_id`` is invalid.
        """
        _validate_scan_id(scan_id)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM scans WHERE id=?", (scan_id,)
            ).fetchone()
        return _scan_from_row(row) if row is not None else None

    def get_latest_complete_scan(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
    ) -> InventoryScan | None:
        """Return the newest complete generation for one namespace."""
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM scans
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                    AND complete=1
                ORDER BY id DESC LIMIT 1
                """,
                (account, workspace, root),
            ).fetchone()
        return _scan_from_row(row) if row is not None else None

    def get_previous_complete_scan(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
    ) -> InventoryScan | None:
        """Return the complete generation immediately before the latest one.

        Parameters
        ----------
        account_id : str
            Stable authenticated account identifier.
        workspace_id : int
            Workspace identifier.
        root_folder_id : int or None
            Selected root folder.

        Returns
        -------
        InventoryScan or None
            Previous complete generation, if at least two exist.
        """
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM scans
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                    AND complete=1
                ORDER BY id DESC LIMIT 1 OFFSET 1
                """,
                (account, workspace, root),
            ).fetchone()
        return _scan_from_row(row) if row is not None else None

    def list_account_ids(
        self, workspace_id: int, root_folder_id: int | None
    ) -> list[str]:
        """List account namespaces known for one workspace and selected root.

        Parameters
        ----------
        workspace_id : int
            Workspace identifier.
        root_folder_id : int or None
            Selected root folder.

        Returns
        -------
        list of str
            Stable account identifiers, sorted deterministically.
        """
        _, workspace, root = _validate_namespace(
            "namespace-query", workspace_id, root_folder_id
        )
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT DISTINCT account_id FROM scans
                WHERE workspace_id=? AND root_folder_id=?
                ORDER BY account_id
                """,
                (workspace, root),
            ).fetchall()
        return [row["account_id"] for row in rows]

    def list_scans(
        self,
        account_id: str,
        workspace_id: int,
        root_folder_id: int | None,
        *,
        limit: int = 20,
    ) -> list[InventoryScan]:
        """Return recent scan generations for one exact namespace.

        Parameters
        ----------
        account_id : str
            Stable authenticated account identifier.
        workspace_id : int
            Workspace identifier.
        root_folder_id : int or None
            Selected root folder.
        limit : int, default=20
            Maximum number of scan records to return.

        Returns
        -------
        list of InventoryScan
            Newest scans first, including aborted and incomplete generations.

        Raises
        ------
        ValueError
            If the namespace or ``limit`` is invalid.
        """
        account, workspace, root = _validate_namespace(
            account_id, workspace_id, root_folder_id
        )
        if type(limit) is not int or limit <= 0:
            raise ValueError("limit must be a positive integer")
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM scans
                WHERE account_id=? AND workspace_id=? AND root_folder_id=?
                ORDER BY id DESC LIMIT ?
                """,
                (account, workspace, root, limit),
            ).fetchall()
        return [_scan_from_row(row) for row in rows]

    def _prepare_database(self) -> None:
        parent_existed = self.path.parent.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self._private_default_path or not parent_existed:
            os.chmod(self.path.parent, 0o700)
        try:
            descriptor = os.open(
                self.path,
                os.O_CREAT | os.O_EXCL | os.O_RDWR,
                0o600,
            )
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        os.chmod(self.path, 0o600)

        try:
            connection = sqlite3.connect(self.path)
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                quick_check = connection.execute("PRAGMA quick_check").fetchone()
                if quick_check is None or quick_check[0] != "ok":
                    raise IndexStoreError("Index database is corrupt or unreadable.")
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                tables = _table_names(connection)
                if version == 0:
                    if tables not in (set(), {"meta"}):
                        raise IndexStoreError(
                            "Index database has an unsupported legacy schema."
                        )
                    if tables == {"meta"} and _table_columns(connection, "meta") != {
                        "key",
                        "value",
                    }:
                        raise IndexStoreError(
                            "Index database has an unsupported legacy schema."
                        )
                    self._create_schema(connection)
                elif version != _SCHEMA_VERSION:
                    raise IndexStoreError(
                        f"Index database schema version {version} is unsupported."
                    )
                else:
                    self._validate_schema(connection, tables)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            finally:
                connection.close()
        except IndexStoreError:
            raise
        except sqlite3.DatabaseError as error:
            raise IndexStoreError("Index database is corrupt or unreadable.") from error

    @staticmethod
    def _create_schema(connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                root_folder_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                complete INTEGER NOT NULL DEFAULT 0 CHECK (complete IN (0, 1)),
                aborted INTEGER NOT NULL DEFAULT 0 CHECK (aborted IN (0, 1)),
                CHECK (NOT (complete=1 AND aborted=1))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_scan_per_namespace
                ON scans(account_id, workspace_id, root_folder_id)
                WHERE complete=0 AND aborted=0;
            CREATE INDEX IF NOT EXISTS scans_by_namespace
                ON scans(account_id, workspace_id, root_folder_id, id);
            CREATE TABLE IF NOT EXISTS entries (
                account_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                root_folder_id TEXT NOT NULL,
                entry_id TEXT NOT NULL,
                parent_id TEXT,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                kind TEXT NOT NULL,
                size INTEGER,
                opaque_download_id TEXT,
                remote_file_hash TEXT,
                remote_updated_at TEXT,
                last_seen_scan_id INTEGER NOT NULL REFERENCES scans(id),
                PRIMARY KEY (account_id, workspace_id, root_folder_id, entry_id)
            );
            CREATE INDEX IF NOT EXISTS entries_by_path
                ON entries(account_id, workspace_id, root_folder_id, path);
            CREATE TABLE IF NOT EXISTS scan_entries (
                scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
                entry_id TEXT NOT NULL,
                parent_id TEXT,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                kind TEXT NOT NULL,
                size INTEGER,
                opaque_download_id TEXT,
                remote_file_hash TEXT,
                remote_updated_at TEXT,
                PRIMARY KEY (scan_id, entry_id)
            );
            CREATE INDEX IF NOT EXISTS scan_entries_by_path
                ON scan_entries(scan_id, path);
            PRAGMA user_version=1;
            COMMIT;
            """
        )

    @staticmethod
    def _validate_schema(
        connection: sqlite3.Connection,
        tables: set[str],
    ) -> None:
        expected = {"meta", "scans", "entries", "scan_entries"}
        if not expected.issubset(tables):
            raise IndexStoreError("Index database schema is incomplete.")
        required_columns = {
            "meta": {"key", "value"},
            "scans": {
                "id",
                "account_id",
                "workspace_id",
                "root_folder_id",
                "started_at",
                "completed_at",
                "complete",
                "aborted",
            },
            "entries": {
                "account_id",
                "workspace_id",
                "root_folder_id",
                "entry_id",
                "parent_id",
                "name",
                "path",
                "kind",
                "size",
                "opaque_download_id",
                "remote_file_hash",
                "remote_updated_at",
                "last_seen_scan_id",
            },
            "scan_entries": {
                "scan_id",
                "entry_id",
                "parent_id",
                "name",
                "path",
                "kind",
                "size",
                "opaque_download_id",
                "remote_file_hash",
                "remote_updated_at",
            },
        }
        for table_name, columns in required_columns.items():
            if not columns.issubset(_table_columns(connection, table_name)):
                raise IndexStoreError("Index database schema is incomplete.")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(self.path, timeout=10.0)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
            connection.commit()
        except sqlite3.DatabaseError as error:
            if connection is not None:
                connection.rollback()
            raise IndexStoreError(
                "Index database operation failed or is corrupt."
            ) from error
        except BaseException:
            if connection is not None:
                connection.rollback()
            raise
        finally:
            if connection is not None:
                connection.close()


def _validate_namespace(
    account_id: str,
    workspace_id: int,
    root_folder_id: int | None,
) -> tuple[str, str, str]:
    if not isinstance(account_id, str) or not account_id.strip():
        raise ValueError("account_id must be a non-empty authenticated identifier")
    if type(workspace_id) is not int or workspace_id < 0:
        raise ValueError("workspace_id must be a non-negative integer")
    if root_folder_id is not None and (
        type(root_folder_id) is not int or root_folder_id < 0
    ):
        raise ValueError("root_folder_id must be a non-negative integer or None")
    root = _ROOT_NAMESPACE if root_folder_id is None else str(root_folder_id)
    return account_id.strip(), str(workspace_id), root


def _validate_scan_id(scan_id: int) -> None:
    if type(scan_id) is not int or scan_id <= 0:
        raise ValueError("scan_id must be a positive integer")


def _validate_entry(entry: InventoryEntry) -> None:
    if not isinstance(entry, InventoryEntry):
        raise TypeError("entries must contain InventoryEntry records")
    if type(entry.entry_id) is not int or entry.entry_id <= 0:
        raise ValueError("entry_id must be a positive integer")
    if entry.parent_id is not None and (
        type(entry.parent_id) is not int or entry.parent_id <= 0
    ):
        raise ValueError("parent_id must be a positive integer or None")
    for field_name in ("name", "path", "kind"):
        value = getattr(entry, field_name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must be a non-empty string")
    if entry.size is not None and (type(entry.size) is not int or entry.size < 0):
        raise ValueError("size must be a non-negative integer or None")
    for field_name in (
        "opaque_download_id",
        "remote_file_hash",
        "remote_updated_at",
    ):
        value = getattr(entry, field_name)
        if value is not None and not isinstance(value, str):
            raise TypeError(f"{field_name} must be a string or None")


def _optional_id(value: int | None) -> str | None:
    return None if value is None else str(value)


def _utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _table_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table_name})")}


def _scan_from_row(row: sqlite3.Row) -> InventoryScan:
    root_folder_id = (
        None if row["root_folder_id"] == _ROOT_NAMESPACE else int(row["root_folder_id"])
    )
    return InventoryScan(
        id=row["id"],
        account_id=row["account_id"],
        workspace_id=int(row["workspace_id"]),
        root_folder_id=root_folder_id,
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        complete=bool(row["complete"]),
        aborted=bool(row["aborted"]),
    )


def _entry_from_row(row: sqlite3.Row, *, scan_id: int | None = None) -> InventoryEntry:
    return InventoryEntry(
        entry_id=int(row["entry_id"]),
        parent_id=int(row["parent_id"]) if row["parent_id"] is not None else None,
        name=row["name"],
        path=row["path"],
        kind=row["kind"],
        size=row["size"],
        opaque_download_id=row["opaque_download_id"],
        remote_file_hash=row["remote_file_hash"],
        remote_updated_at=row["remote_updated_at"],
        last_seen_scan_id=(
            scan_id if scan_id is not None else row["last_seen_scan_id"]
        ),
    )
