# Tasks: Swap-activity measurement gate

**Input**: Design documents in `specs/006-swap-activity-gate/`

Tests in Phase 1 are written first and fail until Phase 2. Paths are repository-relative.

## Phase 1: Fixtures and tests

- [x] T001 Add `tests/fixtures/macos-sampler-synthetic.json`. Top-level `"_label"` states that
  every value is synthetic, hand-written to documented output shapes, and recorded from no machine.
  Named string entries: `vm_stat_16k_base`, `vm_stat_16k_idle` (same swap counters as base, other
  lines changed), `vm_stat_16k_swapins_run` (+8192 pages in), `vm_stat_16k_swapouts_run` (+8192
  out), `vm_stat_16k_window_burst` (+400 pages in), `vm_stat_16k_regressed`, `vm_stat_4k_base`,
  `vm_stat_missing_swapins`, `vm_stat_duplicate_swapouts`, `vm_stat_bad_header`, `boottime_a`,
  `boottime_b`, `swapusage_large` (4096.00M used), `swapusage_small`,
  `listing_v1_none`, `listing_v1_requested`, `listing_v1_other`,
  `listing_v1_two_instances`, `listing_malformed`.
  Use placeholder identifiers such as `synthetic-org/model-a`. No run IDs, hosts, or paths.
- [x] T002 Add `tests/test_macos_sampler.py`: load the adapter with
  `importlib.util.spec_from_file_location`; reuse the run-ID join idiom and `POSIX_SAMPLER_ONLY`
  skip from `tests/test_measurement.py`; build a `fake_readers(...)` helper that replays scripted
  readings. Test classes and cases:
  - `ParserTests` (all platforms): `test_vm_stat_16k_and_4k_page_sizes`,
    `test_vm_stat_rejects_missing_duplicate_or_malformed_lines`,
    `test_boot_seconds_parse_and_reject`, `test_pressure_level_accepts_only_1_2_4`,
    `test_swap_usage_parse_is_self_check_only`,
    `test_listing_v1_instances`,
    `test_listing_rejects_shape_mismatch`.
  - `SwapGateTests`: `test_allowed_bytes_floor_rate_and_cap` (T = 1, 8, 10, 60, 128, 1800 →
    4, 4, 5, 30, 64, 64 MiB), `test_crossing_is_strictly_greater`,
    `test_traffic_sums_both_directions`, `test_counter_regression_fails`,
    `test_page_size_change_fails`, `test_occupancy_never_affects_classification`.
  - `CategoryTests`: `test_memory_pressure_warning_or_critical_at_either_read`,
    `test_thermal_fair_or_above_at_either_read_and_out_of_range_fails`,
    `test_cpu_busy_permille_with_tick_wraparound`, `test_cpu_zero_total_fails`,
    `test_resident_other_model_crosses`, `test_resident_two_requested_instances_cross`,
    `test_resident_none_or_one_requested_is_within`,
    `test_post_without_requested_model_resident_fails`, `test_unmapped_model_fails`,
    `test_categories_are_canonical_order`; POSIX only:
    `test_each_category_is_detected_from_its_own_reader_in_both_phases` (thermal as `[1, 0]` and
    `[0, 1]`).
  - `ConfigTests`: `test_valid_minimal_config`, `test_unknown_or_duplicate_keys_fail`,
    `test_non_loopback_or_decorated_url_fails`, `test_thresholds_may_only_tighten`,
    `test_missing_config_fails_protocol_mode`; POSIX only:
    `test_config_must_be_owner_only_regular_single_link`.
  - `StateTests` (POSIX only): `test_state_round_trip_then_removed`,
    `test_post_without_state_fails`, `test_state_for_other_run_or_models_fails`,
    `test_existing_state_for_same_run_fails_pre`, `test_symlink_state_or_directory_fails`,
    `test_group_readable_or_hardlinked_state_fails`, `test_stale_state_fails_post`,
    `test_pre_sweeps_only_old_matching_files`, `test_reboot_between_phases_fails`,
    `test_clock_step_at_any_moment_never_widens_the_allowance` (+300 s after each reading in turn,
    20 s run, 40 MiB of traffic), `test_nonpositive_or_excessive_elapsed_fails`.
  - `ProtocolTests` (cases that need local files are POSIX only):
    `test_request_rejects_extra_duplicate_or_oversized_input`,
    `test_reading_order_and_exact_window_in_both_phases`,
    `test_response_echoes_binding_and_contains_no_raw_reading`,
    `test_any_failure_writes_nothing_and_exits_nonzero` (subTest per failure reason),
    `test_every_reader_failure_in_either_phase_yields_no_evidence`, `test_deadline_overrun_fails`,
    `test_unsupported_platform_fails_default_readers`,
    `test_unknown_arguments_exit_2_without_sampling`.
  - `SelfCheckTests` (POSIX only): `test_self_check_writes_no_state_and_compares_occupancy`,
    `test_self_check_exit_codes_0_1_2`, `test_self_check_window_bounds`.
  - `CommandTests` (POSIX only): `test_run_command_timeout_nonzero_and_oversize_fail` using
    `sys.executable` as the command.
  - `SystemLibraryTests`: `test_thermal_reader_never_reads_a_nil_receiver_as_nominal`,
    `test_thermal_reader_sends_each_message_under_its_own_signature`,
    `test_cpu_reader_requests_load_ticks_and_keeps_their_order`,
    `test_cpu_reader_rejects_a_failed_kernel_call` against substituted libraries.
  - `DefaultReaderTests` (all platforms): `test_text_readers_run_exactly_these_commands`,
    `test_other_readers_are_the_real_functions`.
  - `ListingHttpTests`: `test_loopback_get_reads_fixture_and_rejects_non_200_and_redirect` against
    a `http.server` bound to `127.0.0.1` on an ephemeral port;
    `test_connected_peer_must_be_loopback` with a substituted connection.
  - `SourceTests`: `test_source_parses_as_python_3_9`, `test_source_imports_only_stdlib_names`,
    `test_tracked_example_config_validates`.
  - `BridgeEndToEndTests` (POSIX only): write a temporary launcher (`#!{sys.executable}`) that loads
    the adapter by absolute path, builds `Readers` replaying a scenario JSON beside it with a
    zero-length sleep, and calls `main(readers=...)`; set `HOME` to a temporary directory with a
    valid config; drive `LocalMeasurementSampler.sample("pre")` then `("post")` and
    `build_measurement_evidence`. Cases: `test_idle_occupancy_is_clean`,
    `test_run_swapins_are_degraded_midrun`, `test_run_swapouts_are_degraded_midrun`,
    `test_pre_window_traffic_is_nonquiescent`,
    `test_host_that_cools_inside_the_post_window_is_degraded_midrun`,
    `test_post_without_pre_raises_measurement_error`, `test_reboot_raises_measurement_error`,
    `test_second_post_raises_measurement_error`, `test_multi_model_run_shares_one_verdict`.
  - `DarwinReaderTests` (`skipUnless(sys.platform == "darwin")`): `test_real_vm_stat_parses`,
    `test_real_boot_and_pressure_parse`, `test_real_thermal_state_in_range`,
    `test_real_cpu_ticks_advance`. Assert shape and range only, never a threshold.
  - `DarwinInstalledSamplerTests` (Darwin on `arm64`):
    `test_every_default_reader_returns_a_usable_reading`,
    `test_installed_file_self_check_runs_through_its_shebang`. A hosted runner has no configuration,
    so exit status 2 with only the configuration unavailable is the one legitimate result; each
    category may read within or crossed.

## Phase 2: Implementation (`adapters/macos/litb_macos_sampler.py`, mode 100755)

- [x] T003 Module header: `#!/usr/bin/env python3`, docstring, `from __future__ import
  annotations`, constants from `data-model.md`, `SamplerFailure(reason)` with the closed reasons.
- [x] T004 Pure parsing: `parse_request(raw) -> Request`, `parse_vm_stat(text) -> VmCounters`,
  `parse_boot_seconds(text) -> int`, `parse_pressure_level(text) -> int`,
  `parse_swap_usage(text) -> int`, `parse_listing(body) -> tuple[str, ...]`,
  `strict_json(raw, limit)` rejecting duplicate keys and non-finite constants.
- [x] T005 Pure gate logic: `allowed_swap_bytes(elapsed, thresholds) -> int`,
  `swap_traffic_bytes(before, after) -> int`, `cpu_busy_permille(before, after) -> int`,
  `allowed_identifiers(config, model_ids) -> frozenset[str]`,
  `resident_crossed(resident, allowed) -> bool`,
  `classify(*, swap_bytes, elapsed, pressure_levels, thermal_states, busy_permille, resident,
  allowed, thresholds) -> list[str]`, `sample_from(categories) -> dict`.
- [x] T006 Configuration: `sampler_root(home) -> str`, `validate_base_url(text) -> (host, port)`,
  `validate_config(obj) -> Config`, `load_config(home) -> Config` with the owner-only file checks.
- [x] T007 State: `open_state_directory(home) -> int`, `state_name(source_run_id) -> str`,
  `sweep_stale_state(directory_fd, now)`, `write_state(directory_fd, state)`,
  `consume_state(directory_fd, request) -> RunState`, `elapsed_seconds(sampled_at, now) -> float`.
- [x] T008 Readers: `run_command(argv, timeout) -> str` (absolute path, no shell, stdin and stderr
  to the null device, minimal `LC_ALL=C` environment, bounded output), `read_thermal_state()`,
  `read_cpu_ticks()`, `fetch_listing(config, timeout) -> bytes` with `http.client`,
  `Readers` dataclass, `default_readers()` with the platform guard, `Deadline` helper.
- [x] T009 Phase drivers: `sample_pre(request, config, readers, home, deadline) -> list[str]`,
  `sample_post(request, config, readers, home, deadline) -> list[str]` following the sequences in
  `data-model.md`; `run_protocol(stdin, stdout, readers, home) -> int`.
- [x] T010 Self-check: `parse_self_check_arguments(argv)`, `self_check(arguments, readers, home,
  out) -> int`; `main(argv=None, *, stdin=None, stdout=None, readers=None, home=None) -> int`;
  `if __name__ == "__main__": raise SystemExit(main())`.
- [x] T011 Add `config/macos-sampler.example.json` (placeholders, loopback URL, no thresholds).

## Phase 3: Documentation and verification

- [x] T012 Update `docs/adapters.md`, `docs/guide.md`, `docs/submitting-benchmarks.md`,
  `docs/interpreting-results.md`, `docs/security-and-privacy.md`, `README.md`, and
  `specs/001-local-inference-testbench/data-model.md` as listed in `plan.md`. Include install
  (`install -m 0700 adapters/macos/litb_macos_sampler.py .local/bin/measurement-sampler`),
  configuration, and self-check commands.
- [x] T013 Run the full unit suite on Linux, `python3 -m py_compile`, `git diff --check`,
  `scripts/build_leaderboard.py --check`, and `scripts/public_safety.py --full-tree`; confirm no
  change under `src/`, `site/`, `scripts/`, `.github/`, or to `pyproject.toml`.
- [ ] T013a Run `scripts/public-check --full-tree --strict` where the local denylist and the pinned
  secret scanner are installed. Pending: neither was available where T013 ran.
- [ ] T014 Obtain independent review; resolve findings; confirm protected checks on all three
  platforms.
- [ ] T015 **Pending on-device** (operator, on a real host) Complete the on-device confirmation list
  in `research.md`, record outcomes there, and only then rely on the adapter for public evidence.
  Optionally add scrubbed recorded outputs as additional fixtures, labelled as recorded.

## Acceptance criteria

- Every named test exists and passes; POSIX-only and Darwin-only cases skip elsewhere with a reason.
- For every reader and every state check there is a test in which failure yields exit status 1 and
  empty standard output; no code path substitutes a default reading.
- A response contains exactly the five protocol keys and a sample with only `outcome` and
  `categories`; a test asserts no digit-bearing reading from the scenario appears in it.
- With 4096 MiB occupancy and unchanged counters the end-to-end result is `clean`; with +8192
  16 KiB pages (128 MiB) in either direction during the run it is `degraded_midrun`; with +400
  pages (6.25 MiB) in the pre window it is `nonquiescent`.
- A configuration value above a built-in default fails validation.
- Self-check leaves the state directory empty and performs no request other than one listing GET.
- `git diff --stat origin/main` lists only the paths in `plan.md`.
