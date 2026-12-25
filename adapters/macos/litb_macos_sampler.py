#!/usr/bin/env python3
"""Optional reference measurement sampler for Apple-silicon macOS hosts.

Without arguments this file speaks the measurement-sampler exchange 1.0: one JSON
request on standard input, one closed categorical JSON response on standard output. With
``--self-check`` it prints local readings beside their thresholds and changes nothing.

Swap is judged by how many pages moved to or from the backing store, never by how much swap is
in use. Every category is read from the host in both phases. A reading that cannot be obtained
or understood ends the call with a nonzero status and empty standard output; there is no default.

The sampler never loads or unloads a model, sends an inference request, uses a shell, or reads a
credential. The normative rules live in specs/006-swap-activity-gate/.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import hashlib
import http.client
import ipaddress
import itertools
import json
import math
import os
import platform
import re
import select
import stat
import subprocess
import sys
import time
from typing import Any, BinaryIO, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple


ADAPTER_VERSION = "1.0"
QUIET_WINDOW_SECONDS = 10
SWAP_RUN_CAP_BYTES = 64 * 1024 * 1024
SWAP_RATE_BYTES_PER_SECOND = 512 * 1024
SWAP_FLOOR_BYTES = 4 * 1024 * 1024
CPU_BUSY_PERMILLE = 100
MEMORY_PRESSURE_LEVELS = frozenset({1, 2, 4})
MEMORY_PRESSURE_CROSS_LEVELS = frozenset({2, 4})
THERMAL_STATES = frozenset({0, 1, 2, 3})
THERMAL_CROSS_MINIMUM = 1
STATE_MAX_AGE_SECONDS = 86400
COMMAND_TIMEOUT_SECONDS = 5.0
CALL_DEADLINE_SECONDS = 25.0
MAX_REQUEST_BYTES = 256 * 1024
MAX_COMMAND_OUTPUT_BYTES = 256 * 1024
MAX_LISTING_BYTES = 4 * 1024 * 1024
MAX_CONFIG_BYTES = 64 * 1024
MAX_STATE_BYTES = 64 * 1024
MAX_SWEEP_ENTRIES = 256
MAX_MODELS = 1000
COMPARISON_OCCUPANCY_BYTES = 512 * 1024 * 1024

VM_STAT = "/usr/bin/vm_stat"
SYSCTL = "/usr/sbin/sysctl"
CATEGORY_ORDER = ("memory_pressure", "thermal", "sustained_load", "swap", "resident_models")
LISTING_METHOD = "lmstudio_rest_v1"
LISTING_PATH = "/api/v1/models"
FAILURE_REASONS = frozenset(
    {
        "request_invalid",
        "unsupported_platform",
        "config_unavailable",
        "config_invalid",
        "model_unmapped",
        "state_unavailable",
        "state_invalid",
        "state_stale",
        "state_exists",
        "rebooted",
        "counter_regressed",
        "page_size_changed",
        "clock_invalid",
        "reading_unavailable",
        "reading_invalid",
        "listing_unavailable",
        "listing_invalid",
        "runtime_not_observed",
        "deadline",
    }
)

_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_RUN_ID = re.compile(r"[\x20-\x7e]{1,128}")
_RUNTIME_IDENTIFIER = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]{0,254}[\x21-\x7e])?")
_BASE_URL = re.compile(r"http://(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})")
_VM_HEADER = re.compile(
    r"Mach Virtual Memory Statistics: \(page size of ([0-9]{1,9}) bytes\)"
)
_VM_LINE = re.compile(r"([^:]+):\s+([0-9]{1,20})\.?")
_BOOT = re.compile(r"\{ sec = ([0-9]{1,15}), usec = ([0-9]{1,6}) \}(?: .*)?")
_SWAP_USED = re.compile(r"(?:^|\s)used = ([0-9]{1,12})\.([0-9]{2})M(?:\s|$)")
_STATE_NAME = re.compile(r"run-[0-9a-f]{32}\.json")


class SamplerFailure(Exception):
    """One closed reason why a complete sample cannot be produced."""

    def __init__(self, reason: str) -> None:
        if reason not in FAILURE_REASONS:
            raise ValueError("unknown sampler failure reason")
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Request:
    source_run_id: str
    phase: str
    model_ids: Tuple[str, ...]


@dataclass(frozen=True)
class VmCounters:
    page_size: int
    swapins_pages: int
    swapouts_pages: int


@dataclass(frozen=True)
class Thresholds:
    swap_run_cap_bytes: int = SWAP_RUN_CAP_BYTES
    swap_rate_bytes_per_second: int = SWAP_RATE_BYTES_PER_SECOND
    cpu_busy_permille: int = CPU_BUSY_PERMILLE


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    model_identifiers: Dict[str, Tuple[str, ...]]
    thresholds: Thresholds


@dataclass(frozen=True)
class RunState:
    source_run_id: str
    model_ids: Tuple[str, ...]
    boot_seconds: int
    counters: VmCounters
    sampled_at: float


@dataclass(frozen=True)
class Readers:
    """Every call that touches the host. Tests pass substitutes through Python only."""

    vm_stat_text: Callable[[float], str]
    boot_text: Callable[[float], str]
    pressure_text: Callable[[float], str]
    swap_usage_text: Callable[[float], str]
    thermal_state: Callable[[], int]
    cpu_ticks: Callable[[], Tuple[int, int, int, int]]
    listing_body: Callable[[Config, float], bytes]
    wall_time: Callable[[], float]
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]


@dataclass(frozen=True)
class SelfCheckOptions:
    window: int
    model_ids: Tuple[str, ...]


# --- Parsing -------------------------------------------------------------------------------------


def _unique_object(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("non-finite JSON number")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def strict_json(raw: bytes, limit: int) -> Any:
    """Decode bounded JSON, rejecting duplicate keys and non-finite numbers."""

    if len(raw) > limit:
        raise ValueError("JSON input exceeds the size limit")
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except RecursionError as error:
        raise ValueError("JSON input is nested too deeply") from error


def _is_int(value: Any) -> bool:
    return type(value) is int


def _model_id_tuple(value: Any) -> Tuple[str, ...]:
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= MAX_MODELS
        or not all(isinstance(item, str) and _MODEL_ID.fullmatch(item) for item in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError("model IDs are invalid")
    return tuple(value)


def parse_request(raw: bytes) -> Request:
    try:
        decoded = strict_json(raw, MAX_REQUEST_BYTES)
        if not isinstance(decoded, dict) or set(decoded) != {
            "schema_version",
            "source_run_id",
            "phase",
            "model_ids",
        }:
            raise ValueError("request shape is invalid")
        run_id = decoded["source_run_id"]
        if (
            decoded["schema_version"] != "1.0"
            or decoded["phase"] not in ("pre", "post")
            or not isinstance(run_id, str)
            or not _RUN_ID.fullmatch(run_id)
        ):
            raise ValueError("request fields are invalid")
        return Request(run_id, decoded["phase"], _model_id_tuple(decoded["model_ids"]))
    except (TypeError, ValueError) as error:
        raise SamplerFailure("request_invalid") from error


def _vm_values(text: str) -> Tuple[int, Dict[str, List[int]]]:
    lines = text.splitlines()
    header = _VM_HEADER.fullmatch(lines[0].strip()) if lines else None
    if header is None:
        raise SamplerFailure("reading_invalid")
    page_size = int(header.group(1))
    if not 4096 <= page_size <= 65536 or page_size & (page_size - 1):
        raise SamplerFailure("reading_invalid")
    values: Dict[str, List[int]] = {}
    for line in lines[1:]:
        match = _VM_LINE.fullmatch(line.strip())
        if match is not None:
            values.setdefault(match.group(1), []).append(int(match.group(2)))
    return page_size, values


def _single_counter(values: Dict[str, List[int]], name: str) -> int:
    found = values.get(name, [])
    if len(found) != 1 or found[0] >= 2**64:
        raise SamplerFailure("reading_invalid")
    return found[0]


def parse_vm_stat(text: str) -> VmCounters:
    page_size, values = _vm_values(text)
    return VmCounters(
        page_size, _single_counter(values, "Swapins"), _single_counter(values, "Swapouts")
    )


def parse_compression(text: str) -> Tuple[int, int]:
    """Compression and decompression page counters, for self-check information only."""

    _, values = _vm_values(text)
    return _single_counter(values, "Compressions"), _single_counter(values, "Decompressions")


def parse_boot_seconds(text: str) -> int:
    match = _BOOT.fullmatch(text.strip())
    seconds = int(match.group(1)) if match is not None else 0
    if seconds <= 0:
        raise SamplerFailure("reading_invalid")
    return seconds


def parse_pressure_level(text: str) -> int:
    stripped = text.strip()
    if stripped not in {str(level) for level in MEMORY_PRESSURE_LEVELS}:
        raise SamplerFailure("reading_invalid")
    return int(stripped)


def parse_swap_usage(text: str) -> int:
    """Swap occupancy in bytes. Used by self-check only, never by protocol mode."""

    found = _SWAP_USED.findall(text)
    if len(found) != 1:
        raise SamplerFailure("reading_invalid")
    whole, hundredths = found[0]
    return (int(whole) * 100 + int(hundredths)) * 1024 * 1024 // 100


def _identifier(entry: Any) -> str:
    if not isinstance(entry, dict):
        raise SamplerFailure("listing_invalid")
    identifier = entry.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise SamplerFailure("listing_invalid")
    return identifier


def parse_listing(body: bytes) -> Tuple[str, ...]:
    """Return one identifier per resident instance, or fail."""

    try:
        decoded = strict_json(body, MAX_LISTING_BYTES)
    except ValueError as error:
        raise SamplerFailure("listing_invalid") from error
    entries = decoded.get("models") if isinstance(decoded, dict) else None
    if not isinstance(entries, list):
        raise SamplerFailure("listing_invalid")
    resident: List[str] = []
    for entry in entries:
        instances = entry.get("loaded_instances") if isinstance(entry, dict) else None
        if not isinstance(instances, list):
            raise SamplerFailure("listing_invalid")
        resident.extend(_identifier(instance) for instance in instances)
    return tuple(resident)


# --- Gate logic ----------------------------------------------------------------------------------


def allowed_swap_bytes(elapsed: float, thresholds: Thresholds) -> int:
    if not math.isfinite(elapsed) or elapsed <= 0:
        raise SamplerFailure("clock_invalid")
    by_rate = int(thresholds.swap_rate_bytes_per_second * elapsed)
    return min(thresholds.swap_run_cap_bytes, max(SWAP_FLOOR_BYTES, by_rate))


def swap_traffic_bytes(before: VmCounters, after: VmCounters) -> int:
    """Bytes moved in both directions between two readings of the same boot."""

    if before.page_size != after.page_size:
        raise SamplerFailure("page_size_changed")
    swapped_in = after.swapins_pages - before.swapins_pages
    swapped_out = after.swapouts_pages - before.swapouts_pages
    if swapped_in < 0 or swapped_out < 0:
        raise SamplerFailure("counter_regressed")
    return (swapped_in + swapped_out) * after.page_size


def verify_same_boot(before: int, after: int) -> None:
    """The kernel moves its boot time on reboot and whenever the wall clock is stepped."""

    if before != after:
        raise SamplerFailure("rebooted")


def cpu_busy_permille(before: Sequence[int], after: Sequence[int]) -> int:
    """Busy share between two (user, system, idle, nice) tick readings."""

    for reading in (before, after):
        if len(reading) != 4 or not all(_is_int(tick) and 0 <= tick < 2**32 for tick in reading):
            raise SamplerFailure("reading_invalid")
    user, system, idle, nice = ((new - old) % 2**32 for old, new in zip(before, after))
    total = user + system + idle + nice
    if total <= 0:
        raise SamplerFailure("reading_invalid")
    return 1000 * (user + system + nice) // total


def allowed_identifiers(config: Config, model_ids: Sequence[str]) -> FrozenSet[str]:
    allowed: List[str] = []
    for model_id in model_ids:
        identifiers = config.model_identifiers.get(model_id)
        if not identifiers:
            raise SamplerFailure("model_unmapped")
        allowed.extend(identifiers)
    return frozenset(allowed)


def resident_crossed(resident: Sequence[str], allowed: FrozenSet[str]) -> bool:
    return len(resident) > 1 or any(identifier not in allowed for identifier in resident)


def checked_thermal(state: Any) -> int:
    if not _is_int(state) or state not in THERMAL_STATES:
        raise SamplerFailure("reading_invalid")
    return state


def classify(
    *,
    swap_bytes: int,
    elapsed: float,
    pressure_levels: Sequence[int],
    thermal_states: Sequence[int],
    busy_permille: int,
    resident: Sequence[str],
    allowed: FrozenSet[str],
    thresholds: Thresholds,
) -> List[str]:
    """Name every crossed category in canonical order."""

    if not pressure_levels or any(
        level not in MEMORY_PRESSURE_LEVELS for level in pressure_levels
    ):
        raise SamplerFailure("reading_invalid")
    if not thermal_states:
        raise SamplerFailure("reading_invalid")
    crossed = {
        "memory_pressure": any(
            level in MEMORY_PRESSURE_CROSS_LEVELS for level in pressure_levels
        ),
        "thermal": max(map(checked_thermal, thermal_states)) >= THERMAL_CROSS_MINIMUM,
        "sustained_load": busy_permille > thresholds.cpu_busy_permille,
        "swap": swap_bytes > allowed_swap_bytes(elapsed, thresholds),
        "resident_models": resident_crossed(resident, allowed),
    }
    return [category for category in CATEGORY_ORDER if crossed[category]]


def sample_from(categories: Sequence[str]) -> Dict[str, Any]:
    return {
        "outcome": "threshold_crossed" if categories else "within_thresholds",
        "categories": list(categories),
    }


# --- Owner-only local files ----------------------------------------------------------------------


def sampler_root(home: str) -> str:
    if not home or not os.path.isabs(home):
        raise SamplerFailure("config_unavailable")
    return os.path.join(home, ".config", "litb", "macos-sampler")


def _require_descriptor_support() -> None:
    if (
        not hasattr(os, "getuid")
        or not getattr(os, "O_NOFOLLOW", 0)
        or not getattr(os, "O_DIRECTORY", 0)
        or os.open not in os.supports_dir_fd
    ):
        raise SamplerFailure("unsupported_platform")


def _open_directory(home: str, *, state: bool, reason: str) -> int:
    """Open the sampler directory one component at a time, refusing links and shared access."""

    _require_descriptor_support()
    sampler_root(home)
    components = [(".config", 0o022), ("litb", 0o022), ("macos-sampler", 0o077)]
    if state:
        components.append(("state", 0o077))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    descriptor = -1
    try:
        descriptor = os.open(home, flags)
        for name, forbidden in components:
            if state:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            metadata = os.fstat(descriptor)
            if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) & forbidden:
                raise SamplerFailure(reason)
    except BaseException as error:
        if descriptor >= 0:
            os.close(descriptor)
        if isinstance(error, OSError):
            raise SamplerFailure(reason) from error
        raise
    return descriptor


def _read_private_file(directory_fd: int, name: str, limit: int, reason: str) -> bytes:
    """Read one owner-only regular file with a single link, without following links."""

    flags = (
        os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        descriptor = os.open(name, flags, dir_fd=directory_fd)
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.getuid()
                or stat.S_IMODE(metadata.st_mode) & 0o077
                or metadata.st_nlink != 1
                or metadata.st_size > limit
            ):
                raise SamplerFailure(reason)
            chunks: List[bytes] = []
            remaining = limit + 1
            while remaining > 0:
                chunk = os.read(descriptor, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise SamplerFailure(reason) from error
    raw = b"".join(chunks)
    if len(raw) > limit:
        raise SamplerFailure(reason)
    return raw


def validate_base_url(text: Any) -> Tuple[str, int]:
    match = _BASE_URL.fullmatch(text) if isinstance(text, str) else None
    if match is None or int(match.group(2)) > 65535:
        raise SamplerFailure("config_invalid")
    return match.group(1).strip("[]"), int(match.group(2))


def _validate_thresholds(value: Any) -> Thresholds:
    limits = {
        "swap_run_cap_bytes": SWAP_RUN_CAP_BYTES,
        "swap_rate_bytes_per_second": SWAP_RATE_BYTES_PER_SECOND,
        "cpu_busy_permille": CPU_BUSY_PERMILLE,
    }
    if not isinstance(value, dict) or not set(value) <= set(limits):
        raise SamplerFailure("config_invalid")
    for name, chosen in value.items():
        if not _is_int(chosen) or not 0 <= chosen <= limits[name]:
            raise SamplerFailure("config_invalid")
    return Thresholds(**value)


def validate_config(value: Any) -> Config:
    if (
        not isinstance(value, dict)
        or not {"schema_version", "resident_models"} <= set(value)
        or not set(value) <= {"schema_version", "resident_models", "thresholds"}
        or value["schema_version"] != "1.0"
    ):
        raise SamplerFailure("config_invalid")
    listing = value["resident_models"]
    if (
        not isinstance(listing, dict)
        or set(listing) != {"method", "base_url", "model_identifiers"}
        or listing["method"] != LISTING_METHOD
    ):
        raise SamplerFailure("config_invalid")
    host, port = validate_base_url(listing["base_url"])
    mapping = listing["model_identifiers"]
    if not isinstance(mapping, dict) or not 1 <= len(mapping) <= MAX_MODELS:
        raise SamplerFailure("config_invalid")
    identifiers: Dict[str, Tuple[str, ...]] = {}
    for model_id, names in mapping.items():
        if (
            not _MODEL_ID.fullmatch(model_id)
            or not isinstance(names, list)
            or not 1 <= len(names) <= 16
            or not all(
                isinstance(name, str) and _RUNTIME_IDENTIFIER.fullmatch(name) for name in names
            )
            or len(set(names)) != len(names)
        ):
            raise SamplerFailure("config_invalid")
        identifiers[model_id] = tuple(names)
    thresholds = _validate_thresholds(value.get("thresholds", {}))
    return Config(host, port, identifiers, thresholds)


def load_config(home: str) -> Config:
    directory_fd = _open_directory(home, state=False, reason="config_unavailable")
    try:
        raw = _read_private_file(
            directory_fd, "config.json", MAX_CONFIG_BYTES, "config_unavailable"
        )
    finally:
        os.close(directory_fd)
    try:
        decoded = strict_json(raw, MAX_CONFIG_BYTES)
    except ValueError as error:
        raise SamplerFailure("config_invalid") from error
    return validate_config(decoded)


def open_state_directory(home: str) -> int:
    return _open_directory(home, state=True, reason="state_unavailable")


def state_name(source_run_id: str) -> str:
    digest = hashlib.sha256(source_run_id.encode("utf-8")).hexdigest()
    return "run-" + digest[:32] + ".json"


def sweep_stale_state(directory_fd: int, now: float) -> None:
    """Remove this user's abandoned state files that are older than the age limit."""

    try:
        with os.scandir(directory_fd) as entries:
            names = [entry.name for entry in itertools.islice(entries, MAX_SWEEP_ENTRIES)]
        for name in names:
            if not _STATE_NAME.fullmatch(name):
                continue
            metadata = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if (
                stat.S_ISREG(metadata.st_mode)
                and metadata.st_uid == os.getuid()
                and now - metadata.st_mtime > STATE_MAX_AGE_SECONDS
            ):
                os.unlink(name, dir_fd=directory_fd)
    except OSError as error:
        raise SamplerFailure("state_unavailable") from error


def write_state(directory_fd: int, state: RunState) -> None:
    rendered = json.dumps(
        {
            "schema_version": "1.0",
            "source_run_id": state.source_run_id,
            "model_ids": list(state.model_ids),
            "boot_seconds": state.boot_seconds,
            "page_size": state.counters.page_size,
            "swapins_pages": state.counters.swapins_pages,
            "swapouts_pages": state.counters.swapouts_pages,
            "sampled_at": state.sampled_at,
        },
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")
    if len(rendered) > MAX_STATE_BYTES:
        raise SamplerFailure("state_unavailable")
    name = state_name(state.source_run_id)
    flags = (
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        descriptor = os.open(name, flags, 0o600, dir_fd=directory_fd)
    except FileExistsError as error:
        raise SamplerFailure("state_exists") from error
    except OSError as error:
        raise SamplerFailure("state_unavailable") from error
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
        os.fsync(directory_fd)
    except OSError as error:
        try:
            os.unlink(name, dir_fd=directory_fd)
        except OSError:
            pass
        raise SamplerFailure("state_unavailable") from error


def consume_state(directory_fd: int, request: Request) -> RunState:
    """Read and remove the pre sample's counters, then validate their binding."""

    name = state_name(request.source_run_id)
    raw = _read_private_file(directory_fd, name, MAX_STATE_BYTES, "state_unavailable")
    try:
        os.unlink(name, dir_fd=directory_fd)
    except OSError as error:
        raise SamplerFailure("state_unavailable") from error
    try:
        decoded = strict_json(raw, MAX_STATE_BYTES)
        integers = ("boot_seconds", "page_size", "swapins_pages", "swapouts_pages")
        if (
            not isinstance(decoded, dict)
            or set(decoded)
            != {"schema_version", "source_run_id", "model_ids", "sampled_at", *integers}
            or decoded["schema_version"] != "1.0"
            or not all(_is_int(decoded[field]) and decoded[field] >= 0 for field in integers)
            or type(decoded["sampled_at"]) not in (int, float)
            or decoded["source_run_id"] != request.source_run_id
            or _model_id_tuple(decoded["model_ids"]) != request.model_ids
        ):
            raise ValueError("state is invalid")
        return RunState(
            request.source_run_id,
            request.model_ids,
            decoded["boot_seconds"],
            VmCounters(
                decoded["page_size"], decoded["swapins_pages"], decoded["swapouts_pages"]
            ),
            float(decoded["sampled_at"]),
        )
    except (OverflowError, TypeError, ValueError) as error:
        raise SamplerFailure("state_invalid") from error


def elapsed_seconds(sampled_at: float, now: float) -> float:
    elapsed = now - sampled_at
    if not math.isfinite(elapsed) or elapsed <= 0:
        raise SamplerFailure("clock_invalid")
    if elapsed > STATE_MAX_AGE_SECONDS:
        raise SamplerFailure("state_stale")
    return elapsed


# --- Host readers --------------------------------------------------------------------------------


def run_command(argv: Sequence[str], timeout: float) -> str:
    """Run one fixed command and return its complete bounded ASCII output."""

    if not argv or not os.path.isabs(argv[0]):
        raise SamplerFailure("reading_unavailable")
    deadline = time.monotonic() + timeout
    process = None
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LC_ALL": "C"},
            shell=False,
            close_fds=True,
        )
        if process.stdout is None:
            raise SamplerFailure("reading_unavailable")
        descriptor = process.stdout.fileno()
        captured = bytearray()
        while True:
            ready, _, _ = select.select([descriptor], [], [], max(0.0, deadline - time.monotonic()))
            if not ready:
                raise SamplerFailure("reading_unavailable")
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            captured += chunk
            if len(captured) > MAX_COMMAND_OUTPUT_BYTES:
                raise SamplerFailure("reading_unavailable")
        if process.wait(timeout=max(0.0, deadline - time.monotonic())) != 0:
            raise SamplerFailure("reading_unavailable")
        return captured.decode("ascii")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SamplerFailure("reading_unavailable") from error
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()


def _objc_message(library: Any, result_type: Any, *extra_types: Any) -> Any:
    # Indexing returns a fresh function object, so each signature stays separate.
    message = library["objc_msgSend"]
    message.restype = result_type
    message.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *extra_types]
    return message


def read_thermal_state() -> int:
    """NSProcessInfo.thermalState, refusing the zero that a message to nil would return."""

    try:
        library = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        library.objc_getClass.restype = ctypes.c_void_p
        library.objc_getClass.argtypes = [ctypes.c_char_p]
        library.sel_registerName.restype = ctypes.c_void_p
        library.sel_registerName.argtypes = [ctypes.c_char_p]
        selector = library.sel_registerName
        process_info_class = library.objc_getClass(b"NSProcessInfo")
        if not process_info_class:
            raise SamplerFailure("reading_unavailable")
        process_info = _objc_message(library, ctypes.c_void_p)(
            process_info_class, selector(b"processInfo")
        )
        thermal_selector = selector(b"thermalState")
        if not process_info or not thermal_selector:
            raise SamplerFailure("reading_unavailable")
        if not _objc_message(library, ctypes.c_bool, ctypes.c_void_p)(
            process_info, selector(b"respondsToSelector:"), thermal_selector
        ):
            raise SamplerFailure("reading_unavailable")
        return checked_thermal(
            _objc_message(library, ctypes.c_long)(process_info, thermal_selector)
        )
    except (AttributeError, OSError, ctypes.ArgumentError) as error:
        raise SamplerFailure("reading_unavailable") from error


def read_cpu_ticks() -> Tuple[int, int, int, int]:
    """host_statistics(HOST_CPU_LOAD_INFO) as (user, system, idle, nice)."""

    host_cpu_load_info = 3
    try:
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        library.mach_host_self.restype = ctypes.c_uint32
        library.mach_host_self.argtypes = []
        library.host_statistics.restype = ctypes.c_int
        library.host_statistics.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        ticks = (ctypes.c_uint32 * 4)()
        count = ctypes.c_uint32(4)
        status = library.host_statistics(
            library.mach_host_self(), host_cpu_load_info, ticks, ctypes.byref(count)
        )
    except (AttributeError, OSError, ctypes.ArgumentError) as error:
        raise SamplerFailure("reading_unavailable") from error
    if status != 0 or count.value != 4:
        raise SamplerFailure("reading_unavailable")
    return ticks[0], ticks[1], ticks[2], ticks[3]


def fetch_listing(config: Config, timeout: float) -> bytes:
    """One read-only GET to the configured loopback listing. No redirects, proxies, or auth."""

    deadline = time.monotonic() + timeout
    connection = http.client.HTTPConnection(config.host, config.port, timeout=timeout)
    try:
        connection.connect()
        peer = ipaddress.ip_address(connection.sock.getpeername()[0])
        if not peer.is_loopback:
            raise SamplerFailure("listing_unavailable")
        connection.request("GET", LISTING_PATH, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise SamplerFailure("listing_unavailable")
        body = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise SamplerFailure("listing_unavailable")
            chunk = response.read(65536)
            if not chunk:
                return bytes(body)
            body += chunk
            if len(body) > MAX_LISTING_BYTES:
                raise SamplerFailure("listing_unavailable")
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise SamplerFailure("listing_unavailable") from error
    finally:
        connection.close()


def default_readers() -> Readers:
    """Real host readers, available only where each one is known to be meaningful.

    Apple documents that thermalState reports nominal when a device has no thermal awareness, so
    hosts other than Apple silicon are refused instead of being read as cool.
    """

    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SamplerFailure("unsupported_platform")
    return Readers(
        vm_stat_text=lambda timeout: run_command((VM_STAT,), timeout),
        boot_text=lambda timeout: run_command((SYSCTL, "-n", "kern.boottime"), timeout),
        pressure_text=lambda timeout: run_command(
            (SYSCTL, "-n", "kern.memorystatus_vm_pressure_level"), timeout
        ),
        swap_usage_text=lambda timeout: run_command((SYSCTL, "-n", "vm.swapusage"), timeout),
        thermal_state=read_thermal_state,
        cpu_ticks=read_cpu_ticks,
        listing_body=fetch_listing,
        wall_time=time.time,
        monotonic=time.monotonic,
        sleep=time.sleep,
    )


class Deadline:
    """One monotonic bound for a complete protocol call."""

    def __init__(self, monotonic: Callable[[], float]) -> None:
        self._monotonic = monotonic
        self._end = monotonic() + CALL_DEADLINE_SECONDS

    def remaining(self) -> float:
        remaining = self._end - self._monotonic()
        if not remaining > 0:
            raise SamplerFailure("deadline")
        return remaining

    def timeout(self) -> float:
        return min(COMMAND_TIMEOUT_SECONDS, self.remaining())

    def require(self, seconds: float) -> None:
        if self.remaining() <= seconds:
            raise SamplerFailure("deadline")


# --- Protocol mode -------------------------------------------------------------------------------


def sample_pre(
    request: Request, config: Config, readers: Readers, home: str, deadline: Deadline
) -> List[str]:
    allowed = allowed_identifiers(config, request.model_ids)
    directory_fd = open_state_directory(home)
    try:
        sweep_stale_state(directory_fd, readers.wall_time())
        counters_start = parse_vm_stat(readers.vm_stat_text(deadline.timeout()))
        thermal_start = checked_thermal(readers.thermal_state())
        ticks_start = readers.cpu_ticks()
        pressure_start = parse_pressure_level(readers.pressure_text(deadline.timeout()))
        deadline.require(QUIET_WINDOW_SECONDS)
        readers.sleep(QUIET_WINDOW_SECONDS)
        # Boot time is read before the saved clock reading. A clock step at any later moment then
        # makes the post boot time differ and fails the run instead of stretching its allowance.
        boot_seconds = parse_boot_seconds(readers.boot_text(deadline.timeout()))
        counters_end = parse_vm_stat(readers.vm_stat_text(deadline.timeout()))
        sampled_at = readers.wall_time()
        ticks_end = readers.cpu_ticks()
        pressure_end = parse_pressure_level(readers.pressure_text(deadline.timeout()))
        thermal_end = checked_thermal(readers.thermal_state())
        resident = parse_listing(readers.listing_body(config, deadline.timeout()))
        categories = classify(
            swap_bytes=swap_traffic_bytes(counters_start, counters_end),
            elapsed=QUIET_WINDOW_SECONDS,
            pressure_levels=(pressure_start, pressure_end),
            thermal_states=(thermal_start, thermal_end),
            busy_permille=cpu_busy_permille(ticks_start, ticks_end),
            resident=resident,
            allowed=allowed,
            thresholds=config.thresholds,
        )
        deadline.remaining()
        write_state(
            directory_fd,
            RunState(
                request.source_run_id, request.model_ids, boot_seconds, counters_end, sampled_at
            ),
        )
        return categories
    finally:
        os.close(directory_fd)


def sample_post(
    request: Request, config: Config, readers: Readers, home: str, deadline: Deadline
) -> List[str]:
    allowed = allowed_identifiers(config, request.model_ids)
    directory_fd = open_state_directory(home)
    try:
        state = consume_state(directory_fd, request)
    finally:
        os.close(directory_fd)
    # The clock is read before the counters here and after them in pre, so elapsed time is
    # never overstated and the allowance can only be tighter than the true interval.
    now = readers.wall_time()
    counters = parse_vm_stat(readers.vm_stat_text(deadline.timeout()))
    verify_same_boot(
        state.boot_seconds, parse_boot_seconds(readers.boot_text(deadline.timeout()))
    )
    elapsed = elapsed_seconds(state.sampled_at, now)
    swap_bytes = swap_traffic_bytes(state.counters, counters)
    # Read before the window as well: a host can cool to nominal within ten seconds.
    thermal_start = checked_thermal(readers.thermal_state())
    ticks_start = readers.cpu_ticks()
    pressure_start = parse_pressure_level(readers.pressure_text(deadline.timeout()))
    deadline.require(QUIET_WINDOW_SECONDS)
    readers.sleep(QUIET_WINDOW_SECONDS)
    ticks_end = readers.cpu_ticks()
    pressure_end = parse_pressure_level(readers.pressure_text(deadline.timeout()))
    thermal_end = checked_thermal(readers.thermal_state())
    resident = parse_listing(readers.listing_body(config, deadline.timeout()))
    if not any(identifier in allowed for identifier in resident):
        raise SamplerFailure("runtime_not_observed")
    return classify(
        swap_bytes=swap_bytes,
        elapsed=elapsed,
        pressure_levels=(pressure_start, pressure_end),
        thermal_states=(thermal_start, thermal_end),
        busy_permille=cpu_busy_permille(ticks_start, ticks_end),
        resident=resident,
        allowed=allowed,
        thresholds=config.thresholds,
    )


def run_protocol(
    stdin: BinaryIO, stdout: BinaryIO, readers: Optional[Readers], home: Optional[str]
) -> int:
    """Emit one complete response and return 0, or emit nothing and return 1."""

    try:
        active = default_readers() if readers is None else readers
        deadline = Deadline(active.monotonic)
        root = os.environ.get("HOME", "") if home is None else home
        request = parse_request(stdin.read(MAX_REQUEST_BYTES + 1))
        config = load_config(root)
        phase = sample_pre if request.phase == "pre" else sample_post
        categories = phase(request, config, active, root, deadline)
        response = json.dumps(
            {
                "schema_version": "1.0",
                "source_run_id": request.source_run_id,
                "phase": request.phase,
                "model_ids": list(request.model_ids),
                "sample": sample_from(categories),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
        deadline.remaining()
        stdout.write(response)
        stdout.flush()
        return 0
    except BaseException:
        return 1


# --- Self-check ----------------------------------------------------------------------------------


def parse_self_check_arguments(argv: Sequence[str]) -> SelfCheckOptions:
    """Accept exactly the documented options; raise ValueError for anything else."""

    if argv.count("--self-check") != 1 or argv.count("--window") > 1:
        raise ValueError("unsupported arguments")
    window = QUIET_WINDOW_SECONDS
    model_ids: List[str] = []
    remaining = iter(argv)
    for argument in remaining:
        if argument == "--self-check":
            continue
        value = next(remaining, "")
        if argument == "--window" and re.fullmatch(r"[1-9][0-9]{0,3}", value):
            window = int(value)
        elif argument == "--model-id" and _MODEL_ID.fullmatch(value) and value not in model_ids:
            model_ids.append(value)
        else:
            raise ValueError("unsupported arguments")
    if window > 3600:
        raise ValueError("unsupported arguments")
    return SelfCheckOptions(window, tuple(model_ids))


def _mib(value: float) -> str:
    return "%.2f MiB" % (value / (1024 * 1024))


def self_check(
    options: SelfCheckOptions, readers: Optional[Readers], home: Optional[str], out: BinaryIO
) -> int:
    """Print local readings beside each threshold. Writes no state and sends one listing GET."""

    lines = ["litb macOS measurement sampler " + ADAPTER_VERSION + " self-check"]
    verdicts: List[bool] = []
    unavailable: List[str] = []

    def attempt(label: str, read: Callable[[], Any]) -> Any:
        try:
            return read()
        except SamplerFailure as failure:
            reason = failure.reason
        except Exception:
            reason = "reading_unavailable"
        unavailable.append(label)
        lines.append("%s: unavailable (%s)" % (label, reason))
        return None

    def report(label: str, crossed: bool, detail: str) -> None:
        verdicts.append(crossed)
        lines.append("%s: %s (%s)" % (label, "crossed" if crossed else "within", detail))

    def finish() -> int:
        if unavailable:
            lines.append("verdict: unavailable; protocol mode would produce no evidence")
        elif any(verdicts):
            lines.append("verdict: crossed")
        else:
            lines.append("verdict: within thresholds for this window; not evidence about a run")
        out.write(("\n".join(lines) + "\n").encode("ascii", "backslashreplace"))
        out.flush()
        return 2 if unavailable else 1 if any(verdicts) else 0

    active = attempt("platform", default_readers) if readers is None else readers
    if active is None:
        return finish()
    root = os.environ.get("HOME", "") if home is None else home
    config = attempt("configuration", lambda: load_config(root))
    thresholds = config.thresholds if config is not None else Thresholds()
    timeout = COMMAND_TIMEOUT_SECONDS

    def boundary() -> Tuple[Any, Any, Any, Any]:
        return (
            attempt("vm_stat", lambda: active.vm_stat_text(timeout)),
            attempt("thermal", lambda: checked_thermal(active.thermal_state())),
            attempt("cpu ticks", active.cpu_ticks),
            attempt("memory pressure", lambda: parse_pressure_level(active.pressure_text(timeout))),
        )

    vm_before, thermal_before, ticks_before, pressure_before = boundary()
    active.sleep(options.window)
    vm_after, thermal_after, ticks_after, pressure_after = boundary()

    if pressure_before is not None and pressure_after is not None:
        levels = (pressure_before, pressure_after)
        report(
            "memory_pressure",
            any(level in MEMORY_PRESSURE_CROSS_LEVELS for level in levels),
            "levels %d and %d; 1 is normal" % levels,
        )
    if thermal_before is not None and thermal_after is not None:
        states = (thermal_before, thermal_after)
        report(
            "thermal",
            max(states) >= THERMAL_CROSS_MINIMUM,
            "states %d and %d; 0 is nominal" % states,
        )
    if ticks_before is not None and ticks_after is not None:
        busy = attempt("sustained_load", lambda: cpu_busy_permille(ticks_before, ticks_after))
        if busy is not None:
            report(
                "sustained_load",
                busy > thresholds.cpu_busy_permille,
                "%.1f%% busy; limit %.1f%%" % (busy / 10, thresholds.cpu_busy_permille / 10),
            )
    if vm_before is not None and vm_after is not None:
        swap = attempt(
            "swap", lambda: _swap_report(vm_before, vm_after, options.window, thresholds)
        )
        if swap is not None:
            report("swap", swap[0], swap[1])
            lines.extend(swap[2])
    occupancy = attempt(
        "swap occupancy", lambda: parse_swap_usage(active.swap_usage_text(timeout))
    )
    if occupancy is not None:
        verdict = "would block" if occupancy > COMPARISON_OCCUPANCY_BYTES else "would pass"
        lines.append(
            "comparison, not applied: a fixed 512 MiB occupancy limit %s; %s in use"
            % (verdict, _mib(occupancy))
        )
    attempt("boot time", lambda: parse_boot_seconds(active.boot_text(timeout)))
    if config is not None:
        _report_residents(options, config, active, attempt, report, lines)
    return finish()


def _swap_report(
    before_text: str, after_text: str, window: int, thresholds: Thresholds
) -> Tuple[bool, str, List[str]]:
    before, after = parse_vm_stat(before_text), parse_vm_stat(after_text)
    traffic = swap_traffic_bytes(before, after)
    allowed = allowed_swap_bytes(window, thresholds)
    rate = traffic / window
    detail = "%s in %d s; allowed %s" % (_mib(traffic), window, _mib(allowed))
    lines = [
        "  swapped in %s, swapped out %s"
        % (
            _mib((after.swapins_pages - before.swapins_pages) * after.page_size),
            _mib((after.swapouts_pages - before.swapouts_pages) * after.page_size),
        ),
        "  rate %.1f KiB/s; run cap %s %s"
        % (
            rate / 1024,
            _mib(thresholds.swap_run_cap_bytes),
            "reached after %d s at this rate" % (thresholds.swap_run_cap_bytes / rate)
            if rate
            else "not approached",
        ),
    ]
    old, new = parse_compression(before_text), parse_compression(after_text)
    if new[0] < old[0] or new[1] < old[1]:
        raise SamplerFailure("counter_regressed")
    lines.append(
        "  compressed %d pages, decompressed %d pages (informational)"
        % (new[0] - old[0], new[1] - old[1])
    )
    return traffic > allowed, detail, lines


def _report_residents(
    options: SelfCheckOptions,
    config: Config,
    readers: Readers,
    attempt: Callable[[str, Callable[[], Any]], Any],
    report: Callable[[str, bool, str], None],
    lines: List[str],
) -> None:
    requested = options.model_ids or tuple(config.model_identifiers)
    allowed = attempt("model mapping", lambda: allowed_identifiers(config, requested))
    resident = attempt(
        "resident_models",
        lambda: parse_listing(readers.listing_body(config, COMMAND_TIMEOUT_SECONDS)),
    )
    if allowed is None or resident is None:
        return
    report(
        "resident_models",
        resident_crossed(resident, allowed),
        "%d resident; limit 1 configured instance" % len(resident),
    )
    configured = allowed_identifiers(config, tuple(config.model_identifiers))
    for identifier in resident:
        mark = "unmapped"
        if identifier in allowed:
            mark = "requested" if options.model_ids else "configured"
        elif identifier in configured:
            mark = "other"
        lines.append("  %s: %s" % (mark, json.dumps(identifier)))


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdin: Optional[BinaryIO] = None,
    stdout: Optional[BinaryIO] = None,
    readers: Optional[Readers] = None,
    home: Optional[str] = None,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    output = sys.stdout.buffer if stdout is None else stdout
    if not arguments:
        return run_protocol(sys.stdin.buffer if stdin is None else stdin, output, readers, home)
    try:
        options = parse_self_check_arguments(arguments)
    except ValueError:
        print(
            "usage: litb_macos_sampler.py --self-check [--window SECONDS] [--model-id ID]...",
            file=sys.stderr,
        )
        return 2
    try:
        return self_check(options, readers, home, output)
    except Exception:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
