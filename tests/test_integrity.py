"""Tests for semantic integrity response handling."""

from __future__ import annotations

import hashlib
from collections import UserDict
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from pydrime import (
    IntegrityService,
    IntegrityStatus,
    IntegrityVerification,
)
from pydrime.exceptions import DrimeAPIError
from pydrime.hashing import sha256_file
from pydrime.integrity import parse_integrity_response

EXPECTED = "a" * 64
OTHER = "b" * 64


@pytest.mark.parametrize(
    ("response", "status", "reason"),
    [
        (
            {"verified": True, "serverHash": EXPECTED},
            IntegrityStatus.VERIFIED,
            None,
        ),
        (
            {"status": "success", "verified": False, "serverHash": OTHER},
            IntegrityStatus.MISMATCH,
            None,
        ),
        (
            {"verified": True, "serverHash": OTHER},
            IntegrityStatus.UNVERIFIED,
            "verified=true but server hash differs",
        ),
        (
            {"verified": False, "serverHash": EXPECTED},
            IntegrityStatus.UNVERIFIED,
            "verified=false with matching server hash",
        ),
        (
            {"serverHash": EXPECTED},
            IntegrityStatus.UNVERIFIED,
            "missing a boolean verified field",
        ),
        (
            {"verified": "yes", "serverHash": EXPECTED},
            IntegrityStatus.UNVERIFIED,
            "missing a boolean verified field",
        ),
        (
            {"verified": True},
            IntegrityStatus.UNVERIFIED,
            "missing serverHash",
        ),
        (
            {"verified": True, "serverHash": "abc"},
            IntegrityStatus.UNVERIFIED,
            "invalid serverHash",
        ),
        (
            {"status": "error", "verified": True, "serverHash": EXPECTED},
            IntegrityStatus.UNVERIFIED,
            "non-success integrity status",
        ),
        (
            {"status": None, "verified": True, "serverHash": EXPECTED},
            IntegrityStatus.UNVERIFIED,
            "non-success integrity status",
        ),
    ],
)
def test_parse_integrity_response(
    response: object,
    status: IntegrityStatus,
    reason: str | None,
) -> None:
    result = parse_integrity_response(
        entry_id=41,
        expected_sha256=EXPECTED,
        response=response,
    )

    assert result.entry_id == 41
    assert result.status is status
    assert result.reason is None if reason is None else reason in (result.reason or "")
    assert result.verified is (status is IntegrityStatus.VERIFIED)


def test_parse_integrity_response_accepts_mapping_and_normalizes_hashes() -> None:
    expected = EXPECTED.upper()
    result = parse_integrity_response(
        entry_id=41,
        expected_sha256=expected,
        response=UserDict({"verified": True, "serverHash": expected}),
    )

    assert result.status is IntegrityStatus.VERIFIED
    assert result.expected_sha256 == EXPECTED
    assert result.server_sha256 == EXPECTED


def test_parse_integrity_response_non_object_is_unverified() -> None:
    result = parse_integrity_response(
        entry_id=41,
        expected_sha256=EXPECTED,
        response=[{"verified": True, "serverHash": EXPECTED}],
    )

    assert result.status is IntegrityStatus.UNVERIFIED
    assert result.server_sha256 is None
    assert result.reason == "integrity response is not an object"


@pytest.mark.parametrize("expected", ["", "a" * 63, "g" * 64])
def test_parse_integrity_response_rejects_invalid_expected_hash(expected: str) -> None:
    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        parse_integrity_response(
            entry_id=41,
            expected_sha256=expected,
            response={},
        )


def test_integrity_verification_is_immutable() -> None:
    result = IntegrityVerification(
        entry_id=41,
        expected_sha256=EXPECTED,
        server_sha256=EXPECTED,
        status=IntegrityStatus.VERIFIED,
    )

    with pytest.raises(FrozenInstanceError):
        result.entry_id = 42  # type: ignore[misc]


def test_integrity_service_calls_raw_client_once_and_parses_response() -> None:
    client = Mock()
    client.verify_file_integrity.return_value = {
        "verified": True,
        "serverHash": EXPECTED,
    }
    service = IntegrityService(client)

    result = service.verify_entry(41, EXPECTED)

    client.verify_file_integrity.assert_called_once_with(41, EXPECTED)
    assert result.status is IntegrityStatus.VERIFIED


def test_integrity_service_verifies_file_once(tmp_path, monkeypatch):
    content = b"verified local content"
    expected = hashlib.sha256(content).hexdigest()
    path = tmp_path / "content.bin"
    path.write_bytes(content)
    client = Mock()
    client.verify_file_integrity.return_value = {
        "verified": True,
        "serverHash": expected,
    }
    hash_file = Mock(wraps=sha256_file)
    monkeypatch.setattr("pydrime.integrity.sha256_file", hash_file)

    result = IntegrityService(client).verify_file(41, path)

    hash_file.assert_called_once_with(path)
    client.verify_file_integrity.assert_called_once_with(41, expected)
    assert result.status is IntegrityStatus.VERIFIED


def test_integrity_service_propagates_local_file_errors(tmp_path, monkeypatch):
    client = Mock()
    error = OSError("read failed")
    monkeypatch.setattr("pydrime.integrity.sha256_file", Mock(side_effect=error))

    with pytest.raises(OSError) as raised:
        IntegrityService(client).verify_file(41, tmp_path / "content.bin")

    assert raised.value is error
    client.verify_file_integrity.assert_not_called()


def test_integrity_service_returns_mismatch_and_unverified_results() -> None:
    client = Mock()
    service = IntegrityService(client)

    client.verify_file_integrity.return_value = {
        "verified": False,
        "serverHash": OTHER,
    }
    mismatch = service.verify_entry(41, EXPECTED)
    assert mismatch.status is IntegrityStatus.MISMATCH

    client.verify_file_integrity.return_value = {"verified": True}
    unverified = service.verify_entry(41, EXPECTED)
    assert unverified.status is IntegrityStatus.UNVERIFIED
    assert unverified.reason == "integrity response is missing serverHash"


def test_integrity_service_propagates_api_errors_unchanged() -> None:
    client = Mock()
    error = DrimeAPIError("request failed")
    client.verify_file_integrity.side_effect = error
    service = IntegrityService(client)

    with pytest.raises(DrimeAPIError) as raised:
        service.verify_entry(41, EXPECTED)

    assert raised.value is error


def test_integrity_service_rejects_invalid_expected_hash() -> None:
    client = Mock()
    service = IntegrityService(client)

    with pytest.raises(ValueError, match="64 hexadecimal characters"):
        service.verify_entry(41, "invalid")
