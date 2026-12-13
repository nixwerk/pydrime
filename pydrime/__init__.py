"""Drime Cloud Uploader - CLI tool for uploading files to Drime Cloud."""

from .api import DrimeClient
from .integrity import IntegrityService, IntegrityStatus, IntegrityVerification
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
    DrimeUploadError,
    PostUploadVerificationError,
)
from .file_entries_manager import FileEntriesManager
from .verified_upload import VerifiedUploadResult, VerifiedUploadService
from .utils import (
    RemoteFileVerificationResult,
    calculate_drime_hash,
    decode_drime_hash,
    format_size,
    parse_iso_timestamp,
    verify_remote_files_have_users,
)

__all__ = [
    "DrimeAPIError",
    "DrimeAuthenticationError",
    "DrimeClient",
    "DrimeConfigError",
    "DrimeDownloadError",
    "DrimeFileNotFoundError",
    "DrimeInvalidResponseError",
    "DrimeNetworkError",
    "DrimeNotFoundError",
    "DrimePermissionError",
    "DrimeRateLimitError",
    "DrimeUploadError",
    "FileEntriesManager",
    "IntegrityService",
    "IntegrityStatus",
    "IntegrityVerification",
    "PostUploadVerificationError",
    "RemoteFileVerificationResult",
    "VerifiedUploadResult",
    "VerifiedUploadService",
    "calculate_drime_hash",
    "decode_drime_hash",
    "format_size",
    "parse_iso_timestamp",
    "verify_remote_files_have_users",
]
