# Research: Task-by-dimension leaderboard view

## Decision 1: A separate Pages-only matrix, not a leaderboard change

The projected leaderboard holds aggregates per configuration cell and no per-case outcome. The
task view needs outcomes, so it is derived as `task-matrix.json` during the Pages bundle step, the
same step that already produces disposable shards.

- `pages.yml` copies four named site files and then runs
  `build_leaderboard.py --bundle-output-dir "$artifact_dir/data"`. Writing one more file into that
  directory needs no workflow change.
- The committed `leaderboard.json`, the index shape, and the shard shape are frozen by specs 001
  and 002 and checked byte-for-byte by the trusted lane. None is touched.
- One existing test, `test_bundle_is_byte_stable_complete_and_individually_bounded`, pins the exact
  set of files in a bundle. It gains the one new name. That is the only edit to an existing test
  and it is the intended place to record a bundle inventory change.

**Rejected**: adding outcomes to shard entries (forks the entry schema shared with the committed
monolith); a new CLI flag and workflow line (more surface for no gain); committing the matrix
(breaks the two-file benchmark pull request); a per-shard matrix (see Decision 3).

## Decision 2: Rows are leaderboard entries, bound by position and content hash

One row per configuration cell of the shipped projection, all validities, in leaderboard order.
The row uses the representative record, the record whose counts the board already displays. A
stale or mismatched pair cannot render because the browser requires equal entry count, equal hash
at each loaded position, and pass counts reproduced from the row's outcomes.

Pages deploys one artifact atomically and the site fetches with `no-cache`, so a mix needs a cache
fault. On a multi-shard board a mismatch in a later shard withdraws the view when that shard loads.

The binding is a consistency check between two files of one deployment, not authentication;
`data-model.md` lists what it cannot see.

**Rejected**: a digest field in the index (the index shape is frozen and can become the committed
file); hashing the shard set in the browser (cannot complete until every shard is loaded);
rows for corroborating records (unbounded, and the board never shows their counts).

## Decision 3: One bounded file, omitted when too large

A row is about 300 bytes, so the 2 MiB per-file limit holds roughly 6,000 cells. Above that the
builder omits the file, prints a notice, and the site shows the standard board. Paginating the
matrix is deferred until the corpus is within sight of the limit. A single file also lets facet
summaries describe the whole corpus while the table is still loading shards.

## Decision 4: Schema 1.0 records take tags from the registry

Schema `1.0` cases store `case_id` only. Validation already requires their case IDs to equal the
resolved suite in order, so position gives the capability and modality without guessing. The site
labels these cells "tag from registry". No accepted file is edited.

## Decision 5: Configured context window, not declared context

`declared_context_tokens` is a property of the model and already part of its identity. The
dimension is the condition of the run, so it uses `runtime_configuration.context_window_tokens`: the
window the contributor reports configuring, not the model's declared limit. The contributor types
that value and nothing measures it, so the page says "configured", not "applied". It is `unknown`
when not reported. Substituting the declared value would present a model limit as a run condition.
The page also says that the suite does not test context length.

## Decision 6: Nominal bit width with an explicit unknown

Precision is free text of up to 80 characters. Four anchored patterns cover the forms seen in
the corpus and their common relatives (`Q4_K_M`, `Q4_0`, `4-bit`, `F16`, `FP8`, `INT4`). One distinct
width is required; conflicts and unrecognized schemes such as bits-per-weight labels are `unknown`.
The exact label stays in the model cell.

Mixed recipes such as `mixed-4-6-bit` match one pattern with their last number only, so a range check
runs first and makes them `unknown`. It looks for two joined numbers, not for words such as "mixed".
A number that ends a word (`Qwen3-4bit`) or carries a unit (`8B-4bit`), or that only a space separates
from the width (`Qwen 3 4-bit`), is a version or a size. A bare version joined to the width
(`Qwen-3-4bit`) cannot be told from a range and is `unknown`; a wrong definite bucket would be worse.

## Decision 7: Runtime engine from the backend, no runtime-name bucket

All nine records report the same runtime name; the backend separates llama.cpp from MLX and is the
part that changes templates and tool parsing. The bucket set is deliberately only the two engines
with published evidence plus `unknown`. Adding an engine is a `dimension_buckets` version bump.
A closed list of runtime product names was not added: it would hardcode application names against
the neutrality principle and would not split the current data.

## Decision 8: Hardware uses the categories the site already filters on

The existing filter's accelerator-kind categories are closed, already understood by readers, and
recomputable in the browser, which gives the binding one more check. The plausibility hardware
class would label seven of nine published cells `unknown` because their execution mode was not
reported.

## Decision 9: Outcomes, not task scores

One binary case per task cannot support a rank, percentage, or interval. Spec 002 rejected
capability pages for that reason and this view keeps to it: cells show what happened. Selecting a
task filters rows and may group them by outcome class; the only band shown remains the all-cases
Wilson band. A task interval should not appear before a task has at least five scored cases in one
suite, the size at which the board already shows a suite-level interval, and adding it needs its
own spec. No interval code is written now.

## Decision 10: Additive suites, one projection

Matrix rows carry a suite index and every count is per row or a count of cells, so a second suite
cannot share a denominator with `standard` / `1.0`. A mixed text-and-vision suite appears through
the registry alone. A suite with no text case has no entry in `all-cases-text` and therefore no
row; choosing its projection belongs to the spec that registers it. This is proved with synthetic
registries patched in tests, not by registering a suite.

## Decision 11: Graduation counts clean cells and registered families

Policy `1.0` fixes 25 entries and five families and leaves both words undefined.

- **Entry**: a configuration cell, so repeated records of one configuration count once, with a
  `clean` representative, matching the page's default filter. Legacy and non-clean cells are
  shown in `cell_count` but do not count.
- **Family**: no submission field exists. Parsing a family from a self-reported name would let a
  submitter mint five families with five invented names. An explicit registry keyed by the exact
  source string is edited only by reviewed pull request, and the trusted benchmark lane cannot
  change it. Unregistered sources are `unknown` and uncounted.

Residual risk: a submitter can still claim a registered source, and can vary a setting to create
more cells. Eligibility is therefore only a label; a page needs a maintainer and a new spec.

## Decision 12: Closed URL fragment for view state

A fragment is never sent to the server. The grammar accepts only allowlisted keys and closed
values and ignores anything else, so `#leaderboard` and `#submit` are unaffected. Search text is
excluded to keep typed text out of shared links. This is the first item to cut if the change must
shrink.

## Cut from this increment

- Per-task ranks, percentages, and intervals.
- Matrix pagination and a per-shard matrix.
- A runtime-name filter, a family column, and option counts in the filter menus.
- A projection for suites without text cases.
- A package version bump: no CLI or report behavior changes.
