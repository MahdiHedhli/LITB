# Feature specification: Swap-activity measurement gate (reference macOS sampler)

**Feature Branch**: `006-swap-activity-gate`

**Created**: 2026-12-23

**Status**: Implemented; on-device confirmation pending

**Input**: A preflight check with a fixed 512 MiB occupancy limit would block an otherwise quiet
host from producing clean evidence whenever old, idle pages happen to sit in swap. Measure swap
activity across the run instead, keep `clean` / `nonquiescent` / `degraded_midrun` honest,
justify every threshold, and do not loosen the gate merely to make runs pass.

## Scope finding

The public repository contains no swap threshold and no host collector. `--measurement-sampler` runs
an operator-supplied executable, which defines its own thresholds. This feature ships an optional,
standard-library-only reference macOS sampler that an operator can select. Its documents compare the
swap rule with a fixed 512 MiB occupancy limit to show what differs. The baseline CLI, sampler
protocol, sidecar, public schema, leaderboard data, and trusted workflows do not change.

## User scenarios and testing

### User story 1: Idle swap occupancy does not block clean evidence (Priority: P1)

An operator whose host holds any amount of previously swapped, idle memory obtains `clean` evidence
when no meaningful swap traffic occurs before or during the run.

**Acceptance scenarios**:

1. **Given** large swap occupancy and zero swap-in/swap-out counter movement in the pre window and
   across the run, **When** both samples complete, **Then** neither sample names `swap`.
2. **Given** swap occupancy alone, **When** any phase is classified, **Then** occupancy is never
   read in protocol mode and can never create or suppress a category.

### User story 2: Real paging during the run is caught (Priority: P1)

Swap-ins of old pages or swap-outs that occur between the pre and post samples are attributed to
the run, however much swap was already occupied.

**Acceptance scenarios**:

1. **Given** a quiet pre window and run-long swap-in traffic above the allowance, **When** the post
   sample is classified, **Then** it names `swap` and the derived validity is `degraded_midrun`.
2. **Given** the same for swap-out traffic, or for the sum of both directions, **Then** the result
   is identical.
3. **Given** traffic above the pre-window allowance before the run, **Then** the pre sample names
   `swap` and validity is at best `nonquiescent`.

### User story 3: A missing reading can never read as clean (Priority: P1)

Every one of the five categories is evaluated in both phases, or the sampler exits nonzero and the
CLI retains only the private report.

**Acceptance scenarios**:

1. **Given** a post call with no valid state from the same run's pre call, a reboot or a
   stepped wall clock, a host other than Apple-silicon macOS, a counter that moved backwards, a
   changed page size, an unreadable or unparseable source, an absent or invalid local configuration,
   or an undeterminable resident-model listing, **When** the sampler runs, **Then** it writes
   nothing to standard output and exits nonzero.
2. **Given** a requested model with no configured runtime identifier, **Then** both phases fail.

### User story 4: The operator can see the gate locally before trusting it (Priority: P2)

A read-only `--self-check` prints local readings beside each threshold and states whether a fixed
512 MiB occupancy limit would have blocked, without sending inference or changing runtime state.

**Acceptance scenarios**:

1. **Given** `--self-check`, **When** it runs, **Then** it creates no state file, issues at most one
   read-only loopback listing request, and prints readings only to the local terminal.
2. **Given** any protocol-mode invocation, **Then** no raw reading appears in the response.

## Requirements

- **FR-001**: The reference sampler MUST be one optional executable file,
  `adapters/macos/litb_macos_sampler.py`, using only the Python standard library, importable on
  Linux, macOS, and Windows, and syntactically valid for Python 3.9. No baseline module may import
  it and the baseline suite MUST remain runnable without it.
- **FR-002**: Protocol mode (no arguments) MUST implement the existing sampler exchange
  `1.0` unchanged: one bounded strict JSON request on standard input, one closed JSON response on
  standard output, exit status zero only with a complete response.
- **FR-003**: The `swap` category MUST be derived only from the kernel's cumulative swap-in and
  swap-out page counters multiplied by the reported page size, summed across both directions.
  Swap occupancy MUST NOT be read in protocol mode.
- **FR-004**: The pre sample MUST measure a fixed 10-second live window. The post sample MUST
  measure the whole run: counters read first in the post call minus counters saved at the end of
  the pre window. Post MUST NOT add a swap end-window.
- **FR-005**: Swap traffic crosses when it is strictly greater than
  `min(64 MiB, max(4 MiB, 512 KiB/s × elapsed seconds))`. The derivation in `research.md` is
  normative; numbers marked there as engineering judgment remain subject to on-device calibration.
- **FR-006**: Pre-to-post handoff MUST use one owner-only state file per `source_run_id` under a
  fixed `HOME`-relative directory, created exclusively without following links, consumed and removed
  by post before classification, and bound to the run ID, ordered model IDs, boot time, and page
  size. Pre MUST read the boot time before the clock reading it saves, so that a wall-clock step at
  any later moment fails the post call instead of enlarging the elapsed time. Missing, foreign,
  linked, multiply-linked, oversized, malformed, stale (older than 24 h), or mismatched state MUST
  fail the post call. Pre MUST remove stale state files it created in earlier abandoned runs.
- **FR-007**: `memory_pressure`, `thermal`, and `sustained_load` MUST each be read from the host in
  both phases with the rules in `data-model.md`. Pressure and thermal state MUST be read at the
  start and at the end of the 10-second window in each phase, and either reading alone can cross. An
  unknown or out-of-range reading MUST fail the call rather than be treated as within thresholds.
  Because the platform thermal property reports nominal when a device has no thermal awareness, the
  sampler MUST refuse every host other than Apple-silicon macOS instead of reading it as cool.
- **FR-008**: `resident_models` MUST be determined from a read-only listing request to a loopback
  URL named in an owner-only local configuration, using the one supported listing format,
  `lmstudio_rest_v1`, which reports every loaded instance. It crosses
  when any resident instance is not a configured identifier of a requested model, or when more than
  one instance is resident. Absent configuration, an unmapped requested model, a non-loopback URL
  or connected peer, a non-200 answer, or an unparseable listing MUST fail the call. A post listing
  that shows no requested model resident MUST fail the call as not observing the measured runtime.
- **FR-009**: The sampler MUST NOT load or unload a model, send an inference or tokenization
  request, change runtime settings, start a service, use a shell, or read credentials.
- **FR-010**: Local configuration MAY only tighten numeric thresholds. A value looser than the
  built-in default MUST fail validation; it MUST NOT be ignored or clamped.
- **FR-011**: `--self-check` MUST be read-only, MUST NOT write state, MUST print each reading with
  its threshold and verdict plus an informational comparison with a fixed 512 MiB occupancy limit, and
  MUST exit `0` within thresholds, `1` crossed, `2` when any reading or configuration is
  unavailable. Arguments outside the documented self-check options MUST exit `2` without
  sampling.
- **FR-012**: Raw readings, identifiers returned by the runtime, paths, and timestamps MUST NOT
  enter the protocol response, sidecar, public JSON, or any tracked file. They MAY appear only in
  the private state file and on the self-check terminal.
- **FR-013**: Every subprocess MUST use an absolute executable path, no shell, a per-command timeout,
  and bounded output; the whole call MUST enforce its own deadline shorter than the 30-second
  bridge bound and fail rather than emit a partial sample.
- **FR-014**: This feature MUST NOT change `measurement.py`, the supervisor, the CLI, sidecar or
  public schemas, site data, or any workflow.
- **FR-015**: Documentation MUST state that category thresholds are sampler-defined, that accepted
  records cannot be relabelled, and what the reference sampler's `swap` means.

## Success criteria

- **SC-001**: Synthetic idle-occupancy fixtures yield `clean` end to end through
  `LocalMeasurementSampler` and `build_measurement_evidence`.
- **SC-002**: Synthetic swap-in-only, swap-out-only, and mixed traffic above the allowance yield
  `degraded_midrun`; pre-window traffic yields `nonquiescent`.
- **SC-003**: Every failure path in user story 3 produces `MeasurementError` at the bridge and an
  empty standard output from the sampler.
- **SC-004**: The full unit suite passes on Linux, macOS, and Windows; the publication, history,
  and secret gates pass with the new files.
- **SC-005**: On a real Apple-silicon host the operator confirms the items listed under
  "On-device confirmation" in `research.md` before relying on a clean result.

## Assumptions

- Evidence remains self-reported. The sampler narrows honest mistakes; it is not attestation.
- Two samples cannot localize a burst. The absolute cap bounds the worst case in which all run
  traffic coincided with one request. At the assumed throughput that is about 0.67 s, a large share
  of a request that itself takes 1 to 2 s.
- Swap is on internal solid-state storage. The allowance is not derived for slower or external
  backing stores.
- `memory_pressure`, `thermal`, `sustained_load`, and `resident_models` are boundary observations.
  A transient mid-run excursion that resolved before the post sample is visible only through swap
  traffic.
- A thermal state above nominal right after long accelerator load may be common on fanless or laptop
  Macs. Those runs are reported as `degraded_midrun`; the rule is not loosened for them.
- A nominal thermal reading is the platform's own statement. The sampler cannot tell a cool host
  from one whose thermal state the platform does not know; `research.md` lists the confirmation.
- The listing covers one runtime. A model held by another process is not seen as resident; it is
  visible only through its effect on memory, processor load, or swap traffic.
- Accelerator contention from other consumers of an already-resident requested model is not
  observable without privileged telemetry and is documented as a missing metric.
