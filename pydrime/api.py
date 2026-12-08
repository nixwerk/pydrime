"""API client for Drime Cloud."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import ssl
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

import httpx

from .config import config
from .exceptions import (
    DrimeAPIError,
    DrimeAuthenticationError,
    DrimeConfigError,
    DrimeDownloadError,
    DrimeFileNotFoundError,
    DrimeInvalidResponseError,
    DrimeNetworkError,
    DrimeNotFoundError,
    DrimePermissionError,
    DrimeRateLimitError,
    DrimeSSLError,
    DrimeUploadError,
)
from .logging import log_api_request
from .sharing import Permission as Permission
from .sharing import SharingMixin
from .utils import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MULTIPART_THRESHOLD,
    MULTIPART_PART_SIGN_BATCH_SIZE,
    _should_use_multipart,
)

if TYPE_CHECKING:
    from .file_entries_manager import FileEntriesManager
    from .models import FileEntry


class _ProgressFileWrapper:
    """Wrapper around a file object to track upload progress.

    This wrapper reports progress as the file is read during upload.
    Note: httpx may read the file multiple times (once to calculate content-length,
    then again during actual upload), so we track progress based on position.
    """

    def __init__(
        self,
        file_obj: Any,
        total_size: int,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> None:
        self.file_obj = file_obj
        self.total_size = total_size
        self.progress_callback = progress_callback
        self.bytes_read = 0
        self._last_reported_position = 0

    def read(self, size: int = -1) -> bytes:
        """Read from file and report progress."""
        data = self.file_obj.read(size)
        self.bytes_read += len(data)

        # Report progress based on current file position to handle re-reads
        if self.progress_callback and data:
            current_pos = self.file_obj.tell()
            # Only report if we've made progress forward
            if current_pos > self._last_reported_position:
                self._last_reported_position = current_pos
                self.progress_callback(current_pos, self.total_size)

        return data  # type: ignore[no-any-return]

    def seek(self, offset: int, whence: int = 0) -> int:
        """Seek to a position in the file."""
        result = self.file_obj.seek(offset, whence)
        # Reset tracking when seeking back to start
        if offset == 0 and whence == 0:
            self._last_reported_position = 0
        return result  # type: ignore[no-any-return]

    def tell(self) -> int:
        """Return current file position."""
        return self.file_obj.tell()  # type: ignore[no-any-return]

    def __getattr__(self, name: str) -> Any:
        """Forward all other attributes to the wrapped file object."""
        return getattr(self.file_obj, name)

    from .models import FileEntry


logger = logging.getLogger(__name__)

FileEntryType = Literal["folder", "image", "text", "audio", "video", "pdf"]

# Default timeouts for different operations
DEFAULT_API_TIMEOUT = 30.0  # General API requests
DEFAULT_S3_TIMEOUT = 120.0  # S3 uploads (increased from 60s)
DEFAULT_DOWNLOAD_TIMEOUT = 120.0  # Downloads

# S3 retry configuration
DEFAULT_S3_MAX_RETRIES = 3
DEFAULT_S3_RETRY_DELAY = 2.0  # Initial delay in seconds
MULTIPART_STATE_DIR = Path.home() / ".config" / "pydrime" / "multipart"


def _is_ssl_error(exception: Exception) -> bool:
    """Check if an exception is SSL-related.

    Args:
        exception: The exception to check

    Returns:
        True if the exception is SSL-related
    """
    # Check for Python ssl module errors
    if isinstance(exception, ssl.SSLError):
        return True

    # Check for httpx wrapped SSL errors
    if isinstance(exception, httpx.RequestError):
        cause = exception.__cause__
        if cause is not None and isinstance(cause, ssl.SSLError):
            return True

    # Check error message for common SSL error patterns
    error_str = str(exception).upper()
    ssl_patterns = [
        "SSL",
        "TLS",
        "CERTIFICATE",
        "UNEXPECTED_EOF",
        "EOF OCCURRED",
        "SSLV3_ALERT",
        "TLSV1_ALERT",
        "HANDSHAKE",
    ]
    return any(pattern in error_str for pattern in ssl_patterns)


def _get_ssl_error_hint(exception: Exception) -> str:
    """Get a helpful hint message for SSL errors.

    Args:
        exception: The SSL-related exception

    Returns:
        A hint message to help diagnose the issue
    """
    error_str = str(exception).upper()

    if "UNEXPECTED_EOF" in error_str or "EOF OCCURRED" in error_str:
        return (
            "The server closed the connection unexpectedly. "
            "This can happen due to: network instability, server-side rate limiting, "
            "VPN/firewall interference, or proxy issues. "
            "Try: reducing parallel workers (--workers 1), checking your network, "
            "or disabling VPN temporarily."
        )
    elif "CERTIFICATE" in error_str:
        return (
            "SSL certificate verification failed. "
            "This may indicate a network security issue or proxy interference."
        )
    elif "HANDSHAKE" in error_str:
        return (
            "SSL handshake failed. This may be caused by TLS version mismatch, "
            "firewall blocking, or network issues."
        )
    else:
        return (
            "An SSL/TLS error occurred. This is often caused by network instability "
            "or intermediary (proxy/firewall) interference."
        )


def _create_network_error(exception: Exception, context: str = "") -> DrimeNetworkError:
    """Create an appropriate network error with helpful messaging.

    Args:
        exception: The original exception
        context: Optional context about what operation was being performed

    Returns:
        DrimeSSLError for SSL issues, DrimeNetworkError otherwise
    """
    context_prefix = f"{context}: " if context else ""

    if _is_ssl_error(exception):
        hint = _get_ssl_error_hint(exception)
        message = f"{context_prefix}SSL error: {exception}\n\nHint: {hint}"
        return DrimeSSLError(message)
    else:
        return DrimeNetworkError(f"{context_prefix}Network error: {exception}")


def _normalize_multipart_etag(etag: str | None, part_number: int) -> str:
    """Normalize an S3 ETag for the multipart completion API."""
    if not isinstance(etag, str) or not etag.strip() or etag.strip() == '""':
        raise DrimeUploadError(f"S3 multipart part {part_number} returned no ETag")

    etag = etag.strip()
    if etag.startswith('"') and etag.endswith('"') and '"' not in etag[1:-1]:
        return etag
    if '"' in etag:
        raise DrimeUploadError(
            f"S3 multipart part {part_number} returned malformed ETag: {etag!r}"
        )
    return f'"{etag}"'


def _multipart_state_path(identity: dict[str, Any]) -> Path:
    """Return the persistent state path for a multipart upload identity."""
    identity_json = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    identity_hash = hashlib.sha256(identity_json.encode("utf-8")).hexdigest()
    return MULTIPART_STATE_DIR / f"{identity_hash}.json"


def _load_multipart_state(
    state_path: Path, identity: dict[str, Any]
) -> dict[str, Any] | None:
    """Read and validate a persisted multipart session, if one exists."""
    try:
        state_contents = state_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise DrimeUploadError(f"Could not read multipart state: {error}") from error

    try:
        state = json.loads(state_contents)
    except ValueError as error:
        raise DrimeUploadError(f"Could not read multipart state: {error}") from error

    if not isinstance(state, dict) or state.get("identity") != identity:
        raise DrimeUploadError("Saved multipart state does not match this upload")
    if (
        state.get("phase") not in {"uploading", "completed"}
        or not isinstance(state.get("key"), str)
        or not state["key"]
        or not isinstance(state.get("uploadId"), str)
        or not state["uploadId"]
    ):
        raise DrimeUploadError("Saved multipart state is incomplete")
    return state


def _save_multipart_state(state_path: Path, state: dict[str, Any]) -> None:
    """Atomically persist multipart session identity and remote identifiers."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=state_path.parent,
            delete=False,
        ) as state_file:
            temporary_path = Path(state_file.name)
            json.dump(state, state_file, sort_keys=True)
        temporary_path.chmod(0o600)
        temporary_path.replace(state_path)
        state_path.chmod(0o600)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _normalize_uploaded_parts(
    parts: object, *, num_parts: int, chunk_size: int, file_size: int
) -> dict[int, dict[str, Any]]:
    """Validate server-reported parts and normalize their completion ETags."""
    if not isinstance(parts, list):
        raise DrimeUploadError(
            "Invalid multipart get-uploaded-parts response: expected a list"
        )

    normalized: dict[int, dict[str, Any]] = {}
    for part in parts:
        if not isinstance(part, dict):
            raise DrimeUploadError(
                "Invalid multipart get-uploaded-parts response: part must be an object"
            )
        part_number = part.get("PartNumber")
        if (
            not isinstance(part_number, int)
            or isinstance(part_number, bool)
            or not 1 <= part_number <= num_parts
        ):
            raise DrimeUploadError(
                "Invalid multipart get-uploaded-parts response: invalid part number"
            )
        if part_number in normalized:
            raise DrimeUploadError(
                "Invalid multipart get-uploaded-parts response: duplicate part number"
            )

        expected_size = min(chunk_size, file_size - (part_number - 1) * chunk_size)
        if type(part.get("Size")) is not int or part["Size"] != expected_size:
            raise DrimeUploadError(
                f"Invalid multipart part {part_number}: size does not match local file"
            )
        etag = _normalize_multipart_etag(part.get("ETag"), part_number)
        normalized[part_number] = {"PartNumber": part_number, "ETag": etag}
    return normalized


def _normalize_duplicate_names(value: object) -> list[str]:
    """Normalize duplicate names returned by upload validation."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise DrimeAPIError(
            "Invalid uploads/validate response: 'duplicates' must be a list"
        )

    names: list[str] = []
    for item in value:
        if isinstance(item, str) and item:
            names.append(item)
            continue
        if isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str) and name:
                names.append(name)
                continue
        raise DrimeAPIError(f"Invalid uploads/validate duplicate item: {item!r}")
    return names


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _validate_sha256(digest: str) -> None:
    """Validate a hexadecimal SHA-256 digest."""
    if not _SHA256_RE.fullmatch(digest):
        raise ValueError(
            "SHA-256 digest must contain exactly 64 hexadecimal characters"
        )


class DrimeClient(SharingMixin):
    """Client for interacting with Drime Cloud API."""

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay: float = 1.0,
        timeout: float = DEFAULT_API_TIMEOUT,
        s3_timeout: float = DEFAULT_S3_TIMEOUT,
        s3_max_retries: int = DEFAULT_S3_MAX_RETRIES,
        s3_retry_delay: float = DEFAULT_S3_RETRY_DELAY,
    ):
        """Initialize Drime API client.

        Args:
            api_key: Optional API key (uses config if not provided)
            api_url: Optional API URL (uses config if not provided)
            max_retries: Maximum number of retry attempts for API requests (default: 3)
            retry_delay: Initial delay between retries in seconds (default: 1.0)
            timeout: Request timeout in seconds for API requests (default: 30.0)
            s3_timeout: Request timeout for S3 uploads/downloads (default: 120.0)
            s3_max_retries: Maximum retries for S3 operations (default: 3)
            s3_retry_delay: Initial delay between S3 retries (default: 2.0)
        """
        self.api_key = api_key or config.api_key
        self.api_url = api_url or config.api_url
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.timeout = timeout
        self.s3_timeout = s3_timeout
        self.s3_max_retries = s3_max_retries
        self.s3_retry_delay = s3_retry_delay

        if not self.api_key:
            raise DrimeConfigError(
                "API key not configured. Please set DRIME_API_KEY environment variable."
            )

        self._client: httpx.Client | None = None
        # Workspace-aware FileEntriesManager cache
        # Each workspace has its own manager with its own folder path cache
        # Switching workspaces doesn't clear other workspace caches
        self._entries_managers: dict[int, FileEntriesManager] = {}

    def _get_client(self) -> httpx.Client:
        """Get or create the httpx client.

        Creates a client with proper timeout and transport configuration
        for reliable connections.
        """
        if self._client is None or self._client.is_closed:
            # Configure timeouts: connect, read, write, pool
            timeout_config = httpx.Timeout(
                connect=10.0,  # Connection establishment timeout
                read=self.timeout,  # Read timeout
                write=self.timeout,  # Write timeout
                pool=5.0,  # Pool checkout timeout
            )

            # Configure transport with connection pooling
            transport = httpx.HTTPTransport(
                retries=0,  # We handle retries at application level
            )

            self._client = httpx.Client(
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=timeout_config,
                follow_redirects=True,
                transport=transport,
            )
        return self._client

    def close(self) -> None:
        """Close the client and release connections.

        This ensures all pending requests are completed and connections are
        properly closed. Call this after batch uploads to ensure files are
        fully available for download.
        """
        if self._client is not None and not self._client.is_closed:
            self._client.close()
            self._client = None

    def get_entries_manager(self, workspace_id: int = 0) -> FileEntriesManager:
        """Get or create a FileEntriesManager for a workspace.

        Each workspace has its own manager with its own folder path cache.
        Switching workspaces doesn't clear other workspace caches.
        The manager is cached and reused for all operations in the same workspace.

        Args:
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            FileEntriesManager instance for the workspace
        """
        if workspace_id not in self._entries_managers:
            from .file_entries_manager import FileEntriesManager

            self._entries_managers[workspace_id] = FileEntriesManager(
                self, workspace_id
            )
        return self._entries_managers[workspace_id]

    def clear_folder_cache(self, workspace_id: int | None = None) -> None:
        """Clear folder path cache.

        Call this after deleting or renaming folders to ensure the cache
        is consistent with the server state.

        Args:
            workspace_id: If specified, only clear cache for that workspace.
                          If None, clear all workspace caches.
        """
        if workspace_id is not None:
            if workspace_id in self._entries_managers:
                self._entries_managers[workspace_id].clear_cache()
        else:
            for manager in self._entries_managers.values():
                manager.clear_cache()

    def invalidate_folder_by_id(
        self, folder_id: int, workspace_id: int | None = None
    ) -> None:
        """Invalidate cached paths that reference a specific folder ID.

        Call this when a folder is deleted or renamed.

        Args:
            folder_id: The folder ID to invalidate
            workspace_id: If specified, only invalidate in that workspace.
                          If None, invalidate in all workspace caches.
        """
        if workspace_id is not None:
            if workspace_id in self._entries_managers:
                self._entries_managers[workspace_id].invalidate_folder_by_id(folder_id)
        else:
            for manager in self._entries_managers.values():
                manager.invalidate_folder_by_id(folder_id)

    def _should_retry(self, exception: Exception, attempt: int) -> bool:
        """Determine if a request should be retried.

        Args:
            exception: The exception that occurred
            attempt: Current attempt number (0-based)

        Returns:
            True if the request should be retried, False otherwise
        """
        # Don't retry if we've exhausted our attempts
        if attempt >= self.max_retries:
            return False

        # Retry on network errors (transient failures)
        if isinstance(exception, DrimeNetworkError):
            return True

        # Retry on rate limit errors
        if isinstance(exception, DrimeRateLimitError):
            return True

        # Retry on server errors (5xx status codes)
        if isinstance(exception, httpx.HTTPStatusError):
            status_code = exception.response.status_code
            # Retry on server errors (500-599)
            if 500 <= status_code < 600:
                return True

        # Don't retry on client errors (authentication, permission, etc.)
        return False

    def _calculate_retry_delay(self, attempt: int) -> float:
        """Calculate delay before next retry using exponential backoff.

        Args:
            attempt: Current attempt number (0-based)

        Returns:
            Delay in seconds
        """
        # Exponential backoff: retry_delay * (2 ** attempt)
        # With jitter to avoid thundering herd
        import random

        base_delay = self.retry_delay * (2**attempt)
        # Add jitter: +/- 25% of base delay
        jitter = base_delay * 0.25 * (2 * random.random() - 1)
        return float(base_delay + jitter)

    def _handle_http_error(
        self, e: httpx.HTTPStatusError, attempt: int
    ) -> tuple[Exception, bool]:
        """Handle HTTP errors and determine if retry should occur.

        Args:
            e: The HTTP error exception
            attempt: Current attempt number

        Returns:
            Tuple of (exception to raise, should_retry)
        """
        status_code = e.response.status_code

        # Handle common HTTP status codes with user-friendly messages
        response_body = e.response.text
        if status_code == 401:
            raise DrimeAuthenticationError(
                "Invalid API key or unauthorized access",
                status_code=status_code,
                response_body=response_body,
            ) from e
        if status_code == 403:
            raise DrimePermissionError(
                "Access forbidden - check your permissions",
                status_code=status_code,
                response_body=response_body,
            ) from e
        if status_code == 404:
            raise DrimeNotFoundError(
                "Resource not found",
                status_code=status_code,
                response_body=response_body,
            ) from e
        if status_code == 429:
            retry_after_header = e.response.headers.get("Retry-After")
            try:
                retry_after = float(retry_after_header) if retry_after_header else None
            except ValueError:
                retry_after = None
            rate_error = DrimeRateLimitError(
                "Rate limit exceeded - please try again later",
                status_code=status_code,
                response_body=response_body,
                retry_after=retry_after,
            )
            should_retry = attempt < self.max_retries
            return (rate_error, should_retry)

        error_msg = f"API request failed with status {status_code}"
        try:
            if e.response.content:
                error_data = e.response.json()
                if isinstance(error_data, dict):
                    msg = (
                        error_data.get("message")
                        or error_data.get("error")
                        or error_data.get("detail")
                    )
                    if msg:
                        error_msg = f"{error_msg}: {msg}"
        except Exception:
            pass

        error = DrimeAPIError(
            error_msg,
            status_code=status_code,
            response_body=response_body,
        )
        should_retry = 500 <= status_code < 600 and attempt < self.max_retries
        return (error, should_retry)

    def _request(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        """Make an API request with retry logic.

        Args:
            method: HTTP method
            endpoint: API endpoint path
            **kwargs: Additional arguments passed to httpx

        Returns:
            Response JSON data

        Raises:
            DrimeAPIError: If the request fails after all retries
        """
        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        last_exception: Exception | None = None
        client = self._get_client()

        # Log the API request
        log_api_request(
            logger,
            method,
            endpoint,
            params=kwargs.get("params"),
            json_data=kwargs.get("json"),
        )

        for attempt in range(self.max_retries + 1):
            try:
                response = client.request(method, url, **kwargs)
                response.raise_for_status()

                # Check if response is JSON
                content_type = response.headers.get("Content-Type", "")
                if response.content and "application/json" not in content_type:
                    # Server returned non-JSON response (likely HTML error page)
                    # This often means authentication failed
                    if "text/html" in content_type:
                        raise DrimeAuthenticationError(
                            "Invalid API key. The stored API key is not valid.\n"
                            "Please run 'pydrime init' to configure a valid API key, "
                            "or use the -k flag to provide one."
                        )
                    raise DrimeInvalidResponseError(
                        f"Unexpected response type: {content_type}"
                    )

                # Try to parse JSON response
                if response.content:
                    try:
                        return response.json()
                    except ValueError as e:
                        # Response is not valid JSON
                        raise DrimeInvalidResponseError(
                            "Invalid JSON response from server - "
                            "check your API key and network connection"
                        ) from e
                return {}

            except httpx.HTTPStatusError as e:
                error, should_retry = self._handle_http_error(e, attempt)
                last_exception = error

                if should_retry:
                    # Special handling for rate limits: use Retry-After header
                    if isinstance(error, DrimeRateLimitError):
                        delay = (
                            error.retry_after
                            if error.retry_after is not None
                            else self._calculate_retry_delay(attempt)
                        )
                    else:
                        delay = self._calculate_retry_delay(attempt)
                    time.sleep(delay)
                    continue
                raise error from e
            except DrimeAPIError:
                # Re-raise our own exceptions
                # (don't retry authentication/permission errors)
                raise
            except httpx.RequestError as e:
                error = _create_network_error(e, f"Request to {endpoint}")
                last_exception = error
                if self._should_retry(error, attempt):
                    delay = self._calculate_retry_delay(attempt)
                    time.sleep(delay)
                    continue
                raise error from e

        # If we get here, we've exhausted all retries
        if last_exception:
            raise last_exception
        raise DrimeAPIError("Request failed after all retry attempts")

    def _s3_request_with_retry(
        self,
        method: str,
        url: str,
        content: bytes | Any,
        headers: dict[str, str],
        context: str = "S3 operation",
    ) -> httpx.Response:
        """Make an S3 request with retry logic for transient errors.

        This method handles retries for direct S3 operations (presigned URL uploads,
        multipart chunk uploads) which bypass the normal API retry logic.

        Args:
            method: HTTP method (PUT, POST, etc.)
            url: Full S3 URL (presigned URL)
            content: Request body content (bytes or generator)
            headers: Request headers
            context: Description of operation for error messages

        Returns:
            httpx.Response on success

        Raises:
            DrimeUploadError: If upload fails after all retries
        """
        import random

        last_exception: Exception | None = None

        for attempt in range(self.s3_max_retries + 1):
            try:
                response = httpx.request(
                    method,
                    url,
                    content=content,
                    headers=headers,
                    timeout=self.s3_timeout,
                )
                response.raise_for_status()
                return response

            except httpx.HTTPStatusError as e:
                status_code = e.response.status_code
                # Retry on server errors (5xx) and rate limits (429)
                is_retryable = status_code >= 500 or status_code == 429

                if is_retryable and attempt < self.s3_max_retries:
                    delay = self.s3_retry_delay * (2**attempt)
                    # Add jitter
                    delay += delay * 0.25 * (2 * random.random() - 1)
                    time.sleep(delay)
                    last_exception = e
                    continue

                raise DrimeUploadError(
                    f"{context} failed with status {status_code}: {e}"
                ) from e

            except httpx.RequestError as e:
                # Network errors (including SSL) - always retry
                if attempt < self.s3_max_retries:
                    delay = self.s3_retry_delay * (2**attempt)
                    # Add jitter
                    delay += delay * 0.25 * (random.random() * 2 - 1)
                    time.sleep(delay)
                    last_exception = e
                    continue

                # Create appropriate error with SSL detection
                network_error = _create_network_error(e, context)
                raise DrimeUploadError(str(network_error)) from e

        # Should not reach here, but just in case
        if last_exception:
            raise DrimeUploadError(
                f"{context} failed after {self.s3_max_retries + 1} attempts: "
                f"{last_exception}"
            ) from last_exception
        raise DrimeUploadError(f"{context} failed after all retry attempts")

    # =========================
    # Upload Operations
    # =========================

    def _detect_mime_type(self, file_path: Path) -> str:
        """Detect MIME type of a file.

        Args:
            file_path: Path to the file

        Returns:
            MIME type string (defaults to 'application/octet-stream' if detection fails)
        """
        import mimetypes

        mime_type = None

        # Try python-magic first for more accurate detection
        try:
            import magic

            try:
                mime_type = magic.from_file(str(file_path), mime=True)
            except Exception:
                mime_type = None
        except ImportError:
            # python-magic not installed, skip
            pass

        # Fall back to mimetypes module if magic didn't work
        if not mime_type:
            mime_type, _ = mimetypes.guess_type(str(file_path))

        # Default to octet-stream if still no MIME type
        if not mime_type:
            mime_type = "application/octet-stream"

        return mime_type

    def validate_uploads(
        self,
        files: list[dict[str, Any]],
        workspace_id: int = 0,
    ) -> dict[str, Any]:
        """Validate files before upload to check for duplicates.

        Args:
            files: List of file dictionaries with keys:
                   - name: File name
                   - size: File size in bytes
                   - relativePath: Relative path (optional)
            workspace_id: ID of the workspace (query parameter)

        Returns:
            Validation response containing:
            - duplicates: List of duplicate file/folder names

        Raises:
            DrimeAPIError: If validation request fails

        Example:
            >>> files = [
            ...     {
            ...         "name": "example.txt",
            ...         "size": 1024,
            ...         "relativePath": "docs/",
            ...     }
            ... ]
            >>> result = client.validate_uploads(files, workspace_id=0)
            >>> duplicates = result.get("duplicates", [])
        """
        payload = {"files": files}
        result = self._request(
            "POST",
            "/uploads/validate",
            params={"workspaceId": workspace_id},
            json=payload,
        )
        if not isinstance(result, dict):
            raise DrimeAPIError("Invalid uploads/validate response: expected an object")
        result["duplicates"] = _normalize_duplicate_names(result.get("duplicates", []))
        return result

    def get_available_name(
        self,
        name: str,
        parent_id: int | None = None,
        workspace_id: int = 0,
    ) -> str:
        """Return an available name in the requested folder and workspace.

        Parameters
        ----------
        name : str
            Original filename or folder name.
        parent_id : int or None, default=None
            Parent folder identifier, or None for the workspace root.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        str
            Suggested unique name.

        Raises
        ------
        DrimeAPIError
            If the response does not contain a suggested name or the request fails.
        """
        response: dict[str, Any] = self._request(
            "POST",
            "/entry/getAvailableName",
            json={
                "name": name,
                "parentId": parent_id,
                "workspaceId": workspace_id,
            },
        )
        available_name = response.get("name")
        if not isinstance(available_name, str) or not available_name:
            raise DrimeAPIError(f"Could not get available name for '{name}'")
        return available_name

    def upload_file_simple(
        self,
        file_path: Path,
        relative_path: str | None = None,
        workspace_id: int = 0,
        parent_id: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Any:
        """Upload a file using simple multipart form upload.

        This method uploads the file directly to the API server using
        multipart form data. This is the most reliable method for smaller
        files (< 30MB).

        Args:
            file_path: Local path to the file
            relative_path: Relative path where file should be stored
            workspace_id: ID of the workspace (default: 0 for personal)
            parent_id: Optional parent folder ID
            progress_callback: Optional callback function(bytes_uploaded,
                total_bytes) for tracking upload progress

        Returns:
            Upload response data with 'status' and 'fileEntry' keys

        Raises:
            DrimeUploadError: If upload fails
            DrimeFileNotFoundError: If file doesn't exist
        """
        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))

        file_size = file_path.stat().st_size
        file_name = file_path.name
        mime_type = self._detect_mime_type(file_path)

        # Build the relative path including filename
        # relative_path can be:
        # - None: upload to root with original filename
        # - "folder/path": upload to folder/path/filename
        # - "folder/path/filename.ext": use as-is (already includes filename)
        if relative_path:
            # Check if relative_path already ends with the filename
            if relative_path.endswith(f"/{file_name}") or relative_path == file_name:
                full_relative_path = relative_path
            else:
                full_relative_path = f"{relative_path}/{file_name}"
        else:
            full_relative_path = file_name

        # Report initial progress
        if progress_callback:
            progress_callback(0, file_size)

        try:
            with open(file_path, "rb") as f:
                # Wrap file object to track upload progress
                if progress_callback:
                    file_wrapper: Any = _ProgressFileWrapper(
                        f, file_size, progress_callback
                    )
                else:
                    file_wrapper = f

                # Use multipart form data upload
                files = {"file": (file_name, file_wrapper, mime_type)}
                data: dict[str, Any] = {
                    "relativePath": full_relative_path,
                    "workspaceId": str(workspace_id),
                }
                if parent_id is not None:
                    data["parentId"] = str(parent_id)

                client = self._get_client()
                response = client.post(
                    f"{self.api_url}/uploads",
                    files=files,
                    data=data,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=self.s3_timeout,
                )

            # Report completion (in case final read didn't reach exactly file_size)
            if progress_callback:
                progress_callback(file_size, file_size)

            # Check response
            if response.status_code == 401:
                raise DrimeAuthenticationError("Invalid API key")
            elif response.status_code >= 400:
                try:
                    error_data = response.json()
                    message = error_data.get("message", str(error_data))
                except Exception:
                    message = response.text
                raise DrimeUploadError(f"Upload failed: {message}")

            result: dict[str, Any] = response.json()
            return result

        except (DrimeAuthenticationError, DrimeUploadError):
            raise
        except Exception as e:
            raise DrimeUploadError(f"Simple upload failed: {e}") from e

    def _persist_multipart_session(
        self, state_path: Path, state: dict[str, Any], key: str, upload_id: str
    ) -> None:
        try:
            _save_multipart_state(state_path, state)
        except Exception as persistence_error:
            try:
                self._request(
                    "POST",
                    "/s3/multipart/abort",
                    json={"key": key, "uploadId": upload_id},
                )
            except Exception:
                pass
            raise DrimeUploadError(
                f"Could not persist multipart session: {persistence_error}"
            ) from persistence_error

    def upload_file_multipart(
        self,
        file_path: Path,
        relative_path: str | None = None,
        workspace_id: int = 0,
        parent_id: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Any:
        """Upload a large file with persistent multipart resume support.

        Multipart session identifiers are stored under the local pydrime config
        directory. A retry for the same file and destination checks the server for
        completed parts, uploads only missing ranges, and completes the merged list.

        Args:
            file_path: Local path to the file.
            relative_path: Relative path where the file should be stored.
            workspace_id: ID of the workspace.
            parent_id: Optional parent folder ID.
            chunk_size: Size of each part in bytes.
            progress_callback: Optional callback receiving uploaded and total bytes.

        Returns:
            Upload response data.

        Raises:
            DrimeUploadError: If the multipart session or upload fails.
        """
        import math

        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))
        if chunk_size <= 0:
            raise DrimeUploadError("Multipart chunk size must be positive")

        file_stat = file_path.stat()
        file_size = file_stat.st_size
        if file_size == 0:
            raise DrimeUploadError("Cannot multipart upload an empty file")

        file_name = file_path.name
        extension = file_path.suffix.lstrip(".")
        num_parts = math.ceil(file_size / chunk_size)
        normalized_relative_path = relative_path or ""
        identity = {
            "apiUrl": self.api_url,
            "apiKeyHash": hashlib.sha256(self.api_key.encode("utf-8")).hexdigest(),
            "filePath": str(file_path.resolve()),
            "fileSize": file_size,
            "fileMtimeNs": file_stat.st_mtime_ns,
            "relativePath": normalized_relative_path,
            "workspaceId": workspace_id,
            "parentId": parent_id,
            "chunkSize": chunk_size,
        }
        state_path = _multipart_state_path(identity)
        mime_type = self._detect_mime_type(file_path)

        try:
            state = _load_multipart_state(state_path, identity)
            resuming = state is not None
            if state is None:
                init_data: dict[str, Any] = {
                    "filename": file_name,
                    "mime": mime_type,
                    "size": file_size,
                    "extension": extension,
                    "relativePath": normalized_relative_path,
                    "workspaceId": workspace_id,
                }
                if parent_id is not None:
                    init_data["parentId"] = parent_id

                init_response = self._request(
                    "POST", "/s3/multipart/create", json=init_data
                )
                if not isinstance(init_response, dict):
                    raise DrimeUploadError("Invalid multipart create response")
                upload_id = init_response.get("uploadId")
                key = init_response.get("key")
                if not isinstance(upload_id, str) or not upload_id:
                    raise DrimeUploadError("Multipart create response has no uploadId")
                if not isinstance(key, str) or not key:
                    raise DrimeUploadError("Multipart create response has no key")
                state = {
                    "identity": identity,
                    "key": key,
                    "uploadId": upload_id,
                    "phase": "uploading",
                }
                self._persist_multipart_session(state_path, state, key, upload_id)
            else:
                upload_id = state["uploadId"]
                key = state["key"]

            if state["phase"] != "completed":
                uploaded_parts: dict[int, dict[str, Any]] = {}
                if resuming:
                    parts_response = self._request(
                        "POST",
                        "/s3/multipart/get-uploaded-parts",
                        json={"key": key, "uploadId": upload_id},
                    )
                    if not isinstance(parts_response, dict):
                        raise DrimeUploadError(
                            "Invalid multipart get-uploaded-parts response"
                        )
                    uploaded_parts = _normalize_uploaded_parts(
                        parts_response.get("parts"),
                        num_parts=num_parts,
                        chunk_size=chunk_size,
                        file_size=file_size,
                    )

                bytes_uploaded = sum(
                    min(chunk_size, file_size - (part_number - 1) * chunk_size)
                    for part_number in uploaded_parts
                )
                if progress_callback and bytes_uploaded:
                    progress_callback(bytes_uploaded, file_size)

                missing_parts = [
                    part_number
                    for part_number in range(1, num_parts + 1)
                    if part_number not in uploaded_parts
                ]
                with open(file_path, "rb") as file:
                    for batch_start in range(
                        0, len(missing_parts), MULTIPART_PART_SIGN_BATCH_SIZE
                    ):
                        part_numbers = missing_parts[
                            batch_start : batch_start + MULTIPART_PART_SIGN_BATCH_SIZE
                        ]
                        sign_response = self._request(
                            "POST",
                            "/s3/multipart/batch-sign-part-urls",
                            json={
                                "key": key,
                                "uploadId": upload_id,
                                "partNumbers": part_numbers,
                            },
                        )
                        if not isinstance(sign_response, dict):
                            raise DrimeUploadError(
                                "Invalid multipart sign-parts response"
                            )
                        signed_urls = {
                            item["partNumber"]: item["url"]
                            for item in sign_response.get("urls", [])
                        }

                        for part_number in part_numbers:
                            offset = (part_number - 1) * chunk_size
                            expected_size = min(chunk_size, file_size - offset)
                            file.seek(offset)
                            chunk = file.read(expected_size)
                            if len(chunk) != expected_size:
                                raise DrimeUploadError(
                                    "File changed during multipart upload"
                                )

                            signed_url = signed_urls.get(part_number)
                            if not signed_url:
                                raise DrimeUploadError(
                                    f"No signed URL for part {part_number}"
                                )
                            response = self._s3_request_with_retry(
                                method="PUT",
                                url=signed_url,
                                content=chunk,
                                headers={
                                    "Content-Type": "application/octet-stream",
                                    "Content-Length": str(len(chunk)),
                                },
                                context=f"S3 multipart upload part {part_number}",
                            )
                            etag = _normalize_multipart_etag(
                                response.headers.get("ETag"), part_number
                            )
                            uploaded_parts[part_number] = {
                                "PartNumber": part_number,
                                "ETag": etag,
                            }
                            bytes_uploaded += len(chunk)
                            if progress_callback:
                                progress_callback(bytes_uploaded, file_size)

                current_stat = file_path.stat()
                if (
                    current_stat.st_size != identity["fileSize"]
                    or current_stat.st_mtime_ns != identity["fileMtimeNs"]
                ):
                    raise DrimeUploadError("File changed during multipart upload")

                ordered_parts = [
                    uploaded_parts[part_number]
                    for part_number in range(1, num_parts + 1)
                ]
                self._request(
                    "POST",
                    "/s3/multipart/complete",
                    json={
                        "key": key,
                        "uploadId": upload_id,
                        "parts": ordered_parts,
                    },
                )
                state["phase"] = "completed"
                _save_multipart_state(state_path, state)

            entry_data: dict[str, Any] = {
                "clientMime": mime_type,
                "clientName": file_name,
                "filename": key.split("/")[-1],
                "size": file_size,
                "clientExtension": extension,
                "relativePath": normalized_relative_path,
                "workspaceId": workspace_id,
            }
            if parent_id is not None:
                entry_data["parentId"] = parent_id

            entry_response = self._request(
                "POST",
                "/s3/entries",
                json=entry_data,
            )
            state_path.unlink(missing_ok=True)
            return entry_response
        except Exception as error:
            raise DrimeUploadError(f"Multipart upload failed: {error}") from error

    def upload_file_presign(
        self,
        file_path: Path,
        relative_path: str | None = None,
        workspace_id: int = 0,
        parent_id: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Any:
        """Upload a file using presigned S3 URL.

        This method uses a 3-step process:
        1. Get a presigned URL from the API
        2. Upload the file directly to S3 using the presigned URL
        3. Create the file entry in the Drime database

        This approach can be faster for some files and avoids server-side
        processing overhead.

        Args:
            file_path: Local path to the file
            relative_path: Relative path where file should be stored
            workspace_id: ID of the workspace (default: 0 for personal)
            parent_id: Optional parent folder ID
            progress_callback: Optional callback function(bytes_uploaded,
                total_bytes) for tracking upload progress

        Returns:
            Upload response data with 'status' and 'fileEntry' keys

        Raises:
            DrimeUploadError: If upload fails
            DrimeFileNotFoundError: If file doesn't exist
        """
        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))

        file_size = file_path.stat().st_size
        mime_type = self._detect_mime_type(file_path)
        extension = file_path.suffix.lstrip(".") if file_path.suffix else ""

        # Step 1: Get presigned URL
        presign_payload: dict[str, Any] = {
            "filename": file_path.name,
            "mime": mime_type,
            "size": file_size,
            "extension": extension,
            "relativePath": relative_path or "",
            "workspaceId": workspace_id,
            "parentId": parent_id,
        }

        presign_response = self._request(
            "POST",
            "/s3/simple/presign",
            json=presign_payload,
            params={"workspaceId": workspace_id},
        )

        presigned_url = presign_response.get("url")
        key = presign_response.get("key")

        if not presigned_url or not key:
            raise DrimeUploadError(f"Invalid presign response: {presign_response}")

        # Step 2: Upload to S3 using presigned URL with progress tracking
        s3_headers = {
            "Content-Type": mime_type,
            "Content-Length": str(file_size),
            "x-amz-acl": "private",
        }

        # Read entire file for retry support (streaming doesn't support retry)
        # For large files, use multipart upload instead
        with open(file_path, "rb") as f:
            file_content = f.read()

        # Report initial progress
        if progress_callback:
            progress_callback(0, file_size)

        # Use retry-enabled S3 request
        self._s3_request_with_retry(
            method="PUT",
            url=presigned_url,
            content=file_content,
            headers=s3_headers,
            context=f"S3 presigned upload of {file_path.name}",
        )

        # Report completion
        if progress_callback:
            progress_callback(file_size, file_size)

        # Step 3: Create file entry
        entry_payload: dict[str, Any] = {
            "clientMime": mime_type,
            "clientName": file_path.name,
            "filename": key.split("/")[-1],
            "size": file_size,
            "clientExtension": extension,
            "relativePath": relative_path or "",
            "workspaceId": workspace_id,
        }
        if parent_id is not None:
            entry_payload["parentId"] = parent_id

        entry_response = self._request("POST", "/s3/entries", json=entry_payload)
        return entry_response

    def _verify_upload_response(
        self,
        response: dict[str, Any],
        expected_size: int,
    ) -> tuple[bool, str]:
        """Verify upload was successful by checking the response data.

        Args:
            response: Upload response containing fileEntry data
            expected_size: Expected file size in bytes

        Returns:
            Tuple of (is_valid, error_message)
        """
        # Extract file entry data (may be nested under 'fileEntry' key)
        file_entry = response.get("fileEntry", response)

        if not file_entry:
            return False, "Upload response missing file entry data"

        # Check file_size
        file_size = file_entry.get("file_size", 0)
        if file_size != expected_size:
            return (
                False,
                f"File size mismatch: expected {expected_size}, got {file_size}",
            )

        # Check users field - it should be a non-empty list
        users = file_entry.get("users", [])
        if not users:
            return False, "Users field is empty (incomplete upload)"

        return True, ""

    def upload_file(
        self,
        file_path: Path,
        parent_id: int | None = None,
        relative_path: str | None = None,
        workspace_id: int = 0,
        use_multipart_threshold: int = DEFAULT_MULTIPART_THRESHOLD,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        progress_callback: Callable[[int, int], None] | None = None,
        message_callback: Callable[[str], None] | None = None,
        verify_upload: bool = True,
        max_upload_retries: int = 3,
    ) -> Any:
        """Upload a file to Drime Cloud.

        Automatically chooses between presigned URL upload and multipart upload
        based on file size. After upload, verifies that the file size and users
        fields are correctly set.

        When a relative_path with folder components is provided
        (e.g., "folder1/folder2/file.txt"), this method will:
        1. Extract the folder path ("folder1/folder2")
        2. Ensure all folders exist (creating them if needed) using a cached lookup
        3. Pass the resolved folder ID as parent_id to the upload

        The folder path cache is workspace-aware and persists across multiple
        uploads, making batch uploads of 1000+ files to the same folder
        structure efficient.

        Args:
            file_path: Local path to the file
            parent_id: ID of folder where this file should be uploaded,
                None will upload to root. If relative_path contains folder
                components, they will be resolved relative to this parent_id.
            relative_path: Path including filename. Folder components will be
                auto-created if they don't exist. Examples:
                - "file.txt" - upload to parent_id with this name
                - "folder1/file.txt" - create folder1 under parent_id, upload there
                - "folder1/folder2/file.txt" - create nested folders, upload there
            workspace_id: ID of the workspace (default: 0 for personal)
            use_multipart_threshold: File size threshold for using multipart
                upload (default: 30MB)
            chunk_size: Size of each chunk for multipart uploads (default: 25MB)
            progress_callback: Optional callback function(bytes_uploaded,
                total_bytes)
            message_callback: Optional callback function(message) for user
                notifications about upload status and retries
            verify_upload: Whether to verify the upload was successful by
                checking size and users fields (default: True)
            max_upload_retries: Maximum number of upload retry attempts if
                verification fails (default: 3)

        Returns:
            Upload response data with 'status' and 'fileEntry' keys
        """
        from posixpath import basename, dirname

        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))

        file_size = file_path.stat().st_size

        # Resolve folder path to parent_id using cached manager
        resolved_parent_id = parent_id
        upload_filename = file_path.name

        if relative_path:
            # Normalize the path (handle both / and \)
            normalized_path = relative_path.replace("\\", "/").strip("/")

            # Extract folder path and filename
            folder_path = dirname(normalized_path)
            path_filename = basename(normalized_path)

            logger.debug(f"Upload file - normalized_path: {normalized_path}")
            logger.debug(f"Upload file - folder_path: {folder_path}")
            logger.debug(f"Upload file - path_filename: {path_filename}")

            # Use the filename from relative_path if it looks like a filename
            # (has an extension or is different from the folder path)
            if path_filename and path_filename != normalized_path:
                upload_filename = path_filename

            # If there's a folder path, resolve it to a folder ID
            if folder_path and folder_path != ".":
                logger.debug(
                    f"Upload file - calling ensure_folder_path for: {folder_path}"
                )
                manager = self.get_entries_manager(workspace_id)
                resolved_parent_id = manager.ensure_folder_path(
                    folder_path,
                    base_parent_id=parent_id,
                    create_if_missing=True,
                )
                logger.debug(f"Upload file - resolved_parent_id: {resolved_parent_id}")

        def _do_upload() -> Any:
            """Perform the actual upload."""
            # Use multipart upload for large files
            if _should_use_multipart(file_size, use_multipart_threshold):
                return self.upload_file_multipart(
                    file_path=file_path,
                    relative_path=upload_filename,  # Just the filename now
                    workspace_id=workspace_id,
                    parent_id=resolved_parent_id,
                    chunk_size=chunk_size,
                    progress_callback=progress_callback,
                )

            # Use simple form upload for smaller files (more reliable)
            return self.upload_file_simple(
                file_path=file_path,
                relative_path=upload_filename,  # Just the filename now
                workspace_id=workspace_id,
                parent_id=resolved_parent_id,
                progress_callback=progress_callback,
            )

        # If verification is disabled, just upload and return
        if not verify_upload:
            return _do_upload()

        # Upload with verification and retry logic
        last_error = ""
        for attempt in range(max_upload_retries):
            result = _do_upload()

            # Verify directly from the upload response
            is_valid, error_msg = self._verify_upload_response(
                response=result,
                expected_size=file_size,
            )

            if is_valid:
                return result

            last_error = error_msg
            file_entry = result.get("fileEntry", {})
            entry_id = file_entry.get("id")

            # Delete the incomplete entry before retrying
            if attempt < max_upload_retries - 1:
                if message_callback:
                    message_callback(
                        f"Upload verification failed for '{file_path.name}': "
                        f"{error_msg}. Retrying ({attempt + 2}/{max_upload_retries})..."
                    )
                if entry_id:
                    try:
                        self.delete_file_entries(
                            entry_ids=[entry_id],
                            delete_forever=True,
                            workspace_id=workspace_id,
                        )
                    except Exception:
                        # Ignore deletion errors, just proceed with retry
                        pass

        # All retries exhausted
        raise DrimeUploadError(
            f"Upload verification failed after {max_upload_retries} attempts: "
            f"{last_error}"
        )

    # =========================
    # File Entry Operations
    # =========================

    def get_file_entries(
        self,
        per_page: int = 50,
        page: int | None = None,
        deleted_only: bool | None = None,
        starred_only: bool | None = None,
        recent_only: bool | None = None,
        shared_only: bool | None = None,
        query: str | None = None,
        entry_type: FileEntryType | None = None,
        parent_ids: list[int] | None = None,
        workspace_id: int = 0,
        folder_id: str | None = None,
        page_id: str | None = None,
        backup: int = 0,
        order_by: str | None = None,
        order_dir: str | None = None,
    ) -> Any:
        """Get the list of all file entries you have access to.

        Args:
            per_page: How many entries to return per page (default: 50)
            page: Page number to retrieve (1-based, default: None for page 1)
            deleted_only: Whether only trashed entries should be returned
            starred_only: Whether only starred entries should be returned
            recent_only: Whether only recent entries should be returned
            shared_only: Whether only entries shared with you should be returned
            query: Search query to filter entry names
            entry_type: File type to filter on (folder, image, text, audio, video, pdf)
            parent_ids: Only entries that are children of specified folders
            workspace_id: Only return entries in specified workspace (default: 0)
            folder_id: Display files in specified folder hash
            page_id: Display files in specified page hash (alias for folder_id)
            backup: Include backup files (default: 0)
            order_by: Field to order by (e.g., 'updated_at', 'name', 'file_size')
            order_dir: Order direction ('asc' or 'desc')

        Returns:
            List of file entry objects
        """
        endpoint = "/drive/file-entries"
        params: dict[str, Any] = {"perPage": per_page, "workspaceId": workspace_id}

        if page is not None:
            params["page"] = page
        if deleted_only is not None:
            params["deletedOnly"] = deleted_only
        if starred_only is not None:
            params["starredOnly"] = starred_only
        if recent_only is not None:
            params["recentOnly"] = recent_only
        if shared_only is not None:
            params["sharedOnly"] = shared_only
        if query:
            params["query"] = query
        if entry_type:
            params["type"] = entry_type
        if parent_ids:
            params["parentIds"] = parent_ids
        if folder_id:
            params["folderId"] = folder_id
        if page_id:
            params["pageId"] = page_id
        if backup:
            params["backup"] = backup
        if order_by:
            params["orderBy"] = order_by
        if order_dir:
            params["orderDir"] = order_dir

        return self._request("GET", endpoint, params=params)

    def get_file_entry(self, entry_id: int, workspace_id: int = 0) -> Any:
        """Get details for a file or folder entry.

        Parameters
        ----------
        entry_id : int
            File entry identifier.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the entry model.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "GET",
            f"/file-entries/{entry_id}/model",
            params={"workspaceId": workspace_id},
        )

    def rename_file_entry(
        self,
        entry_id: int,
        new_name: str,
        initial_name: str | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Rename an entry, retaining the legacy method signature.

        Parameters
        ----------
        entry_id : int
            File entry identifier.
        new_name : str
            New entry name.
        initial_name : str or None, optional
            Retained for compatibility; the current endpoint does not accept it.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self.update_file_entry(
            entry_id,
            name=new_name,
            workspace_id=workspace_id,
        )

    def update_file_entry(
        self,
        entry_id: int,
        name: str | None = None,
        description: str | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Update a file or folder name or description.

        Parameters
        ----------
        entry_id : int
            File entry identifier.
        name : str or None, optional
            Replacement name.
        description : str or None, optional
            Replacement description.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the updated entry.

        Raises
        ------
        ValueError
            If neither name nor description is provided.
        DrimeAPIError
            If the API request fails.
        """
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = name
        if description is not None:
            payload["description"] = description
        if not payload:
            raise ValueError("At least one field must be provided")

        result = self._request(
            "PUT",
            f"/file-entries/{entry_id}",
            params={"workspaceId": workspace_id},
            json=payload,
        )
        if name is not None:
            self.invalidate_folder_by_id(entry_id, workspace_id)
        return result

    def set_file_metadata(
        self,
        entry_id: int,
        *,
        last_modified: int | None = None,
        exif_data: dict[str, Any] | str | None = None,
        live_photo_cid: str | None = None,
    ) -> Any:
        """Set file modification time, EXIF data, or Live Photo metadata.

        Parameters
        ----------
        entry_id : int
            File entry identifier.
        last_modified : int or None, optional
            Original modification time as Unix epoch milliseconds.
        exif_data : dict, str, or None, optional
            EXIF data to merge into the entry.
        live_photo_cid : str or None, optional
            Live Photo content identifier.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        ValueError
            If no metadata field is provided.
        DrimeAPIError
            If the API request fails.
        """
        payload: dict[str, Any] = {}
        if last_modified is not None:
            payload["lastModified"] = last_modified
        if exif_data is not None:
            payload["exifData"] = exif_data
        if live_photo_cid is not None:
            payload["livePhotoCID"] = live_photo_cid
        if not payload:
            raise ValueError("At least one metadata field must be provided")
        return self._request(
            "POST",
            f"/file-entries/{entry_id}/metadata",
            json=payload,
        )

    def check_file_hash(self, file_hash: str, workspace_id: int = 0) -> Any:
        """Check whether a SHA-256 content hash already exists.

        Parameters
        ----------
        file_hash : str
            64-character hexadecimal SHA-256 digest.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response indicating whether a match exists.

        Raises
        ------
        ValueError
            If the digest is not a 64-character hexadecimal SHA-256 value.
        DrimeAPIError
            If the API request fails.
        """
        _validate_sha256(file_hash)
        return self._request(
            "POST",
            "/file-entries/hash/check",
            json={"fileHash": file_hash, "workspaceId": workspace_id},
        )

    def verify_file_integrity(self, entry_id: int, sha256: str) -> Any:
        """Compare a file's stored content hash with a SHA-256 digest.

        Parameters
        ----------
        entry_id : int
            File entry identifier.
        sha256 : str
            Expected 64-character hexadecimal SHA-256 digest.

        Returns
        -------
        Any
            Raw API response containing verification information.

        Raises
        ------
        ValueError
            If the digest is not a 64-character hexadecimal SHA-256 value.
        DrimeAPIError
            If the API request fails.
        """
        _validate_sha256(sha256)
        return self._request(
            "POST",
            f"/file-entries/{entry_id}/verify-integrity",
            json={"sha256": sha256},
        )

    def delete_file_entries(
        self,
        entry_ids: list[int],
        delete_forever: bool = False,
        workspace_id: int | None = None,
        empty_trash: bool = False,
    ) -> Any:
        """Move entries to trash, delete them permanently, or empty the trash.

        Parameters
        ----------
        entry_ids : list of int
            Entry identifiers. Use an empty list with ``empty_trash=True``
            to empty trash.
        delete_forever : bool, default=False
            Permanently delete entries instead of moving them to trash.
        workspace_id : int or None, default=None
            Workspace used for local cache invalidation; not sent to this endpoint.
        empty_trash : bool, default=False
            Permanently delete all trashed entries when ``entry_ids`` is empty.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        result = self._request(
            "POST",
            "/file-entries/delete",
            json={
                "entryIds": entry_ids,
                "deleteForever": delete_forever,
                "emptyTrash": empty_trash,
            },
        )
        if entry_ids:
            for entry_id in entry_ids:
                self.invalidate_folder_by_id(entry_id, workspace_id)
        else:
            self.clear_folder_cache(workspace_id)
        return result

    def move_file_entries(
        self,
        entry_ids: list[int],
        destination_id: int | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Move entries to a folder or to the workspace root.

        Parameters
        ----------
        entry_ids : list of int
            Entry identifiers to move.
        destination_id : int or None, default=None
            Destination folder identifier, or None for the workspace root.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the moved entries.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        result = self._request(
            "POST",
            "/file-entries/move",
            params={"workspaceId": workspace_id},
            json={"entryIds": entry_ids, "destinationId": destination_id},
        )
        for entry_id in entry_ids:
            self.invalidate_folder_by_id(entry_id, workspace_id)
        return result

    def duplicate_file_entries(
        self,
        entry_ids: list[int],
        destination_id: int | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Duplicate entries, optionally into a destination folder.

        Parameters
        ----------
        entry_ids : list of int
            Entry identifiers to duplicate.
        destination_id : int or None, default=None
            Optional destination folder identifier.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the created duplicates.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        payload: dict[str, Any] = {"entryIds": entry_ids}
        if destination_id is not None:
            payload["destinationId"] = destination_id
        return self._request(
            "POST",
            "/file-entries/duplicate",
            params={"workspaceId": workspace_id},
            json=payload,
        )

    def restore_file_entries(self, entry_ids: list[int]) -> Any:
        """Restore entries from the trash to their original locations.

        Parameters
        ----------
        entry_ids : list of int
            Entry identifiers to restore.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            "/file-entries/restore",
            json={"entryIds": entry_ids},
        )

    def extract_archive(
        self,
        entry_id: int,
        parent_id: int | None,
        *,
        password: str | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Extract an archive into a folder, using ID 0 for the workspace root.

        Parameters
        ----------
        entry_id : int
            Archive entry identifier.
        parent_id : int or None
            Destination folder identifier, or None for the workspace root.
        password : str or None, default=None
            Archive password, if required.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            f"/file-entries/{entry_id}/extract",
            params={"workspaceId": workspace_id},
            json={
                "parentId": parent_id if parent_id is not None else 0,
                "password": password,
            },
        )

    def get_file_tags(self, query: str | None = None) -> Any:
        """List file tags, optionally filtered by a search query.

        Parameters
        ----------
        query : str or None, optional
            Search text used to filter tag names.

        Returns
        -------
        Any
            Raw API response containing matching tags.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        params = {"query": query} if query else None
        return self._request("GET", "/file-entry-tags", params=params)

    def get_file_backup_history(
        self,
        file_id: int,
        workspace_id: int = 0,
    ) -> Any:
        """Get the version history for a file entry.

        Parameters
        ----------
        file_id : int
            File entry identifier.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing paginated backup history.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "GET",
            "/file-backup",
            params={"file_id": file_id, "workspaceId": workspace_id},
        )

    def convert_file(
        self,
        url: str,
        filename: str,
        output_format: str,
        workspace_id: int = 0,
    ) -> Any:
        """Request server-side conversion of a file.

        Parameters
        ----------
        url : str
            Source file URL.
        filename : str
            Original filename.
        output_format : str
            Desired output format, such as ``pdf`` or ``png``.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            "/entry/convert",
            params={"workspaceId": workspace_id},
            json={
                "url": url,
                "filename": filename,
                "outputformat": output_format,
            },
        )

    # Folder Operations
    # =========================

    def get_user_folders(
        self,
        user_id: int,
        workspace_id: int = 0,
        vault: bool = False,
    ) -> Any:
        """Get a user's folder tree for a workspace.

        Parameters
        ----------
        user_id : int
            User identifier.
        workspace_id : int, default=0
            Workspace identifier.
        vault : bool, default=False
            Return only encrypted vault folders when true.

        Returns
        -------
        Any
            Raw API response containing folders and root folder data.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        params: dict[str, Any] = {"workspaceId": workspace_id}
        if vault:
            params["vault"] = 1
        return self._request(
            "GET",
            f"/users/{user_id}/folders",
            params=params,
        )

    def get_folder_count(self, folder_id: int) -> int:
        """Get the count of items in a folder.

        Args:
            folder_id: ID of the folder

        Returns:
            Number of items in the folder

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> count = client.get_folder_count(481967773)
            >>> print(count)
            16
        """
        endpoint = f"/folders/{folder_id}/count"
        result = self._request("GET", endpoint)
        return int(result.get("count", 0))

    def get_folder_path(
        self,
        folder_hash: str,
        vault_id: int | None = None,
    ) -> Any:
        """Get the path hierarchy of a folder.

        Retrieves the folder path from root to the specified folder.
        Works for both regular folders and encrypted vault folders.

        Args:
            folder_hash: Hash of the folder (e.g., "NDgxMDAzNjAzfA")
            vault_id: Optional vault ID for encrypted folders

        Returns:
            Response with 'path' key containing a list of folder objects
            in the path hierarchy (from root to target). Each folder contains:
            - id: Folder ID
            - name: Folder name
            - hash: Folder hash
            - type: Entry type ("folder")
            - file_size: Size of folder contents
            - parent_id: Parent folder ID or null
            - workspace_id: Workspace ID
            - is_encrypted: Whether the folder is encrypted (0 or 1)
            - vault_id: Associated vault ID (if encrypted)
            - owner_id: Owner's user ID
            - permissions: Permission flags (update, create, download, delete)
            - users: List of users with access
            - created_at: Creation timestamp
            - updated_at: Update timestamp

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Regular folder
            >>> result = client.get_folder_path("NDgxMDAzNjAzfA")
            >>> for folder in result["path"]:
            ...     print(folder["name"])
            >>> # Vault folder
            >>> result = client.get_folder_path("MzQ0MzB8cGFkZA", vault_id=784)
        """
        endpoint = f"/folders/{folder_hash}/path"
        params: dict[str, Any] = {}
        if vault_id is not None:
            params["vaultId"] = vault_id
        return self._request("GET", endpoint, params=params if params else None)

    def create_folder(
        self,
        name: str,
        parent_id: int | None = None,
        workspace_id: int = 0,
    ) -> Any:
        """Create a folder in the requested workspace and parent folder.

        Parameters
        ----------
        name : str
            Folder name.
        parent_id : int or None, default=None
            Parent folder identifier, or None for the workspace root.
        workspace_id : int, default=0
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the created folder.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            "/folders",
            params={"workspaceId": workspace_id},
            json={"name": name, "parentId": parent_id},
        )

    # =========================
    # Sharing Operations
    # =========================

    # =========================
    # Starring Operations
    # =========================

    def star_entries(self, entry_ids: list[int]) -> Any:
        """Mark specified entries as starred.

        Args:
            entry_ids: List of entry IDs to star

        Returns:
            Response with 'status' and 'tag' keys
        """
        endpoint = "/file-entries/star"
        data = {"entryIds": entry_ids}
        return self._request("POST", endpoint, json=data)

    def unstar_entries(self, entry_ids: list[int]) -> Any:
        """Unmark specified entries as starred.

        Args:
            entry_ids: List of entry IDs to unstar

        Returns:
            Response with 'status' and 'tag' keys
        """
        endpoint = "/file-entries/unstar"
        data = {"entryIds": entry_ids}
        return self._request("POST", endpoint, json=data)

    # =========================
    # Shareable Link Operations
    # =========================

    # =========================
    # Authentication Operations
    # =========================

    def login(
        self,
        email: str,
        password: str,
        device_name: str = "drime-uploader",
    ) -> Any:
        """Get access token by logging in.

        Args:
            email: User email
            password: User password
            device_name: Name of the device/application

        Returns:
            Response with 'status' and 'user' keys (user contains access_token)
        """
        endpoint = "/auth/login"
        data = {
            "email": email,
            "password": password,
            "device_name": device_name,
        }
        # Don't use authorization header for login
        return self._request("POST", endpoint, json=data)

    def register(
        self,
        email: str,
        password: str,
        device_name: str = "drime-uploader",
    ) -> Any:
        """Register for a new account.

        Args:
            email: User email
            password: User password
            device_name: Name of the device/application

        Returns:
            Response with 'status' and 'user' keys
        """
        endpoint = "/auth/register"
        data = {
            "email": email,
            "password": password,
            "device_name": device_name,
        }
        # Don't use authorization header for registration
        return self._request("POST", endpoint, json=data)

    # =========================
    # Download Operations
    # =========================

    def download_file(
        self,
        hash_value: str,
        output_path: Path | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        timeout: int = 60,
    ) -> Path:
        """Download a file from Drime Cloud.

        Args:
            hash_value: Hash of the file to download
            output_path: Optional path where to save the file
            progress_callback: Optional callback function(bytes_downloaded, total_bytes)
            timeout: Request timeout in seconds (default: 60)

        Returns:
            Path where the file was saved

        Raises:
            DrimeAPIError: If download fails
        """
        endpoint = f"/file-entries/download/{hash_value}"
        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        client = self._get_client()

        try:
            with client.stream("GET", url, timeout=timeout) as response:
                response.raise_for_status()

                # Try to extract filename from Content-Disposition header
                filename = None
                content_disp = response.headers.get("Content-Disposition", "")
                if "filename=" in content_disp:
                    # Try filename* first (RFC 5987)
                    if "filename*=" in content_disp:
                        parts = content_disp.split("filename*=")
                        if len(parts) > 1:
                            encoded = parts[1].split(";")[0].strip()
                            if "''" in encoded:
                                filename = encoded.split("''", 1)[1]
                    # Fall back to regular filename
                    elif "filename=" in content_disp:
                        parts = content_disp.split("filename=")
                        if len(parts) > 1:
                            filename = (
                                parts[1].split(";")[0].strip().strip('"').strip("'")
                            )

                # Use provided output path or generate one
                if output_path:
                    save_path = output_path
                elif filename:
                    save_path = Path(filename)
                else:
                    save_path = Path(f"drime_{hash_value}")

                # Write file content
                total_size = int(response.headers.get("Content-Length", 0))
                bytes_downloaded = 0

                with open(save_path, "wb") as f:
                    for chunk in response.iter_bytes(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                            bytes_downloaded += len(chunk)
                            if progress_callback:
                                progress_callback(bytes_downloaded, total_size)

                return save_path

        except httpx.HTTPStatusError as e:
            raise DrimeDownloadError(f"Download failed: {e}") from e
        except httpx.RequestError as e:
            raise DrimeNetworkError(f"Network error during download: {e}") from e
        except OSError as e:
            raise DrimeDownloadError(f"Failed to write file: {e}") from e

    def get_file_content(
        self,
        hash_value: str,
        max_bytes: int | None = None,
        timeout: int = 60,
    ) -> bytes:
        """Get file content from Drime Cloud without saving to disk.

        Args:
            hash_value: Hash of the file to download
            max_bytes: Maximum number of bytes to read (None for entire file)
            timeout: Request timeout in seconds (default: 60)

        Returns:
            File content as bytes

        Raises:
            DrimeAPIError: If download fails
        """
        endpoint = f"/file-entries/download/{hash_value}"
        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        client = self._get_client()

        try:
            with client.stream("GET", url, timeout=timeout) as response:
                response.raise_for_status()

                if max_bytes is None:
                    # Read entire file
                    return response.read()
                else:
                    # Read only up to max_bytes
                    content = b""
                    for chunk in response.iter_bytes(chunk_size=8192):
                        if chunk:
                            content += chunk
                            if len(content) >= max_bytes:
                                return content[:max_bytes]
                    return content

        except httpx.HTTPStatusError as e:
            raise DrimeDownloadError(f"Download failed: {e}") from e
        except httpx.RequestError as e:
            raise DrimeNetworkError(f"Network error during download: {e}") from e

    # =========================
    # Workspace Operations
    # =========================

    def get_workspaces(self) -> Any:
        """Get workspaces available to the authenticated user.

        Returns
        -------
        Any
            Raw API response containing the workspace list.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request("GET", "/me/workspaces")

    def get_logged_user(self) -> Any:
        """Get the authenticated user's details.

        Returns
        -------
        Any
            Raw API response containing the user details.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request("GET", "/users/me")

    def get_space_usage(self, workspace_id: int = 0) -> Any:
        """Get storage usage and available capacity for a workspace.

        Parameters
        ----------
        workspace_id : int, default=0
            Workspace identifier, or 0 for personal storage.

        Returns
        -------
        Any
            Raw API response containing used and available byte counts.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "GET",
            "/user/space-usage",
            params={"workspaceId": workspace_id},
        )

    def create_workspace(self, name: str) -> Any:
        """Create a workspace owned by the authenticated user.

        Parameters
        ----------
        name : str
            Workspace name.

        Returns
        -------
        Any
            Raw API response containing the created workspace.

        Raises
        ------
        ValueError
            If the name is empty or whitespace.
        DrimeAPIError
            If the API request fails.
        """
        if not name.strip():
            raise ValueError("Workspace name must not be empty")
        return self._request("POST", "/workspace", json={"name": name})

    def get_workspace(self, workspace_id: int) -> Any:
        """Get details for a workspace.

        Parameters
        ----------
        workspace_id : int
            Workspace identifier.

        Returns
        -------
        Any
            Raw API response containing the workspace.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request("GET", f"/workspace/{workspace_id}")

    def update_workspace(self, workspace_id: int, name: str) -> Any:
        """Update a workspace's name.

        Parameters
        ----------
        workspace_id : int
            Workspace identifier.
        name : str
            New workspace name.

        Returns
        -------
        Any
            Raw API response containing the updated workspace.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        if not name.strip():
            raise ValueError("Workspace name must not be empty")
        return self._request(
            "PUT",
            f"/workspace/{workspace_id}",
            json={"name": name},
        )

    def delete_workspace(self, workspace_id: int) -> Any:
        """Delete a workspace using the documented Laravel method spoof.

        Parameters
        ----------
        workspace_id : int
            Workspace identifier to delete.

        Returns
        -------
        Any
            Raw API response.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            f"/workspace/{workspace_id}",
            params={"_method": "DELETE"},
        )

    def upload_workspace_avatar(self, workspace_id: int, avatar: str) -> Any:
        """Upload base64-encoded avatar data for a workspace.

        Parameters
        ----------
        workspace_id : int
            Workspace identifier.
        avatar : str
            Base64 image data or a data URL.

        Returns
        -------
        Any
            Raw API response containing the updated workspace.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "POST",
            f"/workspace/{workspace_id}/avatar",
            json={"avatar": avatar},
        )

    def get_workspace_roles(self) -> Any:
        """Get the paginated list of available workspace roles.

        Returns
        -------
        Any
            Raw API response containing pagination data.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request("GET", "/workspace_roles")

    def get_workspace_file_stats(self, workspace_id: int = 0) -> Any:
        """Get the file count and total size for a workspace.

        Parameters
        ----------
        workspace_id : int, default=0
            Workspace identifier, or 0 for personal storage.

        Returns
        -------
        Any
            Raw API response containing file count and size in bytes.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "GET",
            "/workspace_files",
            params={"workspaceId": workspace_id},
        )

    # =========================
    # Notification Operations
    # =========================

    def get_notifications(self, per_page: int = 10, page: int = 1) -> Any:
        """Get a page of user notifications.

        Parameters
        ----------
        per_page : int, default=10
            Number of notifications per page.
        page : int, default=1
            One-based page number.

        Returns
        -------
        Any
            Raw API response containing pagination data.

        Raises
        ------
        DrimeAPIError
            If the API request fails.
        """
        return self._request(
            "GET",
            "/notifications",
            params={"per_page": per_page, "page": page},
        )

    # Vault Operations
    # =========================

    def get_vault(self) -> Any:
        """Get user's vault information.

        The vault contains encryption-related data for secure storage.

        Returns:
            Response with 'vault' key containing:
            - id: Vault ID
            - user_id: Owner's user ID
            - salt: Encryption salt (base64 encoded)
            - check: Encryption check value (base64 encoded)
            - iv: Initialization vector
            - created_at: Creation timestamp
            - updated_at: Update timestamp

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> result = client.get_vault()
            >>> vault = result["vault"]
            >>> print(vault["id"])
        """
        endpoint = "/vault"
        return self._request("GET", endpoint)

    def get_vault_file_entries(
        self,
        folder_hash: str = "",
        page: int = 1,
        per_page: int = 50,
        order_by: str = "updated_at",
        order_dir: Literal["asc", "desc"] = "desc",
        backup: int = 0,
    ) -> Any:
        """Get file entries from the vault.

        Retrieves encrypted file entries stored in the user's vault.

        Args:
            folder_hash: Hash of the vault folder (empty string for root)
            page: Page number (default: 1)
            per_page: Number of entries per page (default: 50)
            order_by: Field to order by (default: "updated_at")
            order_dir: Order direction, "asc" or "desc" (default: "desc")
            backup: Include backup files (default: 0)

        Returns:
            Response with file entries data similar to get_file_entries,
            but for encrypted vault files. Contains:
            - pagination.data: List of encrypted file entry objects
            - Each entry includes is_encrypted=1 and vault_id

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> # List vault root
            >>> result = client.get_vault_file_entries()
            >>> # List specific folder by hash
            >>> result = client.get_vault_file_entries(folder_hash="MzQ0MzB8cGFkZA")
            >>> for entry in result.get("pagination", {}).get("data", []):
            ...     print(entry["name"])
        """
        endpoint = "/vault/file-entries"
        params: dict[str, Any] = {
            "page": page,
            "perPage": per_page,
            "orderBy": order_by,
            "orderDir": order_dir,
            "backup": backup,
        }
        # Only include folder params if a folder hash is specified
        if folder_hash:
            params["folderId"] = folder_hash
            params["pageId"] = folder_hash
        return self._request("GET", endpoint, params=params)

    def download_vault_file(
        self,
        hash_value: str,
        output_path: Path | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        timeout: int = 60,
    ) -> Path:
        """Download an encrypted file from the vault.

        Downloads encrypted files from the vault. The difference from regular
        download is that vault files use workspaceId=null and encrypted=true.

        Args:
            hash_value: Hash of the vault file to download
            output_path: Optional path where to save the file
            progress_callback: Optional callback function(bytes_downloaded, total_bytes)
            timeout: Request timeout in seconds (default: 60)

        Returns:
            Path where the file was saved

        Raises:
            DrimeAPIError: If download fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Download vault file by hash
            >>> path = client.download_vault_file("MzQ0MzF8cGFkZA")
            >>> print(f"Downloaded to: {path}")
        """
        # Vault files use workspaceId=null and encrypted=true
        endpoint = (
            f"/file-entries/download/{hash_value}?workspaceId=null&encrypted=true"
        )
        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        client = self._get_client()

        try:
            with client.stream("GET", url, timeout=timeout) as response:
                response.raise_for_status()

                # Try to extract filename from Content-Disposition header
                filename = None
                content_disp = response.headers.get("Content-Disposition", "")
                if "filename=" in content_disp:
                    # Try filename* first (RFC 5987)
                    if "filename*=" in content_disp:
                        parts = content_disp.split("filename*=")
                        if len(parts) > 1:
                            encoded = parts[1].split(";")[0].strip()
                            if "''" in encoded:
                                filename = encoded.split("''", 1)[1]
                    # Fall back to regular filename
                    elif "filename=" in content_disp:
                        parts = content_disp.split("filename=")
                        if len(parts) > 1:
                            filename = (
                                parts[1].split(";")[0].strip().strip('"').strip("'")
                            )

                # Use provided output path or generate one
                if output_path:
                    save_path = output_path
                elif filename:
                    save_path = Path(filename)
                else:
                    save_path = Path(f"vault_{hash_value}")

                # Write file content
                total_size = int(response.headers.get("Content-Length", 0))
                bytes_downloaded = 0

                with open(save_path, "wb") as f:
                    for chunk in response.iter_bytes(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                            bytes_downloaded += len(chunk)
                            if progress_callback:
                                progress_callback(bytes_downloaded, total_size)

                return save_path

        except httpx.HTTPStatusError as e:
            raise DrimeDownloadError(f"Vault download failed: {e}") from e
        except httpx.RequestError as e:
            raise DrimeNetworkError(f"Network error during vault download: {e}") from e
        except OSError as e:
            raise DrimeDownloadError(f"Failed to write vault file: {e}") from e

    def upload_vault_file(
        self,
        file_path: Path,
        encrypted_content: bytes,
        encrypted_name: str,
        name_iv: str,
        content_iv: str,
        vault_id: int,
        parent_id: int | None = None,
    ) -> Any:
        """Upload an encrypted file to the vault using presigned URL.

        The file content and filename must be encrypted client-side before calling
        this method. Uses presigned S3 URL upload to properly include the IV values
        in the file entry.

        Args:
            file_path: Original local file path (for size/extension info and
                original name)
            encrypted_content: Encrypted file content bytes
            encrypted_name: Base64 encoded encrypted filename
            name_iv: Base64 encoded IV used for filename encryption
            content_iv: Base64 encoded IV used for content encryption
            vault_id: ID of the vault
            parent_id: Optional parent folder ID in the vault

        Returns:
            Upload response data with 'status' and 'fileEntry' keys

        Raises:
            DrimeUploadError: If upload fails
            DrimeFileNotFoundError: If file doesn't exist

        Example:
            >>> from pydrime.vault_crypto import unlock_vault, encrypt_filename
            >>> vault_key = unlock_vault(password, salt, check, iv)
            >>> encrypted_name, name_iv = encrypt_filename(vault_key, "secret.txt")
            >>> # Encrypt content and get IV
            >>> client.upload_vault_file(
            ...     file_path=Path("secret.txt"),
            ...     encrypted_content=encrypted_bytes,
            ...     encrypted_name=encrypted_name,
            ...     name_iv=name_iv,
            ...     content_iv=content_iv,
            ...     vault_id=784,
            ... )
        """
        if not file_path.exists():
            raise DrimeFileNotFoundError(str(file_path))

        # Use encrypted content size
        file_size = len(encrypted_content)
        mime_type = "application/octet-stream"  # Encrypted files are binary
        extension = file_path.suffix.lstrip(".") if file_path.suffix else ""

        # Combine IVs in the format expected by the API: ",contentIv"
        # (nameIv is empty in presign, full IVs go in entries)
        vault_ivs = f",{content_iv}"

        # Step 1: Get presigned URL for vault upload
        # Use ORIGINAL filename (not encrypted) for presign
        # Format: {"filename":"original.txt","mime":"application/octet-stream",
        #   "size":...,"extension":"...","relativePath":"","workspaceId":null,
        #   "parentId":null,"isEncrypted":1,"vaultIvs":",contentIv","vaultId":...}
        presign_payload: dict[str, Any] = {
            "filename": file_path.name,  # Original filename, not encrypted
            "mime": mime_type,
            "size": file_size,
            "extension": extension,
            "relativePath": "",
            "workspaceId": None,
            "parentId": parent_id,
            "isEncrypted": 1,
            "vaultIvs": vault_ivs,
            "vaultId": vault_id,
        }

        presign_response = self._request(
            "POST",
            "/s3/simple/presign",
            json=presign_payload,
            params={"vaultId": vault_id},
        )

        presigned_url = presign_response.get("url")
        key = presign_response.get("key")

        if not presigned_url or not key:
            raise DrimeUploadError(f"Invalid presign response: {presign_response}")

        # Step 2: Upload encrypted content to S3 using presigned URL with retry
        s3_headers = {
            "Content-Type": mime_type,
            "x-amz-acl": "private",
        }

        self._s3_request_with_retry(
            method="PUT",
            url=presigned_url,
            content=encrypted_content,
            headers=s3_headers,
            context=f"S3 vault upload of {file_path.name}",
        )

        # Step 3: Create file entry with encryption info
        # Use full IVs format: "nameIv,contentIv" for entries
        entry_vault_ivs = f"{name_iv},{content_iv}"
        entry_payload: dict[str, Any] = {
            "clientMime": mime_type,
            "clientName": file_path.name,  # Original filename, not encrypted
            "filename": key.split("/")[-1],
            "size": file_size,
            "clientExtension": extension,
            "relativePath": "",
            "workspaceId": None,
            "parentId": parent_id,
            "isEncrypted": 1,
            "vaultIvs": entry_vault_ivs,
            "vaultId": vault_id,
        }

        entry_response = self._request("POST", "s3/entries", json=entry_payload)
        return entry_response

    def delete_vault_file_entries(
        self,
        entry_ids: list[int],
        delete_forever: bool = False,
    ) -> Any:
        """Delete file entries from the vault.

        Moves vault entries to trash or deletes them permanently.

        Args:
            entry_ids: List of entry IDs to delete
            delete_forever: Whether to delete permanently (default: False,
                moves to trash)

        Returns:
            Response with 'status' key

        Raises:
            DrimeAPIError: If deletion fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Move vault file to trash
            >>> client.delete_vault_file_entries([123])
            >>> # Delete vault file permanently
            >>> client.delete_vault_file_entries([123], delete_forever=True)
        """
        data = {
            "entryIds": entry_ids,
            "deleteForever": delete_forever,
        }
        return self._request("POST", "vault/delete-entries", json=data)

    def create_vault_folder(
        self,
        name: str,
        vault_id: int,
        parent_id: int | None = None,
    ) -> Any:
        """Create a folder in the vault.

        Args:
            name: Folder name (can be encrypted)
            vault_id: ID of the vault
            parent_id: Optional parent folder ID

        Returns:
            Response with 'status' and 'folder' keys

        Raises:
            DrimeAPIError: If folder creation fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> result = client.create_vault_folder("MyFolder", vault_id=784)
            >>> folder_id = result["folder"]["id"]
        """
        endpoint = "/folders"
        data: dict[str, Any] = {
            "name": name,
            "vaultId": vault_id,
        }
        if parent_id is not None:
            data["parentId"] = parent_id
        return self._request("POST", endpoint, json=data)

    # =========================
    # Helper/Alias Methods
    # =========================

    def list_files(
        self,
        parent_id: int | None = None,
        query: str | None = None,
    ) -> Any:
        """List files in a directory (convenience method).

        Args:
            parent_id: Parent folder ID (None for root)
            query: Optional search query

        Returns:
            List of file entries
        """
        parent_ids = [parent_id] if parent_id is not None else None
        return self.get_file_entries(parent_ids=parent_ids, query=query)

    def create_directory(
        self, name: str, parent_id: int | None = None, workspace_id: int = 0
    ) -> Any:
        """Create a directory (alias for create_folder).

        Args:
            name: Directory name
            parent_id: Parent folder ID (None for root)
            workspace_id: ID of the workspace (default: 0 for personal)

        Returns:
            Response with 'status' and 'folder' keys
        """
        return self.create_folder(
            name=name, parent_id=parent_id, workspace_id=workspace_id
        )

    def get_folder_by_name(
        self,
        folder_name: str,
        parent_id: int | None = None,
        case_sensitive: bool = True,
        workspace_id: int = 0,
    ) -> dict[str, Any]:
        """Get folder entry by name.

        Searches for a folder with the specified name in the given parent folder.
        If multiple folders match, returns the first one found.

        Args:
            folder_name: Name of the folder to find
            parent_id: Parent folder ID to search in (None for root)
            case_sensitive: Whether to match case-sensitively (default: True)
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            Folder entry dictionary containing id, name, hash, and other metadata

        Raises:
            DrimeNotFoundError: If folder not found
            DrimeAPIError: If API call fails

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> folder = client.get_folder_by_name("Documents")
            >>> print(folder['id'])
            480432024
        """
        from .models import FileEntriesResult

        # Search for the folder by name in the specified parent
        parent_ids: list[int] | None = [parent_id] if parent_id is not None else None

        result = self.get_file_entries(
            workspace_id=workspace_id,
            query=folder_name,
            entry_type="folder",
            parent_ids=parent_ids,
            per_page=10,  # Small limit since we only need one match
        )

        if not result or not result.get("data"):
            raise DrimeNotFoundError(
                f"Folder '{folder_name}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}"
            )

        # Parse the response
        file_entries = FileEntriesResult.from_api_response(result)

        if file_entries.is_empty:
            raise DrimeNotFoundError(
                f"Folder '{folder_name}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}"
            )

        # Find exact match (case-sensitive or case-insensitive)
        matching_folders = []
        if case_sensitive:
            matching_folders = [
                e for e in file_entries.entries if e.name == folder_name
            ]
        else:
            matching_folders = [
                e for e in file_entries.entries if e.name.lower() == folder_name.lower()
            ]

        if not matching_folders:
            # Try the opposite case sensitivity if no match found
            if case_sensitive:
                matching_folders = [
                    e
                    for e in file_entries.entries
                    if e.name.lower() == folder_name.lower()
                ]

        if not matching_folders:
            raise DrimeNotFoundError(
                f"Folder '{folder_name}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}. "
                f"Found {len(file_entries.entries)} folder(s) matching the query, "
                "but none with exact name"
            )

        # Return the first match as a dictionary
        folder = matching_folders[0]
        return {
            "id": folder.id,
            "name": folder.name,
            "hash": folder.hash,
            "type": folder.type,
            "file_size": folder.file_size,
            "parent_id": folder.parent_id,
            "created_at": folder.created_at,
            "updated_at": folder.updated_at,
            "owner": folder.owner.email if folder.owner else None,
            "public": folder.public,
            "description": folder.description,
        }

    def resolve_folder_identifier(
        self,
        identifier: str,
        parent_id: int | None = None,
        workspace_id: int = 0,
    ) -> int:
        """Resolve folder identifier (ID or name) to folder ID.

        Accepts either a numeric folder ID or a folder name and returns the
        corresponding folder ID. If a name is provided, searches in the
        specified parent folder.

        Args:
            identifier: Folder ID (numeric string) or folder name
            parent_id: Parent folder to search in if identifier is a name
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            Folder ID as integer

        Raises:
            DrimeNotFoundError: If folder not found
            DrimeAPIError: If API call fails

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Resolve by ID
            >>> folder_id = client.resolve_folder_identifier("480432024")
            >>> # Resolve by name
            >>> folder_id = client.resolve_folder_identifier("Documents")
        """
        from .utils import is_file_id

        # Check if identifier is a numeric ID
        if is_file_id(identifier):
            return int(identifier)

        # It's a folder name - search for it
        folder = self.get_folder_by_name(
            folder_name=identifier,
            parent_id=parent_id,
            case_sensitive=True,
            workspace_id=workspace_id,
        )

        folder_id: int = folder["id"]
        return folder_id

    def resolve_entry_identifier(
        self,
        identifier: str,
        parent_id: int | None = None,
        workspace_id: int = 0,
    ) -> int:
        """Resolve entry identifier (ID or name) to entry ID.

        Accepts either a numeric entry ID or an entry name (file or folder) and
        returns the corresponding entry ID. If a name is provided, searches in
        the specified parent folder.

        Args:
            identifier: Entry ID (numeric string) or entry name
            parent_id: Parent folder to search in if identifier is a name
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            Entry ID as integer

        Raises:
            DrimeNotFoundError: If entry not found
            DrimeAPIError: If API call fails

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Resolve by ID
            >>> entry_id = client.resolve_entry_identifier("480432024")
            >>> # Resolve by name
            >>> entry_id = client.resolve_entry_identifier("test1.txt")
        """
        from .models import FileEntriesResult
        from .utils import is_file_id

        # Check if identifier is a numeric ID
        if is_file_id(identifier):
            return int(identifier)

        # It's an entry name - search for it
        parent_ids: list[int] | None = [parent_id] if parent_id is not None else None

        result = self.get_file_entries(
            workspace_id=workspace_id,
            query=identifier,
            parent_ids=parent_ids,
        )

        if not result or not result.get("data"):
            raise DrimeNotFoundError(
                f"Entry '{identifier}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}"
            )

        # Parse the response
        file_entries = FileEntriesResult.from_api_response(result)

        if file_entries.is_empty:
            raise DrimeNotFoundError(
                f"Entry '{identifier}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}"
            )

        # Find exact match (case-sensitive)
        matching_entries = [e for e in file_entries.entries if e.name == identifier]

        # Try case-insensitive if no exact match
        if not matching_entries:
            matching_entries = [
                e for e in file_entries.entries if e.name.lower() == identifier.lower()
            ]

        if not matching_entries:
            raise DrimeNotFoundError(
                f"Entry '{identifier}' not found in "
                f"{'root' if parent_id is None else f'folder {parent_id}'}. "
                f"Found {len(file_entries.entries)} entry(ies) matching the query, "
                "but none with exact name"
            )

        # Return the first match
        return matching_entries[0].id

    def resolve_path_to_id(
        self,
        path: str,
        workspace_id: int = 0,
    ) -> int:
        """Resolve a path (e.g., folder/subfolder/file.txt) to entry ID.

        Supports both absolute paths (starting with /) and relative paths.
        For absolute paths, the leading slash is stripped and resolution
        starts from the root.

        Args:
            path: Path to resolve (e.g., "folder/file.txt" or "/folder/file.txt")
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            Entry ID as integer

        Raises:
            DrimeNotFoundError: If path not found
            DrimeAPIError: If API call fails

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Resolve by path
            >>> entry_id = client.resolve_path_to_id("folder/file.txt")
            >>> entry_id = client.resolve_path_to_id("/folder/file.txt")
        """
        from .models import FileEntriesResult

        # Strip leading slash for absolute paths
        path = path.lstrip("/")

        parts = path.split("/")
        current_parent: int | None = None

        # Navigate through each path component
        for i, part in enumerate(parts):
            if not part:
                continue  # Skip empty parts (e.g., double slashes)

            is_last = i == len(parts) - 1

            # Search for the entry in the current folder
            parent_ids: list[int] | None = (
                [current_parent] if current_parent is not None else None
            )
            result = self.get_file_entries(
                workspace_id=workspace_id,
                parent_ids=parent_ids,
            )

            if not result or not result.get("data"):
                raise DrimeNotFoundError(f"Path not found: {'/'.join(parts[: i + 1])}")

            file_entries = FileEntriesResult.from_api_response(result)

            # Find the matching entry (case-sensitive first)
            matching = [e for e in file_entries.entries if e.name == part]
            if not matching:
                # Try case-insensitive
                matching = [
                    e for e in file_entries.entries if e.name.lower() == part.lower()
                ]

            if not matching:
                raise DrimeNotFoundError(f"Path not found: {'/'.join(parts[: i + 1])}")

            entry = matching[0]

            if is_last:
                # Found the target entry
                return entry.id
            else:
                # This should be a folder, continue navigating
                if not entry.is_folder:
                    raise DrimeNotFoundError(
                        f"'{part}' is not a folder in path: {path}"
                    )
                current_parent = entry.id

        raise DrimeNotFoundError(f"Path not found: {path}")

    def get_folder_info(
        self,
        folder_id: int,
    ) -> dict[str, Any]:
        """Get folder information including name and metadata.

        Args:
            folder_id: ID of the folder

        Returns:
            Folder entry dictionary with name and metadata

        Raises:
            DrimeNotFoundError: If folder not found
            DrimeAPIError: If API call fails

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> folder_info = client.get_folder_info(480432024)
            >>> print(f"Name: {folder_info['name']}")
            Name: Documents
        """
        from .models import FileEntry
        from .utils import calculate_drime_hash

        # Get the folder using its hash with folder_id parameter
        # This returns the folder info in the 'folder' field of the response
        folder_hash = calculate_drime_hash(folder_id)
        result = self.get_file_entries(folder_id=folder_hash)

        if not result:
            raise DrimeNotFoundError(f"Folder with ID {folder_id} not found")

        # Check if the folder field exists in the response
        folder_data = result.get("folder")
        if folder_data and folder_data.get("id") == folder_id:
            # Parse the folder entry
            folder_entry = FileEntry.from_dict(folder_data)
            return {
                "id": folder_entry.id,
                "name": folder_entry.name,
                "hash": folder_entry.hash,
                "type": folder_entry.type,
                "file_size": folder_entry.file_size,
                "parent_id": folder_entry.parent_id,
                "created_at": folder_entry.created_at,
                "updated_at": folder_entry.updated_at,
                "owner": folder_entry.owner.email if folder_entry.owner else None,
                "public": folder_entry.public,
                "description": folder_entry.description,
            }

        raise DrimeNotFoundError(f"Folder with ID {folder_id} not found")

    # =========================
    # Notes Operations
    # =========================

    def get_notes(self) -> list[dict[str, Any]]:
        """Get all notes for the current user.

        Returns:
            List of note objects, each containing:
            - id: Note ID
            - title: Note title (may be "Note without title" if empty)
            - body: Note content (HTML formatted)
            - created_at: Creation date (format: YYYY-MM-DD)
            - updated_at: Last update timestamp (format: YYYY-MM-DD HH:MM:SS)
            - user_id: Owner's user ID
            - starred: Whether the note is starred (0 or 1)

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> notes = client.get_notes()
            >>> for note in notes:
            ...     print(f"{note['title']}: {note['body']}")
        """
        endpoint = "/notes"
        result: list[dict[str, Any]] = self._request("GET", endpoint)
        return result

    def get_note(
        self,
        note_id: int,
        workspace_id: int = 0,
    ) -> dict[str, Any]:
        """Get a single note by ID.

        Args:
            note_id: ID of the note to retrieve
            workspace_id: Workspace ID (default: 0 for personal)

        Returns:
            Response containing:
            - data: Note object with id, title, body, created_at, updated_at,
              user_id, starred
            - shared: Whether the note is shared
            - links: Share links (empty string if none)
            - collaborate: Whether collaboration is enabled
            - linkc: Collaboration link (empty string if none)
            - error: Error flag (False if successful)

        Raises:
            DrimeAPIError: If the request fails
            DrimeNotFoundError: If note not found

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> result = client.get_note(1958, workspace_id=1593)
            >>> note = result["data"]
            >>> print(f"{note['title']}: {note['body']}")
        """
        endpoint = f"/getNote/{note_id}"
        params: dict[str, Any] = {"workspaceId": workspace_id}
        result: dict[str, Any] = self._request("GET", endpoint, params=params)
        return result

    def update_note(
        self,
        note_id: int,
        title: str,
        body: str,
    ) -> dict[str, Any]:
        """Update an existing note.

        Args:
            note_id: ID of the note to update
            title: New title for the note
            body: New body content (HTML formatted)

        Returns:
            Response containing:
            - success: True if update was successful

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> result = client.update_note(
            ...     note_id=1958,
            ...     title="My Note",
            ...     body="<p>Updated content</p>",
            ... )
            >>> print(result["success"])  # True
        """
        endpoint = "/notes/update"
        data: dict[str, Any] = {
            "id": note_id,
            "title": title,
            "body": body,
        }
        result: dict[str, Any] = self._request("POST", endpoint, json=data)
        return result

    def update_note_title(
        self,
        note_id: int,
        title: str,
        token: str,
    ) -> dict[str, Any]:
        """Update only the title of an existing note.

        Args:
            note_id: ID of the note to update
            title: New title for the note
            token: Authentication token for the update

        Returns:
            Response containing:
            - success: True if update was successful

        Raises:
            DrimeAPIError: If the request fails

        Example:
            >>> client = DrimeClient(api_key="your_key")
            >>> result = client.update_note_title(
            ...     note_id=1958,
            ...     title="New Title",
            ...     token="your_token",
            ... )
            >>> print(result["success"])  # True
        """
        endpoint = "/notes/updateTitle"
        data: dict[str, Any] = {
            "id": note_id,
            "title": title,
            "token": token,
        }
        result: dict[str, Any] = self._request("POST", endpoint, json=data)
        return result

    def resolve_entries_by_pattern(
        self,
        pattern: str,
        parent_id: int | None = None,
        workspace_id: int = 0,
        entry_type: FileEntryType | None = None,
    ) -> list[FileEntry]:
        """Resolve entries matching a glob pattern.

        If the pattern contains glob characters (*, ?, [), returns all entries
        matching the pattern. Otherwise, returns entries with an exact name match.

        Args:
            pattern: Glob pattern or exact name to match
            parent_id: Parent folder to search in (None for root)
            workspace_id: Workspace ID (default: 0 for personal)
            entry_type: Filter by entry type (e.g., 'folder')

        Returns:
            List of FileEntry objects matching the pattern

        Examples:
            >>> client = DrimeClient(api_key="your_key")
            >>> # Get all .txt files
            >>> entries = client.resolve_entries_by_pattern("*.txt")
            >>> # Get entries starting with "bench"
            >>> entries = client.resolve_entries_by_pattern("bench*")
            >>> # Get exact match (no glob)
            >>> entries = client.resolve_entries_by_pattern("file.txt")
        """
        from .models import FileEntriesResult
        from .utils import glob_match, is_glob_pattern

        # Get entries in the folder
        parent_ids: list[int] | None = [parent_id] if parent_id is not None else None

        # For glob patterns, we need to get all entries and filter locally
        # For exact matches, we can use the query parameter
        if is_glob_pattern(pattern):
            # Get all entries and filter locally
            result = self.get_file_entries(
                workspace_id=workspace_id,
                parent_ids=parent_ids,
                entry_type=entry_type,
                per_page=1000,  # Get more entries for pattern matching
            )
        else:
            # Use API query for exact match (more efficient)
            result = self.get_file_entries(
                workspace_id=workspace_id,
                parent_ids=parent_ids,
                query=pattern,
                entry_type=entry_type,
            )

        if not result or not result.get("data"):
            return []

        file_entries = FileEntriesResult.from_api_response(result)

        if is_glob_pattern(pattern):
            # Filter entries by glob pattern
            return [e for e in file_entries.entries if glob_match(pattern, e.name)]
        else:
            # Return exact matches
            matching = [e for e in file_entries.entries if e.name == pattern]
            if not matching:
                # Try case-insensitive
                matching = [
                    e for e in file_entries.entries if e.name.lower() == pattern.lower()
                ]
            return matching
