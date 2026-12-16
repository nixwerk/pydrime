"""Load and validate the checked-in Drime API contract inventory."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

ReplaySafetyValue = Literal["safe", "idempotent", "conditional", "unsafe"]
VerificationStatus = Literal["verified", "unverified", "drift"]
CoverageStatus = Literal["supported", "unsupported", "private", "unresolved"]

_OPERATION_ID = re.compile(r"^[a-z][a-z0-9]*(?:[._][a-z0-9]+)*$")
_METHODS = frozenset({"DELETE", "GET", "HEAD", "PATCH", "POST", "PUT"})
_REPLAY_SAFETY: frozenset[ReplaySafetyValue] = frozenset(
    {"conditional", "idempotent", "safe", "unsafe"}
)
_VERIFICATION_STATUSES: frozenset[VerificationStatus] = frozenset(
    {"drift", "unverified", "verified"}
)
_COVERAGE_STATUSES: frozenset[CoverageStatus] = frozenset(
    {"private", "supported", "unresolved", "unsupported"}
)
_REQUIRED_FIELDS = frozenset(
    {
        "cli_paths",
        "method",
        "operation_id",
        "path",
        "policy_actions",
        "replay_safety",
        "scopes",
        "sdk_methods",
        "source_url",
        "verification_status",
        "verified_at",
    }
)

_CANDIDATE_FIELDS = frozenset(
    {
        "candidate_id",
        "cli_paths",
        "documented_endpoints",
        "evidence_urls",
        "feature",
        "notes",
        "sdk_methods",
        "status",
        "supported_by",
        "verified_at",
    }
)
_DOCUMENTED_ENDPOINT_FIELDS = frozenset({"method", "path", "source_url"})


class APIContractError(ValueError):
    """Raised when the checked-in API contract inventory is invalid."""


@dataclass(frozen=True)
class APIContract:
    """Describe one documented Drime HTTP operation.

    Parameters
    ----------
    operation_id : str
        Stable provider/resource-oriented identifier.
    method : str
        Documented HTTP method.
    path : str
        Normalized API path with named placeholders.
    sdk_methods : tuple[str, ...]
        PyDrime methods that call this endpoint.
    cli_paths : tuple[str, ...]
        Exact Click leaf paths exposing the operation, if any.
    scopes : tuple[str, ...]
        OAuth scopes required by the provider contract.
    policy_actions : tuple[str, ...]
        Local PyDrime policy actions required by the operation.
    replay_safety : ReplaySafetyValue
        Provider-specific retry classification.
    source_url : str
        Official documentation URL used to verify this record.
    verified_at : date
        Date on which the contract was checked.
    verification_status : VerificationStatus
        Whether the current provider documentation confirms the record.
    notes : str or None, optional
        Secret-free audit context for exceptions or known drift.
    """

    operation_id: str
    method: str
    path: str
    sdk_methods: tuple[str, ...]
    cli_paths: tuple[str, ...]
    scopes: tuple[str, ...]
    policy_actions: tuple[str, ...]
    replay_safety: ReplaySafetyValue
    source_url: str
    verified_at: date
    verification_status: VerificationStatus
    notes: str | None = None


@dataclass(frozen=True)
class DocumentedEndpoint:
    """Describe one endpoint cited by an audit candidate.

    Parameters
    ----------
    method : str
        Documented HTTP method.
    path : str
        Normalized provider path with named placeholders.
    source_url : str
        Official Drime documentation page for the endpoint.
    """

    method: str
    path: str
    source_url: str


@dataclass(frozen=True)
class CoverageCandidate:
    """Record the audited support status of a documented feature candidate.

    Parameters
    ----------
    candidate_id : str
        Stable identifier for the audited feature.
    feature : str
        Human-readable feature name.
    status : CoverageStatus
        Whether PyDrime supports the feature, does not support it, or the feature
        is private or unresolved.
    documented_endpoints : tuple[DocumentedEndpoint, ...]
        Provider endpoints relevant to the candidate.
    sdk_methods : tuple[str, ...]
        Related SDK methods, including explicit unsupported stubs.
    cli_paths : tuple[str, ...]
        Click leaf paths exposing the candidate, if any.
    supported_by : tuple[str, ...]
        Contract operation IDs implementing a supported candidate.
    evidence_urls : tuple[str, ...]
        Additional official documentation used to classify access or support.
    verified_at : date
        Date on which the candidate was audited.
    notes : str
        Secret-free explanation of the classification.
    """

    candidate_id: str
    feature: str
    status: CoverageStatus
    documented_endpoints: tuple[DocumentedEndpoint, ...]
    sdk_methods: tuple[str, ...]
    cli_paths: tuple[str, ...]
    supported_by: tuple[str, ...]
    evidence_urls: tuple[str, ...]
    verified_at: date
    notes: str


@dataclass(frozen=True)
class APIContractInventory:
    """Hold provider operations and audited coverage candidates.

    Parameters
    ----------
    operations : tuple[APIContract, ...]
        Supported SDK network operations in stable operation-ID order.
    coverage_candidates : tuple[CoverageCandidate, ...]
        Audited provider features not necessarily exposed by the SDK.
    """

    operations: tuple[APIContract, ...]
    coverage_candidates: tuple[CoverageCandidate, ...]


def load_api_contract_inventory(
    path: str | Path | None = None,
) -> APIContractInventory:
    """Load and validate the checked-in provider contract inventory.

    Parameters
    ----------
    path : str or pathlib.Path or None, optional
        Inventory path. Defaults to the source-checkout inventory, then packaged data.

    Returns
    -------
    APIContractInventory
        Immutable operations and coverage candidates in deterministic order.

    Raises
    ------
    APIContractError
        If the inventory is malformed, contains duplicate operations, or includes
        secret-bearing or non-canonical metadata.
    OSError
        If the inventory file cannot be read.
    """
    if path is not None:
        inventory_label = str(path)
        inventory_text = Path(path).read_text(encoding="utf-8")
    else:
        source_path = (
            Path(__file__).resolve().parents[1] / "spec" / "drime-api-contract.json"
        )
        if source_path.is_file():
            inventory_label = str(source_path)
            inventory_text = source_path.read_text(encoding="utf-8")
        else:
            resource = files("pydrime").joinpath("data/drime-api-contract.json")
            inventory_label = str(resource)
            inventory_text = resource.read_text(encoding="utf-8")
    try:
        document = json.loads(inventory_text)
    except json.JSONDecodeError as error:
        raise APIContractError(f"Invalid JSON in {inventory_label}: {error}") from error
    return parse_api_contract_inventory(document)


def load_api_contracts(path: str | Path | None = None) -> tuple[APIContract, ...]:
    """Load supported SDK operations from the checked-in contract inventory.

    Parameters
    ----------
    path : str or pathlib.Path or None, optional
        Inventory path. Defaults to the source-checkout inventory, then packaged data.

    Returns
    -------
    tuple[APIContract, ...]
        Immutable supported operations in deterministic operation-ID order.

    Raises
    ------
    APIContractError
        If any inventory operation or coverage candidate is invalid.
    OSError
        If the inventory file cannot be read.
    """
    return load_api_contract_inventory(path).operations


def parse_api_contract_inventory(document: object) -> APIContractInventory:
    """Validate decoded operations and coverage candidates.

    Parameters
    ----------
    document : object
        Decoded JSON value containing ``schema_version``, ``operations``, and
        ``coverage_candidates``.

    Returns
    -------
    APIContractInventory
        Immutable records in deterministic order.

    Raises
    ------
    APIContractError
        If the document does not conform to schema version 1.
    """
    if not isinstance(document, dict):
        raise APIContractError("API contract inventory must be an object")
    required_top_level = {"schema_version", "operations", "coverage_candidates"}
    if set(document) != required_top_level:
        raise APIContractError(
            "API contract inventory has unsupported top-level fields"
        )
    if (
        type(document.get("schema_version")) is not int
        or document["schema_version"] != 1
    ):
        raise APIContractError("API contract inventory must use schema_version 1")

    operation_records = document.get("operations")
    candidate_records = document.get("coverage_candidates")
    if not isinstance(operation_records, list):
        raise APIContractError("API contract inventory operations must be a list")
    if not isinstance(candidate_records, list):
        raise APIContractError("coverage_candidates must be a list")

    contracts = tuple(_parse_contract(record) for record in operation_records)
    operation_ids = tuple(contract.operation_id for contract in contracts)
    if operation_ids != tuple(sorted(operation_ids)):
        raise APIContractError("API contract operations must be sorted by operation_id")
    if len(set(operation_ids)) != len(operation_ids):
        raise APIContractError("API contract operation_id values must be unique")

    endpoints = tuple((contract.method, contract.path) for contract in contracts)
    if len(set(endpoints)) != len(endpoints):
        raise APIContractError("API contract method/path pairs must be unique")

    candidates = tuple(
        _parse_coverage_candidate(record) for record in candidate_records
    )
    candidate_ids = tuple(candidate.candidate_id for candidate in candidates)
    if candidate_ids != tuple(sorted(candidate_ids)):
        raise APIContractError("coverage_candidates must be sorted by candidate_id")
    if len(set(candidate_ids)) != len(candidate_ids):
        raise APIContractError("coverage candidate IDs must be unique")
    for candidate in candidates:
        unknown_operations = set(candidate.supported_by) - set(operation_ids)
        if unknown_operations:
            raise APIContractError(
                f"Unknown operation links for {candidate.candidate_id}: "
                f"{sorted(unknown_operations)}"
            )

    return APIContractInventory(
        operations=contracts,
        coverage_candidates=candidates,
    )


def parse_api_contracts(document: object) -> tuple[APIContract, ...]:
    """Validate an inventory and return its supported SDK operations.

    Parameters
    ----------
    document : object
        Decoded JSON inventory.

    Returns
    -------
    tuple[APIContract, ...]
        Immutable supported operations in deterministic operation-ID order.

    Raises
    ------
    APIContractError
        If any inventory operation or coverage candidate is invalid.
    """
    return parse_api_contract_inventory(document).operations


def _parse_contract(record: Any) -> APIContract:
    if not isinstance(record, dict):
        raise APIContractError("Each API contract operation must be an object")
    extra_fields = set(record) - _REQUIRED_FIELDS - {"notes"}
    missing_fields = _REQUIRED_FIELDS - set(record)
    if missing_fields or extra_fields:
        raise APIContractError(
            f"Invalid API contract fields: missing={sorted(missing_fields)}, "
            f"extra={sorted(extra_fields)}"
        )

    operation_id = _required_string(record, "operation_id")
    if not _OPERATION_ID.fullmatch(operation_id):
        raise APIContractError(f"Invalid operation_id: {operation_id!r}")
    method = _required_string(record, "method")
    if method not in _METHODS:
        raise APIContractError(f"Unsupported HTTP method for {operation_id}")
    path = _required_string(record, "path")
    if not path.startswith("/") or "?" in path or "#" in path:
        raise APIContractError(f"API path must be a normalized path for {operation_id}")
    replay_safety_text = _required_string(record, "replay_safety")
    if replay_safety_text not in _REPLAY_SAFETY:
        raise APIContractError(f"Invalid replay_safety for {operation_id}")
    replay_safety = cast(ReplaySafetyValue, replay_safety_text)
    verification_status_text = _required_string(record, "verification_status")
    if verification_status_text not in _VERIFICATION_STATUSES:
        raise APIContractError(f"Invalid verification_status for {operation_id}")
    verification_status = cast(VerificationStatus, verification_status_text)
    source_url = _required_string(record, "source_url")
    _validate_source_url(source_url, operation_id)

    date_text = _required_string(record, "verified_at")
    try:
        verified_at = date.fromisoformat(date_text)
    except ValueError as error:
        raise APIContractError(
            f"Invalid verified_at date for {operation_id}"
        ) from error

    sdk_methods = _string_list(record, "sdk_methods", allow_empty=False)
    cli_paths = _string_list(record, "cli_paths", allow_empty=True)
    scopes = _string_list(record, "scopes", allow_empty=True)
    policy_actions = _string_list(record, "policy_actions", allow_empty=True)
    for field_name, values in (
        ("sdk_methods", sdk_methods),
        ("cli_paths", cli_paths),
        ("scopes", scopes),
        ("policy_actions", policy_actions),
    ):
        if values != tuple(sorted(set(values))):
            raise APIContractError(
                f"{field_name} must be unique and sorted for {operation_id}"
            )

    notes = record.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise APIContractError(f"notes must be a string for {operation_id}")
    _reject_secret_material(
        (
            operation_id,
            method,
            path,
            source_url,
            *sdk_methods,
            *cli_paths,
            *scopes,
            *policy_actions,
            notes or "",
        )
    )

    return APIContract(
        operation_id=operation_id,
        method=method,
        path=path,
        sdk_methods=sdk_methods,
        cli_paths=cli_paths,
        scopes=scopes,
        policy_actions=policy_actions,
        replay_safety=replay_safety,
        source_url=source_url,
        verified_at=verified_at,
        verification_status=verification_status,
        notes=notes,
    )


def _parse_coverage_candidate(record: Any) -> CoverageCandidate:
    if not isinstance(record, dict):
        raise APIContractError("Each coverage candidate must be an object")
    missing_fields = _CANDIDATE_FIELDS - set(record)
    extra_fields = set(record) - _CANDIDATE_FIELDS
    if missing_fields or extra_fields:
        raise APIContractError(
            f"Invalid coverage candidate fields: missing={sorted(missing_fields)}, "
            f"extra={sorted(extra_fields)}"
        )

    candidate_id = _required_string(record, "candidate_id")
    if not _OPERATION_ID.fullmatch(candidate_id):
        raise APIContractError(f"Invalid candidate_id: {candidate_id!r}")
    feature = _required_string(record, "feature")
    status_text = _required_string(record, "status")
    if status_text not in _COVERAGE_STATUSES:
        raise APIContractError(f"Invalid coverage status for {candidate_id}")
    status = cast(CoverageStatus, status_text)
    notes = _required_string(record, "notes")

    date_text = _required_string(record, "verified_at")
    try:
        verified_at = date.fromisoformat(date_text)
    except ValueError as error:
        raise APIContractError(
            f"Invalid verified_at date for {candidate_id}"
        ) from error

    raw_endpoints = record["documented_endpoints"]
    if not isinstance(raw_endpoints, list) or not raw_endpoints:
        raise APIContractError(
            f"documented_endpoints must be a non-empty list for {candidate_id}"
        )
    documented_endpoints = tuple(
        _parse_documented_endpoint(endpoint, candidate_id) for endpoint in raw_endpoints
    )
    endpoint_keys = tuple(
        (endpoint.method, endpoint.path, endpoint.source_url)
        for endpoint in documented_endpoints
    )
    if endpoint_keys != tuple(sorted(set(endpoint_keys))):
        raise APIContractError(
            f"documented_endpoints must be unique and sorted for {candidate_id}"
        )

    sdk_methods = _string_list(record, "sdk_methods", allow_empty=True)
    cli_paths = _string_list(record, "cli_paths", allow_empty=True)
    supported_by = _string_list(record, "supported_by", allow_empty=True)
    evidence_urls = _string_list(record, "evidence_urls", allow_empty=False)
    for field_name, values in (
        ("sdk_methods", sdk_methods),
        ("cli_paths", cli_paths),
        ("supported_by", supported_by),
        ("evidence_urls", evidence_urls),
    ):
        if values != tuple(sorted(set(values))):
            raise APIContractError(
                f"{field_name} must be unique and sorted for {candidate_id}"
            )

    if status == "supported" and not supported_by:
        raise APIContractError(
            f"Supported candidate {candidate_id} must link to an operation"
        )
    if status != "supported" and supported_by:
        raise APIContractError(
            f"Non-supported candidate {candidate_id} cannot link to an operation"
        )

    _reject_secret_material(
        (
            candidate_id,
            feature,
            status,
            notes,
            *sdk_methods,
            *cli_paths,
            *supported_by,
            *evidence_urls,
            *(
                value
                for endpoint in documented_endpoints
                for value in (
                    endpoint.method,
                    endpoint.path,
                    endpoint.source_url,
                )
            ),
        )
    )
    return CoverageCandidate(
        candidate_id=candidate_id,
        feature=feature,
        status=status,
        documented_endpoints=documented_endpoints,
        sdk_methods=sdk_methods,
        cli_paths=cli_paths,
        supported_by=supported_by,
        evidence_urls=evidence_urls,
        verified_at=verified_at,
        notes=notes,
    )


def _parse_documented_endpoint(record: Any, candidate_id: str) -> DocumentedEndpoint:
    if not isinstance(record, dict) or set(record) != _DOCUMENTED_ENDPOINT_FIELDS:
        raise APIContractError(f"Invalid documented endpoint fields for {candidate_id}")
    method = _required_string(record, "method")
    if method not in _METHODS:
        raise APIContractError(f"Unsupported documented HTTP method for {candidate_id}")
    path = _required_string(record, "path")
    if not path.startswith("/") or "?" in path or "#" in path:
        raise APIContractError(
            f"Documented endpoint path must be normalized for {candidate_id}"
        )
    source_url = _required_string(record, "source_url")
    _validate_source_url(source_url, candidate_id)
    return DocumentedEndpoint(method=method, path=path, source_url=source_url)


def _validate_source_url(source_url: str, owner: str) -> None:
    source = urlsplit(source_url)
    if source.scheme != "https" or source.hostname != "docs.drime.cloud":
        raise APIContractError(
            f"source_url must reference official Drime docs for {owner}"
        )
    if source.query or source.fragment:
        raise APIContractError(
            f"source_url must not contain query or fragment data for {owner}"
        )


def _required_string(record: dict[str, Any], key: str) -> str:
    value = record[key]
    if not isinstance(value, str) or not value:
        raise APIContractError(f"{key} must be a non-empty string")
    return value


def _string_list(
    record: dict[str, Any], key: str, *, allow_empty: bool
) -> tuple[str, ...]:
    values = record[key]
    if not isinstance(values, list) or (not values and not allow_empty):
        raise APIContractError(f"{key} must be a list of strings")
    if any(not isinstance(value, str) or not value for value in values):
        raise APIContractError(f"{key} must contain only non-empty strings")
    return tuple(values)


def _reject_secret_material(values: tuple[str, ...]) -> None:
    text = " ".join(values).casefold()
    sensitive_markers = (
        "authorization: bearer",
        "x-amz-signature=",
        "x-amz-credential=",
        "x-amz-security-token=",
        "signature=",
        "access_token=",
        "api_key=",
        "api-key=",
        "api-token=",
        "password=",
        "secret=",
        "token=",
    )
    if any(marker in text for marker in sensitive_markers):
        raise APIContractError(
            "API contract metadata must not contain credentials or signed URLs"
        )
