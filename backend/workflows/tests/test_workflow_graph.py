"""Versioned graph contract tests (CF-040).

Structural validation only: this card stores graphs but does not execute or
type-check nodes.
"""

from __future__ import annotations

import pytest

from backend.workflows.definitions.graph import (
    GRAPH_SCHEMA_VERSION,
    InvalidGraphError,
    canonical_checksum,
    validate_graph,
)


def _graph(*, nodes: list[dict[str, object]] | None = None) -> dict[str, object]:
    return {
        "schema_version": GRAPH_SCHEMA_VERSION,
        "nodes": nodes
        if nodes is not None
        else [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {"id": "validate", "type": "Validate", "version": 1},
        ],
        "edges": [{"from": "trigger", "to": "validate"}],
    }


def test_valid_graph_returns_counts_and_stable_checksum() -> None:
    first = validate_graph(_graph())
    second = validate_graph(_graph())

    assert first.node_count == 2
    assert first.edge_count == 1
    assert first.checksum == second.checksum
    assert len(first.checksum) == 64


def test_checksum_ignores_key_order() -> None:
    graph = _graph()
    reordered = {
        "edges": graph["edges"],
        "nodes": graph["nodes"],
        "schema_version": graph["schema_version"],
    }

    assert canonical_checksum(graph) == canonical_checksum(reordered)


@pytest.mark.parametrize(
    "graph",
    [
        None,
        [],
        {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": []},
        {"schema_version": 999, "nodes": [], "edges": []},
        {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": "nope", "edges": []},
        {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": [], "edges": {}},
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"type": "Validate", "version": 1}],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "version": 1}],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "type": "Validate", "version": 0}],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "type": "Validate", "version": True}],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "type": "Validate", "version": 1, "config": []}],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [
                {"id": "a", "type": "Validate", "version": 1},
                {"id": "a", "type": "Validate", "version": 1},
            ],
            "edges": [],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "type": "Validate", "version": 1}],
            "edges": [{"from": "a", "to": "missing"}],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [{"id": "a", "type": "Validate", "version": 1}],
            "edges": [{"from": "a"}],
        },
        {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "nodes": [],
            "edges": [],
            "unexpected": True,
        },
    ],
)
def test_invalid_graphs_are_rejected(graph: object) -> None:
    with pytest.raises(InvalidGraphError):
        validate_graph(graph)


def test_empty_scaffold_is_accepted_but_not_publishable() -> None:
    scaffold = {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": [], "edges": []}

    assert validate_graph(scaffold).node_count == 0
    with pytest.raises(InvalidGraphError):
        validate_graph(scaffold, require_nodes=True)
