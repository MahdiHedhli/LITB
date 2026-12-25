"use strict";

const path = require("path");

const [appSource] = process.argv.slice(2);
if (!appSource) {
  process.exit(2);
}

const { formatViewFragment, parseViewFragment } = require(path.resolve(appSource));

const full =
  "#view&task=coding&modality=text&context=over_8k_to_32k&quant=4_bit&engine=mlx" +
  "&hardware=integrated_gpu&validity=all&period=2026-01&sort=task";
const defaults = parseViewFragment("#view&validity=clean");

process.stdout.write(
  JSON.stringify({
    full_round_trip: formatViewFragment(parseViewFragment(full)) === full,
    full_view: parseViewFragment(full),
    reordered_is_canonicalized: formatViewFragment(
      parseViewFragment("#view&sort=latency&task=coding"),
    ),
    defaults: formatViewFragment(defaults),
    free_text_period_is_not_written: formatViewFragment({ ...defaults, period: "typed text" }),
    task_sort_without_task_is_not_written: formatViewFragment({ ...defaults, sort: "task" }),
    unknown_key: parseViewFragment("#view&task=coding&model=synthetic"),
    prototype_key: parseViewFragment("#view&constructor=all"),
    unknown_value: parseViewFragment("#view&task=translation"),
    duplicate_key: parseViewFragment("#view&task=coding&task=coding"),
    bad_period: parseViewFragment("#view&period=2026-13"),
    task_sort_without_task: parseViewFragment("#view&sort=task"),
    leaderboard_anchor: parseViewFragment("#leaderboard"),
    submit_anchor: parseViewFragment("#submit"),
    empty: parseViewFragment(""),
    over_long_value: parseViewFragment(`#view&task=${"a".repeat(41)}`),
    over_long_fragment: parseViewFragment(`#view${"&task=coding".repeat(10)}`),
  }),
);
