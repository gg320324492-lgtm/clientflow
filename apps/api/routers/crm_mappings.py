"""CRM 外部记录映射与字段映射只读 API（CF-109）。

路由只暴露查询能力：写入仍然只能经过
:class:`~backend.integrations.contacts.service.ContactUpsertService` 的台账
路径。租户范围始终取自服务端派生的 ``TenantContext``；请求体、查询参数与
请求头都不能指定 ``tenant_id``。

跨租户或不存在的外部记录/联系人一律返回同一个 404，不泄露对象存在性。
响应只包含不透明 ID、provider、映射版本与时间戳，不包含姓名、邮箱、电话
等客户字段，也不包含任何凭据。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from apps.api.problems import ApiProblem, problem_response
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.integrations.contacts.mapping import ContactMappingProfile, MappingKind
from backend.integrations.contacts.mapping_registry import (
    DEFAULT_CONTACT_MAPPING_REGISTRY,
    ContactMappingRegistry,
)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.contacts.queries import (
    MAPPING_SORT,
    MAX_PAGE_SIZE,
    CrmMappingPage,
    CrmMappingQueryError,
    CrmMappingQueryService,
    SqlCrmMappingQueryRepository,
)

router = APIRouter(tags=["crm-mappings"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)

_CRM_PREFIX = "/api/v1/integrations/crm"


def get_crm_mapping_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> CrmMappingQueryService:
    """Build the read-only mapping service against the request transaction."""
    return CrmMappingQueryService(SqlCrmMappingQueryRepository(db))


def get_contact_mapping_registry(request: Request) -> ContactMappingRegistry:
    """Return the app-level registry; tests may override it on app state."""
    registry = getattr(request.app.state, "contact_mapping_registry", None)
    if registry is None:
        return DEFAULT_CONTACT_MAPPING_REGISTRY
    return cast(ContactMappingRegistry, registry)


async def crm_mapping_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render mapping query failures as RFC 7807 responses."""
    if not isinstance(exc, CrmMappingQueryError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class CrmMappingItem(BaseModel):
    """一条内部联系人到 CRM 外部记录的映射（不含客户字段内容）。"""

    id: UUID
    contact_id: UUID
    provider: str
    external_contact_id: str
    mapping_version: str
    last_operation_id: UUID
    created_at: datetime
    updated_at: datetime


class CrmMappingListResponse(BaseModel):
    """分页映射列表；排序规则由 ``sort`` 明确给出。"""

    items: list[CrmMappingItem]
    total: int
    limit: int
    offset: int
    sort: str = MAPPING_SORT


class FieldMappingEntry(BaseModel):
    """一条源字段到 CRM 目标字段的声明。"""

    source_field: str
    target_field: str
    kind: MappingKind


class FieldMappingProfileResponse(BaseModel):
    """一份字段映射配置及其版本身份。"""

    version: str
    name: str
    is_default: bool
    available_versions: list[str]
    fields: list[FieldMappingEntry]
    custom_fields: list[FieldMappingEntry]


def _item(record: CrmContactRecord) -> CrmMappingItem:
    return CrmMappingItem(
        id=record.id,
        contact_id=record.contact_id,
        provider=record.provider,
        external_contact_id=record.external_contact_id,
        mapping_version=record.mapping_version,
        last_operation_id=record.last_operation_id,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _page_response(page: CrmMappingPage) -> CrmMappingListResponse:
    return CrmMappingListResponse(
        items=[_item(record) for record in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _profile_response(
    profile: ContactMappingProfile,
    registry: ContactMappingRegistry,
) -> FieldMappingProfileResponse:
    return FieldMappingProfileResponse(
        version=profile.version,
        name=profile.name,
        is_default=profile.version == registry.default_version,
        available_versions=list(registry.available_versions),
        fields=[
            FieldMappingEntry(
                source_field=entry.source_field,
                target_field=entry.target_field,
                kind=entry.kind,
            )
            for entry in profile.fields
        ],
        custom_fields=[
            FieldMappingEntry(
                source_field=entry.source_field,
                target_field=entry.target_field,
                kind=entry.kind,
            )
            for entry in profile.custom_fields
        ],
    )


def _resolve_profile(
    registry: ContactMappingRegistry,
    version: str | None,
) -> ContactMappingProfile:
    profile = registry.resolve(version)
    if profile is None:
        raise ApiProblem(
            status_code=404,
            code="mapping_version_not_found",
            detail="The field mapping version was not found.",
        )
    return profile


@router.get(
    f"{_CRM_PREFIX}/contacts/{{contact_id}}/mappings",
    response_model=CrmMappingListResponse,
    summary="List CRM external record mappings for one contact",
)
async def list_contact_mappings(
    contact_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[CrmMappingQueryService, Depends(get_crm_mapping_service)],
    provider: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CrmMappingListResponse:
    """Return mappings ordered by ``provider``, then newest, then ``id``."""
    page = await service.list_for_contact(
        authz.context.tenant_id,
        contact_id,
        provider=provider,
        limit=limit,
        offset=offset,
    )
    return _page_response(page)


@router.get(
    f"{_CRM_PREFIX}/contact-records",
    response_model=CrmMappingListResponse,
    summary="List tenant-owned CRM external record mappings",
)
async def list_crm_contact_records(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[CrmMappingQueryService, Depends(get_crm_mapping_service)],
    provider: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CrmMappingListResponse:
    """List mappings, optionally filtered by provider.

    Ordering is fixed at ``provider ASC, created_at DESC, id ASC`` so offset
    pagination is reproducible. Use the contact-scoped or external-id routes
    when resolving a specific record; those return 404 for cross-tenant IDs.
    """
    page = await service.list_mappings(
        authz.context.tenant_id,
        provider=provider,
        limit=limit,
        offset=offset,
    )
    return _page_response(page)


@router.get(
    f"{_CRM_PREFIX}/contact-records/by-external-id",
    response_model=CrmMappingItem,
    summary="Resolve the contact mapped to one external CRM record",
)
async def lookup_crm_contact_record(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[CrmMappingQueryService, Depends(get_crm_mapping_service)],
    provider: Annotated[str, Query(min_length=1, max_length=40)],
    external_contact_id: Annotated[str, Query(min_length=1, max_length=200)],
) -> CrmMappingItem:
    """Return the single mapping for ``(provider, external_contact_id)``."""
    record = await service.lookup_by_external_id(
        authz.context.tenant_id,
        provider,
        external_contact_id,
    )
    return _item(record)


@router.get(
    f"{_CRM_PREFIX}/field-mappings",
    response_model=FieldMappingProfileResponse,
    summary="Read the active CRM field mapping configuration",
)
async def get_field_mapping(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    registry: Annotated[ContactMappingRegistry, Depends(get_contact_mapping_registry)],
    version: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
) -> FieldMappingProfileResponse:
    """Return the default version, or the version named by ``version``."""
    profile = _resolve_profile(registry, version)
    return _profile_response(profile, registry)


@router.get(
    f"{_CRM_PREFIX}/field-mappings/{{version}}",
    response_model=FieldMappingProfileResponse,
    summary="Read one versioned CRM field mapping configuration",
)
async def get_field_mapping_version(
    version: Annotated[str, Path(min_length=1, max_length=40)],
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    registry: Annotated[ContactMappingRegistry, Depends(get_contact_mapping_registry)],
) -> FieldMappingProfileResponse:
    """Return a specific mapping version; unknown versions are 404."""
    profile = _resolve_profile(registry, version)
    return _profile_response(profile, registry)
