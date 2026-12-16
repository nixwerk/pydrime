"""Offline tests for request replay policy and ambiguity handling."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock, patch

import httpx
import pytest

from pydrime.api import DrimeClient, _parse_retry_after
from pydrime.api_contract import load_api_contracts
from pydrime.exceptions import DrimeAmbiguousMutationError
from pydrime.transport import (
    ReconciliationResult,
    ReplaySafety,
    ReplaySafetyRegistry,
)


def _response(status_code: int, endpoint: str) -> httpx.Response:
    request = httpx.Request("POST", f"https://api.drime.cloud{endpoint}")
    return httpx.Response(
        status_code,
        json={"message": "temporary failure"},
        request=request,
    )


def test_contract_registry_resolves_method_and_path_not_just_http_verb() -> None:
    registry = ReplaySafetyRegistry(load_api_contracts())

    assert registry.resolve("GET", "/users/me") is ReplaySafety.SAFE
    assert registry.resolve("POST", "/file-entries/hash/check") is ReplaySafety.SAFE
    assert registry.resolve("POST", "/s3/entries") is ReplaySafety.CONDITIONAL
    assert registry.resolve("PUT", "/file-entries/42") is ReplaySafety.IDEMPOTENT
    assert registry.resolve("GET", "/not-in-contract") is ReplaySafety.UNSAFE


def test_contract_safe_route_retries_without_an_override() -> None:
    successful = httpx.Response(
        200,
        json={"userId": 12},
        request=httpx.Request("GET", "https://api.drime.cloud/users/me"),
    )
    request = Mock(side_effect=[httpx.ConnectError("connection reset"), successful])
    client = DrimeClient(api_key="test-token", max_retries=1)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        patch("time.sleep", return_value=None),
    ):
        result = client._request("GET", "/users/me")

    assert result == {"userId": 12}
    assert request.call_count == 2


def test_conditional_contract_route_does_not_replay_without_reconciliation() -> None:
    request = Mock(side_effect=httpx.ConnectError("connection reset"))
    client = DrimeClient(api_key="test-token", max_retries=3)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        pytest.raises(DrimeAmbiguousMutationError) as exc_info,
    ):
        client._request("POST", "/s3/entries", json={}, _skip_local_policy=True)

    assert request.call_count == 1
    assert exc_info.value.reconciliation_available is False


def test_method_override_uses_effective_contract_method_in_ambiguity() -> None:
    request = Mock(side_effect=httpx.ConnectError("connection reset"))
    client = DrimeClient(api_key="test-token", max_retries=2)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        pytest.raises(DrimeAmbiguousMutationError) as exc_info,
    ):
        client._request(
            "POST",
            "/workspace/17",
            params={"_method": "DELETE"},
            json={},
            _skip_local_policy=True,
        )

    assert request.call_count == 1
    assert request.call_args.args[0] == "POST"
    assert exc_info.value.method == "DELETE"


def test_unsafe_post_transport_failure_is_not_replayed_or_leaked() -> None:
    request = Mock(side_effect=httpx.ConnectError("connection reset"))
    client = DrimeClient(api_key="test-token", max_retries=3)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        pytest.raises(DrimeAmbiguousMutationError) as exc_info,
    ):
        client._request(
            "POST",
            "/write?token=secret-token&X-Amz-Signature=signed-value",
            replay_safety=ReplaySafety.UNSAFE,
            json={"credential": "secret-token"},
            _skip_local_policy=True,
        )

    error = exc_info.value
    assert request.call_count == 1
    assert error.code == "ambiguous_mutation"
    assert error.status_code is None
    assert error.endpoint == "/write"
    assert "secret-token" not in str(error)
    assert "signed-value" not in repr(error.details)
    assert error.details["outcome"] == "unknown"
    assert error.details["automatic_replay"] == "not_attempted"


def test_unsafe_post_5xx_is_ambiguous_and_not_replayed() -> None:
    request = Mock(return_value=_response(503, "/write"))
    client = DrimeClient(api_key="test-token", max_retries=3)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        pytest.raises(DrimeAmbiguousMutationError) as exc_info,
    ):
        client._request(
            "POST",
            "/write",
            replay_safety=ReplaySafety.UNSAFE,
            _skip_local_policy=True,
        )

    assert request.call_count == 1
    assert exc_info.value.status_code == 503
    assert "automatic replay was not attempted" in str(exc_info.value)


def test_conditional_mutation_reconciles_before_retrying() -> None:
    successful = httpx.Response(
        200,
        json={"entryId": 21},
        request=httpx.Request("POST", "https://api.drime.cloud/register"),
    )
    request = Mock(side_effect=[httpx.ConnectError("connection reset"), successful])
    reconcile = Mock(return_value=ReconciliationResult(retry_safe=True))
    client = DrimeClient(api_key="test-token", max_retries=1)

    with (
        patch("pydrime.api.httpx.Client.request", request),
        patch("time.sleep", return_value=None),
    ):
        result = client._request(
            "POST",
            "/register",
            replay_safety=ReplaySafety.CONDITIONAL,
            reconcile=reconcile,
            _skip_local_policy=True,
        )

    assert result == {"entryId": 21}
    assert request.call_count == 2
    reconcile.assert_called_once()
    ambiguous = reconcile.call_args.args[0]
    assert isinstance(ambiguous, DrimeAmbiguousMutationError)
    assert ambiguous.reconciliation_available is True


def test_conditional_mutation_returns_reconciled_result_without_replay() -> None:
    request = Mock(side_effect=httpx.ConnectError("connection reset"))
    reconcile = Mock(
        return_value=ReconciliationResult(
            retry_safe=False,
            response={"entryId": 21},
        )
    )
    client = DrimeClient(api_key="test-token", max_retries=1)

    with patch("pydrime.api.httpx.Client.request", request):
        result = client._request(
            "POST",
            "/register",
            replay_safety=ReplaySafety.CONDITIONAL,
            reconcile=reconcile,
            _skip_local_policy=True,
        )

    assert result == {"entryId": 21}
    assert request.call_count == 1
    reconcile.assert_called_once()


def test_retry_after_parses_and_caps_delta_seconds_and_http_dates() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    assert _parse_retry_after("2.5", now=now) == 2.5
    assert _parse_retry_after("9999", now=now) == 300.0
    assert _parse_retry_after("-5", now=now) == 0.0
    assert _parse_retry_after("NaN", now=now) is None
    assert _parse_retry_after("Thu, 01 Jan 2026 00:00:10 GMT", now=now) == 10.0
    assert _parse_retry_after("Wed, 31 Dec 2025 23:59:50 GMT", now=now) == 0.0
    assert _parse_retry_after("not a date", now=now) is None
