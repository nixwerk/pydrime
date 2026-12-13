"""Semantic interpretation of Drime exact-entry integrity responses."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .api import DrimeClient, _validate_sha256
from .hashing import sha256_file


class IntegrityStatus(str, Enum):
    """Semantic outcome of an exact-entry integrity check."""

    VERIFIED = "verified"
    MISMATCH = "mismatch"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class IntegrityVerification:
    """Result of interpreting an exact-entry integrity response.

    Parameters
    ----------
    entry_id : int
        Drime file-entry identifier.
    expected_sha256 : str
        Validated, lowercase expected SHA-256 digest.
    server_sha256 : str or None
        Validated, lowercase server digest when the response supplied one.
    status : IntegrityStatus
        Semantic integrity outcome.
    reason : str or None, optional
        Stable explanation when the response cannot establish a result.
    """

    entry_id: int
    expected_sha256: str
    server_sha256: str | None
    status: IntegrityStatus
    reason: str | None = None

    @property
    def verified(self) -> bool:
        """Return whether the exact-entry integrity check was verified."""
        return self.status is IntegrityStatus.VERIFIED


def parse_integrity_response(
    *,
    entry_id: int,
    expected_sha256: str,
    response: object,
) -> IntegrityVerification:
    """Interpret a raw Drime integrity response without trusting malformed data.

    Parameters
    ----------
    entry_id : int
        Drime file-entry identifier.
    expected_sha256 : str
        Expected hexadecimal SHA-256 digest.
    response : object
        Raw response returned by the Drime API.

    Returns
    -------
    IntegrityVerification
        Fail-closed semantic interpretation of the response.

    Raises
    ------
    ValueError
        If ``expected_sha256`` is not a valid SHA-256 digest.
    """
    _validate_sha256(expected_sha256)
    expected = expected_sha256.casefold()

    if not isinstance(response, Mapping):
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="integrity response is not an object",
        )

    if "status" in response and response["status"] != "success":
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="Drime returned a non-success integrity status",
        )

    verified = response.get("verified")
    if type(verified) is not bool:
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="integrity response is missing a boolean verified field",
        )

    server_hash = response.get("serverHash")
    if not isinstance(server_hash, str):
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="integrity response is missing serverHash",
        )

    try:
        _validate_sha256(server_hash)
    except ValueError:
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=None,
            status=IntegrityStatus.UNVERIFIED,
            reason="integrity response contains an invalid serverHash",
        )

    server = server_hash.casefold()
    if verified:
        if server == expected:
            return IntegrityVerification(
                entry_id=entry_id,
                expected_sha256=expected,
                server_sha256=server,
                status=IntegrityStatus.VERIFIED,
            )
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=server,
            status=IntegrityStatus.UNVERIFIED,
            reason=(
                "inconsistent integrity response: "
                "verified=true but server hash differs"
            ),
        )

    if server == expected:
        return IntegrityVerification(
            entry_id=entry_id,
            expected_sha256=expected,
            server_sha256=server,
            status=IntegrityStatus.UNVERIFIED,
            reason=(
                "inconsistent integrity response: "
                "verified=false with matching server hash"
            ),
        )

    return IntegrityVerification(
        entry_id=entry_id,
        expected_sha256=expected,
        server_sha256=server,
        status=IntegrityStatus.MISMATCH,
    )


class IntegrityService:
    """Provide semantic integrity results above the raw Drime client."""

    def __init__(self, client: DrimeClient) -> None:
        """Initialize the service with a raw Drime client."""
        self._client = client

    def verify_entry(
        self,
        entry_id: int,
        expected_sha256: str,
    ) -> IntegrityVerification:
        """Verify one exact entry against an expected SHA-256 digest.

        Parameters
        ----------
        entry_id : int
            Drime file-entry identifier.
        expected_sha256 : str
            Expected hexadecimal SHA-256 digest.

        Returns
        -------
        IntegrityVerification
            Semantic interpretation of the raw integrity response.

        Raises
        ------
        ValueError
            If ``expected_sha256`` is not a valid SHA-256 digest.
        DrimeAPIError
            Propagated unchanged when the raw client request fails.
        """
        response = self._client.verify_file_integrity(entry_id, expected_sha256)
        return parse_integrity_response(
            entry_id=entry_id,
            expected_sha256=expected_sha256,
            response=response,
        )

    def verify_file(self, entry_id: int, path: Path) -> IntegrityVerification:
        """Verify one exact entry against the SHA-256 of a local file.

        Parameters
        ----------
        entry_id : int
            Drime file-entry identifier.
        path : Path
            Local file whose bytes are the expected content.

        Returns
        -------
        IntegrityVerification
            Semantic interpretation of the raw integrity response.

        Raises
        ------
        OSError
            If the local file cannot be opened or read.
        ValueError
            If the calculated digest is invalid.
        DrimeAPIError
            Propagated unchanged when the raw client request fails.
        """
        return self.verify_entry(entry_id, sha256_file(path))
