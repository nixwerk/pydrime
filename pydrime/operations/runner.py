"""Policy-enforced direct handlers for initial read-only operations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..api import DrimeClient
from ..capabilities import build_capabilities
from ..config import config
from ..exceptions import (
    DrimeNotFoundError,
    DrimePolicyError,
    DrimeValidationError,
)
from ..models import FileEntriesResult, FileEntry
from ..policy import Action, ExecutionContext
from ..utils import decode_drime_hash
from .descriptor import OperationDescriptor
from .registry import build_operation_registry

_READ_ONLY_OPERATION_IDS = frozenset({"agent.capabilities", "entry.list", "file.stat"})
_LIST_PARAMETERS = frozenset(
    {
        "backup",
        "deleted_only",
        "entry_type",
        "folder_id",
        "order_by",
        "order_dir",
        "page",
        "page_id",
        "parent_id",
        "parent_ids",
        "per_page",
        "query",
        "recent_only",
        "shared_only",
        "starred_only",
        "workspace_id",
    }
)
_STAT_PARAMETERS = frozenset({"entry_id", "identifier", "parent_id", "workspace_id"})
_GLOBAL_LIST_FLAGS = frozenset(
    {"deleted_only", "recent_only", "shared_only", "starred_only"}
)
_GLOBAL_PAGE_IDS = frozenset({"recent", "shared", "starred", "trash"})
_ENTRY_TYPES = frozenset({"folder", "image", "text", "audio", "video", "pdf"})
_ORDER_FIELDS = frozenset({"created_at", "file_size", "name", "updated_at"})
_PAGE_FIELDS = (
    "current_page",
    "last_page",
    "per_page",
    "total",
    "from",
    "to",
    "next_page",
    "prev_page",
)


class OperationRunner:
    """Resolve descriptors, enforce local policy, and call shared handlers.

    Parameters
    ----------
    execution_context : ExecutionContext or None
        Selected profile policy and non-secret credential metadata.
        Defaults to the active configuration when omitted.
    client : DrimeClient or None, optional
        API client to use for remote operations. Created lazily when omitted.
    """

    def __init__(
        self,
        execution_context: ExecutionContext | None = None,
        client: DrimeClient | None = None,
    ) -> None:
        self.execution_context = (
            config.execution_context if execution_context is None else execution_context
        )
        self._client = client
        self._operations = {
            operation.id: operation for operation in build_operation_registry()
        }

    def run(
        self,
        operation_id: str,
        parameters: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a supported operation and return sanitized structured data.

        Parameters
        ----------
        operation_id : str
            Stable ID from the operation registry.
        parameters : Mapping[str, Any] or None, optional
            Operation inputs. Only the documented operation-specific keys are
            accepted.

        Returns
        -------
        dict[str, Any]
            Secret-free operation result data.

        Raises
        ------
        DrimePolicyError
            If the selected profile does not permit the operation.
        DrimeValidationError
            If the operation or its inputs are unsupported or invalid.
        DrimeNotFoundError
            If a requested entry cannot be resolved.
        """
        descriptor = self._operations.get(operation_id)
        if descriptor is None or operation_id not in _READ_ONLY_OPERATION_IDS:
            raise DrimeValidationError(
                "Operation is not available in the read-only runner."
            )

        self._authorize(descriptor)
        values = {} if parameters is None else dict(parameters)
        if operation_id == "agent.capabilities":
            self._reject_unknown_parameters(values, frozenset())
            return build_capabilities(self.execution_context)
        if operation_id == "entry.list":
            normalized = self._normalize_list_parameters(values)
            self._authorize_list_scope(normalized)
            return self._list_entries(normalized)

        normalized_stat = self._normalize_stat_parameters(values)
        return self._stat_entry(normalized_stat)

    def _authorize(self, descriptor: OperationDescriptor) -> None:
        policy = self.execution_context.policy
        requirements = descriptor.requirements
        for action in requirements.policy_actions:
            policy.require(action)
        if requirements.global_view and (
            not policy.allow_global_views or policy.root_folder_id is not None
        ):
            raise DrimePolicyError("The selected profile denies global views.")
        if requirements.workspace_discovery and not policy.allow_workspace_discovery:
            raise DrimePolicyError("The selected profile denies workspace discovery.")

    def _authorize_list_scope(self, parameters: Mapping[str, Any]) -> None:
        policy = self.execution_context.policy
        if any(parameters.get(flag) for flag in _GLOBAL_LIST_FLAGS) or (
            parameters.get("page_id") in _GLOBAL_PAGE_IDS
        ):
            policy.require(Action.GLOBAL_VIEW)
            if not policy.allow_global_views or policy.root_folder_id is not None:
                raise DrimePolicyError("The selected profile denies global file views.")

    @staticmethod
    def _reject_unknown_parameters(
        parameters: Mapping[str, Any], allowed: frozenset[str]
    ) -> None:
        unknown = set(parameters) - allowed
        if unknown:
            raise DrimeValidationError(
                "Unsupported operation input parameter.",
                details={"parameters": sorted(unknown)},
            )

    def _normalize_list_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        self._reject_unknown_parameters(parameters, _LIST_PARAMETERS)
        normalized: dict[str, Any] = {}
        for name in ("workspace_id", "page", "per_page"):
            if name in parameters and parameters[name] is not None:
                minimum = 0 if name == "workspace_id" else 1
                maximum = 100 if name == "per_page" else 1_000_000
                normalized[name] = self._integer(
                    name, parameters[name], minimum=minimum, maximum=maximum
                )
        if "parent_id" in parameters:
            if "parent_ids" in parameters:
                self._invalid("parent_id")
            normalized["parent_ids"] = [
                self._integer("parent_id", parameters["parent_id"], minimum=0)
            ]
        elif "parent_ids" in parameters:
            parents = parameters["parent_ids"]
            if (
                not isinstance(parents, (list, tuple))
                or not parents
                or len(parents) > 100
            ):
                self._invalid("parent_ids")
            normalized["parent_ids"] = [
                self._integer("parent_ids", parent, minimum=0) for parent in parents
            ]
        for name in _GLOBAL_LIST_FLAGS:
            if name in parameters and parameters[name] is not None:
                if type(parameters[name]) is not bool:
                    self._invalid(name)
                normalized[name] = parameters[name]
        if "query" in parameters and parameters["query"] is not None:
            normalized["query"] = self._string("query", parameters["query"], 512)
        if "entry_type" in parameters and parameters["entry_type"] is not None:
            entry_type = self._string("entry_type", parameters["entry_type"], 16)
            if entry_type not in _ENTRY_TYPES:
                self._invalid("entry_type")
            normalized["entry_type"] = entry_type
        for name in ("folder_id", "page_id"):
            if name in parameters and parameters[name] is not None:
                normalized[name] = self._string(name, parameters[name], 256)
        if "backup" in parameters and parameters["backup"] is not None:
            normalized["backup"] = self._integer(
                "backup", parameters["backup"], minimum=0, maximum=1
            )
        if "order_by" in parameters and parameters["order_by"] is not None:
            order_by = self._string("order_by", parameters["order_by"], 32)
            if order_by not in _ORDER_FIELDS:
                self._invalid("order_by")
            normalized["order_by"] = order_by
        if "order_dir" in parameters and parameters["order_dir"] is not None:
            order_dir = self._string("order_dir", parameters["order_dir"], 4).lower()
            if order_dir not in {"asc", "desc"}:
                self._invalid("order_dir")
            normalized["order_dir"] = order_dir
        normalized["workspace_id"] = self._resolve_workspace(
            normalized.get("workspace_id")
        )
        normalized.setdefault("per_page", 50)
        normalized.setdefault("page", 1)
        if "parent_ids" not in normalized:
            policy = self.execution_context.policy
            default_parent = (
                policy.root_folder_id
                if policy.root_folder_id is not None
                else policy.cwd_folder_id
            )
            normalized["parent_ids"] = [
                default_parent if default_parent is not None else 0
            ]
        return normalized

    def _normalize_stat_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        self._reject_unknown_parameters(parameters, _STAT_PARAMETERS)
        if ("entry_id" in parameters) == ("identifier" in parameters):
            self._invalid("entry_id or identifier")
        normalized: dict[str, Any] = {}
        if "entry_id" in parameters:
            normalized["entry_id"] = self._integer(
                "entry_id", parameters["entry_id"], minimum=1
            )
        else:
            normalized["identifier"] = self._string(
                "identifier", parameters["identifier"], 512
            )
        if "parent_id" in parameters and parameters["parent_id"] is not None:
            normalized["parent_id"] = self._integer(
                "parent_id", parameters["parent_id"], minimum=0
            )
        workspace_id = parameters.get("workspace_id")
        if workspace_id is not None:
            workspace_id = self._integer("workspace_id", workspace_id, minimum=0)
        normalized["workspace_id"] = self._resolve_workspace(workspace_id)
        return normalized

    @staticmethod
    def _integer(
        name: str,
        value: Any,
        *,
        minimum: int,
        maximum: int | None = None,
    ) -> int:
        if (
            type(value) is not int
            or value < minimum
            or (maximum is not None and value > maximum)
        ):
            OperationRunner._invalid(name)
        return value

    @staticmethod
    def _string(name: str, value: Any, maximum_length: int) -> str:
        if (
            not isinstance(value, str)
            or not value.strip()
            or "://" in value
            or len(value) > maximum_length
        ):
            OperationRunner._invalid(name)
        return value.strip()

    @staticmethod
    def _invalid(name: str) -> None:
        raise DrimeValidationError(
            f"Invalid operation input: {name}.", details={"parameter": name}
        )

    def _resolve_workspace(self, workspace_id: int | None) -> int:
        return self.execution_context.policy.resolve_workspace(
            self.execution_context.policy.workspace_id
            if workspace_id is None
            else workspace_id
        )

    @property
    def _client_for_request(self) -> DrimeClient:
        if self._client is None:
            self._client = DrimeClient()
        return self._client

    def _list_entries(self, parameters: dict[str, Any]) -> dict[str, Any]:
        result = self._client_for_request.get_file_entries(**parameters)
        entries = FileEntriesResult.from_api_response(result)
        response: dict[str, Any] = {
            "data": [_public_entry(entry) for entry in entries.entries]
        }
        if entries.pagination:
            response.update(
                {
                    field: entries.pagination[field]
                    for field in _PAGE_FIELDS
                    if entries.pagination.get(field) is not None
                }
            )
        return response

    def _stat_entry(self, parameters: dict[str, Any]) -> dict[str, Any]:
        client = self._client_for_request
        workspace_id = parameters["workspace_id"]
        if "entry_id" in parameters:
            entry_id = parameters["entry_id"]
        else:
            entry_id = self._resolve_identifier(
                client,
                parameters["identifier"],
                parameters.get("parent_id"),
                workspace_id,
            )
        response = client.get_file_entry(entry_id, workspace_id=workspace_id)
        entry_data = response.get("fileEntry") if isinstance(response, dict) else None
        if not isinstance(entry_data, dict):
            raise DrimeNotFoundError("Entry not found.")
        return _public_entry(FileEntry.from_dict(entry_data), include_owner=True)

    def _resolve_identifier(
        self,
        client: DrimeClient,
        identifier: str,
        parent_id: int | None,
        workspace_id: int,
    ) -> int:
        try:
            return decode_drime_hash(identifier)
        except ValueError:
            pass
        if identifier.isdecimal():
            return int(identifier)
        if "/" not in identifier:
            try:
                return client.resolve_entry_identifier(
                    identifier,
                    parent_id=self._resolve_parent(parent_id),
                    workspace_id=workspace_id,
                )
            except DrimeNotFoundError as exc:
                raise DrimeNotFoundError("Entry was not found.") from exc

        policy = self.execution_context.policy
        current_parent = self._resolve_parent(parent_id)
        if identifier.startswith("/"):
            current_parent = policy.root_folder_id
        parts = [part for part in identifier.strip("/").split("/") if part]
        if not parts:
            self._invalid("identifier")
        resolved_id = 0
        for index, part in enumerate(parts):
            result = client.get_file_entries(
                workspace_id=workspace_id,
                parent_ids=[current_parent] if current_parent is not None else [0],
                per_page=100,
                query=part,
            )
            entries = FileEntriesResult.from_api_response(result).entries
            matching = next(
                (entry for entry in entries if entry.name == part),
                None,
            )
            if matching is None:
                matching = next(
                    (entry for entry in entries if entry.name.lower() == part.lower()),
                    None,
                )
            if matching is None:
                raise DrimeNotFoundError("Entry path was not found.")
            resolved_id = matching.id
            if index < len(parts) - 1:
                if not matching.is_folder:
                    raise DrimeNotFoundError("A path component is not a folder.")
                current_parent = matching.id
        return resolved_id

    def _resolve_parent(self, parent_id: int | None) -> int | None:
        if parent_id is not None:
            return parent_id
        policy = self.execution_context.policy
        if policy.root_folder_id is not None:
            return policy.root_folder_id
        return policy.cwd_folder_id


def _public_entry(entry: FileEntry, *, include_owner: bool = False) -> dict[str, Any]:
    """Serialize stable entry metadata without URLs or provider hash fields."""
    users: list[dict[str, Any]] = []
    if include_owner and entry.owner is not None:
        users.append(
            {
                "id": entry.owner.id,
                "email": entry.owner.email,
                "owns_entry": True,
            }
        )
    return {
        "id": entry.id,
        "name": entry.name,
        "file_name": entry.file_name,
        "mime": entry.mime,
        "file_size": entry.file_size,
        "parent_id": entry.parent_id,
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
        "deleted_at": entry.deleted_at,
        "type": entry.type,
        "extension": entry.extension,
        "hash": entry.hash,
        "description": entry.description,
        "public": entry.public,
        "workspace_id": entry.workspace_id,
        "owner_id": entry.owner_id,
        "path": entry.path,
        "users": users,
        "file_size_formatted": entry.file_size_formatted,
    }
