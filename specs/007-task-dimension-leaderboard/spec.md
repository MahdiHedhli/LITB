# Feature specification: Task-by-dimension leaderboard view

**Feature Branch**: `007-task-dimension-leaderboard`

**Created**: 2026-12-23

**Status**: Implemented locally; review, strict publication gate, and rendered-page check pending

**Input**: Show the existing combined leaderboard as tasks (structured output, coding, agent/tool
use, cyber triage, safety boundary) by dimensions (modality, context length, quantization, runtime,
hardware) with filters, using the capability tags, `not_applicable` semantics, additive suite
registry, and graduation threshold that already exist. One combined view is the reversible default;
no per-use-case page is created.

## User scenarios and testing

### User story 1: See what each result did on each task (Priority: P1)

A reader sees five task columns beside the existing columns. Each cell states the categorical
outcome of that result's case or cases for the task. It is not a score.

**Acceptance scenarios**:

1. **Given** a deployed bundle with a valid task matrix, **When** the board loads, **Then** every
   loaded row shows one cell per task with `Pass`, `Semantic only`, `Format only`, `Fail`, a case
   count for multi-case cells, `n/a` when every case for the task is `not_applicable`, or a dash
   when the row's suite has no case for the task.
2. **Given** a schema `1.0` record, **When** its task cells render, **Then** they are derived from
   the suite registry by case position and each cell says the tag is registry-derived.
3. **Given** a missing, oversized, malformed, or mismatched matrix, **When** the board loads,
   **Then** today's board renders unchanged, the task columns and new filters stay hidden, and one
   line says the task view is unavailable.

### User story 2: Filter by task and dimension without implied ranks (Priority: P1)

A reader narrows the one combined board by task, modality, configured context window, quantization,
runtime engine, and the existing hardware filter.

**Acceptance scenarios**:

1. **Given** a selected task, **When** a row has no applicable case for it, **Then** the row is
   absent and the status line counts the rows left out; it is never shown as zero or fail.
2. **Given** a selected task and the `Selected task outcome` sort, **When** rows are ordered,
   **Then** they are grouped by suite and outcome class with the existing rank band and content
   hash as tiebreaks, and no task rank, percentage, or interval is displayed. The sort is offered
   only while a task is selected.
3. **Given** a facet with no published cell, such as vision, **When** it is selected, **Then** the
   status names the dimension and the value and says plainly that nothing is published for it yet.
4. **Given** the default clean-only validity filter hides loaded rows, **When** the board renders,
   **Then** the status counts the hidden rows and offers an explicit `Show all reported states`
   button; the default itself does not change.
5. **Given** an unknown or unparsed dimension value, **When** it is bucketed, **Then** it is
   `unknown` and the exact self-reported text remains in the row's existing model cell or hardware
   details.

### User story 3: See graduation progress, never an automatic page (Priority: P2)

With exactly one task or dimension value selected, the reader sees how far that facet is from the
version `1.0` graduation policy.

**Acceptance scenarios**:

1. **Given** one selected facet, **When** the status renders, **Then** it names the dimension and
   the value, and shows how many of the 25 clean entries and the 5 registered model families needed
   it has, plus the count of published cells in the facet.
2. **Given** both thresholds are met, **When** the status renders, **Then** the facet is labelled
   eligible and the text says a dedicated page is a maintainer decision. No file, route, link, or
   page is created.

### User story 4: Share a filtered view (Priority: P3)

Non-default filter state is mirrored in a closed URL fragment so a view can be linked.

**Acceptance scenarios**:

1. **Given** a non-default selection, **When** it changes, **Then** the fragment encodes only closed
   enum values, the month, and the sort; the free-text search is never written to the URL.
2. **Given** an unknown key or value in the fragment, **When** the page loads, **Then** the whole
   fragment is ignored and defaults apply. `#leaderboard` and `#submit` keep working.
3. **Given** no usable matrix, **When** a `#view` link is opened, **Then** the fragment is neither
   applied nor changed, because the page is the standard board.
4. **Given** the reader changes a filter or the sort before the matrix arrives, **When** it arrives,
   **Then** their choice stays, the fragment is not applied, and the fragment is rewritten to match
   the page. A view link opened after that change is the newer choice and is applied.

## Requirements

- **FR-001**: The committed `site/data/leaderboard.json`, its schema, the index and shard shapes,
  every accepted submission file, `.github/workflows/`, `scripts/validate_benchmark_change.py`, and
  `scripts/trusted_submission_automation.py` MUST NOT change. A benchmark pull request remains one
  new submission plus the regenerated leaderboard.
- **FR-002**: `scripts/build_leaderboard.py --bundle-output-dir` MUST also write
  `task-matrix.json` into the bundle directory when the projected leaderboard is schema `1.1`. No
  other mode writes it and it is never committed.
- **FR-003**: The matrix MUST follow `contracts/task-matrix.schema.json` version `1.0`: one row per
  leaderboard entry in leaderboard order, carrying the representative record's per-case outcomes,
  its validity, four dimension values, and a model-family ID. It MUST contain no free text: only
  content hashes, closed enums, registry case IDs, registry family IDs, versions, and integers.
- **FR-004**: The matrix file MUST be deterministic, compact, and at most the existing per-file
  data limit. A matrix over that limit MUST be omitted with a printed notice and a zero exit. Any
  other matrix error MUST fail the bundle build before any bundle file is written; dimension and
  family derivation MUST therefore be total over every value the submission validators accept.
- **FR-005**: Schema `1.0` records have no stored tags. Their task and modality MUST come from the
  suite registry by validated case position, and the site MUST say so.
- **FR-006**: Dimension buckets version `1.0` are closed and defined in `data-model.md`: configured
  context window, nominal quantization bit width, runtime engine, and the existing hardware
  categories. A missing, conflicting, or unrecognized input MUST be `unknown`, and
  so MUST a precision label that names a range of widths; no bucket may be inferred from another
  field. An unusable family ID in the registry MUST fail at import, not in a later Pages build.
- **FR-007**: A task cell MUST show categorical outcomes and case counts only. No per-task rank,
  percentage, interval, or pooled count across rows MAY be shown in this increment.
- **FR-008**: A row with no applicable case for a selected task or modality MUST be absent from
  that selection and counted in the status text. `not_applicable` is never rendered as zero.
- **FR-009**: Counts MUST never be combined across suites. A row's cells use only its own suite's
  cases, task ordering groups by suite first, and facet summaries count cells, not cases.
- **FR-010**: A newly registered suite MUST appear through the registry alone. Registering a suite
  MUST leave the matrix byte-identical until a record of that suite is accepted. After that, rows of
  existing suites MUST be unchanged except for their position and suite index. A
  record with no case in the shipped `all-cases-text` projection is outside this view; projecting
  such records is deferred to the spec that registers the first such suite.
- **FR-011**: Graduation MUST read `FACET_GRADUATION_POLICY` version `1.0` unchanged. An entry is
  one configuration cell whose representative is `clean`; a family counts only when the entry's
  exact `model.source` is in the reviewed model-family registry. Meeting both thresholds sets
  `eligible` and nothing else.
- **FR-012**: The browser MUST validate the matrix strictly, recompute every facet summary from the
  rows, and bind each loaded entry to the row at the same position by content hash, suite,
  validity, hardware categories, and pass counts reproduced from the outcomes. Any failure, at
  first load or on a later shard, MUST withdraw the whole task view and leave the board working.
  A cached older page without the task view's elements MUST load the standard board and MUST NOT
  request the matrix.
  This detects a missing, malformed, stale, or mixed file. It does not authenticate one; see
  "Binding" in `data-model.md`.
- **FR-013**: The page MUST keep the existing CSP, one script, one stylesheet, one `fetch` call
  site, and text-only DOM construction. New controls MUST have labels, keyboard operation, and
  table header semantics, convey outcomes in text rather than colour alone, and use existing
  style properties.
- **FR-014**: Empty facets MUST state that nothing is published yet. The clean-only default MUST
  remain selected; hidden-row counts and an explicit button are the only remedy offered.
- **FR-015**: On a paginated board the page MUST state that facet summaries cover all published
  cells while the table and its filters cover loaded results.
- **FR-016**: The JavaScript suite registry, capability and modality sets, bucket enums, and
  graduation constants MUST have a parity test against Python.
- **FR-017**: Test fixtures MUST be synthetic, labelled, and built inside tests. Nothing synthetic
  may be written under `site/`. Tests over the live corpus MUST assert invariants, never counts
  that a later benchmark submission would change.

## Supersession

Specs 001 (FR-026, FR-031, FR-032) and 002 (FR-039, FR-043, FR-052) say the tags are not displayed
and nothing reads the graduation policy "in this increment". Those statements describe their own
increments and stay as written. From this feature on, FR-003, FR-007, and FR-011 above govern.

## Success criteria

- **SC-001**: `python3 scripts/build_leaderboard.py --check` passes and `git diff` against the base
  shows no change under `site/data/`.
- **SC-002**: A bundle built from the nine published records yields nine matrix rows that validate
  against the contract in Python and in the browser validator.
- **SC-003**: Tests prove that malformed, reordered, stale, and count-changing matrices never render
  a task view and never break the standard board, and that an oversized matrix is not published.
- **SC-004**: A synthetic second suite and a synthetic mixed-modality suite pass without editing
  `standard` / `1.0` or any row derived from it.
- **SC-005**: Unit, deterministic-build, privacy, history, and secret-scanning gates pass on Linux,
  macOS, and Windows.

## Assumptions

- One binary case per task is a screen, not a measurement. The view shows what happened; it does
  not claim a model is better at a task.
- Every value is self-reported. A source label can be claimed by anyone, so family counts are
  advisory and a dedicated page always needs a maintainer decision.
- Pages serves per-case categorical outcomes for the first time. They are already public in the
  repository at `site/data/submissions/`; route and termination are not added to the site.
- Image and video generation stay out of scope. Vision means image input to the same five tasks.
