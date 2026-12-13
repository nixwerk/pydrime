"""Tests for shared local SHA-256 helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from pydrime.hashing import DEFAULT_HASH_CHUNK_SIZE, sha256_file, validate_sha256


def test_sha256_file_handles_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty"
    path.write_bytes(b"")

    assert sha256_file(path) == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_sha256_file_handles_small_known_vector(tmp_path: Path) -> None:
    path = tmp_path / "abc"
    path.write_bytes(b"abc")

    assert sha256_file(path) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_sha256_file_streams_multiple_chunks(tmp_path: Path) -> None:
    path = tmp_path / "multi-chunk"
    content = b"multi-chunk-content"
    path.write_bytes(content)

    assert sha256_file(path, chunk_size=4) == hashlib.sha256(content).hexdigest()
    assert DEFAULT_HASH_CHUNK_SIZE == 1024 * 1024


def test_validate_sha256_normalizes_uppercase() -> None:
    assert validate_sha256("A" * 64) == "a" * 64


@pytest.mark.parametrize("value", ["a" * 63, "a" * 65, "g" * 64])
def test_validate_sha256_rejects_invalid_values(value: str) -> None:
    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        validate_sha256(value)


def test_sha256_file_propagates_missing_file_error(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        sha256_file(tmp_path / "missing")


@pytest.mark.parametrize("chunk_size", [0, -1])
def test_sha256_file_rejects_non_positive_chunk_size(
    tmp_path: Path, chunk_size: int
) -> None:
    path = tmp_path / "content"
    path.write_bytes(b"content")

    with pytest.raises(ValueError, match="chunk_size must be positive"):
        sha256_file(path, chunk_size=chunk_size)
