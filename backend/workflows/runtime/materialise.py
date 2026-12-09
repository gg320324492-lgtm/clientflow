"""Materialise a published graph into executable steps (CF-128).

A run is bound to one immutable, published ``WorkflowVersion``.  Before the run
row is written, this module:

1. validates ``graph_json`` with the typed registry validator (unknown node
   types, unsupported versions, a cycle and a missing trigger are all
   rejected);
2. orders the nodes topologically, keeping the graph's own order for ties;
3. returns one :class:`MaterialisedStep` per node.

The trigger is part of the graph but is not executable: it is the origin of
the run, so the service records it as an already-``succeeded`` step.  The
remaining nodes start ``pending``.

This module is pure: it performs no I/O and executes no node.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from backend.workflows.nodes.errors import NodeRegistryError
from backend.workflows.nodes.registry import TRIGGER_NODE_TYPE
from backend.workflows.nodes.validator import validate_registered_graph


@dataclass(frozen=True, slots=True)
class MaterialisedStep:
    """One graph node ready to become a ``workflow_step_run`` row."""

    node_id: str
    node_type: str
    version: int
    config: Mapping[str, Any]
    is_trigger: bool


@dataclass(frozen=True, slots=True)
class MaterialisedGraph:
    """Steps in topological order, plus the graph's edges (CF-133).

    ``edges`` are ``(step_node_id, depends_on_node_id)`` pairs. The service
    persists them as ``workflow_step_dependency`` rows so the scheduler can
    decide startability from the database alone.
    """

    steps: tuple[MaterialisedStep, ...]
    edges: tuple[tuple[str, str], ...]


def materialise_graph(graph: Any) -> MaterialisedGraph:
    """Validate ``graph`` and return its nodes in topological order.

    Raises :class:`~backend.workflows.definitions.graph.InvalidGraphError` (or a
    subclass) when the graph is not publishable.  The caller must not write the
    run in that case.
    """
    validate_registered_graph(graph, require_nodes=True)
    if not isinstance(graph, dict):  # pragma: no cover - guarded by the validator
        raise NodeRegistryError("Graph must be a JSON object.")

    nodes: Sequence[Mapping[str, Any]] = graph["nodes"]
    edges: Sequence[Mapping[str, Any]] = graph["edges"]
    by_id = {node["id"]: node for node in nodes}
    order = _topological_order(
        [node["id"] for node in nodes],
        [(edge["from"], edge["to"]) for edge in edges],
    )

    steps: list[MaterialisedStep] = []
    for node_id in order:
        node = by_id[node_id]
        node_type = str(node["type"])
        steps.append(
            MaterialisedStep(
                node_id=str(node["id"]),
                node_type=node_type,
                version=int(node["version"]),
                config=dict(node.get("config", {})),
                is_trigger=node_type == TRIGGER_NODE_TYPE.value,
            )
        )
    # ``(step_node_id, depends_on_node_id)``: the edge's target depends on its
    # source, which is the direction the runtime gates on.
    return MaterialisedGraph(
        steps=tuple(steps),
        edges=tuple((str(edge["to"]), str(edge["from"])) for edge in edges),
    )


def _topological_order(
    node_ids: Sequence[str],
    edges: Sequence[tuple[str, str]],
) -> list[str]:
    """Kahn's algorithm with the graph's node order as the tie-breaker."""
    position = {node_id: index for index, node_id in enumerate(node_ids)}
    indegree = dict.fromkeys(node_ids, 0)
    outgoing: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for source, target in edges:
        outgoing[source].append(target)
        indegree[target] += 1

    ready = deque(
        sorted((node for node in node_ids if indegree[node] == 0), key=position.__getitem__)
    )
    ordered: list[str] = []
    while ready:
        current = ready.popleft()
        ordered.append(current)
        for target in sorted(outgoing[current], key=position.__getitem__):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)

    if len(ordered) != len(node_ids):  # pragma: no cover - the validator rejects cycles
        raise NodeRegistryError("Graph contains a cycle and cannot be materialised.")
    return ordered
