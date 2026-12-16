"""Exceptions for Drime Cloud API client.

Exception Hierarchy
-------------------
DrimeAPIError (base exception)
├── DrimeConfigError - Configuration/setup issues
├── DrimeAuthenticationError - Authentication failures (401)
├── DrimePermissionError - Permission/authorization errors (403)
├── DrimeNotFoundError - Resource not found (404)
├── DrimeRateLimitError - Rate limit exceeded (429)
├── DrimeNetworkError - Network-related errors
├── DrimeUploadError - File upload errors
├── DrimeDownloadError - File download errors
├── DrimeInvalidResponseError - Invalid/unexpected server responses
└── DrimeFileNotFoundError - Local file not found

Usage
-----
All exceptions inherit from DrimeAPIError, so you can catch all API-related
errors with a single except clause:

    try:
        client.upload_file(path)
    except DrimeAPIError as e:
        print(f"API error: {e}")

Or catch specific exceptions for fine-grained error handling:

    try:
        client.upload_file(path)
    except DrimeAuthenticationError:
        print("Invalid API key")
    except DrimeUploadError as e:
        print(f"Upload failed: {e}")
    except DrimeAPIError as e:
        print(f"Other API error: {e}")
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit


class DrimeAPIError(Exception):
    """Base exception for all Drime API errors.

    All other Drime exceptions inherit from this class, allowing users to catch
    API errors with a single handler. HTTP metadata is retained for adapters
    that need to classify remote failures.
    """

    code = "api_error"

    def __init__(
        self,
        message: str = "",
        *,
        status_code: int | None = None,
        response_body: str | None = None,
        details: dict[str, Any] | None = None,
        retry_after: float | None = None,
        retryable: bool = False,
        required_scope: str | None = None,
        field_errors: dict[str, list[str]] | None = None,
        oauth_error: str | None = None,
        oauth_description: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body
        self.details = details
        self.retry_after = retry_after
        self.retryable = retryable
        self.required_scope = required_scope
        self.field_errors = field_errors
        self.oauth_error = oauth_error
        self.oauth_description = oauth_description
        self.code = type(self).code


class DrimeConfigError(DrimeAPIError):
    """Exception raised for configuration-related errors.

    Raised when:
    - API key is not configured
    - Configuration file is invalid
    """


class DrimeAuthenticationError(DrimeAPIError):
    """Exception raised for authentication failures.

    Raised when:
    - Invalid API key (HTTP 401)
    - Server returns HTML instead of JSON (indicates auth failure)
    """


class DrimePermissionError(DrimeAPIError):
    """Exception raised for permission/authorization errors.

    Raised when:
    - User lacks permissions for requested operation (HTTP 403)
    """


class DrimeValidationError(DrimeAPIError):
    """Exception raised when request fields fail server validation."""

    code = "validation_failed"


class DrimeOAuthError(DrimeAPIError):
    """Exception raised for OAuth protocol errors returned by Drime."""

    code = "oauth_error"


class DrimePolicyError(DrimeAPIError):
    """Exception raised when a local execution policy denies an operation."""

    code = "policy_denied"


class DrimeInteractionRequiredError(DrimeAPIError):
    """Exception raised when a command needs user input in machine mode."""

    code = "interaction_required"


class DrimeNotFoundError(DrimeAPIError):
    """Exception raised when a resource is not found.

    Raised when:
    - Requested file/folder doesn't exist (HTTP 404)
    """


class DrimeRateLimitError(DrimeAPIError):
    """Exception raised when rate limit is exceeded.

    Raised when:
    - Too many requests in a short time period (HTTP 429)
    """


class DrimeAmbiguousMutationError(DrimeAPIError):
    """The server-side outcome of a mutation could not be determined.

    Parameters
    ----------
    method : str
        HTTP method used for the request.
    endpoint : str
        API endpoint. Query strings and fragments are removed before storage.
    status_code : int or None, optional
        HTTP status received, when the ambiguity came from a server response.
    reconciliation_available : bool, optional
        Whether a caller supplied a reconciliation strategy.
    """

    code = "ambiguous_mutation"

    def __init__(
        self,
        method: str,
        endpoint: str,
        *,
        status_code: int | None = None,
        reconciliation_available: bool = False,
    ) -> None:
        parsed_endpoint = urlsplit(endpoint).path
        safe_endpoint = parsed_endpoint or "/"
        if not safe_endpoint.startswith("/"):
            safe_endpoint = f"/{safe_endpoint}"
        self.method = method.upper()
        self.endpoint = safe_endpoint
        self.reconciliation_available = reconciliation_available
        status = f" (HTTP {status_code})" if status_code is not None else ""
        message = (
            f"Outcome of {self.method} {safe_endpoint}{status} is unknown; "
            "automatic replay was not attempted."
        )
        super().__init__(
            message,
            status_code=status_code,
            details={
                "method": self.method,
                "endpoint": safe_endpoint,
                "outcome": "unknown",
                "automatic_replay": "not_attempted",
                "reconciliation_available": reconciliation_available,
            },
        )


class DrimeNetworkError(DrimeAPIError):
    """Exception raised for network-related errors.

    Raised when:
    - Connection failures
    - Timeouts
    - DNS resolution errors
    - SSL/TLS errors (certificate issues, connection reset, EOF errors)

    For SSL errors, the error message will include diagnostic hints.
    Common SSL issues include:
    - Server closing connection unexpectedly (UNEXPECTED_EOF_WHILE_READING)
    - Certificate verification failures
    - TLS version mismatches
    """


class DrimeSSLError(DrimeNetworkError):
    """Exception raised specifically for SSL/TLS errors.

    This is a subclass of DrimeNetworkError for more specific error handling.

    Raised when:
    - SSL handshake fails
    - Certificate verification fails
    - Connection reset during SSL communication
    - Unexpected EOF during SSL read (server dropped connection)

    Common causes:
    - Unstable network connection
    - Server-side rate limiting or load balancing
    - VPN or firewall interference
    - Proxy stripping SSL connections
    """


class DrimeUploadError(DrimeAPIError):
    """Exception raised for file upload errors.

    Raised when:
    - Multipart upload initialization fails
    - Upload chunk fails
    - Upload completion fails
    """


class PostUploadVerificationError(DrimeUploadError):
    """Upload succeeded, but exact-entry verification raised an error.

    Parameters
    ----------
    entry_id : int
        Exact Drime entry ID returned by the upload operation.
    local_sha256 : str
        Local SHA-256 digest calculated before upload.
    upload_response : Mapping[str, Any]
        Raw response returned by the upload operation.
    cause : BaseException
        Original error raised while requesting or interpreting verification.
    evidence_persisted : bool or None, optional
        Whether durable evidence was recorded for the uploaded entry.
    evidence_error : str or None, optional
        Generic explanation when durable evidence could not be recorded.
    """

    def __init__(
        self,
        *,
        entry_id: int,
        local_sha256: str,
        upload_response: Mapping[str, Any],
        cause: BaseException,
        evidence_persisted: bool | None = None,
        evidence_error: str | None = None,
    ) -> None:
        super().__init__(
            f"Upload succeeded for entry {entry_id}, but "
            "integrity verification request failed."
        )
        self.entry_id = entry_id
        self.local_sha256 = local_sha256
        self.upload_response = upload_response
        self.cause = cause
        self.evidence_persisted = evidence_persisted
        self.evidence_error = evidence_error


class DrimeDownloadError(DrimeAPIError):
    """Exception raised for file download errors.

    Raised when:
    - Download request fails
    - File write fails during download
    """


class DrimeInvalidResponseError(DrimeAPIError):
    """Exception raised when server returns invalid/unexpected response.

    Raised when:
    - Response is not valid JSON
    - Response has unexpected content type
    - Response structure doesn't match expected format
    """


class DrimeFileNotFoundError(DrimeAPIError):
    """Exception raised when a local file is not found.

    Raised when:
    - Attempting to upload a file that doesn't exist locally

    Attributes:
        file_path: Path to the file that was not found
    """

    def __init__(self, file_path: str):
        """Initialize exception with file path.

        Args:
            file_path: Path to the file that was not found
        """
        super().__init__(f"File not found: {file_path}")
        self.file_path = file_path
