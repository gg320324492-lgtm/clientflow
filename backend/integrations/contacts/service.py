"""联系人 upsert 的唯一写入路径（CF-033）。

调用顺序被固化为：

1. 读取租户内的联系人快照；
2. 用显式映射配置生成 provider-neutral 输入；
3. 计算稳定指纹与幂等键；
4. ``prepare`` 台账行；
5. ``mark_submitted``；
6. 调用 CRM adapter；
7. 成功则写映射并 ``mark_confirmed``；超时/未知则 ``mark_outcome_unknown``，
   交给对账；确定性失败则 ``mark_failed``。

本模块不暴露任何绕过台账直接调用 adapter 的公共入口。去重键选择见
:data:`DEDUPLICATION_STRATEGY`。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactMappingProfile,
    ContactSource,
)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.contacts.repository import CrmContactRecordRepository
from backend.integrations.contacts.sources import ContactSourceRepository
from backend.integrations.contracts.dto import CanonicalContact, UpsertAction
from backend.integrations.contracts.errors import CrmAdapterError, CrmOutcomeUnknownError
from backend.integrations.contracts.ports import CrmAdapterPort
from backend.workflows.operations.models import (
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.operations.service import OperationLedgerService

DEDUPLICATION_STRATEGY = (
    "优先使用 crm_contact_record 中已确认的外部记录 ID；没有映射时以规范化"
    "邮箱作为 CRM 侧去重键（邮箱是现有最强稳定标识，电话可被回收、姓名不唯一）。"
)

_CONTACT_OPERATION_TYPE = "contact_upsert"
_IDEMPOTENCY_PREFIX = "crm-contact-upsert"


class ContactSyncError(Exception):
    """联系人同步失败基类。"""


class ContactSourceNotFoundError(ContactSyncError):
    """联系人不存在，或属于其他租户。"""


class ContactUpsertInFlightError(ContactSyncError):
    """同一写入仍在进行中或结果未知，必须先对账。"""


class ContactSyncState(StrEnum):
    """同步调用结束时的台账状态。"""

    CONFIRMED = "confirmed"
    REPLAYED = "replayed"
    OUTCOME_UNKNOWN = "outcome_unknown"


@dataclass(frozen=True, slots=True)
class ContactSyncResult:
    """一次联系人同步的可安全展示结果。"""

    contact_id: UUID
    operation_id: UUID
    state: ContactSyncState
    external_contact_id: str | None = None
    action: UpsertAction | None = None
    mapping_version: str | None = None


def utc_now() -> datetime:
    """默认时钟；测试注入确定性时钟。"""
    return datetime.now(UTC)


class ContactUpsertService:
    """把 ClientFlow 联系人安全写入 CRM。"""

    def __init__(
        self,
        *,
        contacts: ContactSourceRepository,
        records: CrmContactRecordRepository,
        adapter: CrmAdapterPort,
        ledger: OperationLedgerService,
        provider: str,
        mapping: ContactMappingProfile = DEFAULT_CONTACT_MAPPING,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._contacts = contacts
        self._records = records
        self._adapter = adapter
        self._ledger = ledger
        self._provider = provider
        self._mapping = mapping
        self._clock = clock

    async def sync(
        self,
        tenant_id: UUID,
        contact_id: UUID,
        *,
        custom_fields: Mapping[str, str] | None = None,
        actor: str = "system",
    ) -> ContactSyncResult:
        """同步一个联系人；重复调用不会创建重复的 CRM 记录。"""
        snapshot = await self._contacts.get(tenant_id, contact_id)
        if snapshot is None:
            raise ContactSourceNotFoundError("contact was not found in this tenant")

        merged_custom_fields = dict(snapshot.custom_fields)
        merged_custom_fields.update(custom_fields or {})
        canonical = self._mapping.map(
            ContactSource(
                display_name=snapshot.display_name,
                email=snapshot.email,
                phone=snapshot.phone,
                company=snapshot.company,
                source=snapshot.source,
                custom_fields=merged_custom_fields,
            )
        )

        existing = await self._records.get_by_contact(
            tenant_id, self._provider, contact_id, for_update=True
        )
        if existing is not None:
            canonical = replace(canonical, external_id=existing.external_contact_id)

        fingerprint = self._request_fingerprint(contact_id, canonical)
        idempotency_key = self._idempotency_key(contact_id, fingerprint)

        prepared = await self._ledger.prepare(
            tenant_id,
            provider=self._provider,
            operation_type=_CONTACT_OPERATION_TYPE,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            integration_id=None,
        )
        operation = prepared.operation

        if operation.state is not ExternalOperationState.PREPARED:
            if operation.state is ExternalOperationState.CONFIRMED:
                # 重复同步：adapter 绝不再被调用一次。
                return ContactSyncResult(
                    contact_id=contact_id,
                    operation_id=operation.id,
                    state=ContactSyncState.REPLAYED,
                    external_contact_id=(
                        existing.external_contact_id if existing is not None else None
                    ),
                    action=UpsertAction.UNCHANGED,
                    mapping_version=(existing.mapping_version if existing is not None else None),
                )
            raise ContactUpsertInFlightError(
                f"operation is {operation.state.value}; reconcile it before writing again"
            )

        await self._ledger.mark_submitted(tenant_id, operation.id, actor=actor)

        try:
            upserted = await self._adapter.upsert_contact(canonical)
        except CrmOutcomeUnknownError:
            await self._ledger.mark_outcome_unknown(
                tenant_id,
                operation.id,
                error_code="crm_outcome_unknown",
                actor=actor,
            )
            return ContactSyncResult(
                contact_id=contact_id,
                operation_id=operation.id,
                state=ContactSyncState.OUTCOME_UNKNOWN,
                mapping_version=self._mapping.version,
            )
        except CrmAdapterError as error:
            error_class = (
                OperationErrorClass.TRANSIENT if error.retryable else OperationErrorClass.PERMANENT
            )
            await self._ledger.mark_failed(
                tenant_id,
                operation.id,
                error_class=error_class,
                error_code=f"crm_{error.category.value}",
                actor=actor,
            )
            raise

        external_contact_id = upserted.contact.external_id
        if existing is None:
            await self._records.add(
                CrmContactRecord(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    contact_id=contact_id,
                    provider=self._provider,
                    external_contact_id=external_contact_id,
                    mapping_version=self._mapping.version,
                    last_operation_id=operation.id,
                )
            )
        else:
            existing.external_contact_id = external_contact_id
            existing.mapping_version = self._mapping.version
            existing.last_operation_id = operation.id
            existing.updated_at = self._clock()
        await self._records.commit()

        await self._ledger.mark_confirmed(
            tenant_id,
            operation.id,
            provider_request_id=external_contact_id,
            actor=actor,
        )
        return ContactSyncResult(
            contact_id=contact_id,
            operation_id=operation.id,
            state=ContactSyncState.CONFIRMED,
            external_contact_id=external_contact_id,
            action=upserted.action,
            mapping_version=self._mapping.version,
        )

    def _request_fingerprint(
        self,
        contact_id: UUID,
        canonical: CanonicalContact,
    ) -> str:
        payload = {
            "contact_id": str(contact_id),
            "mapping_version": self._mapping.version,
            "provider": self._provider,
            "full_name": canonical.full_name,
            "email": canonical.email,
            "phone": canonical.phone,
            "company": canonical.company,
            # 外部记录 ID 是由映射表推导出的路由信息，不属于期望写入内容；
            # 若把它算进指纹，第二次同步会得到不同的幂等键，无法回放。
            "source": canonical.source,
            "custom_fields": [[field.name, field.value] for field in canonical.custom_fields],
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _idempotency_key(self, contact_id: UUID, fingerprint: str) -> str:
        """稳定键：provider + 联系人 + 映射版本 + 请求指纹前缀。

        同一联系人在同一映射版本下重复提交完全相同的字段时，键不变，台账
        直接回放已确认结果；字段变化则键变化，走一次正常的更新。
        """
        return (
            f"{_IDEMPOTENCY_PREFIX}:{self._provider}:{contact_id}:"
            f"{self._mapping.version}:{fingerprint[:32]}"
        )
