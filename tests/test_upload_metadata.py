"""Upload metadata preservation tests."""

import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from pydrime.api import DrimeClient, _calculate_file_sha256
from pydrime.cli.adapters import _DrimeClientAdapter
from pydrime.exceptions import DrimeUploadError


def test_direct_upload_sends_default_mtime_and_optional_sha256(tmp_path: Path) -> None:
    file_path = tmp_path / "direct.bin"
    content = b"direct upload"
    file_path.write_bytes(content)
    expected_mtime = int(file_path.stat().st_mtime * 1000)
    expected_hash = hashlib.sha256(content).hexdigest()
    client = DrimeClient(api_key="test-token")
    client._detect_mime_type = Mock(return_value="application/octet-stream")
    client._request = Mock(return_value={"status": "success"})

    client.upload_file_simple(file_path, file_hash=expected_hash)

    request = client._request.call_args
    assert request.args == ("POST", "/uploads")
    assert request.kwargs["data"] == {
        "relativePath": "direct.bin",
        "workspaceId": "0",
        "lastModified": str(expected_mtime),
        "fileHash": expected_hash,
    }


def test_direct_upload_can_disable_default_mtime(tmp_path: Path) -> None:
    file_path = tmp_path / "without-mtime.bin"
    file_path.write_bytes(b"payload")
    client = DrimeClient(api_key="test-token")
    client._detect_mime_type = Mock(return_value="application/octet-stream")
    client._request = Mock(return_value={"status": "success"})

    client.upload_file_simple(file_path, preserve_mtime=False)

    assert "lastModified" not in client._request.call_args.kwargs["data"]


def test_multipart_registration_sends_upload_metadata(
    tmp_path: Path, monkeypatch
) -> None:
    file_path = tmp_path / "multipart.bin"
    file_path.write_bytes(b"data")
    digest = hashlib.sha256(b"data").hexdigest()
    client = DrimeClient(api_key="test-token")
    client._detect_mime_type = Mock(return_value="application/octet-stream")
    client._request = Mock(
        side_effect=[
            {"uploadId": "upload-1", "key": "remote/multipart.bin"},
            {"urls": [{"partNumber": 1, "url": "https://s3.test/part"}]},
            {},
            {"status": "success"},
        ]
    )
    s3_response = Mock()
    s3_response.headers = {"ETag": "part-1"}
    client._s3_request_with_retry = Mock(return_value=s3_response)
    monkeypatch.setattr("pydrime.api.MULTIPART_STATE_DIR", tmp_path / "state")

    client.upload_file_multipart(
        file_path,
        chunk_size=4,
        last_modified=1712345678000,
        file_hash=digest,
        preserve_mtime=False,
    )

    registration = client._request.call_args
    assert registration.args == ("POST", "/s3/entries")
    assert registration.kwargs["json"]["lastModified"] == 1712345678000
    assert registration.kwargs["json"]["fileHash"] == digest


def test_presigned_upload_sends_metadata_to_entry_registration(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "presigned.bin"
    content = b"presigned upload"
    file_path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    client = DrimeClient(api_key="test-token")
    client._detect_mime_type = Mock(return_value="application/octet-stream")
    client._request = Mock(
        side_effect=[
            {"url": "https://s3.test/upload", "key": "remote/presigned.bin"},
            {"status": "success"},
        ]
    )
    client._s3_request_with_retry = Mock()

    client.upload_file_presign(
        file_path,
        last_modified=1712345678000,
        file_hash=digest,
        preserve_mtime=False,
    )

    presign, registration = client._request.call_args_list
    assert "lastModified" not in presign.kwargs["json"]
    assert "fileHash" not in presign.kwargs["json"]
    assert registration.kwargs["json"]["lastModified"] == 1712345678000
    assert registration.kwargs["json"]["fileHash"] == digest


def test_sync_upload_preserves_mtime_without_declaring_sha256(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "sync.bin"
    file_path.write_bytes(b"sync upload")
    expected_mtime = int(file_path.stat().st_mtime * 1000)
    client = DrimeClient(api_key="test-token")
    client._detect_mime_type = Mock(return_value="application/octet-stream")
    client._request = Mock(
        return_value={
            "fileEntry": {"file_size": file_path.stat().st_size, "users": [{}]}
        }
    )
    adapter = _DrimeClientAdapter(client)

    adapter.upload_file(file_path, relative_path="sync.bin")

    request = client._request.call_args
    assert request.kwargs["data"]["lastModified"] == str(expected_mtime)
    assert "fileHash" not in request.kwargs["data"]


def test_calculate_file_sha256_translates_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = OSError("read failed")
    monkeypatch.setattr("pydrime.api.sha256_file", Mock(side_effect=error))

    with pytest.raises(DrimeUploadError, match="Could not calculate SHA-256") as raised:
        _calculate_file_sha256(tmp_path / "file.bin")

    assert raised.value.__cause__ is error
