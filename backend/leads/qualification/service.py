"""Lead extraction and summarisation service (CF-051).

The service is a thin orchestration layer over the CF-050 gateway:

1. compose the untrusted extraction text from one lead event and one contact
   snapshot (the text is passed to the gateway only and never persisted);
2. call :class:`~backend.leads.qualification.gateway.AiGateway`, which owns
   the deadline, schema validation, error classification and per-call audit;
3. derive a bounded summary from the validated extraction;
4. append a new immutable result version for the lead.

Failure policy
--------------

Every :class:`~backend.leads.qualification.errors.AiGatewayError` propagates to
the caller unchanged, including the schema-invalid category that may be worth a
bounded repair retry. The service deliberately does **not** catch these errors
and does **not** persist a partial or empty result: an empty extraction would
read downstream as "nothing found" and could silently mis-qualify a lead. No
result row is written when the gateway raises.

Tenant identity is a required argument. Callers must derive it from the
authenticated session; it is never read from the request body, query or headers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from backend.leads.qualification.gateway import AiGateway, ExtractionResult
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.ports import MAX_LEAD_TEXT_LENGTH
from backend.leads.qualification.repository import LeadExtractionResultRepository
from backend.leads.qualification.schema import EXTRACTION_SCHEMA_V1
from backend.leads.qualification.summary import LEAD_SUMMARY_VERSION, build_lead_summary


@dataclass(frozen=True, slots=True)
class ContactSnapshot:
    """The contact fields a caller may add as extraction context.

    These values are synthetic in tests and are only sent to the provider. They
    are never written to the result row or the summary.
    """

    display_name: str
    company: str | None = None
    email: str | None = None
    phone: str | None = None

    def __post_init__(self) -> None:
        if not self.display_name.strip():
            raise ValueError("display_name must not be blank")


@dataclass(frozen=True, slots=True)
class LeadEventSnapshot:
    """The source event used to request an extraction.

    ``message`` is untrusted customer text. It is never persisted; only the
    validated extraction derived from it is stored.
    """

    event_id: UUID
    source: str
    message: str

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("source must not be blank")
        if not self.message.strip():
            raise ValueError("message must not be blank")


class LeadExtractionService:
    """Run one extraction and append its immutable result version."""

    def __init__(
        self,
        gateway: AiGateway,
        repository: LeadExtractionResultRepository,
        *,
        clock: type[datetime] | None = None,
    ) -> None:
        self._gateway = gateway
        self._repository = repository
        # ``clock`` exists for deterministic tests that need the current time
        # but do not want to patch the standard library.
        self._clock = clock or datetime

    def now(self) -> datetime:
        return self._clock.now(UTC)

    async def extract(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        event: LeadEventSnapshot,
        contact: ContactSnapshot,
        schema_version: str | None = None,
        timeout_seconds: float | None = None,
    ) -> LeadExtractionResult:
        """Extract, summarise and append one result version.

        Raises any :class:`~backend.leads.qualification.errors.AiGatewayError`
        from the gateway. Nothing is persisted in that case.
        """
        lead_text = compose_extraction_text(event, contact)
        extraction_result = await self._gateway.extract_lead_fields(
            lead_text,
            schema_version=schema_version or EXTRACTION_SCHEMA_V1,
            timeout_seconds=timeout_seconds,
        )

        return await self._persist(
            tenant_id=tenant_id,
            lead_id=lead_id,
            result=extraction_result,
        )

    async def _persist(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        result: ExtractionResult,
    ) -> LeadExtractionResult:
        version = await self._repository.next_version(tenant_id, lead_id)
        record = LeadExtractionResult(
            tenant_id=tenant_id,
            lead_id=lead_id,
            version=version,
            request_id=result.request_id,
            provider=result.provider,
            model_id=result.model_id,
            prompt_version=result.prompt_version,
            schema_version=result.schema_version,
            summary_strategy_version=LEAD_SUMMARY_VERSION,
            extraction=result.extraction.model_dump(mode="json"),
            summary=build_lead_summary(result.extraction),
            latency_ms=result.latency_ms,
            input_tokens=None if result.usage is None else result.usage.input_tokens,
            output_tokens=None if result.usage is None else result.usage.output_tokens,
            created_at=self.now(),
        )
        await self._repository.save(record)
        await self._repository.commit()
        return record


def compose_extraction_text(
    event: LeadEventSnapshot,
    contact: ContactSnapshot,
) -> str:
    """Build the bounded, labelled text sent to the gateway.

    The labels are fixed and synthetic; the message and contact fields remain
    untrusted data. The result is clamped to the port's maximum length so the
    service never hands the adapter an unbounded string.
    """
    lines: list[str] = ["[联系人快照]"]
    lines.append(f"姓名：{contact.display_name.strip()}")
    if contact.company and contact.company.strip():
        lines.append(f"公司：{contact.company.strip()}")
    if contact.email and contact.email.strip():
        lines.append(f"邮箱：{contact.email.strip()}")
    if contact.phone and contact.phone.strip():
        lines.append(f"电话：{contact.phone.strip()}")
    lines.append("[线索事件]")
    lines.append(f"来源：{event.source.strip()}")
    lines.append(f"内容：{event.message.strip()}")
    text = "\n".join(lines)
    return text[:MAX_LEAD_TEXT_LENGTH]
