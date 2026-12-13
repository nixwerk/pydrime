"""Multipart upload completion and resumability regressions."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from pydrime.api import DrimeClient
from pydrime.exceptions import DrimeUploadError


@pytest.fixture(autouse=True)
def isolate_multipart_state(tmp_path, monkeypatch):
    """Keep multipart session state inside each test's temporary directory."""
    monkeypatch.setattr("pydrime.api.MULTIPART_STATE_DIR", tmp_path / "multipart")


class TestMultipartUploadContract:
    """Regression tests for the multipart upload HTTP contract."""

    @staticmethod
    def _response(etag: str | None = None) -> Mock:
        response = Mock()
        response.headers = {} if etag is None else {"ETag": etag}
        return response

    @staticmethod
    def _client(file_path, part_count: int, s3_responses: list[Mock]) -> DrimeClient:
        client = DrimeClient(api_key="test_key")
        client._detect_mime_type = Mock(return_value="application/octet-stream")
        client._request = Mock(
            side_effect=[
                {"uploadId": "upload-1", "key": "remote-key"},
                {
                    "urls": [
                        {"partNumber": part, "url": f"https://s3.test/{part}"}
                        for part in range(1, part_count + 1)
                    ]
                },
                {},
                {"status": "success"},
            ]
        )
        client._s3_request_with_retry = Mock(side_effect=s3_responses)
        return client

    def test_multipart_50mib_completion_quotes_etags_and_sorts_parts(self, tmp_path):
        file_path = tmp_path / "payload.bin"
        with file_path.open("wb") as file:
            file.truncate(50 * 1024 * 1024)

        client = self._client(
            file_path,
            part_count=2,
            s3_responses=[
                self._response("part-one"),
                self._response('"part-two"'),
            ],
        )
        client.upload_file_multipart(
            file_path,
            relative_path="payload.bin",
            chunk_size=25 * 1024 * 1024,
        )

        complete_call = next(
            call
            for call in client._request.call_args_list
            if call.args[1] == "/s3/multipart/complete"
        )
        assert complete_call.kwargs["json"] == {
            "key": "remote-key",
            "uploadId": "upload-1",
            "parts": [
                {"PartNumber": 1, "ETag": '"part-one"'},
                {"PartNumber": 2, "ETag": '"part-two"'},
            ],
        }

    @pytest.mark.parametrize(
        "etag",
        [None, "", '""', '"unterminated', 'embedded"quote', '"double"quote"'],
    )
    def test_missing_or_malformed_etag_keeps_recoverable_session(self, tmp_path, etag):
        file_path = tmp_path / "payload.bin"
        file_path.write_bytes(b"x")
        client = self._client(
            file_path,
            part_count=1,
            s3_responses=[self._response(etag)],
        )

        with pytest.raises(DrimeUploadError, match="part 1 returned"):
            client.upload_file_multipart(file_path, chunk_size=1)

        paths = [call.args[1] for call in client._request.call_args_list]
        assert "/s3/multipart/complete" not in paths
        assert "/s3/multipart/abort" not in paths
        assert len(list((tmp_path / "multipart").glob("*.json"))) == 1

    def test_state_write_failure_aborts_and_preserves_primary_error(
        self, tmp_path, monkeypatch
    ):
        file_path = tmp_path / "payload.bin"
        file_path.write_bytes(b"x")
        client = DrimeClient(api_key="test_key")
        client._detect_mime_type = Mock(return_value="application/octet-stream")

        def request(method, path, **kwargs):
            if path == "/s3/multipart/create":
                return {"uploadId": "upload-1", "key": "remote-key"}
            if path == "/s3/multipart/abort":
                raise RuntimeError("abort failure")
            raise AssertionError(f"Unexpected API path: {path}")

        client._request = Mock(side_effect=request)
        monkeypatch.setattr(
            "pydrime.api._save_multipart_state",
            Mock(side_effect=RuntimeError("state write failure")),
        )

        with pytest.raises(DrimeUploadError) as exc_info:
            client.upload_file_multipart(file_path, chunk_size=1)

        assert "state write failure" in str(exc_info.value)
        assert "abort failure" not in str(exc_info.value)
        paths = [call.args[1] for call in client._request.call_args_list]
        assert paths == ["/s3/multipart/create", "/s3/multipart/abort"]

    def test_resume_uses_remote_parts_and_seeks_to_missing_offsets(self, tmp_path):
        file_path = tmp_path / "payload.bin"
        file_path.write_bytes(b"abcdefghij")
        client = DrimeClient(api_key="test_key")
        client._detect_mime_type = Mock(return_value="application/octet-stream")
        client._request = Mock(
            side_effect=[
                {"uploadId": "upload-1", "key": "remote-key"},
                {
                    "urls": [
                        {"partNumber": part, "url": f"https://s3.test/{part}"}
                        for part in (1, 2, 3)
                    ]
                },
            ]
        )
        client._s3_request_with_retry = Mock(
            side_effect=[self._response("first-part"), DrimeUploadError("interrupted")]
        )

        with pytest.raises(DrimeUploadError, match="interrupted"):
            client.upload_file_multipart(file_path, chunk_size=4)

        first_paths = [call.args[1] for call in client._request.call_args_list]
        assert "/s3/multipart/abort" not in first_paths
        assert len(list((tmp_path / "multipart").glob("*.json"))) == 1

        client._request = Mock(
            side_effect=[
                {
                    "parts": [
                        {
                            "PartNumber": 1,
                            "ETag": '"existing-part"',
                            "Size": 4,
                        }
                    ]
                },
                {
                    "urls": [
                        {"partNumber": 2, "url": "https://s3.test/2"},
                        {"partNumber": 3, "url": "https://s3.test/3"},
                    ]
                },
                {},
                {"status": "success", "fileEntry": {"id": 123}},
            ]
        )
        client._s3_request_with_retry = Mock(
            side_effect=[self._response("second-part"), self._response("third-part")]
        )

        result = client.upload_file_multipart(file_path, chunk_size=4)

        assert result["fileEntry"]["id"] == 123
        get_parts_call, sign_call, complete_call, _ = client._request.call_args_list
        assert get_parts_call.args[1] == "/s3/multipart/get-uploaded-parts"
        assert sign_call.kwargs["json"]["partNumbers"] == [2, 3]
        assert [
            call.kwargs["content"]
            for call in client._s3_request_with_retry.call_args_list
        ] == [b"efgh", b"ij"]
        assert complete_call.kwargs["json"]["parts"] == [
            {"PartNumber": 1, "ETag": '"existing-part"'},
            {"PartNumber": 2, "ETag": '"second-part"'},
            {"PartNumber": 3, "ETag": '"third-part"'},
        ]
        assert not list((tmp_path / "multipart").glob("*.json"))

    def test_changed_file_identity_starts_a_new_session(self, tmp_path):
        file_path = tmp_path / "payload.bin"
        file_path.write_bytes(b"abcdefgh")
        client = DrimeClient(api_key="test_key")
        client._detect_mime_type = Mock(return_value="application/octet-stream")
        client._request = Mock(
            side_effect=[
                {"uploadId": "old-upload", "key": "old-key"},
                {
                    "urls": [
                        {"partNumber": 1, "url": "https://s3.test/1"},
                        {"partNumber": 2, "url": "https://s3.test/2"},
                    ]
                },
            ]
        )
        client._s3_request_with_retry = Mock(side_effect=[RuntimeError("interrupted")])

        with pytest.raises(DrimeUploadError, match="interrupted"):
            client.upload_file_multipart(file_path, chunk_size=4)
        old_state = next((tmp_path / "multipart").glob("*.json"))
        file_path.write_bytes(b"different-size")

        client._request = Mock(
            side_effect=[
                {"uploadId": "new-upload", "key": "new-key"},
                {
                    "urls": [
                        {"partNumber": part, "url": f"https://s3.test/{part}"}
                        for part in (1, 2, 3, 4)
                    ]
                },
                {},
                {"status": "success"},
            ]
        )
        client._s3_request_with_retry = Mock(
            side_effect=[self._response(f"part-{part}") for part in (1, 2, 3, 4)]
        )

        client.upload_file_multipart(file_path, chunk_size=4)

        paths = [call.args[1] for call in client._request.call_args_list]
        assert paths == [
            "/s3/multipart/create",
            "/s3/multipart/batch-sign-part-urls",
            "/s3/multipart/complete",
            "/s3/entries",
        ]
        assert client._request.call_args_list[0].kwargs["json"]["size"] == 14
        assert old_state.exists()
        assert len(list((tmp_path / "multipart").glob("*.json"))) == 1

    def test_completed_session_retries_entry_registration(self, tmp_path):
        file_path = tmp_path / "payload.bin"
        file_path.write_bytes(b"x")
        client = DrimeClient(api_key="test_key")
        client._detect_mime_type = Mock(return_value="application/octet-stream")
        client._request = Mock(
            side_effect=[
                {"uploadId": "upload-1", "key": "remote-key"},
                {"urls": [{"partNumber": 1, "url": "https://s3.test/1"}]},
                {},
                RuntimeError("registration interrupted"),
            ]
        )
        client._s3_request_with_retry = Mock(return_value=self._response("part-one"))

        with pytest.raises(DrimeUploadError, match="registration interrupted"):
            client.upload_file_multipart(file_path, chunk_size=1)

        client._request = Mock(return_value={"status": "success"})
        result = client.upload_file_multipart(file_path, chunk_size=1)

        assert result == {"status": "success"}
        assert [call.args[1] for call in client._request.call_args_list] == [
            "/s3/entries"
        ]
        assert not list((tmp_path / "multipart").glob("*.json"))
