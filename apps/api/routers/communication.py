"""租户作用域的通信许可证据 API（CF-107）。

两个端点都只操作 ``communication_permission_evidence``：

* ``GET`` 按收件人 + 渠道 + 消息目的读取证据历史，需要 ``communication:read``；
* ``POST`` 追加一条证据，需要 ``communication:manage``（Admin 及以上）。

边界：

* 租户永远来自服务端 ``TenantContext``；请求体不接受 ``tenant_id``。
* 收件人标识在查询/入库前统一规范化；响应只返回脱敏形式，原文绝不回显，
  也不写入错误信息或日志。
* 本模块不判断能否发送，也不调用任何模型。许可状态只能由人工/导入/供应商/
  系统证据显式给出；``EvidenceSource`` 没有 ``ai``/``model`` 取值。
* 追加接口对完全相同的业务事件返回 409，不静默重复写入；数据库追加式触发器
  仍是 UPDATE/DELETE 的最终防线。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from backend.communication.models import (
    CommunicationChannel,
    CommunicationPermissionEvidence,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.service import (
    append_permission_evidence,
    find_permission_evidence_conflict,
    load_permission_evidence,
)
from backend.communication.suppression import normalize_recipient_identifier
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService

router = APIRouter(prefix="/api/v1/communication", tags=["communication"])

require_communication_read = require_permission(Permission.COMMUNICATION_READ)
require_communication_manage = require_permission(Permission.COMMUNICATION_MANAGE)

MAX_RECIPIENT_IDENTIFIER_LENGTH = 320


def mask_recipient_identifier(normalized: str) -> str:
    """Return the only recipient form allowed in a response.

    ``alice@example.test`` becomes ``a***@example.test``. The local part is
    never returned beyond its first character, so the response cannot be used
    to recover the address. A value without an ``@`` is fully masked.
    """

    local, separator, domain = normalized.partition("@")
    if not separator:
        return "***"
    return f"{local[:1] or '*'}***@{domain}"


def _normalize_for_request(value: str) -> str:
    """Normalize a caller-supplied identifier or fail without echoing it."""

    try:
        normalized = normalize_recipient_identifier(value)
    except (TypeError, ValueError):
        raise ApiProblem(
            status_code=422,
            code="recipient_identifier_invalid",
            detail="The recipient identifier is not a valid lookup key.",
        ) from None
    if len(normalized) > MAX_RECIPIENT_IDENTIFIER_LENGTH:
        raise ApiProblem(
            status_code=422,
            code="recipient_identifier_invalid",
            detail="The recipient identifier is not a valid lookup key.",
        )
    return normalized


class PermissionEvidenceItem(BaseModel):
    """A permission evidence row with the recipient identifier masked."""

    id: UUID
    recipient_identifier_masked: str
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    status: EvidenceStatus
    source: EvidenceSource
    captured_at: datetime
    evidence_ref: str
    policy_version: str
    created_at: datetime


class PermissionEvidenceListResponse(BaseModel):
    items: list[PermissionEvidenceItem]


class PermissionEvidenceCreateRequest(BaseModel):
    """Append input.

    ``recipient_identifier`` deliberately has no Pydantic length constraint:
    FastAPI includes the rejected ``input`` in validation errors, which would
    echo the identifier. It is validated by :func:`_normalize_for_request`
    instead. ``extra="forbid"`` rejects a caller-supplied ``tenant_id``.
    """

    model_config = ConfigDict(extra="forbid")

    recipient_identifier: str
    channel: CommunicationChannel
    message_purpose: MessagePurpose
    status: EvidenceStatus
    source: EvidenceSource
    captured_at: datetime
    evidence_ref: str = Field(min_length=1, max_length=200)
    policy_version: str = Field(min_length=1, max_length=64)

    @field_validator("captured_at")
    @classmethod
    def _captured_at_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        return value

    @field_validator("evidence_ref", "policy_version")
    @classmethod
    def _must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


def _to_item(
    evidence: CommunicationPermissionEvidence,
    *,
    masked_recipient: str,
) -> PermissionEvidenceItem:
    return PermissionEvidenceItem(
        id=evidence.id,
        recipient_identifier_masked=masked_recipient,
        channel=evidence.channel,
        message_purpose=evidence.message_purpose,
        status=evidence.status,
        source=evidence.source,
        captured_at=evidence.captured_at,
        evidence_ref=evidence.evidence_ref,
        policy_version=evidence.policy_version,
        created_at=evidence.created_at,
    )


@router.get("/permission-evidence", response_model=PermissionEvidenceListResponse)
async def list_permission_evidence(
    recipient_identifier: Annotated[
        str,
        Query(description="Recipient address; normalized server-side and never echoed."),
    ],
    channel: Annotated[CommunicationChannel, Query()],
    message_purpose: Annotated[MessagePurpose, Query()],
    authorization: Annotated[AuthorizationService, Depends(require_communication_read)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PermissionEvidenceListResponse:
    """Return one recipient's evidence history, newest first."""

    normalized = _normalize_for_request(recipient_identifier)
    rows = await load_permission_evidence(
        session,
        tenant_id=authorization.context.tenant_id,
        recipient_identifier=normalized,
        channel=channel,
        message_purpose=message_purpose,
    )
    masked = mask_recipient_identifier(normalized)
    return PermissionEvidenceListResponse(
        items=[_to_item(row, masked_recipient=masked) for row in rows],
    )


@router.post(
    "/permission-evidence",
    dependencies=[Depends(require_csrf)],
    response_model=PermissionEvidenceItem,
    status_code=201,
)
async def create_permission_evidence(
    payload: PermissionEvidenceCreateRequest,
    authorization: Annotated[AuthorizationService, Depends(require_communication_manage)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> PermissionEvidenceItem:
    """Append one explicit evidence event.

    ``source`` is an :class:`EvidenceSource` enum: ``ai`` and ``model`` are not
    representable, so free text or model output cannot claim consent. The
    database schema additionally requires non-empty ``evidence_ref`` and
    ``policy_version``.
    """

    normalized = _normalize_for_request(payload.recipient_identifier)
    tenant_id = authorization.context.tenant_id

    conflict = await find_permission_evidence_conflict(
        session,
        tenant_id=tenant_id,
        recipient_identifier=normalized,
        channel=payload.channel,
        message_purpose=payload.message_purpose,
        status=payload.status,
        source=payload.source,
        captured_at=payload.captured_at,
        evidence_ref=payload.evidence_ref,
        policy_version=payload.policy_version,
    )
    if conflict is not None:
        raise ApiProblem(
            status_code=409,
            code="permission_evidence_conflict",
            detail=(
                "An identical permission evidence record already exists; "
                "append a new event instead of rewriting history."
            ),
        )

    evidence = await append_permission_evidence(
        session,
        tenant_id=tenant_id,
        recipient_identifier=normalized,
        channel=payload.channel,
        message_purpose=payload.message_purpose,
        status=payload.status,
        source=payload.source,
        captured_at=payload.captured_at,
        evidence_ref=payload.evidence_ref,
        policy_version=payload.policy_version,
    )
    # Build the response before commit so the server-generated ``created_at``
    # is captured while the row is still attached and loaded.
    response = _to_item(
        evidence,
        masked_recipient=mask_recipient_identifier(normalized),
    )
    await session.commit()
    return response
