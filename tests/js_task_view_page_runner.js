"use strict";

// Drives the page layer of site/app.js against the real index.html structure
// with a minimal document stub: no browser, no network, no dependency.

const fs = require("fs");
const path = require("path");

const [appSource, htmlSource, bundleDirectory, scenarioSource] = process.argv.slice(2);
if (!appSource || !htmlSource || !bundleDirectory || !scenarioSource) {
  process.exit(2);
}

const html = fs.readFileSync(htmlSource, "utf8");

class ClassList {
  constructor(value) {
    this.names = new Set(value.split(/\s+/u).filter(Boolean));
  }

  add(...names) {
    names.forEach((name) => this.names.add(name));
  }

  remove(...names) {
    names.forEach((name) => this.names.delete(name));
  }

  contains(name) {
    return this.names.has(name);
  }

  toggle(name, force) {
    if (force) {
      this.names.add(name);
    } else {
      this.names.delete(name);
    }
  }
}

class StubElement {
  constructor(tagName, attributes = {}) {
    this.tagName = tagName;
    this.attributes = attributes;
    this.hidden = Object.hasOwn(attributes, "hidden");
    this.disabled = Object.hasOwn(attributes, "disabled");
    this.classList = new ClassList(attributes.class ?? "");
    this.children = [];
    this.text = "";
    this.listeners = {};
    this.selectedIndex = 0;
    this.plainValue = attributes.value ?? "";
  }

  set className(value) {
    this.classList = new ClassList(value);
  }

  get textContent() {
    return this.children.length === 0
      ? this.text
      : this.children.map((child) => child.textContent).join(" ");
  }

  set textContent(value) {
    this.children = [];
    this.text = String(value);
  }

  get options() {
    return this.children;
  }

  get value() {
    return this.tagName === "select"
      ? (this.children[this.selectedIndex]?.value ?? "")
      : this.plainValue;
  }

  set value(value) {
    if (this.tagName === "select") {
      this.selectedIndex = this.children.findIndex((option) => option.value === value);
    } else {
      this.plainValue = String(value);
    }
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
  }

  append(...nodes) {
    this.children.push(...nodes);
  }

  replaceChildren(...nodes) {
    this.children = nodes;
    this.text = "";
    this.selectedIndex = 0;
  }

  addEventListener(type, listener) {
    this.listeners[type] = listener;
  }

  focus() {
    global.document.activeElement = this;
  }
}

function parseAttributes(source) {
  return Object.fromEntries(
    [...source.matchAll(/([a-z-]+)(?:="([^"]*)")?/gu)].map(([, name, value]) => [
      name,
      value ?? "",
    ]),
  );
}

function buildDocument() {
  const byId = new Map();
  const taskColumns = [];
  for (const [, tagName, source] of html.matchAll(/<([a-z0-9]+)((?:\s+[^<>]*)?)>/gu)) {
    const attributes = parseAttributes(source);
    if (attributes.id !== undefined) {
      byId.set(attributes.id, new StubElement(tagName, attributes));
    } else if (tagName === "th" && attributes.class === "task-column") {
      taskColumns.push(new StubElement(tagName, attributes));
    }
  }
  for (const [, id, body] of html.matchAll(/<select id="([^"]+)"[^>]*>(.*?)<\/select>/gsu)) {
    const select = byId.get(id);
    for (const [, source, label] of body.matchAll(/<option([^>]*)>([^<]*)<\/option>/gu)) {
      const option = new StubElement("option", parseAttributes(source));
      option.textContent = label;
      select.append(option);
      if (Object.hasOwn(option.attributes, "selected")) {
        select.selectedIndex = select.children.length - 1;
      }
    }
  }
  return {
    activeElement: null,
    createElement: (tagName) => new StubElement(tagName),
    querySelector: (selector) => {
      const option = /^#([a-z-]+) option\[value='([a-z]+)'\]$/u.exec(selector);
      return option === null
        ? byId.get(selector.slice(1)) ?? null
        : byId.get(option[1]).children.find((item) => item.value === option[2]) ?? null;
    },
    querySelectorAll: (selector) => (selector === "th.task-column" ? taskColumns : []),
    byId,
    taskColumns,
  };
}

function stubFetch(edit, { missing, matrixGate }) {
  const requested = [];
  global.fetch = async (url) => {
    const name = path.basename(url);
    requested.push(name);
    const source = path.join(bundleDirectory, name);
    let body =
      fs.existsSync(source) && !missing.includes(name)
        ? fs.readFileSync(source, "utf8")
        : null;
    if (name === "task-matrix.json") {
      await matrixGate;
      body = edit(body);
    }
    const bytes = Buffer.from(body ?? "", "utf8");
    return {
      ok: body !== null,
      headers: { get: () => String(bytes.byteLength) },
      arrayBuffer: async () =>
        bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    };
  };
  return requested;
}

const MATRIX_EDITS = {
  none: (body) => body,
  missing: () => null,
  truncated: (body) => body.slice(0, -40),
  swapped_rows: (body) => {
    const matrix = JSON.parse(body);
    matrix.rows.reverse();
    return JSON.stringify(matrix);
  },
  other_record: (body) => {
    // As after an update to the board that the cached matrix has not caught up with.
    const matrix = JSON.parse(body);
    matrix.rows[0].submission_id = "0".repeat(64);
    return JSON.stringify(matrix);
  },
  last_row_validity: (body) => {
    // Structurally valid, so only binding the last entry can reject it.
    const matrix = JSON.parse(body);
    const row = matrix.rows.at(-1);
    row.validity = row.validity === "nonquiescent" ? "degraded_midrun" : "nonquiescent";
    const { summarizeFacets } = require(path.resolve(appSource));
    matrix.facets = summarizeFacets(matrix);
    return JSON.stringify(matrix);
  },
};

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

// Long enough for a delivered matrix to be validated, bound, and rendered.
async function settleFully() {
  for (let tick = 0; tick < 50; tick += 1) {
    await settle();
  }
}

async function waitFor(condition) {
  for (let attempt = 0; attempt < 5000; attempt += 1) {
    if (condition()) {
      return;
    }
    await settle();
  }
  throw new Error("The page did not settle.");
}

function snapshot(page, location) {
  const element = (id) => page.byId.get(id);
  const table = element("leaderboard-table-shell");
  const rows = table.hidden ? [] : element("leaderboard-body").children;
  return {
    ids: rows.map((row) => row.children[0].children[1].textContent.replace(/^\S+ /u, "")),
    cells: [...new Set(rows.map((row) => row.children.length))],
    task_cells: Object.fromEntries(
      rows.map((row) => [
        row.children[0].children[1].textContent.replace(/^\S+ /u, ""),
        row.children
          .filter((cell) => cell.classList.contains("task-cell"))
          .map((cell) => cell.textContent),
      ]),
    ),
    board: rows.map((row) => row.textContent),
    updated: element("leaderboard-updated").textContent,
    status: element("leaderboard-status").hidden
      ? null
      : element("leaderboard-status").textContent,
    task_status: (element("task-view-status")?.children ?? []).map((line) => line.textContent),
    task_status_hidden: element("task-view-status")?.hidden ?? true,
    filters_hidden: element("task-view-filters")?.hidden ?? true,
    table_has_task_columns: table.classList.contains("has-task-columns"),
    hardware_label: element("hardware-filter-label")?.textContent ?? null,
    columns_hidden: page.taskColumns.map((column) => column.hidden),
    selected_columns: page.taskColumns.map((column) =>
      column.classList.contains("task-selected"),
    ),
    show_all_hidden: element("show-all-validity")?.hidden ?? true,
    task_sort_disabled:
      element("sort-results").children.find((option) => option.value === "task")?.disabled ??
      true,
    task: element("task-filter")?.value ?? null,
    sort: element("sort-results").value,
    validity: element("validity-filter").value,
    hardware_options: element("hardware-filter").children.map((option) => option.value),
    load_more_hidden: element("load-more-results").hidden,
    hash: location.hash,
    focus: page.activeElement?.attributes.id ?? null,
  };
}

// Steps in `before_matrix` run on the rendered board while the matrix request is
// still open. `missing` names bundle files that fail to load.
async function runScenario({
  matrix = "none",
  hash = "",
  missing = [],
  before_matrix: beforeMatrix = null,
  steps = [],
}) {
  let deliverMatrix = () => {};
  const matrixGate =
    beforeMatrix === null
      ? null
      : new Promise((resolve) => {
          deliverMatrix = resolve;
        });
  const requested = stubFetch(MATRIX_EDITS[matrix], { missing, matrixGate });
  delete require.cache[require.resolve(path.resolve(appSource))];
  delete global.document;
  const edited = require(path.resolve(appSource));
  delete require.cache[require.resolve(path.resolve(appSource))];

  const page = buildDocument();
  const location = { hash, pathname: "/", search: "" };
  const windowListeners = {};
  global.document = page;
  global.location = location;
  global.window = {
    addEventListener: (type, listener) => {
      windowListeners[type] = listener;
    },
  };
  global.history = {
    replaceState: (_state, _title, url) => {
      location.hash = url.includes("#") ? url.slice(url.indexOf("#")) : "";
    },
  };
  require(path.resolve(appSource));
  const hasTaskView =
    edited.TASK_MATRIX_URL !== undefined && page.byId.has("task-view-filters");

  const snapshots = [];
  const run = async (step) => {
    if (step.click !== undefined) {
      const shards = requested.length;
      page.byId.get(step.click).listeners.click();
      if (step.click === "load-more-results") {
        await waitFor(
          () => requested.length > shards && !page.byId.get(step.click).disabled,
        );
      }
    } else if (step.hash !== undefined) {
      location.hash = step.hash;
      windowListeners.hashchange();
    } else {
      const control = page.byId.get(step.set);
      control.value = step.value;
      (control.listeners.change ?? control.listeners.input)();
    }
    snapshots.push(snapshot(page, location));
  };
  if (beforeMatrix !== null) {
    await waitFor(() => requested.includes("task-matrix.json"));
    for (const step of beforeMatrix) {
      await run(step);
    }
    deliverMatrix();
    await settleFully();
  } else if (hasTaskView) {
    await waitFor(
      () =>
        !page.byId.get("task-view-filters").hidden ||
        !page.byId.get("task-view-status").hidden,
    );
  } else {
    await waitFor(() => page.byId.get("leaderboard-updated").textContent !== "");
    await settleFully();
  }
  snapshots.push(snapshot(page, location));
  for (const step of steps) {
    await run(step);
  }
  return { requested, snapshots };
}

(async () => {
  const scenarios = JSON.parse(fs.readFileSync(scenarioSource, "utf8"));
  const results = {};
  for (const [name, scenario] of Object.entries(scenarios)) {
    results[name] = await runScenario(scenario);
  }
  process.stdout.write(JSON.stringify(results));
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
