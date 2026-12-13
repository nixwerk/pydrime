"""Shared local SHA-256 helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path

DEFAULT_HASH_CHUNK_SIZE = 1024 * 1024


def validate_sha256(value: str) -> str:
    """Validate and normalize a hexadecimal SHA-256 digest.

    Parameters
    ----------
    value : str
        Candidate SHA-256 digest.

    Returns
    -------
    str
        The digest normalized to lowercase.

    Raises
    ------
    ValueError
        If ``value`` is not exactly 64 hexadecimal characters.
    """
    if len(value) != 64 or any(
        character not in "0123456789abcdefABCDEF" for character in value
    ):
        raise ValueError(
            "SHA-256 digest must contain exactly 64 hexadecimal characters"
        )
    return value.lower()


def sha256_file(
    path: Path,
    *,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
) -> str:
    """Stream a local file and return its lowercase SHA-256 digest.

    Parameters
    ----------
    path : Path
        Local file to hash.
    chunk_size : int, default=DEFAULT_HASH_CHUNK_SIZE
        Number of bytes to read per iteration. Must be positive.

    Returns
    -------
    str
        Lowercase SHA-256 digest of the file contents.

    Raises
    ------
    OSError
        If the file cannot be opened or read.
    ValueError
        If ``chunk_size`` is not positive.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()
