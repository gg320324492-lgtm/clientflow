# CF-075 — Automations status page

Status: delivered. Task type: UI design + code development. Baseline `main` `22938d3`.

The page displays the preconfigured automations, their status, their last run and
the workspace safety control. It is a pure front-end card: no backend route,
response model or migration changed. ADR-015 is shown as **two independent
controls** that must never be collapsed into one switch.

## The two controls

| | Automation pause | Emergency outbound pause |
| --- | --- | --- |
| Scope | one workflow definition | the whole workspace |
| Section | 预置自动化 (card list) | 紧急出站暂停 (separate panel below) |
| Wording | 新触发 / 进行中的运行按已锁定版本继续 | 新的 provider 提交 / 已提交的请求不会被撤回 |
| Endpoint | `POST /api/v1/workflows/{id}/pause` · `/resume` | `GET`/`POST`/`DELETE /api/v1/settings/outbound/emergency-pause` |
| Permission | `workflow:manage` | `settings:manage` (Owner/Admin) |
| State source | `workflow_definition.status` | outbound pause state |

They share no state. The display functions in `apps/web/src/lib/automations.ts`
each read only their own source: `describeLastRun` never receives the definition
status, and `describeEmergencyPause` only receives the outbound gate state.

## What the page shows

- Per automation: name, key, status badge, active version number, last run
  (state, start/finish time, pinned version) with a link to
  `/activity/runs/{runId}`.
- The last run comes from `GET /api/v1/activity/runs?workflow_id=…&limit=1` and
  is never derived from the pause flag. After a pause an in-flight run still
  shows as 进行中 with its pinned version; a refresh shows it as 已结束 once the
  run reaches a terminal state.
- Pause/resume buttons only when `workflow:manage` is granted; the emergency
  controls only when `settings:manage` is granted. The permission list is an
  experience optimisation only — a server 403 is always rendered (没有访问权限
  for loads, 没有操作权限 for writes) through the shared
  `describeIntegrationError`, which gained an optional `subject` so the load
  message names the right object.
- A write never updates the UI optimistically: the displayed state is the
  server response, and a failed write leaves the loaded state untouched.
- No automatic polling. 「刷新」 re-reads the list, versions and last runs.

## Files

- `apps/web/src/app/(workspace)/automations/`: `page.tsx`,
  `automations-status.tsx`, `automation-list-section.tsx`,
  `automation-card.tsx`, `emergency-pause-section.tsx`
- `apps/web/src/lib/automations.ts`: pure display functions
- `packages/api-client/src/{client,types,index}.ts`: path builders and types
  for the workflow and emergency-pause routes (verbatim against the routers)
- `apps/web/src/lib/navigation.ts`: 自动化 entry, filtered by `workflow:read`

## Honest limitations

- The active version number needs `GET /api/v1/workflows/{id}` per definition
  that has an active version (the list response only carries
  `active_version_id`). With a failed detail request the page says
  版本信息不可用 and the pinned version number is not invented.
- `GET /api/v1/settings/outbound/emergency-pause` is privileged as well. A
  member without `settings:manage` sees the panel with the server's 403, not a
  blank area and not the pause state.

## Verification

See the pull request for the gate output (`pnpm lint`, `pnpm typecheck`,
`pnpm test`, `pnpm build`) and the two mutation tests: (a) merging both pauses
into one shared state source, (b) `describeIntegrationError` returning `null`
for 403.
