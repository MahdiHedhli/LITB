# Research: Swap-activity measurement gate

## Decision: ship a reference adapter, not a core collector

The repository has no swap rule to recalibrate: the bridge in `measurement.py` only runs an
operator-selected executable and derives validity from its two categorical samples. Constitution
principle II places host- and runtime-specific telemetry in optional adapters. A single-file
reference sampler under `adapters/macos/` satisfies both, and gives the gate a reviewed, tested,
public definition.

## Decision: gate on cumulative swap traffic, not occupancy

`vm_stat` prints `Swapins:` and `Swapouts:` from the kernel's 64-bit `vm_statistics64` counters and
the page size in its header. They are cumulative since boot, so a before/after difference measures
traffic in an interval. The kernel adds to them when a transfer completes, in units of the
compressed segment pages actually read or written, so the product with the page size is bytes moved
to or from the backing store, not the larger uncompressed size. Kernel-initiated compaction of swap
files is counted in both directions as well; it uses the same storage and is not excluded.
`sysctl vm.swapusage` reports occupancy: pages that were swapped at some earlier time and may never be
touched again. Occupancy says nothing about whether the measured workload waited on the backing
store; traffic does.

What traffic does not see, stated plainly:

- File-backed pages (for example memory-mapped weights) are evicted without swap and re-read as
  page-ins. That cost appears under `memory_pressure`, not `swap`.
- Compression and decompression that never reach the backing store are memory-pressure work, not
  swap. Self-check prints their deltas for calibration; they do not gate.

## Decision: pre measures a window, post measures the run

- **Pre**: counters at the start and end of a fixed 10-second window. "Is the host paging right
  now?" Ten seconds is long enough to span many swap segments under real paging and leaves
  two thirds of the 30-second bridge bound for process start, listing, and state write.
- **Post**: first action reads counters; traffic is that reading minus the end-of-pre reading saved
  in state. This covers the gap before the first request, every model in a multi-model run, and any
  in-run model load. No end-window is added for swap: it would measure the host after the last
  request finished, and the run delta already contains every in-run event.

Resulting validity under the unchanged derivation (swap only):

| pre | post | validity | reading |
|-----|------|----------|---------|
| within | within | `clean` | no meaningful traffic before or during |
| crossed | within | `nonquiescent` | paging was under way at start, subsided |
| within | crossed | `degraded_midrun` | paging began during the run |
| crossed | crossed | `nonquiescent` | paging throughout; already disturbed at start |

## Threshold derivation

`allowed(T) = min(CAP, max(FLOOR, RATE × T))`, crossing when traffic is strictly greater.

| Constant | Value | Status |
|----------|-------|--------|
| `RATE` | 512 KiB/s | derived from the two assumptions below |
| `CAP` | 64 MiB | derived from the two assumptions below |
| `FLOOR` | 4 MiB | engineering judgment |
| pre window | 10 s | engineering judgment |

Assumptions (both engineering judgment, awaiting on-device calibration):

- **A1, conservative effective swap throughput on internal solid-state storage: 100 MB/s.**
  Fault-driven swap-in reads one compressed segment at a time and then decompresses. Internal
  solid-state storage is expected to sustain far more, so 100 MB/s is meant as a low estimate for it.
  The assumption covers nothing else: on an external or otherwise slower backing store the same
  traffic can cost more time than derived here.
- **A2, tolerable timing contamination: about 0.5 % of wall time, and under one second in any single
  request.** Run-to-run latency variation of local inference is commonly above 1 %.

Derivation:

- **Rate** (aggregate share): 512 KiB/s ÷ 100 MB/s ≈ 0.52 % of wall time spent waiting on swap.
  It binds short runs: a 60-second smoke run is allowed 30 MiB, the 10-second pre window 5 MiB.
- **Cap** (burst bound): two samples cannot show when traffic happened, so all of it must be
  assumed to coincide with one request. 64 MiB ÷ 100 MB/s ≈ 0.67 s. The cap therefore allows about
  0.67 s concentrated in one request, which is a large share, one third to two thirds, of a request
  that takes 1 to 2 s. A clean result does not rule that out. At 1 GB/s the same burst is about
  0.07 s. The cap binds every run longer than 128 seconds.
- **Floor**: sixty-four full 64 KiB segments, the segment size of Apple-silicon macOS, so one
  background wake-up in a very short interval is not a crossing. It never applies to the fixed
  10-second window (5 MiB) or any run above 8 seconds.

| Interval | Allowed traffic | Average rate at the limit |
|----------|-----------------|---------------------------|
| 10 s pre window | 5 MiB | 512 KiB/s |
| 60 s smoke | 30 MiB | 512 KiB/s |
| 128 s and longer | 64 MiB | falls with duration |
| 30 min standard | 64 MiB | about 36 KiB/s |

Separation from real paging: a token step touches essentially all weights and the cache, so an
evicted anonymous page is faulted back within one step. Evicting even 1 % of a 16 GiB working set
moves about 160 MiB each way, more than twice the cap, and it recurs. The noise floor on a host
with idle occupancy is occasional single segments when a background process wakes; that rate is
not established here and is the first calibration target.

### Comparison with a fixed 512 MiB occupancy limit

| Situation | Fixed 512 MiB occupancy limit | This gate |
|-----------|----------------------|-----------|
| 4 GiB occupied, no traffic | blocks | passes |
| 300 MiB occupied, 400 MiB swapped in during run | passes | `swap` at post |
| 0 occupied at start, 200 MiB swapped out during run | passes | `swap` at post |
| 600 MiB occupied, 10 MiB of traffic in a 30-minute run | blocks | passes |
| 600 MiB occupied, 60 MiB of traffic in a 30-minute run | blocks | passes |

Neither rule contains the other. This gate is stricter wherever pages move beyond the allowance,
whatever the occupancy. It is looser in two ways:

- It accepts any amount of swapped memory that is not being touched.
- On hosts that the occupancy limit would have blocked outright, it also admits up to 64 MiB of real
  swap traffic during the run.

The second is a real loosening for those hosts. Its cost is the burst bound above, not zero.

### Known risks, not resolved by loosening

**Background swap traffic.** A long standard run on a host with steady background swap traffic above
roughly 36 KiB/s will exceed the cap and report `degraded_midrun`. That is the cap working as
specified. If on-device calibration shows this happens on a quiet host, the remedy is a recorded
amendment to this section with the measured rates, not a local override: configuration can only
tighten.

**Thermal state after long accelerator load.** The post sample starts right after the last request.
On fanless or laptop Macs, `fair` may be common at that moment after a long run, and every such run is
then `degraded_midrun`. How common is not established here; the on-device list includes it. The rule
stays as it is: `fair` means the platform no longer reports nominal conditions, so timing late in the
run may not match timing at its start. Waiting for the host to cool before the reading would hide
exactly that.

## Decision: the other four categories are checked or the call fails

| Category | Source | Crossing | Status |
|----------|--------|----------|--------|
| `memory_pressure` | `sysctl -n kern.memorystatus_vm_pressure_level` at window start and end | level 2 (warning) or 4 (critical) at either read | values 1/2/4 confirmed in kernel source; 2 covers both the warning and urgent internal levels |
| `thermal` | `NSProcessInfo.thermalState` through `ctypes` at window start and end | fair (1) or above at either read | judgment: only nominal asserts no thermal mitigation |
| `sustained_load` | host CPU tick counters (`host_statistics`, `HOST_CPU_LOAD_INFO`) over the 10 s window | busy share above 10 % of total capacity | judgment: at least twice an idle desktop's background share |
| `resident_models` | read-only loopback listing | any non-requested instance, or more than one instance | definition, not a tunable |

Load average was rejected for `sustained_load`: its one-minute decay still contains the measured
inference at the post sample, so it would mark every run as degraded. Tick deltas over a short
window after the last request returned measure other work on the host. The same window runs in pre.

`thermal` is read twice because one reading after the window would miss a run that ended at `fair` and
cooled within ten seconds. The start reading in post is the one closest to the measured work. Both
readings come from one short-lived process with no run loop. Whether the property refreshes there between
the two reads is not established; on-device confirmation 5 covers it. If it did not
refresh, the second reading would repeat the first, and a rise inside the window would be missed.

`thermal` carries a silent default in its source. Apple's guide states that the property "will always
present thermals as nominal" when the state is unknown or the device has no thermal awareness. No
public interface was found that separates those cases from a cool host. The sampler therefore refuses
hosts other than Apple silicon, checks that the class, object, and method exist (a message to a nil
object returns zero, which is nominal), and leaves the rest to on-device confirmation 5. That every
Apple-silicon Mac reports its real state is an assumption, not a sourced fact.

`resident_models` rules:

- The request carries public model IDs, not runtime selectors, so the local configuration maps each
  public ID to one or more exact runtime identifiers. Matching is exact; aliases are never inferred.
- More than one resident instance crosses even when every instance is a requested model. In a
  multi-model run the later models are measured while earlier ones still occupy memory, and every
  row of that run shares one verdict. Operators who want clean multi-model evidence run one model
  per run or let the runtime keep a single instance.
- Whether the measured model is already resident at pre does not change this category: zero instances
  and exactly one requested instance are both within thresholds. Loading it before the run is still
  advised, because a load inside the run can push pages to swap and use up the run's allowance.
- A post listing with no requested model resident fails the call. It most likely means the listing
  URL or mapping points at something other than the measured runtime, which would otherwise read
  as a false "within".

The only supported listing is `lmstudio_rest_v1` (`GET /api/v1/models`, entries with
`loaded_instances`). It is documented as a plain GET that lists models, not to load, unload, or
generate, and it defines one entry per loaded instance.

The older `GET /api/v0/models` listing is deliberately not supported. Its entries carry one `id` and
one `state`, with no list of instances, and its documentation does not say how a second instance of
the same model appears. If two instances are listed as one entry, the sampler would count one resident
model and report a false "within". A listing that cannot show the condition being checked is no
source for it, so a configuration that names it fails.

The runtime does not require a token by default. When its authentication setting is on, the listing
is expected to be refused and the call fails; the sampler reads no credential and has no option to
send one.

## Decision: owner-only state keyed by run ID

Pre and post are separate bounded processes with no arguments, and the executed snapshot cannot
find sibling files, so the only stable rendezvous is a `HOME`-relative directory (`HOME` is one of
the forwarded environment keys). The file name is a digest of the validated run ID; creation is
exclusive and descriptor-relative; post verifies type, owner, mode, link count, size, binding, age,
boot time, and page size, then unlinks before classifying. A benchmark that raises after pre leaves
one small orphan, which the next pre removes after 24 hours.

The boot time is a stricter check than its name suggests. The kernel shifts `kern.boottime` by the
same amount whenever the calendar clock is set, so equality rules out both a reboot and a stepped
clock, and a stepped clock can never widen the time-based allowance. That holds only if pre reads
the boot time before the clock reading it saves, which it does, just before the end-of-window
counters. In the opposite order, a step between the two readings would be recorded in the boot time
but not in the clock, and post would accept the boot time and add the step to the elapsed time. A
forward step of 300 s would then turn the 10 MiB allowance of a 20-second run into the full 64 MiB.
The cost is that a time correction of a second, or a smaller one that carries over a second
boundary, discards an otherwise good run. That is the safe direction; its frequency is a
confirmation item. `kern.bootsessionuuid` would ignore clock steps but would also leave elapsed time
unprotected.

## Decision: self-check is a local instrument, not evidence

It proves that each reader works on this host, shows current boundary conditions against each
threshold, and reports whether a fixed 512 MiB occupancy limit would have blocked. It does not prove
that a run will be clean, that thresholds are right, or that the listing observes the measured
runtime. Run with `--window` beside a real private run (no sampler selected) to observe run-length
traffic.

## Source verification

Read on 2026-12-23. "Confirmed" means the public source states it; behaviour on a real host still
needs the device list below.

| Fact | Result | Source |
|------|--------|--------|
| `vm_stat` prints `(page size of N bytes)`, `Swapins:`, `Swapouts:` from 64-bit counters, using the kernel page size | confirmed | [vm_stat.c][s1] |
| The counters are lifetime totals of pages moved through compressor segments, added after a successful transfer in backing-store pages | confirmed | [vm_statistics.h][s2], [vm_compressor_backing_store.c][s3] |
| Swap segments are 256 KiB | **contradicted** for Apple-silicon macOS: 64 KiB there, 256 KiB elsewhere; the floor's derivation is corrected, its value is unchanged | [vm_compressor.c][s4] |
| `kern.boottime` changes only on reboot | **contradicted**: it also moves when the calendar clock is set | [clock.c][s5] |
| `kern.boottime` and `vm.swapusage` text formats | confirmed | [sysctl.c][s6] |
| `kern.memorystatus_vm_pressure_level` returns 1, 2, or 4 and needs no privilege on macOS (the privilege check is compiled for other platforms only) | confirmed | [kern_memorystatus_notify.c][s7], [event_private.h][s8] |
| CPU tick order is user, system, idle, nice; `HOST_CPU_LOAD_INFO` is 3; values are unsigned 32-bit | confirmed | [machine.h][s9], [host_info.h][s10], [host.c][s11] |
| `host_statistics` is a fresh reading on every call | **contradicted** for programs that are not part of the platform: beyond 2 to 10 calls per second a copy at most about one second old is returned; harmless across a 10-second window | [host.c][s11] |
| `thermalState` cases in order nominal, fair, serious, critical | confirmed; the numbers 0 to 3 follow from declaration order | [ThermalState][s12] |
| An unknown thermal state is distinguishable | **contradicted**: it reads as nominal | [thermal guide][s13] |
| `GET /api/v1/models`: `models[]`, each with `loaded_instances[]`, each with a string `id` | confirmed | [v1 listing][s14] |
| `GET /api/v0/models`: `data[]`, each with one `id` and one `state`, no instance list | confirmed; the v1 interface is recommended instead; not supported here | [v0 endpoints][s15] |
| Several instances of one model can be loaded, each with its own identifier | confirmed | [loading models][s16] |
| Requests need no token by default | confirmed; the status returned when a token is required is not documented | [authentication][s17] |

[s1]: https://github.com/apple-oss-distributions/system_cmds/blob/main/vm_stat/vm_stat.c
[s2]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/vm_statistics.h
[s3]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/vm/vm_compressor_backing_store.c
[s4]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/vm/vm_compressor.c
[s5]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/kern/clock.c
[s6]: https://github.com/apple-oss-distributions/system_cmds/blob/main/sysctl/sysctl.c
[s7]: https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_memorystatus_notify.c
[s8]: https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/event_private.h
[s9]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/machine.h
[s10]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/host_info.h
[s11]: https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/kern/host.c
[s12]: https://developer.apple.com/documentation/foundation/processinfo/thermalstate-swift.enum
[s13]: https://developer.apple.com/library/mac/documentation/Performance/Conceptual/power_efficiency_guidelines_osx/RespondToThermalStateChanges.html
[s14]: https://lmstudio.ai/docs/developer/rest/list
[s15]: https://lmstudio.ai/docs/developer/rest/endpoints
[s16]: https://lmstudio.ai/docs/typescript/manage-models/loading
[s17]: https://lmstudio.ai/docs/developer/core/authentication

The kernel sources are the published main branch; the version on a given host may differ.

## On-device confirmation (pending; cannot be verified from a development container)

None of these has been performed. Every item is **pending on-device**.

1. `vm_stat` on the target prints `page size of 16384 bytes`, `Swapins:`, and `Swapouts:`, and the
   two counters are whole pages of that size (cross-check a window's swap-out bytes against the
   change in `vm.swapusage` used).
2. Counters are since boot and only reset on reboot; sleep/wake does not reset them.
   `kern.boottime` stays constant to the second across a standard run; note how often it moves.
3. Swap I/O granularity (64 KiB segments by source) and the idle traffic rate with existing
   occupancy, over at least 30 minutes, at least three times.
4. `kern.memorystatus_vm_pressure_level` is readable unprivileged and reads 1 when quiet.
5. `NSProcessInfo.thermalState` through `ctypes` returns 0..3 in a short-lived process and reads 0
   on a quiet desktop host. Under deliberate sustained load it leaves 0 at least once, compared with
   the system's own thermal pressure report. A host on which it never leaves 0 has shown nothing
   about its thermal state. A change between two reads ten seconds apart in one process is visible at
   the second read.
6. `host_statistics` CPU ticks: field order user, system, idle, nice; idle busy share.
7. The runtime's `/api/v1/models` shape and identifiers match the parser, need
   no credential on loopback, and do not start or wake anything. With two instances of one model
   loaded, the listing reports two.
8. The interpreter reached by `/usr/bin/env python3` under the forwarded `PATH` is 3.9 or newer and
   runs natively as `arm64`.
9. One private standard run bracketed by self-check windows: traffic, and elapsed time of each
   phase against the 30-second bound.
10. The thermal state right after a standard run, at the start and end of the post window, with the
    kind of Mac noted (fanless, laptop, or desktop), at least three times.

Record the outcomes in this file before changing any constant.

## Alternatives rejected

- **Raise the occupancy threshold**: still measures the wrong quantity and weakens the gate.
- **Occupancy delta (used after minus used before)**: swap-in of old pages lowers occupancy while
  costing time; equal in and out traffic nets to zero.
- **Rate cap only**: a 30-minute run could move 900 MiB and still pass.
- **Absolute cap only**: a one-minute smoke run could spend 1 % of its time on swap and pass.
- **Separate caps per direction**: doubles the allowance; a page that leaves and returns costs both.
- **Swap end-window in post**: observes the host after measurement ended.
- **Gate on compressions or page-ins**: both rise during ordinary model load; no defensible bound
  without calibration data.
- **Support the older `/api/v0/models` listing**: it may show two instances of one model as one entry,
  a false "within".
- **Accept thermal `fair`, or wait for the host to cool before reading**: either hides the state the
  run ended in.
- **Skip a category that has no reader, or a "not applicable" configuration value**: produces a
  false clean. The call fails instead.
- **`lms ps --json` for the listing**: field names are undocumented and the command may wake the
  service; revisit after on-device confirmation.
- **Environment or argument test hooks in the sampler**: a hook that can replace readings is a way
  to forge evidence. Tests inject readers through the Python entry point only.
- **Loosening through configuration**: makes "reference thresholds" meaningless.
- **Recording the sampler identity or threshold profile in the public schema**: useful, but a
  schema change outside this feature. Documentation carries the caveat instead.
