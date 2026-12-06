"""Errors raised by the typed node registry and graph validator (CF-043).

Every error derives from :class:`~backend.workflows.definitions.graph.InvalidGraphError`
so the definition service keeps mapping them to ``InvalidWorkflowInputError``.
The registry is the only authority for node types, versions and configuration;
callers must not accept a node the registry does not know.
"""

from __future__ import annotations

from backend.workflows.definitions.graph import InvalidGraphError


class NodeRegistryError(InvalidGraphError):
    """Base class for typed-registry rejections."""


class UnknownNodeTypeError(NodeRegistryError):
    """The node type is not part of the approved P0/P1 registry."""


class UnsupportedNodeVersionError(NodeRegistryError):
    """The node type exists but the requested schema version is not supported."""


class NodeConfigurationError(NodeRegistryError):
    """The node configuration does not match the typed schema."""
