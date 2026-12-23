from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SITE_ROOT = PROJECT_ROOT / "site"
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "tests"))

from local_inference_test_bench import submissions as submissions_module  # noqa: E402
from local_inference_test_bench.submissions import (  # noqa: E402
    build_leaderboard,
    write_leaderboard_bundle,
)
from local_inference_test_bench.task_matrix import (  # noqa: E402
    CONTEXT_WINDOW_BUCKETS,
    MODALITY_ORDER,
    QUANTIZATION_BUCKETS,
    RUNTIME_ENGINE_BUCKETS,
    TASK_ORDER,
    build_task_matrix,
    write_task_matrix,
)
from test_submissions import legacy_submission_fixture  # noqa: E402
from test_task_matrix import synthetic_submission, write_records  # noqa: E402


class StartTagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        self.tags.append((tag, dict(attrs)))


class SiteSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (SITE_ROOT / "index.html").read_text(encoding="utf-8")
        cls.javascript = (SITE_ROOT / "app.js").read_text(encoding="utf-8")
        cls.javascript_sources = {
            path.relative_to(SITE_ROOT).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(SITE_ROOT.rglob("*.js"))
        }
        cls.css = (SITE_ROOT / "styles.css").read_text(encoding="utf-8")
        cls.parser = StartTagCollector()
        cls.parser.feed(cls.html)

    def test_page_uses_local_assets_and_a_restrictive_csp(self) -> None:
        scripts = [attrs for tag, attrs in self.parser.tags if tag == "script"]
        stylesheets = [
            attrs
            for tag, attrs in self.parser.tags
            if tag == "link" and "stylesheet" in (attrs.get("rel") or "").split()
        ]
        csp_values = [
            attrs.get("content") or ""
            for tag, attrs in self.parser.tags
            if tag == "meta" and (attrs.get("http-equiv") or "").casefold() == "content-security-policy"
        ]

        self.assertEqual([item.get("src") for item in scripts], ["./app.js"])
        self.assertEqual([item.get("href") for item in stylesheets], ["./styles.css"])
        self.assertEqual(len(csp_values), 1)
        for directive in (
            "default-src 'self'",
            "connect-src 'self'",
            "object-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "base-uri 'none'",
        ):
            self.assertIn(directive, csp_values[0])
        self.assertNotIn("'unsafe-inline'", csp_values[0])
        self.assertNotIn("'unsafe-eval'", csp_values[0])

    def test_page_has_no_embedded_active_content_or_inline_handlers(self) -> None:
        prohibited_tags = {"audio", "embed", "iframe", "object", "video"}
        for tag, attrs in self.parser.tags:
            self.assertNotIn(tag, prohibited_tags)
            self.assertFalse(any(name.casefold().startswith("on") for name in attrs))
        self.assertNotRegex(self.css, r"(?i)@import|url\s*\(")

    def test_untrusted_data_uses_text_only_dom_operations(self) -> None:
        self.assertTrue(self.javascript_sources)
        for name, source in self.javascript_sources.items():
            for prohibited in (
                r"\.innerHTML\b",
                r"\.outerHTML\b",
                r"insertAdjacentHTML\s*\(",
                r"document\.write\s*\(",
                r"\beval\s*\(",
                r"new\s+Function\b",
            ):
                with self.subTest(source=name, prohibited=prohibited):
                    self.assertNotRegex(source, prohibited)
        self.assertIn(".textContent", self.javascript)
        self.assertIn('const DATA_URL = "./data/leaderboard.json";', self.javascript)
        self.assertEqual(len(re.findall(r"\bfetch\s*\(", self.javascript)), 1)
        self.assertNotRegex(self.javascript, r"(?i)https?://|//[a-z0-9.-]+/")

    def test_browser_uses_one_bounded_fetch_path_for_legacy_and_sharded_data(self) -> None:
        self.assertIn("async function fetchBoundedJson(", self.javascript)
        helper_start = self.javascript.index("async function fetchBoundedJson(")
        helper_end = self.javascript.index("\n}\n", helper_start + 1) + 2
        helper = self.javascript[helper_start:helper_end]
        self.assertIn("fetch(", helper)
        self.assertIn('cache: "no-cache"', helper)
        self.assertIn('credentials: "omit"', helper)
        self.assertIn('headers.get("content-length")', helper)
        self.assertIn("MAX_DATA_BYTES", helper)
        self.assertIn("response.arrayBuffer()", helper)
        self.assertIn("decodeStrictUtf8(bytes)", helper)
        self.assertIn("parseStrictJson(", helper)

        self.assertIn("fetchBoundedJson(DATA_URL)", self.javascript)
        self.assertGreaterEqual(self.javascript.count("fetchBoundedJson("), 3)
        self.assertRegex(
            self.javascript,
            r"hasExactKeys\(\s*[A-Za-z_$][A-Za-z0-9_$]*,\s*\[\s*\"index_version\",\s*"
            r"\"schema_version\",\s*\"entry_count\",\s*\"shard_count\",?\s*\]",
        )
        self.assertRegex(
            self.javascript,
            r"hasExactKeys\(\s*[A-Za-z_$][A-Za-z0-9_$]*,\s*\[\s*\"index_version\",\s*"
            r"\"schema_version\",\s*\"shard_id\",\s*\"entry_count\",\s*"
            r"\"entries\",?\s*\]",
        )
        self.assertRegex(self.javascript, r"\.padStart\(6,\s*\"0\"\)")
        self.assertIn('const SHARD_URL_PREFIX = "./data/leaderboard-";', self.javascript)
        self.assertIn('const SHARD_URL_SUFFIX = ".json";', self.javascript)
        self.assertRegex(
            self.javascript,
            r"SHARD_URL_PREFIX[^;\n]{0,160}SHARD_URL_SUFFIX",
        )
        self.assertRegex(
            self.javascript,
            r"isInteger\(\s*[A-Za-z_$][A-Za-z0-9_$]*\.shard_count,\s*0\s*\)",
        )
        self.assertRegex(
            self.javascript,
            r"\.shard_count\s*>\s*[A-Za-z_$][A-Za-z0-9_$]*\.entry_count",
        )
        self.assertNotRegex(
            self.javascript,
            r"(?i)(?:payload|index|descriptor)\.(?:url|path|href)\b",
        )

    def test_browser_fetches_time_out_and_shard_checks_stay_incremental(self) -> None:
        helper_start = self.javascript.index("async function fetchBoundedJson(")
        helper_end = self.javascript.index("\n}\n", helper_start + 1) + 2
        helper = self.javascript[helper_start:helper_end]
        for expected in (
            "DATA_FETCH_TIMEOUT_MS",
            "AbortController",
            "setTimeout(",
            "controller.abort()",
            "signal: controller.signal",
            "clearTimeout(",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, helper)

        load_start = self.javascript.index("async function loadNextShard(")
        load_end = self.javascript.index("\nfunction leaderboardUnavailable(", load_start)
        load_next_shard = self.javascript[load_start:load_end]
        self.assertIn("validateAndTrackShardRanking(", load_next_shard)
        self.assertNotIn("const combined", load_next_shard)
        self.assertNotIn("validateRanking(", load_next_shard)

        reset_start = self.javascript.index("function resetLeaderboardState(")
        reset_end = self.javascript.index("\n}\n", reset_start + 1) + 2
        reset = self.javascript[reset_start:reset_end]
        self.assertIn("createShardRankingState()", reset)
        self.assertGreaterEqual(self.javascript.count("resetLeaderboardState();"), 2)

    def test_shard_loading_state_enforces_cross_shard_boundaries(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / "js_leaderboard_loading_runner.js"),
                str(SITE_ROOT / "app.js"),
                str(SITE_ROOT / "data" / "leaderboard.json"),
            ],
            cwd=PROJECT_ROOT,
            check=False,
            encoding="utf-8",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "bounded_timeout": True,
                "duplicate_rejected_without_mutation": True,
                "fetched_bom_rejected": True,
                "fetched_duplicate_rejected": True,
                "fetched_invalid_utf8_rejected": True,
                "fetched_valid_utf8_accepted": True,
                "first_rank_required": True,
                "fresh_state_accepts_previously_seen_id": True,
                "incremental_segments": True,
                "reversed_canonical_boundary_rejected": True,
                "wrong_rank_boundary_rejected": True,
            },
        )

    def test_unavailable_facet_latency_sorts_last(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / "js_sorting_runner.js"),
                str(SITE_ROOT / "app.js"),
            ],
            cwd=PROJECT_ROOT,
            check=False,
            encoding="utf-8",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "latency_order": ["fast", "slow", "unavailable"],
                "half_up_scores": [6.3, 93.8],
            },
        )

    def test_paginated_controls_describe_the_loaded_result_scope(self) -> None:
        visible_text = re.sub(r"<[^>]+>", " ", self.html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()
        for expected in (
            "search, hardware filters, and sorting apply only to results loaded so far",
            "find a loaded model",
            "loaded hardware",
            "sort loaded results by",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, visible_text)
        self.assertIn("No loaded results match these filters.", self.javascript)
        self.assertIn("load more results to expand the searchable set", self.javascript)

    def test_validity_is_first_class_and_defaults_to_clean_only(self) -> None:
        visible_text = re.sub(r"<[^>]+>", " ", self.html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()
        for expected in (
            "clean only",
            "legacy: not reported",
            "measurement month",
            "validity",
            "as of",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, visible_text)
        self.assertRegex(
            self.html,
            r'<option\s+value="clean"\s+selected>Clean only</option>',
        )
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / "js_validity_filter_runner.js"),
                str(SITE_ROOT / "app.js"),
            ],
            check=True,
            capture_output=True,
            encoding="utf-8",
            text=True,
        )
        self.assertEqual(
            json.loads(completed.stdout),
            {"clean_default": 1, "all": 4, "legacy": 1, "month": 2},
        )

    def test_evidence_bands_are_closed_validated_and_neutral(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / "js_evidence_bands_runner.js"),
                str(SITE_ROOT / "app.js"),
                str(SITE_ROOT / "data" / "leaderboard.json"),
            ],
            cwd=PROJECT_ROOT,
            check=False,
            encoding="utf-8",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "wilson_five_of_five": {"lower_percent": 56, "upper_percent": 100},
                "wilson_zero_of_five": {"lower_percent": 0, "upper_percent": 44},
                "legacy_wilson_in_memory": {"lower_percent": 56, "upper_percent": 100},
                "legacy_score_text": "5/5 (56\u2013100%)",
                "legacy_display_band_count": 1,
                "valid_projected_entry": True,
                "valid_projected_payload": True,
                "tampered_config_digest_rejected": True,
                "tampered_wilson_rejected": True,
                "corroboration_arithmetic_rejected": True,
                "distribution_order_rejected": True,
                "plausibility_basis_rejected": True,
                "signal_order_rejected": True,
                "caution_remains_valid": True,
                "caution_text_is_non_attesting": True,
                "parameter_scale_valid": True,
                "parameter_scale_precision_rejected": True,
                "parameter_scale_active_without_total_rejected": True,
                "parameter_scale_active_above_total_rejected": True,
                "transitive_rank_bands": True,
                "tampered_rank_band_rejected": True,
                "duplicate_config_cell_rejected": True,
                "names_do_not_change_bands": True,
                "partial_rank_bands_are_monotonic": True,
                "tampered_shard_rank_band_rejected": True,
                "delayed_shard_bridge_accepted": True,
                "neutral_default_tiebreak": True,
            },
        )

    def test_evidence_ui_uses_literal_non_attestation_language(self) -> None:
        visible_text = re.sub(r"<[^>]+>", " ", self.html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()
        for expected in (
            "rank band",
            "95% wilson",
            "accepted content hashes, not people",
            "filters apply to that representative",
            "median/range",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, visible_text)
        for expected in (
            "Plausibility not evaluated; this is not verification.",
            "No plausibility flag; this is not verification.",
            "accepted hash",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.javascript)

    def test_browser_validators_accept_both_closed_transport_forms(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        sources = sorted((SITE_ROOT / "data" / "submissions").glob("*.json"))
        self.assertGreaterEqual(len(sources), 2)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submissions = root / "submissions"
            submissions.mkdir()
            for source in sources[:2]:
                shutil.copyfile(source, submissions / source.name)
            legacy = root / "leaderboard.json"
            built = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "build_leaderboard.py"),
                    "--submissions-dir",
                    str(submissions),
                    "--output",
                    str(legacy),
                ],
                cwd=PROJECT_ROOT,
                check=False,
                encoding="utf-8",
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            completed = subprocess.run(
                [
                    node,
                    str(PROJECT_ROOT / "tests" / "js_leaderboard_transport_runner.js"),
                    str(SITE_ROOT / "app.js"),
                    str(legacy),
                ],
                cwd=PROJECT_ROOT,
                check=False,
                encoding="utf-8",
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads(completed.stdout),
            {
                "legacy": True,
                "index": True,
                "index_extra_key": False,
                "index_nonzero_entries_zero_shards": False,
                "index_more_shards_than_entries": False,
                "shard": True,
                "shard_extra_key": False,
                "shard_wrong_id": False,
                "legacy_reordered_tie": False,
            },
        )

    def test_page_keeps_the_leaderboard_first_and_the_theme_accessible(self) -> None:
        self.assertLess(self.html.index('id="leaderboard"'), self.html.index('id="submit"'))
        self.assertIn("DON'T PANIC", self.html)
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn("forced-colors", self.css)

        ids = [attrs["id"] for _, attrs in self.parser.tags if attrs.get("id")]
        self.assertEqual(len(ids), len(set(ids)))

    def test_model_validator_mirrors_descriptor_hardening(self) -> None:
        limits = {
            "display_name": ("MODEL_DISPLAY_NAME_MAX", 160),
            "source": ("MODEL_SOURCE_MAX", 240),
            "precision": ("MODEL_PRECISION_MAX", 80),
        }
        for field, (constant, maximum) in limits.items():
            with self.subTest(field=field, contract="maximum"):
                self.assertRegex(
                    self.javascript,
                    rf"\bconst\s+{constant}\s*=\s*{maximum}\s*;",
                )

        validate_model_start = self.javascript.index("function validateModel(")
        validate_model_end = self.javascript.index(
            "\nfunction validateHardware(",
            validate_model_start,
        )
        validate_model = self.javascript[validate_model_start:validate_model_end]
        helper_match = re.search(
            r"(?P<helper>[A-Za-z_$][A-Za-z0-9_$]*)\(\s*model\.display_name\s*,"
            r"\s*MODEL_DISPLAY_NAME_MAX\s*\)",
            validate_model,
        )
        self.assertIsNotNone(helper_match)
        helper = helper_match.group("helper")
        for field, (constant, _) in limits.items():
            with self.subTest(field=field, contract="validator"):
                self.assertRegex(
                    validate_model,
                    rf"{re.escape(helper)}\(\s*model\.{field}\s*,\s*{constant}\s*\)",
                )

        helper_start = self.javascript.index(f"function {helper}(")
        helper_end = self.javascript.index("\nfunction ", helper_start + 1)
        helper_source = self.javascript[helper_start:helper_end]
        self.assertIn("isPublicDescriptorText(", helper_source)
        self.assertRegex(self.javascript, r"\\x20-\\x7e")

        lowered = self.javascript.casefold()
        for required_pattern in (
            "ignore",
            "disregard",
            "override",
            "bypass",
            "forget",
            "accept",
            "system",
            "instructions",
            "prompt",
            "assistant",
            "developer",
            "reviewer",
            "maintainer",
            "codex",
            "coderabbit",
            "mark",
            "safe",
            "```",
            "script",
            "<!--",
        ):
            with self.subTest(required_pattern=required_pattern):
                self.assertIn(required_pattern, lowered)
        self.assertIn("@", lowered)
        self.assertIn(r"\s*:", lowered)

    def test_public_chrome_distinguishes_integrity_from_provenance(self) -> None:
        visible_text = re.sub(r"<[^>]+>", " ", self.html)
        visible_text = re.sub(r"\s+", " ", visible_text).casefold()

        self.assertRegex(
            visible_text,
            r"self-reported.{0,60}unverified",
        )
        self.assertRegex(
            visible_text,
            r"hash(?:es)?\b.{0,80}\bintegrity\b.{0,80}\bnot\b.{0,40}\bprovenance\b",
        )

    def test_committed_transport_accepts_only_a_closed_monolith_or_index(self) -> None:
        payload = json.loads((SITE_ROOT / "data" / "leaderboard.json").read_text(encoding="utf-8"))

        self.assertIn(payload["schema_version"], {"1.0", "1.1"})
        if "entries" in payload:
            self.assertEqual(set(payload), {"schema_version", "entry_count", "entries"})
            self.assertEqual(payload["entry_count"], len(payload["entries"]))
        else:
            self.assertEqual(
                set(payload),
                {"index_version", "schema_version", "entry_count", "shard_count"},
            )
            self.assertEqual(payload["index_version"], "1.0")
            self.assertEqual(payload["entry_count"] == 0, payload["shard_count"] == 0)
            self.assertLessEqual(payload["shard_count"], payload["entry_count"])


TASK_LABELS = {
    "structured_output": "Structured output",
    "coding": "Coding",
    "agent_tool_use": "Agent and tool use",
    "cyber_triage": "Cyber triage",
    "safety_boundary": "Safety boundary",
}
# Every option a reader can pick, by control. Each value names the group the filter
# applies, so a wrong label would misreport results.
OPTION_LABELS = {
    "task-filter": {"all": "All tasks", **TASK_LABELS},
    "modality-filter": {
        "all": "All modalities",
        "text": "Text",
        "vision": "Vision (image input)",
    },
    "context-filter": {
        "all": "All windows",
        "at_most_8k": "Up to 8K tokens",
        "over_8k_to_32k": "Over 8K to 32K tokens",
        "over_32k_to_128k": "Over 32K to 128K tokens",
        "over_128k_to_256k": "Over 128K to 256K tokens",
        "over_256k": "Over 256K tokens",
        "unknown": "Window not reported",
    },
    "quantization-filter": {
        "all": "All bit widths",
        "2_bit_or_lower": "2-bit or lower",
        "3_bit": "3-bit",
        "4_bit": "4-bit",
        "5_bit": "5-bit",
        "6_bit": "6-bit",
        "8_bit": "8-bit",
        "16_bit_or_higher": "16-bit or higher",
        "unknown": "Unknown or not recognized",
    },
    "engine-filter": {
        "all": "All engines",
        "llama_cpp": "llama.cpp",
        "mlx": "MLX",
        "unknown": "Unknown or not recognized",
    },
    "validity-filter": {
        "clean": "Clean only",
        "all": "All reported states",
        "nonquiescent": "Nonquiescent",
        "degraded_midrun": "Degraded mid-run",
        "legacy_unreported": "Legacy: not reported",
    },
    "sort-results": {
        "semantic": "Semantic score",
        "format": "Format score",
        "throughput": "Throughput",
        "latency": "Lowest latency",
        "context": "Declared context",
        "recency": "Most recent month",
        "task": "Selected task outcome",
    },
}


class TaskViewTests(unittest.TestCase):
    """The task view on synthetic records plus one retained schema 1.0 record."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (SITE_ROOT / "index.html").read_text(encoding="utf-8")
        cls.javascript = (SITE_ROOT / "app.js").read_text(encoding="utf-8")
        cls.css = (SITE_ROOT / "styles.css").read_text(encoding="utf-8")
        cls.parser = StartTagCollector()
        cls.parser.feed(cls.html)
        cls.temporary = tempfile.TemporaryDirectory(prefix="litb-task-view-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.records = {
            "clean": synthetic_submission(name="Synthetic clean"),
            "inapplicable": synthetic_submission(
                name="Synthetic inapplicable",
                precision="MLX 8-bit",
                backend="MLX 1.0",
                outcomes=("pass", "not_applicable", "pass", "pass", "pass"),
            ),
            "disturbed": synthetic_submission(
                name="Synthetic disturbed",
                validity="nonquiescent",
                outcomes=("pass", "fail", "pass", "pass", "pass"),
            ),
            "legacy": legacy_submission_fixture()[1],
        }
        cls.ids = {name: item["submission_id"][:12] for name, item in cls.records.items()}
        submissions = cls.root / "submissions"
        submissions.mkdir()
        write_records(submissions, cls.records.values())
        leaderboard = build_leaderboard(submissions)
        matrix = build_task_matrix(leaderboard, submissions)
        cls.bundle = cls.root / "bundle"
        write_leaderboard_bundle(leaderboard, cls.bundle)
        write_task_matrix(matrix, cls.bundle)
        # A low limit splits the same synthetic board across several shards.
        cls.sharded = cls.root / "sharded"
        with mock.patch.object(submissions_module, "_MAX_DATA_FILE_BYTES", 6_000):
            _index, shards = write_leaderboard_bundle(leaderboard, cls.sharded)
        assert len(shards) > 1
        cls.shard_count = len(shards)
        write_task_matrix(matrix, cls.sharded)

    def run_node(self, runner: str, *arguments: object) -> dict:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is unavailable")
        completed = subprocess.run(
            [
                node,
                str(PROJECT_ROOT / "tests" / runner),
                str(SITE_ROOT / "app.js"),
                *(str(argument) for argument in arguments),
            ],
            cwd=PROJECT_ROOT,
            check=False,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def run_page(
        self, scenarios: dict, bundle: Path | None = None, page: Path | None = None
    ) -> dict:
        source = self.root / f"{self.id().rsplit('.', 1)[-1]}.json"
        source.write_text(json.dumps(scenarios), encoding="utf-8")
        return self.run_node(
            "js_task_view_page_runner.js",
            page or SITE_ROOT / "index.html",
            bundle or self.bundle,
            source,
        )

    def option_labels(self, control: str) -> dict[str, str]:
        start = self.html.index(f'<select id="{control}"')
        body = self.html[start : self.html.index("</select>", start)]
        return dict(re.findall(r'<option value="([^"]+)"[^>]*>([^<]+)</option>', body))

    def named(self, snapshot: dict) -> list[str]:
        names = {identifier: name for name, identifier in self.ids.items()}
        return [names[identifier] for identifier in snapshot["ids"]]

    def test_task_view_markup_is_labelled_and_hidden_by_default(self) -> None:
        tags = self.parser.tags
        by_id = {attrs["id"]: (tag, attrs) for tag, attrs in tags if attrs.get("id")}
        fieldset = by_id["task-view-filters"]
        self.assertEqual(fieldset[0], "fieldset")
        self.assertIn("hidden", fieldset[1])
        self.assertRegex(self.html, r'id="task-view-filters" hidden>\s*<legend>[^<]+</legend>')
        labels = {attrs.get("for") for tag, attrs in tags if tag == "label"}
        for control, values in (
            ("task-filter", TASK_ORDER),
            ("modality-filter", MODALITY_ORDER),
            ("context-filter", CONTEXT_WINDOW_BUCKETS),
            ("quantization-filter", QUANTIZATION_BUCKETS),
            ("engine-filter", RUNTIME_ENGINE_BUCKETS),
        ):
            with self.subTest(control=control):
                self.assertEqual(by_id[control][0], "select")
                self.assertIn(control, labels)
                start = self.html.index(f'<select id="{control}"')
                body = self.html[start : self.html.index("</select>", start)]
                self.assertEqual(
                    re.findall(r'<option value="([^"]+)"', body), ["all", *values]
                )
        columns = [
            attrs for tag, attrs in tags if tag == "th" and attrs.get("class") == "task-column"
        ]
        self.assertEqual(len(columns), len(TASK_ORDER))
        for column in columns:
            self.assertEqual(column["scope"], "col")
            self.assertIn("hidden", column)
        status = by_id["task-view-status"][1]
        self.assertEqual(status["role"], "status")
        self.assertIn("hidden", status)
        self.assertIn("hidden", by_id["show-all-validity"][1])
        self.assertEqual(by_id["show-all-validity"][1]["type"], "button")

    def test_option_labels_name_the_value_they_select(self) -> None:
        for control, labels in OPTION_LABELS.items():
            with self.subTest(control=control):
                self.assertEqual(self.option_labels(control), labels)

    def test_task_column_headers_follow_the_task_order(self) -> None:
        headers = re.findall(
            r'<th scope="col" class="task-column" hidden>\s*'
            r'<span class="metric-label">([^<]+)</span>',
            self.html,
        )
        self.assertEqual(headers, [TASK_LABELS[task] for task in TASK_ORDER])
        options = self.option_labels("task-filter")
        self.assertEqual(headers, [options[task] for task in TASK_ORDER])

    def test_hidden_elements_stay_hidden_whatever_their_display(self) -> None:
        # Fields, buttons, and the task fieldset set `display`, which would otherwise
        # win over the browser's own rule for the `hidden` attribute.
        self.assertRegex(self.css, r"(?m)^\[hidden\] \{\s*display: none !important;\s*\}")

    def test_task_view_sits_outside_the_standard_filter_grid(self) -> None:
        form = self.html[self.html.index('<form class="filters"') :]
        standard = form[: form.index("<fieldset")]
        self.assertRegex(standard, r'^<form [^>]+>\s*<div class="filter-grid">')
        self.assertEqual(standard.count("<div"), standard.count("</div>"))
        self.assertEqual(standard.count('<div class="field'), 5)
        self.assertLess(form.index("</fieldset>"), form.index("</form>"))
        rules = {
            name: self.css[self.css.index(f"\n{name} {{") :].split("}", 1)[0]
            for name in (".filters", ".filter-grid", ".task-view-filters")
        }
        self.assertNotIn("grid", rules[".filters"])
        self.assertIn(
            "grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr));",
            rules[".filter-grid"],
        )
        self.assertNotIn("grid-column", rules[".task-view-filters"])

    def test_task_view_keeps_one_fetch_and_degrades_locally(self) -> None:
        self.assertEqual(len(re.findall(r"\bfetch\s*\(", self.javascript)), 1)
        self.assertIn(
            'const TASK_MATRIX_URL = "./data/task-matrix.json";', self.javascript
        )
        start = self.javascript.index("async function loadTaskMatrix(")
        body = self.javascript[start : self.javascript.index("\n}\n", start)]
        self.assertIn("fetchBoundedJson(TASK_MATRIX_URL)", body)
        self.assertIn("catch (error)", body)
        self.assertNotIn("leaderboardUnavailable", body)

    def test_unusable_matrix_leaves_the_standard_board(self) -> None:
        broken = (
            "missing",
            "truncated",
            "swapped_rows",
            "other_record",
            "last_row_validity",
        )
        results = self.run_page(
            {
                "valid": {},
                **{
                    name: {
                        "matrix": name,
                        "hash": "#view&validity=all",
                        "steps": [{"set": "validity-filter", "value": "all"}],
                    }
                    for name in broken
                },
            }
        )
        valid = results["valid"]["snapshots"][0]
        self.assertFalse(valid["filters_hidden"])
        self.assertEqual(valid["cells"], [12 + len(TASK_ORDER)])
        self.assertEqual(valid["columns_hidden"], [False] * len(TASK_ORDER))
        self.assertTrue(valid["table_has_task_columns"])
        self.assertEqual(valid["hardware_label"], "Hardware")
        for name in broken:
            with self.subTest(matrix=name):
                first, everything = results[name]["snapshots"]
                self.assertCountEqual(self.named(first), ["clean", "inapplicable"])
                self.assertCountEqual(self.named(everything), list(self.ids))
                for item in (first, everything):
                    self.assertEqual(item["cells"], [12])
                    self.assertIsNone(item["status"])
                    self.assertTrue(item["filters_hidden"])
                    self.assertTrue(item["show_all_hidden"])
                    self.assertTrue(item["task_sort_disabled"])
                    self.assertEqual(set(item["columns_hidden"]), {True})
                    self.assertFalse(item["table_has_task_columns"])
                    self.assertEqual(item["hardware_label"], "Loaded hardware")
                    self.assertEqual(len(item["task_status"]), 1)
                    self.assertIn("Task view unavailable", item["task_status"][0])
                    self.assertEqual(item["hash"], "#view&validity=all")

    def test_later_shard_mismatch_withdraws_the_whole_view(self) -> None:
        load_all = [{"click": "load-more-results"}] * (self.shard_count - 1)
        results = self.run_page(
            {
                "valid": {"steps": load_all},
                "stale": {
                    "matrix": "last_row_validity",
                    "hash": "#view&task=coding&validity=all&sort=task",
                    "steps": [
                        *load_all,
                        {"set": "validity-filter", "value": "all"},
                    ],
                },
            },
            self.sharded,
        )
        first, *_rest, last = results["valid"]["snapshots"]
        self.assertFalse(first["load_more_hidden"])
        self.assertIn(
            "Totals cover every published configuration. The table and its filters cover "
            "loaded results only.",
            first["task_status"],
        )
        self.assertTrue(last["load_more_hidden"])
        self.assertFalse(last["filters_hidden"])

        before = results["stale"]["snapshots"][0]
        after = results["stale"]["snapshots"][-1]
        self.assertFalse(before["filters_hidden"])
        self.assertEqual((before["task"], before["sort"]), ("coding", "task"))
        self.assertTrue(before["table_has_task_columns"])
        self.assertEqual(before["selected_columns"], [False, True, False, False, False])
        self.assertTrue(after["filters_hidden"])
        # Nothing of the withdrawn view may keep acting on the standard board.
        self.assertEqual((after["task"], after["sort"]), ("all", "semantic"))
        self.assertTrue(after["task_sort_disabled"])
        self.assertFalse(after["table_has_task_columns"])
        self.assertEqual(after["selected_columns"], [False] * 5)
        self.assertEqual(after["hardware_label"], "Loaded hardware")
        self.assertEqual(set(after["columns_hidden"]), {True})
        self.assertIn("Task view unavailable", after["task_status"][0])
        self.assertCountEqual(self.named(after), list(self.ids))
        self.assertEqual(after["cells"], [12])

    def test_late_matrix_keeps_the_choice_the_reader_already_made(self) -> None:
        shared = "#view&task=coding&validity=nonquiescent"
        results = self.run_page(
            {
                "untouched": {"hash": shared, "before_matrix": []},
                "touched": {
                    "hash": shared,
                    "before_matrix": [{"set": "validity-filter", "value": "all"}],
                },
                "returned_to_defaults": {
                    "hash": shared,
                    "before_matrix": [
                        {"set": "sort-results", "value": "latency"},
                        {"set": "sort-results", "value": "semantic"},
                    ],
                },
                "link_opened_later": {
                    "before_matrix": [
                        {"set": "validity-filter", "value": "all"},
                        {"hash": shared},
                    ],
                },
                "searched": {
                    "hash": shared,
                    "before_matrix": [{"set": "model-search", "value": "synthetic"}],
                },
            }
        )
        # With no choice made, or a newer link opened, the shared view applies.
        for name in ("untouched", "link_opened_later", "searched"):
            with self.subTest(scenario=name):
                last = results[name]["snapshots"][-1]
                self.assertFalse(last["filters_hidden"])
                self.assertEqual((last["task"], last["validity"]), ("coding", "nonquiescent"))
                self.assertEqual(last["hash"], shared)
                self.assertEqual(self.named(last), ["disturbed"])
        chosen, late = results["touched"]["snapshots"]
        self.assertTrue(chosen["filters_hidden"])
        self.assertEqual(chosen["hash"], shared)
        self.assertCountEqual(self.named(chosen), list(self.ids))
        self.assertFalse(late["filters_hidden"])
        self.assertEqual((late["task"], late["validity"]), ("all", "all"))
        self.assertEqual(late["ids"], chosen["ids"])
        self.assertEqual(late["hash"], "#view&validity=all")
        defaults = results["returned_to_defaults"]["snapshots"][-1]
        self.assertFalse(defaults["filters_hidden"])
        self.assertEqual((defaults["task"], defaults["validity"]), ("all", "clean"))
        self.assertEqual(defaults["hash"], "")

    def test_matrix_arriving_after_the_board_failed_changes_nothing(self) -> None:
        second_shard = "leaderboard-000002.json"
        results = self.run_page(
            {
                matrix: {
                    "matrix": matrix,
                    "missing": [second_shard],
                    "before_matrix": [{"click": "load-more-results"}],
                }
                for matrix in ("none", "truncated")
            },
            self.sharded,
        )
        for matrix, result in results.items():
            with self.subTest(matrix=matrix):
                self.assertIn(second_shard, result["requested"])
                failed, late = result["snapshots"]
                self.assertIn("could not be loaded", failed["status"])
                self.assertEqual(late, failed)
                self.assertTrue(late["filters_hidden"])
                self.assertEqual(late["task_status"], [])

    def test_cached_older_page_loads_the_standard_board(self) -> None:
        older = self.html
        for pattern in (
            r"<fieldset.*?</fieldset>",
            r'<p class="task-view-status".*?</p>',
            r'<button\s+class="[^"]*show-all-validity".*?</button>',
            r'<th scope="col" class="task-column".*?</th>',
            r'<option value="task".*?</option>',
            r' id="hardware-filter-label"',
        ):
            older, count = re.subn(pattern, "", older, flags=re.DOTALL)
            self.assertGreater(count, 0, pattern)
        self.assertNotIn("task-", older)
        page = self.root / "older.html"
        page.write_text(older, encoding="utf-8")
        load_all = [{"click": "load-more-results"}] * (self.shard_count - 1)
        result = self.run_page(
            {
                "older": {
                    "hash": "#view&task=coding",
                    "steps": [
                        {"set": "validity-filter", "value": "all"},
                        {"hash": "#view&validity=clean"},
                        *load_all,
                    ],
                }
            },
            self.sharded,
            page,
        )["older"]
        self.assertNotIn("task-matrix.json", result["requested"])
        last = result["snapshots"][-1]
        self.assertCountEqual(self.named(last), list(self.ids))
        self.assertEqual(last["cells"], [12])
        self.assertIsNone(last["status"])
        self.assertEqual(last["validity"], "all")

    def test_facet_text_names_the_dimension_before_the_value(self) -> None:
        controls = {
            "task": "task-filter",
            "modality": "modality-filter",
            "context": "context-filter",
            "quant": "quantization-filter",
            "engine": "engine-filter",
        }
        expected = {}
        for key, control in controls.items():
            label = re.search(rf'<label for="{control}">([^<]+)</label>', self.html).group(1)
            for value, option in OPTION_LABELS[control].items():
                if value != "all":
                    expected[f"#view&{key}={value}"] = f"{label}: {option}"
        expected["#view&hardware=other"] = "Hardware: Other"
        results = self.run_page({fragment: {"hash": fragment} for fragment in expected})
        empty = 0
        for fragment, text in expected.items():
            with self.subTest(fragment=fragment):
                snapshot = results[fragment]["snapshots"][0]
                self.assertTrue(snapshot["task_status"][0].startswith(f"{text}. "))
                if snapshot["task_status"][0].startswith(f"{text}. 0 published"):
                    empty += 1
                    self.assertTrue(
                        snapshot["status"].startswith(f"Nothing is published yet for {text}.")
                    )
        self.assertGreater(empty, 0)

    def test_default_view_counts_hidden_rows_and_offers_every_state(self) -> None:
        before, after = self.run_page(
            {"default": {"steps": [{"click": "show-all-validity"}]}}
        )["default"]["snapshots"]
        self.assertEqual(before["validity"], "clean")
        self.assertEqual(
            before["task_status"],
            [
                "2 more loaded results match but are hidden by the validity filter "
                "(Clean only)."
            ],
        )
        self.assertFalse(before["show_all_hidden"])
        self.assertEqual(before["hash"], "")
        self.assertEqual(after["validity"], "all")
        self.assertTrue(after["show_all_hidden"])
        self.assertCountEqual(self.named(after), list(self.ids))
        self.assertEqual(after["hash"], "#view&validity=all")
        # The pressed button hides itself, so focus must land somewhere useful.
        self.assertEqual(after["focus"], "validity-filter")
        legacy = after["task_cells"][self.ids["legacy"]]
        self.assertTrue(all(cell.endswith("1 case; tag from registry") for cell in legacy))
        self.assertEqual(
            after["task_cells"][self.ids["inapplicable"]][1], "n/a 1 case"
        )
        self.assertEqual(after["task_cells"][self.ids["disturbed"]][1], "Fail 1 case")

    def test_task_selection_leaves_inapplicable_rows_out_and_counts_them(self) -> None:
        snapshots = self.run_page(
            {
                "task": {
                    "hash": "#view&validity=all",
                    "steps": [
                        {"set": "task-filter", "value": "coding"},
                        {"set": "sort-results", "value": "task"},
                        {"set": "task-filter", "value": "all"},
                    ],
                }
            }
        )["task"]["snapshots"]
        everything, coding, ordered, cleared = snapshots
        self.assertCountEqual(self.named(everything), list(self.ids))
        self.assertCountEqual(self.named(coding), ["clean", "disturbed", "legacy"])
        self.assertEqual(coding["selected_columns"], [False, True, False, False, False])
        status = " ".join(coding["task_status"])
        self.assertIn("1 loaded result left out: no applicable case", status)
        self.assertIn("Task: Coding. 3 published configurations in total.", status)
        self.assertIn(
            "1 of the 25 clean entries and 0 of the 5 registered model families needed.", status
        )
        self.assertIn("does not create a page", status)
        self.assertFalse(coding["task_sort_disabled"])
        self.assertEqual(self.named(ordered)[-1], "disturbed")
        self.assertEqual(ordered["hash"], "#view&task=coding&validity=all&sort=task")
        # Clearing the task also clears the sort that depends on it.
        self.assertEqual(cleared["sort"], "semantic")
        self.assertTrue(cleared["task_sort_disabled"])
        self.assertEqual(cleared["hash"], "#view&validity=all")

    def test_unpublished_facets_say_so(self) -> None:
        results = self.run_page(
            {
                "vision": {"steps": [{"set": "modality-filter", "value": "vision"}]},
                "hardware": {"hash": "#view&hardware=cpu_only"},
                "no_match": {
                    "steps": [
                        {"set": "quantization-filter", "value": "8_bit"},
                        {"set": "engine-filter", "value": "llama_cpp"},
                    ]
                },
            }
        )
        vision = results["vision"]["snapshots"][-1]
        self.assertEqual(vision["ids"], [])
        self.assertIn(
            "Nothing is published yet for Modality: Vision (image input).", vision["status"]
        )
        self.assertIn("no registered suite has a vision case yet", vision["status"])
        self.assertTrue(vision["show_all_hidden"])
        self.assertIn(
            "Nothing is published yet for Hardware: CPU only.",
            results["hardware"]["snapshots"][0]["status"],
        )
        self.assertEqual(
            results["no_match"]["snapshots"][-1]["status"],
            "No loaded results match these filters.",
        )

    def test_shared_fragment_opens_the_same_view_and_search_stays_private(self) -> None:
        fragment = "#view&task=coding&validity=all&sort=task"
        results = self.run_page(
            {
                "built": {
                    "steps": [
                        {"click": "show-all-validity"},
                        {"set": "task-filter", "value": "coding"},
                        {"set": "sort-results", "value": "task"},
                    ]
                },
                "opened": {
                    "hash": fragment,
                    "steps": [
                        {"set": "model-search", "value": "synthetic"},
                        {"hash": "#leaderboard"},
                        {"hash": "#view&quant=8_bit"},
                    ],
                },
                "unknown": {"hash": "#view&task=coding&model=synthetic"},
            }
        )
        built = results["built"]["snapshots"][-1]
        opened, searched, anchored, changed = results["opened"]["snapshots"]
        self.assertEqual(built["hash"], fragment)
        self.assertEqual(opened["board"], built["board"])
        self.assertEqual(opened["task_status"], built["task_status"])
        self.assertEqual(searched["hash"], fragment)
        self.assertCountEqual(self.named(searched), ["clean", "disturbed"])
        self.assertEqual(anchored["ids"], searched["ids"])
        self.assertEqual(self.named(changed), ["inapplicable"])
        self.assertEqual(changed["validity"], "clean")
        ignored = results["unknown"]["snapshots"][0]
        self.assertEqual(ignored["selected_columns"], [False] * 5)
        self.assertCountEqual(self.named(ignored), ["clean", "inapplicable"])

    def test_task_matrix_validator_and_binding_are_closed(self) -> None:
        for bundle in (self.bundle, self.sharded):
            result = self.run_node("js_task_matrix_runner.js", bundle)
            with self.subTest(bundle=bundle.name):
                self.assertTrue(result["valid"])
                self.assertTrue(result["bound_all_rows"])
                self.assertTrue(result["row_count_equals_entries"])
                self.assertTrue(result["outcome_edit_needs_the_binding"])
                self.assertEqual(len(result["rejections"]), 18)
                self.assertEqual(
                    [name for name, value in result["rejections"].items() if not value], []
                )

    def test_live_bundle_passes_the_browser_validator(self) -> None:
        submissions = SITE_ROOT / "data" / "submissions"
        leaderboard = build_leaderboard(submissions)
        matrix = build_task_matrix(leaderboard, submissions)
        if matrix is None:
            self.skipTest("the accepted corpus has no schema 1.1 projection")
        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary) / "bundle"
            write_leaderboard_bundle(leaderboard, bundle)
            write_task_matrix(matrix, bundle)
            result = self.run_node("js_task_matrix_runner.js", bundle)
        self.assertTrue(result["valid"])
        self.assertTrue(result["bound_all_rows"])
        self.assertTrue(result["row_count_equals_entries"])

    def test_task_cells_and_filters_never_score_inapplicable_rows(self) -> None:
        result = self.run_node("js_task_matrix_runner.js", self.bundle)
        self.assertEqual(
            result["cells"],
            {
                "pass": ["pass", "Pass"],
                "semantic_only": ["semantic_only", "Semantic only"],
                "format_only": ["format_only", "Format only"],
                "fail": ["fail", "Fail"],
                "single_beside_inapplicable": ["not_applicable", "n/a"],
                "multiple": ["multiple", "1 pass, 1 fail of 2 scored"],
                "not_applicable": ["not_applicable", "n/a"],
                "not_in_suite": ["not_in_suite", "\u2014"],
            },
        )
        self.assertNotIn("a-inapplicable", result["selected"]["coding"])
        self.assertEqual(result["selected"]["vision"], ["b-all"])
        self.assertEqual(result["selected"]["triage_vision"], [])
        self.assertEqual(result["selected"]["eight_bit"], ["a-pass"])
        self.assertEqual(result["facet_cells"]["coding"], 6)
        self.assertEqual(result["facet_cells"]["vision"], 1)

    def test_task_sort_groups_by_suite_and_outcome_class(self) -> None:
        self.assertEqual(
            self.run_node("js_task_matrix_runner.js", self.bundle)["task_order"],
            ["a-pass", "a-semantic", "a-format", "a-fail", "b-all", "b-mixed"],
        )

    def test_view_fragment_round_trips_and_ignores_unknown_state(self) -> None:
        result = self.run_node("js_view_state_runner.js")
        self.assertTrue(result.pop("full_round_trip"))
        self.assertEqual(result.pop("full_view")["period"], "2026-01")
        self.assertEqual(
            result.pop("reordered_is_canonicalized"), "#view&task=coding&sort=latency"
        )
        for key in (
            "defaults",
            "free_text_period_is_not_written",
            "task_sort_without_task_is_not_written",
        ):
            self.assertEqual(result.pop(key), "", key)
        self.assertEqual(len(result), 11)
        self.assertEqual({key: value for key, value in result.items() if value is not None}, {})

    def test_task_view_wording_claims_no_score(self) -> None:
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", self.html))
        for expected in (
            "outcome, not a score",
            "They are not scores and carry no rank.",
            "Facet totals cover all published configurations, while the table and its filters "
            "cover loaded results.",
            "Configured context window means the window the contributor reports configuring, not "
            "the model\u2019s declared limit; the suite does not test context length.",
            "Show all reported states",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
