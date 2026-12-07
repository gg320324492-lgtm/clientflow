"""字段映射配置的版本注册表（CF-109）。

CF-033 的字段映射是代码拥有的、可版本化的配置：``ContactMappingProfile``
的 ``version`` 会写入 ``crm_contact_record.mapping_version``，写入路径使用
:data:`~backend.integrations.contacts.mapping.DEFAULT_CONTACT_MAPPING`。本
注册表把「当前默认版本」与「可查询的历史版本」集中暴露给只读 API。

不引入数据库表：映射定义本身不可由租户在运行时修改，任何变更都必须经过
代码审查并生成新的版本身份；``crm_contact_record`` 只保存版本字符串，因此
历史映射仍可追溯。
"""

from __future__ import annotations

from collections.abc import Iterable
from types import MappingProxyType

from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactMappingProfile,
)


class ContactMappingRegistryError(ValueError):
    """注册表配置冲突。"""


class ContactMappingRegistry:
    """按版本索引的字段映射配置集合。"""

    def __init__(
        self,
        *,
        default: ContactMappingProfile,
        profiles: Iterable[ContactMappingProfile] = (),
    ) -> None:
        indexed: dict[str, ContactMappingProfile] = {default.version: default}
        for profile in profiles:
            existing = indexed.get(profile.version)
            if existing is not None and existing is not profile:
                raise ContactMappingRegistryError(f"duplicate mapping version: {profile.version}")
            indexed[profile.version] = profile
        self._profiles = MappingProxyType(indexed)
        self._default = default

    @property
    def default(self) -> ContactMappingProfile:
        """当前写入路径使用的字段映射配置。"""
        return self._default

    @property
    def default_version(self) -> str:
        """当前默认版本号。"""
        return self._default.version

    @property
    def available_versions(self) -> tuple[str, ...]:
        """可供查询的版本号，默认版本排在最前。"""
        return tuple(self._profiles)

    def get(self, version: str) -> ContactMappingProfile | None:
        """按版本号读取配置；未知版本返回 ``None``。"""
        return self._profiles.get(version)

    def resolve(self, version: str | None = None) -> ContactMappingProfile | None:
        """解析请求版本；``None`` 表示当前默认版本，未知版本返回 ``None``。"""
        if version is None:
            return self._default
        return self._profiles.get(version)


DEFAULT_CONTACT_MAPPING_REGISTRY = ContactMappingRegistry(
    default=DEFAULT_CONTACT_MAPPING,
)
