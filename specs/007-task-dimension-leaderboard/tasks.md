# Tasks: Task-by-dimension leaderboard view

**Input**: Design documents in `specs/007-task-dimension-leaderboard/`

Rules for every task: standard library only; no edit under `site/data/`, `.github/`, `specs/001-*`,
or `specs/002-*`; fixtures are synthetic, named `synthetic`, and created inside tests; tests over
the live corpus assert invariants and never a count taken from today's nine records.

## Phase 1: Contract and tests (write first; they fail until Phase 2)

- [x] T001 Keep the shape of `contracts/task-matrix.schema.json` as published; only its
  `$comment` gained three cross-field rules. In `tests/test_contracts.py` add a second
  `LocalSchemaValidator` rooted at this feature's `contracts/` and:
  - `test_task_matrix_matches_its_published_schema`: build a bundle matrix from a temporary copy of
    `site/data/submissions/` and validate it.
  - `test_task_matrix_contract_rejects_unknown_fields_and_values`: an extra top-level key, an extra
    row key, `not_scored` in `outcomes`, an unlisted bucket, 28 facets, and a non-hex
    `submission_id` are each rejected.
  - `test_every_registered_suite_fits_the_task_matrix_contract`: a suite outside the contract's
    bounds fails here rather than in a Pages build.
- [x] T002 Create `tests/test_task_matrix.py`, class `DimensionBucketTests`:
  - `test_context_window_bucket_boundaries_are_inclusive`: 1, 8192, 8193, 32768, 32769, 131072,
    131073, 262144, 262145 map to the table in `data-model.md`.
  - `test_context_window_bucket_never_substitutes_declared_context`: `None` configuration and a
    `null` window are `unknown`.
  - `test_quantization_bucket_table`: `GGUF Q4_K_M`, `GGUF Q4_0`, `MLX 4-bit`, `MLX 2-bit`,
    `MLX 6-bit`, `Q8_0`, `IQ3_XS`, `Q5_K_M`, `F16`, `bf16`, `float32`, `4bit`, `AWQ 4 bit`.
  - `test_quantization_bucket_conflict_and_unlisted_width_are_unknown`: `Q4_K_M 8-bit`, `GGUF`,
    `Q10`, `BF16/FP8`, `4.0bpw`, `7-bit`.
  - `test_quantization_bucket_label_naming_a_range_is_unknown`: `mixed-4-6-bit`, `mixed 3_6 bit`,
    `dynamic 4-8bit`, an en dash, `/`, and "to" between two widths.
  - `test_quantization_bucket_ignores_neighbouring_version_and_size_digits`: `Qwen3 4-bit`,
    `Qwen3-4bit`, `Llama 3.1 8B 4-bit`, `Q8_0 / 8-bit`, and similar labels keep their bucket.
  - `test_unusable_registry_family_id_fails_at_import`: a malformed or `unknown` family ID.
  - `test_runtime_engine_bucket_reads_backend_only`: the three published backends; a backend naming
    both engines; a runtime whose name says MLX and whose backend does not.
  - `test_hardware_categories_follow_the_site_rule`: no accelerator, `cpu_only`, one kind, two
    kinds sorted, duplicate kinds collapsed.
  - `test_model_family_requires_an_exact_registered_source`: exact hit; different case, added
    suffix, and display-name-only match are `unknown`.
  - `test_bucket_functions_are_total_and_closed`: a seeded sample of 2,000 printable-ASCII strings
    up to the field limits never raises and always returns a declared enum value.
- [x] T003 Same file, class `TaskMatrixBuildTests`:
  - `test_rows_follow_entry_order_and_reproduce_entry_counts`
  - `test_legacy_record_uses_registry_tags_by_position` (uses `legacy_submission_fixture`)
  - `test_only_the_representative_record_contributes_a_row` (two synthetic records, one cell)
  - `test_no_matrix_for_legacy_or_empty_projection` (`build_task_matrix` returns `None`)
  - `test_matrix_contains_no_free_text`: every string is a 64-hex hash, a version, a declared enum,
    a registry case ID, profile, or family ID; no model, runtime, hardware, or precision text of
    the synthetic inputs occurs in the rendered bytes.
  - `test_matrix_bytes_are_deterministic`: two builds are byte-equal, ASCII, newline-terminated.
  - `test_validator_rejects_tampered_matrices`: swapped rows, a changed outcome, a wrong facet
    count, `eligible` flipped, an unsorted hardware list, an unreferenced suite, a changed
    graduation threshold, and an all-`not_applicable` row each raise `SubmissionError`.
  - `test_live_corpus_matrix_holds_invariants`: row count equals entry count; IDs equal entry IDs
    in order; every facet satisfies `clean_family_count <= clean_entry_count <= cell_count`; the
    `vision` facet has zero cells while no registered suite has a vision case.
- [x] T004 Same file, class `TaskMatrixBundleTests`, driving `scripts/build_leaderboard.py`:
  - `test_bundle_writes_the_matrix_and_leaves_site_data_untouched`: hash every file under
    `site/data/` before and after; the bundle holds `task-matrix.json`; stdout has the extra line.
  - `test_oversized_matrix_is_omitted_with_a_notice`: with the byte limit patched low,
    `write_task_matrix` returns `None`, writes nothing, and the caller exits `0`.
  - `test_default_and_check_modes_write_no_matrix`
  - `test_matrix_error_fails_the_build_without_a_partial_bundle`
  - `test_projection_without_schema_1_1_entries_still_builds_a_bundle`
- [x] T005 Same file, class `AdditiveSuiteTests`, each test under
  `mock.patch.dict(PUBLIC_SUITE_REGISTRY)`:
  - `test_second_suite_rows_do_not_change_standard_rows`: rows for `standard` records are equal
    with and without a `synthetic-two` / `9.0` suite and record present, apart from the suite index;
    registration without a record leaves the matrix bytes unchanged. A second profile that sorts
    before `standard` moves the index.
  - `test_mixed_modality_suite_reaches_the_vision_facet`: a `synthetic-mixed` / `9.1` record with
    one text and one vision case has one row, is a member of `modality:vision`, and leaves the
    `standard` rows unchanged.
  - `test_not_applicable_row_is_absent_from_its_task_facet`: a row whose only coding case is
    `not_applicable` is not counted in `task:coding` and is counted in its other task facets.
  - `test_text_free_suite_record_has_no_row`: documents the FR-010 boundary.
- [x] T006 Same file, classes `GraduationTests` and `BrowserParityTests`:
  - `test_policy_constant_is_unchanged`: `FACET_GRADUATION_POLICY` equals its three-key value and
    is the object copied into `policies.graduation`.
  - `test_counts_use_clean_cells_and_registered_families`: nonquiescent, degraded, legacy, and
    unregistered-source cells raise `cell_count` only.
  - `test_eligibility_requires_both_thresholds`: with a patched family registry, 25 clean synthetic
    cells in five families are eligible; 24 in five and 25 in four are not; a second record in an
    existing cell changes nothing.
  - `test_eligibility_creates_no_file`: the bundle file set is the same whether or not a facet is
    eligible.
  Class `BrowserParityTests`:
  - `test_browser_mirrors_match_python`: runs `tests/js_registry_parity_runner.js` and compares
    the browser's suite registry, capability and modality sets, task order, four bucket lists,
    graduation constants, and matrix version with Python. Skips without Node.
- [x] T007 Add Node runners in the style of `tests/js_validity_filter_runner.js` (arguments in,
  one JSON object on stdout, no network, no browser):
  - `tests/js_registry_parity_runner.js <app.js>`: prints the exported constants.
  - `tests/js_task_matrix_runner.js <app.js> <bundle-dir>`: reads the index, shards, and matrix
    and prints booleans for `valid`, `bound_all_rows`, and one rejection each for `extra_key`,
    `unknown_outcome`, `unknown_bucket`, `row_count_mismatch`, `duplicate_row`,
    `all_inapplicable_row`, `reordered_rows`, `hash_disagrees`, `outcome_disagrees_with_entry`,
    `entry_suite_disagrees`, `entry_facet_disagrees`, `validity_disagrees`, `hardware_disagrees`,
    `facet_count_tampered`, `eligible_tampered`, `threshold_tampered`,
    `suite_differs_from_registry`, `suite_relabelled`; plus cell states for a synthetic
    single-case, multi-case, all-`not_applicable`, and not-in-suite cell, the filtered row IDs for
    a task and for `vision`, and the `task` sort order of a two-suite synthetic set.
  - `tests/js_view_state_runner.js <app.js>`: prints round-trip results for a full non-default
    state, `""` for defaults, and `null` for an unknown key, an unknown value, a duplicate key,
    `sort=task` without a task, `#leaderboard`, and an over-long fragment.
  - `tests/js_task_view_page_runner.js <app.js> <index.html> <bundle-dir> <scenarios.json>`: the one
    runner that drives the page layer, using a small document stub built from `index.html`. It
    prints a snapshot after each scripted step.
- [x] T008 In `tests/test_site.py` add class `TaskViewTests` (skip Node-dependent bodies when Node
  is absent, as the existing tests do):
  - `test_task_view_markup_is_labelled_and_hidden_by_default`: the fieldset has a legend and is
    `hidden`; each new select has a `label for`; five `th scope="col"` task headers are `hidden`;
    the status paragraph has `role="status"`; IDs stay unique.
  - `test_task_view_keeps_one_fetch_and_degrades_locally`: `fetch(` still occurs once;
    `TASK_MATRIX_URL` is the fixed relative path; `loadTaskMatrix` has its own `catch` and does not
    call `leaderboardUnavailable`.
  - `test_task_matrix_validator_and_binding_are_closed`: every rejection is true, including a row
    that differs from its entry only in the content hash.
  - `test_task_cells_and_filters_never_score_inapplicable_rows`
  - `test_task_sort_groups_by_suite_and_outcome_class`
  - `test_view_fragment_round_trips_and_ignores_unknown_state`
  - `test_unusable_matrix_leaves_the_standard_board` and
    `test_later_shard_mismatch_withdraws_the_whole_view`
  - `test_default_view_counts_hidden_rows_and_offers_every_state`,
    `test_task_selection_leaves_inapplicable_rows_out_and_counts_them`,
    `test_unpublished_facets_say_so`, and
    `test_shared_fragment_opens_the_same_view_and_search_stays_private`: rendered text and state
    from the page runner, on synthetic records plus one retained schema `1.0` record.
  - `test_option_labels_name_the_value_they_select` and
    `test_task_column_headers_follow_the_task_order`: every option value against its label, and the
    five headers against `TASK_ORDER` and the task filter.
  - `test_hidden_elements_stay_hidden_whatever_their_display` and
    `test_task_view_sits_outside_the_standard_filter_grid`: the `[hidden]` rule and the form layout.
  - `test_late_matrix_keeps_the_choice_the_reader_already_made` and
    `test_matrix_arriving_after_the_board_failed_changes_nothing`: a delayed matrix.
  - `test_cached_older_page_loads_the_standard_board`: `index.html` without the task view.
  - `test_facet_text_names_the_dimension_before_the_value`: every facet of the five new filters.
  - `test_live_bundle_passes_the_browser_validator`: invariants only.
  - `test_task_view_wording_claims_no_score`
  In `tests/test_leaderboard_sharding.py`, add `"task-matrix.json"` to `expected_names` in
  `test_bundle_is_byte_stable_complete_and_individually_bounded`. No other existing test changes.

## Phase 2: Implementation

- [x] T009 Create `src/local_inference_test_bench/task_matrix.py` with constants
  `TASK_MATRIX_VERSION`, `TASK_MATRIX_FILENAME`, `DIMENSION_BUCKETS_VERSION`, `TASK_ORDER`,
  `MODALITY_ORDER`, `CONTEXT_WINDOW_BUCKETS`, `QUANTIZATION_BUCKETS`, `RUNTIME_ENGINE_BUCKETS`,
  `HARDWARE_CATEGORIES`, `MODEL_FAMILY_REGISTRY`, and `FACET_GRADUATION_COUNTING`, and the pure
  functions `context_window_bucket(runtime_configuration)`, `quantization_bucket(precision)`,
  `runtime_engine_bucket(runtime)`, `hardware_categories(hardware)`, and `model_family(model)`
  exactly as `data-model.md` defines them. Fail at import if `TASK_ORDER` and `MODALITY_ORDER` do
  not equal `suites.CAPABILITIES` and `suites.MODALITIES` as sets, or if a registry family ID is
  malformed or `unknown`. Passes T002.
- [x] T010 Same module: `build_task_matrix(leaderboard, submissions_dir)` returns `None` unless the
  projection is schema `1.1` with at least one entry; otherwise, for each entry in order, load
  `<submission_id>.json` with `load_json_object`, run `validate_accepted_submission`, resolve the
  suite, and build the row with `_matrix_row`. It raises `SubmissionError` on `not_scored`, a
  suite mismatch, or counts that do not reproduce the entry's metrics over text cases.
  `_facet_summaries(rows, suites)` returns the 29 facets using `FACET_GRADUATION_POLICY`. Passes
  T003, T005, T006.
- [x] T011 Same module: `validate_task_matrix(matrix, leaderboard=None)` enforces the contract and
  every cross-field rule in its `$comment`, recomputes the facets, and, given a leaderboard, checks
  entry count and ID order. `render_task_matrix_bytes(matrix)` uses the shard renderer's settings.
  `write_task_matrix(matrix, output_dir)` validates, returns `None` without writing when the bytes
  exceed the per-file limit, and otherwise writes atomically and returns the path. Passes T001,
  T003, T004.
- [x] T012 `scripts/build_leaderboard.py`: in the `--bundle-output-dir` branch only, call
  `build_task_matrix` before `write_leaderboard_bundle` and `write_task_matrix` after it; keep the
  existing stdout line unchanged and add `task matrix built: N rows` or `task matrix omitted: <reason>`.
  Errors use the existing `leaderboard error:` path and exit `1`. In `submissions.py` change only
  the comment above `FACET_GRADUATION_POLICY` to say `task_matrix.py` reads it. Passes T004 and the
  amended sharding test.
- [x] T013 `site/app.js`, data layer, all exported through `module.exports`: the mirrored constants
  (`TASK_MATRIX_URL`, `TASK_MATRIX_VERSION`, `TASK_ORDER`, `MODALITY_ORDER`, the four bucket
  lists, `GRADUATION_POLICY`, plus the existing `CAPABILITIES` and `MODALITIES`);
  `validateTaskMatrix(payload, registry)`; `summarizeFacets(matrix)`;
  `bindTaskMatrixRow(matrix, entry, position)`; `taskCell(row, suite, capability, modality)`;
  `rowMatchesDimensions(row, view)` and `rowHasApplicableCase(row, suite, view)`, kept apart so the
  page can count rows left out by the second; `taskSortKey(row, suite, view)`;
  `parseViewFragment(text)`; `formatViewFragment(view)`. Extend `sortedEntries` with an optional task-key argument for `sort === "task"`; existing calls keep
  their results. Passes T006 parity, T007, T008 runner tests.
- [x] T014 `site/app.js`, page layer: `loadTaskMatrix()` fetches through `fetchBoundedJson` after
  the first entries render, requires equal entry count and schema version, binds every loaded
  entry, and on any error leaves the matrix unset. It returns at once when the page has no
  `#task-view-filters`, and it neither applies the fragment nor keeps it when the reader changed a
  control first. `loadNextShard` binds new entries and calls
  `withdrawTaskMatrix()` on failure. `resetLeaderboardState` clears matrix state. `render` applies
  the view, fills task cells through `addRow`, writes the facet status, the hidden-row count and
  button state, the not-listed count for a selected task, and the fragment. A `hashchange`
  listener reapplies a valid fragment. Messages, in priority order when no row is shown: nothing
  published at all; nothing published for the selected facet (from `facets`, with the vision
  sentence); hidden by validity; more may be in unloaded shards; no match. Build every node with
  `makeElement` and `textContent`.
- [x] T015 `site/index.html`: inside `#leaderboard-filters`, wrap the five existing fields in
  `<div class="filter-grid">` and after it add
  `<fieldset id="task-view-filters" hidden>` with a legend and labelled selects `task-filter`,
  `modality-filter`, `context-filter`, `quantization-filter`, `engine-filter`, each listing `all`
  and every closed value, including `Vision (image input)`. Add
  `<option value="task" disabled hidden>Selected task outcome</option>` to the sort select. Add
  `<p id="task-view-status" role="status" aria-live="polite" hidden>` and
  `<button id="show-all-validity" type="button" hidden>Show all reported states</button>` after the
  form. Insert five hidden `<th scope="col" class="task-column">` headers after Hardware, each with
  the task name and the unit line "outcome, not a score". Add a note inside the fieldset saying:
  task cells are per-case outcomes and not scores; schema 1.0 tags are registry-derived; buckets are
  parsed from self-reported labels and may be unknown; facet summaries cover all published cells
  while the table covers loaded results. Keep every sentence the existing tests assert.
- [x] T016 `site/styles.css`: move the form's grid rules to `.filter-grid`; lay out the fieldset
  below it at full width with a matching grid of its own; widen
  the table only when task columns are shown; add text-first outcome styles and a selected-column
  style using existing custom properties only; no `url(`, no `@import`; keep the 48rem single
  column and the forced-colours block working. Passes the existing CSS assertions.

## Phase 3: Documentation and verification

- [x] T017 Update living documents to describe the shipped view and remove the statements that it
  does not exist: `docs/guide.md` section 10, `docs/methodology.md` (taxonomy and the paragraph on
  capability scores), `docs/interpreting-results.md` (new "Task cells and dimension buckets"
  section, including unknown buckets and graduation as a label), and
  `docs/submitting-benchmarks.md` (tags now drive task columns; the family registry is edited by
  reviewed pull request only). State the public data boundary change in
  `docs/security-and-privacy.md`. Do not edit specs 001 or 002.
- [x] T018 Run `python -m unittest discover -s tests -v`, `python3 scripts/build_leaderboard.py
  --check`, a bundle build into a temporary directory, `node --check site/app.js`, `python3 -m
  compileall src scripts`, `git diff --check`, and `python3 scripts/public_safety.py --full-tree`.
  Confirm `git diff --stat <base> -- site/data .github` prints nothing.
- [ ] T018a Run `./scripts/public-check --full-tree --strict` where Gitleaks 8.30.1 or newer and the
  maintainer's local denylist are present.
- [ ] T019 In a real browser, serve a temporary bundle locally per `quickstart.md` and check: default clean view with
  its hidden-row count and button; each filter; vision empty state; task sort; a copied fragment
  reopening the same view; keyboard-only operation; 360- and 390-pixel viewports with no sideways
  page scroll; forced colours; and the
  standard board when `task-matrix.json` is deleted or truncated.
- [ ] T020 Open the pull request stating the public data boundary change (Pages serves per-case
  outcomes already public in the repository), no runtime-contract or experimental-scope change,
  and the one amended test. Ask the maintainer to confirm or edit the initial family registry.
  Obtain independent review, merge through branch protection, and verify the Pages bundle on
  `main` contains `task-matrix.json` and the next benchmark pull request still auto-merges.

## Acceptance

The feature is done when every test named above passes on Linux, macOS, and Windows, the success
criteria in `spec.md` hold, and removing `task-matrix.json` from a bundle reproduces today's page.
