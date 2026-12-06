# CF-040 — Workflow definition and immutable version model

- **Issue:** [#19](https://github.com/gg320324492-lgtm/clientflow/issues/19)
- **Milestone:** M4 (workflow runtime foundation)
- **Base commit:** `d467562` (`feat/CF-034-operation-ledger`; CF-034 not yet merged to `main`)
- **Branch:** `feat/CF-040-workflow-version-model`
- **Related:** ADR-006 (immutable workflow versions), ADR-009 (typed nodes),
  V0.2.1 ERD `WorkflowDefinition`/`WorkflowVersion`, State Machines §11
  automation definition state, DECISION-20261206-06.

## Scope

This card establishes the persistence and management layer only:

- a logical `WorkflowDefinition` per tenant;
- append-only `WorkflowVersion` rows that carry a versioned JSONB graph;
- draft → publish, edit-creates-new-draft and rollback-to-older-published
  semantics;
- a minimal Admin/Owner management API with server-side permissions and a
  dry-run graph validation route;
- a reversible migration with tenant-aware composite keys and a database
  guard for version immutability.

Out of scope and untouched: workflow execution, run/step state machines,
workers, scheduler, Redis/Celery, typed node execution, retry/cancellation,
pause semantics, CRM/email/AI, frontend and real customer data.

## Domain model

| Table | Purpose | Key constraints |
| --- | --- | --- |
| `workflow_definition` | Logical automation: `key`, `name`, `status`, `active_version_id` | `(tenant_id, key)` unique; `(tenant_id, id)` unique; composite FK to the active version |
| `workflow_version` | Immutable graph snapshot: `version_number`, `graph_json`, `checksum`, `status`, publication fields | `(tenant_id, workflow_id, version_number)` unique; composite FK to definition; publication fields paired with `status` |
| `workflow_definition_audit` | Append-only configuration history | composite FK to definition; action enum check |

Every table is tenant-owned. Read paths filter on `tenant_id`; a row owned by
another tenant behaves exactly like a missing row. Composite foreign keys make
a cross-tenant version, active-version pointer or audit reference fail in the
database as well as in the service.

### Version lifecycle

```
draft --publish--> published        (one-way; no further update)
```

- Creating a workflow creates version 1 as a draft.
- `create_draft` always inserts a **new** version row. Omitting the graph
  copies the latest snapshot; supplying one stores the edit. Published rows
  are never modified.
- `publish` validates the graph, stamps `published_at`/`published_by`, marks
  the row published and repoints `active_version_id`. Republishing is
  rejected.
- `rollback` only repoints `active_version_id` at an existing **published**
  version. No version row is rewritten and no history is deleted.

### Graph contract

```
{"schema_version": 1, "nodes": [{"id", "type", "version", "config"?}], "edges": [{"from", "to"}]}
```

`schema_version` is pinned to 1, node ids must be unique, edges must reference
known nodes, node `type`/`version` are required (Module Design §4) and the
snapshot must serialize to canonical JSON. A SHA-256 of that canonical JSON is
stored as `checksum`. Unknown node types are accepted here; the typed registry
card owns the approved whitelist. Empty scaffolds may be saved as drafts but
cannot be published.

## API

| Method | Path | Permission |
| --- | --- | --- |
| GET | `/api/v1/workflows` | `workflow:read` |
| POST | `/api/v1/workflows` | `workflow:manage` |
| GET | `/api/v1/workflows/{id}` | `workflow:read` |
| GET | `/api/v1/workflows/{id}/versions` | `workflow:read` |
| GET | `/api/v1/workflows/{id}/versions/{version_id}` | `workflow:read` |
| POST | `/api/v1/workflows/{id}/versions` | `workflow:manage` |
| POST | `/api/v1/workflows/{id}/versions/validate` | `workflow:manage` |
| POST | `/api/v1/workflows/{id}/versions/{version_id}/publish` | `workflow:publish` |
| POST | `/api/v1/workflows/{id}/rollback` | `workflow:publish` |

`workflow:read` is a new read-only permission (Viewer+). `workflow:manage`
(Admin+) and `workflow:publish` (Owner) already existed. The validate route is
a pure dry run: it persists nothing and executes no workflow. Errors are
RFC 7807 responses through `WorkflowDefinitionError`.

## Migration

`0012_workflow_definition_version` (revises `0011_external_operation`):

- creates the three tables, indexes and tenant-aware composite keys;
- adds the cyclic `workflow_definition.active_version_id` FK with `ALTER`
  after both tables exist;
- installs `workflow_version_immutable()` trigger: identity/graph columns are
  append-only, only `draft → published` is allowed, and any update of a
  published row is rejected;
- downgrade drops the trigger/function, the active-version FK and the three
  tables; no existing table is altered.

## Verification (worktree, 2026-12-06)

```
uv run ruff format --check .        # 249 files already formatted
uv run ruff check .                 # All checks passed
uv run mypy apps backend            # Success: 130 source files
uv run pytest -q                    # 496 passed
```

Migration round-trip against a throw-away database:

```
uv run alembic upgrade head          # 0011 -> 0012
uv run alembic check                 # No new upgrade operations detected
uv run alembic downgrade 0011_external_operation
uv run alembic upgrade head          # head = 0012_workflow_definition_version
```

Trigger evidence in the migrated schema:

- graph/checksum update on a draft → `workflow version identity and graph are immutable`
- `draft → published` with publication fields → succeeds
- any update of a published row → `published workflow versions are immutable`

## Risks and limits

- CF-034 is not merged yet; this branch is based on `d467562`. The PR base is
  `main`, so the diff includes CF-034 until it merges. Do not merge this PR
  before CF-034 unless rebasing.
- No execution semantics exist yet: `active_version_id` is a pointer that a
  later runtime card will consume. Worker framework (OD-14) remains deferred.
- Node type whitelisting, pause/resume and run pinning are later cards
  (CF-041…CF-045, CF-113).
- Drafts are append-only history rather than a single mutable editor buffer;
  each edit consumes a version number. This is deliberate and matches ADR-006.
