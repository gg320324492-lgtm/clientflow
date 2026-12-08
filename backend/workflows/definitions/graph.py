"""Versioned workflow graph validation and checksum (CF-040).

The graph contract is intentionally small and stable, so a later typed node
registry can build on it without a schema migration:

``{"schema_version": 1, "nodes": [...], "edges": [...]}``

Each node must declare a stable ``type`` and ``version`` (Module Design §4).
This card validates structure only; it does not execute nodes and does not
enforce the registry's approved type names. That belongs to the typed node
registry card.

A canonical SHA-256 checksum lets a published version be compared without
diffing JSONB, and leaves a stable identity for a future editor.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

GRAPH_SCHEMA_VERSION = 1
MAX_GRAPH_BYTES = 1_000_000
MAX_NODES = 500
MAX_EDGES = 2_000

_GRAPH_KEYS = frozenset({"schema_version", "nodes", "edges"})
_NODE_KEYS = frozenset({"id", "type", "version", "config"})
_EDGE_KEYS = frozenset({"from", "to"})


class InvalidGraphError(ValueError):
    """The supplied graph does not match the versioned graph contract."""


@dataclass(frozen=True, slots=True)
class GraphValidation:
    """Result of validating one graph snapshot."""

    node_count: int
    edge_count: int
    checksum: str


def canonical_checksum(graph: dict[str, Any]) -> str:
    """Return the SHA-256 of the canonical JSON encoding of ``graph``."""
    encoded = json.dumps(
        graph,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_graph(graph: Any, *, require_nodes: bool = False) -> GraphValidation:
    """Validate the graph contract and return its counts and checksum.

    ``require_nodes`` is set for publication, so an empty scaffold draft can be
    saved but an empty workflow cannot become active. Unknown node types are
    accepted here: the typed registry owns that whitelist.
    """
    if not isinstance(graph, dict):
        raise InvalidGraphError("Graph must be a JSON object.")

    unknown = set(graph) - _GRAPH_KEYS
    if unknown:
        raise InvalidGraphError(
            f"Graph has unsupported top-level keys: {', '.join(sorted(unknown))}."
        )

    schema_version = graph.get("schema_version")
    if schema_version != GRAPH_SCHEMA_VERSION:
        raise InvalidGraphError(f"Graph schema_version must be {GRAPH_SCHEMA_VERSION}.")

    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        raise InvalidGraphError("Graph nodes must be a list.")
    if len(nodes) > MAX_NODES:
        raise InvalidGraphError(f"Graph exceeds {MAX_NODES} nodes.")

    edges = graph.get("edges")
    if not isinstance(edges, list):
        raise InvalidGraphError("Graph edges must be a list.")
    if len(edges) > MAX_EDGES:
        raise InvalidGraphError(f"Graph exceeds {MAX_EDGES} edges.")

    if require_nodes and not nodes:
        raise InvalidGraphError("A published workflow must contain at least one node.")

    node_ids: set[str] = set()
    for index, node in enumerate(nodes):
        _validate_node(node, index)
        node_id = node["id"]
        if node_id in node_ids:
            raise InvalidGraphError(f"Duplicate node id: {node_id}.")
        node_ids.add(node_id)

    for index, edge in enumerate(edges):
        _validate_edge(edge, index, node_ids)

    try:
        encoded = json.dumps(graph, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise InvalidGraphError("Graph must be JSON-serializable.") from error
    if len(encoded) > MAX_GRAPH_BYTES:
        raise InvalidGraphError(f"Graph exceeds {MAX_GRAPH_BYTES} bytes.")

    return GraphValidation(
        node_count=len(nodes),
        edge_count=len(edges),
        checksum=canonical_checksum(graph),
    )


def _validate_node(node: Any, index: int) -> None:
    if not isinstance(node, dict):
        raise InvalidGraphError(f"Node at index {index} must be an object.")

    node_id = node.get("id")
    if not isinstance(node_id, str) or not node_id.strip():
        raise InvalidGraphError(f"Node at index {index} has no id.")

    unknown = set(node) - _NODE_KEYS
    if unknown:
        raise InvalidGraphError(
            f"Node {node_id} has unsupported keys: {', '.join(sorted(unknown))}."
        )

    node_type = node.get("type")
    if not isinstance(node_type, str) or not node_type.strip():
        raise InvalidGraphError(f"Node {node_id} has no type.")

    node_version = node.get("version")
    if not isinstance(node_version, int) or isinstance(node_version, bool) or node_version < 1:
        raise InvalidGraphError(f"Node {node_id} must declare an integer version >= 1.")

    if "config" in node and not isinstance(node["config"], dict):
        raise InvalidGraphError(f"Node {node_id} config must be an object.")


def _validate_edge(edge: Any, index: int, node_ids: set[str]) -> None:
    if not isinstance(edge, dict):
        raise InvalidGraphError(f"Edge at index {index} must be an object.")

    source = edge.get("from")
    target = edge.get("to")
    if not isinstance(source, str) or not isinstance(target, str):
        raise InvalidGraphError(f"Edge at index {index} must declare from and to.")

    unknown = set(edge) - _EDGE_KEYS
    if unknown:
        raise InvalidGraphError(
            f"Edge {source}->{target} has unsupported keys: {', '.join(sorted(unknown))}."
        )

    if source not in node_ids:
        raise InvalidGraphError(f"Edge at index {index} references unknown node {source}.")
    if target not in node_ids:
        raise InvalidGraphError(f"Edge at index {index} references unknown node {target}.")
