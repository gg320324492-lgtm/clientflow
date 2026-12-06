"""Typed P0/P1 workflow node registry (CF-043).

Import from this package rather than the individual modules:

* :data:`NODE_REGISTRY` is the single authority for approved node types;
* :func:`validate_registered_graph` is the registry-aware graph validator used
  by the definition service for both draft storage and publication.
"""

from __future__ import annotations

from backend.workflows.nodes.errors import (
    NodeConfigurationError,
    NodeRegistryError,
    UnknownNodeTypeError,
    UnsupportedNodeVersionError,
)
from backend.workflows.nodes.registry import (
    APPROVED_NODE_TYPES,
    NODE_REGISTRY,
    NODE_REGISTRY_VERSION,
    TRIGGER_NODE_TYPE,
    NodeDefinition,
    NodeDurability,
    NodeKind,
    NodeRole,
    NodeSideEffect,
    get_node_definition,
    iter_node_definitions,
)
from backend.workflows.nodes.validator import validate_registered_graph

__all__ = [
    "APPROVED_NODE_TYPES",
    "NODE_REGISTRY",
    "NODE_REGISTRY_VERSION",
    "TRIGGER_NODE_TYPE",
    "NodeConfigurationError",
    "NodeDefinition",
    "NodeDurability",
    "NodeKind",
    "NodeRegistryError",
    "NodeRole",
    "NodeSideEffect",
    "UnknownNodeTypeError",
    "UnsupportedNodeVersionError",
    "get_node_definition",
    "iter_node_definitions",
    "validate_registered_graph",
]
