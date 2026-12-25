"use strict";

const fs = require("fs");
const path = require("path");

const [appSource, bundleDirectory] = process.argv.slice(2);
if (!appSource || !bundleDirectory) {
  process.exit(2);
}

const {
  SUITE_REGISTRY,
  bindTaskMatrixRow,
  rowHasApplicableCase,
  rowMatchesDimensions,
  sortedEntries,
  summarizeFacets,
  taskCell,
  taskSortKey,
  validateIndex,
  validateShard,
  validateTaskMatrix,
} = require(path.resolve(appSource));

const read = (name) =>
  JSON.parse(fs.readFileSync(path.join(bundleDirectory, name), "utf8"));
const matrix = read("task-matrix.json");

async function loadEntries() {
  const index = validateIndex(read("leaderboard.json"));
  const entries = [];
  for (let number = 1; number <= index.shard_count; number += 1) {
    const id = String(number).padStart(6, "0");
    const shard = await validateShard(
      read(`leaderboard-${id}.json`),
      id,
      index.schema_version,
    );
    entries.push(...shard.entries);
  }
  return entries;
}

function accepted(candidate, entries, registry) {
  try {
    validateTaskMatrix(candidate, registry);
  } catch (error) {
    return false;
  }
  return entries.every(
    (entry, position) => bindTaskMatrixRow(candidate, entry, position) !== null,
  );
}

// Every edit keeps the recomputed facets consistent unless the edit is to the
// facets themselves, so a rejection comes from the rule the case names.
function rejected(entries, edit, { refresh = true, registry } = {}) {
  const candidate = JSON.parse(JSON.stringify(matrix));
  edit(candidate);
  if (refresh) {
    candidate.facets = summarizeFacets(candidate);
  }
  return !accepted(candidate, entries, registry);
}

function structureRejected(edit) {
  const candidate = JSON.parse(JSON.stringify(matrix));
  edit(candidate);
  try {
    validateTaskMatrix(candidate);
    return false;
  } catch (error) {
    return true;
  }
}

function flipOutcome(row) {
  const index = row.outcomes.findIndex((outcome) => outcome !== "not_applicable");
  row.outcomes[index] = row.outcomes[index] === "fail" ? "pass" : "fail";
}

// Synthetic, in-memory only: two unregistered suites used to exercise pure helpers.
const syntheticSuites = [
  {
    profile: "synthetic-a",
    suite_version: "9.0",
    cases: [{ case_id: "a-1", capability: "coding", modality: "text" }],
  },
  {
    profile: "synthetic-b",
    suite_version: "9.0",
    cases: [
      { case_id: "b-1", capability: "coding", modality: "text" },
      { case_id: "b-2", capability: "coding", modality: "text" },
      { case_id: "b-3", capability: "coding", modality: "vision" },
      { case_id: "b-4", capability: "cyber_triage", modality: "text" },
    ],
  },
];

function syntheticRow(id, suite, outcomes, dimensions = {}) {
  return {
    submission_id: id,
    suite,
    validity: "clean",
    outcomes,
    dimensions: {
      context_window: "unknown",
      quantization: "4_bit",
      runtime_engine: "mlx",
      hardware: ["cpu_only"],
      ...dimensions,
    },
    model_family: "unknown",
  };
}

const syntheticRows = [
  syntheticRow("a-fail", 0, ["fail"]),
  syntheticRow("a-format", 0, ["format_only"]),
  syntheticRow("a-semantic", 0, ["semantic_only"]),
  syntheticRow("a-pass", 0, ["pass"], { quantization: "8_bit" }),
  syntheticRow("a-inapplicable", 0, ["not_applicable"]),
  syntheticRow("b-all", 1, ["pass", "pass", "pass", "pass"]),
  syntheticRow("b-mixed", 1, ["pass", "fail", "not_applicable", "pass"]),
];

const everything = {
  task: "all",
  modality: "all",
  context: "all",
  quant: "all",
  engine: "all",
  hardware: "all",
};

function selected(view) {
  const complete = { ...everything, ...view };
  return syntheticRows
    .filter(
      (row) =>
        rowMatchesDimensions(row, complete) &&
        rowHasApplicableCase(row, syntheticSuites[row.suite], complete),
    )
    .map((row) => row.submission_id);
}

function taskOrder() {
  const view = { ...everything, task: "coding" };
  const rows = syntheticRows.filter((row) =>
    rowHasApplicableCase(row, syntheticSuites[row.suite], view),
  );
  const keys = new Map(
    rows.map((row) => [
      row.submission_id,
      taskSortKey(row, syntheticSuites[row.suite], view),
    ]),
  );
  const bands = new Map(rows.map((row) => [row.submission_id, 1]));
  return sortedEntries([...rows].reverse(), "task", bands, keys).map(
    (row) => row.submission_id,
  );
}

function cellText(id, capability, modality) {
  const row = syntheticRows.find((item) => item.submission_id === id);
  const { state, text } = taskCell(row, syntheticSuites[row.suite], capability, modality);
  return [state, text];
}

(async () => {
  const entries = await loadEntries();
  const otherRegistry = {
    ...SUITE_REGISTRY,
    "standard@1.0": SUITE_REGISTRY["standard@1.0"].map((item, index) =>
      index === 0 ? { ...item, capability: "coding" } : item,
    ),
  };
  const results = {
    valid: !structureRejected(() => {}),
    bound_all_rows: accepted(matrix, entries),
    row_count_equals_entries: matrix.rows.length === entries.length,
    rejections: {
      extra_key: rejected(entries, (value) => {
        value.note = "synthetic";
      }),
      unknown_outcome: rejected(entries, (value) => {
        value.rows[0].outcomes[0] = "not_scored";
      }),
      unknown_bucket: rejected(
        entries,
        (value) => {
          value.rows[0].dimensions.quantization = "7_bit";
        },
        { refresh: false },
      ),
      row_count_mismatch: rejected(entries, (value) => {
        value.leaderboard.entry_count += 1;
      }),
      duplicate_row: structureRejected((value) => {
        value.rows.push(value.rows[0]);
        value.leaderboard.entry_count += 1;
        value.facets = summarizeFacets(value);
      }),
      all_inapplicable_row: rejected(entries, (value) => {
        value.rows[0].outcomes.fill("not_applicable");
      }),
      reordered_rows: rejected(entries, (value) => {
        value.rows.reverse();
      }),
      // Same position, counts, and conditions: only the content hash differs.
      hash_disagrees: rejected(entries, (value) => {
        value.rows[0].submission_id = "0".repeat(64);
      }),
      outcome_disagrees_with_entry: rejected(entries, (value) => {
        flipOutcome(value.rows[0]);
      }),
      // Unreachable through a valid matrix today, so the binding is called directly.
      entry_suite_disagrees:
        bindTaskMatrixRow(
          {
            ...matrix,
            suites: matrix.suites.map((suite) => ({ ...suite, profile: "synthetic" })),
          },
          entries[0],
          0,
        ) === null,
      entry_facet_disagrees:
        bindTaskMatrixRow(matrix, { ...entries[0], facet_id: "synthetic" }, 0) === null,
      validity_disagrees: rejected(entries, (value) => {
        value.rows[0].validity =
          value.rows[0].validity === "clean" ? "nonquiescent" : "clean";
      }),
      hardware_disagrees: rejected(entries, (value) => {
        value.rows[0].dimensions.hardware =
          value.rows[0].dimensions.hardware[0] === "other" ? ["cpu_only"] : ["other"];
      }),
      facet_count_tampered: rejected(
        entries,
        (value) => {
          value.facets[0].cell_count += 1;
        },
        { refresh: false },
      ),
      eligible_tampered: rejected(
        entries,
        (value) => {
          value.facets[0].eligible = !value.facets[0].eligible;
        },
        { refresh: false },
      ),
      threshold_tampered: rejected(entries, (value) => {
        value.policies.graduation.minimum_entries = 1;
      }),
      suite_differs_from_registry: rejected(entries, () => {}, { registry: otherRegistry }),
      suite_relabelled: rejected(
        entries,
        (value) => {
          value.suites[0].cases[0].capability = "coding";
        },
      ),
    },
    // An outcome edit is structurally valid; only the binding can reject it.
    outcome_edit_needs_the_binding: !structureRejected((value) => {
      flipOutcome(value.rows[0]);
    }),
    cells: {
      pass: cellText("a-pass", "coding"),
      semantic_only: cellText("a-semantic", "coding"),
      format_only: cellText("a-format", "coding"),
      fail: cellText("a-fail", "coding"),
      single_beside_inapplicable: cellText("b-mixed", "coding", "vision"),
      multiple: cellText("b-mixed", "coding"),
      not_applicable: cellText("a-inapplicable", "coding"),
      not_in_suite: cellText("a-pass", "cyber_triage"),
    },
    selected: {
      coding: selected({ task: "coding" }),
      vision: selected({ modality: "vision" }),
      triage_vision: selected({ task: "cyber_triage", modality: "vision" }),
      eight_bit: selected({ quant: "8_bit" }),
    },
    facet_cells: Object.fromEntries(
      summarizeFacets({ suites: syntheticSuites, rows: syntheticRows })
        .filter((facet) => ["task", "modality"].includes(facet.dimension))
        .map((facet) => [facet.value, facet.cell_count]),
    ),
    task_order: taskOrder(),
  };
  process.stdout.write(JSON.stringify(results));
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
