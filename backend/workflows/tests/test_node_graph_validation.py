"""Registry-aware graph validation (CF-043).

The validator must reject unknown nodes and invalid edges, keep the trigger
fixed and non-editable, exclude P2/invariant names, and accept the durable
WaitUntil schema. Every case is synthetic; nothing is executed or persisted.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from backend.workflows.definitions.graph import InvalidGraphError
from backend.workflows.nodes import NodeConfigurationError, validate_registered_graph


def _node(
    node_id: str,
    node_type: str,
    *,
    version: int = 1,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "type": node_type, "version": version}
    if config is not None:
        node["config"] = config
    return node


def _edge(source: str, target: str) -> dict[str, str]:
    return {"from": source, "to": target}


def _graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schema_version": 1, "nodes": nodes, "edges": edges}


def _valid_graph() -> dict[str, Any]:
    return _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node("validate", "Validate", config={"required_fields": ["email"]}),
            _node("normalize", "Normalize"),
            _node("resolve", "ResolveContact"),
            _node("qualify", "Qualify", config={"rules_ref": "rules-v1"}),
            _node(
                "send",
                "SendEmail",
                config={"template_ref": "welcome", "from_alias_ref": "hello"},
            ),
            _node("stop", "StopCondition", config={"reason": "workflow-complete"}),
        ],
        [
            _edge("trigger", "validate"),
            _edge("validate", "normalize"),
            _edge("normalize", "resolve"),
            _edge("resolve", "qualify"),
            _edge("qualify", "send"),
            _edge("send", "stop"),
        ],
    )


def test_publishable_graph_is_accepted() -> None:
    graph = _valid_graph()
    validation = validate_registered_graph(graph, require_nodes=True)
    assert validation.node_count == 7
    assert validation.edge_count == 6
    assert len(validation.checksum) == 64


def test_validation_does_not_mutate_or_persist_the_graph() -> None:
    graph = _valid_graph()
    snapshot = copy.deepcopy(graph)
    validate_registered_graph(graph, require_nodes=True)
    assert graph == snapshot


def test_draft_may_be_empty_or_partial() -> None:
    validate_registered_graph(_graph([], []), require_nodes=False)
    validate_registered_graph(_graph([_node("validate", "Validate")], []), require_nodes=False)


def test_unknown_node_type_is_rejected() -> None:
    graph = _graph([_node("trigger", "InboundWebhookTrigger"), _node("x", "ManualTrigger")], [])
    with pytest.raises(InvalidGraphError, match="Unknown node type"):
        validate_registered_graph(graph)


def test_notify_is_rejected_as_p2() -> None:
    graph = _graph([_node("notify", "Notify")], [])
    with pytest.raises(InvalidGraphError, match="P2"):
        validate_registered_graph(graph)


def test_event_idempotency_is_rejected_as_ingress_invariant() -> None:
    graph = _graph([_node("dedupe", "EventIdempotency")], [])
    with pytest.raises(InvalidGraphError, match="ingress invariant"):
        validate_registered_graph(graph)


def test_unsupported_version_is_rejected() -> None:
    graph = _graph([_node("validate", "Validate", version=2)], [])
    with pytest.raises(InvalidGraphError, match="supports version"):
        validate_registered_graph(graph)


def test_trigger_configuration_is_rejected_as_not_editable() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger", config={"event": "anything"})],
        [],
    )
    with pytest.raises(NodeConfigurationError, match="not editable"):
        validate_registered_graph(graph)


def test_a_second_trigger_is_rejected() -> None:
    graph = _graph(
        [
            _node("trigger-a", "InboundWebhookTrigger"),
            _node("trigger-b", "InboundWebhookTrigger"),
        ],
        [],
    )
    with pytest.raises(InvalidGraphError, match="at most one trigger"):
        validate_registered_graph(graph)


def test_publish_requires_a_trigger() -> None:
    graph = _graph([_node("validate", "Validate")], [])
    with pytest.raises(InvalidGraphError, match="exactly one InboundWebhookTrigger"):
        validate_registered_graph(graph, require_nodes=True)


def test_publish_rejects_unreachable_orphans() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node("validate", "Validate"),
            _node("orphan", "Normalize"),
        ],
        [_edge("trigger", "validate")],
    )
    with pytest.raises(InvalidGraphError, match="unreachable: orphan"):
        validate_registered_graph(graph, require_nodes=True)


def test_edge_to_unknown_node_is_rejected() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger")],
        [_edge("trigger", "missing")],
    )
    with pytest.raises(InvalidGraphError, match="unknown node"):
        validate_registered_graph(graph)


def test_self_loop_is_rejected() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger"), _node("validate", "Validate")],
        [_edge("validate", "validate")],
    )
    with pytest.raises(InvalidGraphError, match="itself"):
        validate_registered_graph(graph)


def test_duplicate_edge_is_rejected() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger"), _node("validate", "Validate")],
        [_edge("trigger", "validate"), _edge("trigger", "validate")],
    )
    with pytest.raises(InvalidGraphError, match="Duplicate edge"):
        validate_registered_graph(graph)


def test_edge_into_the_trigger_is_rejected() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger"), _node("validate", "Validate")],
        [_edge("trigger", "validate"), _edge("validate", "trigger")],
    )
    with pytest.raises(InvalidGraphError, match="must not have incoming"):
        validate_registered_graph(graph)


def test_edge_out_of_a_terminal_node_is_rejected() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node("stop", "StopCondition", config={"reason": "done"}),
            _node("validate", "Validate"),
        ],
        [_edge("trigger", "stop"), _edge("stop", "validate")],
    )
    with pytest.raises(InvalidGraphError, match="outgoing edges"):
        validate_registered_graph(graph)


def test_cycle_is_rejected() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node("validate", "Validate"),
            _node("normalize", "Normalize"),
        ],
        [
            _edge("trigger", "validate"),
            _edge("validate", "normalize"),
            _edge("normalize", "validate"),
        ],
    )
    with pytest.raises(InvalidGraphError, match="cycle"):
        validate_registered_graph(graph)


def test_wait_until_accepts_durable_schema() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node(
                "wait",
                "WaitUntil",
                config={
                    "due_field": "received_at",
                    "offset_seconds": 3600,
                    "scheduler_job_type": "workflow.step.wait_until",
                },
            ),
        ],
        [_edge("trigger", "wait")],
    )
    validation = validate_registered_graph(graph, require_nodes=True)
    assert validation.node_count == 2


def test_wait_until_rejects_a_negative_offset() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node("wait", "WaitUntil", config={"offset_seconds": -1}),
        ],
        [_edge("trigger", "wait")],
    )
    with pytest.raises(NodeConfigurationError, match="invalid configuration"):
        validate_registered_graph(graph, require_nodes=True)


def test_draft_still_validates_supplied_configuration() -> None:
    graph = _graph([_node("validate", "Validate", config={"unknown": True})], [])
    with pytest.raises(NodeConfigurationError, match="invalid configuration"):
        validate_registered_graph(graph, require_nodes=False)


def test_publish_requires_valid_configuration_for_bare_nodes() -> None:
    graph = _graph(
        [_node("trigger", "InboundWebhookTrigger"), _node("send", "SendEmail")],
        [_edge("trigger", "send")],
    )
    with pytest.raises(NodeConfigurationError, match="invalid configuration"):
        validate_registered_graph(graph, require_nodes=True)


def test_crm_configuration_rejects_credentials() -> None:
    graph = _graph(
        [
            _node("trigger", "InboundWebhookTrigger"),
            _node(
                "crm",
                "CRMUpsert",
                config={"connection_ref": "conn-1", "api_key": "secret-value"},
            ),
        ],
        [_edge("trigger", "crm")],
    )
    with pytest.raises(NodeConfigurationError, match="invalid configuration"):
        validate_registered_graph(graph, require_nodes=True)
