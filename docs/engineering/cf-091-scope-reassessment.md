# CF-091 — scope reassessment

**Status:** scoped 2026-12-08, before implementation
**Depends on:** CF-040 (definition/version model, completed), CF-043 (node
registry, completed), CF-111 Card A (strict graph shapes, merged #227)
**Related:** ADR-013, CF-090 (completed), CF-092 (validate/test/publish, blocked
on this card), S06 in the page-structure spec

## Why this document exists

CF-091's issue body says *"Do not start this issue until the owner approves
Phase 1 Exit"*. Phase 1 Exit was approved on 2026-12-06 and M8 on 2026-12-08.
The blocked flag is stale.

But the real reason to scope this card first is different: **the backend has no
way to save an edited draft.** That is not an implementation detail the UI can
work around — it decides what the editor can even be. This document establishes
the current contract before any UI is built.

## Acceptance clause 1 — "Palette, canvas, inspector and version toolbar"

**Nothing exists in the web app.** There is no editor route: `apps/web/src/app`
has `automations/` (CF-075's status page) but no
`automations/[workflowId]/editor`. S06 in the page-structure spec describes the
four regions (left palette, center canvas, right inspector, top toolbar) and the
lo-fi wireframe sketches them, but no code implements them.

The API side is further along than the UI side:

| Endpoint | Method | Exists |
| --- | --- | --- |
| `/workflows` | GET, POST | yes |
| `/workflows/node-registry` | GET | yes — returns every approved type with `config_schema` and `output_schema` |
| `/workflows/{id}` | GET | yes |
| `/workflows/{id}/versions` | GET, POST | yes |
| `/workflows/{id}/versions/{vid}` | GET | yes |
| `/workflows/{id}/versions/validate` | POST | yes — dry run, persists nothing |
| `/workflows/{id}/versions/{vid}/publish` | POST | yes |
| `/workflows/{id}/rollback` | POST | yes |

`GET /workflows/node-registry` is exactly what a palette needs: the nine
approved types plus the trigger, each with `role`, `editable`, `durability`,
`side_effect` and a JSON Schema for its config. The inspector can render its
form from `config_schema` without a hand-written field list.

## The blocking gap — there is no draft update

CF-040 deliberately made every version row append-only. Migration `0012`
installs a trigger:

```sql
IF NEW.graph_json <> OLD.graph_json OR NEW.checksum <> OLD.checksum THEN
    RAISE EXCEPTION 'workflow version identity and graph are immutable';
```

This is not advisory. The trigger is present in the live schema (verified with
`pg_trigger`), and `cf-040-workflow-definition-version.md` states the intent
plainly: *"Drafts are append-only history rather than a single mutable editor
buffer."*

The only way to change a graph today is `POST /workflows/{id}/versions`, which
**inserts a new version row**. There is no `PUT`/`PATCH` on a version, and
`grep` finds no `update_draft`/`save_draft` anywhere in `backend/` or `apps/`.

Consequences for the editor:

1. **Every canvas edit would create a version.** Drag a node, get version 8.
   Drag it again, version 9. The version list becomes a keystroke log, and
   `version_number` stops meaning anything.
2. **The editor cannot save progress.** A draft is created only when the user
   presses something that calls `POST /versions`. There is no autosave and no
   "unsaved changes" model — the server holds no editable buffer.
3. **The "Draft" toolbar button has nothing to do.** S06 lists `[Draft]` as a
   toolbar action, but a draft is already created by `create_draft`, and no
   endpoint writes to an existing one.

So the editor's save semantics must be **decided before the UI is written**, not
discovered while writing it.

## Acceptance clause 2 — "no arbitrary code nodes"

**Already enforced server-side, and the UI must not weaken it.**

- The palette source (`/workflows/node-registry`) lists only the nine approved
  types plus the trigger; `approved_node_types` is a frozen list.
- `validate_registered_graph` rejects any type outside `NODE_REGISTRY`
  (`UnknownNodeTypeError`), rejects `Notify` as P2, and — after Card A — rejects
  unknown keys on nodes and edges.
- `POST /versions/validate` is a dry run the UI can call on every change
  without persisting anything.

The UI requirement is therefore narrow: **never offer a free-text node type.**
The palette must be data-driven from the registry response, and the graph the
editor builds must be checked with the existing validation endpoint before any
save. There is no "custom node" affordance to add, and none may be added.

## Acceptance clause 3 — "keyboard/basic accessibility"

**Not delivered, and there is no established pattern to copy.**

`apps/web/src` contains roughly 75 occurrences of `aria-*` / `role=` /
`tabIndex` / `onKeyDown` across components, but there is no dedicated
accessibility test file and no a11y tooling in `apps/web/package.json` (no
`jest-axe`, no `eslint-plugin-jsx-a11y` beyond what `eslint-config-next`
brings).

For a canvas editor this clause is the hard part, and it is where most
implementations quietly fail:

- **Node palette**: must be a real list of buttons, reachable by Tab, each
  announcing its type and whether it is editable.
- **Canvas**: a graph of nodes joined by edges is not naturally keyboard
  navigable. A drag-only canvas fails this clause outright. The minimum honest
  answer is a keyboard path for every action the mouse can perform: select a
  node, move focus between nodes, add an edge, delete a node/edge.
- **Inspector**: form fields generated from `config_schema`, each labelled.
- **Focus management**: when a node is deleted, focus must land somewhere
  deliberate, not on `<body>`.

A canvas that can only be operated by dragging is not "basic accessibility". The
card must state which keyboard operations it guarantees and test them with
`@testing-library/user-event`, which is already a dev dependency.

## What is genuinely left

1. **Decide the draft save model** (blocking, see below).
2. **Build the four editor regions** against the existing endpoints.
3. **Add the missing client methods** to `packages/api-client` —
   `getNodeRegistry`, `createWorkflow`, `createDraft`, `validateGraph`,
   `publishVersion`, `rollbackWorkflow` are all absent; the client only has
   `listWorkflows`, `getWorkflow`, `pauseWorkflow`, `resumeWorkflow`.
4. **Keyboard operation and its tests**, per clause 3.

## The decision that must come first

Three ways to give the editor a save model. They differ in what the version list
means, which is a product decision rather than an engineering one:

**Option 1 — one draft per session, created on first edit.** The editor calls
`POST /versions` once when the user first changes something, then keeps that
draft's id in client state. Further edits are held in the browser and only
committed when the user presses Save — and "Save" means creating *another*
version, because the row cannot be updated.

This keeps the append-only invariant untouched, but "Save" still appends. A user
who saves five times has five drafts. It is honest about the existing contract
and needs no migration.

**Option 2 — allow a draft to be replaced.** Relax the trigger so a `draft` row
may update its `graph_json` and `checksum`, keeping `published` rows immutable.
This gives the editor a real mutable buffer and a version list that means
something. It changes a deliberate CF-040 decision and needs its own decision
record plus a migration; the trigger currently blocks it.

**Option 3 — a separate draft buffer table.** Keep `workflow_version` fully
append-only and store the in-progress graph in a new `workflow_draft_buffer`
row keyed by `(tenant, workflow, membership)`. "Save draft" writes that row;
"Publish" reads it and creates a version. The version list stays clean, but a
second place now holds a graph, and it must be kept consistent with the
immutable version it was derived from.

**Recommendation: Option 2.** The append-only rule exists to protect *published*
history, and the trigger already has a separate branch for that
(`IF OLD.status = 'published' THEN RAISE`). Extending immutability to drafts was
a conservative choice made before an editor existed; a draft that cannot be
edited is not a draft. Option 1 makes the version list meaningless, and Option 3
adds a second source of truth for the same object. Option 2 is a small, testable
relaxation of one branch in one trigger.

Whichever is chosen, the decision belongs in a decision record before the UI
card starts — otherwise the UI will bake in a save model that the backend may
later contradict.

## Recommendation

Split CF-091 into two cards:

- **Card A — draft save model.** A decision record for the option above, plus
  the migration and service method it implies (Option 2: relax the draft branch
  of `workflow_version_immutable`, add `update_draft`), with tests proving
  published rows stay immutable and drafts become editable.
- **Card B — editor UI.** Palette, canvas, inspector, version toolbar, client
  methods, keyboard operation and its tests. Depends on Card A.

CF-092 (validate/test/publish) follows Card B and already has its endpoints, so
it will be mostly UI once the editor exists.
