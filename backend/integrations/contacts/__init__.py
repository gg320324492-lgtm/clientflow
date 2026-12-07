"""联系人 upsert、字段映射与只读映射查询（CF-033 / CF-109）。

公共写入入口只有 :class:`ContactUpsertService`；它保证所有 CRM 写入先经过
操作台账。映射配置、外部记录模型与仓储均为该入口的支撑部件。只读查询由
:class:`CrmMappingQueryService` 提供，不暴露任何写路径。
"""

from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactFieldMapping,
    ContactMappingError,
    ContactMappingProfile,
    ContactSource,
    MappingKind,
)
from backend.integrations.contacts.mapping_registry import (
    DEFAULT_CONTACT_MAPPING_REGISTRY,
    ContactMappingRegistry,
    ContactMappingRegistryError,
)
from backend.integrations.contacts.queries import (
    ContactNotFoundError,
    CrmMappingNotFoundError,
    CrmMappingPage,
    CrmMappingQueryError,
    CrmMappingQueryRepository,
    CrmMappingQueryService,
    SqlCrmMappingQueryRepository,
)
from backend.integrations.contacts.repository import (
    CrmContactRecordRepository,
    SqlCrmContactRecordRepository,
)
from backend.integrations.contacts.service import (
    ContactSourceNotFoundError,
    ContactSyncError,
    ContactSyncResult,
    ContactSyncState,
    ContactUpsertInFlightError,
    ContactUpsertService,
)
from backend.integrations.contacts.sources import (
    ContactSourceRepository,
    ContactSourceSnapshot,
    SqlContactSourceRepository,
)

__all__ = [
    "DEFAULT_CONTACT_MAPPING",
    "DEFAULT_CONTACT_MAPPING_REGISTRY",
    "ContactFieldMapping",
    "ContactMappingError",
    "ContactMappingProfile",
    "ContactMappingRegistry",
    "ContactMappingRegistryError",
    "ContactNotFoundError",
    "ContactSource",
    "ContactSourceNotFoundError",
    "ContactSourceRepository",
    "ContactSourceSnapshot",
    "ContactSyncError",
    "ContactSyncResult",
    "ContactSyncState",
    "ContactUpsertInFlightError",
    "ContactUpsertService",
    "CrmContactRecordRepository",
    "CrmMappingNotFoundError",
    "CrmMappingPage",
    "CrmMappingQueryError",
    "CrmMappingQueryRepository",
    "CrmMappingQueryService",
    "MappingKind",
    "SqlContactSourceRepository",
    "SqlCrmContactRecordRepository",
    "SqlCrmMappingQueryRepository",
]
