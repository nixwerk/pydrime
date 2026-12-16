"""Stable operation descriptors and registry validation."""

from .descriptor import OperationDescriptor
from .registry import (
    OperationRegistryError,
    build_operation_registry,
    validate_operation_registry,
)
from .runner import OperationRunner

__all__ = [
    "OperationDescriptor",
    "OperationRegistryError",
    "OperationRunner",
    "build_operation_registry",
    "validate_operation_registry",
]
