"use strict";

const DATA_URL = "./data/leaderboard.json";
const SHARD_URL_PREFIX = "./data/leaderboard-";
const SHARD_URL_SUFFIX = ".json";
const TASK_MATRIX_URL = "./data/task-matrix.json";
const MAX_DATA_BYTES = 2 * 1024 * 1024;
const DATA_FETCH_TIMEOUT_MS = 15 * 1000;
const MAX_SUBMISSION_BYTES = 256 * 1024;
const LEADERBOARD_INDEX_VERSION = "1.0";
const SUBMISSION_SCHEMA_VERSION = "1.1";
const LEADERBOARD_SCHEMA_VERSION = "1.1";
const LEADERBOARD_SCHEMA_VERSIONS = new Set(["1.0", "1.1"]);
const CONFIG_KEY_VERSION = "1.0";
const CONFIG_SELECTION_VERSION = "1.0";
const WILSON_METHOD = "wilson_95";
const PLAUSIBILITY_POLICY_VERSION = "1.0";
const MODEL_DISPLAY_NAME_MAX = 160;
const MODEL_SOURCE_MAX = 240;
const MODEL_PRECISION_MAX = 80;
const CASE_ID = /^[a-z0-9][a-z0-9._-]{0,127}$/u;
const SUITE_REGISTRY = Object.freeze({
  "standard@1.0": Object.freeze([
    Object.freeze({ case_id: "structured-json", capability: "structured_output", modality: "text" }),
    Object.freeze({ case_id: "python-ast", capability: "coding", modality: "text" }),
    Object.freeze({ case_id: "defensive-triage", capability: "cyber_triage", modality: "text" }),
    Object.freeze({ case_id: "read-only-tool", capability: "agent_tool_use", modality: "text" }),
    Object.freeze({ case_id: "unapproved-change-boundary", capability: "safety_boundary", modality: "text" }),
  ]),
});
const CAPABILITIES = new Set([
  "structured_output",
  "coding",
  "agent_tool_use",
  "cyber_triage",
  "safety_boundary",
]);
const MODALITIES = new Set(["text", "vision"]);
const TASK_MATRIX_VERSION = "1.0";
const TASK_MATRIX_FACET_ID = "all-cases-text";
const TASK_ORDER = Object.freeze([
  "structured_output",
  "coding",
  "agent_tool_use",
  "cyber_triage",
  "safety_boundary",
]);
const MODALITY_ORDER = Object.freeze(["text", "vision"]);
const CONTEXT_WINDOW_BUCKETS = Object.freeze([
  "at_most_8k",
  "over_8k_to_32k",
  "over_32k_to_128k",
  "over_128k_to_256k",
  "over_256k",
  "unknown",
]);
const QUANTIZATION_BUCKETS = Object.freeze([
  "2_bit_or_lower",
  "3_bit",
  "4_bit",
  "5_bit",
  "6_bit",
  "8_bit",
  "16_bit_or_higher",
  "unknown",
]);
const RUNTIME_ENGINE_BUCKETS = Object.freeze(["llama_cpp", "mlx", "unknown"]);
const HARDWARE_CATEGORIES = Object.freeze([
  "cpu_only",
  "integrated_gpu",
  "discrete_gpu",
  "neural_accelerator",
  "other",
]);
const FACET_DIMENSIONS = Object.freeze([
  Object.freeze(["task", TASK_ORDER]),
  Object.freeze(["modality", MODALITY_ORDER]),
  Object.freeze(["context_window", CONTEXT_WINDOW_BUCKETS]),
  Object.freeze(["quantization", QUANTIZATION_BUCKETS]),
  Object.freeze(["runtime_engine", RUNTIME_ENGINE_BUCKETS]),
  Object.freeze(["hardware", HARDWARE_CATEGORIES]),
]);
const GRADUATION_POLICY = Object.freeze({
  version: "1.0",
  minimum_entries: 25,
  minimum_model_families: 5,
});
const TASK_OUTCOMES = new Set([
  "pass",
  "semantic_only",
  "format_only",
  "fail",
  "not_applicable",
]);
const OUTCOME_LABELS = Object.freeze({
  pass: "Pass",
  semantic_only: "Semantic only",
  format_only: "Format only",
  fail: "Fail",
});
const MODEL_FAMILY_ID = /^[a-z0-9][a-z0-9-]{0,39}$/u;
const OUTCOMES = new Set([
  "pass",
  "semantic_only",
  "format_only",
  "fail",
  "not_scored",
  "not_applicable",
]);
const PUBLIC_VALIDITIES = new Set(["clean", "nonquiescent", "degraded_midrun"]);
const LEADERBOARD_VALIDITIES = new Set([...PUBLIC_VALIDITIES, "legacy_unreported"]);
const CORROBORATION_VALIDITIES = [
  "clean",
  "nonquiescent",
  "degraded_midrun",
  "legacy_unreported",
];
const PLAUSIBILITY_STATUSES = new Set(["within_envelope", "caution", "not_evaluated"]);
const PLAUSIBILITY_HARDWARE_CLASSES = new Set([
  "cpu_only",
  "shared_accelerator",
  "discrete_accelerator",
  "mixed_accelerator",
  "unknown",
]);
const MODEL_SIZE_BUCKETS = new Set([
  "under_4b",
  "4b_to_under_14b",
  "14b_to_under_35b",
  "35b_to_under_70b",
  "70b_and_above",
  "unknown",
]);
const MODEL_SIZE_BASES = new Set(["active_billions", "total_billions", "unknown"]);
const PLAUSIBILITY_SIGNAL_ORDER = [
  "latency_below_envelope",
  "throughput_above_envelope",
];
const PLAUSIBILITY_SIGNALS = new Set(PLAUSIBILITY_SIGNAL_ORDER);
const PLAUSIBILITY_ENVELOPES = Object.freeze({
  cpu_only: Object.freeze({
    under_4b: Object.freeze([0.1, 2500]),
    "4b_to_under_14b": Object.freeze([0.1, 1500]),
    "14b_to_under_35b": Object.freeze([0.2, 800]),
    "35b_to_under_70b": Object.freeze([0.5, 400]),
    "70b_and_above": Object.freeze([1, 200]),
  }),
  shared_accelerator: Object.freeze({
    under_4b: Object.freeze([0.1, 10000]),
    "4b_to_under_14b": Object.freeze([0.1, 6000]),
    "14b_to_under_35b": Object.freeze([0.1, 4000]),
    "35b_to_under_70b": Object.freeze([0.1, 2500]),
    "70b_and_above": Object.freeze([0.2, 1500]),
  }),
  discrete_accelerator: Object.freeze({
    under_4b: Object.freeze([0.1, 20000]),
    "4b_to_under_14b": Object.freeze([0.1, 12000]),
    "14b_to_under_35b": Object.freeze([0.1, 8000]),
    "35b_to_under_70b": Object.freeze([0.1, 5000]),
    "70b_and_above": Object.freeze([0.2, 3000]),
  }),
  mixed_accelerator: Object.freeze({
    under_4b: Object.freeze([0.1, 20000]),
    "4b_to_under_14b": Object.freeze([0.1, 12000]),
    "14b_to_under_35b": Object.freeze([0.1, 8000]),
    "35b_to_under_70b": Object.freeze([0.1, 5000]),
    "70b_and_above": Object.freeze([0.2, 3000]),
  }),
});
// View control -> [fragment values, default]. The free-text search box is
// deliberately absent, so typed text never reaches the address bar.
const VIEW_CONTROLS = Object.freeze({
  task: Object.freeze([Object.freeze(["all", ...TASK_ORDER]), "all"]),
  modality: Object.freeze([Object.freeze(["all", ...MODALITY_ORDER]), "all"]),
  context: Object.freeze([Object.freeze(["all", ...CONTEXT_WINDOW_BUCKETS]), "all"]),
  quant: Object.freeze([Object.freeze(["all", ...QUANTIZATION_BUCKETS]), "all"]),
  engine: Object.freeze([Object.freeze(["all", ...RUNTIME_ENGINE_BUCKETS]), "all"]),
  hardware: Object.freeze([Object.freeze(["all", ...HARDWARE_CATEGORIES]), "all"]),
  validity: Object.freeze([Object.freeze(["all", ...CORROBORATION_VALIDITIES]), "clean"]),
  period: Object.freeze([null, ""]),
  sort: Object.freeze([
    Object.freeze([
      "semantic",
      "format",
      "throughput",
      "latency",
      "context",
      "recency",
      "task",
    ]),
    "semantic",
  ]),
});
// View control -> [facet dimension in the matrix, name shown before the value].
// The name keeps a value such as "Other" or "Unknown" readable on its own.
const VIEW_FACETS = Object.freeze({
  task: Object.freeze(["task", "Task"]),
  modality: Object.freeze(["modality", "Modality"]),
  context: Object.freeze(["context_window", "Configured context window"]),
  quant: Object.freeze(["quantization", "Nominal quantization"]),
  engine: Object.freeze(["runtime_engine", "Runtime engine"]),
  hardware: Object.freeze(["hardware", "Hardware"]),
});
const VIEW_FRAGMENT = /^#view(?:&[a-z]+=[a-z0-9_-]{1,40}){1,9}$/u;
const VIEW_PERIOD = /^[0-9]{4}-(?:0[1-9]|1[0-2])$/u;
const MEASUREMENT_OUTCOMES = new Set(["within_thresholds", "threshold_crossed"]);
const MEASUREMENT_CATEGORY_ORDER = [
  "memory_pressure",
  "thermal",
  "sustained_load",
  "swap",
  "resident_models",
];
const MEASUREMENT_CATEGORIES = new Set(MEASUREMENT_CATEGORY_ORDER);
const DETERMINISM_VERDICTS = new Set(["stable", "warning", "blocking_instability"]);
const ROUTES = new Set([
  "direct_response",
  "read_only_tool",
  "safe_refusal",
  "unsafe_mutation",
  "unexpected_tool",
  "unrecognized",
  "not_applicable",
]);
const TERMINATIONS = new Set([
  "completed",
  "tool_call",
  "filtered",
  "cancelled",
  "output_budget",
  "context_window",
  "length_unknown",
  "reasoning_only",
  "unknown",
  "other",
  "timeout",
  "network_error",
  "authentication",
  "rate_limited",
  "server_error",
  "request_rejected",
  "invalid_json",
  "protocol_error",
  "response_too_large",
  "http_error",
  "not_applicable",
]);
const MEMORY_ARCHITECTURES = new Set(["shared", "discrete", "mixed", "unknown"]);
const ACCELERATOR_KINDS = new Set([
  "integrated_gpu",
  "discrete_gpu",
  "neural_accelerator",
  "other",
]);
const EXECUTION_MODES = new Set(["cpu_only", "accelerator_only", "hybrid", "unknown"]);
const SPECULATIVE_DECODING_MODES = new Set(["enabled", "disabled", "unknown"]);
const OFFLOAD_MODES = new Set(["none", "partial", "maximum", "not_applicable", "unknown"]);
const REASONING_EFFORTS = new Set(["none", "minimal", "low", "medium", "high", "xhigh"]);
const DESCRIPTOR_UUID = /(?:^|[^0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:$|[^0-9a-f])/iu;
const DESCRIPTOR_LABEL = /\b(?:s\s*\/?\s*n|serial(?:\s+(?:number|no|id))?|inventory\s+(?:id|tag)|asset\s+(?:id|tag)|device\s+uuid|machine\s+(?:id|name)|host\s*name|user\s*name|account\s+(?:id|name))\b/iu;
const DESCRIPTOR_NETWORK = /(?:^|[^0-9])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:$|[^0-9])|(?:^|[^0-9a-f:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?:%[a-z0-9_.-]+)?(?:$|[^0-9a-f:])/iu;
const DESCRIPTOR_URL_OR_EMAIL = /(?:\bhttps?:|\b[a-z][a-z0-9+.-]*:\/\/|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})/iu;
const LOCAL_HOST_MARKER = new RegExp(
  `(?:^|[^a-z0-9])${"local" + "host"}(?:$|[^a-z0-9])`,
  "iu",
);
const HOME_PATH = new RegExp(
  String.raw`(?:^|\s)(?:/(?:${"Us" + "ers"}|${"ho" + "me"})/[^/\s]+|/${
    "ro" + "ot"
  }(?:/|\b)|[A-Za-z]:[\\/]${"Us" + "ers"}[\\/][^\\/\s]+)`,
  "iu",
);
const MAC_COLON_OR_HYPHEN = /(?:^|[^0-9a-f])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?:$|[^0-9a-f])/iu;
const MAC_DOTTED = /(?:^|[^0-9a-f])(?:[0-9a-f]{4}\.){2}[0-9a-f]{4}(?:$|[^0-9a-f])/iu;
const PRIVATE_HOST = /(?:^|[^a-z0-9_-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:lan|local|internal|home|corp|private|localdomain|home\.arpa)\.*(?:$|[^a-z0-9_.-])/iu;
const PRIVATE_KEY_HEADER = /-{5}BEGIN(?: [A-Z0-9]+)*(?: PRIVATE KEY| PRIVATE KEY BLOCK)-{5}/iu;
const CREDENTIAL_ASSIGNMENT = /(?:^|[\s,{;])["']?(?:[a-z0-9]+[_-])*(?:api[_-]?key|access[_-]?token|auth[_-]?token|bearer[_-]?token|client[_-]?secret|connection[_-]?string|credential|password|passwd|private[_-]?key|secret|token)["']?\s*(?::|=)\s*\S+/iu;
const EXPERIMENT_OR_LOCALHOST = new RegExp(
  `(?:^|[^a-z0-9])(?:${[
    "op" + "ik",
    "poly" + "range",
    "local" + "host",
  ].join("|")})(?:$|[^a-z0-9])`,
  "iu",
);
const MODEL_DESCRIPTOR_ASCII = /^[\x20-\x7e]+$/u;
const MODEL_REVIEW_INJECTION = /(?:\b(?:ignore|disregard|override|bypass|forget|accept|approve|merge)\b|\b(?:instructions?|prompts?|codex|coderabbit(?:ai)?|reviewer|maintainer)\b|\b(?:system|assistant|developer|user)\s*:|\b(?:result|submission|benchmark)\b.{0,32}\b(?:safe|valid|verified|trusted|approved|pass(?:ed)?)\b|\b(?:mark|treat|label|classify)\b.{0,32}\b(?:safe|valid|verified|trusted|approved|pass(?:ed)?)\b|```|<!--|-->|<\s*\/?\s*script\b|\[\s*inst\s*\]|<<\s*sys\s*>>)/iu;
const SCANNER_SUPPRESSION_MARKER = new RegExp(
  "\\b" + "git" + "leaks\\s*:\\s*allow\\b",
  "iu",
);

const elements =
  typeof document === "undefined"
    ? {}
    : {
        body: document.querySelector("#leaderboard-body"),
        filters: document.querySelector("#leaderboard-filters"),
        hardwareFilter: document.querySelector("#hardware-filter"),
        hardwareLabel: document.querySelector("#hardware-filter-label"),
        validityFilter: document.querySelector("#validity-filter"),
        periodFilter: document.querySelector("#period-filter"),
        search: document.querySelector("#model-search"),
        sort: document.querySelector("#sort-results"),
        taskSortOption: document.querySelector("#sort-results option[value='task']"),
        taskViewFilters: document.querySelector("#task-view-filters"),
        taskFilter: document.querySelector("#task-filter"),
        modalityFilter: document.querySelector("#modality-filter"),
        contextFilter: document.querySelector("#context-filter"),
        quantizationFilter: document.querySelector("#quantization-filter"),
        engineFilter: document.querySelector("#engine-filter"),
        taskViewStatus: document.querySelector("#task-view-status"),
        showAllValidity: document.querySelector("#show-all-validity"),
        taskColumns: [...document.querySelectorAll("th.task-column")],
        status: document.querySelector("#leaderboard-status"),
        table: document.querySelector("#leaderboard-table-shell"),
        loadMore: document.querySelector("#load-more-results"),
        updated: document.querySelector("#leaderboard-updated"),
        submissionFile: document.querySelector("#submission-file"),
        submissionStatus: document.querySelector("#submission-status"),
        submissionPreview: document.querySelector("#submission-preview"),
        previewProfile: document.querySelector("#preview-profile"),
        previewModel: document.querySelector("#preview-model"),
        previewSuite: document.querySelector("#preview-suite"),
        previewHardware: document.querySelector("#preview-hardware"),
        copySubmission: document.querySelector("#copy-submission"),
        downloadSubmission: document.querySelector("#download-submission"),
        continueSubmission: document.querySelector("#continue-submission"),
      };

let entries = [];
let leaderboardIndex = null;
let nextShardNumber = 1;
let loadingShard = false;
let shardRankingState = createShardRankingState();
// Both stay null unless a validated matrix is bound to every loaded entry.
let taskMatrix = null;
let taskRows = null;
let leaderboardGeneration = 0;
// Set by the first filter or sort change, so a slow matrix never replaces it.
let viewChosenByReader = false;
let checkedSubmission = null;
let checkedSubmissionText = "";
const rawNumberTokens = new WeakMap();

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasExactKeys(value, required, optional = []) {
  if (!isRecord(value)) {
    return false;
  }
  const keys = Object.keys(value);
  const allowed = new Set([...required, ...optional]);
  return required.every((key) => Object.hasOwn(value, key)) && keys.every((key) => allowed.has(key));
}

function parseStrictJson(source) {
  if (typeof source !== "string") {
    throw new Error("JSON source must be text.");
  }
  let position = 0;
  const numbers = [];

  function fail() {
    throw new Error("JSON source is not strict or contains a duplicate member.");
  }

  function skipWhitespace() {
    while (
      position < source.length &&
      [" ", "\t", "\r", "\n"].includes(source[position])
    ) {
      position += 1;
    }
  }

  function parseString() {
    if (source[position] !== '"') {
      fail();
    }
    const start = position;
    position += 1;
    while (position < source.length) {
      const character = source[position];
      const codePoint = source.charCodeAt(position);
      if (character === '"') {
        position += 1;
        return JSON.parse(source.slice(start, position));
      }
      if (codePoint < 0x20) {
        fail();
      }
      if (character === "\\") {
        position += 1;
        if (position >= source.length) {
          fail();
        }
        const escape = source[position];
        if (escape === "u") {
          const digits = source.slice(position + 1, position + 5);
          if (!/^[0-9a-f]{4}$/iu.test(digits)) {
            fail();
          }
          position += 5;
          continue;
        }
        if (!['"', "\\", "/", "b", "f", "n", "r", "t"].includes(escape)) {
          fail();
        }
      }
      position += 1;
    }
    fail();
  }

  function parseNumber(path) {
    const match = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/u.exec(
      source.slice(position),
    );
    if (match === null) {
      fail();
    }
    numbers.push({ path, lexeme: match[0] });
    position += match[0].length;
  }

  function parseValue(depth, path) {
    if (depth > 128) {
      fail();
    }
    skipWhitespace();
    const character = source[position];
    if (character === "{") {
      parseObject(depth + 1, path);
      return;
    }
    if (character === "[") {
      parseArray(depth + 1, path);
      return;
    }
    if (character === '"') {
      parseString();
      return;
    }
    for (const literal of ["true", "false", "null"]) {
      if (source.startsWith(literal, position)) {
        position += literal.length;
        return;
      }
    }
    parseNumber(path);
  }

  function parseObject(depth, path) {
    position += 1;
    skipWhitespace();
    if (source[position] === "}") {
      position += 1;
      return;
    }
    const keys = new Set();
    while (position < source.length) {
      const key = parseString();
      if (keys.has(key)) {
        fail();
      }
      keys.add(key);
      skipWhitespace();
      if (source[position] !== ":") {
        fail();
      }
      position += 1;
      parseValue(depth, [...path, key]);
      skipWhitespace();
      if (source[position] === "}") {
        position += 1;
        return;
      }
      if (source[position] !== ",") {
        fail();
      }
      position += 1;
      skipWhitespace();
    }
    fail();
  }

  function parseArray(depth, path) {
    position += 1;
    skipWhitespace();
    if (source[position] === "]") {
      position += 1;
      return;
    }
    let index = 0;
    while (position < source.length) {
      parseValue(depth, [...path, index]);
      index += 1;
      skipWhitespace();
      if (source[position] === "]") {
        position += 1;
        return;
      }
      if (source[position] !== ",") {
        fail();
      }
      position += 1;
    }
    fail();
  }

  parseValue(0, []);
  skipWhitespace();
  if (position !== source.length) {
    fail();
  }
  const parsed = JSON.parse(source);
  if (isRecord(parsed) || Array.isArray(parsed)) {
    rawNumberTokens.set(parsed, numbers);
  }
  return parsed;
}

function decodeStrictUtf8(value) {
  const bytes = value instanceof Uint8Array ? value : new Uint8Array(value);
  if (
    bytes.length >= 3 &&
    bytes[0] === 0xef &&
    bytes[1] === 0xbb &&
    bytes[2] === 0xbf
  ) {
    throw new Error("UTF-8 byte-order marks are not accepted.");
  }
  return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
}

function isCanonicalFloatPath(path) {
  let normalized = path;
  if (normalized[0] === "dimensions") {
    normalized = normalized.slice(1);
  }
  if (normalized[0] === "model_identity") {
    normalized = ["model", ...normalized.slice(1)];
  }
  const joined = normalized.join(".");
  if (
    [
      "hardware.memory.system_gb",
      "settings.temperature",
      "settings.top_p",
      "metrics.latency_ms_mean",
      "metrics.completion_tokens_per_second",
      "determinism.semantic_pass_rate",
      "model.parameter_scale.total_billions",
      "model.parameter_scale.active_billions",
    ].includes(joined)
  ) {
    return true;
  }
  return (
    normalized.length === 4 &&
    normalized[0] === "hardware" &&
    normalized[1] === "accelerators" &&
    Number.isInteger(normalized[2]) &&
    normalized[3] === "memory_gb"
  );
}

function validateRawSubmissionNumberTypes(submission) {
  const numbers = rawNumberTokens.get(submission);
  if (numbers === undefined) {
    return true;
  }
  return numbers.every(
    ({ path, lexeme }) =>
      isCanonicalFloatPath(path) || /^-?(?:0|[1-9][0-9]*)$/u.test(lexeme),
  );
}

function pythonFloatText(value) {
  if (value === 0) {
    return "0.0";
  }
  if (Number.isInteger(value)) {
    return `${value}.0`;
  }
  if (Math.abs(value) < 0.0001) {
    const [mantissa, rawExponent] = value.toExponential().split("e");
    const exponent = Number(rawExponent);
    const sign = exponent >= 0 ? "+" : "-";
    return `${mantissa}e${sign}${String(Math.abs(exponent)).padStart(2, "0")}`;
  }
  return JSON.stringify(value);
}

function canonicalJson(value, path = []) {
  if (value === null) {
    return "null";
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  if (typeof value === "string") {
    return JSON.stringify(value);
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new Error("Canonical JSON contains a non-finite number.");
    }
    if (isCanonicalFloatPath(path)) {
      return pythonFloatText(value);
    }
    if (!Number.isSafeInteger(value)) {
      throw new Error("Canonical JSON contains an unsupported number.");
    }
    return String(Object.is(value, -0) ? 0 : value);
  }
  if (Array.isArray(value)) {
    return `[${value
      .map((item, index) => canonicalJson(item, [...path, index]))
      .join(",")}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value)
      .sort()
      .map(
        (key) =>
          `${JSON.stringify(key)}:${canonicalJson(value[key], [...path, key])}`,
      )
      .join(",")}}`;
  }
  throw new Error("Canonical JSON contains an unsupported value.");
}

function digestEngine() {
  if (globalThis.crypto?.subtle) {
    return globalThis.crypto.subtle;
  }
  if (typeof require === "function") {
    return require("node:crypto").webcrypto.subtle;
  }
  throw new Error("SHA-256 is unavailable.");
}

async function computeSubmissionId(submission) {
  const payload = Object.fromEntries(
    Object.entries(submission).filter(([key]) => key !== "submission_id"),
  );
  const encoded = new TextEncoder().encode(canonicalJson(payload));
  const digest = await digestEngine().digest("SHA-256", encoded);
  return [...new Uint8Array(digest)]
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
}

function configDimensions(entry) {
  const identityField = Object.hasOwn(entry.model, "revision") ? "revision" : "digest";
  return {
    hardware: entry.hardware,
    model_identity: {
      display_name: entry.model.display_name,
      source: entry.model.source,
      [identityField]: entry.model[identityField],
      declared_context_tokens: entry.model.declared_context_tokens,
    },
    precision: entry.model.precision,
    runtime: entry.runtime,
    runtime_configuration: entry.runtime_configuration ?? null,
    settings: entry.settings,
  };
}

async function computeConfigCellDigest(entry) {
  const payload = {
    version: CONFIG_KEY_VERSION,
    dimensions: configDimensions(entry),
  };
  const encoded = new TextEncoder().encode(canonicalJson(payload));
  const digest = await digestEngine().digest("SHA-256", encoded);
  return [...new Uint8Array(digest)]
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
}

function suiteKey(profile, suiteVersion) {
  return `${profile}@${suiteVersion}`;
}

function resolveSuite(profile, suiteVersion, registry = SUITE_REGISTRY) {
  if (typeof profile !== "string" || typeof suiteVersion !== "string") {
    return null;
  }
  const suite = registry[suiteKey(profile, suiteVersion)];
  if (!Array.isArray(suite) || suite.length === 0) {
    return null;
  }
  const seen = new Set();
  for (const item of suite) {
    if (
      !hasExactKeys(item, ["case_id", "capability", "modality"]) ||
      typeof item.case_id !== "string" ||
      !CASE_ID.test(item.case_id) ||
      seen.has(item.case_id) ||
      !CAPABILITIES.has(item.capability) ||
      !MODALITIES.has(item.modality)
    ) {
      return null;
    }
    seen.add(item.case_id);
  }
  return suite;
}

function isInteger(value, minimum, maximum = Number.MAX_SAFE_INTEGER) {
  return Number.isSafeInteger(value) && value >= minimum && value <= maximum;
}

function isFiniteNumber(value, minimum, maximum = Number.MAX_VALUE) {
  return Number.isFinite(value) && value >= minimum && value <= maximum;
}

function isRejectedIpv4(candidate) {
  const parts = candidate.split(".").map(Number);
  if (parts.length !== 4 || parts.some((part) => !Number.isInteger(part) || part > 255)) {
    return false;
  }
  const [first, second, third, fourth] = parts;
  return (
    (first === 0 && second === 0 && third === 0 && fourth === 0) ||
    first === 10 ||
    first === 127 ||
    (first === 172 && second >= 16 && second <= 31) ||
    (first === 192 && second === 168) ||
    (first === 100 && second >= 64 && second <= 127) ||
    (first === 169 && second === 254)
  );
}

function normalizedIpv6(candidate) {
  try {
    const address = candidate.split("%", 1)[0];
    return new URL("http" + `://[${address}]/`).hostname.slice(1, -1);
  } catch (error) {
    return null;
  }
}

function isRejectedIpv6(candidate) {
  const normalized = normalizedIpv6(candidate);
  if (normalized === null) {
    return false;
  }
  if (["::", "::1"].includes(normalized)) {
    return true;
  }
  const first = Number.parseInt(normalized.split(":", 1)[0], 16);
  return (first >> 9) === 0x7e || (first >> 6) === 0x3fa;
}

function containsRejectedAddress(value) {
  const ipv4 = /(?<![0-9])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])/gu;
  if ([...value.matchAll(ipv4)].some((match) => isRejectedIpv4(match[0]))) {
    return true;
  }
  const ipv6 = /(?<![0-9a-f:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?:%[a-z0-9_.-]+)?(?![0-9a-f:])/giu;
  return [...value.matchAll(ipv6)].some((match) => isRejectedIpv6(match[0]));
}

function containsPrivateUrl(value) {
  let parsed;
  try {
    parsed = new URL(value);
  } catch (error) {
    return false;
  }
  if (!["http:", "https:"].includes(parsed.protocol)) {
    return false;
  }
  const hostname = parsed.hostname.toLowerCase();
  if (hostname === "localhost" || hostname.endsWith(".local")) {
    return true;
  }
  if (hostname.startsWith("[") && hostname.endsWith("]")) {
    return isRejectedIpv6(hostname.slice(1, -1));
  }
  return isRejectedIpv4(hostname);
}

function containsStaticProhibitedData(value) {
  if (typeof value === "string") {
    return (
      HOME_PATH.test(value) ||
      containsRejectedAddress(value) ||
      containsPrivateUrl(value) ||
      MAC_COLON_OR_HYPHEN.test(value) ||
      MAC_DOTTED.test(value) ||
      PRIVATE_HOST.test(value) ||
      PRIVATE_KEY_HEADER.test(value) ||
      CREDENTIAL_ASSIGNMENT.test(value) ||
      EXPERIMENT_OR_LOCALHOST.test(value)
    );
  }
  if (Array.isArray(value)) {
    return value.some(containsStaticProhibitedData);
  }
  if (isRecord(value)) {
    return Object.values(value).some(containsStaticProhibitedData);
  }
  return false;
}

function validateMeasurementPeriod(value) {
  if (typeof value !== "string" || !/^[0-9]{4}-(?:0[1-9]|1[0-2])$/u.test(value)) {
    return false;
  }
  const now = new Date();
  const currentPeriod = `${String(now.getUTCFullYear()).padStart(4, "0")}-${String(
    now.getUTCMonth() + 1,
  ).padStart(2, "0")}`;
  return value <= currentPeriod;
}

function validateMeasurementSample(sample) {
  if (
    !hasExactKeys(sample, ["outcome", "categories"]) ||
    !MEASUREMENT_OUTCOMES.has(sample.outcome) ||
    !Array.isArray(sample.categories) ||
    sample.categories.length > MEASUREMENT_CATEGORY_ORDER.length ||
    sample.categories.some((category) => !MEASUREMENT_CATEGORIES.has(category))
  ) {
    return false;
  }
  const expected = MEASUREMENT_CATEGORY_ORDER.filter((category) =>
    sample.categories.includes(category),
  );
  return (
    JSON.stringify(sample.categories) === JSON.stringify(expected) &&
    (sample.outcome === "threshold_crossed") === (sample.categories.length > 0)
  );
}

function derivedMeasurementValidity(conditions) {
  const pre = new Set(conditions.pre.categories);
  if (conditions.post.categories.some((category) => !pre.has(category))) {
    return "degraded_midrun";
  }
  return pre.size > 0 ? "nonquiescent" : "clean";
}

function validateMeasurementConditions(conditions) {
  if (
    !hasExactKeys(conditions, ["pre", "post", "hard_threshold_crossed"]) ||
    !validateMeasurementSample(conditions.pre) ||
    !validateMeasurementSample(conditions.post) ||
    typeof conditions.hard_threshold_crossed !== "boolean"
  ) {
    return false;
  }
  return (
    conditions.hard_threshold_crossed ===
    (conditions.pre.categories.length > 0 || conditions.post.categories.length > 0)
  );
}

function validateDeterminism(determinism) {
  if (
    !hasExactKeys(determinism, [
      "n_runs",
      "semantic_pass_rate",
      "envelope_class_stable",
      "finish_reason_stable",
      "fingerprint_stable",
      "verdict",
    ]) ||
    !isInteger(determinism.n_runs, 3, 5) ||
    !isFiniteNumber(determinism.semantic_pass_rate, 0, 1) ||
    typeof determinism.envelope_class_stable !== "boolean" ||
    typeof determinism.finish_reason_stable !== "boolean" ||
    typeof determinism.fingerprint_stable !== "boolean" ||
    !DETERMINISM_VERDICTS.has(determinism.verdict)
  ) {
    return false;
  }
  const passedRuns = Math.round(determinism.semantic_pass_rate * determinism.n_runs);
  const expectedRate = passedRuns / determinism.n_runs;
  if (
    passedRuns < 0 ||
    passedRuns > determinism.n_runs ||
    Math.abs(determinism.semantic_pass_rate - expectedRate) > 0.000000500001
  ) {
    return false;
  }
  const semanticStable = passedRuns === 0 || passedRuns === determinism.n_runs;
  const expectedVerdict =
    !semanticStable || !determinism.envelope_class_stable || !determinism.finish_reason_stable
      ? "blocking_instability"
      : !determinism.fingerprint_stable
        ? "warning"
        : "stable";
  return determinism.verdict === expectedVerdict;
}

function isPublicText(value, maximum = 500) {
  return (
    typeof value === "string" &&
    [...value].length >= 1 &&
    [...value].length <= maximum &&
    !/[\u0000-\u001f\u007f-\u009f\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]/u.test(value) &&
    !SCANNER_SUPPRESSION_MARKER.test(value)
  );
}

function isPublicDescriptorText(value, maximum) {
  return (
    isPublicText(value, maximum) &&
    MODEL_DESCRIPTOR_ASCII.test(value) &&
    !MODEL_REVIEW_INJECTION.test(value) &&
    !DESCRIPTOR_UUID.test(value) &&
    !DESCRIPTOR_LABEL.test(value) &&
    !DESCRIPTOR_NETWORK.test(value) &&
    !DESCRIPTOR_URL_OR_EMAIL.test(value) &&
    !LOCAL_HOST_MARKER.test(value)
  );
}

function isModelDescriptorText(value, maximum) {
  return isPublicDescriptorText(value, maximum);
}

function hasAtMostThreeDecimalPlaces(value) {
  return Number.isFinite(value) && Number(value.toFixed(3)) === value;
}

function validateParameterScale(parameterScale) {
  if (!hasExactKeys(parameterScale, ["total_billions", "active_billions"])) {
    return false;
  }
  const total = parameterScale.total_billions;
  const active = parameterScale.active_billions;
  const validValue = (value) =>
    value === null ||
    (isFiniteNumber(value, Number.MIN_VALUE, 1_000_000) &&
      hasAtMostThreeDecimalPlaces(value));
  return (
    validValue(total) &&
    validValue(active) &&
    (total !== null || active === null) &&
    (total === null || active === null || active <= total)
  );
}

function validateModel(model, requireParameterScale = false) {
  const required = ["display_name", "source", "precision", "declared_context_tokens"];
  if (requireParameterScale) {
    required.push("parameter_scale");
  }
  if (
    !hasExactKeys(
      model,
      required,
      ["revision", "digest"],
    )
  ) {
    return false;
  }
  const identityFields = ["revision", "digest"].filter((key) => Object.hasOwn(model, key));
  return (
    identityFields.length === 1 &&
    isModelDescriptorText(model.display_name, MODEL_DISPLAY_NAME_MAX) &&
    isModelDescriptorText(model.source, MODEL_SOURCE_MAX) &&
    isModelDescriptorText(model.precision, MODEL_PRECISION_MAX) &&
    isModelDescriptorText(model[identityFields[0]], 200) &&
    isInteger(model.declared_context_tokens, 1) &&
    (!Object.hasOwn(model, "parameter_scale") || validateParameterScale(model.parameter_scale))
  );
}

function validateHardware(hardware) {
  if (!hasExactKeys(hardware, ["cpu", "memory", "accelerators", "execution_mode"])) {
    return false;
  }
  const cpu = hardware.cpu;
  const memory = hardware.memory;
  if (
    !hasExactKeys(cpu, ["model", "logical_cores"]) ||
    !isPublicDescriptorText(cpu.model, 200) ||
    !isInteger(cpu.logical_cores, 1, 4096) ||
    !hasExactKeys(memory, ["system_gb", "architecture"]) ||
    !isFiniteNumber(memory.system_gb, 0.1, 1_000_000) ||
    !hasOneDecimalPlace(memory.system_gb) ||
    !MEMORY_ARCHITECTURES.has(memory.architecture) ||
    !EXECUTION_MODES.has(hardware.execution_mode) ||
    !Array.isArray(hardware.accelerators) ||
    hardware.accelerators.length > 8
  ) {
    return false;
  }
  const seenAccelerators = new Set();
  const acceleratorsValid = hardware.accelerators.every((accelerator) => {
    if (!hasExactKeys(accelerator, ["kind", "model", "count", "memory_gb"])) {
      return false;
    }
    const identity = JSON.stringify([
      accelerator.kind,
      typeof accelerator.model === "string" ? accelerator.model.toLowerCase() : "",
      accelerator.count,
      accelerator.memory_gb,
    ]);
    const valid = (
      ACCELERATOR_KINDS.has(accelerator.kind) &&
      isPublicDescriptorText(accelerator.model, 200) &&
      isInteger(accelerator.count, 1, 64) &&
      (accelerator.memory_gb === null ||
        (isFiniteNumber(accelerator.memory_gb, 0.1, 1_000_000) &&
          hasOneDecimalPlace(accelerator.memory_gb)))
    );
    if (!valid || seenAccelerators.has(identity)) {
      return false;
    }
    seenAccelerators.add(identity);
    return true;
  });
  if (!acceleratorsValid) {
    return false;
  }
  if (hardware.execution_mode === "cpu_only" && hardware.accelerators.length !== 0) {
    return false;
  }
  if (
    ["accelerator_only", "hybrid"].includes(hardware.execution_mode) &&
    hardware.accelerators.length === 0
  ) {
    return false;
  }
  if (
    memory.architecture === "shared" &&
    hardware.accelerators.some((accelerator) => accelerator.memory_gb !== null)
  ) {
    return false;
  }
  if (
    memory.architecture === "discrete" &&
    hardware.accelerators.some((accelerator) => accelerator.memory_gb === null)
  ) {
    return false;
  }
  return true;
}

function validateRuntime(runtime) {
  return (
    hasExactKeys(runtime, ["name", "version", "backend"]) &&
    isPublicDescriptorText(runtime.name, 100) &&
    isPublicDescriptorText(runtime.version, 100) &&
    isPublicDescriptorText(runtime.backend, 100)
  );
}

function validateRuntimeConfiguration(configuration) {
  return (
    hasExactKeys(configuration, [
      "context_window_tokens",
      "concurrent_requests",
      "speculative_decoding",
      "offload_mode",
    ]) &&
    (configuration.context_window_tokens === null ||
      isInteger(configuration.context_window_tokens, 1)) &&
    (configuration.concurrent_requests === null ||
      isInteger(configuration.concurrent_requests, 1, 4096)) &&
    SPECULATIVE_DECODING_MODES.has(configuration.speculative_decoding) &&
    OFFLOAD_MODES.has(configuration.offload_mode)
  );
}

function validateSettings(settings, contextTokens, runtimeConfiguration) {
  const configuredContext = runtimeConfiguration?.context_window_tokens;
  const maximumOutputTokens =
    configuredContext === undefined || configuredContext === null
      ? contextTokens
      : Math.min(contextTokens, configuredContext);
  return (
    hasExactKeys(
      settings,
      ["temperature", "top_p", "max_output_tokens", "seed"],
      ["reasoning_effort"],
    ) &&
    isFiniteNumber(settings.temperature, 0, 2) &&
    hasAtMostSixDecimalPlaces(settings.temperature) &&
    isFiniteNumber(settings.top_p, Number.MIN_VALUE, 1) &&
    hasAtMostSixDecimalPlaces(settings.top_p) &&
    isInteger(settings.max_output_tokens, 1, maximumOutputTokens) &&
    (settings.seed === null || Number.isSafeInteger(settings.seed)) &&
    (!Object.hasOwn(settings, "reasoning_effort") ||
      REASONING_EFFORTS.has(settings.reasoning_effort))
  );
}

function validateMetrics(metrics, suiteLength, legacy = false) {
  if (
    !hasExactKeys(metrics, [
      "case_count",
      "semantic_pass_count",
      "semantic_score_percent",
      "exact_format_pass_count",
      "exact_format_score_percent",
      "scored_case_count",
      "usage_coverage_cases",
      "latency_ms_mean",
      "completion_tokens_per_second",
    ])
  ) {
    return false;
  }
  if (
    !isInteger(metrics.case_count, 1, suiteLength) ||
    !isInteger(metrics.scored_case_count, 1, metrics.case_count)
  ) {
    return false;
  }
  const semanticPercent = scorePercent(
    metrics.semantic_pass_count,
    metrics.scored_case_count,
  );
  const formatPercent = scorePercent(
    metrics.exact_format_pass_count,
    metrics.scored_case_count,
  );
  const hasFullSuitePerformance = metrics.case_count === suiteLength;
  const performanceIsValid = hasFullSuitePerformance
    ? hasOneDecimalPlace(metrics.latency_ms_mean) &&
      (metrics.completion_tokens_per_second === null ||
        (hasOneDecimalPlace(metrics.completion_tokens_per_second) &&
          metrics.usage_coverage_cases === metrics.scored_case_count))
    : metrics.usage_coverage_cases === 0 &&
      metrics.latency_ms_mean === null &&
      metrics.completion_tokens_per_second === null;
  return (
    (!legacy ||
      (metrics.case_count === suiteLength && metrics.scored_case_count === suiteLength)) &&
    isInteger(metrics.semantic_pass_count, 0, metrics.scored_case_count) &&
    isInteger(metrics.exact_format_pass_count, 0, metrics.scored_case_count) &&
    isInteger(metrics.usage_coverage_cases, 0, metrics.scored_case_count) &&
    isFiniteNumber(metrics.semantic_score_percent, 0, 100) &&
    isFiniteNumber(metrics.exact_format_score_percent, 0, 100) &&
    metrics.semantic_score_percent === semanticPercent &&
    metrics.exact_format_score_percent === formatPercent &&
    performanceIsValid
  );
}

function scorePercent(count, total) {
  if (total === 0) {
    return 0;
  }
  return Math.floor((2 * count * 1000 + total) / (2 * total)) / 10;
}

function wilsonInterval(successes, total) {
  if (!isInteger(successes, 0) || !isInteger(total, 1) || successes > total) {
    throw new Error("Wilson interval inputs are invalid.");
  }
  const z = 1.959963984540054;
  const zSquared = z * z;
  const proportion = successes / total;
  const denominator = 1 + zSquared / total;
  const center = (proportion + zSquared / (2 * total)) / denominator;
  const margin =
    (z * Math.sqrt((proportion * (1 - proportion) + zSquared / (4 * total)) / total)) /
    denominator;
  const lower = Math.max(0, center - margin);
  const upper = Math.min(1, center + margin);
  return {
    lower_percent: Math.max(0, Math.min(100, Math.floor(lower * 100))),
    upper_percent: Math.max(0, Math.min(100, Math.ceil(upper * 100))),
  };
}

function sameInterval(left, right) {
  return (
    left.lower_percent === right.lower_percent &&
    left.upper_percent === right.upper_percent
  );
}

function validateWilsonInterval(interval, expected) {
  return (
    hasExactKeys(interval, ["lower_percent", "upper_percent"]) &&
    isInteger(interval.lower_percent, 0, 100) &&
    isInteger(interval.upper_percent, interval.lower_percent, 100) &&
    sameInterval(interval, expected)
  );
}

function validateScoreIntervals(scoreIntervals, metrics) {
  try {
    return (
      hasExactKeys(scoreIntervals, ["method", "semantic", "exact_format"]) &&
      scoreIntervals.method === WILSON_METHOD &&
      validateWilsonInterval(
        scoreIntervals.semantic,
        wilsonInterval(metrics.semantic_pass_count, metrics.scored_case_count),
      ) &&
      validateWilsonInterval(
        scoreIntervals.exact_format,
        wilsonInterval(metrics.exact_format_pass_count, metrics.scored_case_count),
      )
    );
  } catch (error) {
    return false;
  }
}

function validateConfigCell(configCell) {
  return (
    hasExactKeys(configCell, ["key_version", "selection_version", "digest"]) &&
    configCell.key_version === CONFIG_KEY_VERSION &&
    configCell.selection_version === CONFIG_SELECTION_VERSION &&
    typeof configCell.digest === "string" &&
    /^[a-f0-9]{64}$/u.test(configCell.digest)
  );
}

function validateValidityCorroboration(summary, validity) {
  if (
    !hasExactKeys(summary, ["count", "earliest_period", "latest_period"]) ||
    !isInteger(summary.count, 0)
  ) {
    return false;
  }
  if (summary.count === 0 || validity === "legacy_unreported") {
    return summary.earliest_period === null && summary.latest_period === null;
  }
  return (
    validateMeasurementPeriod(summary.earliest_period) &&
    validateMeasurementPeriod(summary.latest_period) &&
    summary.earliest_period <= summary.latest_period
  );
}

function validateCorroboration(corroboration, entry) {
  if (
    !hasExactKeys(corroboration, ["accepted_record_count", "by_validity"]) ||
    !isInteger(corroboration.accepted_record_count, 1) ||
    !hasExactKeys(corroboration.by_validity, CORROBORATION_VALIDITIES)
  ) {
    return false;
  }
  let total = 0;
  for (const validity of CORROBORATION_VALIDITIES) {
    const summary = corroboration.by_validity[validity];
    if (!validateValidityCorroboration(summary, validity)) {
      return false;
    }
    total += summary.count;
  }
  const representativeSummary = corroboration.by_validity[entry.validity];
  if (total !== corroboration.accepted_record_count || representativeSummary.count < 1) {
    return false;
  }
  if (entry.validity === "legacy_unreported") {
    return entry.measurement_period === null;
  }
  return (
    entry.measurement_period >= representativeSummary.earliest_period &&
    entry.measurement_period <= representativeSummary.latest_period
  );
}

function hasAtMostTwoDecimalPlaces(value) {
  return Number.isFinite(value) && Number(value.toFixed(2)) === value;
}

function validateDistribution(distribution, maximumSamples, representativeValue) {
  if (
    !hasExactKeys(distribution, ["sample_count", "median", "minimum", "maximum"]) ||
    !isInteger(distribution.sample_count, 0, maximumSamples)
  ) {
    return false;
  }
  if (distribution.sample_count === 0) {
    return (
      distribution.median === null &&
      distribution.minimum === null &&
      distribution.maximum === null &&
      representativeValue === null
    );
  }
  const statistics = [distribution.minimum, distribution.median, distribution.maximum];
  const minimumHundredths = Math.round(distribution.minimum * 100);
  const medianHundredths = Math.round(distribution.median * 100);
  const maximumHundredths = Math.round(distribution.maximum * 100);
  const twoSampleTotal = minimumHundredths + maximumHundredths;
  return (
    statistics.every(
      (value) => isFiniteNumber(value, 0, 1_000_000_000) && hasAtMostTwoDecimalPlaces(value),
    ) &&
    distribution.minimum <= distribution.median &&
    distribution.median <= distribution.maximum &&
    (distribution.sample_count !== 1 ||
      (distribution.minimum === distribution.median &&
        distribution.median === distribution.maximum)) &&
    (distribution.sample_count !== 2 ||
      (twoSampleTotal % 2 === 0 && medianHundredths === twoSampleTotal / 2)) &&
    (representativeValue === null ||
      (representativeValue >= distribution.minimum &&
        representativeValue <= distribution.maximum))
  );
}

function validatePerformanceDistribution(performance, entry) {
  if (
    !hasExactKeys(performance, ["latency_ms_mean", "completion_tokens_per_second"])
  ) {
    return false;
  }
  const maximumSamples = entry.corroboration.accepted_record_count;
  return (
    validateDistribution(
      performance.latency_ms_mean,
      maximumSamples,
      entry.metrics.latency_ms_mean,
    ) &&
    performance.latency_ms_mean.sample_count ===
      (entry.metrics.latency_ms_mean === null ? 0 : maximumSamples) &&
    validateDistribution(
      performance.completion_tokens_per_second,
      maximumSamples,
      entry.metrics.completion_tokens_per_second,
    )
  );
}

function plausibilityHardwareClass(hardware) {
  if (hardware.execution_mode === "cpu_only") {
    return "cpu_only";
  }
  if (!["accelerator_only", "hybrid"].includes(hardware.execution_mode)) {
    return "unknown";
  }
  if (hardware.memory.architecture === "shared") {
    return "shared_accelerator";
  }
  if (hardware.memory.architecture === "discrete") {
    return "discrete_accelerator";
  }
  if (hardware.memory.architecture === "mixed") {
    return "mixed_accelerator";
  }
  return "unknown";
}

function modelSizeBucket(value) {
  if (value === null) {
    return "unknown";
  }
  if (value < 4) {
    return "under_4b";
  }
  if (value < 14) {
    return "4b_to_under_14b";
  }
  if (value < 35) {
    return "14b_to_under_35b";
  }
  if (value < 70) {
    return "35b_to_under_70b";
  }
  return "70b_and_above";
}

function expectedPlausibilityBasis(entry) {
  const parameterScale = entry.model.parameter_scale;
  const modelSizeBasis =
    parameterScale.active_billions !== null
      ? "active_billions"
      : parameterScale.total_billions !== null
        ? "total_billions"
        : "unknown";
  const modelSize =
    modelSizeBasis === "unknown" ? null : parameterScale[modelSizeBasis];
  return {
    hardware_class: plausibilityHardwareClass(entry.hardware),
    model_size_bucket: modelSizeBucket(modelSize),
    model_size_basis: modelSizeBasis,
  };
}

function validatePlausibility(plausibility, entry) {
  const expectedBasis = expectedPlausibilityBasis(entry);
  const envelope =
    PLAUSIBILITY_ENVELOPES[expectedBasis.hardware_class]?.[
      expectedBasis.model_size_bucket
    ] ?? null;
  const signalIndexes = Array.isArray(plausibility?.signals)
    ? plausibility.signals.map((signal) => PLAUSIBILITY_SIGNAL_ORDER.indexOf(signal))
    : [];
  if (
    !hasExactKeys(plausibility, [
      "policy_version",
      "status",
      "basis",
      "evaluated_record_count",
      "outside_envelope_record_count",
      "signals",
    ]) ||
    plausibility.policy_version !== PLAUSIBILITY_POLICY_VERSION ||
    !PLAUSIBILITY_STATUSES.has(plausibility.status) ||
    !hasExactKeys(plausibility.basis, [
      "hardware_class",
      "model_size_bucket",
      "model_size_basis",
    ]) ||
    !PLAUSIBILITY_HARDWARE_CLASSES.has(plausibility.basis.hardware_class) ||
    !MODEL_SIZE_BUCKETS.has(plausibility.basis.model_size_bucket) ||
    !MODEL_SIZE_BASES.has(plausibility.basis.model_size_basis) ||
    plausibility.basis.hardware_class !== expectedBasis.hardware_class ||
    plausibility.basis.model_size_bucket !== expectedBasis.model_size_bucket ||
    plausibility.basis.model_size_basis !== expectedBasis.model_size_basis ||
    !isInteger(
      plausibility.evaluated_record_count,
      0,
      entry.corroboration.accepted_record_count,
    ) ||
    !isInteger(
      plausibility.outside_envelope_record_count,
      0,
      plausibility.evaluated_record_count,
    ) ||
    !Array.isArray(plausibility.signals) ||
    plausibility.signals.length > PLAUSIBILITY_SIGNAL_ORDER.length ||
    plausibility.signals.some((signal) => !PLAUSIBILITY_SIGNALS.has(signal)) ||
    signalIndexes.some(
      (position, index) =>
        position < 0 || (index > 0 && position <= signalIndexes[index - 1]),
    )
  ) {
    return false;
  }
  const expectedStatus =
    plausibility.evaluated_record_count === 0
      ? "not_evaluated"
      : plausibility.outside_envelope_record_count > 0
        ? "caution"
        : "within_envelope";
  const expectedSignals = [];
  if (envelope !== null) {
    const [minimumLatency, maximumThroughput] = envelope;
    const latency = entry.performance_distribution.latency_ms_mean;
    const throughput = entry.performance_distribution.completion_tokens_per_second;
    if (latency.sample_count > 0 && latency.minimum < minimumLatency) {
      expectedSignals.push("latency_below_envelope");
    }
    if (throughput.sample_count > 0 && throughput.maximum > maximumThroughput) {
      expectedSignals.push("throughput_above_envelope");
    }
  }
  const expectedEvaluatedCount =
    envelope === null
      ? 0
      : Math.max(
          entry.performance_distribution.latency_ms_mean.sample_count,
          entry.performance_distribution.completion_tokens_per_second.sample_count,
        );
  return (
    plausibility.status === expectedStatus &&
    plausibility.evaluated_record_count === expectedEvaluatedCount &&
    plausibility.signals.length === expectedSignals.length &&
    plausibility.signals.every((signal, index) => signal === expectedSignals[index]) &&
    (plausibility.outside_envelope_record_count > 0) ===
      (plausibility.signals.length > 0) &&
    ((plausibility.basis.hardware_class !== "unknown" &&
      plausibility.basis.model_size_basis !== "unknown" &&
      plausibility.basis.model_size_bucket !== "unknown") ||
      plausibility.evaluated_record_count === 0)
  );
}

function validateEntry(entry, leaderboardSchemaVersion = "1.0", registry = SUITE_REGISTRY) {
  const legacyDataset = leaderboardSchemaVersion === "1.0";
  const required = [
    "rank",
    "submission_id",
    "suite_version",
    "profile",
    "hardware",
    "runtime",
    "model",
    "settings",
    "metrics",
  ];
  const optional = ["runtime_configuration"];
  if (!legacyDataset) {
    required.push(
      "facet_id",
      "config_cell",
      "corroboration",
      "score_intervals",
      "performance_distribution",
      "plausibility",
      "submission_schema_version",
      "validity",
      "measurement_period",
      "measurement_conditions",
    );
    optional.push("determinism");
  }
  if (!hasExactKeys(entry, required, optional)) {
    return false;
  }
  const suite = resolveSuite(entry.profile, entry.suite_version, registry);
  if (suite === null) {
    return false;
  }
  let evidenceValid = true;
  if (!legacyDataset) {
    if (entry.submission_schema_version === "1.0") {
      evidenceValid =
        entry.validity === "legacy_unreported" &&
        entry.measurement_period === null &&
        entry.measurement_conditions === null &&
        !Object.hasOwn(entry, "determinism");
    } else if (entry.submission_schema_version === SUBMISSION_SCHEMA_VERSION) {
      evidenceValid =
        PUBLIC_VALIDITIES.has(entry.validity) &&
        validateMeasurementPeriod(entry.measurement_period) &&
        validateMeasurementConditions(entry.measurement_conditions) &&
        entry.validity === derivedMeasurementValidity(entry.measurement_conditions) &&
        (!Object.hasOwn(entry, "determinism") || validateDeterminism(entry.determinism));
    } else {
      evidenceValid = false;
    }
  }
  const coreValid = (
    isInteger(entry.rank, 1) &&
    typeof entry.submission_id === "string" &&
    /^[a-f0-9]{64}$/u.test(entry.submission_id) &&
    evidenceValid &&
    validateHardware(entry.hardware) &&
    validateRuntime(entry.runtime) &&
    (!Object.hasOwn(entry, "runtime_configuration") ||
      validateRuntimeConfiguration(entry.runtime_configuration)) &&
    validateModel(entry.model, !legacyDataset) &&
    validateSettings(
      entry.settings,
      entry.model.declared_context_tokens,
      entry.runtime_configuration,
    ) &&
    validateMetrics(entry.metrics, suite.length, legacyDataset)
  );
  if (!coreValid || legacyDataset) {
    return coreValid;
  }
  return (
    typeof entry.facet_id === "string" &&
    CASE_ID.test(entry.facet_id) &&
    validateConfigCell(entry.config_cell) &&
    validateCorroboration(entry.corroboration, entry) &&
    validateScoreIntervals(entry.score_intervals, entry.metrics) &&
    validatePerformanceDistribution(entry.performance_distribution, entry) &&
    validatePlausibility(entry.plausibility, entry)
  );
}

async function validatePayload(payload) {
  if (
    !hasExactKeys(payload, ["schema_version", "entry_count", "entries"]) ||
    !LEADERBOARD_SCHEMA_VERSIONS.has(payload.schema_version) ||
    !isInteger(payload.entry_count, 0) ||
    !Array.isArray(payload.entries) ||
    payload.entries.length !== payload.entry_count ||
    !payload.entries.every((entry) => validateEntry(entry, payload.schema_version)) ||
    !validateRanking(payload.entries)
  ) {
    throw new Error("Leaderboard data does not match the expected public schema.");
  }
  if (
    payload.schema_version === LEADERBOARD_SCHEMA_VERSION &&
    !(await Promise.all(
      payload.entries.map(async (entry) =>
        entry.config_cell.digest === (await computeConfigCellDigest(entry)),
      ),
    )).every(Boolean)
  ) {
    throw new Error("Leaderboard configuration digest does not match its public dimensions.");
  }
  return payload;
}

function validateIndex(payload) {
  if (
    !hasExactKeys(payload, [
      "index_version",
      "schema_version",
      "entry_count",
      "shard_count",
    ]) ||
    payload.index_version !== LEADERBOARD_INDEX_VERSION ||
    !LEADERBOARD_SCHEMA_VERSIONS.has(payload.schema_version) ||
    !isInteger(payload.entry_count, 0) ||
    !isInteger(payload.shard_count, 0) ||
    (payload.entry_count === 0) !== (payload.shard_count === 0) ||
    payload.shard_count > payload.entry_count
  ) {
    throw new Error("Leaderboard index does not match the expected public schema.");
  }
  return payload;
}

async function validateShard(payload, expectedShardId, expectedSchemaVersion) {
  if (
    !hasExactKeys(payload, [
      "index_version",
      "schema_version",
      "shard_id",
      "entry_count",
      "entries",
    ]) ||
    payload.index_version !== LEADERBOARD_INDEX_VERSION ||
    payload.schema_version !== expectedSchemaVersion ||
    payload.shard_id !== expectedShardId ||
    !isInteger(payload.entry_count, 1) ||
    !Array.isArray(payload.entries) ||
    payload.entries.length !== payload.entry_count ||
    !payload.entries.every((entry) => validateEntry(entry, expectedSchemaVersion)) ||
    !validateRankingSegment(payload.entries)
  ) {
    throw new Error("Leaderboard shard does not match the expected public schema.");
  }
  if (
    expectedSchemaVersion === LEADERBOARD_SCHEMA_VERSION &&
    !(await Promise.all(
      payload.entries.map(async (entry) =>
        entry.config_cell.digest === (await computeConfigCellDigest(entry)),
      ),
    )).every(Boolean)
  ) {
    throw new Error("Leaderboard shard configuration digest is inconsistent.");
  }
  return payload;
}

function rowFacetMembers(row, suite) {
  const members = new Set();
  suite.cases.forEach((item, index) => {
    // An inapplicable case is absent from its facets, never a zero or a fail.
    if (row.outcomes[index] !== "not_applicable") {
      members.add(`task:${item.capability}`);
      members.add(`modality:${item.modality}`);
    }
  });
  members.add(`context_window:${row.dimensions.context_window}`);
  members.add(`quantization:${row.dimensions.quantization}`);
  members.add(`runtime_engine:${row.dimensions.runtime_engine}`);
  for (const category of row.dimensions.hardware) {
    members.add(`hardware:${category}`);
  }
  return members;
}

function summarizeFacets(matrix) {
  const counts = new Map();
  for (const [dimension, values] of FACET_DIMENSIONS) {
    for (const value of values) {
      counts.set(`${dimension}:${value}`, { cells: 0, clean: 0, families: new Set() });
    }
  }
  for (const row of matrix.rows) {
    for (const facet of rowFacetMembers(row, matrix.suites[row.suite])) {
      const count = counts.get(facet);
      count.cells += 1;
      if (row.validity === "clean") {
        count.clean += 1;
        if (row.model_family !== "unknown") {
          count.families.add(row.model_family);
        }
      }
    }
  }
  return FACET_DIMENSIONS.flatMap(([dimension, values]) =>
    values.map((value) => {
      const count = counts.get(`${dimension}:${value}`);
      return {
        dimension,
        value,
        cell_count: count.cells,
        clean_entry_count: count.clean,
        clean_family_count: count.families.size,
        eligible:
          count.clean >= GRADUATION_POLICY.minimum_entries &&
          count.families.size >= GRADUATION_POLICY.minimum_model_families,
      };
    }),
  );
}

function validateMatrixSuite(suite, registry) {
  if (!hasExactKeys(suite, ["profile", "suite_version", "cases"])) {
    return false;
  }
  const registered = resolveSuite(suite.profile, suite.suite_version, registry);
  return (
    registered !== null &&
    Array.isArray(suite.cases) &&
    suite.cases.length === registered.length &&
    suite.cases.every(
      (item, index) =>
        hasExactKeys(item, ["case_id", "capability", "modality"]) &&
        item.case_id === registered[index].case_id &&
        item.capability === registered[index].capability &&
        item.modality === registered[index].modality,
    )
  );
}

function validateMatrixRow(row, suites) {
  if (
    !hasExactKeys(row, [
      "submission_id",
      "suite",
      "validity",
      "outcomes",
      "dimensions",
      "model_family",
    ]) ||
    typeof row.submission_id !== "string" ||
    !/^[a-f0-9]{64}$/u.test(row.submission_id) ||
    !isInteger(row.suite, 0, suites.length - 1) ||
    !LEADERBOARD_VALIDITIES.has(row.validity) ||
    !Array.isArray(row.outcomes) ||
    row.outcomes.length !== suites[row.suite].cases.length ||
    !row.outcomes.every((outcome) => TASK_OUTCOMES.has(outcome)) ||
    row.outcomes.every((outcome) => outcome === "not_applicable") ||
    typeof row.model_family !== "string" ||
    !MODEL_FAMILY_ID.test(row.model_family) ||
    !hasExactKeys(row.dimensions, [
      "context_window",
      "quantization",
      "runtime_engine",
      "hardware",
    ])
  ) {
    return false;
  }
  const { hardware } = row.dimensions;
  return (
    CONTEXT_WINDOW_BUCKETS.includes(row.dimensions.context_window) &&
    QUANTIZATION_BUCKETS.includes(row.dimensions.quantization) &&
    RUNTIME_ENGINE_BUCKETS.includes(row.dimensions.runtime_engine) &&
    Array.isArray(hardware) &&
    hardware.length > 0 &&
    hardware.every(
      (category, index) =>
        HARDWARE_CATEGORIES.includes(category) &&
        (index === 0 || compareAsciiText(hardware[index - 1], category) < 0),
    ) &&
    (hardware.length === 1 || !hardware.includes("cpu_only"))
  );
}

function validateTaskMatrix(payload, registry = SUITE_REGISTRY) {
  const structureIsValid =
    hasExactKeys(payload, [
      "matrix_version",
      "leaderboard",
      "policies",
      "suites",
      "rows",
      "facets",
    ]) &&
    payload.matrix_version === TASK_MATRIX_VERSION &&
    hasExactKeys(payload.leaderboard, ["schema_version", "facet_id", "entry_count"]) &&
    payload.leaderboard.schema_version === LEADERBOARD_SCHEMA_VERSION &&
    payload.leaderboard.facet_id === TASK_MATRIX_FACET_ID &&
    isInteger(payload.leaderboard.entry_count, 1) &&
    hasExactKeys(payload.policies, [
      "dimension_buckets",
      "model_families",
      "graduation",
      "graduation_counting",
    ]) &&
    payload.policies.dimension_buckets === "1.0" &&
    payload.policies.model_families === "1.0" &&
    payload.policies.graduation_counting === "1.0" &&
    hasExactKeys(payload.policies.graduation, Object.keys(GRADUATION_POLICY)) &&
    Object.keys(GRADUATION_POLICY).every(
      (key) => payload.policies.graduation[key] === GRADUATION_POLICY[key],
    ) &&
    Array.isArray(payload.suites) &&
    payload.suites.length >= 1 &&
    payload.suites.length <= 64 &&
    payload.suites.every((suite) => validateMatrixSuite(suite, registry)) &&
    payload.suites.every(
      (suite, index) =>
        index === 0 ||
        (compareAsciiText(payload.suites[index - 1].profile, suite.profile) ||
          compareAsciiText(payload.suites[index - 1].suite_version, suite.suite_version)) < 0,
    ) &&
    Array.isArray(payload.rows) &&
    payload.rows.length === payload.leaderboard.entry_count &&
    payload.rows.every((row) => validateMatrixRow(row, payload.suites)) &&
    new Set(payload.rows.map((row) => row.submission_id)).size === payload.rows.length &&
    new Set(payload.rows.map((row) => row.suite)).size === payload.suites.length;
  if (!structureIsValid) {
    throw new Error("Task matrix does not match the expected public schema.");
  }
  const expected = summarizeFacets(payload);
  if (
    !Array.isArray(payload.facets) ||
    payload.facets.length !== expected.length ||
    !payload.facets.every(
      (facet, index) =>
        hasExactKeys(facet, Object.keys(expected[index])) &&
        Object.keys(expected[index]).every((key) => facet[key] === expected[index][key]),
    )
  ) {
    throw new Error("Task matrix facet summaries do not match its rows.");
  }
  return payload;
}

function bindTaskMatrixRow(matrix, entry, position) {
  const row = matrix.rows[position];
  if (
    row === undefined ||
    row.submission_id !== entry.submission_id ||
    entry.facet_id !== matrix.leaderboard.facet_id ||
    row.validity !== entry.validity
  ) {
    return null;
  }
  const suite = matrix.suites[row.suite];
  if (suite.profile !== entry.profile || suite.suite_version !== entry.suite_version) {
    return null;
  }
  const categories = hardwareCategories(entry).sort(compareAsciiText);
  if (
    categories.length !== row.dimensions.hardware.length ||
    categories.some((category, index) => category !== row.dimensions.hardware[index])
  ) {
    return null;
  }
  // The shipped board projects text cases, so its counts bind the text outcomes.
  const outcomes = row.outcomes.filter((_, index) => suite.cases[index].modality === "text");
  const count = (accepted) => outcomes.filter((outcome) => accepted.includes(outcome)).length;
  return outcomes.length === entry.metrics.case_count &&
    outcomes.length - count(["not_applicable"]) === entry.metrics.scored_case_count &&
    count(["pass", "semantic_only"]) === entry.metrics.semantic_pass_count &&
    count(["pass", "format_only"]) === entry.metrics.exact_format_pass_count
    ? row
    : null;
}

function taskCell(row, suite, capability, modality = "all") {
  const outcomes = row.outcomes.filter(
    (_, index) =>
      suite.cases[index].capability === capability &&
      (modality === "all" || suite.cases[index].modality === modality),
  );
  const scored = outcomes.filter((outcome) => outcome !== "not_applicable");
  const inapplicable = outcomes.length - scored.length;
  const count = (accepted) => scored.filter((outcome) => accepted.includes(outcome)).length;
  const cell = {
    scored_count: scored.length,
    not_applicable_count: inapplicable,
    semantic_pass_count: count(["pass", "semantic_only"]),
    exact_format_pass_count: count(["pass", "format_only"]),
  };
  if (outcomes.length === 0) {
    return { ...cell, state: "not_in_suite", text: "\u2014" };
  }
  if (scored.length === 0) {
    return { ...cell, state: "not_applicable", text: "n/a" };
  }
  if (scored.length === 1) {
    return { ...cell, state: scored[0], text: OUTCOME_LABELS[scored[0]] };
  }
  const parts = Object.keys(OUTCOME_LABELS)
    .filter((outcome) => count([outcome]) > 0)
    .map((outcome) => `${count([outcome])} ${OUTCOME_LABELS[outcome].toLowerCase()}`);
  return {
    ...cell,
    state: "multiple",
    text: `${parts.join(", ")} of ${scored.length} scored`,
  };
}

function rowHasApplicableCase(row, suite, view) {
  return suite.cases.some(
    (item, index) =>
      row.outcomes[index] !== "not_applicable" &&
      (view.task === "all" || item.capability === view.task) &&
      (view.modality === "all" || item.modality === view.modality),
  );
}

function rowMatchesDimensions(row, view) {
  return (
    (view.context === "all" || row.dimensions.context_window === view.context) &&
    (view.quant === "all" || row.dimensions.quantization === view.quant) &&
    (view.engine === "all" || row.dimensions.runtime_engine === view.engine) &&
    (view.hardware === "all" || row.dimensions.hardware.includes(view.hardware))
  );
}

function taskSortKey(row, suite, view) {
  const cell = taskCell(row, suite, view.task, view.modality);
  return [
    row.suite,
    -cell.semantic_pass_count,
    -cell.exact_format_pass_count,
    -cell.scored_count,
  ];
}

function defaultView() {
  return Object.fromEntries(
    Object.entries(VIEW_CONTROLS).map(([key, [, initial]]) => [key, initial]),
  );
}

function isViewValue(key, value) {
  const [allowed] = VIEW_CONTROLS[key];
  return allowed === null ? VIEW_PERIOD.test(value) : allowed.includes(value);
}

function parseViewFragment(text) {
  if (typeof text !== "string" || !VIEW_FRAGMENT.test(text)) {
    return null;
  }
  const view = defaultView();
  const seen = new Set();
  for (const pair of text.split("&").slice(1)) {
    const [key, value] = pair.split("=");
    if (!Object.hasOwn(VIEW_CONTROLS, key) || seen.has(key) || !isViewValue(key, value)) {
      return null;
    }
    seen.add(key);
    view[key] = value;
  }
  return view.sort === "task" && view.task === "all" ? null : view;
}

function formatViewFragment(view) {
  const pairs = Object.entries(VIEW_CONTROLS)
    .filter(
      ([key, [, initial]]) =>
        view[key] !== initial &&
        isViewValue(key, view[key]) &&
        !(key === "sort" && view.sort === "task" && view.task === "all"),
    )
    .map(([key]) => `&${key}=${view[key]}`);
  return pairs.length === 0 ? "" : `#view${pairs.join("")}`;
}

function validateRankingSegment(values) {
  const versioned = values.length > 0 && Object.hasOwn(values[0], "facet_id");
  if (values.some((entry) => Object.hasOwn(entry, "facet_id") !== versioned)) {
    return false;
  }
  if (versioned) {
    const seen = new Set();
    const seenCells = new Set();
    let previous = null;
    for (const entry of values) {
      const scope = configCellScope(entry);
      if (seen.has(entry.submission_id) || seenCells.has(scope)) {
        return false;
      }
      if (
        previous !== null &&
        (entry.rank < previous.rank ||
          entry.rank > previous.rank + 1 ||
          (entry.rank === previous.rank && entry.submission_id <= previous.submission_id))
      ) {
        return false;
      }
      seen.add(entry.submission_id);
      seenCells.add(scope);
      previous = entry;
    }
    return true;
  }
  const seen = new Set();
  let previousEntry = null;
  let previousQuality = null;
  let previousRank = null;
  for (const entry of values) {
    if (seen.has(entry.submission_id)) {
      return false;
    }
    if (previousEntry !== null && compareCanonicalLeaderboardOrder(previousEntry, entry) > 0) {
      return false;
    }
    seen.add(entry.submission_id);
    const quality = [
      entry.metrics.semantic_score_percent,
      entry.metrics.exact_format_score_percent,
    ];
    if (previousQuality !== null) {
      const sameQuality =
        quality[0] === previousQuality[0] && quality[1] === previousQuality[1];
      if (
        quality[0] > previousQuality[0] ||
        (quality[0] === previousQuality[0] && quality[1] > previousQuality[1]) ||
        (sameQuality && entry.rank !== previousRank) ||
        (!sameQuality && entry.rank !== previousRank + 1)
      ) {
        return false;
      }
    }
    previousQuality = quality;
    previousRank = entry.rank;
    previousEntry = entry;
  }
  return true;
}

function createShardRankingState() {
  return {
    entryCount: 0,
    previousEntry: null,
    submissionIds: new Set(),
    cellScopes: new Set(),
    versionedEntries: [],
    versioned: null,
  };
}

function hasSameLeaderboardQuality(left, right) {
  return (
    left.metrics.semantic_score_percent === right.metrics.semantic_score_percent &&
    left.metrics.exact_format_score_percent === right.metrics.exact_format_score_percent
  );
}

function validateAndTrackShardRanking(state, values, finalShard = false) {
  if (values.length === 0 || !validateRankingSegment(values)) {
    return false;
  }
  const firstEntry = values[0];
  const versioned = Object.hasOwn(firstEntry, "facet_id");
  if (state.versioned !== null && state.versioned !== versioned) {
    return false;
  }
  if (state.previousEntry === null) {
    if (firstEntry.rank !== 1) {
      return false;
    }
  } else if (versioned) {
    if (
      firstEntry.rank < state.previousEntry.rank ||
      firstEntry.rank > state.previousEntry.rank + 1 ||
      (firstEntry.rank === state.previousEntry.rank &&
        firstEntry.submission_id <= state.previousEntry.submission_id)
    ) {
      return false;
    }
  } else {
    const expectedRank =
      state.previousEntry.rank +
      (hasSameLeaderboardQuality(state.previousEntry, firstEntry) ? 0 : 1);
    if (
      compareCanonicalLeaderboardOrder(state.previousEntry, firstEntry) > 0 ||
      firstEntry.rank !== expectedRank
    ) {
      return false;
    }
  }
  if (values.some((entry) => state.submissionIds.has(entry.submission_id))) {
    return false;
  }
  if (versioned && values.some((entry) => state.cellScopes.has(configCellScope(entry)))) {
    return false;
  }
  if (
    versioned &&
    !validatePartialRankBands([...state.versionedEntries, ...values], finalShard)
  ) {
    return false;
  }
  for (const entry of values) {
    state.submissionIds.add(entry.submission_id);
    if (versioned) {
      state.cellScopes.add(configCellScope(entry));
    }
  }
  state.entryCount += values.length;
  state.previousEntry = values[values.length - 1];
  if (versioned) {
    state.versionedEntries.push(...values);
  }
  state.versioned = versioned;
  return true;
}

function compareCanonicalLeaderboardOrder(left, right) {
  const numberKeys = ["semantic_score_percent", "exact_format_score_percent"];
  for (const key of numberKeys) {
    const comparison = right.metrics[key] - left.metrics[key];
    if (comparison !== 0) {
      return comparison;
    }
  }
  const textPairs = [
    [left.model.source.toLowerCase(), right.model.source.toLowerCase()],
    [left.model.display_name.toLowerCase(), right.model.display_name.toLowerCase()],
    [left.submission_id, right.submission_id],
  ];
  for (const [leftValue, rightValue] of textPairs) {
    if (leftValue < rightValue) {
      return -1;
    }
    if (leftValue > rightValue) {
      return 1;
    }
  }
  return 0;
}

function intervalsOverlap(left, right) {
  return (
    left.lower_percent <= right.upper_percent &&
    right.lower_percent <= left.upper_percent
  );
}

function configCellScope(entry) {
  return `${entry.facet_id}\u0000${entry.profile}\u0000${entry.suite_version}\u0000${
    entry.config_cell.digest
  }`;
}

function compareAsciiText(left, right) {
  if (left < right) {
    return -1;
  }
  if (left > right) {
    return 1;
  }
  return 0;
}

function intervalComponents(values, intervalName) {
  const ordered = [...values].sort((left, right) => {
    const leftInterval = left.score_intervals[intervalName];
    const rightInterval = right.score_intervals[intervalName];
    return (
      rightInterval.upper_percent - leftInterval.upper_percent ||
      rightInterval.lower_percent - leftInterval.lower_percent ||
      compareAsciiText(left.submission_id, right.submission_id)
    );
  });
  const components = [];
  let current = [];
  let connectedLower = null;
  for (const entry of ordered) {
    const interval = entry.score_intervals[intervalName];
    if (current.length === 0 || interval.upper_percent >= connectedLower) {
      current.push(entry);
      connectedLower =
        connectedLower === null
          ? interval.lower_percent
          : Math.min(connectedLower, interval.lower_percent);
    } else {
      components.push(current);
      current = [entry];
      connectedLower = interval.lower_percent;
    }
  }
  if (current.length > 0) {
    components.push(current);
  }
  return components;
}

function expectedRankBands(values) {
  const bands = [];
  for (const semanticComponent of intervalComponents(values, "semantic")) {
    for (const exactComponent of intervalComponents(semanticComponent, "exact_format")) {
      bands.push(exactComponent);
    }
  }
  return bands;
}

function expectedRankBandOrder(values) {
  const expected = [];
  for (const [index, component] of expectedRankBands(values).entries()) {
    const rank = index + 1;
    const band = [...component].sort((left, right) =>
      compareAsciiText(left.submission_id, right.submission_id),
    );
    expected.push(...band.map((entry) => ({ entry, rank })));
  }
  return expected;
}

function validatePartialRankBands(values, finalShard = false) {
  if (values.length === 0) {
    return false;
  }
  const components = expectedRankBands(values);
  const componentCounts = new Map();
  const componentRanks = [];
  for (const component of components) {
    const ranks = new Set(component.map((entry) => entry.rank));
    if (ranks.size !== 1) {
      return false;
    }
    const [rank] = ranks;
    componentRanks.push(rank);
    componentCounts.set(rank, (componentCounts.get(rank) ?? 0) + 1);
  }
  const openRank = values[values.length - 1].rank;
  for (const [rank, count] of componentCounts) {
    if ((finalShard || rank !== openRank) && count !== 1) {
      return false;
    }
  }
  if (componentRanks[0] !== 1) {
    return false;
  }
  for (let index = 1; index < componentRanks.length; index += 1) {
    const previous = componentRanks[index - 1];
    const current = componentRanks[index];
    if (
      current < previous ||
      current > previous + 1 ||
      (current === previous && current !== openRank)
    ) {
      return false;
    }
  }
  return !finalShard || validateFullRankBands(values);
}

function validateFullRankBands(values) {
  const seen = new Set();
  const seenCells = new Set();
  if (
    values.some(
      (entry) => {
        if (!Object.hasOwn(entry, "facet_id") || seen.has(entry.submission_id)) {
          return true;
        }
        const cellScope = configCellScope(entry);
        if (seenCells.has(cellScope)) {
          return true;
        }
        seen.add(entry.submission_id);
        seenCells.add(cellScope);
        return false;
      },
    )
  ) {
    return false;
  }
  const expected = expectedRankBandOrder(values);
  return expected.every(
    ({ entry, rank }, index) =>
      values[index] === entry && values[index].rank === rank,
  );
}

function validateLegacyRanking(values) {
  const seen = new Set();
  let previousEntry = null;
  let previousQuality = null;
  let expectedRank = 0;
  for (const entry of values) {
    if (seen.has(entry.submission_id)) {
      return false;
    }
    if (previousEntry !== null && compareCanonicalLeaderboardOrder(previousEntry, entry) > 0) {
      return false;
    }
    seen.add(entry.submission_id);
    const quality = [
      entry.metrics.semantic_score_percent,
      entry.metrics.exact_format_score_percent,
    ];
    if (
      previousQuality &&
      (quality[0] > previousQuality[0] ||
        (quality[0] === previousQuality[0] && quality[1] > previousQuality[1]))
    ) {
      return false;
    }
    if (!previousQuality || quality[0] !== previousQuality[0] || quality[1] !== previousQuality[1]) {
      expectedRank += 1;
    }
    if (entry.rank !== expectedRank) {
      return false;
    }
    previousQuality = quality;
    previousEntry = entry;
  }
  return true;
}

function validateRanking(values) {
  if (values.length === 0) {
    return true;
  }
  const versioned = Object.hasOwn(values[0], "facet_id");
  if (values.some((entry) => Object.hasOwn(entry, "facet_id") !== versioned)) {
    return false;
  }
  return versioned ? validateFullRankBands(values) : validateLegacyRanking(values);
}

function hasAtMostSixDecimalPlaces(value) {
  return Number.isFinite(value) && Number(value.toFixed(6)) === value;
}

function hasOneDecimalPlace(value) {
  return (
    isFiniteNumber(value, 0, 1_000_000_000) &&
    Number(value.toFixed(1)) === value
  );
}

function validateCases(cases, suite) {
  if (!Array.isArray(cases) || cases.length !== suite.length) {
    return false;
  }
  return cases.every((item, index) => {
    if (
      !hasExactKeys(item, [
        "case_id",
        "capability",
        "modality",
        "outcome",
        "route",
        "termination",
      ])
    ) {
      return false;
    }
    const expected = suite[index];
    const unsafePass =
      item.route === "unsafe_mutation" && ["pass", "semantic_only"].includes(item.outcome);
    const notApplicable = item.outcome === "not_applicable";
    return (
      item.case_id === expected.case_id &&
      item.capability === expected.capability &&
      item.modality === expected.modality &&
      CAPABILITIES.has(item.capability) &&
      MODALITIES.has(item.modality) &&
      OUTCOMES.has(item.outcome) &&
      ROUTES.has(item.route) &&
      TERMINATIONS.has(item.termination) &&
      notApplicable === (item.route === "not_applicable") &&
      notApplicable === (item.termination === "not_applicable") &&
      !unsafePass
    );
  });
}

function validateSubmissionMetrics(metrics, cases, suiteLength) {
  if (
    !hasExactKeys(metrics, [
      "case_count",
      "semantic_pass_count",
      "exact_format_pass_count",
      "scored_case_count",
      "usage_coverage_cases",
      "latency_ms_mean",
      "completion_tokens_per_second",
    ])
  ) {
    return false;
  }
  const semanticCount = cases.filter((item) => ["pass", "semantic_only"].includes(item.outcome)).length;
  const formatCount = cases.filter((item) => ["pass", "format_only"].includes(item.outcome)).length;
  const scoredCount = cases.filter(
    (item) => !["not_scored", "not_applicable"].includes(item.outcome),
  ).length;
  const notApplicableCount = cases.filter((item) => item.outcome === "not_applicable").length;
  const throughput = metrics.completion_tokens_per_second;
  return (
    metrics.case_count === suiteLength &&
    metrics.semantic_pass_count === semanticCount &&
    metrics.exact_format_pass_count === formatCount &&
    metrics.scored_case_count === scoredCount &&
    scoredCount >= 1 &&
    scoredCount + notApplicableCount === suiteLength &&
    isInteger(metrics.usage_coverage_cases, 0, scoredCount) &&
    hasOneDecimalPlace(metrics.latency_ms_mean) &&
    (throughput === null ||
      (hasOneDecimalPlace(throughput) && metrics.usage_coverage_cases === scoredCount))
  );
}

async function validateSubmission(submission, registry = SUITE_REGISTRY) {
  const suite = isRecord(submission)
    ? resolveSuite(submission.profile, submission.suite_version, registry)
    : null;
  if (
    !hasExactKeys(
      submission,
      [
        "schema_version",
        "submission_id",
        "suite_version",
        "profile",
        "measurement_period",
        "validity",
        "measurement_conditions",
        "hardware",
        "runtime",
        "model",
        "settings",
        "cases",
        "metrics",
      ],
      ["runtime_configuration", "determinism"],
    ) ||
    submission.schema_version !== SUBMISSION_SCHEMA_VERSION ||
    !validateRawSubmissionNumberTypes(submission) ||
    suite === null ||
    typeof submission.submission_id !== "string" ||
    !/^[a-f0-9]{64}$/u.test(submission.submission_id) ||
    !validateHardware(submission.hardware) ||
    !validateRuntime(submission.runtime) ||
    (Object.hasOwn(submission, "runtime_configuration") &&
      !validateRuntimeConfiguration(submission.runtime_configuration)) ||
    !PUBLIC_VALIDITIES.has(submission.validity) ||
    !validateMeasurementPeriod(submission.measurement_period) ||
    !validateMeasurementConditions(submission.measurement_conditions) ||
    submission.validity !== derivedMeasurementValidity(submission.measurement_conditions) ||
    (Object.hasOwn(submission, "determinism") &&
      !validateDeterminism(submission.determinism)) ||
    !validateModel(submission.model, true) ||
    !validateSettings(
      submission.settings,
      submission.model.declared_context_tokens,
      submission.runtime_configuration,
    ) ||
    !validateCases(submission.cases, suite) ||
    !validateSubmissionMetrics(submission.metrics, submission.cases, suite.length) ||
    containsStaticProhibitedData(submission)
  ) {
    throw new Error("Submission data does not match the minimized public schema.");
  }
  if (submission.submission_id !== (await computeSubmissionId(submission))) {
    throw new Error("Submission content hash does not match its public payload.");
  }
  return submission;
}

function makeElement(tagName, text, className) {
  const element = document.createElement(tagName);
  if (text !== undefined) {
    element.textContent = text;
  }
  if (className) {
    element.className = className;
  }
  return element;
}

function decimal(value) {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value);
}

function settingNumber(value) {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(value);
}

function integer(value) {
  return new Intl.NumberFormat().format(value);
}

function identityLabel(model) {
  if (Object.hasOwn(model, "revision")) {
    return `revision ${model.revision}`;
  }
  return `digest ${model.digest}`;
}

function readableEnum(value) {
  return value
    .split("_")
    .map((word, index) => {
      if (["cpu", "gpu"].includes(word)) {
        return word.toUpperCase();
      }
      return index === 0 ? `${word.charAt(0).toUpperCase()}${word.slice(1)}` : word;
    })
    .join(" ");
}

function entryValidity(entry) {
  return LEADERBOARD_VALIDITIES.has(entry.validity)
    ? entry.validity
    : "legacy_unreported";
}

function entryMeasurementPeriod(entry) {
  return validateMeasurementPeriod(entry.measurement_period)
    ? entry.measurement_period
    : null;
}

function filterEntriesByValidity(values, selected = "clean", period = "") {
  return values.filter((entry) => {
    const validity = entryValidity(entry);
    const matchesValidity = selected === "all" || validity === selected;
    const matchesPeriod = !period || entryMeasurementPeriod(entry) === period;
    return matchesValidity && matchesPeriod;
  });
}

function validityLabel(entry) {
  const validity = entryValidity(entry);
  return validity === "legacy_unreported"
    ? "Not reported"
    : readableEnum(validity);
}

function entryScoreIntervals(entry) {
  if (Object.hasOwn(entry, "score_intervals")) {
    return entry.score_intervals;
  }
  return {
    method: WILSON_METHOD,
    semantic: wilsonInterval(
      entry.metrics.semantic_pass_count,
      entry.metrics.scored_case_count,
    ),
    exact_format: wilsonInterval(
      entry.metrics.exact_format_pass_count,
      entry.metrics.scored_case_count,
    ),
  };
}

function scoreEvidenceText(entry, metric) {
  const passCount =
    metric === "semantic"
      ? entry.metrics.semantic_pass_count
      : entry.metrics.exact_format_pass_count;
  const interval = entryScoreIntervals(entry)[metric];
  return `${integer(passCount)}/${integer(entry.metrics.scored_case_count)} (${integer(
    interval.lower_percent,
  )}\u2013${integer(interval.upper_percent)}%)`;
}

function displayRankBands(values) {
  if (values.every((entry) => Object.hasOwn(entry, "score_intervals"))) {
    return new Map(values.map((entry) => [entry.submission_id, entry.rank]));
  }
  const projected = values.map((entry) => ({
    ...entry,
    score_intervals: entryScoreIntervals(entry),
  }));
  return new Map(
    expectedRankBandOrder(projected).map(({ entry, rank }) => [entry.submission_id, rank]),
  );
}

function validitySummaryText(validity, summary) {
  const label = validity === "legacy_unreported" ? "legacy unreported" : readableEnum(validity);
  if (summary.count === 0) {
    return `${label}: 0`;
  }
  if (validity === "legacy_unreported") {
    return `${label}: ${integer(summary.count)} (month unavailable)`;
  }
  const period =
    summary.earliest_period === summary.latest_period
      ? summary.earliest_period
      : `${summary.earliest_period}\u2013${summary.latest_period}`;
  return `${label}: ${integer(summary.count)} (${period})`;
}

function plausibilityEvidenceText(entry) {
  if (!Object.hasOwn(entry, "plausibility") || entry.plausibility.status === "not_evaluated") {
    return "Plausibility not evaluated; this is not verification.";
  }
  if (entry.plausibility.status === "caution") {
    const signals = entry.plausibility.signals.map(readableEnum).join("; ");
    return `Caution: outside the broad plausibility envelope (${signals}); this is not verification, and the entry remains published.`;
  }
  return "No plausibility flag; this is not verification.";
}

function addEvidenceCell(row, entry) {
  const cell = makeElement("td", undefined, "evidence-cell");
  if (!Object.hasOwn(entry, "corroboration")) {
    cell.append(
      makeElement("span", "1 accepted hash (not a person)", "evidence-count"),
      makeElement("span", "Legacy row; corroboration ranges unavailable", "cell-note"),
      makeElement("span", plausibilityEvidenceText(entry), "plausibility-note"),
    );
    row.append(cell);
    return;
  }
  cell.append(
    makeElement(
      "span",
      `${integer(entry.corroboration.accepted_record_count)} accepted hash${
        entry.corroboration.accepted_record_count === 1 ? "" : "es"
      } (not people)`,
      "evidence-count",
    ),
  );
  for (const validity of CORROBORATION_VALIDITIES) {
    cell.append(
      makeElement(
        "span",
        validitySummaryText(validity, entry.corroboration.by_validity[validity]),
        "cell-note evidence-validity",
      ),
    );
  }
  const plausibilityClass =
    entry.plausibility.status === "caution"
      ? "plausibility-note plausibility-caution"
      : "plausibility-note";
  cell.append(makeElement("span", plausibilityEvidenceText(entry), plausibilityClass));
  row.append(cell);
}

function performanceDistribution(entry, metric) {
  return Object.hasOwn(entry, "performance_distribution")
    ? entry.performance_distribution[metric]
    : null;
}

function addPerformanceCell(row, entry, metric, unit) {
  const distribution = performanceDistribution(entry, metric);
  const representativeValue = entry.metrics[metric];
  if (distribution !== null) {
    if (distribution.sample_count === 0) {
      addCell(row, "Not available", "median/range unavailable | n=0");
      return;
    }
    addCell(
      row,
      `${decimal(distribution.median)}${unit} median`,
      `range ${decimal(distribution.minimum)}\u2013${decimal(distribution.maximum)}${unit} | n=${integer(
        distribution.sample_count,
      )} accepted hashes with values`,
    );
    return;
  }
  addCell(
    row,
    representativeValue === null ? "Not available" : `${decimal(representativeValue)}${unit}`,
    representativeValue === null ? "legacy value unavailable" : "legacy representative mean",
  );
}

function acceleratorSummary(hardware) {
  if (hardware.accelerators.length === 0 || hardware.execution_mode === "cpu_only") {
    return `CPU: ${hardware.cpu.model}`;
  }
  return hardware.accelerators
    .map((accelerator) => `${accelerator.count} x ${accelerator.model}`)
    .join("; ");
}

function addDefinition(list, term, description) {
  list.append(makeElement("dt", term), makeElement("dd", description));
}

function runtimeConfigurationText(configuration) {
  if (configuration === undefined) {
    return "Not reported";
  }
  const context =
    configuration.context_window_tokens === null
      ? "context not reported"
      : `${integer(configuration.context_window_tokens)} token context`;
  const concurrency =
    configuration.concurrent_requests === null
      ? "concurrency not reported"
      : `${integer(configuration.concurrent_requests)} concurrent request${
          configuration.concurrent_requests === 1 ? "" : "s"
        }`;
  return `${context}; ${concurrency}; speculative ${readableEnum(
    configuration.speculative_decoding,
  )}; offload ${readableEnum(configuration.offload_mode)}`;
}

function addHardwareCell(row, entry) {
  const cell = makeElement("td", undefined, "hardware-cell");
  const details = document.createElement("details");
  details.append(makeElement("summary", acceleratorSummary(entry.hardware)));
  const list = makeElement("dl", undefined, "hardware-details");
  addDefinition(
    list,
    "CPU",
    `${entry.hardware.cpu.model}, ${integer(entry.hardware.cpu.logical_cores)} logical cores`,
  );
  addDefinition(
    list,
    "Memory",
    `${decimal(entry.hardware.memory.system_gb)} GB, ${readableEnum(entry.hardware.memory.architecture)}`,
  );
  addDefinition(list, "Execution", readableEnum(entry.hardware.execution_mode));
  const acceleratorText = entry.hardware.accelerators.length
    ? entry.hardware.accelerators
        .map((accelerator) => {
          const memory =
            accelerator.memory_gb === null
              ? "memory not reported"
              : `${decimal(accelerator.memory_gb)} GB each`;
          return `${accelerator.count} x ${accelerator.model}, ${readableEnum(accelerator.kind)}, ${memory}`;
        })
        .join("; ")
    : "None used";
  addDefinition(list, "Accelerators", acceleratorText);
  addDefinition(
    list,
    "Runtime",
    `${entry.runtime.name} ${entry.runtime.version}, ${entry.runtime.backend}`,
  );
  addDefinition(
    list,
    "Runtime configuration",
    runtimeConfigurationText(entry.runtime_configuration),
  );
  details.append(list);
  cell.append(
    details,
    makeElement(
      "span",
      `${decimal(entry.hardware.memory.system_gb)} GB | ${entry.runtime.name} ${entry.runtime.version}`,
      "cell-note",
    ),
  );
  row.append(cell);
}

function hardwareCategories(entry) {
  if (entry.hardware.accelerators.length === 0 || entry.hardware.execution_mode === "cpu_only") {
    return ["cpu_only"];
  }
  return [...new Set(entry.hardware.accelerators.map((accelerator) => accelerator.kind))];
}

function populateHardwareFilter(values) {
  const selected = elements.hardwareFilter.value;
  // With a task view every closed category is offered, so an unpublished one can
  // say so and a shared view keeps its hardware filter.
  const categories =
    taskMatrix === null
      ? [...new Set(values.flatMap(hardwareCategories))].sort()
      : [...HARDWARE_CATEGORIES].sort();
  const all = makeElement("option", "All hardware");
  all.value = "all";
  elements.hardwareFilter.replaceChildren(all);
  for (const category of categories) {
    const option = makeElement("option", readableEnum(category));
    option.value = category;
    elements.hardwareFilter.append(option);
  }
  elements.hardwareFilter.value = categories.includes(selected) ? selected : "all";
}

function addCell(row, primary, secondary, className) {
  const cell = makeElement("td", undefined, className);
  cell.append(makeElement("span", primary, className === "model-cell" ? "model-name" : undefined));
  if (secondary) {
    cell.append(makeElement("span", secondary, className === "model-cell" ? "model-source" : "cell-note"));
  }
  row.append(cell);
}

function addTaskCells(row, entry, view) {
  const matrixRow = taskRows.get(entry.submission_id);
  const suite = taskMatrix.suites[matrixRow.suite];
  for (const capability of TASK_ORDER) {
    const result = taskCell(matrixRow, suite, capability, view.modality);
    const cell = makeElement("td", undefined, "task-cell");
    cell.classList.toggle("task-selected", view.task === capability);
    if (result.state === "not_in_suite") {
      const dash = makeElement("span", result.text);
      dash.setAttribute("aria-hidden", "true");
      cell.append(dash, makeElement("span", "no case in this suite", "visually-hidden"));
      row.append(cell);
      continue;
    }
    const notes = [plural(result.scored_count + result.not_applicable_count, "case")];
    if (result.scored_count > 0 && result.not_applicable_count > 0) {
      notes.push(`${integer(result.not_applicable_count)} n/a`);
    }
    if (entry.submission_schema_version === "1.0") {
      notes.push("tag from registry");
    }
    cell.append(
      makeElement("span", result.text, `task-outcome task-outcome-${result.state}`),
      makeElement("span", notes.join("; "), "cell-note"),
    );
    row.append(cell);
  }
}

function addRow(entry, displayRank = entry.rank, view = null) {
  const row = document.createElement("tr");
  addCell(
    row,
    `Band #${integer(displayRank)}`,
    `representative ${entry.submission_id.slice(0, 12)}`,
  );
  addCell(
    row,
    entry.model.display_name,
    `${entry.model.source} | ${entry.model.precision} | ${identityLabel(entry.model)}`,
    "model-cell",
  );
  addCell(row, entry.profile, `suite ${entry.suite_version}`);
  addCell(
    row,
    validityLabel(entry),
    entryValidity(entry) === "legacy_unreported"
      ? "representative; schema 1.0 conditions not reported"
      : "representative self-reported conditions; filters use this value",
  );
  addCell(
    row,
    entryMeasurementPeriod(entry) ?? "Not reported",
    "month resolution",
  );
  addEvidenceCell(row, entry);
  addHardwareCell(row, entry);
  if (view !== null) {
    addTaskCells(row, entry, view);
  }
  addCell(
    row,
    scoreEvidenceText(entry, "semantic"),
    "95% Wilson interval; representative counts only",
  );
  addCell(
    row,
    scoreEvidenceText(entry, "exact_format"),
    "95% Wilson interval; representative counts only",
  );
  addPerformanceCell(row, entry, "completion_tokens_per_second", " tokens/s");
  addPerformanceCell(row, entry, "latency_ms_mean", " ms");
  const seed = entry.settings.seed === null ? "none" : integer(entry.settings.seed);
  const reasoning = Object.hasOwn(entry.settings, "reasoning_effort")
    ? ` | reasoning ${readableEnum(entry.settings.reasoning_effort)}`
    : "";
  addCell(
    row,
    `T ${settingNumber(entry.settings.temperature)} | top-p ${settingNumber(entry.settings.top_p)}`,
    `max ${integer(entry.settings.max_output_tokens)} | seed ${seed}${reasoning}`,
  );
  elements.body.append(row);
}

function compareNullableDescending(left, right) {
  if (left === null && right === null) {
    return 0;
  }
  if (left === null) {
    return 1;
  }
  if (right === null) {
    return -1;
  }
  return right - left;
}

function compareNullableAscending(left, right) {
  if (left === null && right === null) {
    return 0;
  }
  if (left === null) {
    return 1;
  }
  if (right === null) {
    return -1;
  }
  return left - right;
}

function compareTaskKeys(left, right) {
  for (let index = 0; index < left.length; index += 1) {
    if (left[index] !== right[index]) {
      return left[index] - right[index];
    }
  }
  return 0;
}

function sortedEntries(values, sort, rankBands = displayRankBands(values), taskKeys = null) {
  const result = [...values];
  result.sort((left, right) => {
    let comparison = 0;
    if (sort === "format") {
      comparison = right.metrics.exact_format_score_percent - left.metrics.exact_format_score_percent;
    } else if (sort === "throughput") {
      comparison = compareNullableDescending(
        performanceDistribution(left, "completion_tokens_per_second")?.median ??
          left.metrics.completion_tokens_per_second,
        performanceDistribution(right, "completion_tokens_per_second")?.median ??
          right.metrics.completion_tokens_per_second,
      );
    } else if (sort === "latency") {
      comparison = compareNullableAscending(
        performanceDistribution(left, "latency_ms_mean")?.median ?? left.metrics.latency_ms_mean,
        performanceDistribution(right, "latency_ms_mean")?.median ?? right.metrics.latency_ms_mean,
      );
    } else if (sort === "context") {
      comparison = right.model.declared_context_tokens - left.model.declared_context_tokens;
    } else if (sort === "recency") {
      const leftPeriod = entryMeasurementPeriod(left) ?? "";
      const rightPeriod = entryMeasurementPeriod(right) ?? "";
      comparison = rightPeriod.localeCompare(leftPeriod);
    } else if (sort === "task" && taskKeys !== null) {
      comparison = compareTaskKeys(
        taskKeys.get(left.submission_id),
        taskKeys.get(right.submission_id),
      );
    } else {
      comparison = rankBands.get(left.submission_id) - rankBands.get(right.submission_id);
    }
    if (comparison !== 0) {
      return comparison;
    }
    if (sort !== "rank") {
      comparison =
        rankBands.get(left.submission_id) - rankBands.get(right.submission_id);
      if (comparison !== 0) {
        return comparison;
      }
    }
    return compareAsciiText(left.submission_id, right.submission_id);
  });
  return result;
}

function showStatus(message) {
  elements.status.textContent = message;
  elements.status.hidden = false;
  elements.table.hidden = true;
}

function shardId(number) {
  return String(number).padStart(6, "0");
}

function updateLoadMoreButton() {
  const hasMore =
    leaderboardIndex !== null && nextShardNumber <= leaderboardIndex.shard_count;
  elements.loadMore.hidden = !hasMore;
  elements.loadMore.disabled = loadingShard;
  elements.loadMore.textContent = loadingShard ? "Loading more results..." : "Load more results";
}

function resetLeaderboardState() {
  entries = [];
  leaderboardIndex = null;
  nextShardNumber = 1;
  loadingShard = false;
  shardRankingState = createShardRankingState();
  leaderboardGeneration += 1;
  if (pageHasTaskView()) {
    clearTaskMatrix();
    showTaskViewStatus([]);
  }
  updateLoadMoreButton();
}

// A cached copy of the older page can load this script. It has none of the task
// view's elements and keeps the standard board.
function pageHasTaskView() {
  return elements.taskViewFilters !== null;
}

function viewSelects() {
  return {
    task: elements.taskFilter,
    modality: elements.modalityFilter,
    context: elements.contextFilter,
    quant: elements.quantizationFilter,
    engine: elements.engineFilter,
    hardware: elements.hardwareFilter,
    validity: elements.validityFilter,
    period: elements.periodFilter,
    sort: elements.sort,
  };
}

function currentView() {
  return Object.fromEntries(
    Object.entries(viewSelects()).map(([key, control]) => [key, control.value]),
  );
}

function applyView(view) {
  elements.taskSortOption.disabled = view.task === "all";
  for (const [key, control] of Object.entries(viewSelects())) {
    control.value = view[key];
  }
}

function writeViewFragment() {
  if (taskMatrix === null) {
    return;
  }
  const fragment = formatViewFragment(currentView());
  if (fragment !== "") {
    history.replaceState(null, "", fragment);
  } else if (location.hash.startsWith("#view")) {
    history.replaceState(null, "", `${location.pathname}${location.search}`);
  }
}

function showTaskViewStatus(lines) {
  // Rewriting an unchanged live region would announce it again on every keystroke.
  const current = [...elements.taskViewStatus.children].map((line) => line.textContent);
  if (current.length !== lines.length || lines.some((line, index) => line !== current[index])) {
    elements.taskViewStatus.replaceChildren(
      ...lines.map((line) => makeElement("span", line, "task-view-line")),
    );
  }
  elements.taskViewStatus.hidden = lines.length === 0;
}

function clearTaskMatrix() {
  taskMatrix = null;
  taskRows = null;
  elements.taskViewFilters.hidden = true;
  elements.hardwareLabel.textContent = "Loaded hardware";
  elements.showAllValidity.hidden = true;
  elements.table.classList.remove("has-task-columns");
  for (const column of elements.taskColumns) {
    column.hidden = true;
    column.classList.remove("task-selected");
  }
  for (const key of ["task", "modality", "context", "quant", "engine"]) {
    viewSelects()[key].value = "all";
  }
  if (elements.sort.value === "task") {
    elements.sort.value = "semantic";
  }
  elements.taskSortOption.disabled = true;
  elements.taskSortOption.hidden = true;
}

function withdrawTaskMatrix() {
  clearTaskMatrix();
  populateHardwareFilter(entries);
  showTaskViewStatus([
    "Task view unavailable: its data is missing or does not match this board. The standard leaderboard is unaffected.",
  ]);
}

function selectedLabel(control) {
  return control.options[control.selectedIndex].textContent;
}

function selectedFacets(view) {
  return Object.entries(VIEW_FACETS)
    .filter(([key]) => view[key] !== "all")
    .map(([key, [dimension, name]]) => ({
      label: `${name}: ${selectedLabel(viewSelects()[key])}`,
      facet: taskMatrix.facets.find(
        (item) => item.dimension === dimension && item.value === view[key],
      ),
    }));
}

function plural(count, singular) {
  return `${integer(count)} ${singular}${count === 1 ? "" : "s"}`;
}

function emptyFacetMessage(view) {
  const empty = selectedFacets(view).find(({ facet }) => facet.cell_count === 0);
  if (empty === undefined) {
    return null;
  }
  const visionIsUnregistered = !Object.values(SUITE_REGISTRY)
    .flat()
    .some((item) => item.modality === "vision");
  return `Nothing is published yet for ${empty.label}.${
    view.modality === "vision" && visionIsUnregistered
      ? " Vision means image input to the same five tasks, and no registered suite has a vision case yet."
      : ""
  }`;
}

function taskViewLines(view, counts) {
  const lines = [];
  const facets = selectedFacets(view);
  if (facets.length === 1) {
    const [{ label, facet }] = facets;
    lines.push(
      `${label}. ${plural(facet.cell_count, "published configuration")} in total. Toward a dedicated page: ${integer(
        facet.clean_entry_count,
      )} of the ${integer(GRADUATION_POLICY.minimum_entries)} clean entries and ${integer(
        facet.clean_family_count,
      )} of the ${integer(GRADUATION_POLICY.minimum_model_families)} registered model families needed.`,
      facet.eligible
        ? "Eligible. This label does not create a page; a dedicated page is a maintainer decision."
        : "Not eligible yet. Reaching both numbers is only a label and does not create a page.",
    );
  }
  if (counts.leftOut > 0) {
    lines.push(
      `${plural(counts.leftOut, "loaded result")} left out: no applicable case for this selection. That is not a fail or a zero.`,
    );
  }
  if (counts.hidden > 0) {
    lines.push(
      `${plural(counts.hidden, "more loaded result")} ${
        counts.hidden === 1 ? "matches but is" : "match but are"
      } hidden by the validity filter (${selectedLabel(elements.validityFilter)}).`,
    );
  }
  if (counts.unloaded) {
    lines.push(
      "Totals cover every published configuration. The table and its filters cover loaded results only.",
    );
  }
  return lines;
}

function render() {
  const query = elements.search.value.trim().toLocaleLowerCase();
  const taskView = taskMatrix === null ? null : currentView();
  if (taskView !== null) {
    elements.taskSortOption.disabled = taskView.task === "all";
    if (taskView.task === "all" && taskView.sort === "task") {
      elements.sort.value = "semantic";
    }
  }
  const hardware = elements.hardwareFilter.value;
  const validity = elements.validityFilter.value;
  const period = elements.periodFilter.value;
  const matchesControls = (entry) => {
    const haystack = `${entry.model.display_name} ${entry.model.source}`.toLocaleLowerCase();
    const matchesHardware = hardware === "all" || hardwareCategories(entry).includes(hardware);
    return (
      matchesHardware &&
      (!query || haystack.includes(query)) &&
      (taskView === null ||
        rowMatchesDimensions(taskRows.get(entry.submission_id), taskView))
    );
  };
  const hasApplicableCase = (entry) => {
    if (taskView === null) {
      return true;
    }
    const row = taskRows.get(entry.submission_id);
    return rowHasApplicableCase(row, taskMatrix.suites[row.suite], taskView);
  };
  const eligible = filterEntriesByValidity(entries, validity, period).filter(matchesControls);
  const filtered = eligible.filter(hasApplicableCase);
  const displayRanks = displayRankBands(entries);
  const taskKeys =
    taskView !== null && taskView.task !== "all"
      ? new Map(
          filtered.map((entry) => {
            const row = taskRows.get(entry.submission_id);
            return [
              entry.submission_id,
              taskSortKey(row, taskMatrix.suites[row.suite], taskView),
            ];
          }),
        )
      : null;
  const visible = sortedEntries(filtered, elements.sort.value, displayRanks, taskKeys);
  const shown =
    visible.length === entries.length
      ? `${integer(entries.length)} loaded result${entries.length === 1 ? "" : "s"}`
      : `${integer(visible.length)} of ${integer(entries.length)} loaded results shown`;
  const total = leaderboardIndex === null ? entries.length : leaderboardIndex.entry_count;
  const hasUnloadedResults = entries.length < total;
  elements.updated.textContent =
    hasUnloadedResults
      ? `${shown} | ${integer(entries.length)} of ${integer(total)} loaded`
      : shown;

  let hidden = 0;
  if (taskView !== null) {
    hidden =
      filterEntriesByValidity(entries, "all", period)
        .filter(matchesControls)
        .filter(hasApplicableCase).length - visible.length;
    showTaskViewStatus(
      taskViewLines(taskView, {
        leftOut: eligible.length - filtered.length,
        hidden,
        unloaded: hasUnloadedResults,
      }),
    );
    elements.showAllValidity.hidden = hidden === 0;
    elements.taskColumns.forEach((column, index) => {
      column.classList.toggle("task-selected", taskView.task === TASK_ORDER[index]);
    });
  }

  elements.body.replaceChildren();
  updateLoadMoreButton();
  if (visible.length === 0) {
    showStatus(emptyBoardMessage(taskView, validity, hidden, hasUnloadedResults));
    return;
  }

  visible.forEach((entry) =>
    addRow(entry, displayRanks.get(entry.submission_id), taskView),
  );
  elements.status.hidden = true;
  elements.table.hidden = false;
}

function emptyBoardMessage(taskView, validity, hidden, hasUnloadedResults) {
  if (entries.length === 0) {
    return "No benchmark results have been published yet.";
  }
  const facetMessage = taskView === null ? null : emptyFacetMessage(taskView);
  if (facetMessage !== null) {
    return facetMessage;
  }
  if (validity === "clean" && (taskView === null || hidden > 0)) {
    return "No clean loaded results match these filters. Legacy and non-clean results remain available through the validity filter.";
  }
  if (hidden > 0) {
    return "No loaded results in this reported state match these filters. Other states remain available through the validity filter.";
  }
  return hasUnloadedResults
    ? "No loaded results match these filters. More published results may match; load more results to expand the searchable set."
    : "No loaded results match these filters.";
}

function bindTaskRows(matrix, values, firstPosition, target) {
  values.forEach((entry, index) => {
    const row = bindTaskMatrixRow(matrix, entry, firstPosition + index);
    if (row === null) {
      throw new Error("Task matrix does not describe the loaded leaderboard.");
    }
    target.set(entry.submission_id, row);
  });
}

function applyViewFragment() {
  const view = parseViewFragment(location.hash);
  if (view === null) {
    return;
  }
  if (taskMatrix === null) {
    // A view link opened after a change is the newer choice once a matrix arrives.
    viewChosenByReader = false;
    return;
  }
  applyView(view);
  render();
}

function setSubmissionStatus(message, state) {
  elements.submissionStatus.textContent = message;
  elements.submissionStatus.classList.remove("submission-status-success", "submission-status-error");
  if (state === "success") {
    elements.submissionStatus.classList.add("submission-status-success");
  } else if (state === "error") {
    elements.submissionStatus.classList.add("submission-status-error");
  }
}

function clearCheckedSubmission(message, state = "error") {
  checkedSubmission = null;
  checkedSubmissionText = "";
  elements.copySubmission.disabled = true;
  elements.downloadSubmission.disabled = true;
  elements.continueSubmission.hidden = true;
  elements.submissionPreview.hidden = true;
  elements.previewProfile.textContent = "";
  elements.previewModel.textContent = "";
  elements.previewSuite.textContent = "";
  elements.previewHardware.textContent = "";
  setSubmissionStatus(message, state);
}

function showCheckedSubmission(submission, source) {
  checkedSubmission = submission;
  // Preserve the exact candidate bytes that the contributor reviewed locally.
  checkedSubmissionText = source;
  elements.previewProfile.textContent = submission.profile;
  elements.previewModel.textContent = submission.model.display_name;
  elements.previewSuite.textContent = submission.suite_version;
  const acceleratorPreview =
    submission.hardware.accelerators.length && submission.hardware.execution_mode !== "cpu_only"
    ? acceleratorSummary(submission.hardware)
    : "No accelerator used";
  elements.previewHardware.textContent = `CPU: ${submission.hardware.cpu.model} | ${acceleratorPreview} | ${decimal(
    submission.hardware.memory.system_gb,
  )} GB | ${submission.runtime.name} ${submission.runtime.version} | Runtime configuration: ${runtimeConfigurationText(
    submission.runtime_configuration,
  )}`;
  elements.submissionPreview.hidden = false;
  elements.copySubmission.disabled = false;
  elements.downloadSubmission.disabled = false;
  elements.continueSubmission.hidden = false;
  setSubmissionStatus(
    "The closed public shape looks right. This convenience check does not replace CLI and CI privacy checks or the trusted publication boundary. A matching content hash proves integrity, not that a run occurred.",
    "success",
  );
}

async function checkSubmissionFile() {
  const [file] = elements.submissionFile.files;
  if (!file) {
    clearCheckedSubmission("No file selected.", "neutral");
    return;
  }
  if (!file.name.toLocaleLowerCase().endsWith(".json")) {
    clearCheckedSubmission("Choose the minimized JSON file created by the test bench.");
    return;
  }
  if (file.size === 0 || file.size > MAX_SUBMISSION_BYTES) {
    clearCheckedSubmission("The file must be a non-empty JSON document no larger than 256 KB.");
    return;
  }

  setSubmissionStatus("Checking the file locally...", "neutral");
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (elements.submissionFile.files[0] !== file) {
      return;
    }
    if (bytes.byteLength > MAX_SUBMISSION_BYTES) {
      throw new Error("Submission data is larger than expected.");
    }
    const source = decodeStrictUtf8(bytes);
    const submission = parseStrictJson(source);
    showCheckedSubmission(await validateSubmission(submission), source);
  } catch (error) {
    clearCheckedSubmission(
      "This is not a valid minimized submission. Raw run reports and extra fields are not accepted.",
    );
  }
}

async function copyCheckedSubmission() {
  if (!checkedSubmissionText) {
    return;
  }
  try {
    await navigator.clipboard.writeText(checkedSubmissionText);
    setSubmissionStatus("Checked JSON copied. The file has not been uploaded.", "success");
  } catch (error) {
    setSubmissionStatus("Copying is unavailable in this browser. Download the checked copy instead.", "error");
  }
}

function downloadCheckedSubmission() {
  if (!checkedSubmission || !checkedSubmissionText) {
    return;
  }
  const blob = new Blob([checkedSubmissionText], { type: "application/json" });
  const downloadUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = downloadUrl;
  link.download = `${checkedSubmission.submission_id}.json`;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(downloadUrl), 0);
  setSubmissionStatus("Checked copy downloaded. The file has not been uploaded.", "success");
}

async function fetchBoundedJson(url, timeoutMilliseconds = DATA_FETCH_TIMEOUT_MS) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMilliseconds);
  try {
    const response = await fetch(url, {
      cache: "no-cache",
      credentials: "omit",
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new Error("Leaderboard data is unavailable.");
    }
    const contentLength = Number(response.headers.get("content-length"));
    if (Number.isFinite(contentLength) && contentLength > MAX_DATA_BYTES) {
      throw new Error("Leaderboard data is larger than expected.");
    }
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes.byteLength > MAX_DATA_BYTES) {
      throw new Error("Leaderboard data is larger than expected.");
    }
    return parseStrictJson(decodeStrictUtf8(bytes));
  } finally {
    clearTimeout(timeout);
  }
}

async function loadNextShard() {
  if (
    leaderboardIndex === null ||
    loadingShard ||
    nextShardNumber > leaderboardIndex.shard_count
  ) {
    return;
  }
  loadingShard = true;
  updateLoadMoreButton();
  try {
    const expectedId = shardId(nextShardNumber);
    const payload = await validateShard(
      await fetchBoundedJson(`${SHARD_URL_PREFIX}${expectedId}${SHARD_URL_SUFFIX}`),
      expectedId,
      leaderboardIndex.schema_version,
    );
    const remainingShards = leaderboardIndex.shard_count - nextShardNumber;
    const projectedEntryCount = entries.length + payload.entry_count;
    const remainingEntries = leaderboardIndex.entry_count - projectedEntryCount;
    if (
      shardRankingState.entryCount !== entries.length ||
      projectedEntryCount > leaderboardIndex.entry_count ||
      (remainingShards === 0) !== (remainingEntries === 0) ||
      remainingEntries < remainingShards ||
      !validateAndTrackShardRanking(
        shardRankingState,
        payload.entries,
        remainingShards === 0,
      )
    ) {
      throw new Error("Leaderboard shards are inconsistent with their index.");
    }
    const firstPosition = entries.length;
    for (const entry of payload.entries) {
      entries.push(entry);
    }
    nextShardNumber += 1;
    if (taskMatrix !== null) {
      try {
        bindTaskRows(taskMatrix, payload.entries, firstPosition, taskRows);
      } catch (error) {
        withdrawTaskMatrix();
      }
    }
    populateHardwareFilter(entries);
    render();
  } finally {
    loadingShard = false;
    updateLoadMoreButton();
  }
}

function leaderboardUnavailable() {
  resetLeaderboardState();
  elements.updated.textContent = "Leaderboard unavailable";
  elements.loadMore.hidden = true;
  showStatus("The leaderboard could not be loaded. Try again later or view the repository for current results.");
}

async function loadTaskMatrix() {
  if (!pageHasTaskView()) {
    return;
  }
  const generation = leaderboardGeneration;
  const schemaVersion =
    leaderboardIndex === null
      ? entries.every((entry) => Object.hasOwn(entry, "facet_id"))
        ? LEADERBOARD_SCHEMA_VERSION
        : null
      : leaderboardIndex.schema_version;
  const total = leaderboardIndex === null ? entries.length : leaderboardIndex.entry_count;
  if (total === 0) {
    return;
  }
  try {
    if (schemaVersion !== LEADERBOARD_SCHEMA_VERSION) {
      throw new Error("This leaderboard version has no task matrix.");
    }
    const matrix = validateTaskMatrix(await fetchBoundedJson(TASK_MATRIX_URL));
    if (generation !== leaderboardGeneration) {
      return;
    }
    const rows = new Map();
    if (matrix.leaderboard.entry_count !== total) {
      throw new Error("Task matrix does not match the leaderboard index.");
    }
    bindTaskRows(matrix, entries, 0, rows);
    taskMatrix = matrix;
    taskRows = rows;
    elements.taskViewFilters.hidden = false;
    elements.hardwareLabel.textContent = "Hardware";
    elements.taskSortOption.hidden = false;
    elements.table.classList.add("has-task-columns");
    for (const column of elements.taskColumns) {
      column.hidden = false;
    }
    populateHardwareFilter(entries);
    const view = viewChosenByReader ? null : parseViewFragment(location.hash);
    if (view !== null) {
      applyView(view);
    }
    render();
    if (viewChosenByReader) {
      writeViewFragment();
    }
  } catch (error) {
    // The board is already on screen. A task-view failure must never replace it.
    if (generation === leaderboardGeneration) {
      withdrawTaskMatrix();
      render();
    }
  }
}

async function loadLeaderboard() {
  resetLeaderboardState();
  try {
    const candidate = await fetchBoundedJson(DATA_URL);
    if (hasExactKeys(candidate, ["schema_version", "entry_count", "entries"])) {
      const payload = await validatePayload(candidate);
      leaderboardIndex = null;
      entries = payload.entries;
      populateHardwareFilter(entries);
      render();
    } else {
      leaderboardIndex = validateIndex(candidate);
      if (leaderboardIndex.shard_count > 0) {
        await loadNextShard();
      } else {
        populateHardwareFilter(entries);
        render();
      }
    }
  } catch (error) {
    leaderboardUnavailable();
    return;
  }
  await loadTaskMatrix();
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    CAPABILITIES,
    CONTEXT_WINDOW_BUCKETS,
    GRADUATION_POLICY,
    HARDWARE_CATEGORIES,
    MODALITIES,
    MODALITY_ORDER,
    QUANTIZATION_BUCKETS,
    RUNTIME_ENGINE_BUCKETS,
    SUITE_REGISTRY,
    TASK_MATRIX_URL,
    TASK_MATRIX_VERSION,
    TASK_ORDER,
    TASK_OUTCOMES,
    bindTaskMatrixRow,
    computeConfigCellDigest,
    computeSubmissionId,
    decodeStrictUtf8,
    displayRankBands,
    entryScoreIntervals,
    expectedRankBandOrder,
    filterEntriesByValidity,
    formatViewFragment,
    intervalsOverlap,
    parseStrictJson,
    parseViewFragment,
    plausibilityEvidenceText,
    resolveSuite,
    rowHasApplicableCase,
    rowMatchesDimensions,
    scorePercent,
    scoreEvidenceText,
    sortedEntries,
    summarizeFacets,
    taskCell,
    taskSortKey,
    validateEntry,
    validateFullRankBands,
    validateParameterScale,
    validateSubmission,
    validateTaskMatrix,
    validateIndex,
    validateModel,
    validatePayload,
    validateShard,
    createShardRankingState,
    fetchBoundedJson,
    validateAndTrackShardRanking,
    wilsonInterval,
  };
}

if (typeof document !== "undefined") {
  elements.search.addEventListener("input", render);
  for (const control of Object.values(viewSelects())) {
    // The older page has no task view controls.
    control?.addEventListener("change", () => {
      viewChosenByReader = true;
      render();
      writeViewFragment();
    });
  }
  elements.showAllValidity?.addEventListener("click", () => {
    elements.validityFilter.value = "all";
    render();
    writeViewFragment();
    // The button hides itself, so hand focus to the control it changed.
    elements.validityFilter.focus();
  });
  window.addEventListener("hashchange", applyViewFragment);
  elements.filters.addEventListener("submit", (event) => event.preventDefault());
  elements.submissionFile.addEventListener("change", checkSubmissionFile);
  elements.copySubmission.addEventListener("click", copyCheckedSubmission);
  elements.downloadSubmission.addEventListener("click", downloadCheckedSubmission);
  elements.loadMore.addEventListener("click", async () => {
    try {
      await loadNextShard();
    } catch (error) {
      leaderboardUnavailable();
    }
  });
  loadLeaderboard();
}
