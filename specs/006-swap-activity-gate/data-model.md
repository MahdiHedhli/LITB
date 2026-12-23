# Data model: Swap-activity measurement gate

Nothing here is public. The protocol request, response, sidecar, and public schema are unchanged.

## Built-in constants (`adapters/macos/litb_macos_sampler.py`)

| Name | Value | Notes |
|------|-------|-------|
| `ADAPTER_VERSION` | `1.0` | printed by self-check only |
| `QUIET_WINDOW_SECONDS` | 10 | pre and post boundary window |
| `SWAP_RUN_CAP_BYTES` | 67108864 | 64 MiB; tighten-only |
| `SWAP_RATE_BYTES_PER_SECOND` | 524288 | 512 KiB/s; tighten-only |
| `SWAP_FLOOR_BYTES` | 4194304 | fixed |
| `CPU_BUSY_PERMILLE` | 100 | 10 %; tighten-only |
| `MEMORY_PRESSURE_CROSS_LEVELS` | `{2, 4}`; `1` is within | fixed |
| `THERMAL_CROSS_MINIMUM` | 1 | valid readings `0..3`; fixed |
| `STATE_MAX_AGE_SECONDS` | 86400 | fixed |
| `COMMAND_TIMEOUT_SECONDS` | 5 | per subprocess and per HTTP request |
| `CALL_DEADLINE_SECONDS` | 25 | monotonic, from entry into protocol mode |
| `MAX_REQUEST_BYTES` / `MAX_COMMAND_OUTPUT_BYTES` | 262144 | |
| `MAX_LISTING_BYTES` | 4194304 | |
| `MAX_CONFIG_BYTES` / `MAX_STATE_BYTES` | 65536 | |
| `COMPARISON_OCCUPANCY_BYTES` | 536870912 | 512 MiB; self-check comparison only |
| `LISTING_METHOD` / `LISTING_PATH` | `lmstudio_rest_v1` / `/api/v1/models` | the only listing |

## Local layout (never tracked)

    $HOME/.config/litb/macos-sampler/            0700, owner
        config.json                              0600, owner, regular, one link
        state/                                   0700, owner
            run-<first 32 hex of SHA-256(source_run_id)>.json   0600

`HOME` must be an absolute path. `.config` and `litb` must be directories owned by the current
user and not group- or world-writable; `macos-sampler` and `state` must additionally have no group
or other permission bits. Missing directories are created `0700`. Any link in the chain fails.

## Local configuration `1.0`

Closed object; unknown keys, duplicate keys, and non-finite numbers fail.

| Field | Type | Rule |
|-------|------|------|
| `schema_version` | string | fixed `1.0` |
| `resident_models.method` | string | fixed `lmstudio_rest_v1` |
| `resident_models.base_url` | string | exactly `http://<host>:<port>`; host `127.0.0.1`, `localhost`, or `[::1]`; port 1–65535; no path, query, fragment, or user information |
| `resident_models.model_identifiers` | object | 1–1000 keys of public model ID → list of 1–16 unique non-empty runtime identifiers (each at most 256 printable ASCII characters) |
| `thresholds` | object, optional | any of `swap_run_cap_bytes`, `swap_rate_bytes_per_second`, `cpu_busy_permille`; integer, `0 ≤ value ≤ built-in default` |

Tracked example: `config/macos-sampler.example.json` with placeholder IDs only.

## Run state `1.0` (pre → post)

| Field | Type | Rule |
|-------|------|------|
| `schema_version` | string | fixed `1.0` |
| `source_run_id` | string | 1–128 printable ASCII characters (the sidecar bound); must equal the post request |
| `model_ids` | list | must equal the post request, order included |
| `boot_seconds` | integer | `kern.boottime` seconds; must equal the post reading. The kernel also moves this value when the wall clock is stepped, so a step fails the call too |
| `page_size` | integer | must equal the post reading |
| `swapins_pages`, `swapouts_pages` | integer | end-of-pre-window counters; post readings must each be ≥ |
| `sampled_at` | number | wall-clock seconds at that reading; post elapsed must satisfy `0 < elapsed ≤ 86400` |

Lifecycle: pre sweeps regular files named `run-*.json` older than 24 h (at most 256 directory
entries inspected, other names untouched), then creates the file with
`O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW`, mode `0600`, relative to an `O_DIRECTORY|O_NOFOLLOW`
descriptor, writes, and syncs before emitting its response. An existing file for the same run ID
fails. Post opens `O_RDONLY|O_NOFOLLOW`, requires a regular file owned by the current user with no
group/other bits, link count 1, and size within bound, reads it, unlinks it (an unlink failure
fails the call), and only then parses, validates, and classifies. A malformed file is therefore
removed as well; a file that fails the ownership, mode, type, or link checks is left in place.

## Readings (in memory only)

| Reading | Source | Parse rule |
|---------|--------|-----------|
| page size, swap-ins, swap-outs | `/usr/bin/vm_stat` | first line ends `(page size of N bytes)`, N a power of two in 4096..65536; exactly one `Swapins:` and one `Swapouts:` line, digits with optional trailing period |
| boot seconds | `/usr/sbin/sysctl -n kern.boottime` | `{ sec = N, usec = N }` with an optional date, first N > 0 |
| pressure level | `/usr/sbin/sysctl -n kern.memorystatus_vm_pressure_level` | integer in `{1, 2, 4}` |
| thermal state | `NSProcessInfo.processInfo.thermalState` via `ctypes` | integer in `0..3`; a missing class, object, or method fails before the message is sent |
| CPU ticks | `host_statistics(HOST_CPU_LOAD_INFO)` via `ctypes` | four unsigned 32-bit values user, system, idle, nice; deltas modulo 2³²; total delta > 0 |
| resident identifiers | `GET <base_url>/api/v1/models` | see below |
| swap occupancy (self-check only) | `/usr/sbin/sysctl -n vm.swapusage` | `used = N.NNM` |

Listing parse:

- `lmstudio_rest_v1`: object with list `models`; each entry an object with list `loaded_instances`
  whose entries are objects with string `id`; every instance is resident.
- A connected peer that is not a loopback address, an HTTP status other than 200, a redirect, an
  oversized body, or any shape mismatch fails.

## Classification

Categories are emitted in the canonical order `memory_pressure`, `thermal`, `sustained_load`,
`swap`, `resident_models`; `outcome` is `threshold_crossed` exactly when the list is non-empty.

| Category | Pre | Post |
|----------|-----|------|
| `swap` | window traffic > `allowed(window seconds)` | run traffic > `allowed(elapsed since saved reading)` |
| `memory_pressure` | level 2 or 4 at window start or end | same, on the post window |
| `thermal` | state ≥ 1 at window start or end | same, on the post window |
| `sustained_load` | busy permille over window > limit | same, on the post window |
| `resident_models` | resident ⊄ allowed, or more than one resident | same; additionally fails the call when resident ∩ allowed is empty |

`traffic = (Δswap-ins + Δswap-outs) × page size`.
`allowed(T) = min(cap, max(floor, floor_int(rate × T)))`.
`busy permille = 1000 × (Δuser + Δsystem + Δnice) ÷ Δtotal`, integer floor.
`allowed` identifiers are the union of configured identifiers of the requested model IDs.
The pre allowance always uses the fixed `QUIET_WINDOW_SECONDS`, never a measured sleep; the
post allowance uses wall-clock elapsed time since the saved reading. Pre reads the clock just after
its counters and post just before, so elapsed time is never overstated. Pre reads the boot time
before that clock reading and post reads it after its own. A clock step anywhere between the two
clock readings therefore changes the boot time that post sees and fails the call. A step before the
saved reading shifts both clock readings alike, or fails the call as well. The cap bounds any long
interval.

## Phase sequences

    pre:  request → config → mapping covers model_ids → sweep stale
          → counters₀, thermal₀, ticks₀, pressure₀ → sleep window
          → boot, counters₁, clock, ticks₁, pressure₁, thermal₁, listing
          → classify → write state(counters₁) → respond
    post: request → config → mapping → consume state
          → clock, counters₂, boot → verify boot, elapsed, page size, monotonic
          → thermal₂, ticks₂, pressure₂ → sleep window
          → ticks₃, pressure₃, thermal₃, listing
          → classify(run traffic = counters₂ − counters₁) → respond

Any exception, deadline overrun, or failed check ends the process with status 1 and no output.

## Failure reasons (internal closed enum, never emitted in protocol mode)

`request_invalid`, `unsupported_platform`, `config_unavailable`, `config_invalid`,
`model_unmapped`, `state_unavailable`, `state_invalid`, `state_stale`, `state_exists`, `rebooted`,
`counter_regressed`, `page_size_changed`, `clock_invalid`, `reading_unavailable`,
`reading_invalid`, `listing_unavailable`, `listing_invalid`, `runtime_not_observed`, `deadline`.

## Self-check output (terminal only)

Plain text: adapter version; per category the reading, limit, and `within` / `crossed` /
`unavailable`; swap traffic in each direction, the window allowance, the traffic rate, and the time
at that rate to reach the run cap; compression and decompression deltas; occupancy as
`comparison, not applied: a fixed 512 MiB occupancy limit would block | would pass`; resident
identifiers with `requested` / `other` / `unmapped` marks when `--model-id` is given; one
summary verdict. Arguments: `--self-check`, optional `--window SECONDS` (1–3600), optional repeated
`--model-id ID`. Self-check has no call deadline beyond its window plus command timeouts.
