"""Tests for the multipart benchmark adapter."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from benchmarks import benchmark_parallel_upload
from pydrime.utils import DEFAULT_CHUNK_SIZE


@pytest.mark.parametrize(
    ("chunk_size", "expected_chunk_size"),
    [(None, DEFAULT_CHUNK_SIZE), (17, 17)],
)
def test_multipart_benchmark_uses_production_client(
    tmp_path: Path, chunk_size: int | None, expected_chunk_size: int
) -> None:
    """The benchmark delegates part handling and ETag validation to DrimeClient."""
    file_path = tmp_path / "payload.bin"
    file_path.write_bytes(b"payload")
    client = Mock()
    client.upload_file_multipart.return_value = {"status": "success"}

    with patch.object(benchmark_parallel_upload, "DrimeClient", return_value=client):
        result = benchmark_parallel_upload.upload_file_multipart(
            file_path=file_path,
            api_url="https://api.example.test",
            api_key="test-key",
            relative_path="payload.bin",
            workspace_id=7,
            chunk_size=chunk_size,
        )

    assert result == {"status": "success"}
    client.upload_file_multipart.assert_called_once_with(
        file_path,
        relative_path="payload.bin",
        workspace_id=7,
        chunk_size=expected_chunk_size,
    )
    client.close.assert_called_once_with()
