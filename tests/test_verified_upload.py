"""Tests for exact-entry verified uploads."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from pydrime import (
    DrimeClient,
    IntegrityStatus,
    PostUploadVerificationError,
    VerifiedUploadResult,
    VerifiedUploadService,
)
from pydrime.exceptions import (
    DrimeAPIError,
    DrimeFileNotFoundError,
    DrimeInvalidResponseError,
)
from pydrime.hashing import sha256_file


def _client() -> Mock:
    return Mock(spec=DrimeClient)


def test_verified_upload_uses_exact_entry_without_declared_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = b"verified upload content"
    expected = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "content.bin"
    file_path.write_bytes(content)
    upload_response = {"status": "success", "fileEntry": {"id": 123}}
    client = _client()
    client.upload_file.return_value = upload_response
    client.verify_file_integrity.return_value = {
        "status": "success",
        "verified": True,
        "serverHash": expected,
    }
    hash_file = Mock(wraps=sha256_file)
    monkeypatch.setattr("pydrime.verified_upload.sha256_file", hash_file)

    result = VerifiedUploadService(client).upload_file(
        file_path,
        relative_path="remote/content.bin",
        parent_id=9,
        workspace_id=17,
        use_multipart_threshold=1024,
        chunk_size=512,
        last_modified=1712345678000,
    )

    assert isinstance(result, VerifiedUploadResult)
    assert result.entry_id == 123
    assert result.local_sha256 == expected
    assert result.upload_response is upload_response
    assert result.verification.status is IntegrityStatus.VERIFIED
    hash_file.assert_called_once_with(file_path)

    upload_kwargs = client.upload_file.call_args.kwargs
    assert upload_kwargs["file_path"] == file_path
    assert upload_kwargs["relative_path"] == "remote/content.bin"
    assert upload_kwargs["parent_id"] == 9
    assert upload_kwargs["workspace_id"] == 17
    assert upload_kwargs["use_multipart_threshold"] == 1024
    assert upload_kwargs["chunk_size"] == 512
    assert upload_kwargs["last_modified"] == 1712345678000
    assert upload_kwargs["preserve_mtime"] is True
    assert upload_kwargs["calculate_sha256"] is False
    assert "file_hash" not in upload_kwargs
    client.verify_file_integrity.assert_called_once_with(123, expected)
    client.get_file_entries.assert_not_called()
    client.delete_file_entries.assert_not_called()


@pytest.mark.parametrize(
    ("threshold", "expected_method"),
    [(100, "upload_file_simple"), (2, "upload_file_multipart")],
)
def test_verified_upload_uses_existing_simple_and_multipart_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    threshold: int,
    expected_method: str,
) -> None:
    content = b"data"
    expected = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "content.bin"
    file_path.write_bytes(content)
    response = {
        "status": "success",
        "fileEntry": {"id": 8, "file_size": len(content), "users": [{}]},
    }
    client = DrimeClient(api_key="test-key")
    simple_upload = Mock(return_value=response)
    multipart_upload = Mock(return_value=response)
    monkeypatch.setattr(client, "upload_file_simple", simple_upload)
    monkeypatch.setattr(client, "upload_file_multipart", multipart_upload)
    monkeypatch.setattr(
        client,
        "verify_file_integrity",
        Mock(return_value={"verified": True, "serverHash": expected}),
    )

    result = VerifiedUploadService(client).upload_file(
        file_path, use_multipart_threshold=threshold
    )

    assert result.verification.status is IntegrityStatus.VERIFIED
    assert client.verify_file_integrity.call_args.args == (8, expected)
    if expected_method == "upload_file_simple":
        simple_upload.assert_called_once()
        multipart_upload.assert_not_called()
    else:
        multipart_upload.assert_called_once()
        simple_upload.assert_not_called()


@pytest.mark.parametrize(
    ("response", "expected_status"),
    [
        ({"verified": False, "serverHash": "b" * 64}, IntegrityStatus.MISMATCH),
        ({"verified": True}, IntegrityStatus.UNVERIFIED),
    ],
)
def test_verified_upload_returns_semantic_negative_results_without_deletion(
    tmp_path: Path, response: object, expected_status: IntegrityStatus
) -> None:
    file_path = tmp_path / "content.bin"
    file_path.write_bytes(b"content")
    client = _client()
    client.upload_file.return_value = {"fileEntry": {"id": 7}}
    client.verify_file_integrity.return_value = response

    result = VerifiedUploadService(client).upload_file(file_path)

    assert result.verification.status is expected_status
    client.upload_file.assert_called_once()
    client.delete_file_entries.assert_not_called()


def test_verified_upload_retains_recovery_data_when_verification_raises(
    tmp_path: Path,
) -> None:
    content = b"content"
    expected = hashlib.sha256(content).hexdigest()
    file_path = tmp_path / "content.bin"
    file_path.write_bytes(content)
    upload_response = {"fileEntry": {"id": 99}}
    error = DrimeAPIError("verification request timed out")
    client = _client()
    client.upload_file.return_value = upload_response
    client.verify_file_integrity.side_effect = error

    with pytest.raises(PostUploadVerificationError) as raised:
        VerifiedUploadService(client).upload_file(file_path)

    assert raised.value.entry_id == 99
    assert raised.value.local_sha256 == expected
    assert raised.value.upload_response is upload_response
    assert raised.value.cause is error
    assert raised.value.__cause__ is error
    client.upload_file.assert_called_once()
    client.delete_file_entries.assert_not_called()


@pytest.mark.parametrize(
    "response",
    [
        None,
        {},
        {"fileEntry": None},
        {"fileEntry": {}},
        {"fileEntry": {"id": "123"}},
        {"fileEntry": {"id": True}},
        {"fileEntry": {"id": 0}},
    ],
)
def test_verified_upload_rejects_malformed_response_without_guessing_entry(
    tmp_path: Path, response: object
) -> None:
    file_path = tmp_path / "content.bin"
    file_path.write_bytes(b"content")
    client = _client()
    client.upload_file.return_value = response

    with pytest.raises(DrimeInvalidResponseError):
        VerifiedUploadService(client).upload_file(file_path)

    client.verify_file_integrity.assert_not_called()
    client.get_file_entries.assert_not_called()
    client.delete_file_entries.assert_not_called()


def test_verified_upload_uses_existing_missing_file_error(tmp_path: Path) -> None:
    client = _client()

    with pytest.raises(DrimeFileNotFoundError):
        VerifiedUploadService(client).upload_file(tmp_path / "missing.bin")

    client.upload_file.assert_not_called()
