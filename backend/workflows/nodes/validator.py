"""Registry-aware workflow graph validation (CF-043).

``validate_registered_graph`` composes the CF-040 structural contract with the
typed node registry:

* every node type must be approved and every version supported;
* the trigger is fixed to ``InboundWebhookTrigger``, is unique, has no incoming
  edge and carries no configuration (it is not editable);
* edges must reference known nodes, may not self-loop or duplicate, may not
  enter the trigger or leave a terminal node, and may not form a cycle;
* a publishable graph needs exactly one trigger and every other node reachable
  from it; drafts may be partial so a scaffold can be saved.

The function is pure: it reads a JSON object, performs no I/O, persists
nothing and executes no node.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from backend.workflows.definitions.graph import GraphValidation, validate_graph
from backend.workflows.nodes.errors import (
    NodeConfigurationError,
    NodeRegistryError,
)
from backend.workflows.nodes.registry import (
    NodeDefinition,
    NodeRole,
    ensure_supported_version,
    get_node_definition,
)


@dataclass(frozen=True, slots=True)
class _NodeRecord:
    node_id: str
    definition: NodeDefinition
    version: int


def validate_registered_graph(graph: Any, *, require_nodes: bool = False) -> GraphValidation:
    """Validate a graph against the structural and typed registry contracts.

    ``require_nodes`` is set for publication. Drafts pass ``False``: they may be
    empty or missing a trigger, but any node they do contain is still fully
    type-checked.
    """
    validation = validate_graph(graph, require_nodes=require_nodes)

    if not isinstance(graph, dict):  # pragma: no cover - guarded by validate_graph
        raise NodeRegistryError("Graph must be a JSON object.")
    raw_nodes: list[Any] = graph["nodes"]
    raw_edges: list[Any] = graph["edges"]

    records = _load_nodes(raw_nodes, require_config=require_nodes)
    node_ids = set(records)
    pairs = _load_edges(raw_edges, records)
    _check_trigger(records, require_nodes=require_nodes)
    _check_acyclic(pairs, node_ids)
    if require_nodes:
        _check_reachability(records, pairs)

    return GraphValidation(
        node_count=validation.node_count,
        edge_count=validation.edge_count,
        checksum=validation.checksum,
    )


def _load_nodes(nodes: list[Any], *, require_config: bool) -> dict[str, _NodeRecord]:
    records: dict[str, _NodeRecord] = {}
    for node in nodes:
        if not isinstance(node, dict):  # pragma: no cover - guarded by validate_graph
            raise NodeRegistryError("Node must be a JSON object.")
        node_id = node["id"]
        definition = get_node_definition(node["type"])
        version = node["version"]
        ensure_supported_version(definition, version)

        config = node.get("config", {})
        if not isinstance(config, dict):  # pragma: no cover - guarded by validate_graph
            raise NodeConfigurationError(f"Node {node_id} config must be an object.")
        if definition.editable is False:
            if config:
                raise NodeConfigurationError(
                    f"Node {node_id} ({definition.type_value}) is not editable "
                    "and must not declare configuration."
                )
        elif require_config or "config" in node:
            _validate_config(definition, node_id, config)

        records[node_id] = _NodeRecord(
            node_id=node_id,
            definition=definition,
            version=version,
        )
    return records


def _validate_config(definition: NodeDefinition, node_id: str, config: dict[str, Any]) -> None:
    try:
        definition.config_model.model_validate(config)
    except ValidationError as error:
        raise NodeConfigurationError(
            f"Node {node_id} ({definition.type_value}) has invalid configuration: {error}."
        ) from error


def _load_edges(
    edges: list[Any],
    records: dict[str, _NodeRecord],
) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for edge in edges:
        if not isinstance(edge, dict):  # pragma: no cover - guarded by validate_graph
            raise NodeRegistryError("Edge must be a JSON object.")
        source = edge["from"]
        target = edge["to"]
        if source == target:
            raise NodeRegistryError(f"Edge from {source} to itself is not allowed.")
        if (source, target) in pairs:
            raise NodeRegistryError(f"Duplicate edge from {source} to {target}.")
        pairs.add((source, target))

        source_record = records[source]
        target_record = records[target]
        if source_record.definition.role is NodeRole.TERMINAL:
            raise NodeRegistryError(
                f"Terminal node {source} ({source_record.definition.type_value}) "
                "must not have outgoing edges."
            )
        if target_record.definition.role is NodeRole.TRIGGER:
            raise NodeRegistryError(f"Trigger node {target} must not have incoming edges.")
    return pairs


def _check_trigger(records: dict[str, _NodeRecord], *, require_nodes: bool) -> None:
    triggers = [record for record in records.values() if record.definition.role is NodeRole.TRIGGER]
    if len(triggers) > 1:
        ids = ", ".join(sorted(record.node_id for record in triggers))
        raise NodeRegistryError(f"A workflow may contain at most one trigger; found {ids}.")
    if require_nodes and not triggers:
        raise NodeRegistryError(
            "A published workflow must contain exactly one InboundWebhookTrigger."
        )


def _check_acyclic(pairs: set[tuple[str, str]], node_ids: set[str]) -> None:
    indegree = dict.fromkeys(node_ids, 0)
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for source, target in pairs:
        adjacency[source].append(target)
        indegree[target] += 1

    ready = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    visited = 0
    while ready:
        node_id = ready.popleft()
        visited += 1
        for successor in adjacency[node_id]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                ready.append(successor)
    if visited != len(node_ids):
        raise NodeRegistryError("Workflow edges must not form a cycle.")


def _check_reachability(
    records: dict[str, _NodeRecord],
    pairs: set[tuple[str, str]],
) -> None:
    trigger = next(
        record.node_id for record in records.values() if record.definition.role is NodeRole.TRIGGER
    )
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in records}
    for source, target in pairs:
        adjacency[source].append(target)

    reachable = {trigger}
    queue = deque([trigger])
    while queue:
        node_id = queue.popleft()
        for successor in adjacency[node_id]:
            if successor not in reachable:
                reachable.add(successor)
                queue.append(successor)

    unreachable = sorted(set(records) - reachable)
    if unreachable:
        raise NodeRegistryError(
            "Every node in a published workflow must be reachable from the trigger; "
            f"unreachable: {', '.join(unreachable)}."
        )
