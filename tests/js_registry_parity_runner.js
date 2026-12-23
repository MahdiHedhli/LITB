"use strict";

const path = require("path");

const [appSource] = process.argv.slice(2);
if (!appSource) {
  process.exit(2);
}

const app = require(path.resolve(appSource));

process.stdout.write(
  JSON.stringify({
    suites: app.SUITE_REGISTRY,
    capabilities: [...app.CAPABILITIES].sort(),
    modalities: [...app.MODALITIES].sort(),
    task_order: app.TASK_ORDER,
    modality_order: app.MODALITY_ORDER,
    context_window: app.CONTEXT_WINDOW_BUCKETS,
    quantization: app.QUANTIZATION_BUCKETS,
    runtime_engine: app.RUNTIME_ENGINE_BUCKETS,
    hardware: app.HARDWARE_CATEGORIES,
    outcomes: [...app.TASK_OUTCOMES],
    graduation: app.GRADUATION_POLICY,
    matrix_version: app.TASK_MATRIX_VERSION,
    matrix_url: app.TASK_MATRIX_URL,
  }),
);
