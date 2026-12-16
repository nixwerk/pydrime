"""Opt-in, report-only check of the Drime contract inventory against OpenAPI."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable
from urllib.error import URLError
from urllib.request import urlopen

from pydrime.api_contract import APIContract, load_api_contracts

OPENAPI_URL = "https://docs.drime.cloud/openapi.yaml"
_METHOD = re.compile(r"^(get|head|post|put|patch|delete|options|trace):$")
_PATH_PARAMETER = re.compile(r"\{[^{}]+\}")


def parse_openapi_operations(document: str) -> frozenset[tuple[str, str]]:
    """Extract normalized method/path pairs from the OpenAPI ``paths`` section.

    Parameters
    ----------
    document : str
        OpenAPI YAML text.

    Returns
    -------
    frozenset[tuple[str, str]]
        HTTP method and path pairs. Parameter names are normalized because they
        do not change endpoint identity.
    """
    operations: set[tuple[str, str]] = set()
    in_paths = False
    current_path: str | None = None

    for line in document.splitlines():
        if line == "paths:":
            in_paths = True
            continue
        if not in_paths:
            continue
        if line and not line.startswith(" "):
            break

        indentation = len(line) - len(line.lstrip(" "))
        content = line.strip()
        if indentation == 2 and content.startswith("/") and content.endswith(":"):
            current_path = content[:-1]
        elif indentation == 4 and current_path is not None:
            match = _METHOD.fullmatch(content)
            if match:
                operations.add((match.group(1).upper(), _normalize_path(current_path)))

    return frozenset(operations)


def check_contract_drift(
    contracts: Iterable[APIContract], openapi_document: str
) -> tuple[tuple[APIContract, ...], tuple[APIContract, ...]]:
    """Return verified and unverified records absent from current OpenAPI.

    Parameters
    ----------
    contracts : Iterable[APIContract]
        Checked-in provider contract records.
    openapi_document : str
        Current official OpenAPI YAML text.

    Returns
    -------
    tuple[tuple[APIContract, ...], tuple[APIContract, ...]]
        Records marked verified but missing from OpenAPI, followed by records
        already marked unverified or drift and also missing from OpenAPI.
    """
    upstream = parse_openapi_operations(openapi_document)
    verified_missing: list[APIContract] = []
    unverified_missing: list[APIContract] = []
    for contract in contracts:
        endpoint = (contract.method, _normalize_path(contract.path))
        if endpoint in upstream:
            continue
        if contract.verification_status == "verified":
            verified_missing.append(contract)
        else:
            unverified_missing.append(contract)
    return tuple(verified_missing), tuple(unverified_missing)


def _normalize_path(path: str) -> str:
    return _PATH_PARAMETER.sub("{}", path.rstrip("/"))


def main() -> int:
    """Run the explicitly requested live contract check without editing files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-upstream",
        action="store_true",
        required=True,
        help="fetch the official OpenAPI spec and report inventory drift",
    )
    args = parser.parse_args()
    if not args.check_upstream:
        return 2

    contracts = load_api_contracts()
    try:
        with urlopen(OPENAPI_URL, timeout=20) as response:
            document = response.read().decode("utf-8")
    except (OSError, URLError, UnicodeDecodeError) as error:
        print(
            f"Could not read official Drime OpenAPI from {OPENAPI_URL}: {error}",
            file=sys.stderr,
        )
        return 2

    verified_missing, unverified_missing = check_contract_drift(contracts, document)
    for contract in verified_missing:
        print(
            f"DRIFT {contract.operation_id}: {contract.method} {contract.path} "
            f"is absent from {contract.source_url}"
        )
    for contract in unverified_missing:
        print(
            f"UNVERIFIED {contract.operation_id}: {contract.method} {contract.path} "
            f"is absent from current OpenAPI ({contract.source_url})"
        )

    verified_count = sum(
        contract.verification_status == "verified" for contract in contracts
    )
    if not verified_missing:
        print(
            f"No drift in {verified_count} verified contract records. "
            f"Source: {OPENAPI_URL}"
        )
    return 1 if verified_missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
