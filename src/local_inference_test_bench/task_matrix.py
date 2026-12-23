"""Derive the bounded, free-text-free task matrix published beside the Pages leaderboard."""

from __future__ import annotations

import copy
from pathlib import Path
import re
from typing import Any, Mapping

from .submissions import (
    DEFAULT_FACET,
    FACET_GRADUATION_POLICY,
    LEADERBOARD_SCHEMA_VERSION,
    LEGACY_SUBMISSION_SCHEMA_VERSION,
    SubmissionError,
    _ACCELERATOR_KINDS,
    _HEX_DIGEST,
    _LEADERBOARD_VALIDITIES,
    _MAX_DATA_FILE_BYTES,
    _integer,
    _object,
    _write_leaderboard_bytes,
    load_json_object,
    render_leaderboard_shard_bytes,
    validate_accepted_submission,
)
from .suites import CAPABILITIES, MODALITIES, SuiteCase, resolve_public_suite


TASK_MATRIX_VERSION = "1.0"
TASK_MATRIX_FILENAME = "task-matrix.json"
DIMENSION_BUCKETS_VERSION = "1.0"
MODEL_FAMILY_REGISTRY_VERSION = "1.0"
FACET_GRADUATION_COUNTING = "1.0"
_MAX_TASK_MATRIX_BYTES = _MAX_DATA_FILE_BYTES

TASK_ORDER = (
    "structured_output",
    "coding",
    "agent_tool_use",
    "cyber_triage",
    "safety_boundary",
)
MODALITY_ORDER = ("text", "vision")
CONTEXT_WINDOW_BUCKETS = (
    "at_most_8k",
    "over_8k_to_32k",
    "over_32k_to_128k",
    "over_128k_to_256k",
    "over_256k",
    "unknown",
)
QUANTIZATION_BUCKETS = (
    "2_bit_or_lower",
    "3_bit",
    "4_bit",
    "5_bit",
    "6_bit",
    "8_bit",
    "16_bit_or_higher",
    "unknown",
)
RUNTIME_ENGINE_BUCKETS = ("llama_cpp", "mlx", "unknown")
HARDWARE_CATEGORIES = (
    "cpu_only",
    "integrated_gpu",
    "discrete_gpu",
    "neural_accelerator",
    "other",
)
TASK_OUTCOMES = ("pass", "semantic_only", "format_only", "fail", "not_applicable")

# Families are counted toward graduation only for an exact, reviewed source
# string. Parsing a family from a self-reported name would let one submitter
# mint several families. Edit this map only in a reviewed code pull request.
MODEL_FAMILY_REGISTRY: dict[str, str] = {
    "lmstudio-community/Qwen3.6-27B-MLX-4bit": "qwen",
    "lmstudio-community/Qwen3-Coder-Next-MLX-4bit": "qwen",
    "lmstudio-community/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-GGUF": "nemotron",
    "lmstudio-community/gemma-4-12B-it-QAT-GGUF": "gemma",
}
_MODEL_FAMILY_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")

_CONTEXT_WINDOW_LIMITS = (
    (8_192, "at_most_8k"),
    (32_768, "over_8k_to_32k"),
    (131_072, "over_32k_to_128k"),
    (262_144, "over_128k_to_256k"),
)
_QUANTIZATION_WIDTHS = {
    1: "2_bit_or_lower",
    2: "2_bit_or_lower",
    3: "3_bit",
    4: "4_bit",
    5: "5_bit",
    6: "6_bit",
    8: "8_bit",
    16: "16_bit_or_higher",
    32: "16_bit_or_higher",
}
_QUANTIZATION_PATTERNS = (
    re.compile(r"(?<![a-z0-9])i?q([1-8])(?![0-9])"),
    re.compile(r"(?<![a-z0-9.])([0-9]{1,2})[ -]?bits?(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])(?:bf|f|float)(16|32)(?![0-9])"),
    re.compile(r"(?<![a-z0-9])(?:mxfp|fp|nf|u?int)([0-9]{1,2})(?![0-9])"),
)
# A label such as "4-6 bit" names several widths, so no single one is nominal. A
# number that ends a word ("Qwen3-4bit") or carries a unit ("8B-4bit") is not one
# end of a range, and neither is the format digit of a label such as "Q4_0".
_RANGE_JOIN = r"(?! *[0-9])(?:[ _/+&~\u2013\u2014-]|to|and|or)+"
_QUANTIZATION_FORMAT_DIGIT = re.compile(r"(?<![a-z0-9])(i?q[1-8])_[01](?![a-z0-9])")
_QUANTIZATION_RANGES = (
    re.compile(
        r"(?<![a-z0-9.])[0-9]+(?:\.[0-9]+)?"
        + _RANGE_JOIN
        + r"[0-9]{1,2}[ -]?bits?(?![a-z0-9])"
    ),
    re.compile(
        r"(?<![a-z0-9])i?q([1-8])(?!_)" + _RANGE_JOIN + r"(?!\1)[1-8](?![a-z0-9.])"
    ),
)
_LLAMA_CPP = re.compile(r"(?<![a-z0-9])llama[ ._-]?cpp(?![a-z0-9])")
_MLX = re.compile(r"(?<![a-z0-9])mlx(?![a-z0-9])")

# Facet dimension name -> its closed values, in published order.
_FACET_DIMENSIONS = (
    ("task", TASK_ORDER),
    ("modality", MODALITY_ORDER),
    ("context_window", CONTEXT_WINDOW_BUCKETS),
    ("quantization", QUANTIZATION_BUCKETS),
    ("runtime_engine", RUNTIME_ENGINE_BUCKETS),
    ("hardware", HARDWARE_CATEGORIES),
)

if (
    set(TASK_ORDER) != CAPABILITIES
    or set(MODALITY_ORDER) != MODALITIES
    or set(HARDWARE_CATEGORIES) != _ACCELERATOR_KINDS | {"cpu_only"}
):
    raise RuntimeError("task matrix enums do not match the public registries")
# An unusable family ID would otherwise surface only in the Pages build of a later,
# valid submission from that source.
if any(
    not isinstance(family, str)
    or not _MODEL_FAMILY_ID.fullmatch(family)
    or family == "unknown"
    for family in MODEL_FAMILY_REGISTRY.values()
):
    raise RuntimeError("the model family registry contains an unusable family ID")


def context_window_bucket(runtime_configuration: Mapping[str, Any] | None) -> str:
    """Bucket the configured window. Declared model context is never substituted."""

    tokens = (
        None
        if runtime_configuration is None
        else runtime_configuration["context_window_tokens"]
    )
    if tokens is None:
        return "unknown"
    for limit, bucket in _CONTEXT_WINDOW_LIMITS:
        if tokens <= limit:
            return bucket
    return "over_256k"


def quantization_bucket(precision: str) -> str:
    """Bucket one unambiguous nominal bit width from the reported precision text."""

    folded = _QUANTIZATION_FORMAT_DIGIT.sub(r"\1", precision.lower())
    if any(pattern.search(folded) for pattern in _QUANTIZATION_RANGES):
        return "unknown"
    widths = {
        int(match) for pattern in _QUANTIZATION_PATTERNS for match in pattern.findall(folded)
    }
    if len(widths) != 1:
        return "unknown"
    return _QUANTIZATION_WIDTHS.get(widths.pop(), "unknown")


def runtime_engine_bucket(runtime: Mapping[str, Any]) -> str:
    """Bucket the reported backend. The runtime product name is never consulted."""

    backend = runtime["backend"].lower()
    llama_cpp = _LLAMA_CPP.search(backend) is not None
    mlx = _MLX.search(backend) is not None
    if llama_cpp == mlx:
        return "unknown"
    return "llama_cpp" if llama_cpp else "mlx"


def hardware_categories(hardware: Mapping[str, Any]) -> list[str]:
    """Return the same categories the site's hardware filter already uses."""

    accelerators = hardware["accelerators"]
    if not accelerators or hardware["execution_mode"] == "cpu_only":
        return ["cpu_only"]
    return sorted({accelerator["kind"] for accelerator in accelerators})


def model_family(model: Mapping[str, Any]) -> str:
    """Return the reviewed family of an exact source string, or ``unknown``."""

    return MODEL_FAMILY_REGISTRY.get(model["source"], "unknown")


def _resolved_suite(profile: str, suite_version: str) -> tuple[SuiteCase, ...]:
    try:
        return resolve_public_suite(profile, suite_version)
    except ValueError as error:
        raise SubmissionError("task matrix suite is unsupported") from error


def _matrix_suite(profile: str, suite_version: str) -> dict[str, Any]:
    return {
        "profile": profile,
        "suite_version": suite_version,
        "cases": [
            {
                "case_id": case.case_id,
                "capability": case.capability,
                "modality": case.modality,
            }
            for case in _resolved_suite(profile, suite_version)
        ],
    }


def _outcome_counts(
    outcomes: list[str],
    cases: list[Mapping[str, Any]],
) -> tuple[int, int, int, int]:
    """Count text cases the way the shipped ``all-cases-text`` projection does."""

    selected = [
        outcome
        for outcome, case in zip(outcomes, cases, strict=True)
        if case["modality"] in DEFAULT_FACET.modalities
    ]
    return (
        len(selected),
        sum(outcome != "not_applicable" for outcome in selected),
        sum(outcome in {"pass", "semantic_only"} for outcome in selected),
        sum(outcome in {"pass", "format_only"} for outcome in selected),
    )


def _matrix_row(
    entry: Mapping[str, Any],
    submission: Mapping[str, Any],
    suite_index: int,
    suite: Mapping[str, Any],
) -> dict[str, Any]:
    if (
        submission["submission_id"] != entry["submission_id"]
        or submission["profile"] != entry["profile"]
        or submission["suite_version"] != entry["suite_version"]
        or suite["profile"] != entry["profile"]
        or suite["suite_version"] != entry["suite_version"]
        or entry["facet_id"] != DEFAULT_FACET.facet_id
    ):
        raise SubmissionError("task matrix record does not match its leaderboard entry")
    outcomes = [case["outcome"] for case in submission["cases"]]
    if any(outcome not in TASK_OUTCOMES for outcome in outcomes):
        raise SubmissionError("task matrix record contains an unscored case")
    metrics = entry["metrics"]
    if _outcome_counts(outcomes, suite["cases"]) != (
        metrics["case_count"],
        metrics["scored_case_count"],
        metrics["semantic_pass_count"],
        metrics["exact_format_pass_count"],
    ):
        raise SubmissionError("task matrix outcomes do not reproduce the leaderboard counts")
    legacy = submission["schema_version"] == LEGACY_SUBMISSION_SCHEMA_VERSION
    validity = "legacy_unreported" if legacy else submission["validity"]
    if validity != entry["validity"]:
        raise SubmissionError("task matrix validity does not match its leaderboard entry")
    return {
        "submission_id": submission["submission_id"],
        "suite": suite_index,
        "validity": validity,
        "outcomes": outcomes,
        "dimensions": {
            "context_window": context_window_bucket(submission.get("runtime_configuration")),
            "quantization": quantization_bucket(submission["model"]["precision"]),
            "runtime_engine": runtime_engine_bucket(submission["runtime"]),
            "hardware": hardware_categories(submission["hardware"]),
        },
        "model_family": model_family(submission["model"]),
    }


def _facet_members(
    row: Mapping[str, Any],
    suite: Mapping[str, Any],
) -> set[tuple[str, str]]:
    members: set[tuple[str, str]] = set()
    for outcome, case in zip(row["outcomes"], suite["cases"], strict=True):
        # An inapplicable case is absent from its facets, never a zero or a fail.
        if outcome == "not_applicable":
            continue
        members.add(("task", case["capability"]))
        members.add(("modality", case["modality"]))
    dimensions = row["dimensions"]
    for name in ("context_window", "quantization", "runtime_engine"):
        members.add((name, dimensions[name]))
    members.update(("hardware", category) for category in dimensions["hardware"])
    return members


def _facet_summaries(
    rows: list[Mapping[str, Any]],
    suites: list[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Count configuration cells, never cases, for every closed facet."""

    cells: dict[tuple[str, str], int] = {}
    clean: dict[tuple[str, str], int] = {}
    families: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        for facet in _facet_members(row, suites[row["suite"]]):
            cells[facet] = cells.get(facet, 0) + 1
            if row["validity"] != "clean":
                continue
            clean[facet] = clean.get(facet, 0) + 1
            if row["model_family"] != "unknown":
                families.setdefault(facet, set()).add(row["model_family"])
    summaries: list[dict[str, Any]] = []
    for dimension, values in _FACET_DIMENSIONS:
        for value in values:
            facet = (dimension, value)
            clean_entries = clean.get(facet, 0)
            clean_families = len(families.get(facet, ()))
            summaries.append(
                {
                    "dimension": dimension,
                    "value": value,
                    "cell_count": cells.get(facet, 0),
                    "clean_entry_count": clean_entries,
                    "clean_family_count": clean_families,
                    "eligible": (
                        clean_entries >= FACET_GRADUATION_POLICY["minimum_entries"]
                        and clean_families
                        >= FACET_GRADUATION_POLICY["minimum_model_families"]
                    ),
                }
            )
    return summaries


def build_task_matrix(
    leaderboard: Mapping[str, Any],
    submissions_dir: str | Path,
) -> dict[str, Any] | None:
    """Build one row per schema 1.1 leaderboard entry, or ``None`` when there is none."""

    entries = leaderboard["entries"]
    if leaderboard["schema_version"] != LEADERBOARD_SCHEMA_VERSION or not entries:
        return None
    suite_keys = sorted({(entry["profile"], entry["suite_version"]) for entry in entries})
    suites = [_matrix_suite(*key) for key in suite_keys]
    directory = Path(submissions_dir)
    rows: list[dict[str, Any]] = []
    for entry in entries:
        submission = load_json_object(directory / f"{entry['submission_id']}.json")
        validate_accepted_submission(submission)
        suite_index = suite_keys.index((entry["profile"], entry["suite_version"]))
        rows.append(_matrix_row(entry, submission, suite_index, suites[suite_index]))
    matrix = {
        "matrix_version": TASK_MATRIX_VERSION,
        "leaderboard": {
            "schema_version": LEADERBOARD_SCHEMA_VERSION,
            "facet_id": DEFAULT_FACET.facet_id,
            "entry_count": len(rows),
        },
        "policies": {
            "dimension_buckets": DIMENSION_BUCKETS_VERSION,
            "model_families": MODEL_FAMILY_REGISTRY_VERSION,
            "graduation": copy.deepcopy(FACET_GRADUATION_POLICY),
            "graduation_counting": FACET_GRADUATION_COUNTING,
        },
        "suites": suites,
        "rows": rows,
        "facets": _facet_summaries(rows, suites),
    }
    validate_task_matrix(matrix, leaderboard)
    return matrix


def _enum(value: Any, allowed: tuple[str, ...] | set[str], path: str) -> None:
    if not isinstance(value, str) or value not in allowed:
        raise SubmissionError(f"{path} is unsupported")


def _validate_suites(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 64:
        raise SubmissionError("task_matrix.suites must contain 1 to 64 suites")
    keys: list[tuple[str, str]] = []
    for index, item in enumerate(value):
        path = f"task_matrix.suites[{index}]"
        suite = _object(item, {"profile", "suite_version", "cases"}, path)
        profile, suite_version = suite["profile"], suite["suite_version"]
        if not isinstance(profile, str) or not isinstance(suite_version, str):
            raise SubmissionError(f"{path} is unsupported")
        if suite != _matrix_suite(profile, suite_version) or len(suite["cases"]) > 64:
            raise SubmissionError(f"{path} differs from the public suite registry")
        keys.append((profile, suite_version))
    if keys != sorted(set(keys)):
        raise SubmissionError("task_matrix.suites must be unique and sorted")
    return value


def _validate_row(value: Any, suites: list[Mapping[str, Any]], path: str) -> None:
    row = _object(
        value,
        {"submission_id", "suite", "validity", "outcomes", "dimensions", "model_family"},
        path,
    )
    if not isinstance(row["submission_id"], str) or not _HEX_DIGEST.fullmatch(
        row["submission_id"]
    ):
        raise SubmissionError(f"{path}.submission_id is unsupported")
    suite = suites[_integer(row["suite"], f"{path}.suite", maximum=len(suites) - 1)]
    _enum(row["validity"], _LEADERBOARD_VALIDITIES, f"{path}.validity")
    outcomes = row["outcomes"]
    if not isinstance(outcomes, list) or len(outcomes) != len(suite["cases"]):
        raise SubmissionError(f"{path}.outcomes does not match its suite")
    for outcome in outcomes:
        _enum(outcome, TASK_OUTCOMES, f"{path}.outcomes")
    if all(outcome == "not_applicable" for outcome in outcomes):
        raise SubmissionError(f"{path} requires at least one applicable case")
    dimensions = _object(
        row["dimensions"],
        {"context_window", "quantization", "runtime_engine", "hardware"},
        f"{path}.dimensions",
    )
    _enum(dimensions["context_window"], CONTEXT_WINDOW_BUCKETS, f"{path}.context_window")
    _enum(dimensions["quantization"], QUANTIZATION_BUCKETS, f"{path}.quantization")
    _enum(dimensions["runtime_engine"], RUNTIME_ENGINE_BUCKETS, f"{path}.runtime_engine")
    hardware = dimensions["hardware"]
    if not isinstance(hardware, list) or not hardware:
        raise SubmissionError(f"{path}.hardware is unsupported")
    for category in hardware:
        _enum(category, HARDWARE_CATEGORIES, f"{path}.hardware")
    if hardware != sorted(set(hardware)) or ("cpu_only" in hardware and len(hardware) != 1):
        raise SubmissionError(f"{path}.hardware must be unique and sorted")
    family = row["model_family"]
    if (
        not isinstance(family, str)
        or not _MODEL_FAMILY_ID.fullmatch(family)
        or (family != "unknown" and family not in MODEL_FAMILY_REGISTRY.values())
    ):
        raise SubmissionError(f"{path}.model_family is not registered")


def validate_task_matrix(
    matrix: Mapping[str, Any],
    leaderboard: Mapping[str, Any] | None = None,
) -> None:
    """Enforce the published contract and every cross-field rule in its comment."""

    value = _object(
        matrix,
        {"matrix_version", "leaderboard", "policies", "suites", "rows", "facets"},
        "task_matrix",
    )
    if value["matrix_version"] != TASK_MATRIX_VERSION:
        raise SubmissionError("task_matrix.matrix_version is unsupported")
    binding = _object(
        value["leaderboard"],
        {"schema_version", "facet_id", "entry_count"},
        "task_matrix.leaderboard",
    )
    if (
        binding["schema_version"] != LEADERBOARD_SCHEMA_VERSION
        or binding["facet_id"] != DEFAULT_FACET.facet_id
    ):
        raise SubmissionError("task_matrix.leaderboard is unsupported")
    if value["policies"] != {
        "dimension_buckets": DIMENSION_BUCKETS_VERSION,
        "model_families": MODEL_FAMILY_REGISTRY_VERSION,
        "graduation": FACET_GRADUATION_POLICY,
        "graduation_counting": FACET_GRADUATION_COUNTING,
    }:
        raise SubmissionError("task_matrix.policies are unsupported")
    suites = _validate_suites(value["suites"])
    rows = value["rows"]
    entry_count = _integer(
        binding["entry_count"], "task_matrix.leaderboard.entry_count", minimum=1
    )
    if not isinstance(rows, list) or len(rows) != entry_count:
        raise SubmissionError("task_matrix.rows does not match its entry count")
    for index, row in enumerate(rows):
        _validate_row(row, suites, f"task_matrix.rows[{index}]")
    row_ids = [row["submission_id"] for row in rows]
    if len(set(row_ids)) != len(row_ids):
        raise SubmissionError("task_matrix.rows contains a duplicate record")
    if {row["suite"] for row in rows} != set(range(len(suites))):
        raise SubmissionError("task_matrix.suites contains an unreferenced suite")
    if value["facets"] != _facet_summaries(rows, suites):
        raise SubmissionError("task_matrix.facets do not match its rows")
    if leaderboard is not None and (
        leaderboard["schema_version"] != LEADERBOARD_SCHEMA_VERSION
        or row_ids != [entry["submission_id"] for entry in leaderboard["entries"]]
    ):
        raise SubmissionError("task_matrix.rows do not follow the leaderboard entries")


def render_task_matrix_bytes(matrix: Mapping[str, Any]) -> bytes:
    """Render the compact canonical representation shared with leaderboard shards."""

    return render_leaderboard_shard_bytes(matrix)


def write_task_matrix(matrix: Mapping[str, Any], output_dir: str | Path) -> Path | None:
    """Write the matrix atomically, or return ``None`` when it exceeds the file limit."""

    validate_task_matrix(matrix)
    rendered = render_task_matrix_bytes(matrix)
    if len(rendered) > _MAX_TASK_MATRIX_BYTES:
        return None
    path = Path(output_dir) / TASK_MATRIX_FILENAME
    _write_leaderboard_bytes(rendered, path)
    return path
