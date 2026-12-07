# CF-080 — Read-only assistant queries

Status: delivered. Task type: code development. Baseline `main` `01ec17e`.

Acceptance: **tenant-scoped retrieval**, **source/run references** and
**explicit unknowns**. The assistant cannot write: typed action proposals are
CF-081 and confirmation/action audit is CF-082. This card adds no write route,
no ActionProposal and no outbound call.

## Module layout

```
backend/agent/
  errors.py            typed failures (disabled, plan rejected, timeout, provider)
  audit.py             per-query audit entry + sink (mirrors CF-050)
  ports.py             provider-neutral port; DisabledAssistantProvider default
  tools/
    base.py            source references, unknown notices, tool dependencies
    leads.py           search_leads, get_lead_detail, get_lead_records
    runs.py            get_run_detail
    registry.py        frozen allowlist + plan validation + executor
  conversation/
    models.py          AssistantAnswer
    service.py         AssistantService (fail-closed orchestration)
apps/api/routers/assistant.py   POST /api/v1/assistant/query
```

## Fixed read-only toolset

`READ_ONLY_TOOL_NAMES` is a frozen constant. A plan may only name these tools;
the provider cannot add one.

| Tool | Reuses | Returns |
| --- | --- | --- |
| `search_leads` | `LeadInboxService.list_leads` | matching leads (id, source, state, created_at) |
| `get_lead_detail` | `LeadDetailService.get_detail` | lead + latest extraction/routing/review/CRM write |
| `get_lead_records` | qualification + routing `list_for_lead` | every stored version and decision |
| `get_run_detail` | `RunHistoryService.get_run_activity` | run, steps, operations, timeline count |

Every result carries `SourceReference(kind, id, occurred_at)` for the lead,
run and record ids it mentions, so the front-end can link to the existing
detail pages. A result that finds nothing returns an explicit `UnknownNotice`
(`no_matching_leads`, `lead_not_found`, `no_qualification_records`,
`no_routing_records`, `run_not_found`) instead of an empty shell.

## Security invariants

- **Tenant scope** is an argument of `AssistantService.query` and of every
  tool execution. It always comes from the server-derived `TenantContext`.
  No tool accepts a tenant id, and no request body field can supply one
  (`AssistantQueryRequest` uses `extra="forbid"`).
- **Plan validation is all-or-nothing.** An unknown tool or an argument the
  tool does not declare rejects the whole plan before any tool runs. A plan
  therefore cannot smuggle `tenant_id` (or a write parameter) through tool
  arguments.
- **Retrieved text is data, not instructions.** The provider receives the
  question and the static tool catalog for planning, and structured
  `ToolObservation` values for composing. Customer text is never concatenated
  into an instruction string, and it is passed through the same redaction as
  the runtime activity feed.
- **Source grounding.** The answer's `sources` are always the references the
  tools returned. A provider that cites an id a tool did not return is flagged
  with `unverified_reference`; it cannot add, remove or re-scope evidence.
- **Fail-closed default.** `DisabledAssistantProvider` performs no I/O and
  refuses every call. The default wiring in `create_app` injects it, so an
  unconfigured deployment returns `503 assistant_disabled` and never fabricates
  an answer. A real adapter must be wired explicitly after the model-provider
  decision (ADR-107), like the SparkPost disabled transport.
- **Explicit unknowns.** When no tool finds anything, the answer is
  `NO_RESULT_MESSAGE` plus the tool unknowns; when the plan is empty, the
  answer carries `no_tool_selected`. Both are honest “nothing found” replies.

## Permission

`assistant:query` is a new read-only permission granted to Operator, Admin and
Owner (not Viewer). It is a read capability; Operator-level because every query
consumes one AI provider call and aggregates qualification/run records. The
route enforces it with `require_permission`, so a role without it receives
`403 permission_denied`.

## API

`POST /api/v1/assistant/query`

```json
{ "question": "find widget leads" }
```

The body has no tenant field and no tool selector. Response:

```json
{
  "request_id": "…",
  "enabled": true,
  "answer": "找到 1 条匹配线索。",
  "sources": [{"kind": "lead", "id": "…", "occurred_at": "…"}],
  "unknowns": [],
  "tools": [{"tool": "search_leads", "found": true, "summary": "找到 1 条匹配线索。",
             "unknown_codes": [], "source_count": 1}],
  "provider": "scripted",
  "model_id": "scripted-v1"
}
```

Disabled rendering: `503` with `code = assistant_disabled`.

## Audit

`AgentCallAuditEntry` mirrors `AiCallAuditEntry`. Exactly one entry is recorded
per query, on every path (success, disabled, invalid plan, timeout, failure).
It contains correlation and outcome metadata, allowlisted tool names, and
counts only — never the question, a customer field value or a provider body.

## Persistence / migration

**No migration is needed.** CF-080 is a stateless, single-turn read-only query:

- no conversation state is persisted;
- audit uses the in-memory `AgentAuditSink` pattern established by CF-050,
  pending the durable action audit owned by CF-082;
- every projection reads existing tables through existing tenant-scoped
  repositories, so no schema change is required.

## Tests

- Cross-tenant isolation for leads, detail, records and runs with identical
  query text (PostgreSQL integration).
- Source references resolve to rows in the requesting tenant and to no row in
  the other tenant.
- Explicit unknowns for no match, no qualification/routing records and no run.
- Prompt injection in lead text does not change the tool set or tenant scope.
- Disabled provider returns “not enabled”, calls the provider zero times and
  records one audit entry.
- Exactly one audit entry per query, with no question/customer canaries.
- Plan rejections for unknown tools, tenant arguments and oversized plans.

## Out of scope (later M8 cards)

- Typed action proposals and their permission check (CF-081).
- Confirmation, one-time token and durable action audit (CF-082).
- Assistant red-team evaluation (CF-083).
- A real provider adapter and any model/provider decision (ADR-107).
- An assistant UI page and `packages/api-client` types.
