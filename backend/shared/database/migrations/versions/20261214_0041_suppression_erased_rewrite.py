"""allow the OD-29 erased rewrite on suppression rows (CF-185)

Revision ID: 0041_suppression_erased
Revises: 0040_dsr_request

``communication_suppression`` has an append-only trigger that rejects every
UPDATE, but OD-29 erasure is exactly one controlled UPDATE: the plaintext
address is replaced by its salted hash and ``erased_at`` is stamped. CF-114
added the column and the DSR code without relaxing the trigger, so on a real
schema the rewrite failed (the integration test did not install the trigger).

This migration installs a table-specific function that permits **only** that
transition (plaintext -> ``hmac-sha256:...``, ``erased_at`` NULL -> timestamp,
no other column changed). Every other UPDATE and every DELETE still raises.
The shared ``communication_reject_mutation`` function is unchanged for the
other append-only tables.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0041_suppression_erased"
down_revision: str | None = "0040_dsr_request"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TRIGGER_NAME = "communication_suppression_append_only"
_TABLE_NAME = "communication_suppression"

_ALLOW_ERASED_REWRITE_SQL = """
CREATE OR REPLACE FUNCTION communication_suppression_allow_erased_rewrite()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'UPDATE'
        AND OLD.erased_at IS NULL
        AND NEW.erased_at IS NOT NULL
        AND OLD.recipient_identifier NOT LIKE 'hmac-sha256:%'
        AND NEW.recipient_identifier LIKE 'hmac-sha256:%'
        AND NEW.id = OLD.id
        AND NEW.tenant_id = OLD.tenant_id
        AND NEW.channel = OLD.channel
        AND NEW.reason = OLD.reason
        AND NEW.source = OLD.source
        AND NEW.captured_at = OLD.captured_at
        AND NEW.policy_version = OLD.policy_version
        AND NEW.created_at = OLD.created_at
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION
        'communication history is append-only: % on % is not permitted',
        TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
"""


def upgrade() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER_NAME} ON {_TABLE_NAME}")
    op.execute(_ALLOW_ERASED_REWRITE_SQL)
    op.execute(
        f"""
        CREATE TRIGGER {_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON {_TABLE_NAME}
        FOR EACH ROW EXECUTE FUNCTION communication_suppression_allow_erased_rewrite();
        """
    )


def downgrade() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER_NAME} ON {_TABLE_NAME}")
    op.execute("DROP FUNCTION IF EXISTS communication_suppression_allow_erased_rewrite()")
    op.execute(
        f"""
        CREATE TRIGGER {_TRIGGER_NAME}
        BEFORE UPDATE OR DELETE ON {_TABLE_NAME}
        FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
        """
    )
