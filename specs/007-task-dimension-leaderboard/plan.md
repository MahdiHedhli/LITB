# Implementation plan: Task-by-dimension leaderboard view

**Branch**: `007-task-dimension-leaderboard` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

## Summary

Derive a bounded, versioned, free-text-free task matrix in the Pages bundle step, validate and bind
it strictly in the browser, and extend the existing table and filter form with five task columns,
four dimension filters, a facet status line, and a shareable fragment. The committed leaderboard,
accepted submissions, workflows, and trusted validators are untouched. Without a valid matrix the
page is today's board.

## Technical context

- **Language**: Python 3.11+ standard library; one dependency-free browser script
- **Storage**: one generated file in the temporary Pages artifact; nothing new is committed under
  `site/data/`
- **External boundary**: none added; the same-origin bounded fetch helper is reused
- **Testing**: `unittest`, Node runners invoked from Python and skipped when Node is absent, the
  offline schema validator, and the full publication gates on Linux, macOS, and Windows

## Constitution check

| Principle | Design evidence | Result |
|-----------|-----------------|--------|
| Privacy by Construction | The matrix holds hashes, closed enums, registry IDs, and integers only. Pages newly serves per-case outcomes that are already public in the repository; the pull request must state this data-boundary change. | PASS |
| Hardware and Runtime Neutrality | Buckets are generic except a two-engine vocabulary with `unknown`; exact reported text stays visible. | PASS with note |
| Reproducible Evidence | Versioned matrix, buckets, registry, and counting rule; rows bind to content hashes; append-only records untouched. | PASS |
| Safe, Bounded Evaluation | No runner change. The matrix is size-capped and optional. | PASS |
| Spec-Anchored Quality | Contract and tests precede implementation; superseded statements are amended here, not rewritten. | PASS |

## Design

1. Add `task_matrix.py` with the bucket functions, the family registry, the row and facet
   builders, a validator, a canonical renderer, and a bounded writer. It reads
   `FACET_GRADUATION_POLICY` and the suite registry and re-reads each representative record by its
   content-hash filename. `build_leaderboard` is not modified.
2. In `scripts/build_leaderboard.py`, build and validate the matrix before
   `write_leaderboard_bundle` runs, then write it into the same directory and print one extra line.
   An oversized matrix is omitted with exit `0`; any other matrix error exits `1` and leaves no
   partial bundle.
3. In `site/app.js`, add closed constants, `validateTaskMatrix`, the positional binding, cell and
   facet helpers, the task sort, and fragment parsing. Load the matrix through `fetchBoundedJson`
   after the first leaderboard data renders; every matrix failure is caught locally.
4. In `site/index.html`, move the five existing fields into their own grid inside the form, add a
   hidden fieldset of five selects after that grid, five hidden
   task column headers after Hardware, a facet status paragraph, and the `Show all reported
   states` button. Explain the task view in a note inside the hidden fieldset, so the standard board
   never describes controls it does not show. Amend the caption.
5. In `site/styles.css`, style the fieldset, task cells, and wider table with existing properties.
6. Update the living documents and the one stale code comment. Specs 001 and 002 stay as written.

## Project structure

    src/local_inference_test_bench/task_matrix.py        new
    src/local_inference_test_bench/submissions.py        comment only
    scripts/build_leaderboard.py                         bundle branch
    site/index.html  site/app.js  site/styles.css
    tests/test_task_matrix.py                            new
    tests/js_task_matrix_runner.js                       new
    tests/js_view_state_runner.js                        new
    tests/js_registry_parity_runner.js                   new
    tests/js_task_view_page_runner.js                    new
    tests/test_site.py  tests/test_contracts.py          additions
    tests/test_leaderboard_sharding.py                   one expected file name
    docs/guide.md  docs/methodology.md  docs/interpreting-results.md
    docs/submitting-benchmarks.md  docs/security-and-privacy.md
    specs/007-task-dimension-leaderboard/

Not touched: `site/data/**`, `.github/**`, `scripts/validate_benchmark_change.py`,
`scripts/trusted_submission_automation.py`, `scripts/public_safety.py`, `suites.py`,
`specs/001-*`, `specs/002-*`, `.specify/feature.json` (it has pointed at 001 since the first commit
and no later feature updated it).

## Validation

Run the full unittest suite, `build_leaderboard.py --check`, a bundle build into a temporary
directory, JavaScript syntax and Python compile checks, `git diff --check`, the strict full-tree
and history publication scans, hooks, and Gitleaks. Confirm `git diff --stat` against the base is
empty under `site/data/` and `.github/`. Open the bundle through a local static server and check
the default view, each filter, the vision empty state, keyboard operation, a 360-pixel viewport,
and forced colours. See [quickstart.md](quickstart.md).

## Risks

- **Live-corpus tests**: benchmark pull requests merge automatically and run the same tests. A
  test that pins a count from the nine current records would block the next submission.
- **Totality**: a bucket function that raises on an accepted value would fail the Pages build for
  every later merge. The fuzz and live-corpus tests guard this.
- **Parity**: the browser mirrors the registry, enums, and thresholds. The parity runner must fail
  when either side changes alone.
- **Existing static assertions**: `tests/test_site.py` requires exactly one `fetch(`, no absolute
  URL in `app.js`, unique element IDs, and specific control wording. All must still hold.
