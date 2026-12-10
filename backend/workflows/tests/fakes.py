"""In-memory ledger and workflow repositories for unit tests.

The fakes mirror the SQL repositories' tenant scoping and append-only
semantics without a database. They are deliberately small: if a service test
passes here but fails against PostgreSQL, the integration test should say why.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAudit,
    WorkflowDefinitionStatus,
    WorkflowVersion,
)
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.runtime.models import (
    ActionProposal,
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepDependency,
    WorkflowStepReview,
    WorkflowStepRun,
)
from backend.workflows.runtime.repository import StepReviewRecord


class FakeOperationRepository:
    def __init__(self) -> None:
        self.operations: list[ExternalOperation] = []
        self.attempts: list[ExternalOperationAttempt] = []
        self.commits = 0
        self.rollbacks = 0

    async def get(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        for operation in self.operations:
            if operation.tenant_id == tenant_id and operation.id == operation_id:
                return operation
        return None

    async def get_by_idempotency_key(
        self,
        tenant_id: UUID,
        idempotency_key: str,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        for operation in self.operations:
            if operation.tenant_id == tenant_id and operation.idempotency_key == idempotency_key:
                return operation
        return None

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        matches = [item for item in self.operations if item.tenant_id == tenant_id]
        if state is not None:
            matches = [item for item in matches if item.state == state]
        if provider is not None:
            matches = [item for item in matches if item.provider == provider]
        return matches[:limit]

    async def list_for_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        return [
            operation
            for operation in self.operations
            if operation.tenant_id == tenant_id and operation.run_id == run_id
        ]

    async def list_for_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        return [
            operation
            for operation in self.operations
            if operation.tenant_id == tenant_id and operation.step_run_id == step_run_id
        ]

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        return sorted(
            (
                item
                for item in self.attempts
                if item.tenant_id == tenant_id and item.operation_id == operation_id
            ),
            key=lambda item: item.sequence,
        )

    async def next_sequence(self, tenant_id: UUID, operation_id: UUID) -> int:
        sequences = [
            item.sequence
            for item in self.attempts
            if item.tenant_id == tenant_id and item.operation_id == operation_id
        ]
        return max(sequences, default=0) + 1

    async def add(self, operation: ExternalOperation) -> None:
        self.operations.append(operation)

    async def add_attempt(self, attempt: ExternalOperationAttempt) -> None:
        self.attempts.append(attempt)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeWorkflowRepository:
    """In-memory implementation of the workflow definition repository protocol.

    Rows get their ids and timestamps when staged, mirroring a flush. Reads are
    tenant-scoped exactly like the SQL repository.
    """

    def __init__(self) -> None:
        self.definitions: dict[UUID, WorkflowDefinition] = {}
        self.versions: dict[UUID, WorkflowVersion] = {}
        self.audits: list[WorkflowDefinitionAudit] = []
        self.commits = 0
        self.rollbacks = 0

    async def get_definition(
        self, tenant_id: UUID, workflow_id: UUID, *, for_update: bool = False
    ) -> WorkflowDefinition | None:
        definition = self.definitions.get(workflow_id)
        if definition is None or definition.tenant_id != tenant_id:
            return None
        return definition

    async def get_definition_by_key(self, tenant_id: UUID, key: str) -> WorkflowDefinition | None:
        return next(
            (
                definition
                for definition in self.definitions.values()
                if definition.tenant_id == tenant_id and definition.key == key
            ),
            None,
        )

    async def list_definitions(
        self,
        tenant_id: UUID,
        *,
        status: WorkflowDefinitionStatus | None = None,
        limit: int = 50,
    ) -> list[WorkflowDefinition]:
        matches = [
            definition
            for definition in self.definitions.values()
            if definition.tenant_id == tenant_id and (status is None or definition.status == status)
        ]
        return matches[:limit]

    async def list_versions(self, tenant_id: UUID, workflow_id: UUID) -> list[WorkflowVersion]:
        return sorted(
            (
                version
                for version in self.versions.values()
                if version.tenant_id == tenant_id and version.workflow_id == workflow_id
            ),
            key=lambda version: version.version_number,
        )

    async def get_version(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        version_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowVersion | None:
        version = self.versions.get(version_id)
        if version is None or version.tenant_id != tenant_id or version.workflow_id != workflow_id:
            return None
        return version

    async def get_version_by_number(
        self, tenant_id: UUID, workflow_id: UUID, version_number: int
    ) -> WorkflowVersion | None:
        return next(
            (
                version
                for version in self.versions.values()
                if version.tenant_id == tenant_id
                and version.workflow_id == workflow_id
                and version.version_number == version_number
            ),
            None,
        )

    async def latest_version(self, tenant_id: UUID, workflow_id: UUID) -> WorkflowVersion | None:
        versions = await self.list_versions(tenant_id, workflow_id)
        return versions[-1] if versions else None

    async def add_definition(self, definition: WorkflowDefinition) -> None:
        _ensure_identity(definition)
        self.definitions[definition.id] = definition

    async def add_version(self, version: WorkflowVersion) -> None:
        _ensure_identity(version)
        self.versions[version.id] = version

    async def add_audit(self, audit: WorkflowDefinitionAudit) -> None:
        _ensure_identity(audit)
        self.audits.append(audit)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeRuntimeRepository:
    """In-memory run/step/attempt repository with the same semantics as SQL."""

    def __init__(
        self,
        versions: Sequence[WorkflowVersion] | None = None,
        definitions: Sequence[WorkflowDefinition] | None = None,
    ) -> None:
        self.runs: dict[UUID, WorkflowRun] = {}
        self.steps: dict[UUID, WorkflowStepRun] = {}
        self.attempts: dict[UUID, WorkflowStepAttempt] = {}
        self.dependencies: list[WorkflowStepDependency] = []
        self.reviews: list[WorkflowStepReview] = []
        #: Test-supplied membership id -> display label for audit projections.
        self.review_actor_labels: dict[UUID, str] = {}
        self.versions = {version.id: version for version in (versions or ())}
        self.definitions = {definition.id: definition for definition in (definitions or ())}
        self.retry_jobs: list[dict[str, object]] = []
        self.commits = 0
        self.rollbacks = 0

    async def get_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowRun | None:
        run = self.runs.get(run_id)
        return run if run is not None and run.tenant_id == tenant_id else None

    async def list_runs(
        self,
        tenant_id: UUID,
        *,
        state: WorkflowRunState | None = None,
        workflow_id: UUID | None = None,
        lead_id: UUID | None = None,
        source: str | None = None,
        error_code: str | None = None,
        started_after: datetime | None = None,
        started_before: datetime | None = None,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
        limit: int = 50,
    ) -> Sequence[WorkflowRun]:
        matches = [run for run in self.runs.values() if run.tenant_id == tenant_id]
        if state is not None:
            matches = [run for run in matches if run.state == state]
        if workflow_id is not None:
            matches = [run for run in matches if run.workflow_id == workflow_id]
        if lead_id is not None:
            matches = [run for run in matches if run.lead_id == lead_id]
        if source == "event":
            matches = [run for run in matches if run.source_event_id is not None]
        elif source == "manual":
            matches = [run for run in matches if run.source_event_id is None]
        if error_code is not None:
            matching_run_ids = {
                step.run_id
                for step in self.steps.values()
                if step.tenant_id == tenant_id and step.error_code == error_code
            }
            matches = [run for run in matches if run.id in matching_run_ids]
        if started_after is not None:
            matches = [
                run
                for run in matches
                if run.started_at is not None and run.started_at >= started_after
            ]
        if started_before is not None:
            matches = [
                run
                for run in matches
                if run.started_at is not None and run.started_at <= started_before
            ]
        if before_created_at is not None:
            matches = [
                run
                for run in matches
                if run.created_at < before_created_at
                or (
                    before_id is not None
                    and run.created_at == before_created_at
                    and run.id < before_id
                )
            ]
        matches.sort(key=lambda run: (run.created_at, run.id), reverse=True)
        return matches[:limit]

    async def get_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepRun | None:
        step = self.steps.get(step_run_id)
        return step if step is not None and step.tenant_id == tenant_id else None

    async def is_step_wait_due(self, tenant_id: UUID, step_run_id: UUID) -> bool:
        step = await self.get_step(tenant_id, step_run_id)
        if step is None or step.due_at is None:
            return False
        return step.due_at <= datetime.now(UTC)

    async def refresh_step(
        self,
        step_run: WorkflowStepRun,
        attribute_names: list[str],
    ) -> None:
        return None

    async def get_step_by_node(
        self,
        tenant_id: UUID,
        run_id: UUID,
        node_id: str,
    ) -> WorkflowStepRun | None:
        for step in self.steps.values():
            if step.tenant_id == tenant_id and step.run_id == run_id and step.node_id == node_id:
                return step
        return None

    async def list_steps(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepRun]:
        return [
            step
            for step in self.steps.values()
            if step.tenant_id == tenant_id and step.run_id == run_id
        ]

    async def get_active_attempt(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowStepAttempt | None:
        for attempt in self.attempts.values():
            if (
                attempt.tenant_id == tenant_id
                and attempt.workflow_step_run_id == step_run_id
                and attempt.state == WorkflowStepAttemptState.STARTED
            ):
                return attempt
        return None

    async def max_attempt_number(self, tenant_id: UUID, step_run_id: UUID) -> int:
        numbers = [
            attempt.attempt_number
            for attempt in self.attempts.values()
            if attempt.tenant_id == tenant_id and attempt.workflow_step_run_id == step_run_id
        ]
        return max(numbers, default=0)

    async def list_attempts(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[WorkflowStepAttempt]:
        matches = [
            attempt
            for attempt in self.attempts.values()
            if attempt.tenant_id == tenant_id and attempt.workflow_step_run_id == step_run_id
        ]
        return sorted(matches, key=lambda attempt: attempt.attempt_number)

    async def get_version(
        self,
        tenant_id: UUID,
        version_id: UUID,
    ) -> WorkflowVersion | None:
        version = self.versions.get(version_id)
        return version if version is not None and version.tenant_id == tenant_id else None

    async def get_definition(
        self,
        tenant_id: UUID,
        workflow_id: UUID,
        *,
        for_update: bool = False,
    ) -> WorkflowDefinition | None:
        definition = self.definitions.get(workflow_id)
        if definition is not None:
            return definition if definition.tenant_id == tenant_id else None
        # A published version belongs to an active automation in production.
        # Tests that need a paused automation register the definition first.
        version = next(
            (
                version
                for version in self.versions.values()
                if version.tenant_id == tenant_id and version.workflow_id == workflow_id
            ),
            None,
        )
        if version is None:
            return None
        definition = WorkflowDefinition(
            id=workflow_id,
            tenant_id=tenant_id,
            key=f"fake-{workflow_id.hex[:8]}",
            name="Fake workflow",
            status=WorkflowDefinitionStatus.ACTIVE,
        )
        self.definitions[workflow_id] = definition
        return definition

    async def add_run(self, run: WorkflowRun) -> None:
        _ensure_identity(run)
        self.runs[run.id] = run

    async def add_step(self, step_run: WorkflowStepRun) -> None:
        _ensure_identity(step_run)
        self.steps[step_run.id] = step_run

    async def add_attempt(self, attempt: WorkflowStepAttempt) -> None:
        _ensure_identity(attempt)
        self.attempts[attempt.id] = attempt

    async def add_step_dependency(self, dependency: WorkflowStepDependency) -> None:
        self.dependencies.append(dependency)

    async def add_step_review(self, review: WorkflowStepReview) -> None:
        # PostgreSQL fills ``created_at`` from ``now()``; the fake mirrors that
        # so audit projections can order the row.
        if review.created_at is None:
            review.created_at = datetime.now(UTC)
        self.reviews.append(review)

    async def list_step_reviews(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[StepReviewRecord]:
        matches = [
            review
            for review in self.reviews
            if review.tenant_id == tenant_id and review.run_id == run_id
        ]
        matches.sort(key=lambda review: (review.created_at, str(review.id)))
        return [
            StepReviewRecord(
                id=review.id,
                tenant_id=review.tenant_id,
                run_id=review.run_id,
                step_id=review.step_id,
                actor_membership_id=review.actor_membership_id,
                actor_label=self.review_actor_labels.get(
                    review.actor_membership_id,
                    f"membership {str(review.actor_membership_id)[:8]}",
                ),
                decision=review.decision,
                reason=review.reason,
                created_at=review.created_at,
            )
            for review in matches
        ]

    async def list_step_dependencies(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[WorkflowStepDependency]:
        return [
            dependency
            for dependency in self.dependencies
            if dependency.tenant_id == tenant_id and dependency.run_id == run_id
        ]

    async def enqueue_retry_job(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        *,
        available_at: datetime | None = None,
        correlation_id: str | None = None,
        request_id: str | None = None,
    ) -> None:
        self.retry_jobs.append(
            {
                "tenant_id": tenant_id,
                "run_id": run_id,
                "step_run_id": step_run_id,
                "available_at": available_at,
                "correlation_id": correlation_id,
                "request_id": request_id,
            }
        )

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeActionProposalRepository:
    """In-memory action proposals with the same tenant scoping as SQL."""

    def __init__(self) -> None:
        self.proposals: dict[UUID, ActionProposal] = {}
        self.commits = 0
        self.rollbacks = 0

    async def get(
        self,
        tenant_id: UUID,
        proposal_id: UUID,
        *,
        for_update: bool = False,
    ) -> ActionProposal | None:
        proposal = self.proposals.get(proposal_id)
        return proposal if proposal is not None and proposal.tenant_id == tenant_id else None

    async def add(self, proposal: ActionProposal) -> None:
        _ensure_identity(proposal)
        self.proposals[proposal.id] = proposal

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


def _ensure_identity(row: object) -> None:
    if getattr(row, "id", None) is None:
        row.id = uuid4()  # type: ignore[attr-defined]
    if isinstance(row, (WorkflowDefinition, WorkflowVersion)):
        if getattr(row, "created_at", None) is None:
            row.created_at = datetime.now(UTC)
        if isinstance(row, WorkflowDefinition) and row.updated_at is None:
            row.updated_at = datetime.now(UTC)
    if isinstance(row, (WorkflowRun, WorkflowStepRun, WorkflowStepAttempt)):
        if getattr(row, "created_at", None) is None:
            row.created_at = datetime.now(UTC)
        if isinstance(row, (WorkflowRun, WorkflowStepRun)) and row.updated_at is None:
            row.updated_at = datetime.now(UTC)
    if isinstance(row, WorkflowDefinitionAudit) and row.occurred_at is None:
        row.occurred_at = datetime.now(UTC)
