from __future__ import annotations

from collections.abc import Iterable, Mapping
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SITE_DATA = PROJECT_ROOT / "site" / "data"
BUILDER = PROJECT_ROOT / "scripts" / "build_leaderboard.py"
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "tests"))

from local_inference_test_bench import task_matrix as task_matrix_module  # noqa: E402
from local_inference_test_bench.submissions import (  # noqa: E402
    FACET_GRADUATION_POLICY,
    SubmissionError,
    build_leaderboard,
    validate_submission,
)
from local_inference_test_bench.suites import (  # noqa: E402
    CAPABILITIES,
    MODALITIES,
    PUBLIC_SUITE_REGISTRY,
    SuiteCase,
)
from local_inference_test_bench.task_matrix import (  # noqa: E402
    CONTEXT_WINDOW_BUCKETS,
    HARDWARE_CATEGORIES,
    MODALITY_ORDER,
    MODEL_FAMILY_REGISTRY,
    QUANTIZATION_BUCKETS,
    RUNTIME_ENGINE_BUCKETS,
    TASK_MATRIX_FILENAME,
    TASK_MATRIX_VERSION,
    TASK_ORDER,
    TASK_OUTCOMES,
    build_task_matrix,
    context_window_bucket,
    hardware_categories,
    model_family,
    quantization_bucket,
    render_task_matrix_bytes,
    runtime_engine_bucket,
    validate_task_matrix,
    write_task_matrix,
)
from test_submissions import (  # noqa: E402
    legacy_submission_fixture,
    measurement_evidence,
    prepare_submission,
    public_environment,
    rehash_submission,
    valid_report,
)


SYNTHETIC_TWO = (
    SuiteCase("synthetic-json", "structured_output"),
    SuiteCase("synthetic-code", "coding"),
)
SYNTHETIC_MIXED = (
    SuiteCase("synthetic-text", "structured_output", "text"),
    SuiteCase("synthetic-image", "coding", "vision"),
)


def synthetic_submission(
    *,
    name: str = "Synthetic Model",
    source: str = "synthetic/model",
    precision: str = "GGUF Q4_K_M",
    backend: str = "llama.cpp 1.0",
    context: int | None = 4096,
    validity: str = "clean",
    suite: tuple[str, str] = ("standard", "1.0"),
    outcomes: Iterable[str] | None = None,
    latency_ms: float = 10.0,
) -> dict:
    """Build one synthetic accepted record; nothing here describes a real run."""

    report = valid_report(display_name=name, source=source, latency_ms=latency_ms)
    report["models"][0]["provenance"]["precision"] = precision
    environment = public_environment(cpu_model="Synthetic CPU")
    environment["runtime"]["name"] = "Synthetic Runtime"
    environment["runtime"]["backend"] = backend
    environment["runtime_configuration"] = {
        "context_window_tokens": context,
        "concurrent_requests": 1,
        "speculative_decoding": "disabled",
        "offload_mode": "maximum",
    }
    submission = prepare_submission(
        report,
        environment,
        evidence=measurement_evidence(report, validity=validity),
    )
    cases = PUBLIC_SUITE_REGISTRY[suite]
    selected = list(outcomes) if outcomes is not None else ["pass"] * len(cases)
    submission["profile"], submission["suite_version"] = suite
    submission["cases"] = [
        {
            "case_id": case.case_id,
            "capability": case.capability,
            "modality": case.modality,
            "outcome": outcome,
            "route": "not_applicable" if outcome == "not_applicable" else "direct_response",
            "termination": "not_applicable" if outcome == "not_applicable" else "completed",
        }
        for case, outcome in zip(cases, selected, strict=True)
    ]
    scored = sum(outcome != "not_applicable" for outcome in selected)
    submission["metrics"] = {
        "case_count": len(cases),
        "scored_case_count": scored,
        "semantic_pass_count": sum(item in {"pass", "semantic_only"} for item in selected),
        "exact_format_pass_count": sum(item in {"pass", "format_only"} for item in selected),
        "usage_coverage_cases": scored,
        "latency_ms_mean": latency_ms,
        "completion_tokens_per_second": None,
    }
    rehash_submission(submission)
    validate_submission(submission)
    return submission


def write_records(directory: Path, submissions: Iterable[Mapping]) -> None:
    for submission in submissions:
        (directory / f"{submission['submission_id']}.json").write_bytes(
            json.dumps(submission).encode("utf-8")
        )


def build(submissions: Iterable[Mapping]) -> tuple[dict, dict | None]:
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        write_records(directory, submissions)
        leaderboard = build_leaderboard(directory)
        return leaderboard, build_task_matrix(leaderboard, directory)


def facet(matrix: Mapping, dimension: str, value: str) -> dict:
    return next(
        item
        for item in matrix["facets"]
        if (item["dimension"], item["value"]) == (dimension, value)
    )


class DimensionBucketTests(unittest.TestCase):
    def test_context_window_bucket_boundaries_are_inclusive(self) -> None:
        expected = {
            1: "at_most_8k",
            8_192: "at_most_8k",
            8_193: "over_8k_to_32k",
            32_768: "over_8k_to_32k",
            32_769: "over_32k_to_128k",
            131_072: "over_32k_to_128k",
            131_073: "over_128k_to_256k",
            262_144: "over_128k_to_256k",
            262_145: "over_256k",
        }
        for tokens, bucket in expected.items():
            with self.subTest(tokens=tokens):
                self.assertEqual(
                    context_window_bucket({"context_window_tokens": tokens}), bucket
                )

    def test_context_window_bucket_never_substitutes_declared_context(self) -> None:
        self.assertEqual(context_window_bucket(None), "unknown")
        self.assertEqual(context_window_bucket({"context_window_tokens": None}), "unknown")
        submission = synthetic_submission(context=None)
        self.assertGreater(submission["model"]["declared_context_tokens"], 0)
        _leaderboard, matrix = build([submission])
        self.assertEqual(matrix["rows"][0]["dimensions"]["context_window"], "unknown")

    def test_quantization_bucket_table(self) -> None:
        expected = {
            "GGUF Q4_K_M": "4_bit",
            "GGUF Q4_0": "4_bit",
            "MLX 4-bit": "4_bit",
            "4bit": "4_bit",
            "AWQ 4 bit": "4_bit",
            "GGUF Q4_K_M, 4-bit": "4_bit",
            "Q1_0": "2_bit_or_lower",
            "MLX 2-bit": "2_bit_or_lower",
            "IQ3_XS": "3_bit",
            "Q5_K_M": "5_bit",
            "MLX 6-bit": "6_bit",
            "Q8_0": "8_bit",
            "F16": "16_bit_or_higher",
            "bf16": "16_bit_or_higher",
            "float32": "16_bit_or_higher",
            "FP8": "8_bit",
            "INT8": "8_bit",
            "AWQ INT4": "4_bit",
            "NF4": "4_bit",
        }
        for precision, bucket in expected.items():
            with self.subTest(precision=precision):
                self.assertEqual(quantization_bucket(precision), bucket)

    def test_quantization_bucket_conflict_and_unlisted_width_are_unknown(self) -> None:
        for precision in (
            "Q4_K_M 8-bit",
            "GGUF",
            "Q10",
            "BF16/FP8",
            "Q4_K_M int8",
            "4.0bpw",
            "4.5-bit",
            "7-bit",
            "Q7_K",
            "runtime-declared",
        ):
            with self.subTest(precision=precision):
                self.assertEqual(quantization_bucket(precision), "unknown")

    def test_quantization_bucket_label_naming_a_range_is_unknown(self) -> None:
        for precision in (
            "mixed-4-6-bit",
            "mixed 3_6 bit",
            "mixed_3_6bit",
            "dynamic 4-8bit",
            "4\u20138 bit",
            "4/8-bit",
            "4 to 8 bit",
            "4-to-8-bit",
            "3-4-6 bit",
            "2.5-4 bit",
            "4+8 bit",
            "Q4-8",
            # A version joined to the width reads the same as a range.
            "Qwen-3-4bit",
        ):
            with self.subTest(precision=precision):
                self.assertEqual(quantization_bucket(precision), "unknown")

    def test_quantization_bucket_ignores_neighbouring_version_and_size_digits(self) -> None:
        for precision, bucket in {
            "Qwen3 4-bit": "4_bit",
            "Qwen3-4bit": "4_bit",
            "Qwen 3 4-bit": "4_bit",
            "Qwen3.6-27B-MLX-4bit": "4_bit",
            "Llama 3.1 8B 4-bit": "4_bit",
            "Llama-3.1-8B-6bit": "6_bit",
            "MLX 0.31 2-bit": "2_bit_or_lower",
            "GGUF v3 Q4_K_M": "4_bit",
            "GPTQ-128g-4bit": "4_bit",
            "GPTQ Q4-128g": "4_bit",
            "Q4_0-4bit": "4_bit",
            "Q8_0 / 8-bit": "8_bit",
            "Q4_0_4_4": "4_bit",
        }.items():
            with self.subTest(precision=precision):
                self.assertEqual(quantization_bucket(precision), bucket)

    def test_runtime_engine_bucket_reads_backend_only(self) -> None:
        for backend, expected in (
            ("llama.cpp 2.24.0 / Apple Metal", "llama_cpp"),
            ("MLX LLM 1.11.0 / Apple Metal", "mlx"),
            ("MLX 1.11.0 / Apple Metal", "mlx"),
            ("llama_cpp via MLX", "unknown"),
            ("CUDA", "unknown"),
        ):
            with self.subTest(backend=backend):
                self.assertEqual(
                    runtime_engine_bucket(
                        {"name": "Synthetic", "version": "1", "backend": backend}
                    ),
                    expected,
                )
        self.assertEqual(
            runtime_engine_bucket({"name": "MLX", "version": "1", "backend": "generic"}),
            "unknown",
        )

    def test_hardware_categories_follow_the_site_rule(self) -> None:
        def hardware(mode: str, *kinds: str) -> dict:
            return {"execution_mode": mode, "accelerators": [{"kind": kind} for kind in kinds]}

        self.assertEqual(hardware_categories(hardware("unknown")), ["cpu_only"])
        self.assertEqual(hardware_categories(hardware("cpu_only")), ["cpu_only"])
        self.assertEqual(
            hardware_categories(hardware("hybrid", "integrated_gpu")), ["integrated_gpu"]
        )
        self.assertEqual(
            hardware_categories(
                hardware("hybrid", "neural_accelerator", "discrete_gpu", "discrete_gpu")
            ),
            ["discrete_gpu", "neural_accelerator"],
        )

    def test_model_family_requires_an_exact_registered_source(self) -> None:
        source, family = next(iter(MODEL_FAMILY_REGISTRY.items()))
        self.assertEqual(model_family({"source": source, "display_name": "x"}), family)
        for unregistered in (source.lower(), f"{source}-v2", family):
            with self.subTest(source=unregistered):
                self.assertEqual(
                    model_family({"source": unregistered, "display_name": source}),
                    "unknown",
                )

    def test_unusable_registry_family_id_fails_at_import(self) -> None:
        source = Path(task_matrix_module.__file__).read_text(encoding="utf-8")
        entry = '-it-QAT-GGUF": "gemma",'
        self.assertEqual(source.count(entry), 1)

        def load(value: str) -> None:
            edited = source.replace(entry, f'-it-QAT-GGUF": {value},')
            exec(  # noqa: S102 - this module's own source with one value changed
                compile(edited, "synthetic_task_matrix.py", "exec"),
                {
                    "__name__": "synthetic_task_matrix",
                    "__package__": task_matrix_module.__package__,
                },
            )

        load('"gemma-4"')
        for value in ('"Gemma"', '"gemma 4"', '""', '"-gemma"', repr("g" * 41), '"unknown"', "4"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(RuntimeError, "unusable family ID"),
            ):
                load(value)

    def test_bucket_functions_are_total_and_closed(self) -> None:
        generator = random.Random(7)
        printable = [chr(code) for code in range(0x20, 0x7F)]
        fragments = ["q", "iq", "4", "16", "bit", "-", " ", "f", "bf", "mlx", "llama", "cpp"]
        fragments += ["fp", "int", "_", "/", "+", "to", "\u2013", "8"]
        for _ in range(2_000):
            pool = printable if generator.random() < 0.5 else fragments
            text = "".join(generator.choices(pool, k=generator.randint(1, 80)))[:80]
            self.assertIn(quantization_bucket(text), QUANTIZATION_BUCKETS)
            self.assertIn(
                runtime_engine_bucket({"name": text, "version": text, "backend": text}),
                RUNTIME_ENGINE_BUCKETS,
            )
            self.assertIn(
                context_window_bucket(
                    {"context_window_tokens": generator.randint(1, 9_007_199_254_740_991)}
                ),
                CONTEXT_WINDOW_BUCKETS,
            )
            self.assertRegex(model_family({"source": text}), r"^[a-z0-9][a-z0-9-]{0,39}$")


class TaskMatrixBuildTests(unittest.TestCase):
    def synthetic_board(self) -> tuple[dict, dict]:
        leaderboard, matrix = build(
            [
                synthetic_submission(name="Synthetic A"),
                synthetic_submission(
                    name="Synthetic B",
                    precision="MLX 8-bit",
                    backend="MLX 1.0",
                    context=65_536,
                    outcomes=("semantic_only", "fail", "format_only", "pass", "not_applicable"),
                ),
                synthetic_submission(name="Synthetic C", validity="nonquiescent"),
                legacy_submission_fixture()[1],
            ]
        )
        assert matrix is not None
        return leaderboard, matrix

    def test_rows_follow_entry_order_and_reproduce_entry_counts(self) -> None:
        leaderboard, matrix = self.synthetic_board()
        self.assertEqual(
            [row["submission_id"] for row in matrix["rows"]],
            [entry["submission_id"] for entry in leaderboard["entries"]],
        )
        for row, entry in zip(matrix["rows"], leaderboard["entries"], strict=True):
            scored = [item for item in row["outcomes"] if item != "not_applicable"]
            self.assertEqual(row["validity"], entry["validity"])
            self.assertEqual(len(scored), entry["metrics"]["scored_case_count"])
            self.assertEqual(
                sum(item in {"pass", "semantic_only"} for item in scored),
                entry["metrics"]["semantic_pass_count"],
            )
            self.assertEqual(
                sum(item in {"pass", "format_only"} for item in scored),
                entry["metrics"]["exact_format_pass_count"],
            )

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            submission = synthetic_submission(name="Synthetic A")
            write_records(directory, [submission])
            stale = build_leaderboard(directory)
            stale["entries"][0]["metrics"]["semantic_pass_count"] -= 1
            with self.assertRaisesRegex(SubmissionError, "do not reproduce"):
                build_task_matrix(stale, directory)

    def test_legacy_record_uses_registry_tags_by_position(self) -> None:
        _path, legacy = legacy_submission_fixture()
        self.assertNotIn("capability", legacy["cases"][0])
        _leaderboard, matrix = build([legacy, synthetic_submission()])
        row = next(
            item for item in matrix["rows"] if item["submission_id"] == legacy["submission_id"]
        )
        self.assertEqual(row["validity"], "legacy_unreported")
        self.assertEqual(row["outcomes"], [case["outcome"] for case in legacy["cases"]])
        suite = matrix["suites"][row["suite"]]
        self.assertEqual(
            [case["case_id"] for case in suite["cases"]],
            [case["case_id"] for case in legacy["cases"]],
        )
        self.assertEqual(
            [case["capability"] for case in suite["cases"]],
            [case.capability for case in PUBLIC_SUITE_REGISTRY[("standard", "1.0")]],
        )

    def test_only_the_representative_record_contributes_a_row(self) -> None:
        clean = synthetic_submission(outcomes=("fail",) * 5, latency_ms=20.0)
        disturbed = synthetic_submission(validity="nonquiescent")
        leaderboard, matrix = build([clean, disturbed])
        self.assertEqual(
            leaderboard["entries"][0]["corroboration"]["accepted_record_count"], 2
        )
        self.assertEqual(
            [(row["submission_id"], row["outcomes"]) for row in matrix["rows"]],
            [(clean["submission_id"], ["fail"] * 5)],
        )

    def test_no_matrix_for_legacy_or_empty_projection(self) -> None:
        leaderboard, matrix = build([legacy_submission_fixture()[1]])
        self.assertEqual(leaderboard["schema_version"], "1.0")
        self.assertIsNone(matrix)
        self.assertIsNone(build([])[1])
        with tempfile.TemporaryDirectory() as temporary:
            self.assertIsNone(
                build_task_matrix(
                    {"schema_version": "1.1", "entry_count": 0, "entries": []}, temporary
                )
            )

    def test_matrix_contains_no_free_text(self) -> None:
        submission = synthetic_submission(
            name="Synthetic Distinctive Label",
            source="synthetic/distinctive-source",
            precision="Synthetic Q4_K_M Distinctive",
            backend="llama.cpp Distinctive Backend",
        )
        _leaderboard, matrix = build([submission])
        allowed = {
            *TASK_ORDER,
            *MODALITY_ORDER,
            *TASK_OUTCOMES,
            *CONTEXT_WINDOW_BUCKETS,
            *QUANTIZATION_BUCKETS,
            *RUNTIME_ENGINE_BUCKETS,
            *HARDWARE_CATEGORIES,
            *MODEL_FAMILY_REGISTRY.values(),
            "clean",
            "task",
            "modality",
            "context_window",
            "quantization",
            "runtime_engine",
            "hardware",
            "all-cases-text",
            "standard",
            "1.0",
            "1.1",
            submission["submission_id"],
            *(case.case_id for case in PUBLIC_SUITE_REGISTRY[("standard", "1.0")]),
        }

        def strings(value: object) -> Iterable[str]:
            if isinstance(value, str):
                yield value
            elif isinstance(value, Mapping):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)

        self.assertLessEqual(set(strings(matrix)), allowed)
        rendered = render_task_matrix_bytes(matrix).decode("ascii").casefold()
        for private in ("distinctive", "synthetic", "example"):
            with self.subTest(text=private):
                self.assertNotIn(private, rendered)

    def test_matrix_bytes_are_deterministic(self) -> None:
        first = render_task_matrix_bytes(self.synthetic_board()[1])
        second = render_task_matrix_bytes(self.synthetic_board()[1])
        self.assertEqual(first, second)
        self.assertTrue(first.isascii())
        self.assertTrue(first.endswith(b"}\n"))
        self.assertEqual(first.count(b"\n"), 1)

    def test_validator_rejects_tampered_matrices(self) -> None:
        leaderboard, matrix = self.synthetic_board()
        validate_task_matrix(matrix, leaderboard)

        def swap_rows(value: dict) -> None:
            value["rows"].reverse()

        def change_outcome(value: dict) -> None:
            value["rows"][0]["outcomes"][0] = "not_scored"

        def change_facet_count(value: dict) -> None:
            value["facets"][0]["cell_count"] += 1

        def flip_eligible(value: dict) -> None:
            value["facets"][0]["eligible"] = not value["facets"][0]["eligible"]

        def unsort_hardware(value: dict) -> None:
            value["rows"][0]["dimensions"]["hardware"] = ["other", "discrete_gpu"]

        def add_unreferenced_suite(value: dict) -> None:
            value["suites"].append(copy.deepcopy(value["suites"][0]))

        def change_threshold(value: dict) -> None:
            value["policies"]["graduation"]["minimum_entries"] = 1

        def empty_row(value: dict) -> None:
            value["rows"][0]["outcomes"] = ["not_applicable"] * 5

        def unregistered_family(value: dict) -> None:
            value["rows"][0]["model_family"] = "synthetic-family"

        def duplicate_row(value: dict) -> None:
            value["rows"][1] = copy.deepcopy(value["rows"][0])

        for edit in (
            swap_rows,
            change_outcome,
            change_facet_count,
            flip_eligible,
            unsort_hardware,
            add_unreferenced_suite,
            change_threshold,
            empty_row,
            unregistered_family,
            duplicate_row,
        ):
            with self.subTest(edit=edit.__name__):
                tampered = copy.deepcopy(matrix)
                edit(tampered)
                with self.assertRaises(SubmissionError):
                    validate_task_matrix(tampered, leaderboard)

    def test_live_corpus_matrix_holds_invariants(self) -> None:
        submissions = SITE_DATA / "submissions"
        leaderboard = build_leaderboard(submissions)
        matrix = build_task_matrix(leaderboard, submissions)
        if matrix is None:
            self.skipTest("the accepted corpus has no schema 1.1 projection")
        self.assertEqual(
            [row["submission_id"] for row in matrix["rows"]],
            [entry["submission_id"] for entry in leaderboard["entries"]],
        )
        for item in matrix["facets"]:
            with self.subTest(dimension=item["dimension"], value=item["value"]):
                self.assertLessEqual(item["clean_family_count"], item["clean_entry_count"])
                self.assertLessEqual(item["clean_entry_count"], item["cell_count"])
                self.assertLessEqual(item["cell_count"], leaderboard["entry_count"])
        if not any(
            case.modality == "vision"
            for suite in PUBLIC_SUITE_REGISTRY.values()
            for case in suite
        ):
            self.assertEqual(facet(matrix, "modality", "vision")["cell_count"], 0)


class TaskMatrixBundleTests(unittest.TestCase):
    def run_builder(self, *arguments: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(BUILDER), *(str(argument) for argument in arguments)],
            cwd=PROJECT_ROOT,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    @staticmethod
    def site_data_digests() -> dict[str, str]:
        return {
            path.relative_to(SITE_DATA).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in sorted(SITE_DATA.rglob("*"))
            if path.is_file()
        }

    def test_bundle_writes_the_matrix_and_leaves_site_data_untouched(self) -> None:
        before = self.site_data_digests()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            write_records(submissions, [synthetic_submission(), legacy_submission_fixture()[1]])
            bundle = root / "bundle"
            completed = self.run_builder(
                "--submissions-dir", submissions, "--bundle-output-dir", bundle
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(
                completed.stdout,
                "leaderboard bundle built: 2 entries across 1 shard\n"
                "task matrix built: 2 rows\n",
            )
            matrix = json.loads((bundle / TASK_MATRIX_FILENAME).read_bytes())
            validate_task_matrix(matrix, build_leaderboard(submissions))
        self.assertEqual(self.site_data_digests(), before)

    def test_projection_without_schema_1_1_entries_still_builds_a_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            write_records(submissions, [legacy_submission_fixture()[1]])
            bundle = root / "bundle"
            completed = self.run_builder(
                "--submissions-dir", submissions, "--bundle-output-dir", bundle
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("task matrix omitted: ", completed.stdout)
            self.assertTrue((bundle / "leaderboard.json").is_file())
            self.assertFalse((bundle / TASK_MATRIX_FILENAME).exists())

    @staticmethod
    def load_builder_module():
        specification = importlib.util.spec_from_file_location("synthetic_builder", BUILDER)
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        return module

    def test_oversized_matrix_is_omitted_with_a_notice(self) -> None:
        builder = self.load_builder_module()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            write_records(submissions, [synthetic_submission()])
            matrix = build_task_matrix(build_leaderboard(submissions), submissions)
            size = len(render_task_matrix_bytes(matrix))
            output = io.StringIO()
            arguments = [
                "build_leaderboard.py",
                "--submissions-dir",
                str(submissions),
                "--bundle-output-dir",
                str(root / "bundle"),
            ]
            with (
                mock.patch.object(task_matrix_module, "_MAX_TASK_MATRIX_BYTES", size - 1),
                mock.patch.object(sys, "argv", arguments),
                contextlib.redirect_stdout(output),
            ):
                (root / "alone").mkdir()
                self.assertIsNone(write_task_matrix(matrix, root / "alone"))
                self.assertEqual(list((root / "alone").iterdir()), [])
                self.assertEqual(builder.main(), 0)
            self.assertIn("task matrix omitted: ", output.getvalue())
            self.assertFalse((root / "bundle" / TASK_MATRIX_FILENAME).exists())
            self.assertTrue((root / "bundle" / "leaderboard.json").is_file())
            with mock.patch.object(task_matrix_module, "_MAX_TASK_MATRIX_BYTES", size):
                self.assertIsNotNone(write_task_matrix(matrix, root / "alone"))

    def test_matrix_error_fails_the_build_without_a_partial_bundle(self) -> None:
        builder = self.load_builder_module()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            write_records(submissions, [synthetic_submission()])
            errors = io.StringIO()
            arguments = [
                "build_leaderboard.py",
                "--submissions-dir",
                str(submissions),
                "--bundle-output-dir",
                str(root / "bundle"),
            ]
            with (
                mock.patch.object(
                    builder, "build_task_matrix", side_effect=SubmissionError("synthetic")
                ),
                mock.patch.object(sys, "argv", arguments),
                contextlib.redirect_stderr(errors),
            ):
                self.assertEqual(builder.main(), 1)
            self.assertIn("leaderboard error: synthetic", errors.getvalue())
            self.assertFalse((root / "bundle").exists())

    def test_default_and_check_modes_write_no_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            write_records(submissions, [synthetic_submission()])
            output = root / "leaderboard.json"
            for extra in ((), ("--check",)):
                completed = self.run_builder(
                    "--submissions-dir", submissions, "--output", output, *extra
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertNotIn("task matrix", completed.stdout)
            self.assertEqual(
                {path.name for path in root.iterdir()}, {"submissions", "leaderboard.json"}
            )


class AdditiveSuiteTests(unittest.TestCase):
    def standard_records(self) -> list[dict]:
        return [
            synthetic_submission(name="Synthetic A"),
            synthetic_submission(name="Synthetic B", outcomes=("pass", "fail") + ("pass",) * 3),
        ]

    @staticmethod
    def standard_rows(matrix: Mapping) -> list[dict]:
        rows = []
        for row in matrix["rows"]:
            if matrix["suites"][row["suite"]]["profile"] == "standard":
                rows.append({key: value for key, value in row.items() if key != "suite"})
        return sorted(rows, key=lambda row: row["submission_id"])

    def test_second_suite_rows_do_not_change_standard_rows(self) -> None:
        standard = self.standard_records()
        before = build(standard)[1]
        # The profile sorts ahead of ``standard`` so that the suite index moves.
        for key in (("synthetic-two", "9.0"), ("a-synthetic-two", "9.0")):
            with (
                self.subTest(profile=key[0]),
                mock.patch.dict(PUBLIC_SUITE_REGISTRY, {key: SYNTHETIC_TWO}),
            ):
                registered_only = build(standard)[1]
                self.assertEqual(
                    render_task_matrix_bytes(registered_only),
                    render_task_matrix_bytes(before),
                )
                after = build([*standard, synthetic_submission(suite=key)])[1]
                self.assertEqual(len(after["suites"]), 2)
                self.assertEqual(len(after["rows"]), len(before["rows"]) + 1)
                self.assertEqual(self.standard_rows(after), self.standard_rows(before))

    def test_mixed_modality_suite_reaches_the_vision_facet(self) -> None:
        standard = self.standard_records()
        before = build(standard)[1]
        self.assertEqual(facet(before, "modality", "vision")["cell_count"], 0)
        key = ("synthetic-mixed", "9.1")
        with mock.patch.dict(PUBLIC_SUITE_REGISTRY, {key: SYNTHETIC_MIXED}):
            mixed = synthetic_submission(suite=key, outcomes=("pass", "fail"))
            after = build([*standard, mixed])[1]
        self.assertEqual(
            sum(row["submission_id"] == mixed["submission_id"] for row in after["rows"]), 1
        )
        self.assertEqual(facet(after, "modality", "vision")["cell_count"], 1)
        self.assertEqual(facet(after, "task", "coding")["cell_count"], 3)
        self.assertEqual(self.standard_rows(after), self.standard_rows(before))

    def test_not_applicable_row_is_absent_from_its_task_facet(self) -> None:
        submission = synthetic_submission(
            outcomes=("pass", "not_applicable", "pass", "pass", "pass")
        )
        _leaderboard, matrix = build([submission])
        coding = facet(matrix, "task", "coding")
        self.assertEqual((coding["cell_count"], coding["clean_entry_count"]), (0, 0))
        for task in TASK_ORDER:
            if task != "coding":
                self.assertEqual(facet(matrix, "task", task)["cell_count"], 1)

    def test_text_free_suite_record_has_no_row(self) -> None:
        key = ("synthetic-vision", "9.2")
        suite = (SuiteCase("synthetic-image", "coding", "vision"),)
        with mock.patch.dict(PUBLIC_SUITE_REGISTRY, {key: suite}):
            vision_only = synthetic_submission(suite=key)
            _leaderboard, matrix = build([synthetic_submission(), vision_only])
            self.assertIsNone(build([vision_only])[1])
        self.assertEqual(len(matrix["rows"]), 1)
        self.assertNotIn(
            vision_only["submission_id"], [row["submission_id"] for row in matrix["rows"]]
        )


class GraduationTests(unittest.TestCase):
    FAMILIES = {f"synthetic/family-{index}": f"synthetic-{index}" for index in range(5)}

    def build_cells(self, cells: int, families: int, **extra: object) -> dict:
        submissions = [
            synthetic_submission(
                name=f"Synthetic {index}", source=f"synthetic/family-{index % families}"
            )
            for index in range(cells)
        ]
        submissions.extend(extra.get("records", ()))
        return build(submissions)[1]

    def test_policy_constant_is_unchanged(self) -> None:
        self.assertEqual(
            FACET_GRADUATION_POLICY,
            {"version": "1.0", "minimum_entries": 25, "minimum_model_families": 5},
        )
        _leaderboard, matrix = build([synthetic_submission()])
        self.assertEqual(matrix["policies"]["graduation"], FACET_GRADUATION_POLICY)

    def test_counts_use_clean_cells_and_registered_families(self) -> None:
        with mock.patch.dict(MODEL_FAMILY_REGISTRY, self.FAMILIES):
            _leaderboard, matrix = build(
                [
                    synthetic_submission(name="Synthetic clean", source="synthetic/family-0"),
                    synthetic_submission(name="Synthetic unregistered", source="synthetic/other"),
                    synthetic_submission(
                        name="Synthetic nonquiescent",
                        source="synthetic/family-1",
                        validity="nonquiescent",
                    ),
                    synthetic_submission(
                        name="Synthetic degraded",
                        source="synthetic/family-2",
                        validity="degraded_midrun",
                    ),
                    legacy_submission_fixture()[1],
                ]
            )
        text = facet(matrix, "modality", "text")
        self.assertEqual(text["cell_count"], 5)
        self.assertEqual(text["clean_entry_count"], 2)
        self.assertEqual(text["clean_family_count"], 1)

    def test_eligibility_requires_both_thresholds(self) -> None:
        with mock.patch.dict(MODEL_FAMILY_REGISTRY, self.FAMILIES):
            repeated = synthetic_submission(
                name="Synthetic 0", source="synthetic/family-0", latency_ms=20.0
            )
            for cells, families, records, expected in (
                (25, 5, (), True),
                (24, 5, (), False),
                (25, 4, (), False),
                (24, 5, (repeated,), False),
            ):
                with self.subTest(cells=cells, families=families, repeats=len(records)):
                    text = facet(
                        self.build_cells(cells, families, records=records),
                        "modality",
                        "text",
                    )
                    self.assertEqual(text["clean_entry_count"], cells)
                    self.assertEqual(text["clean_family_count"], families)
                    self.assertIs(text["eligible"], expected)

    def test_eligibility_creates_no_file(self) -> None:
        with (
            mock.patch.dict(MODEL_FAMILY_REGISTRY, self.FAMILIES),
            tempfile.TemporaryDirectory() as temporary,
        ):
            written = []
            for name, cells in (("eligible", 25), ("ineligible", 5)):
                matrix = self.build_cells(cells, 5)
                self.assertIs(facet(matrix, "modality", "text")["eligible"], cells == 25)
                directory = Path(temporary) / name
                directory.mkdir()
                write_task_matrix(matrix, directory)
                written.append({path.name for path in directory.iterdir()})
        self.assertEqual(written, [{TASK_MATRIX_FILENAME}] * 2)


class BrowserParityTests(unittest.TestCase):
    def test_browser_mirrors_match_python(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / "js_registry_parity_runner.js"),
                str(PROJECT_ROOT / "site" / "app.js"),
            ],
            check=False,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "suites": {
                    f"{profile}@{version}": [
                        {
                            "case_id": case.case_id,
                            "capability": case.capability,
                            "modality": case.modality,
                        }
                        for case in suite
                    ]
                    for (profile, version), suite in PUBLIC_SUITE_REGISTRY.items()
                },
                "capabilities": sorted(CAPABILITIES),
                "modalities": sorted(MODALITIES),
                "task_order": list(TASK_ORDER),
                "modality_order": list(MODALITY_ORDER),
                "context_window": list(CONTEXT_WINDOW_BUCKETS),
                "quantization": list(QUANTIZATION_BUCKETS),
                "runtime_engine": list(RUNTIME_ENGINE_BUCKETS),
                "hardware": list(HARDWARE_CATEGORIES),
                "outcomes": list(TASK_OUTCOMES),
                "graduation": FACET_GRADUATION_POLICY,
                "matrix_version": TASK_MATRIX_VERSION,
                "matrix_url": f"./data/{TASK_MATRIX_FILENAME}",
            },
        )


if __name__ == "__main__":
    unittest.main()
