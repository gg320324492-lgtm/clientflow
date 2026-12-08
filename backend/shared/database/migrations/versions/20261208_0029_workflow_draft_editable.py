"""draft workflow versions become editable (CF-091A)

Revision ID: 0029_workflow_draft_editable
Revises: 0028_workflow_step_due_at
Create Date: 2026-12-08

OD-23 keeps published history fully immutable but lets a ``draft`` version
carry an editable buffer:

* ``tenant_id``, ``workflow_id`` and ``version_number`` stay immutable in
  every status;
* ``graph_json`` and ``checksum`` may change only while ``OLD.status =
  'draft'``;
* any update to a row whose ``OLD.status = 'published'`` is rejected;
* status values remain limited to ``draft`` / ``published``.

The audit vocabulary gains ``draft_updated``, so the existing check constraint
is widened in the same migration; otherwise an insert would fail at the
database even though the application allows the action.

Downgrade restores the original strict trigger function byte for byte and the
previous six-value audit constraint.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0029_workflow_draft_editable"
down_revision: str | None = "0028_workflow_step_due_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_AUDIT_ACTIONS = (
    "created",
    "draft_created",
    "published",
    "rolled_back",
    "paused",
    "resumed",
)
_NEW_AUDIT_ACTIONS = (*_OLD_AUDIT_ACTIONS, "draft_updated")


def _audit_check(actions: tuple[str, ...]) -> str:
    values = ", ".join(f"'{value}'" for value in actions)
    return f"action IN ({values})"


# Original CF-040 function, restored verbatim on downgrade.
_STRICT_TRIGGER_FUNCTION = """
CREATE OR REPLACE FUNCTION workflow_version_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.workflow_id <> OLD.workflow_id
       OR NEW.version_number <> OLD.version_number
       OR NEW.graph_json <> OLD.graph_json
       OR NEW.checksum <> OLD.checksum THEN
        RAISE EXCEPTION
            'workflow version identity and graph are immutable';
    END IF;
    IF OLD.status = 'published' THEN
        RAISE EXCEPTION 'published workflow versions are immutable';
    END IF;
    IF NEW.status NOT IN ('draft', 'published') THEN
        RAISE EXCEPTION 'invalid workflow version status';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_EDITABLE_DRAFT_TRIGGER_FUNCTION = """
CREATE OR REPLACE FUNCTION workflow_version_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.tenant_id <> OLD.tenant_id
       OR NEW.workflow_id <> OLD.workflow_id
       OR NEW.version_number <> OLD.version_number THEN
        RAISE EXCEPTION 'workflow version identity is immutable';
    END IF;
    IF OLD.status = 'published' THEN
        RAISE EXCEPTION 'published workflow versions are immutable';
    END IF;
    IF (NEW.graph_json IS DISTINCT FROM OLD.graph_json
        OR NEW.checksum IS DISTINCT FROM OLD.checksum)
       AND OLD.status <> 'draft' THEN
        RAISE EXCEPTION
            'only draft workflow versions may change graph or checksum';
    END IF;
    IF NEW.status NOT IN ('draft', 'published') THEN
        RAISE EXCEPTION 'invalid workflow version status';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.execute(_EDITABLE_DRAFT_TRIGGER_FUNCTION)
    op.drop_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        type_="check",
    )
    op.create_check_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        _audit_check(_NEW_AUDIT_ACTIONS),
    )


def downgrade() -> None:
    op.execute(_STRICT_TRIGGER_FUNCTION)
    op.drop_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        type_="check",
    )
    op.create_check_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        _audit_check(_OLD_AUDIT_ACTIONS),
    )
