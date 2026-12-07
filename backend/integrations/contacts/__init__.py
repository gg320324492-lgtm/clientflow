"""联系人 upsert 与字段映射（CF-033）。

公共入口只有 :class:`ContactUpsertService`；它保证所有 CRM 写入先经过
操作台账。映射配置、外部记录模型与仓储均为该入口的支撑部件。
"""

from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactFieldMapping,
    ContactMappingError,
    ContactMappingProfile,
    ContactSource,
    MappingKind,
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
    "ContactFieldMapping",
    "ContactMappingError",
    "ContactMappingProfile",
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
    "MappingKind",
    "SqlContactSourceRepository",
    "SqlCrmContactRecordRepository",
]
