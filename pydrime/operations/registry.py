"""Build and validate the stable PyDrime operation registry."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..api_contract import APIContract, load_api_contracts
from ..capabilities import (
    CAPABILITY_EXEMPT_COMMANDS,
    COMMAND_REQUIREMENTS,
    CommandRequirements,
)
from ..transport import ReplaySafety
from .descriptor import OperationDescriptor


class OperationRegistryError(ValueError):
    """Raised when operation metadata is incomplete or inconsistent."""


@dataclass(frozen=True)
class _OperationSpec:
    id: str
    cli_paths: tuple[str, ...]
    summary: str


_OPERATION_SPECS = (
    _OperationSpec(
        "agent.capabilities",
        ("capabilities",),
        "Inspect operation requirements.",
    ),
    _OperationSpec("user.whoami", ("whoami",), "Identify the authenticated user."),
    _OperationSpec("user.status", ("status",), "Check API connection status."),
    _OperationSpec("usage.read", ("usage",), "Read account storage usage."),
    _OperationSpec("folder.change_directory", ("cd",), "Change the current folder."),
    _OperationSpec("folder.current_path", ("pwd",), "Show the current folder path."),
    _OperationSpec("entry.list", ("ls",), "List files and folders."),
    _OperationSpec(
        "inventory.build", ("index build",), "Build a local Drime inventory."
    ),
    _OperationSpec(
        "inventory.refresh", ("index refresh",), "Refresh a local Drime inventory."
    ),
    _OperationSpec(
        "inventory.search", ("index search",), "Search the local inventory."
    ),
    _OperationSpec(
        "inventory.status", ("index status",), "Show local inventory status."
    ),
    _OperationSpec(
        "inventory.diff",
        ("index diff",),
        "Compare complete inventory generations.",
    ),
    _OperationSpec(
        "inventory.export",
        ("index export",),
        "Export a local inventory snapshot.",
    ),
    _OperationSpec("file.directory_size", ("du",), "Calculate folder contents size."),
    _OperationSpec("file.stat", ("stat",), "Show file or folder metadata."),
    _OperationSpec("file.recent", ("recent",), "List recently changed files."),
    _OperationSpec("file.trash.list", ("trash",), "List trashed entries."),
    _OperationSpec("file.starred.list", ("starred",), "List starred entries."),
    _OperationSpec("file.read", ("file cat",), "Read file content."),
    _OperationSpec("file.read.head", ("file head",), "Read the start of a file."),
    _OperationSpec("file.read.tail", ("file tail",), "Read the end of a file."),
    _OperationSpec(
        "file.hash.check",
        ("file hash-check",),
        "Check file hash metadata.",
    ),
    _OperationSpec(
        "file.integrity.verify",
        ("file verify-integrity",),
        "Verify file integrity with Drime.",
    ),
    _OperationSpec("file.metadata.update", ("file metadata",), "Update file metadata."),
    _OperationSpec("file.tags.list", ("file tags",), "List file tags."),
    _OperationSpec("file.backups.list", ("file backups",), "List file backups."),
    _OperationSpec("file.convert", ("file convert",), "Convert a file."),
    _OperationSpec("file.archive.extract", ("file extract",), "Extract an archive."),
    _OperationSpec(
        "file.duplicates.find", ("file duplicates",), "Find duplicate file entries."
    ),
    _OperationSpec("folder.list", ("folder list",), "List folders."),
    _OperationSpec("folder.count", ("folder count",), "Count folder contents."),
    _OperationSpec("folder.path", ("folder path",), "Resolve a folder path."),
    _OperationSpec(
        "file.upload_name.suggest",
        ("folder available-name",),
        "Suggest an available upload name.",
    ),
    _OperationSpec("workspace.list", ("workspace list",), "List workspaces."),
    _OperationSpec("workspace.show", ("workspace show",), "Show a workspace."),
    _OperationSpec("workspace.create", ("workspace create",), "Create a workspace."),
    _OperationSpec(
        "workspace.update", ("workspace rename",), "Update a workspace name."
    ),
    _OperationSpec("workspace.delete", ("workspace delete",), "Delete a workspace."),
    _OperationSpec(
        "workspace.avatar.upload", ("workspace avatar",), "Upload a workspace avatar."
    ),
    _OperationSpec(
        "workspace.roles.list", ("workspace roles",), "List workspace roles."
    ),
    _OperationSpec(
        "workspace.file_stats", ("workspace stats",), "Read workspace file statistics."
    ),
    _OperationSpec("notifications.list", ("notifications",), "List notifications."),
    _OperationSpec("folder.create", ("mkdir",), "Create a folder."),
    _OperationSpec("file.update", ("rename", "update-entry"), "Update a file entry."),
    _OperationSpec("file.move", ("mv",), "Move file or folder entries."),
    _OperationSpec("file.delete", ("rm",), "Delete file or folder entries."),
    _OperationSpec("sharing.link.create", ("share",), "Create a shareable file link."),
    _OperationSpec("file.duplicate", ("cp",), "Copy file or folder entries."),
    _OperationSpec("file.restore", ("restore",), "Restore deleted entries."),
    _OperationSpec("file.upload", ("upload",), "Upload a file."),
    _OperationSpec("file.download", ("download",), "Download a file."),
    _OperationSpec("sync.run", ("sync",), "Synchronize a local directory."),
    _OperationSpec("file.upload.validate", ("validate",), "Validate upload names."),
    _OperationSpec("vault.sync", ("vault sync",), "Synchronize a vault."),
    _OperationSpec("vault.unlock", ("vault unlock",), "Unlock a vault."),
    _OperationSpec("vault.lock", ("vault lock",), "Lock a vault."),
    _OperationSpec("vault.show", ("vault show",), "Show vault metadata."),
    _OperationSpec("vault.entries.list", ("vault ls",), "List vault entries."),
    _OperationSpec("vault.download", ("vault download",), "Download a vault file."),
    _OperationSpec("vault.upload", ("vault upload",), "Upload a vault file."),
    _OperationSpec("vault.entries.delete", ("vault rm",), "Delete vault entries."),
)

_DESTRUCTIVE_OPERATION_IDS = frozenset(
    {
        "file.delete",
        "file.duplicates.find",
        "sync.run",
        "vault.entries.delete",
        "workspace.delete",
    }
)
_EXTERNAL_DISCLOSURE_OPERATION_IDS = frozenset(
    {
        "file.upload",
        "sharing.link.create",
        "sync.run",
        "vault.sync",
        "vault.upload",
        "workspace.avatar.upload",
    }
)
_LOCAL_FS_ACCESS_BY_ID: dict[str, frozenset[str]] = {
    "file.download": frozenset({"write"}),
    "file.upload": frozenset({"read"}),
    "sync.run": frozenset({"read", "write"}),
    "vault.download": frozenset({"write"}),
    "vault.sync": frozenset({"read", "write"}),
    "vault.upload": frozenset({"read"}),
    "workspace.avatar.upload": frozenset({"read"}),
    "inventory.build": frozenset({"write"}),
    "inventory.refresh": frozenset({"write"}),
    "inventory.search": frozenset({"read"}),
    "inventory.status": frozenset({"read"}),
    "inventory.diff": frozenset({"read"}),
    "inventory.export": frozenset({"read", "write"}),
}
_REPLAY_ORDER = {
    ReplaySafety.SAFE: 0,
    ReplaySafety.IDEMPOTENT: 1,
    ReplaySafety.CONDITIONAL: 2,
    ReplaySafety.UNSAFE: 3,
}
_OPERATION_ID = re.compile(r"^[a-z][a-z0-9]*(?:[._][a-z0-9]+)*$")


def build_operation_registry(
    *,
    requirements: Mapping[str, CommandRequirements] | None = None,
    contracts: Iterable[APIContract] | None = None,
    exemptions: Mapping[str, str] | None = None,
) -> tuple[OperationDescriptor, ...]:
    """Build deterministic descriptors from existing command requirements.

    Parameters
    ----------
    requirements : Mapping[str, CommandRequirements] or None, optional
        Command requirement source. Defaults to ``COMMAND_REQUIREMENTS``.
    contracts : Iterable[APIContract] or None, optional
        Provider contract records. Defaults to the checked-in inventory.
    exemptions : Mapping[str, str] or None, optional
        Click leaves intentionally outside the operation registry.

    Returns
    -------
    tuple[OperationDescriptor, ...]
        Descriptors sorted by stable operation ID.

    Raises
    ------
    OperationRegistryError
        If metadata does not cover the requirement source or contract links fail.
    """
    requirement_source = COMMAND_REQUIREMENTS if requirements is None else requirements
    contract_records = tuple(load_api_contracts() if contracts is None else contracts)
    exemption_source = CAPABILITY_EXEMPT_COMMANDS if exemptions is None else exemptions
    contracts_by_path: dict[str, set[str]] = {}
    for contract in contract_records:
        for cli_path in contract.cli_paths:
            contracts_by_path.setdefault(cli_path, set()).add(contract.operation_id)

    descriptors: list[OperationDescriptor] = []
    for spec in _OPERATION_SPECS:
        spec_requirements = [requirement_source.get(path) for path in spec.cli_paths]
        if any(requirement is None for requirement in spec_requirements):
            raise OperationRegistryError(
                f"Operation {spec.id!r} references an unregistered CLI path"
            )
        if any(
            requirement != spec_requirements[0] for requirement in spec_requirements[1:]
        ):
            raise OperationRegistryError(
                f"Operation {spec.id!r} groups paths with different requirements"
            )
        contract_ids = tuple(
            sorted(
                {
                    contract_id
                    for cli_path in spec.cli_paths
                    for contract_id in contracts_by_path.get(cli_path, set())
                }
            )
        )
        linked_contracts = [
            contract
            for contract in contract_records
            if contract.operation_id in contract_ids
        ]
        requirements_for_spec = spec_requirements[0]
        assert requirements_for_spec is not None
        if requirements_for_spec.drime_scopes and not contract_ids:
            raise OperationRegistryError(
                f"Network operation {spec.id!r} has no API contract link"
            )
        methods = {contract.method.upper() for contract in linked_contracts}
        side_effects: set[str] = set()
        if methods.intersection({"GET", "HEAD"}):
            side_effects.add("remote_read")
        if methods - {"GET", "HEAD"}:
            side_effects.add("remote_write")
        local_access = _LOCAL_FS_ACCESS_BY_ID.get(spec.id, frozenset())
        if "read" in local_access:
            side_effects.add("local_read")
        if "write" in local_access:
            side_effects.add("local_write")
        replay_safety = max(
            (ReplaySafety(contract.replay_safety) for contract in linked_contracts),
            key=_REPLAY_ORDER.__getitem__,
            default=ReplaySafety.SAFE,
        )
        descriptors.append(
            OperationDescriptor(
                id=spec.id,
                cli_paths=spec.cli_paths,
                summary=spec.summary,
                requirements=requirements_for_spec,
                contract_ids=contract_ids,
                side_effects=frozenset(side_effects),
                destructive=spec.id in _DESTRUCTIVE_OPERATION_IDS,
                external_disclosure=spec.id in _EXTERNAL_DISCLOSURE_OPERATION_IDS,
                local_fs_access=local_access,
                replay_safety=replay_safety,
            )
        )

    registry = tuple(sorted(descriptors, key=lambda operation: operation.id))
    validate_operation_registry(
        registry,
        requirements=requirement_source,
        contracts=contract_records,
        exemptions=exemption_source,
    )
    return registry


def validate_operation_registry(
    operations: Iterable[OperationDescriptor],
    *,
    requirements: Mapping[str, CommandRequirements] | None = None,
    contracts: Iterable[APIContract] | None = None,
    exemptions: Mapping[str, str] | None = None,
) -> None:
    """Validate requirement coverage, stable IDs, and provider contract links.

    Parameters
    ----------
    operations : Iterable[OperationDescriptor]
        Registry descriptors to validate.
    requirements : Mapping[str, CommandRequirements] or None, optional
        Command requirement source. Defaults to ``COMMAND_REQUIREMENTS``.
    contracts : Iterable[APIContract] or None, optional
        Provider contract records. Defaults to the checked-in inventory.
    exemptions : Mapping[str, str] or None, optional
        Click leaves intentionally outside the operation registry.

    Raises
    ------
    OperationRegistryError
        If descriptors are incomplete, inconsistent, or link unknown contracts.
    """
    requirement_source = COMMAND_REQUIREMENTS if requirements is None else requirements
    contract_records = tuple(load_api_contracts() if contracts is None else contracts)
    exemption_source = CAPABILITY_EXEMPT_COMMANDS if exemptions is None else exemptions
    operation_records = tuple(operations)
    ids = tuple(operation.id for operation in operation_records)
    if ids != tuple(sorted(ids)) or len(set(ids)) != len(ids):
        raise OperationRegistryError("Operation IDs must be unique and sorted")
    if any(not _OPERATION_ID.fullmatch(operation_id) for operation_id in ids):
        raise OperationRegistryError("Operation IDs must use stable dotted identifiers")

    command_links: dict[str, OperationDescriptor] = {}
    for operation in operation_records:
        if (
            not operation.cli_paths
            or tuple(sorted(operation.cli_paths)) != operation.cli_paths
        ):
            raise OperationRegistryError(
                f"Operation {operation.id!r} must have sorted CLI paths"
            )
        for cli_path in operation.cli_paths:
            if cli_path in command_links:
                raise OperationRegistryError(
                    f"CLI path {cli_path!r} belongs to multiple operations"
                )
            if cli_path not in requirement_source:
                raise OperationRegistryError(
                    f"Operation {operation.id!r} references unknown CLI path "
                    f"{cli_path!r}"
                )
            if operation.requirements != requirement_source[cli_path]:
                raise OperationRegistryError(
                    f"Operation {operation.id!r} does not use requirements for "
                    f"{cli_path!r}"
                )
            command_links[cli_path] = operation

    if set(command_links) != set(requirement_source):
        missing = sorted(set(requirement_source) - set(command_links))
        extra = sorted(set(command_links) - set(requirement_source))
        raise OperationRegistryError(
            f"Operation CLI coverage mismatch; missing={missing}, extra={extra}"
        )

    contracts_by_id = {contract.operation_id: contract for contract in contract_records}
    if len(contracts_by_id) != len(contract_records):
        raise OperationRegistryError("API contract operation IDs must be unique")
    for operation in operation_records:
        expected_contract_ids = tuple(
            sorted(
                {
                    contract.operation_id
                    for contract in contract_records
                    if set(operation.cli_paths).intersection(contract.cli_paths)
                }
            )
        )
        if operation.contract_ids != expected_contract_ids:
            raise OperationRegistryError(
                f"Operation {operation.id!r} has incorrect API contract links"
            )
        if any(
            contract_id not in contracts_by_id for contract_id in operation.contract_ids
        ):
            raise OperationRegistryError(
                f"Operation {operation.id!r} links an unknown API contract"
            )
        if operation.requirements.drime_scopes and not operation.contract_ids:
            raise OperationRegistryError(
                f"Network operation {operation.id!r} has no API contract link"
            )
        expected_replay_safety = max(
            (
                ReplaySafety(contracts_by_id[contract_id].replay_safety)
                for contract_id in operation.contract_ids
            ),
            key=_REPLAY_ORDER.__getitem__,
            default=ReplaySafety.SAFE,
        )
        if operation.replay_safety != expected_replay_safety:
            raise OperationRegistryError(
                f"Operation {operation.id!r} has incorrect replay safety"
            )

    for contract in contract_records:
        for cli_path in contract.cli_paths:
            if cli_path not in requirement_source and cli_path not in exemption_source:
                raise OperationRegistryError(
                    f"API contract {contract.operation_id!r} references an "
                    "unknown CLI path"
                )
            if cli_path in requirement_source:
                operation = command_links[cli_path]
                if contract.operation_id not in operation.contract_ids:
                    raise OperationRegistryError(
                        f"CLI path {cli_path!r} omits contract "
                        f"{contract.operation_id!r}"
                    )
