"""Offline validation for the Drime API contract inventory."""

from __future__ import annotations

import ast
import json
import re
from copy import deepcopy
from pathlib import Path

import pytest

from pydrime.api_contract import (
    APIContractError,
    load_api_contract_inventory,
    load_api_contracts,
    parse_api_contracts,
)
from scripts.update_drime_contract import check_contract_drift, parse_openapi_operations

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = ROOT / "spec" / "drime-api-contract.json"


def test_inventory_is_deterministic_and_has_unique_operations() -> None:
    contracts = load_api_contracts(INVENTORY_PATH)

    assert contracts == load_api_contracts(INVENTORY_PATH)
    assert contracts
    assert [contract.operation_id for contract in contracts] == sorted(
        {contract.operation_id for contract in contracts}
    )
    assert len({(contract.method, contract.path) for contract in contracts}) == len(
        contracts
    )


def test_packaged_contract_resource_matches_source_inventory() -> None:
    packaged_inventory = ROOT / "pydrime" / "data" / "drime-api-contract.json"

    assert packaged_inventory.read_bytes() == INVENTORY_PATH.read_bytes()
    source_inventory = load_api_contract_inventory(INVENTORY_PATH)
    packaged = load_api_contract_inventory(packaged_inventory)

    assert packaged == source_inventory


def test_inventory_covers_sdk_methods_that_issue_requests() -> None:
    contract_methods = {
        method
        for contract in load_api_contracts(INVENTORY_PATH)
        for method in contract.sdk_methods
    }
    request_methods: set[str] = set()

    for relative_path, class_name in (
        ("pydrime/api.py", "DrimeClient"),
        ("pydrime/sharing.py", "SharingMixin"),
    ):
        module = ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))
        client_class = next(
            node
            for node in module.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        for method in client_class.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            has_request = any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"_request", "_stream_request", "_request_stream"}
                for node in ast.walk(method)
            )
            if has_request:
                request_methods.add(f"{class_name}.{method.name}")

    assert request_methods <= contract_methods


def test_records_have_official_secret_free_provenance() -> None:
    contracts = load_api_contracts(INVENTORY_PATH)
    raw_inventory = INVENTORY_PATH.read_text(encoding="utf-8").casefold()

    assert all(
        contract.source_url.startswith("https://docs.drime.cloud/")
        for contract in contracts
    )
    assert "x-amz-signature=" not in raw_inventory
    assert "authorization: bearer" not in raw_inventory
    assert "access_token=" not in raw_inventory


def test_audit_candidates_are_classified_with_documentation_provenance() -> None:
    inventory = load_api_contract_inventory(INVENTORY_PATH)
    candidates = {
        candidate.candidate_id: candidate for candidate in inventory.coverage_candidates
    }

    expected_statuses = {
        "notes.create": "unsupported",
        "tracking.list": "unsupported",
        "tracking.set": "unsupported",
        "tracking.stats": "unsupported",
        "vault.create": "private",
        "vault.entry.move": "private",
        "vault.entry.update": "supported",
    }
    assert {
        candidate_id: candidate.status for candidate_id, candidate in candidates.items()
    } == expected_statuses
    assert candidates["vault.entry.update"].supported_by == ("file.update",)
    assert candidates["vault.entry.move"].sdk_methods == (
        "_VaultClientAdapter.move_file_entries",
    )
    assert all(
        endpoint.source_url.startswith("https://docs.drime.cloud/")
        for candidate in candidates.values()
        for endpoint in candidate.documented_endpoints
    )
    assert all(
        source_url.startswith("https://docs.drime.cloud/")
        for candidate in candidates.values()
        for source_url in candidate.evidence_urls
    )


def test_parser_detects_documented_unshare_method_without_network() -> None:
    openapi_document = """openapi: 3.1.0
paths:
  /file-entries/{entry_id}/unshare:
    post:
      operationId: unshareEntry
"""

    operations = parse_openapi_operations(openapi_document)

    assert ("POST", "/file-entries/{}/unshare") in operations
    assert ("DELETE", "/file-entries/{}/unshare") not in operations
    contracts = tuple(
        contract
        for contract in load_api_contracts(INVENTORY_PATH)
        if contract.operation_id == "sharing.unshare"
    )
    assert check_contract_drift(contracts, openapi_document) == ((), ())


def test_parser_rejects_duplicate_endpoint_records() -> None:
    document = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    duplicate = deepcopy(document["operations"][-1])
    duplicate["operation_id"] = "z.duplicate"
    document["operations"].append(duplicate)

    with pytest.raises(APIContractError, match="method/path pairs must be unique"):
        parse_api_contracts(document)


def test_parser_rejects_signed_url_material_in_notes() -> None:
    document = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    document["operations"][0]["notes"] = "x-amz-signature=redacted"

    with pytest.raises(APIContractError, match="must not contain credentials"):
        parse_api_contracts(document)


def test_parser_rejects_signed_urls_in_operation_metadata() -> None:
    document = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    document["operations"][2]["cli_paths"][0] = (
        "https://example.test/download?X-Amz-Signature=redacted"
    )

    with pytest.raises(APIContractError, match="must not contain credentials"):
        parse_api_contracts(document)


def test_contract_paths_match_literal_sdk_requests() -> None:
    contracts = load_api_contracts(INVENTORY_PATH)

    for relative_path, class_name in (
        ("pydrime/api.py", "DrimeClient"),
        ("pydrime/sharing.py", "SharingMixin"),
    ):
        module = ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))
        client_class = next(
            node
            for node in module.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
        expected: dict[str, set[tuple[str, str]]] = {}
        for contract in contracts:
            for sdk_method in contract.sdk_methods:
                prefix = f"{class_name}."
                if sdk_method.startswith(prefix):
                    expected.setdefault(sdk_method, set()).add(
                        (contract.method, _normalize_path(contract.path))
                    )

        for method in client_class.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            method_id = f"{class_name}.{method.name}"
            actual = _literal_request_endpoints(method)
            if actual:
                assert actual == expected.get(method_id, set()), method_id


def _literal_request_endpoints(
    method: ast.FunctionDef | ast.AsyncFunctionDef,
) -> set[tuple[str, str]]:
    assignments = [
        node
        for node in ast.walk(method)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
    ]
    variables: dict[str, set[str]] = {}
    for _ in range(len(assignments) + 1):
        for assignment in assignments:
            targets = (
                assignment.targets
                if isinstance(assignment, ast.Assign)
                else [assignment.target]
            )
            for target in targets:
                if isinstance(target, ast.Name):
                    value = assignment.value
                    if value is None:
                        continue
                    values = _path_templates(value, variables)
                    if values:
                        variables.setdefault(target.id, set()).update(values)

    endpoints: set[tuple[str, str]] = set()
    for node in ast.walk(method):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_request"
            and len(node.args) >= 2
        ):
            continue
        request_method = _string_constant(node.args[0])
        if request_method is None:
            continue
        for keyword in node.keywords:
            if keyword.arg == "params" and isinstance(keyword.value, ast.Dict):
                for key, value in zip(keyword.value.keys, keyword.value.values):
                    if _string_constant(key) == "_method":
                        request_method = _string_constant(value) or request_method
        for path in _path_templates(node.args[1], variables):
            endpoints.add((request_method.upper(), _normalize_path(path)))
    return endpoints


def _path_templates(node: ast.expr, variables: dict[str, set[str]]) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.Name):
        return variables.get(node.id, set())
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append("{}")
            else:
                return set()
        return {"".join(parts)}
    if isinstance(node, ast.IfExp):
        return _path_templates(node.body, variables) | _path_templates(
            node.orelse, variables
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _path_templates(node.left, variables)
        right = _path_templates(node.right, variables)
        return {first + second for first in left for second in right}
    return set()


def _string_constant(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _normalize_path(path: str) -> str:
    if not path.startswith("/"):
        path = f"/{path}"
    return re.sub(r"\{[^{}]+\}", "{}", path.rstrip("/"))


def test_drift_report_classifies_missing_operations() -> None:
    contracts = load_api_contracts(INVENTORY_PATH)
    verified = next(
        contract for contract in contracts if contract.operation_id == "file.list"
    )
    unverified = next(
        contract for contract in contracts if contract.operation_id == "auth.login"
    )

    report = check_contract_drift((verified, unverified), "openapi: 3.1.0\npaths:\n")

    assert report == ((verified,), (unverified,))
