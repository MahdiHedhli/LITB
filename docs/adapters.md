# Runtime adapters

The baseline speaks the OpenAI-compatible model-list and chat-completions contracts. This covers many
local runtimes without embedding their lifecycle APIs or hardware assumptions in the core project.

An adapter may provide:

- model loading, unloading, and applied-context confirmation;
- runtime-specific reasoning or prompt-template controls;
- time-to-first-token and resource telemetry;
- tokenization for more precise long-context targets; or
- translation from another local inference protocol.

Adapters must preserve these boundaries:

- lifecycle mutations are explicit and separately confirmed;
- only instances created by an adapter may be automatically released;
- endpoints still resolve exclusively to local/private addresses;
- raw model or telemetry payloads are not persisted by default;
- secrets never enter command-line values or reports;
- runtime-specific fields live in namespaced, aggregate-safe metadata; and
- the baseline suite remains runnable without the adapter.

Document each adapter's supported runtime versions, state changes, rollback behavior, missing metrics,
and tests. Do not infer that two runtime aliases identify the same artifact.

## Reference macOS measurement sampler

`adapters/macos/litb_macos_sampler.py` is an optional, standard-library-only sampler for
`--measurement-sampler`. The core does not import it, and any other compatible sampler remains
valid. Its thresholds and their derivation are in
[the feature research](../specs/006-swap-activity-gate/research.md).

**Status**: tested with synthetic readings only. The on-device confirmation list in that research
file is still pending. Complete it on your host before you rely on a clean result.

It judges swap by traffic, not by how much swap is in use. The `pre` call measures 10 seconds; the
`post` call measures everything since then.

| Category | Crossed when |
|---|---|
| `swap` | swap-ins plus swap-outs exceed 512 KiB/s, with at least 4 MiB and at most 64 MiB allowed for the whole interval |
| `memory_pressure` | the kernel pressure level is warning or critical at the start or end of the 10-second window |
| `thermal` | the thermal state is anything but nominal at the start or end of the 10-second window |
| `sustained_load` | processors are more than 10% busy across the 10-second window |
| `resident_models` | a model that was not requested is loaded, or more than one instance is loaded |

If any reading is missing or not understood, the sampler prints nothing and exits nonzero. The CLI
then keeps the private report and creates no evidence.

### Install and configure

From the repository root on the host:

```sh
mkdir -p .local/bin
install -m 0700 adapters/macos/litb_macos_sampler.py .local/bin/measurement-sampler

(umask 077 && mkdir -p "$HOME/.config/litb/macos-sampler")
install -m 0600 config/macos-sampler.example.json "$HOME/.config/litb/macos-sampler/config.json"
```

Edit the installed `config.json`:

- `base_url`: the runtime's loopback address and port, with no path.
- `model_identifiers`: for each model `id` in your manifest, the exact identifiers the runtime
  reports for its loaded instance. Aliases are never guessed.
- `method`: `lmstudio_rest_v1`, the only supported listing.
- `thresholds` (optional): `swap_run_cap_bytes`, `swap_rate_bytes_per_second`, or
  `cpu_busy_permille`. Values may only be stricter than the built-in ones; a looser one is an error.

The configuration must be a regular file owned by you with mode `0600`. No directory from
`.config` down may be a link or writable by others, and `macos-sampler` must have mode `0700`.

### Check the host first

```sh
.local/bin/measurement-sampler --self-check --model-id <public-model-id>
```

This prints each reading beside its limit and, for comparison only, says whether a fixed 512 MiB
occupancy limit would have blocked. It writes no state and sends one read-only listing request. Exit
status is `0` within thresholds, `1` crossed, `2` when a reading or the configuration is
unavailable. Use `--window <seconds>` (up to 3600) to watch longer. A passing self-check is not
evidence about a run.

### Load the model before the run

Load the model you will measure, wait until loading has finished, and only then start the run. The
`pre` call accepts a host with no model loaded, so a load that happens inside the run is not refused.
It can push other memory out to swap, and that traffic counts against the run.

### Boundaries

- **Supported**: macOS on Apple silicon with a native Python 3.9 or newer, and LM Studio 0.4.0 or
  newer for `lmstudio_rest_v1`. LM Studio must accept listing requests without a token; the sampler
  sends none. The swap allowance assumes swap on internal solid-state storage.
- **State changes**: one owner-only file per run under
  `$HOME/.config/litb/macos-sampler/state/`, removed by the `post` call or, if a run was abandoned,
  by a later `pre` call after 24 hours. Nothing in the runtime changes.
- **Rollback**: delete `.local/bin/measurement-sampler` and `$HOME/.config/litb/macos-sampler/`.
- **Fails on purpose**: after a reboot or a wall-clock correction during the run, and when no
  requested model is loaded at the end of the run.
- **Heat**: any state above nominal at the end of the run is reported as `thermal`. This may be common
  after long accelerator load on fanless or laptop Macs, and it makes the run `degraded_midrun`.
- **Not measured**: accelerator use, models held by other runtimes, file-backed paging, and
  memory-pressure, thermal, or load changes that began and ended during the run. macOS reports
  a nominal thermal state when it does not know the real one, and the sampler cannot detect that.
- **Several models in one run**: they share one verdict, and two loaded at once cross
  `resident_models`. Run one model at a time for clean evidence.
- **Tests**: `tests/test_macos_sampler.py`, with labelled synthetic fixtures and Darwin-only checks
  that the real readers return a plausible shape and that the installed file runs.
