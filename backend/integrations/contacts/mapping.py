"""显式、可版本化的 ClientFlow -> CRM 联系人字段映射（CF-033）。

映射不是一个隐式的 ``dict`` 转换：每个源字段都必须在这里声明目标字段，
未声明的自定义字段会抛出 :class:`ContactMappingError`，而不是被静默丢弃。
``version`` 会写入外部记录映射表，并参与幂等键与请求指纹，因此同一份
映射的行为发生变化时不会与旧记录混用。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from backend.integrations.contracts.dto import CanonicalContact, CustomFieldValue


class ContactMappingError(ValueError):
    """字段映射无法安全表达输入时抛出。"""


class MappingKind(StrEnum):
    """映射条目的类别。"""

    CANONICAL = "canonical"
    CUSTOM = "custom"


_CANONICAL_SOURCE_FIELDS = frozenset({"display_name", "email", "phone", "company", "source"})
_CANONICAL_TARGET_FIELDS = frozenset({"full_name", "email", "phone", "company", "source"})
_REQUIRED_TARGET_FIELDS = frozenset({"full_name", "email", "phone", "source"})


def _require_non_empty(value: str, field_name: str) -> None:
    if not value.strip():
        raise ContactMappingError(f"{field_name} must not be empty")


@dataclass(frozen=True, slots=True)
class ContactFieldMapping:
    """一条源字段到 CRM 字段的声明。"""

    source_field: str
    target_field: str
    kind: MappingKind = MappingKind.CANONICAL

    def __post_init__(self) -> None:
        _require_non_empty(self.source_field, "source_field")
        _require_non_empty(self.target_field, "target_field")
        if self.kind is MappingKind.CANONICAL:
            if self.source_field not in _CANONICAL_SOURCE_FIELDS:
                raise ContactMappingError(
                    f"unsupported canonical source field: {self.source_field}"
                )
            if self.target_field not in _CANONICAL_TARGET_FIELDS:
                raise ContactMappingError(
                    f"unsupported canonical target field: {self.target_field}"
                )


@dataclass(frozen=True, slots=True)
class ContactSource:
    """待写入 CRM 的 ClientFlow 联系人快照。

    ``custom_fields`` 的键是 ClientFlow 侧的自定义字段名，必须由映射配置
    显式声明；未声明的键会在写入前被拒绝。
    """

    display_name: str
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    source: str | None = None
    custom_fields: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_non_empty(self.display_name, "display_name")
        for field_name in ("email", "phone", "company", "source"):
            value = getattr(self, field_name)
            if value is not None:
                _require_non_empty(value, field_name)
        for key, value in self.custom_fields.items():
            _require_non_empty(key, "custom field name")
            _require_non_empty(value, f"custom field {key}")


@dataclass(frozen=True, slots=True)
class ContactMappingProfile:
    """一份可版本化的字段映射配置。"""

    version: str
    name: str
    fields: tuple[ContactFieldMapping, ...]
    custom_fields: tuple[ContactFieldMapping, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty(self.version, "version")
        _require_non_empty(self.name, "name")
        canonical = tuple(item for item in self.fields if item.kind is MappingKind.CANONICAL)
        if len(canonical) != len(self.fields):
            raise ContactMappingError("canonical fields must use MappingKind.CANONICAL")
        if any(item.kind is not MappingKind.CUSTOM for item in self.custom_fields):
            raise ContactMappingError("custom fields must use MappingKind.CUSTOM")

        sources = [item.source_field for item in (*self.fields, *self.custom_fields)]
        if len(sources) != len(set(sources)):
            raise ContactMappingError("source fields must be mapped exactly once")
        targets = [item.target_field for item in (*self.fields, *self.custom_fields)]
        if len(targets) != len(set(targets)):
            raise ContactMappingError("target fields must be unique")
        missing = _REQUIRED_TARGET_FIELDS - set(targets)
        if missing:
            raise ContactMappingError(
                f"required target fields are not mapped: {', '.join(sorted(missing))}"
            )

    def map(self, contact: ContactSource) -> CanonicalContact:
        """把快照转换为 provider-neutral upsert 输入。

        未在配置中声明的自定义字段直接失败，确保契约不会静默丢字段。
        """
        canonical_values: dict[str, str] = {}
        for item in self.fields:
            value = getattr(contact, item.source_field)
            if value is not None:
                canonical_values[item.target_field] = value

        custom_by_source = {item.source_field: item.target_field for item in self.custom_fields}
        unknown = sorted(set(contact.custom_fields) - set(custom_by_source))
        if unknown:
            raise ContactMappingError(f"unmapped custom fields: {', '.join(unknown)}")

        mapped_custom = tuple(
            CustomFieldValue(name=custom_by_source[key], value=value)
            for key, value in sorted(contact.custom_fields.items())
        )

        return CanonicalContact(
            full_name=canonical_values["full_name"],
            email=canonical_values.get("email"),
            phone=canonical_values.get("phone"),
            company=canonical_values.get("company"),
            source=canonical_values.get("source"),
            custom_fields=mapped_custom,
        )


DEFAULT_CONTACT_MAPPING = ContactMappingProfile(
    version="2026-12-07.1",
    name="default-clientflow-v1",
    fields=(
        ContactFieldMapping("display_name", "full_name"),
        ContactFieldMapping("email", "email"),
        ContactFieldMapping("phone", "phone"),
        ContactFieldMapping("company", "company"),
        ContactFieldMapping("source", "source"),
    ),
    custom_fields=(
        ContactFieldMapping("tier", "custom_tier", MappingKind.CUSTOM),
        ContactFieldMapping("industry", "custom_industry", MappingKind.CUSTOM),
        ContactFieldMapping("notes", "custom_notes", MappingKind.CUSTOM),
    ),
)
