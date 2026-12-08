# DECISION-20261208-03: Draft workflow versions become editable

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-08
- **Source:** Owner answer to the dialog "编辑器需要能保存「正在编辑的草稿」…选哪种保存模型？" — "放开草稿分支（推荐）"
- **Related:** CF-040 (definition/version model), CF-091 (workflow editor UI), CF-092, ADR-013, [`cf-091-scope-reassessment.md`](../engineering/cf-091-scope-reassessment.md)

## Decision

A workflow version row in `draft` status may now update its `graph_json` and
`checksum`. A row in `published` status remains fully immutable, as before.

The change is one branch of the existing `workflow_version_immutable()`
trigger. Before, the trigger raised on *any* graph or checksum change,
regardless of status. After, it raises only when `OLD.status = 'published'`.

## Why this had to be decided before the editor

CF-040 made every version row append-only on purpose, and
`cf-040-workflow-definition-version.md` says so: *"Drafts are append-only
history rather than a single mutable editor buffer."* That was a defensible
choice when no editor existed.

CF-091 changed the situation. The editor needs a place to keep a graph the user
is still working on. Without one:

- every canvas edit must call `POST /versions`, which inserts a new row — drag a
  node, get a version; drag it again, get another;
- `version_number` stops meaning anything, because the version list becomes a
  keystroke log;
- the editor cannot express "unsaved changes", because the server holds no
  editable state;
- S06's `[Draft]` toolbar button has nothing to write to.

The trigger is live and enforced (verified in `pg_trigger`), so this is not a
documentation matter — no draft edit is possible until it is relaxed.

## Why this option

Three save models were on the table (recorded in
[`cf-091-scope-reassessment.md`](../engineering/cf-091-scope-reassessment.md)):

1. **One draft per save, never updated.** Keeps the trigger untouched, but the
   version list degenerates and "Save" appends a row every time.
2. **Drafts editable, published immutable.** Chosen.
3. **A separate draft-buffer table.** Keeps `workflow_version` append-only, but
   the same graph then lives in two places that must be kept consistent.

The append-only rule exists to protect **published** history, and the trigger
already has a dedicated branch for exactly that (`IF OLD.status = 'published'
THEN RAISE`). Extending immutability to drafts was conservative, not
load-bearing. Option 1 makes `version_number` meaningless; option 3 introduces a
second source of truth for one object.

Option 2 is the smallest change that gives the editor a real buffer while
leaving published history exactly as protected as it was.

## What must stay true

These invariants are unchanged and must be proven by tests, not assumed:

- **A published row cannot be updated at all.** Not its graph, not its
  checksum, not its status (publishing is a `draft → published` transition, and
  after that no further update is allowed).
- **Identity columns are immutable in every status.** `tenant_id`,
  `workflow_id`, `version_number` cannot change on a draft either. Only
  `graph_json` and `checksum` become mutable, and only while `status = 'draft'`.
- **Publishing still validates.** `publish` calls
  `validate_registered_graph(require_nodes=True)` on the stored graph, so an
  edited draft cannot become active without passing the same checks as before.
- **Every edit is still audited.** The definition audit trail must record draft
  updates, not only draft creations.

## Consequences

- A migration must replace the trigger function; downgrade restores the strict
  version.
- The service gains an `update_draft` method and the API an update endpoint;
  both are needed by the editor card.
- `checksum` must be recomputed on every draft update, so a draft's checksum
  always matches its graph.
- Concurrency: two editors updating the same draft must not silently interleave.
  The row is loaded `FOR UPDATE`, so the second writer waits and then overwrites;
  the card must state whether last-write-wins is acceptable or whether a version
  check is required.
- The editor's "Save" now writes to the draft it is editing. Creating a *new*
  draft remains an explicit action (`create_draft`), which is still the path for
  "start a change from the published version".

## Not covered

- CF-092 (validate / test / publish / rollback UI) is unaffected by this
  decision; its endpoints already exist.
- Nothing here permits editing a published version, and nothing here changes
  how rollback works — rollback still only repoints `active_version_id` at an
  existing published version.
