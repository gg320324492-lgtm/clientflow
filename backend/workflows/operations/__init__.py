"""External operation ledger and reconciliation (CF-034).

Every external side effect is represented by one tenant-owned
:class:`~backend.workflows.operations.models.ExternalOperation` row. Callers
must *prepare* the row before a provider call, record the provider request id
after submission, and never treat a timeout as success or failure: a timeout
becomes ``outcome_unknown`` and is resolved by reconciliation through an
injected :class:`~backend.workflows.operations.ports.ExternalOperationPort`.

The ledger is the single source of truth for "did we already write this?".
Blind retry is rejected by the state machine, not by convention.
"""
