# Implementation plan: Swap-activity measurement gate

**Branch**: `006-swap-activity-gate` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

## Summary

Add one optional, single-file reference macOS sampler that implements the existing sampler
exchange. It classifies `swap` from cumulative swap-in/swap-out traffic (a 10-second window before
the run, the whole run afterwards), really checks the other four categories or fails, hands
counters from pre to post through an owner-only state file, and offers a read-only self-check.
No baseline code, schema, data, or workflow changes.

## Technical context

- **Language**: Python, standard library only; source valid for 3.9 so the host interpreter found
  through the forwarded `PATH` can run it; tests run on the project's 3.11+.
- **Storage**: one owner-only local configuration file and one transient owner-only state file per
  run under `$HOME/.config/litb/macos-sampler/`.
- **External boundary**: two fixed system commands, two in-process system-library reads, and one
  loopback HTTP GET to the operator-named runtime listing.
- **Testing**: `unittest` with synthetic fixtures and injected readers; end-to-end through
  `LocalMeasurementSampler` on POSIX. The command lines and library calls of the real readers are
  checked on every platform through substitutes. On the macOS runner the real readers are called and
  the installed file runs its self-check through its shebang.

## Constitution check

| Principle | Design evidence | Result |
|-----------|-----------------|--------|
| Privacy by Construction | Categorical output only; raw readings stay in memory, private state, or the self-check terminal; synthetic fixtures; no identifiers tracked. | PASS |
| Hardware and Runtime Neutrality | Optional adapter outside the package; baseline unchanged and runnable without it. | PASS |
| Reproducible Evidence | Thresholds are constants with a written derivation; configuration can only tighten. | PASS |
| Safe, Bounded Evaluation | No load, unload, inference, shell, or service start; every read bounded and timed. | PASS |
| Spec-Anchored Quality | Scenarios, data model, and named tests precede implementation; docs updated. | PASS |

## Design

1. **One file, no siblings.** The bridge executes a private snapshot of the approved bytes, so the
   sampler cannot import helpers. Keep pure functions (parsers, arithmetic, classification,
   validation) separate from readers and from the two phase drivers.
2. **Reader seam.** A `Readers` value groups every side-effecting call (`vm_stat_text`,
   `boot_text`, `pressure_text`, `swap_usage_text`, `thermal_state`, `cpu_ticks`, `listing_body`,
   `wall_time`, `monotonic`, `sleep`). `main(argv, *, stdin, stdout, readers, home)` defaults them
   to the real implementations. There is no environment variable, argument, or file that swaps a
   reader; tests pass readers through Python. `HOME` is the only environment value read; it
   locates the configuration and state directories.
3. **Platform guard.** `default_readers()` raises `unsupported_platform` unless
   `sys.platform == "darwin"` and the interpreter runs as `arm64`. The platform reports a nominal thermal state on
   devices without thermal awareness, so other hosts cannot be read honestly. An x86-64 interpreter
   under translation is refused for the same reason. Module import has no platform-specific
   top-level import (`ctypes` libraries are loaded inside the reader functions; `os.getuid` and
   descriptor-relative calls are used only inside functions).
4. **Fail closed by construction.** Phase drivers build the complete sample in memory; `main`
   writes standard output once, after state is durable (pre) or consumed (post). A single
   `except BaseException` boundary maps everything to exit status 1 with nothing written.
5. **Deadline.** A monotonic deadline of 25 seconds from entry into protocol mode; each command or
   request timeout is `min(5, remaining)`; the window sleep is refused if it would pass the
   deadline.
6. **State.** Descriptor-relative exclusive create; consume-then-classify; stale sweep in pre.
7. **Self-check.** Shares readers, parsers, and classification with protocol mode so what the
   operator sees is what the gate computes. Reads occupancy only here.
8. **Scanner hygiene.** New tracked text must avoid literal run IDs in 8-4-4-4-12 form, home
   paths, dotted names ending in reserved private suffixes, and identifiers ending in credential
   words followed by an assignment. Build such test values at run time, as existing tests do.

## Project structure

    adapters/macos/litb_macos_sampler.py          new, mode 100755
    config/macos-sampler.example.json             new
    tests/test_macos_sampler.py                   new
    tests/fixtures/macos-sampler-synthetic.json   new
    docs/adapters.md                              reference adapter section
    docs/guide.md                                 pointer and install line
    docs/submitting-benchmarks.md                 pointer; categories are sampler-defined
    docs/interpreting-results.md                  what `swap` means; no relabelling
    docs/security-and-privacy.md                  local state/config boundary
    README.md                                     one pointer sentence
    specs/001-local-inference-testbench/data-model.md   sampler-defined threshold note
    specs/006-swap-activity-gate/

Unchanged: `src/`, `site/`, `scripts/`, `.github/`, `pyproject.toml`, package version,
`.specify/feature.json` (only the initial commit ever set it; features 002–005 left it alone).

## Documentation of the changed meaning

- `docs/interpreting-results.md`: a category name records that a sampler-defined hard threshold
  was crossed; the schema does not identify the sampler or its numbers. Another sampler may apply an
  occupancy limit instead, so `swap` flags must not be read as one physical quantity. Accepted
  records are append-only and are not relabelled or re-derived.
- `docs/adapters.md`: per its own checklist, the supported platform, state changes (one private
  state file; none in the runtime), rollback (delete the local sampler directory), missing metrics
  (accelerator utilisation, mid-run transients other than swap, file-backed paging), and tests.

## Validation

Full unittest suite on the three CI platforms; `scripts/public-check --full-tree --strict`;
`python3 -m py_compile` and an `ast.parse(..., feature_version=(3, 9))` test for the adapter;
`git diff --check`; confirm `git diff --stat` touches no path under `src/`, `site/`, `scripts/`,
or `.github/`. Then the on-device list in `research.md`, performed by the operator.

## Risks for review

- A reader that returns a default on error instead of raising would create a false clean; every
  parser must reject, and tests enumerate malformed inputs per reader.
- `ctypes` calls into Objective-C and Mach are unverifiable off-device; the Darwin-only tests are
  the first evidence, the operator's self-check the second. A message to a nil object returns zero,
  which would read as nominal, so the reader checks the class, the object, and the method first.
- The listing proves only what the named URL reports; pointing it at another runtime is caught at
  post only by the "no requested model resident" failure.
- Hosted macOS runners are virtual machines with no model runtime and no configuration. Their
  self-check can only end `unavailable` (exit status 2), so it proves that the installed file starts
  and that its readers answer, nothing about thresholds.
- A thermal state above nominal after long accelerator load may turn many runs on fanless or laptop
  Macs into `degraded_midrun`. That is recorded as a known risk, not relaxed.
- Thresholds marked as judgment may prove too strict for long runs on a busy host. The response is
  a recorded amendment, never a silent local loosening.
