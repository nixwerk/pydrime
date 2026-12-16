"""Tests for stable operation descriptors and provider contract links."""

from __future__ import annotations

import json
from dataclasses import replace

import click
import pytest

from pydrime.api_contract import load_api_contracts
from pydrime.capabilities import (
    CAPABILITY_EXEMPT_COMMANDS,
    COMMAND_REQUIREMENTS,
)
from pydrime.cli import main
from pydrime.operations import (
    OperationRegistryError,
    build_operation_registry,
    validate_operation_registry,
)


def _leaf_command_paths(group: click.Group, prefix: tuple[str, ...] = ()) -> set[str]:
    paths: set[str] = set()
    for name, command in group.commands.items():
        path = (*prefix, name)
        if isinstance(command, click.Group):
            paths.update(_leaf_command_paths(command, path))
        else:
            paths.add(" ".join(path))
    return paths


def test_registry_covers_requirement_source_and_click_leaves() -> None:
    operations = build_operation_registry()
    path_to_operation = {
        cli_path: operation
        for operation in operations
        for cli_path in operation.cli_paths
    }

    assert set(path_to_operation) == set(COMMAND_REQUIREMENTS)
    assert set(path_to_operation) | set(CAPABILITY_EXEMPT_COMMANDS) == (
        _leaf_command_paths(main)
    )
    assert len({operation.id for operation in operations}) == len(operations)
    assert [operation.id for operation in operations] == sorted(
        operation.id for operation in operations
    )
    assert all(
        path_to_operation[path].requirements is requirements
        for path, requirements in COMMAND_REQUIREMENTS.items()
    )


def test_contract_links_are_exact_and_network_operations_are_linked() -> None:
    contracts = load_api_contracts()
    operations = build_operation_registry(contracts=contracts)

    for operation in operations:
        expected_ids = tuple(
            sorted(
                contract.operation_id
                for contract in contracts
                if set(operation.cli_paths).intersection(contract.cli_paths)
            )
        )
        assert operation.contract_ids == expected_ids
        if operation.requirements.drime_scopes:
            assert operation.contract_ids

    by_id = {operation.id: operation for operation in operations}
    assert by_id["file.update"].cli_paths == ("rename", "update-entry")
    assert by_id["file.update"].contract_ids == ("file.update",)
    assert "sync" in by_id["sync.run"].cli_paths
    assert "file.delete" in by_id["file.duplicates.find"].contract_ids


def test_descriptors_include_replay_and_effect_metadata() -> None:
    operations = {operation.id: operation for operation in build_operation_registry()}

    assert operations["file.delete"].destructive is True
    assert operations["sync.run"].destructive is True
    assert operations["file.upload"].local_fs_access == frozenset({"read"})
    assert operations["workspace.avatar.upload"].local_fs_access == frozenset({"read"})
    assert operations["file.upload"].external_disclosure is True
    assert operations["file.upload"].replay_safety.value == "unsafe"
    assert operations["file.download"].local_fs_access == frozenset({"write"})
    assert operations["agent.capabilities"].contract_ids == ()
    assert operations["agent.capabilities"].replay_safety.value == "safe"
    json.dumps([operation.to_dict() for operation in operations.values()])


def test_registry_validation_rejects_missing_paths_and_unknown_contracts() -> None:
    operations = build_operation_registry()

    with pytest.raises(OperationRegistryError, match="coverage mismatch"):
        validate_operation_registry(operations[:-1])

    first_operation = operations[0]
    altered = replace(first_operation, contract_ids=("missing.operation",))
    with pytest.raises(OperationRegistryError, match="incorrect API contract links"):
        validate_operation_registry((altered, *operations[1:]))
