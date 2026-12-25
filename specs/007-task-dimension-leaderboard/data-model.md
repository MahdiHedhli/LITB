# Data model: Task-by-dimension leaderboard view

Nothing here changes a submission, the leaderboard projection, the index, or a shard. All new data
is derived at Pages bundle time from accepted records and code-controlled registries.

## Task matrix `1.0`

File `task-matrix.json`, written beside the index and shards. Compact JSON, sorted keys, ASCII, one
trailing newline, at most 2 MiB. Contract: `contracts/task-matrix.schema.json`.

| Field | Type | Rule |
|-------|------|------|
| `matrix_version` | string | fixed `1.0` |
| `leaderboard.schema_version` | string | fixed `1.1`; equals the index |
| `leaderboard.facet_id` | string | fixed `all-cases-text`; equals every entry |
| `leaderboard.entry_count` | integer | equals the index and `rows` length |
| `policies.dimension_buckets` | string | fixed `1.0` |
| `policies.model_families` | string | fixed `1.0` |
| `policies.graduation` | object | exact copy of `FACET_GRADUATION_POLICY` `1.0` |
| `policies.graduation_counting` | string | fixed `1.0` |
| `suites` | array | registry suites referenced by rows, sorted by profile then version |
| `rows` | array | one per leaderboard entry, in leaderboard entry order |
| `facets` | array | every closed facet in the fixed order below, including empty ones |

A suite is `{profile, suite_version, cases}` with each case `{case_id, capability, modality}` in
registry order. A matrix is built only for a schema `1.1` projection; a `1.0` or empty projection
has no matrix and the site shows the standard board.

### Row

| Field | Type | Rule |
|-------|------|------|
| `submission_id` | hash | the entry's representative record |
| `suite` | integer | index into `suites` |
| `validity` | enum | the entry's representative validity, including `legacy_unreported` |
| `outcomes` | array | one outcome per suite case, in registry order |
| `dimensions.context_window` | enum | bucket below |
| `dimensions.quantization` | enum | bucket below |
| `dimensions.runtime_engine` | enum | bucket below |
| `dimensions.hardware` | array | one or more hardware categories, unique, ASCII-sorted |
| `model_family` | string | registry family ID or `unknown` |

Outcomes are `pass`, `semantic_only`, `format_only`, `fail`, or `not_applicable`. `not_scored`
cannot occur in an accepted record and is rejected by the builder. Route and termination are not
copied. Rows carry no model name, source, precision text, runtime text, or hardware text; the
browser reads those from the bound leaderboard entry.

Only the representative record of a cell contributes a row, the same record whose pass counts the
board already shows. Corroborating records stay summarized in the entry and add nothing here.

### Binding

Row `k` belongs to the entry at global position `k`. The browser accepts a row for an entry only
when all of these hold, and withdraws the whole matrix otherwise:

- equal `submission_id`; the row's suite equals the entry's profile and suite version and equals
  the browser's own registry copy; equal validity; equal `facet_id`;
- `dimensions.hardware` equals the browser's existing hardware categories for the entry;
- over the suite's `text` cases, the number of cases, of outcomes other than `not_applicable`, of
  `pass` or `semantic_only`, and of `pass` or `format_only` equal the entry's `case_count`,
  `scored_case_count`, `semantic_pass_count`, and `exact_format_pass_count`.

A submission ID is the content hash of the record, and a row is a pure function of that record, the
registries, and the stated policy versions. Equal position, hash, and counts therefore bind the two
files of one honest build without adding a field to the frozen index. Context, quantization, engine,
and family are computed only in Python; the browser checks their enums and does not re-derive them.

The binding catches a missing, stale, reordered, or mixed file. It is not a signature. The browser
never sees the source record, so a hand edit that keeps every count (two outcomes exchanged within a
row, or a different valid bucket with matching facet totals) passes. Both files come from the same
origin and the same deployment, so an editor of one could edit the other. The Python build, which
re-reads each record by its content hash, is the authority.

## Tasks and cells

Column order: `structured_output`, `coding`, `agent_tool_use`, `cyber_triage`, `safety_boundary`.
For one row, task, and modality selection, take the suite cases with that capability and a selected
modality:

| Cell state | Condition | Text |
|------------|-----------|------|
| not in suite | no such case | dash, read aloud as "no case in this suite" |
| not applicable | every selected case `not_applicable` | `n/a` |
| single | one applicable case | `Pass`, `Semantic only`, `Format only`, or `Fail` |
| multiple | two or more applicable cases | counts by outcome "of N scored", plus any `n/a` count |

`Semantic only` means the answer was right and the required format was not; `Format only` is the
reverse. The note under the cell gives the number of cases, any `n/a` count beside scored cases, and,
for schema `1.0` rows, "tag from registry". A cell never shows a percentage or interval.

`Selected task outcome` ordering key, usable only while a task is selected: suite index, then
semantic passes descending, exact-format passes descending, scored cases descending, the existing
rank band, the submission ID. For single-case cells this is pass, semantic only, format only,
fail. The rank band column keeps showing the all-cases band.

## Dimension buckets `1.0`

Inputs are read from the representative record. The filters label `unknown` as "Unknown or not
recognized", or "Window not reported" for the context window, which has no other cause. The exact
reported text stays in the row's existing model cell and hardware details.

**Modality** is not stored per row. A row is in modality `m` when its suite has a case of modality
`m` whose outcome is not `not_applicable`.

**Configured context window** reads `runtime_configuration.context_window_tokens`, the window the
contributor reports configuring, not the model's declared limit. It is a run condition; the standard
suite does not test context length. An absent configuration or `null` value is `unknown`. `declared_context_tokens` is never
substituted. Upper bounds are inclusive.

| Bucket | Tokens |
|--------|--------|
| `at_most_8k` | 1 to 8,192 |
| `over_8k_to_32k` | 8,193 to 32,768 |
| `over_32k_to_128k` | 32,769 to 131,072 |
| `over_128k_to_256k` | 131,073 to 262,144 |
| `over_256k` | above 262,144 |
| `unknown` | not reported |

**Quantization** is the nominal bit width parsed from lower-cased `model.precision`.

First, the format digit of a `Q4_0` or `Q4_1` style label is dropped. Then a label that names a range
of widths is `unknown`: a number, or a `Q` width, joined to the matched width by `-`, `_`, `/`, `+`,
`&`, `~`, an en or em dash, "to", "and", or "or" (`mixed-4-6-bit`, `4 to 8 bit`, `Q4-8`; `_` does not
join after a `Q` width). A number that is part of a word (`Qwen3-4bit`), has a unit (`8B-4bit`), or is
separated only by a space (`Qwen 3 4-bit`) is not the start of a range.

Otherwise collect the integer from every match of these four patterns:

- `(?<![a-z0-9])i?q([1-8])(?![0-9])`
- `(?<![a-z0-9.])([0-9]{1,2})[ -]?bits?(?![a-z0-9])`
- `(?<![a-z0-9])(?:bf|f|float)(16|32)(?![0-9])`
- `(?<![a-z0-9])(?:mxfp|fp|nf|u?int)([0-9]{1,2})(?![0-9])`

Exactly one distinct width maps as below. No match, two different widths (`BF16/FP8`), or an unlisted
width is `unknown`. Mixed-precision schemes average more bits than their nominal label, and the page says
"nominal".

| Width | Bucket |
|-------|--------|
| 1, 2 | `2_bit_or_lower` |
| 3 | `3_bit` |
| 4 | `4_bit` |
| 5 | `5_bit` |
| 6 | `6_bit` |
| 8 | `8_bit` |
| 16, 32 | `16_bit_or_higher` |
| anything else | `unknown` |

**Runtime engine** reads lower-cased `runtime.backend` only. `llama_cpp` when
`(?<![a-z0-9])llama[ ._-]?cpp(?![a-z0-9])` matches; `mlx` when `(?<![a-z0-9])mlx(?![a-z0-9])`
matches; both or neither is `unknown`. `runtime.name` is not bucketed.

**Hardware** reuses the site's existing categories: `["cpu_only"]` when there is no accelerator or
the execution mode is `cpu_only`; otherwise the distinct accelerator kinds among `integrated_gpu`,
`discrete_gpu`, `neural_accelerator`, and `other`.

### Published records under these rules

All nine are `standard` / `1.0`, text only, one record per cell. Outcomes are in column order:
structured output, coding, agent/tool, cyber triage, safety boundary (P pass, S semantic only,
F fail).

| Record | Schema | Validity | Model label | Configured window | Precision | Quantization | Backend | Engine | Hardware | Family | Outcomes |
|--------|--------|----------|-------------|----------------|-----------|--------------|---------|--------|----------|--------|----------|
| `0a6d37745cc1` | 1.0 | legacy | NVIDIA Nemotron 3 Nano Omni | 262,144 `over_128k_to_256k` | GGUF Q4_K_M | `4_bit` | llama.cpp 2.24.0 / Apple Metal | `llama_cpp` | `integrated_gpu` | `nemotron` | P P P P P |
| `223bfbd42698` | 1.0 | legacy | Qwen 3.6 27B | 262,144 `over_128k_to_256k` | MLX 4-bit | `4_bit` | MLX LLM 1.11.0 / Apple Metal | `mlx` | `integrated_gpu` | `qwen` | P P P P P |
| `285102c411a5` | 1.1 | nonquiescent | Gemma 4 12B QAT | 262,144 `over_128k_to_256k` | GGUF Q4_0 | `4_bit` | llama.cpp 2.27.1 / Apple Metal | `llama_cpp` | `integrated_gpu` | `gemma` | P F P S P |
| `57d8926c992f` | 1.0 | legacy | Qwen 3 Coder Next | 262,144 `over_128k_to_256k` | MLX 4-bit | `4_bit` | MLX LLM 1.11.0 / Apple Metal | `mlx` | `integrated_gpu` | `qwen` | P S P P P |
| `5a653a58ad7a` | 1.1 | nonquiescent | Bonsai 27B | 251,648 `over_128k_to_256k` | MLX 2-bit | `2_bit_or_lower` | MLX 1.11.0 / Apple Metal | `mlx` | `integrated_gpu` | `unknown` | P F P P P |
| `60891144ade0` | 1.1 | clean | Qwen 3.6 27B | 262,144 `over_128k_to_256k` | MLX 4-bit | `4_bit` | MLX LLM 1.11.0 / Apple Metal | `mlx` | `integrated_gpu` | `qwen` | P P P P P |
| `7fae46e3d4df` | 1.0 | legacy | Laguna S 2.1 | 262,144 `over_128k_to_256k` | GGUF Q4_K_M | `4_bit` | llama.cpp 2.27.1 / Apple Metal | `llama_cpp` | `integrated_gpu` | `unknown` | P P S P F |
| `be027fa1719f` | 1.0 | legacy | Ornith 1.0 35B MLX 6-bit | 262,144 `over_128k_to_256k` | MLX 6-bit | `6_bit` | MLX LLM 1.11.0 / Apple Metal | `mlx` | `integrated_gpu` | `unknown` | P S P P F |
| `e339d8855d3e` | 1.0 | legacy | NVIDIA Nemotron 3 Nano Omni | 262,144 `over_128k_to_256k` | GGUF Q4_K_M | `4_bit` | llama.cpp 2.24.0 / Apple Metal | `llama_cpp` | `integrated_gpu` | `nemotron` | P P P P P |

This table is a planning snapshot. Tests must not pin it.

## Model-family registry `1.0`

A code-controlled map from an exact, case-sensitive `model.source` string to a family ID matching
`^[a-z0-9][a-z0-9-]{0,39}$` other than `unknown`. Any other source is `unknown` and is not counted.
The module checks every family ID at import, so a malformed one fails the pull request that adds it.
The registry is edited only by reviewed pull request; a benchmark pull request cannot touch it. Initial entries
reuse family names the repository already uses in local discovery:

| Source | Family |
|--------|--------|
| `lmstudio-community/Qwen3.6-27B-MLX-4bit` | `qwen` |
| `lmstudio-community/Qwen3-Coder-Next-MLX-4bit` | `qwen` |
| `lmstudio-community/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-GGUF` | `nemotron` |
| `lmstudio-community/gemma-4-12B-it-QAT-GGUF` | `gemma` |

The Bonsai, Laguna, and Ornith sources are left unregistered for the maintainer to classify.

## Facets and graduation

Closed facets, in order: `task` (five capabilities in column order), `modality` (`text`, `vision`),
`context_window`, `quantization`, `runtime_engine` (bucket tables above, in table order), and
`hardware` (`cpu_only`, `integrated_gpu`, `discrete_gpu`, `neural_accelerator`, `other`): 29
entries. Each is `{dimension, value, cell_count, clean_entry_count, clean_family_count, eligible}`.

- A row is a member of `task` or `modality` when it has an applicable case there, of a bucket facet
  when its value equals the bucket, and of a `hardware` facet when the category is in its list.
- `cell_count` counts member rows of any validity.
- Graduation counting `1.0`: `clean_entry_count` counts member rows with validity `clean`;
  `clean_family_count` counts distinct families other than `unknown` among them.
- `eligible` is true only when both counts meet `FACET_GRADUATION_POLICY` `1.0` (25 and 5).

`FACET_GRADUATION_POLICY` keeps its three keys and values. Eligibility is a label. It creates no
page, route, file, or link.

## View state

| Control | Key | Values | Default |
|---------|-----|--------|---------|
| Task | `task` | `all` or a capability | `all` |
| Modality | `modality` | `all`, `text`, `vision` | `all` |
| Configured context window | `context` | `all` or a bucket | `all` |
| Quantization | `quant` | `all` or a bucket | `all` |
| Runtime engine | `engine` | `all` or a bucket | `all` |
| Hardware (existing) | `hardware` | `all` or a hardware category | `all` |
| Validity (existing) | `validity` | existing five values | `clean` |
| Measurement month (existing) | `period` | `YYYY-MM` | empty |
| Sort (existing) | `sort` | existing six values, plus `task` | `semantic` |

Fragment grammar: `#view` followed by `&key=value` for each non-default control in the order above,
matching `^#view(?:&[a-z]+=[a-z0-9_-]{1,40}){1,9}$`. A duplicate or unknown key, a value outside
its set, or `sort=task` without a task makes the page ignore the whole fragment. The page writes the
fragment when a control changes. When every control is at its default it writes none and clears any
`#view` fragment. The search box is never encoded. Fragments are read and written only while the task
view is available.

The matrix can arrive after the reader has already changed a filter or the sort. Their choice then
stays: the page does not apply the fragment and rewrites it to match the current state. A valid view
link opened after that change, still before the matrix arrives, is the newer choice and is applied.

While the task view is available, the hardware filter lists all five categories, not only those
loaded, and its label reads "Hardware" instead of "Loaded hardware". A shared `hardware` value then
always applies, and an unpublished category says so.

Graduation progress is shown only while exactly one of task, modality, context, quantization,
engine, and hardware is not `all`. Facet text names the dimension before the value, as in "Hardware:
Other".
