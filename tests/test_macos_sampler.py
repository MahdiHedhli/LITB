from __future__ import annotations

import ast
import ctypes
import dataclasses
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from local_inference_test_bench.measurement import (  # noqa: E402
    LocalMeasurementSampler,
    MeasurementError,
    build_measurement_evidence,
)


ADAPTER = ROOT / "adapters" / "macos" / "litb_macos_sampler.py"
EXAMPLE_CONFIG = ROOT / "config" / "macos-sampler.example.json"
FIXTURES = json.loads(
    (ROOT / "tests" / "fixtures" / "macos-sampler-synthetic.json").read_text(encoding="utf-8")
)


def _load_adapter():
    specification = importlib.util.spec_from_file_location("litb_macos_sampler", ADAPTER)
    assert specification is not None and specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


sampler = _load_adapter()

RUN_ID = "-".join(("11111111", "2222", "4333", "8444", "555555555555"))
MIB = 1024 * 1024
MODEL_A = "synthetic-org/model-a"
MODEL_B = "synthetic-org/model-b"
STARTED = 1_700_010_000.0
TICKS = (1000, 1000, 100_000, 0)
TICKS_IDLE = (1010, 1010, 109_980, 0)
TICKS_BUSY = (3000, 2000, 107_000, 0)
POSIX_SAMPLER_ONLY = unittest.skipIf(
    os.name == "nt",
    "sampler local files and single-command sampling require POSIX",
)


@dataclasses.dataclass(frozen=True)
class Fails:
    """A scripted reading that ends in one closed sampler failure."""

    reason: str


def config_value(**listing: object) -> dict:
    value = {
        "method": "lmstudio_rest_v1",
        "base_url": "http://127.0.0.1:1234",
        "model_identifiers": {"model-a": [MODEL_A], "model-b": [MODEL_B]},
    }
    value.update(listing)
    return {"schema_version": "1.0", "resident_models": value}


def request_bytes(phase: str, model_ids: tuple = ("model-a",), run_id: str = RUN_ID) -> bytes:
    return json.dumps(
        {
            "schema_version": "1.0",
            "source_run_id": run_id,
            "phase": phase,
            "model_ids": list(model_ids),
        }
    ).encode("utf-8")


def fake_readers(**script: object):
    """Replay scripted readings in order; a missing or raised reading fails the call."""

    values = {
        "vm_stat_text": [FIXTURES["vm_stat_16k_base"], FIXTURES["vm_stat_16k_idle"]],
        "boot_text": [FIXTURES["boottime_a"]],
        "pressure_text": ["1\n", "1\n"],
        "swap_usage_text": [FIXTURES["swapusage_large"]],
        "thermal_state": [0, 0],
        "cpu_ticks": [TICKS, TICKS_IDLE],
        "listing_body": [FIXTURES["listing_v1_requested"]],
        "wall_time": [STARTED],
        "monotonic": [0.0],
    }
    values.update(script)
    calls: list = []

    def reader(name: str, repeat_last: bool = False):
        queue = list(values[name])

        def read(*_: object):
            calls.append(name)
            value = queue[0] if repeat_last and len(queue) == 1 else queue.pop(0)
            if isinstance(value, Fails):
                raise sampler.SamplerFailure(value.reason)
            if isinstance(value, BaseException):
                raise value
            return value.encode("utf-8") if name == "listing_body" else value

        return read

    built = {
        name: reader(name, repeat_last=name in ("wall_time", "monotonic")) for name in values
    }
    slept: list = []

    def sleep(seconds: float) -> None:
        calls.append("sleep")
        slept.append(seconds)

    readers = sampler.Readers(sleep=sleep, **built)
    return readers, calls, slept


def post_script(**script: object) -> dict:
    values = {
        "vm_stat_text": [FIXTURES["vm_stat_16k_idle"]],
        "wall_time": [STARTED + 1800],
    }
    values.update(script)
    return values


class SamplerCase(unittest.TestCase):
    def assert_reason(self, reason: str, call, *arguments: object, **keywords: object) -> None:
        with self.assertRaises(sampler.SamplerFailure) as raised:
            call(*arguments, **keywords)
        self.assertEqual(raised.exception.reason, reason)

    def classify(self, **changes: object) -> list:
        values = {
            "swap_bytes": 0,
            "elapsed": 1800,
            "pressure_levels": (1, 1),
            "thermal_states": (0, 0),
            "busy_permille": 0,
            "resident": (MODEL_A,),
            "allowed": frozenset({MODEL_A}),
            "thresholds": sampler.Thresholds(),
        }
        values.update(changes)
        return sampler.classify(**values)

    def make_home(self, value: object = None) -> str:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "home"
        directory = root / ".config" / "litb" / "macos-sampler"
        directory.mkdir(parents=True)
        for path in (root, root / ".config", root / ".config" / "litb", directory):
            path.chmod(0o700)
        config = directory / "config.json"
        config.write_text(json.dumps(value or config_value()), encoding="utf-8")
        config.chmod(0o600)
        return os.fspath(root)

    def state_directory(self, home: str) -> Path:
        return Path(home) / ".config" / "litb" / "macos-sampler" / "state"

    def state_files(self, home: str) -> list:
        directory = self.state_directory(home)
        return sorted(directory.iterdir()) if directory.is_dir() else []

    def run_main(self, raw: bytes, home: str, script: dict) -> tuple:
        """Return exit status, standard output, and the last internal failure reason."""

        reasons: list = []

        class Recorded(sampler.SamplerFailure):
            def __init__(self, reason: str) -> None:
                super().__init__(reason)
                reasons.append(reason)

        output = io.BytesIO()
        readers, _, _ = fake_readers(**script)
        with mock.patch.object(sampler, "SamplerFailure", Recorded):
            status = sampler.main(
                [], stdin=io.BytesIO(raw), stdout=output, readers=readers, home=home
            )
        return status, output.getvalue(), reasons[-1] if reasons else None

    def run_pre(self, home: str, **script: object) -> dict:
        status, output, reason = self.run_main(request_bytes("pre"), home, script)
        self.assertEqual((status, reason), (0, None))
        return json.loads(output)["sample"]

    def run_post(self, home: str, **script: object) -> dict:
        status, output, reason = self.run_main(
            request_bytes("post"), home, post_script(**script)
        )
        self.assertEqual((status, reason), (0, None))
        return json.loads(output)["sample"]

    def assert_fails(
        self, reason: str, home: str, phase: str = "post", raw: bytes = b"", **script: object
    ) -> None:
        values = post_script(**script) if phase == "post" else script
        result = self.run_main(raw or request_bytes(phase), home, values)
        self.assertEqual(result, (1, b"", reason))


class ParserTests(SamplerCase):
    def test_fixture_file_is_labelled_synthetic(self) -> None:
        self.assertIn("Synthetic", FIXTURES["_label"])

    def test_vm_stat_16k_and_4k_page_sizes(self) -> None:
        self.assertEqual(
            sampler.parse_vm_stat(FIXTURES["vm_stat_16k_base"]),
            sampler.VmCounters(16384, 1_000_000, 2_000_000),
        )
        self.assertEqual(sampler.parse_vm_stat(FIXTURES["vm_stat_4k_base"]).page_size, 4096)

    def test_vm_stat_rejects_missing_duplicate_or_malformed_lines(self) -> None:
        base = FIXTURES["vm_stat_16k_base"]
        malformed = {
            "missing": FIXTURES["vm_stat_missing_swapins"],
            "duplicate": FIXTURES["vm_stat_duplicate_swapouts"],
            "header": FIXTURES["vm_stat_bad_header"],
            "empty": "",
            "odd page size": base.replace("16384", "16385"),
            "huge page size": base.replace("16384", "131072"),
            "negative": base.replace(" 1000000.", " -1000000."),
            "not a number": base.replace(" 1000000.", " unknown."),
            "over 64 bits": base.replace(" 1000000.", " 18446744073709551616."),
            "truncated": base[: base.index("Swapins")],
        }
        for name, text in malformed.items():
            with self.subTest(name):
                self.assert_reason("reading_invalid", sampler.parse_vm_stat, text)

    def test_boot_seconds_parse_and_reject(self) -> None:
        self.assertEqual(sampler.parse_boot_seconds(FIXTURES["boottime_a"]), 1_700_000_000)
        for text in ("", "1700000000", "{ sec = 0, usec = 0 }", "{ sec = -1, usec = 0 }", "{ sec"):
            with self.subTest(text=text):
                self.assert_reason("reading_invalid", sampler.parse_boot_seconds, text)

    def test_pressure_level_accepts_only_1_2_4(self) -> None:
        self.assertEqual([sampler.parse_pressure_level(f"{n}\n") for n in (1, 2, 4)], [1, 2, 4])
        for text in ("", "0", "3", "5", "-1", "01", "1 1", "normal"):
            with self.subTest(text=text):
                self.assert_reason("reading_invalid", sampler.parse_pressure_level, text)

    def test_swap_usage_parse_is_self_check_only(self) -> None:
        self.assertEqual(sampler.parse_swap_usage(FIXTURES["swapusage_large"]), 4096 * MIB)
        self.assertEqual(sampler.parse_swap_usage(FIXTURES["swapusage_small"]), 25 * MIB // 2)
        for text in ("", "used = 1.0G", "used = 1.00M  used = 2.00M "):
            with self.subTest(text=text):
                self.assert_reason("reading_invalid", sampler.parse_swap_usage, text)

    def test_listing_v1_instances(self) -> None:
        def parse(name: str) -> tuple:
            return sampler.parse_listing(FIXTURES[name].encode())

        self.assertEqual(parse("listing_v1_none"), ())
        self.assertEqual(parse("listing_v1_requested"), (MODEL_A,))
        self.assertEqual(parse("listing_v1_two_instances"), (MODEL_A, MODEL_A + ":2"))

    def test_listing_rejects_shape_mismatch(self) -> None:
        cases = (
            FIXTURES["listing_malformed"],
            # One entry per model with a state: it cannot show a second instance.
            '{"data": [{"id": "a", "state": "loaded"}]}',
            '{"models": [{"id": "a", "state": "loaded"}]}',
            '{"error": "unauthorized"}',
            '{"models": [{"key": "a"}]}',
            '{"models": ["a"]}',
            '{"models": [{"loaded_instances": [{}]}]}',
            '{"models": [{"loaded_instances": ["a"]}]}',
            '{"models": [{"loaded_instances": [{"id": ""}]}]}',
            '{"models": [], "models": []}',
            "[]",
            "",
            "[" * 100_000,
        )
        for body in cases:
            with self.subTest(body=body[:60]):
                self.assert_reason("listing_invalid", sampler.parse_listing, body.encode())

    def test_strict_json_rejects_duplicates_and_non_finite_numbers(self) -> None:
        for raw in (b'{"a":1,"a":2}', b"NaN", b"Infinity", b"1e999", b"\xff", b"123456"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                sampler.strict_json(raw, 5 if raw == b"123456" else 100)


class SwapGateTests(SamplerCase):
    def counters(self, name: str):
        return sampler.parse_vm_stat(FIXTURES[name])

    def test_allowed_bytes_floor_rate_and_cap(self) -> None:
        defaults = sampler.Thresholds()
        for seconds, expected in ((1, 4), (8, 4), (10, 5), (60, 30), (128, 64), (1800, 64)):
            with self.subTest(seconds=seconds):
                self.assertEqual(sampler.allowed_swap_bytes(seconds, defaults), expected * MIB)
        for seconds in (0, -1, float("nan"), float("inf")):
            with self.subTest(seconds=seconds):
                self.assert_reason(
                    "clock_invalid", sampler.allowed_swap_bytes, seconds, defaults
                )

    def test_crossing_is_strictly_greater(self) -> None:
        self.assertEqual(self.classify(swap_bytes=64 * MIB), [])
        self.assertEqual(self.classify(swap_bytes=64 * MIB + 1), ["swap"])
        self.assertEqual(self.classify(swap_bytes=5 * MIB, elapsed=10), [])
        self.assertEqual(self.classify(swap_bytes=5 * MIB + 1, elapsed=10), ["swap"])

    def test_traffic_sums_both_directions(self) -> None:
        before = sampler.VmCounters(16384, 100, 200)
        after = sampler.VmCounters(16384, 103, 205)
        self.assertEqual(sampler.swap_traffic_bytes(before, after), 8 * 16384)
        # Neither direction alone exceeds the cap; the sum does.
        both = sampler.VmCounters(16384, 100 + 2100, 200 + 2100)
        traffic = sampler.swap_traffic_bytes(before, both)
        self.assertLess(traffic / 2, 64 * MIB)
        self.assertEqual(self.classify(swap_bytes=traffic), ["swap"])

    def test_counter_regression_fails(self) -> None:
        self.assert_reason(
            "counter_regressed",
            sampler.swap_traffic_bytes,
            self.counters("vm_stat_16k_base"),
            self.counters("vm_stat_16k_regressed"),
        )
        # A fall in one direction is not hidden by a rise in the other.
        self.assert_reason(
            "counter_regressed",
            sampler.swap_traffic_bytes,
            sampler.VmCounters(16384, 100, 200),
            sampler.VmCounters(16384, 900, 199),
        )

    def test_page_size_change_fails(self) -> None:
        self.assert_reason(
            "page_size_changed",
            sampler.swap_traffic_bytes,
            self.counters("vm_stat_16k_base"),
            self.counters("vm_stat_4k_base"),
        )

    @POSIX_SAMPLER_ONLY
    def test_occupancy_never_affects_classification(self) -> None:
        home = self.make_home()
        unread = AssertionError("occupancy was read in protocol mode")
        for phase in ("pre", "post"):
            script = post_script() if phase == "post" else {}
            readers, calls, _ = fake_readers(swap_usage_text=[unread], **script)
            output = io.BytesIO()
            status = sampler.main(
                [],
                stdin=io.BytesIO(request_bytes(phase)),
                stdout=output,
                readers=readers,
                home=home,
            )
            self.assertEqual(status, 0)
            self.assertNotIn("swap_usage_text", calls)
            self.assertEqual(json.loads(output.getvalue())["sample"]["categories"], [])


class CategoryTests(SamplerCase):
    def test_memory_pressure_warning_or_critical_at_either_read(self) -> None:
        for levels in ((2, 1), (1, 2), (4, 1), (1, 4)):
            with self.subTest(levels=levels):
                self.assertEqual(self.classify(pressure_levels=levels), ["memory_pressure"])
        for levels in ((), (1, 3), (0, 1)):
            with self.subTest(levels=levels):
                self.assert_reason("reading_invalid", self.classify, pressure_levels=levels)

    def test_thermal_fair_or_above_at_either_read_and_out_of_range_fails(self) -> None:
        self.assertEqual(self.classify(thermal_states=(0, 0)), [])
        for states in ((1, 0), (0, 1), (2, 0), (0, 3), (1, 1)):
            with self.subTest(states=states):
                self.assertEqual(self.classify(thermal_states=states), ["thermal"])
        self.assert_reason("reading_invalid", self.classify, thermal_states=())
        for state in (-1, 4, None, True, "0"):
            for states in ((state, 0), (0, state), (1, state)):
                with self.subTest(states=states):
                    self.assert_reason("reading_invalid", self.classify, thermal_states=states)

    def test_cpu_busy_permille_with_tick_wraparound(self) -> None:
        self.assertEqual(sampler.cpu_busy_permille((0, 0, 0, 0), (50, 30, 900, 20)), 100)
        top = 2**32 - 10
        self.assertEqual(sampler.cpu_busy_permille((top, 0, top, 0), (40, 0, 940, 0)), 50)
        self.assertEqual(self.classify(busy_permille=100), [])
        self.assertEqual(self.classify(busy_permille=101), ["sustained_load"])

    def test_cpu_zero_total_fails(self) -> None:
        for before, after in ((TICKS, TICKS), ((0, 0, 0), (1, 1, 1)), (TICKS, (2**32, 0, 0, 0))):
            with self.subTest(after=after):
                self.assert_reason("reading_invalid", sampler.cpu_busy_permille, before, after)

    def test_resident_other_model_crosses(self) -> None:
        self.assertEqual(self.classify(resident=("other",)), ["resident_models"])

    def test_resident_two_requested_instances_cross(self) -> None:
        allowed = frozenset({MODEL_A, MODEL_B})
        for resident in ((MODEL_A, MODEL_B), (MODEL_A, MODEL_A)):
            self.assertEqual(
                self.classify(resident=resident, allowed=allowed), ["resident_models"]
            )

    def test_resident_none_or_one_requested_is_within(self) -> None:
        self.assertEqual(self.classify(resident=()), [])
        self.assertEqual(self.classify(resident=(MODEL_A,)), [])

    @POSIX_SAMPLER_ONLY
    def test_post_without_requested_model_resident_fails(self) -> None:
        for listing in ("listing_v1_none", "listing_v1_other"):
            home = self.make_home()
            self.run_pre(home)
            self.assert_fails("runtime_not_observed", home, listing_body=[FIXTURES[listing]])

    @POSIX_SAMPLER_ONLY
    def test_unmapped_model_fails(self) -> None:
        home = self.make_home()
        for phase in ("pre", "post"):
            self.assert_fails(
                "model_unmapped", home, phase, request_bytes(phase, ("model-a", "model-c"))
            )

    def test_categories_are_canonical_order(self) -> None:
        self.assertEqual(
            self.classify(
                swap_bytes=65 * MIB,
                pressure_levels=(4, 4),
                thermal_states=(3, 3),
                busy_permille=900,
                resident=("other",),
            ),
            ["memory_pressure", "thermal", "sustained_load", "swap", "resident_models"],
        )

    @POSIX_SAMPLER_ONLY
    def test_each_category_is_detected_from_its_own_reader_in_both_phases(self) -> None:
        listing = [FIXTURES["listing_v1_two_instances"]]
        crossings = (
            ("memory_pressure", {"pressure_text": ["1\n", "2\n"]}),
            ("memory_pressure", {"pressure_text": ["2\n", "1\n"]}),
            # Cooled during the window, and warmed during the window.
            ("thermal", {"thermal_state": [1, 0]}),
            ("thermal", {"thermal_state": [0, 1]}),
            ("sustained_load", {"cpu_ticks": [TICKS, TICKS_BUSY]}),
            ("resident_models", {"listing_body": listing}),
        )
        for category, script in crossings:
            with self.subTest(category=category, script=script):
                home = self.make_home()
                self.assertEqual(self.run_pre(home, **script)["categories"], [category])
                self.assertEqual(self.run_post(home, **script)["categories"], [category])


class ConfigTests(SamplerCase):
    def test_valid_minimal_config(self) -> None:
        config = sampler.validate_config(config_value())
        self.assertEqual((config.host, config.port), ("127.0.0.1", 1234))
        self.assertEqual(config.thresholds, sampler.Thresholds())
        self.assertEqual(
            sampler.allowed_identifiers(config, ("model-a", "model-b")),
            frozenset({MODEL_A, MODEL_B}),
        )

    def test_unknown_or_duplicate_keys_fail(self) -> None:
        extra = {**config_value(), "note": "x"}
        nested = config_value(note="x")
        version = {**config_value(), "schema_version": "2.0"}
        cases = [
            extra,
            nested,
            version,
            {},
            [],
            {"schema_version": "1.0"},
            config_value(method="lms_ps"),
            config_value(method="lmstudio_rest_v0"),
            config_value(method=[]),
            config_value(model_identifiers={}),
            config_value(model_identifiers={"model-a": []}),
            config_value(model_identifiers={"model-a": ["x", "x"]}),
            config_value(model_identifiers={"model-a": [""]}),
            config_value(model_identifiers={"model-a": ["x\n"]}),
            config_value(model_identifiers={"model/a": ["x"]}),
            config_value(model_identifiers={"model-a": "x"}),
        ]
        for value in cases:
            with self.subTest(value=value):
                self.assert_reason("config_invalid", sampler.validate_config, value)
        with self.assertRaises(ValueError):
            sampler.strict_json(b'{"schema_version":"1.0","schema_version":"1.0"}', 1000)

    def test_non_loopback_or_decorated_url_fails(self) -> None:
        self.assertEqual(sampler.validate_base_url("http://localhost:1"), ("localhost", 1))
        self.assertEqual(sampler.validate_base_url("http://[::1]:65535"), ("::1", 65535))
        for url in (
            "http://example.com:1234",
            "http://127.0.0.2:1234",
            "https://127.0.0.1:1234",
            "http://127.0.0.1",
            "http://127.0.0.1:0",
            "http://127.0.0.1:65536",
            "http://127.0.0.1:1234/",
            "http://127.0.0.1:1234?x",
            "http://127.0.0.1:1234#x",
            "http://name@127.0.0.1:1234",
            "http://127.0.0.1:1234\n",
            None,
        ):
            with self.subTest(url=url):
                self.assert_reason("config_invalid", sampler.validate_base_url, url)

    def test_thresholds_may_only_tighten(self) -> None:
        defaults = {
            "swap_run_cap_bytes": sampler.SWAP_RUN_CAP_BYTES,
            "swap_rate_bytes_per_second": sampler.SWAP_RATE_BYTES_PER_SECOND,
            "cpu_busy_permille": sampler.CPU_BUSY_PERMILLE,
        }
        for name, limit in defaults.items():
            for accepted in (0, limit - 1, limit):
                config = sampler.validate_config(
                    {**config_value(), "thresholds": {name: accepted}}
                )
                self.assertEqual(getattr(config.thresholds, name), accepted)
            for rejected in (limit + 1, -1, 1.0, True, "1", None):
                with self.subTest(name=name, rejected=rejected):
                    self.assert_reason(
                        "config_invalid",
                        sampler.validate_config,
                        {**config_value(), "thresholds": {name: rejected}},
                    )
        self.assert_reason(
            "config_invalid",
            sampler.validate_config,
            {**config_value(), "thresholds": {"swap_floor_bytes": 1}},
        )

    def test_missing_config_fails_protocol_mode(self) -> None:
        reason = "unsupported_platform" if os.name == "nt" else "config_unavailable"
        with tempfile.TemporaryDirectory() as temporary:
            for phase in ("pre", "post"):
                self.assert_fails(reason, temporary, phase)

    @POSIX_SAMPLER_ONLY
    def test_config_must_be_owner_only_regular_single_link(self) -> None:
        def readable(path: Path) -> None:
            path.chmod(0o640)

        def linked(path: Path) -> None:
            os.link(path, path.with_name("second.json"))

        def symbolic(path: Path) -> None:
            path.rename(path.with_name("real.json"))
            path.symlink_to("real.json")

        def fifo(path: Path) -> None:
            path.unlink()
            os.mkfifo(path, 0o600)

        def oversized(path: Path) -> None:
            path.write_bytes(b" " * (sampler.MAX_CONFIG_BYTES + 1))

        def shared_directory(path: Path) -> None:
            path.parent.chmod(0o750)

        def writable_parent(path: Path) -> None:
            path.parent.parent.chmod(0o770)

        def directory_link(path: Path) -> None:
            real = path.parent.with_name("elsewhere")
            path.parent.rename(real)
            path.parent.symlink_to(real, target_is_directory=True)

        for change in (
            readable,
            linked,
            symbolic,
            fifo,
            oversized,
            shared_directory,
            writable_parent,
            directory_link,
        ):
            with self.subTest(change=change.__name__):
                home = self.make_home()
                self.assertIsInstance(sampler.load_config(home), sampler.Config)
                change(Path(home) / ".config" / "litb" / "macos-sampler" / "config.json")
                self.assert_reason("config_unavailable", sampler.load_config, home)
        self.assert_reason("config_unavailable", sampler.load_config, "relative")
        self.assert_reason("config_unavailable", sampler.load_config, "")


@POSIX_SAMPLER_ONLY
class StateTests(SamplerCase):
    def test_state_round_trip_then_removed(self) -> None:
        home = self.make_home()
        self.assertEqual(self.run_pre(home)["categories"], [])
        files = self.state_files(home)
        self.assertEqual([path.name for path in files], [sampler.state_name(RUN_ID)])
        self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(files[0].parent.stat().st_mode), 0o700)
        self.assertNotIn(RUN_ID, files[0].name)
        self.assertEqual(self.run_post(home)["categories"], [])
        self.assertEqual(self.state_files(home), [])

    def test_post_uses_the_end_of_pre_window_counters(self) -> None:
        # 400 pages moved inside the pre window, none afterwards: post must not count them.
        home = self.make_home()
        burst = FIXTURES["vm_stat_16k_window_burst"]
        pre = self.run_pre(home, vm_stat_text=[FIXTURES["vm_stat_16k_base"], burst])
        self.assertEqual(pre["categories"], ["swap"])
        post = self.run_post(home, vm_stat_text=[burst], wall_time=[STARTED + 1])
        self.assertEqual(post["categories"], [])

    def test_post_without_state_fails(self) -> None:
        self.assert_fails("state_unavailable", self.make_home())

    def test_state_for_other_run_or_models_fails(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        self.assert_fails(
            "state_unavailable", home, raw=request_bytes("post", run_id="another-run")
        )
        self.assert_fails("state_invalid", home, raw=request_bytes("post", ("model-b",)))
        self.assert_fails("state_unavailable", home)

    def test_state_content_is_strictly_validated(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        path = self.state_files(home)[0]
        valid = json.loads(path.read_text(encoding="utf-8"))
        changes: list = [
            {"source_run_id": "another-run"},
            {"schema_version": "2.0"},
            {"boot_seconds": "1700000000"},
            {"swapins_pages": -1},
            {"swapouts_pages": 1.5},
            {"sampled_at": True},
            {"extra": 1},
        ]
        contents = [json.dumps({**valid, **change}) for change in changes]
        contents += ["", "{", "[]", json.dumps({**valid, "sampled_at": 0})[:-2] + "1e999}"]
        for content in contents:
            with self.subTest(content=content[-60:]):
                path.write_text(content, encoding="utf-8")
                path.chmod(0o600)
                self.assert_fails("state_invalid", home)
                self.assertFalse(path.exists())

    def test_existing_state_for_same_run_fails_pre(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        before = self.state_files(home)[0].read_bytes()
        self.assert_fails("state_exists", home, "pre")
        self.assertEqual(self.state_files(home)[0].read_bytes(), before)

    def test_symlink_state_or_directory_fails(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        path = self.state_files(home)[0]
        moved = path.with_name("moved")
        path.rename(moved)
        path.symlink_to(moved)
        self.assert_fails("state_unavailable", home)
        self.assert_fails("state_exists", home, "pre")

        directory = self.state_directory(home)
        real = directory.with_name("elsewhere")
        directory.rename(real)
        directory.symlink_to(real, target_is_directory=True)
        self.assert_fails("state_unavailable", home)
        self.assert_fails("state_unavailable", home, "pre")

    def test_group_readable_or_hardlinked_state_fails(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        path = self.state_files(home)[0]
        path.chmod(0o640)
        self.assert_fails("state_unavailable", home)
        path.chmod(0o600)
        second = path.with_name("second")
        os.link(path, second)
        self.assert_fails("state_unavailable", home)
        second.unlink()
        self.state_directory(home).chmod(0o750)
        self.assert_fails("state_unavailable", home)
        self.state_directory(home).chmod(0o700)
        self.assertEqual(self.run_post(home)["categories"], [])

    def test_stale_state_fails_post(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        self.assert_fails("state_stale", home, wall_time=[STARTED + 86401])
        self.assertEqual(self.state_files(home), [])

    def test_pre_sweeps_only_old_matching_files(self) -> None:
        home = self.make_home()
        directory = self.state_directory(home)
        directory.mkdir(mode=0o700)
        old = directory / ("run-" + "a" * 32 + ".json")
        recent = directory / ("run-" + "b" * 32 + ".json")
        unrelated = directory / "notes.json"
        for path, modified in (
            (old, STARTED - 86401),
            (recent, STARTED - 86399),
            (unrelated, STARTED - 10**6),
        ):
            path.write_text("{}", encoding="utf-8")
            os.utime(path, (modified, modified))
        self.run_pre(home)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(unrelated.exists())

    def test_reboot_between_phases_fails(self) -> None:
        home = self.make_home()
        self.run_pre(home)
        # Counters are higher than the saved ones, so only the boot time reveals the reboot.
        self.assert_fails("rebooted", home, boot_text=[FIXTURES["boottime_b"]])
        self.assertEqual(self.state_files(home), [])

    def test_clock_step_at_any_moment_never_widens_the_allowance(self) -> None:
        """40 MiB in a 20-second run is over its 10 MiB, wherever the clock jumps 300 seconds."""

        base = FIXTURES["vm_stat_16k_base"]
        moved = base.replace(" 1000000.", " %d." % (1_000_000 + 40 * MIB // 16384))

        class Host:
            """Step the wall clock, and with it the boot time, right after one chosen reading."""

            def __init__(self, step_after: int | None) -> None:
                self.now = STARTED
                self.offset = 0
                self.reads = 0
                self.step_after = step_after

            def reading(self, value: object) -> object:
                self.reads += 1
                if self.reads == self.step_after:
                    self.offset = 300
                return value

            def run(self, phase: str, home: str, vm_stat: str) -> tuple:
                ticks = [TICKS, TICKS_IDLE]
                boot = "{ sec = %d, usec = 250000 }\n"
                readers = sampler.Readers(
                    vm_stat_text=lambda _: self.reading(vm_stat),
                    boot_text=lambda _: self.reading(boot % (1_700_000_000 + self.offset)),
                    pressure_text=lambda _: self.reading("1\n"),
                    swap_usage_text=lambda _: self.reading(""),
                    thermal_state=lambda: self.reading(0),
                    cpu_ticks=lambda: self.reading(ticks.pop(0)),
                    listing_body=lambda *_: self.reading(
                        FIXTURES["listing_v1_requested"].encode()
                    ),
                    wall_time=lambda: self.reading(self.now + self.offset),
                    monotonic=lambda: 0.0,
                    sleep=lambda _: self.reading(None),
                )
                output = io.BytesIO()
                status = sampler.main(
                    [],
                    stdin=io.BytesIO(request_bytes(phase)),
                    stdout=output,
                    readers=readers,
                    home=home,
                )
                return status, output.getvalue()

        def run(step_after: int | None) -> tuple:
            home, host = self.make_home(), Host(step_after)
            status, output = host.run("pre", home, base)
            self.assertEqual((status, json.loads(output)["sample"]["categories"]), (0, []))
            host.now += 20
            return host, host.run("post", home, moved)

        host, (status, output) = run(None)
        self.assertEqual((status, json.loads(output)["sample"]["categories"]), (0, ["swap"]))
        for step_after in range(1, host.reads + 1):
            with self.subTest(step_after=step_after):
                stepped, (status, output) = run(step_after)
                self.assertEqual(stepped.offset, 300)
                if status == 0:
                    self.assertEqual(json.loads(output)["sample"]["categories"], ["swap"])
                else:
                    self.assertEqual((status, output), (1, b""))

    def test_nonpositive_or_excessive_elapsed_fails(self) -> None:
        for offset, reason in ((0, "clock_invalid"), (-5, "clock_invalid"), (1e6, "state_stale")):
            with self.subTest(offset=offset):
                home = self.make_home()
                self.run_pre(home)
                self.assert_fails(reason, home, wall_time=[STARTED + offset])


class ProtocolTests(SamplerCase):
    @POSIX_SAMPLER_ONLY
    def test_reading_order_and_exact_window_in_both_phases(self) -> None:
        home = self.make_home()
        start = ["thermal_state", "cpu_ticks", "pressure_text", "sleep"]
        end = ["cpu_ticks", "pressure_text", "thermal_state", "listing_body"]
        expected = {
            # The first clock reading only ages old state files; the second one is saved.
            "pre": ["wall_time", "vm_stat_text", *start]
            + ["boot_text", "vm_stat_text", "wall_time", *end],
            "post": ["wall_time", "vm_stat_text", "boot_text", *start, *end],
        }
        for phase, order in expected.items():
            with self.subTest(phase=phase):
                readers, calls, slept = fake_readers(**(post_script() if phase == "post" else {}))
                status = sampler.main(
                    [],
                    stdin=io.BytesIO(request_bytes(phase)),
                    stdout=io.BytesIO(),
                    readers=readers,
                    home=home,
                )
                self.assertEqual(status, 0)
                self.assertEqual([name for name in calls if name != "monotonic"], order)
                self.assertEqual(slept, [10])

    def test_request_rejects_extra_duplicate_or_oversized_input(self) -> None:
        valid = json.loads(request_bytes("pre"))
        cases = [
            json.dumps({**valid, "extra": 1}).encode(),
            json.dumps({**valid, "phase": "mid"}).encode(),
            json.dumps({**valid, "phase": ["pre"]}).encode(),
            json.dumps({**valid, "schema_version": "1.1"}).encode(),
            json.dumps({**valid, "source_run_id": ""}).encode(),
            json.dumps({**valid, "source_run_id": "x" * 129}).encode(),
            json.dumps({**valid, "source_run_id": 1}).encode(),
            json.dumps({**valid, "model_ids": []}).encode(),
            json.dumps({**valid, "model_ids": ["a", "a"]}).encode(),
            json.dumps({**valid, "model_ids": [1]}).encode(),
            json.dumps({**valid, "model_ids": "model-a"}).encode(),
            request_bytes("pre")[:-1] + b',"phase":"post"}',
            request_bytes("pre") + b" " * sampler.MAX_REQUEST_BYTES,
            b"",
            b"[]",
            b"{",
        ]
        for raw in cases:
            with self.subTest(raw=raw[:80]):
                self.assert_reason("request_invalid", sampler.parse_request, raw)

    @POSIX_SAMPLER_ONLY
    def test_response_echoes_binding_and_contains_no_raw_reading(self) -> None:
        home = self.make_home()
        for phase, script in (("pre", {}), ("post", post_script())):
            status, output, _ = self.run_main(request_bytes(phase), home, script)
            self.assertEqual(status, 0)
            response = json.loads(output)
            self.assertEqual(
                set(response), {"schema_version", "source_run_id", "phase", "model_ids", "sample"}
            )
            self.assertEqual(response["source_run_id"], RUN_ID)
            self.assertEqual(response["phase"], phase)
            self.assertEqual(response["model_ids"], ["model-a"])
            self.assertEqual(response["sample"], {"outcome": "within_thresholds", "categories": []})
            text = output.decode("ascii").replace(RUN_ID, "")
            for reading in ("16384", "1000000", "2000000", "1700", "4096", "109980", MODEL_A, home):
                self.assertNotIn(reading, text)

    @POSIX_SAMPLER_ONLY
    def test_any_failure_writes_nothing_and_exits_nonzero(self) -> None:
        idle = FIXTURES["vm_stat_16k_idle"]
        base = FIXTURES["vm_stat_16k_base"]
        pre = {
            "reading_invalid": {"pressure_text": ["3\n", "1\n"]},
            "reading_unavailable": {"thermal_state": [Fails("reading_unavailable")]},
            "listing_invalid": {"listing_body": [FIXTURES["listing_malformed"]]},
            "listing_unavailable": {"listing_body": [Fails("listing_unavailable")]},
            "deadline": {"monotonic": [0.0, 16.0]},
            "counter_regressed": {"vm_stat_text": [base, FIXTURES["vm_stat_16k_regressed"]]},
        }
        post = {
            "rebooted": {"boot_text": [FIXTURES["boottime_b"]]},
            "counter_regressed": {"vm_stat_text": [FIXTURES["vm_stat_16k_regressed"]]},
            "page_size_changed": {"vm_stat_text": [FIXTURES["vm_stat_4k_base"]]},
            "clock_invalid": {"wall_time": [STARTED - 1]},
            "state_stale": {"wall_time": [STARTED + 90000]},
            "runtime_not_observed": {"listing_body": [FIXTURES["listing_v1_none"]]},
            "listing_unavailable": {"listing_body": [Fails("listing_unavailable")]},
            "deadline": {"monotonic": [0.0, 16.0]},
            "reading_invalid": {"cpu_ticks": [TICKS, TICKS]},
            "reading_unavailable": {"vm_stat_text": [Fails("reading_unavailable")]},
        }
        covered = set()
        for phase, cases in (("pre", pre), ("post", post)):
            for reason, script in cases.items():
                with self.subTest(phase=phase, reason=reason):
                    home = self.make_home()
                    if phase == "post":
                        self.run_pre(home, vm_stat_text=[base, idle])
                    values = post_script(**script) if phase == "post" else script
                    result = self.run_main(request_bytes(phase), home, values)
                    self.assertEqual(result, (1, b"", reason))
                    if phase == "pre":
                        self.assertEqual(self.state_files(home), [])
                    covered.add(reason)
        home = self.make_home()
        self.assert_fails("request_invalid", home, raw=b"{}")
        self.assert_fails("model_unmapped", home, raw=request_bytes("post", ("model-z",)))
        self.assert_fails("state_unavailable", home)
        self.run_pre(home)
        self.assert_fails("state_exists", home, "pre")
        self.assert_fails("state_invalid", home, raw=request_bytes("post", ("model-b",)))
        path = Path(home) / ".config" / "litb" / "macos-sampler" / "config.json"
        path.write_text("{}", encoding="utf-8")
        self.assert_fails("config_invalid", home)
        path.unlink()
        self.assert_fails("config_unavailable", home)
        covered |= {
            "request_invalid",
            "model_unmapped",
            "state_unavailable",
            "state_exists",
            "state_invalid",
            "config_invalid",
            "config_unavailable",
            "unsupported_platform",  # test_unsupported_platform_fails_default_readers
        }
        self.assertEqual(covered, set(sampler.FAILURE_REASONS))

    @POSIX_SAMPLER_ONLY
    def test_every_reader_failure_in_either_phase_yields_no_evidence(self) -> None:
        used = {
            "vm_stat_text": "garbage",
            "boot_text": "garbage",
            "pressure_text": "garbage",
            "thermal_state": 7,
            "cpu_ticks": (0, 0, 0),
            "listing_body": "garbage",
        }
        fields = {field.name for field in dataclasses.fields(sampler.Readers)}
        self.assertEqual(
            fields - set(used), {"swap_usage_text", "wall_time", "monotonic", "sleep"}
        )
        defaults = {"vm_stat_text": 2, "pressure_text": 2, "thermal_state": 2, "cpu_ticks": 2}
        for name, garbage in used.items():
            for bad in (garbage, OSError("unavailable"), RuntimeError("unexpected")):
                for phase in ("pre", "post"):
                    count = 1 if phase == "post" and name == "vm_stat_text" else defaults.get(name, 1)
                    for position in range(count):
                        with self.subTest(name, bad=bad, phase=phase, position=position):
                            home = self.make_home()
                            script = post_script() if phase == "post" else {}
                            good = {
                                "vm_stat_text": FIXTURES["vm_stat_16k_idle"],
                                "pressure_text": "1\n",
                                "thermal_state": 0,
                                "cpu_ticks": TICKS,
                            }.get(name)
                            script[name] = [good] * position + [bad] + [good] * 2
                            if phase == "post":
                                self.run_pre(home)
                            status, output, _ = self.run_main(request_bytes(phase), home, script)
                            self.assertEqual((status, output), (1, b""))

    @POSIX_SAMPLER_ONLY
    def test_deadline_overrun_fails(self) -> None:
        home = self.make_home()
        # Not enough time left for the window, and time running out during it.
        self.assert_fails("deadline", home, "pre", monotonic=[0.0, 1.0, 1.0, 15.0])
        self.assert_fails("deadline", home, "pre", monotonic=[0.0, 1.0, 1.0, 1.0, 26.0])
        self.assertEqual(self.state_files(home), [])

    def test_unsupported_platform_fails_default_readers(self) -> None:
        for system, machine in (("linux", "arm64"), ("win32", "arm64"), ("darwin", "x86_64")):
            with (
                self.subTest(system=system, machine=machine),
                mock.patch.object(sampler.sys, "platform", system),
                mock.patch.object(sampler.platform, "machine", return_value=machine),
            ):
                self.assert_reason("unsupported_platform", sampler.default_readers)
                output = io.BytesIO()
                status = sampler.main(
                    [], stdin=io.BytesIO(request_bytes("pre")), stdout=output, home="/nonexistent"
                )
                self.assertEqual((status, output.getvalue()), (1, b""))

    def test_unknown_arguments_exit_2_without_sampling(self) -> None:
        for arguments in (
            ["pre"],
            ["--readers", "x"],
            ["--window", "10"],
            ["--self-check", "--window"],
            ["--self-check", "--self-check"],
            ["--self-check", "--config", "x"],
            ["--self-check", "--model-id", "a/b"],
            ["--help"],
        ):
            with self.subTest(arguments=arguments):
                readers, calls, slept = fake_readers()
                output = io.BytesIO()
                with mock.patch.object(sampler.sys, "stderr", io.StringIO()):
                    status = sampler.main(
                        arguments, stdout=output, readers=readers, home="/nonexistent"
                    )
                self.assertEqual((status, output.getvalue(), calls, slept), (2, b"", [], []))


@POSIX_SAMPLER_ONLY
class SelfCheckTests(SamplerCase):
    def check(self, home: str, *arguments: str, **script: object) -> tuple:
        readers, calls, slept = fake_readers(**script)
        output = io.BytesIO()
        status = sampler.main(
            ["--self-check", *arguments], stdout=output, readers=readers, home=home
        )
        return status, output.getvalue().decode("ascii"), calls, slept

    def test_self_check_writes_no_state_and_compares_occupancy(self) -> None:
        home = self.make_home()
        status, text, calls, slept = self.check(home, "--model-id", "model-a")
        self.assertEqual(status, 0, text)
        self.assertFalse(self.state_directory(home).exists())
        self.assertEqual(calls.count("listing_body"), 1)
        self.assertEqual(slept, [10])
        self.assertIn("a fixed 512 MiB occupancy limit would block; 4096.00 MiB in use", text)
        self.assertIn("swap: within (0.00 MiB in 10 s; allowed 5.00 MiB)", text)
        self.assertIn('requested: "' + MODEL_A + '"', text)
        _, text, _, _ = self.check(home, swap_usage_text=[FIXTURES["swapusage_small"]])
        self.assertIn("a fixed 512 MiB occupancy limit would pass; 12.50 MiB in use", text)

    def test_self_check_exit_codes_0_1_2(self) -> None:
        home = self.make_home()
        base, burst = FIXTURES["vm_stat_16k_base"], FIXTURES["vm_stat_16k_window_burst"]
        self.assertEqual(self.check(home)[0], 0)
        status, text, _, _ = self.check(home, vm_stat_text=[base, burst])
        self.assertEqual(status, 1)
        self.assertIn("swap: crossed (6.25 MiB in 10 s; allowed 5.00 MiB)", text)
        for states in ([1, 0], [0, 1]):
            status, text, _, _ = self.check(home, thermal_state=states)
            self.assertEqual(status, 1)
            self.assertIn("thermal: crossed (states %d and %d; 0 is nominal)" % tuple(states), text)
        crossed = {"vm_stat_text": [base, burst]}
        for script in (
            {"thermal_state": [Fails("reading_unavailable"), 0]},
            {"thermal_state": [0, 7]},
            {"listing_body": [OSError("refused")]},
            {"swap_usage_text": ["garbage"]},
            {"vm_stat_text": [base, "garbage"]},
            {"pressure_text": ["1\n", "9\n"]},
            {"boot_text": [""]},
            {"cpu_ticks": [TICKS, TICKS]},
        ):
            with self.subTest(script=script):
                status, text, _, _ = self.check(home, **{**crossed, **script})
                self.assertEqual(status, 2)
                self.assertIn("unavailable", text)
        self.assertEqual(self.check(home, "--model-id", "model-z")[0], 2)
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(self.check(empty)[0], 2)

    def test_self_check_window_bounds(self) -> None:
        home = self.make_home()
        self.assertEqual(self.check(home, "--window", "3600")[3], [3600])
        for value in ("0", "3601", "-1", "1.5", "", "ten"):
            with (
                self.subTest(value=value),
                mock.patch.object(sampler.sys, "stderr", io.StringIO()),
            ):
                status, text, calls, _ = self.check(home, "--window", value)
                self.assertEqual((status, text, calls), (2, "", []))


@POSIX_SAMPLER_ONLY
class CommandTests(SamplerCase):
    def run_python(self, source: str, timeout: float = 20.0) -> str:
        return sampler.run_command((sys.executable, "-I", "-c", source), timeout)

    def test_run_command_timeout_nonzero_and_oversize_fail(self) -> None:
        self.assertEqual(self.run_python("print('ok')"), "ok\n")
        started = time.monotonic()
        self.assert_reason(
            "reading_unavailable", self.run_python, "import time; time.sleep(60)", 0.3
        )
        self.assert_reason(
            "reading_unavailable",
            self.run_python,
            "import os, time; os.close(1); time.sleep(60)",
            0.5,
        )
        self.assertLess(time.monotonic() - started, 15)
        for source in (
            "print('partial'); raise SystemExit(3)",
            "print('x' * %d)" % (sampler.MAX_COMMAND_OUTPUT_BYTES + 1),
            "import sys; sys.stdout.buffer.write(bytes([255]))",
        ):
            with self.subTest(source=source):
                self.assert_reason("reading_unavailable", self.run_python, source)
        self.assert_reason("reading_unavailable", sampler.run_command, ("vm_stat",), 1.0)
        self.assert_reason(
            "reading_unavailable", sampler.run_command, ("/nonexistent/vm_stat",), 1.0
        )

    def test_run_command_does_not_forward_the_environment(self) -> None:
        with mock.patch.dict(os.environ, {"LITB_SYNTHETIC": "1"}):
            output = self.run_python("import os; print('LITB_SYNTHETIC' in os.environ)")
        self.assertEqual(output, "False\n")


class SystemLibraryTests(SamplerCase):
    """The two in-process readers must raise instead of returning a zero that means healthy."""

    class ObjectiveC:
        """Answer messages in order and keep each one with the signature it was sent under."""

        def __init__(self, replies: list, class_pointer: int = 1) -> None:
            self.replies = replies
            self.selectors: dict = {}
            self.messages: list = []
            self.objc_getClass = mock.Mock(return_value=class_pointer)
            self.sel_registerName = mock.Mock(side_effect=self.register)

        def register(self, name: bytes) -> int:
            return self.selectors.setdefault(name, 100 + len(self.selectors))

        def __getitem__(self, name: str) -> object:
            assert name == "objc_msgSend"
            message = mock.Mock(return_value=self.replies.pop(0))
            self.messages.append(message)
            return message

    def thermal(self, library: object) -> int:
        with mock.patch.object(ctypes, "CDLL", return_value=library):
            return sampler.read_thermal_state()

    def test_thermal_reader_never_reads_a_nil_receiver_as_nominal(self) -> None:
        self.assertEqual(self.thermal(self.ObjectiveC([3, True, 2])), 2)
        unavailable = {
            "no class": self.ObjectiveC([0, False, 0], class_pointer=0),
            "no instance": self.ObjectiveC([None, True, 0]),
            "no such method": self.ObjectiveC([3, False, 0]),
        }
        for name, library in unavailable.items():
            with self.subTest(name):
                self.assert_reason("reading_unavailable", self.thermal, library)
        self.assert_reason("reading_invalid", self.thermal, self.ObjectiveC([3, True, 9]))
        with mock.patch.object(ctypes, "CDLL", side_effect=OSError("missing")):
            self.assert_reason("reading_unavailable", sampler.read_thermal_state)

    def test_thermal_reader_sends_each_message_under_its_own_signature(self) -> None:
        library = self.ObjectiveC([3, True, 1], class_pointer=7)
        with mock.patch.object(ctypes, "CDLL", return_value=library) as load:
            self.assertEqual(sampler.read_thermal_state(), 1)
        self.assertEqual(
            [call.args for call in load.call_args_list],
            [
                ("/usr/lib/libobjc.A.dylib",),
                ("/System/Library/Frameworks/Foundation.framework/Foundation",),
            ],
        )
        pointer, names = ctypes.c_void_p, library.selectors
        library.objc_getClass.assert_called_once_with(b"NSProcessInfo")
        for function in (library.objc_getClass, library.sel_registerName):
            self.assertIs(function.restype, pointer)
            self.assertEqual(function.argtypes, [ctypes.c_char_p])
        self.assertEqual(
            [
                (message.restype, message.argtypes, message.call_args.args)
                for message in library.messages
            ],
            [
                (pointer, [pointer, pointer], (7, names[b"processInfo"])),
                (
                    ctypes.c_bool,
                    [pointer, pointer, pointer],
                    (3, names[b"respondsToSelector:"], names[b"thermalState"]),
                ),
                # NSProcessInfoThermalState is an NSInteger, which is a C long.
                (ctypes.c_long, [pointer, pointer], (3, names[b"thermalState"])),
            ],
        )

    def test_cpu_reader_requests_load_ticks_and_keeps_their_order(self) -> None:
        requests: list = []
        written = 4

        def host_statistics(host: int, flavor: int, ticks: object, count: object) -> int:
            requests.append((host, flavor, count._obj.value))
            ticks[:] = [11, 22, 33, 44]  # user, system, idle, nice
            count._obj.value = written
            return 0

        library = mock.Mock()
        library.mach_host_self.return_value = 9
        library.host_statistics.side_effect = host_statistics
        with mock.patch.object(ctypes, "CDLL", return_value=library) as load:
            self.assertEqual(sampler.read_cpu_ticks(), (11, 22, 33, 44))
            load.assert_called_once_with("/usr/lib/libSystem.B.dylib")
            self.assertEqual(requests, [(9, 3, 4)])
            written = 3
            self.assert_reason("reading_unavailable", sampler.read_cpu_ticks)

    def test_cpu_reader_rejects_a_failed_kernel_call(self) -> None:
        library = mock.Mock()
        library.host_statistics.return_value = 5
        with mock.patch.object(ctypes, "CDLL", return_value=library):
            self.assert_reason("reading_unavailable", sampler.read_cpu_ticks)
            library.host_statistics.return_value = 0
            self.assertEqual(sampler.read_cpu_ticks(), (0, 0, 0, 0))
        with mock.patch.object(ctypes, "CDLL", side_effect=OSError("missing")):
            self.assert_reason("reading_unavailable", sampler.read_cpu_ticks)


class DefaultReaderTests(SamplerCase):
    """What the real readers are wired to, checked without a macOS host."""

    def default_readers(self) -> object:
        with (
            mock.patch.object(sampler.sys, "platform", "darwin"),
            mock.patch.object(sampler.platform, "machine", return_value="arm64"),
        ):
            return sampler.default_readers()

    def test_text_readers_run_exactly_these_commands(self) -> None:
        readers = self.default_readers()
        sysctl = "/usr/sbin/sysctl"
        expected = {
            "vm_stat_text": ("/usr/bin/vm_stat",),
            "boot_text": (sysctl, "-n", "kern.boottime"),
            "pressure_text": (sysctl, "-n", "kern.memorystatus_vm_pressure_level"),
            "swap_usage_text": (sysctl, "-n", "vm.swapusage"),
        }
        for name, argv in expected.items():
            with (
                self.subTest(name),
                mock.patch.object(sampler, "run_command", return_value=name) as run,
            ):
                self.assertEqual(getattr(readers, name)(3.5), name)
                self.assertEqual(run.call_args_list, [mock.call(argv, 3.5)])

    def test_other_readers_are_the_real_functions(self) -> None:
        readers = self.default_readers()
        expected = {
            "thermal_state": sampler.read_thermal_state,
            "cpu_ticks": sampler.read_cpu_ticks,
            "listing_body": sampler.fetch_listing,
            "wall_time": time.time,
            "monotonic": time.monotonic,
            "sleep": time.sleep,
        }
        for name, function in expected.items():
            with self.subTest(name):
                self.assertIs(getattr(readers, name), function)
        commands = {"vm_stat_text", "boot_text", "pressure_text", "swap_usage_text"}
        fields = {field.name for field in dataclasses.fields(sampler.Readers)}
        self.assertEqual(fields, commands | set(expected))


class ListingHttpTests(SamplerCase):
    def test_connected_peer_must_be_loopback(self) -> None:
        config = sampler.validate_config(config_value(base_url="http://localhost:1234"))
        body = FIXTURES["listing_v1_requested"].encode()
        for peer, accepted in (("127.0.0.1", True), ("::1", True), ("192.0.2.1", False)):
            connection = mock.Mock()
            connection.sock.getpeername.return_value = (peer, 1234)
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.side_effect = [body, b""]
            with (
                self.subTest(peer=peer),
                mock.patch.object(
                    sampler.http.client, "HTTPConnection", return_value=connection
                ),
            ):
                if accepted:
                    self.assertEqual(sampler.fetch_listing(config, 5), body)
                else:
                    self.assert_reason("listing_unavailable", sampler.fetch_listing, config, 5)
                    connection.request.assert_not_called()
                connection.close.assert_called_once_with()

    def test_loopback_get_reads_fixture_and_rejects_non_200_and_redirect(self) -> None:
        requests: list = []
        replies: list = []
        body = FIXTURES["listing_v1_requested"].encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                requests.append((self.command, self.path, self.headers.get("Authorization")))
                status, headers, payload = replies.pop(0)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

            def log_message(self, *_: object) -> None:
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        config = sampler.validate_config(config_value(base_url=url))

        replies.append((200, {}, body))
        self.assertEqual(sampler.fetch_listing(config, 5), body)
        self.assertEqual(requests, [("GET", "/api/v1/models", None)])
        for reply in (
            (401, {}, body),
            (404, {}, b""),
            (302, {"Location": url + "/api/v1/models"}, b""),
            (204, {}, b""),
            (200, {}, b" " * (sampler.MAX_LISTING_BYTES + 1)),
        ):
            with self.subTest(status=reply[0]):
                replies[:] = [reply, (200, {}, body)]
                requests.clear()
                self.assert_reason("listing_unavailable", sampler.fetch_listing, config, 5)
                self.assertEqual(len(requests), 1)

    def test_closed_port_fails(self) -> None:
        import socket

        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            url = "http://127.0.0.1:%d" % reserved.getsockname()[1]
            config = sampler.validate_config(config_value(base_url=url))
            self.assert_reason("listing_unavailable", sampler.fetch_listing, config, 5)


class SourceTests(SamplerCase):
    def setUp(self) -> None:
        self.source = ADAPTER.read_text(encoding="utf-8")

    def test_source_parses_as_python_3_9(self) -> None:
        ast.parse(self.source, feature_version=(3, 9))

    def test_source_imports_only_stdlib_names(self) -> None:
        names = set()
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                names.add((node.module or "").split(".")[0])
        self.assertLessEqual(names, set(sys.stdlib_module_names))

    def test_source_reads_no_environment_beyond_home(self) -> None:
        uses = [line.strip() for line in self.source.splitlines() if "environ" in line]
        self.assertTrue(uses)
        for line in uses:
            if "os.environ" in line:
                self.assertIn('os.environ.get("HOME", "")', line)
        self.assertNotIn("getenv", self.source)

    def test_no_baseline_module_imports_the_adapter(self) -> None:
        for path in (ROOT / "src").rglob("*.py"):
            self.assertNotIn("litb_macos_sampler", path.read_text(encoding="utf-8"))

    def test_tracked_example_config_validates(self) -> None:
        value = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        config = sampler.validate_config(value)
        self.assertEqual(value["resident_models"]["method"], "lmstudio_rest_v1")
        self.assertEqual(config.thresholds, sampler.Thresholds())


LAUNCHER = """\
#!{python}
import importlib.util, io, json, sys, time
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("litb_macos_sampler", {adapter!r})
adapter = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = adapter
spec.loader.exec_module(adapter)
raw = sys.stdin.buffer.read()
with open({scenario!r}, encoding="utf-8") as handle:
    script = json.load(handle)[json.loads(raw)["phase"]]
def replay(name):
    return lambda *_: script[name].pop(0)
readers = adapter.Readers(
    vm_stat_text=replay("vm_stat_text"),
    boot_text=replay("boot_text"),
    pressure_text=replay("pressure_text"),
    swap_usage_text=replay("swap_usage_text"),
    thermal_state=replay("thermal_state"),
    cpu_ticks=lambda: tuple(script["cpu_ticks"].pop(0)),
    listing_body=lambda *_: script["listing_body"].pop(0).encode("utf-8"),
    wall_time=lambda: script["wall_time"],
    monotonic=time.monotonic,
    sleep=lambda _: None,
)
raise SystemExit(adapter.main([], stdin=io.BytesIO(raw), readers=readers))
"""


@POSIX_SAMPLER_ONLY
class BridgeEndToEndTests(SamplerCase):
    def start(
        self, model_ids: tuple = ("model-a",), pre: dict | None = None, post: dict | None = None
    ) -> None:
        """Install a launcher that runs the real adapter with replayed synthetic readings."""

        base, idle = FIXTURES["vm_stat_16k_base"], FIXTURES["vm_stat_16k_idle"]
        common = {
            "boot_text": [FIXTURES["boottime_a"]],
            "pressure_text": ["1\n", "1\n"],
            # No occupancy reading is scripted: protocol mode must not ask for one.
            "swap_usage_text": [],
            "thermal_state": [0, 0],
            "cpu_ticks": [TICKS, TICKS_IDLE],
            "listing_body": [FIXTURES["listing_v1_requested"]],
        }
        scenario = {
            "pre": {
                **common, "vm_stat_text": [base, idle], "wall_time": STARTED, **(pre or {})
            },
            "post": {
                **common, "vm_stat_text": [idle], "wall_time": STARTED + 1800, **(post or {})
            },
        }
        self.model_ids = model_ids
        self.home_path = self.make_home()
        root = Path(self.home_path).parent
        (root / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
        launcher = root / "launcher"
        launcher.write_text(
            LAUNCHER.format(
                python=sys.executable,
                adapter=os.fspath(ADAPTER),
                scenario=os.fspath(root / "scenario.json"),
            ),
            encoding="utf-8",
        )
        launcher.chmod(0o700)
        environment = mock.patch.dict(os.environ, {"HOME": self.home_path})
        environment.start()
        self.addCleanup(environment.stop)
        self.bridge = LocalMeasurementSampler(launcher)

    def sample(self, phase: str) -> dict:
        return self.bridge.sample(phase=phase, source_run_id=RUN_ID, model_ids=self.model_ids)

    def validities(self) -> list:
        evidence = build_measurement_evidence(
            source_run_id=RUN_ID,
            model_ids=self.model_ids,
            pre=self.sample("pre"),
            post=self.sample("post"),
        )
        self.evidence = evidence
        return [row["validity"] for row in evidence["models"]]

    def test_idle_occupancy_is_clean(self) -> None:
        self.start()
        self.assertEqual(self.validities(), ["clean"])

    def test_run_swapins_are_degraded_midrun(self) -> None:
        self.start(post={"vm_stat_text": [FIXTURES["vm_stat_16k_swapins_run"]]})
        self.assertEqual(self.validities(), ["degraded_midrun"])
        conditions = self.evidence["models"][0]["measurement_conditions"]
        self.assertEqual(conditions["pre"]["categories"], [])
        self.assertEqual(conditions["post"]["categories"], ["swap"])

    def test_run_swapouts_are_degraded_midrun(self) -> None:
        self.start(post={"vm_stat_text": [FIXTURES["vm_stat_16k_swapouts_run"]]})
        self.assertEqual(self.validities(), ["degraded_midrun"])

    def test_run_mixed_traffic_is_degraded_midrun(self) -> None:
        mixed = FIXTURES["vm_stat_16k_base"]
        mixed = mixed.replace(" 1000000.", " 1002100.").replace(" 2000000.", " 2002100.")
        self.start(post={"vm_stat_text": [mixed]})
        self.assertEqual(self.validities(), ["degraded_midrun"])

    def test_pre_window_traffic_is_nonquiescent(self) -> None:
        burst = FIXTURES["vm_stat_16k_window_burst"]
        self.start(
            pre={"vm_stat_text": [FIXTURES["vm_stat_16k_base"], burst]},
            post={"vm_stat_text": [burst]},
        )
        self.assertEqual(self.validities(), ["nonquiescent"])

    def test_host_that_cools_inside_the_post_window_is_degraded_midrun(self) -> None:
        self.start(post={"thermal_state": [1, 0]})
        self.assertEqual(self.validities(), ["degraded_midrun"])
        conditions = self.evidence["models"][0]["measurement_conditions"]
        self.assertEqual(conditions["post"]["categories"], ["thermal"])

    def test_post_without_pre_raises_measurement_error(self) -> None:
        self.start()
        with self.assertRaises(MeasurementError):
            self.sample("post")

    def test_reboot_raises_measurement_error(self) -> None:
        self.start(post={"boot_text": [FIXTURES["boottime_b"]]})
        self.assertEqual(self.sample("pre")["categories"], [])
        with self.assertRaises(MeasurementError):
            self.sample("post")

    def test_second_post_raises_measurement_error(self) -> None:
        self.start()
        self.assertEqual(self.validities(), ["clean"])
        with self.assertRaises(MeasurementError):
            self.sample("post")

    def test_multi_model_run_shares_one_verdict(self) -> None:
        self.start(
            model_ids=("model-a", "model-b"),
            post={"vm_stat_text": [FIXTURES["vm_stat_16k_swapins_run"]]},
        )
        self.assertEqual(self.validities(), ["degraded_midrun", "degraded_midrun"])

    @unittest.skipIf(sys.platform == "darwin", "the adapter supports this platform")
    def test_unmodified_adapter_yields_no_evidence_on_an_unsupported_host(self) -> None:
        self.start()
        installed = Path(self.home_path).parent / "measurement-sampler"
        installed.write_bytes(ADAPTER.read_bytes())
        installed.chmod(0o700)
        self.bridge = LocalMeasurementSampler(installed)
        with self.assertRaises(MeasurementError):
            self.sample("pre")


@unittest.skipUnless(sys.platform == "darwin", "reads real Darwin interfaces")
class DarwinReaderTests(SamplerCase):
    """Shape and range only. A shared runner says nothing about thresholds."""

    def test_real_vm_stat_parses(self) -> None:
        text = sampler.run_command((sampler.VM_STAT,), 5)
        self.assertGreaterEqual(sampler.parse_vm_stat(text).swapins_pages, 0)
        self.assertEqual(len(sampler.parse_compression(text)), 2)

    def test_real_boot_and_pressure_parse(self) -> None:
        def read(name: str) -> str:
            return sampler.run_command((sampler.SYSCTL, "-n", name), 5)

        self.assertLess(sampler.parse_boot_seconds(read("kern.boottime")), time.time())
        level = sampler.parse_pressure_level(read("kern.memorystatus_vm_pressure_level"))
        self.assertIn(level, sampler.MEMORY_PRESSURE_LEVELS)
        self.assertGreaterEqual(sampler.parse_swap_usage(read("vm.swapusage")), 0)

    def test_real_thermal_state_in_range(self) -> None:
        self.assertIn(sampler.read_thermal_state(), sampler.THERMAL_STATES)

    def test_real_cpu_ticks_advance(self) -> None:
        before = sampler.read_cpu_ticks()
        time.sleep(1.5)
        permille = sampler.cpu_busy_permille(before, sampler.read_cpu_ticks())
        self.assertTrue(0 <= permille <= 1000)


@unittest.skipUnless(
    sys.platform == "darwin" and platform.machine() == "arm64",
    "runs the installed sampler on Apple-silicon macOS",
)
class DarwinInstalledSamplerTests(SamplerCase):
    """Hosted runners are shared virtual machines with no runtime and no configuration.

    So any category may be within or crossed there, and only the missing configuration may be
    unavailable. That makes exit status 2 the one legitimate self-check result.
    """

    def test_every_default_reader_returns_a_usable_reading(self) -> None:
        readers = sampler.default_readers()
        self.assertGreater(sampler.parse_vm_stat(readers.vm_stat_text(5)).page_size, 0)
        self.assertGreater(sampler.parse_boot_seconds(readers.boot_text(5)), 0)
        level = sampler.parse_pressure_level(readers.pressure_text(5))
        self.assertIn(level, sampler.MEMORY_PRESSURE_LEVELS)
        self.assertGreaterEqual(sampler.parse_swap_usage(readers.swap_usage_text(5)), 0)
        self.assertIn(readers.thermal_state(), sampler.THERMAL_STATES)
        ticks = readers.cpu_ticks()
        self.assertEqual(len(ticks), 4)
        self.assertGreater(sum(ticks), 0)
        self.assertGreater(readers.wall_time(), 0)
        before = readers.monotonic()
        self.assertIsNone(readers.sleep(0.01))
        self.assertGreater(readers.monotonic(), before)
        # Nothing may be listening on a chosen port, so the test brings its own listing.
        body = FIXTURES["listing_v1_requested"].encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_: object) -> None:
                pass

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"
            config = sampler.validate_config(config_value(base_url=url))
            self.assertEqual(readers.listing_body(config, 5), body)
            thread.join(5)

    def test_installed_file_self_check_runs_through_its_shebang(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            installed = Path(temporary) / "measurement-sampler"
            installed.write_bytes(ADAPTER.read_bytes())
            installed.chmod(0o700)
            home = Path(temporary) / "home"
            home.mkdir(mode=0o700)
            completed = subprocess.run(
                [os.fspath(installed), "--self-check", "--window", "1"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                env={**os.environ, "HOME": os.fspath(home)},
                timeout=60,
                check=False,
            )
            self.assertFalse((home / ".config").exists())
        text = completed.stdout.decode("ascii")
        self.assertEqual(completed.returncode, 2, text)
        lines = text.splitlines()
        self.assertEqual(lines[0], "litb macOS measurement sampler 1.0 self-check")
        self.assertEqual(
            [line for line in lines if ": unavailable (" in line],
            ["configuration: unavailable (config_unavailable)"],
        )
        for category in ("memory_pressure", "thermal", "sustained_load", "swap"):
            pattern = re.compile(category + r": (within|crossed) \(.+\)")
            self.assertEqual(len([line for line in lines if pattern.fullmatch(line)]), 1, text)
        self.assertNotIn("resident_models", text)
        self.assertEqual(
            lines[-1], "verdict: unavailable; protocol mode would produce no evidence"
        )


if __name__ == "__main__":
    unittest.main()
