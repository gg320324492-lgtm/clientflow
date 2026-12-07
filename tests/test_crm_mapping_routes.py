"""Route contracts for the CRM mapping read API (CF-109).

The query service is faked at the dependency boundary so the real Pydantic
models, permission checks and RFC 7807 mapping run without a database.
Tenant scope is asserted from the server-derived ``TenantContext``: a request
can never name another tenant.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.crm_mappings import get_crm_mapping_service
from apps.api.settings import Settings
from backend.identity.authorization.errors import PermissionDeniedError
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.integrations.contacts.mapping import (
    DEFAULT_CONTACT_MAPPING,
    ContactMappingProfile,
)
from backend.integrations.contacts.mapping_registry import (
    ContactMappingRegistry,
    ContactMappingRegistryError,
)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.contacts.queries import (
    ContactNotFoundError,
    CrmMappingNotFoundError,
    CrmMappingPage,
)

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
CONTACT_ID = UUID("55555555-5555-4555-8555-555555555555")
OTHER_CONTACT_ID = UUID("66666666-6666-4666-8666-666666666666")
OPERATION_ID = UUID("77777777-7777-4777-8777-777777777777")
BASE_TIME = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    """Readiness probe that never touches a database."""

    async def check(self) -> None:
        return None


class DenyingAuthorizationService:
    """Authorization stub that rejects every permission."""

    def require_permission(self, permission: Permission) -> None:
        raise PermissionDeniedError(permission)


def _context(
    role: MembershipRole = MembershipRole.VIEWER,
    tenant_id: UUID = TENANT_ID,
) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _record(
    *,
    provider: str = "mock-crm",
    external_contact_id: str = "ext-1",
    contact_id: UUID = CONTACT_ID,
    tenant_id: UUID = TENANT_ID,
) -> CrmContactRecord:
    return CrmContactRecord(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        provider=provider,
        external_contact_id=external_contact_id,
        mapping_version=DEFAULT_CONTACT_MAPPING.version,
        last_operation_id=OPERATION_ID,
        created_at=BASE_TIME,
        updated_at=BASE_TIME,
    )


class FakeMappingService:
    """In-memory query service that honours the tenant filter."""

    def __init__(self) -> None:
        self.records = [
            _record(provider="mock-crm", external_contact_id="ext-1"),
            _record(provider="mock-crm-alt", external_contact_id="ext-2"),
            _record(
                provider="mock-crm",
                external_contact_id="ext-other",
                contact_id=OTHER_CONTACT_ID,
                tenant_id=OTHER_TENANT_ID,
            ),
        ]
        self.contact_tenant = {
            CONTACT_ID: TENANT_ID,
            OTHER_CONTACT_ID: OTHER_TENANT_ID,
        }
        self.calls: list[tuple[object, ...]] = []

    def _page(
        self,
        records: list[CrmContactRecord],
        *,
        limit: int,
        offset: int,
    ) -> CrmMappingPage:
        ordered = sorted(
            records,
            key=lambda record: (
                record.provider,
                -record.created_at.timestamp(),
                record.id.int,
            ),
        )
        return CrmMappingPage(
            items=tuple(ordered[offset : offset + limit]),
            total=len(ordered),
            limit=limit,
            offset=offset,
        )

    async def list_for_contact(
        self,
        tenant_id: UUID,
        contact_id: UUID,
        *,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> CrmMappingPage:
        self.calls.append(("contact", tenant_id, contact_id, provider, limit, offset))
        if self.contact_tenant.get(contact_id) != tenant_id:
            raise ContactNotFoundError()
        records = [
            record
            for record in self.records
            if record.tenant_id == tenant_id
            and record.contact_id == contact_id
            and (provider is None or record.provider == provider)
        ]
        return self._page(records, limit=limit, offset=offset)

    async def list_mappings(
        self,
        tenant_id: UUID,
        *,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> CrmMappingPage:
        self.calls.append(("all", tenant_id, provider, limit, offset))
        records = [
            record
            for record in self.records
            if record.tenant_id == tenant_id and (provider is None or record.provider == provider)
        ]
        return self._page(records, limit=limit, offset=offset)

    async def lookup_by_external_id(
        self,
        tenant_id: UUID,
        provider: str,
        external_contact_id: str,
    ) -> CrmContactRecord:
        self.calls.append(("lookup", tenant_id, provider, external_contact_id))
        for record in self.records:
            if (
                record.tenant_id == tenant_id
                and record.provider == provider
                and record.external_contact_id == external_contact_id
            ):
                return record
        raise CrmMappingNotFoundError()


def _build_app(
    *,
    role: MembershipRole = MembershipRole.VIEWER,
    deny: bool = False,
    registry: ContactMappingRegistry | None = None,
    service: FakeMappingService | None = None,
) -> tuple[FastAPI, FakeMappingService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    mapping_service = service or FakeMappingService()
    app.dependency_overrides[get_crm_mapping_service] = lambda: mapping_service
    if deny:
        app.dependency_overrides[get_authorization_service] = lambda: DenyingAuthorizationService()
    else:
        app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
            _context(role)
        )
    if registry is not None:
        app.state.contact_mapping_registry = registry
    return app, mapping_service


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


async def test_viewer_lists_contact_mappings_with_tenant_scope() -> None:
    app, service = _build_app()

    async with _client(app) as client:
        response = await client.get(f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["provider"] for item in body["items"]] == ["mock-crm", "mock-crm-alt"]
    assert body["items"][0]["contact_id"] == str(CONTACT_ID)
    assert body["items"][0]["external_contact_id"] == "ext-1"
    assert body["items"][0]["mapping_version"] == DEFAULT_CONTACT_MAPPING.version
    assert body["items"][0]["last_operation_id"] == str(OPERATION_ID)
    assert body["sort"] == "provider_asc,created_at_desc,id_asc"
    assert service.calls == [("contact", TENANT_ID, CONTACT_ID, None, 50, 0)]


async def test_cross_tenant_contact_is_reported_as_missing() -> None:
    app, _ = _build_app()

    async with _client(app) as client:
        response = await client.get(
            f"/api/v1/integrations/crm/contacts/{OTHER_CONTACT_ID}/mappings"
        )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "contact_not_found"
    # 跨租户与不存在使用同一响应，不泄露对象存在性。
    assert response.json()["detail"] == "The contact was not found."


async def test_external_id_lookup_returns_mapping_and_404_when_absent() -> None:
    app, _ = _build_app()

    async with _client(app) as client:
        found = await client.get(
            "/api/v1/integrations/crm/contact-records/by-external-id",
            params={"provider": "mock-crm", "external_contact_id": "ext-1"},
        )
        missing = await client.get(
            "/api/v1/integrations/crm/contact-records/by-external-id",
            params={"provider": "mock-crm", "external_contact_id": "does-not-exist"},
        )
        cross_tenant = await client.get(
            "/api/v1/integrations/crm/contact-records/by-external-id",
            params={"provider": "mock-crm", "external_contact_id": "ext-other"},
        )

    assert found.status_code == 200
    assert found.json()["contact_id"] == str(CONTACT_ID)
    assert found.json()["external_contact_id"] == "ext-1"

    assert missing.status_code == 404
    assert missing.json()["code"] == "mapping_not_found"
    assert cross_tenant.status_code == 404
    assert cross_tenant.json() == missing.json()


async def test_read_permission_is_required() -> None:
    app, _ = _build_app(deny=True)

    async with _client(app) as client:
        response = await client.get("/api/v1/integrations/crm/field-mappings")

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert "integration:read" in response.json()["detail"]


async def test_pagination_boundaries_and_ordering() -> None:
    service = FakeMappingService()
    service.records.extend(
        [
            _record(provider="mock-crm-z", external_contact_id="ext-z"),
        ]
    )
    app, _ = _build_app(service=service)

    async with _client(app) as client:
        page = await client.get(
            f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings",
            params={"limit": 1, "offset": 1},
        )
        beyond = await client.get(
            f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings",
            params={"limit": 10, "offset": 99},
        )
        zero_limit = await client.get(
            f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings",
            params={"limit": 0},
        )
        too_large = await client.get(
            f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings",
            params={"limit": 201},
        )
        negative_offset = await client.get(
            f"/api/v1/integrations/crm/contacts/{CONTACT_ID}/mappings",
            params={"offset": -1},
        )

    assert page.status_code == 200
    body = page.json()
    assert body["total"] == 3
    assert body["limit"] == 1
    assert body["offset"] == 1
    assert [item["provider"] for item in body["items"]] == ["mock-crm-alt"]

    assert beyond.status_code == 200
    assert beyond.json()["items"] == []
    assert beyond.json()["total"] == 3

    assert zero_limit.status_code == 422
    assert too_large.status_code == 422
    assert negative_offset.status_code == 422


async def test_list_endpoint_filters_by_provider() -> None:
    app, service = _build_app()

    async with _client(app) as client:
        response = await client.get(
            "/api/v1/integrations/crm/contact-records",
            params={"provider": "mock-crm"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["external_contact_id"] == "ext-1"
    assert service.calls == [("all", TENANT_ID, "mock-crm", 50, 0)]


async def test_field_mapping_default_and_version_queries() -> None:
    version_two = ContactMappingProfile(
        version="2026-12-07.2",
        name="Synthetic v2",
        fields=DEFAULT_CONTACT_MAPPING.fields,
        custom_fields=DEFAULT_CONTACT_MAPPING.custom_fields,
    )
    registry = ContactMappingRegistry(
        default=DEFAULT_CONTACT_MAPPING,
        profiles=(version_two,),
    )
    app, _ = _build_app(registry=registry)

    async with _client(app) as client:
        default = await client.get("/api/v1/integrations/crm/field-mappings")
        explicit = await client.get(
            "/api/v1/integrations/crm/field-mappings",
            params={"version": version_two.version},
        )
        by_path = await client.get(f"/api/v1/integrations/crm/field-mappings/{version_two.version}")
        unknown = await client.get(
            "/api/v1/integrations/crm/field-mappings",
            params={"version": "2099-01-01.1"},
        )

    assert default.status_code == 200
    body = default.json()
    assert body["version"] == DEFAULT_CONTACT_MAPPING.version
    assert body["is_default"] is True
    assert body["available_versions"] == [
        DEFAULT_CONTACT_MAPPING.version,
        version_two.version,
    ]
    assert {
        "source_field": "display_name",
        "target_field": "full_name",
        "kind": "canonical",
    } in body["fields"]

    assert explicit.status_code == 200
    assert explicit.json()["version"] == version_two.version
    assert explicit.json()["is_default"] is False
    assert by_path.status_code == 200
    assert by_path.json() == explicit.json()

    assert unknown.status_code == 404
    assert unknown.json()["code"] == "mapping_version_not_found"


async def test_mapping_routes_expose_no_write_methods() -> None:
    app, _ = _build_app()

    async with _client(app) as client:
        for method in (client.post, client.put, client.delete):
            response = await method("/api/v1/integrations/crm/field-mappings")
            assert response.status_code == 405


def test_registry_rejects_conflicting_duplicate_versions() -> None:
    first = ContactMappingProfile(
        version="2026-12-07.9",
        name="First",
        fields=DEFAULT_CONTACT_MAPPING.fields,
        custom_fields=DEFAULT_CONTACT_MAPPING.custom_fields,
    )
    second = ContactMappingProfile(
        version="2026-12-07.9",
        name="Second",
        fields=DEFAULT_CONTACT_MAPPING.fields,
        custom_fields=DEFAULT_CONTACT_MAPPING.custom_fields,
    )

    with pytest.raises(ContactMappingRegistryError):
        ContactMappingRegistry(default=first, profiles=(second,))
