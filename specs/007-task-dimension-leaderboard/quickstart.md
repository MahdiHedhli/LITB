# Quickstart: Task-by-dimension leaderboard view

The repository's `site/` directory holds the committed leaderboard only, so opening it directly
shows the standard board. Build the Pages bundle to see the task view:

```sh
bundle="$(mktemp -d)"
cp site/index.html site/app.js site/styles.css "$bundle/"
python3 scripts/build_leaderboard.py --bundle-output-dir "$bundle/data"
python3 -m http.server --directory "$bundle" --bind 127.0.0.1 8000
```

The build prints the usual bundle line and `task matrix built: N rows`. `$bundle/data/` then holds
`leaderboard.json`, the shards, and `task-matrix.json`.

Check in the browser:

1. The default view lists clean results, says how many loaded results the validity filter hides,
   and offers `Show all reported states`.
2. Five task columns show outcomes. Rows from schema 1.0 records say "tag from registry".
3. Choosing a task, modality, context window, quantization, or runtime engine filters the same
   table. `Vision (image input)` says nothing is published yet.
4. With one facet selected, the status line names the dimension and value and shows how
   many of the 25 clean entries and 5 registered model families needed it has.
5. The address bar fragment reopens the same view in a new tab.
6. Delete `"$bundle/data/task-matrix.json"` and reload: the page is the standard board with one
   line saying the task view is unavailable.

Nothing in this procedure writes under `site/data/`. Confirm with
`python3 scripts/build_leaderboard.py --check` and `git status --short site/data`.
