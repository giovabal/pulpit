---
paths:
  - "webapp_engine/config/**"
  - "webapp_engine/settings.py"
---

# Configuration files and their reach

`webapp_engine/config/secret_key.py` (run as a file by `setup.sh` / `setup.bat`, nothing of Pulpit imported) replaces `env.example`'s placeholder `SECRET_KEY=xxx` in a new `configuration/.env` with a random key and leaves any other key alone; settings warn at startup when the placeholder is still there under `OPEN` / `PROTECTED`.

The bare `.operations-*` baselines are committed in git and never written by the app: **Save as defaults** in the Operations panel writes a *new* gitignored `.operations-{crawl,structural}-<timestamp>` snapshot (via `tomlkit`, titled through a modal), and **Load defaults** applies the baseline or any snapshot back onto the form client-side (`webapp_engine/config/writer.py:write_baseline` can rewrite a baseline but is reserved for tests and future data migrations — no production caller). Factory-empty defaults in `webapp_engine/config/defaults.py` fill in when a file is missing or omits a key. Each file carries a `[meta]` block (`title`, `pulpit_version`, `generated_at`) so future Django data migrations can detect the writing release and rewrite the file when key names change. The files mostly just pre-populate the panel forms — the keys that also reach a command-line run, when the flag is left out, are `[scope].channel_types` (→ `DEFAULT_CHANNEL_TYPES`: the web app's in-target scope and both commands' `--channel-types` default), `[edges].weight_strategy` (→ `--edge-weight-strategy` default), the `[graph]` cosmetics (palette, dead-leaves colour, output dir), `[vacancy].max_candidates` (the vacancy card's candidate cap and `--vacancy-max-candidates` default), the near-copy parameters and `[edges].image_copy_distance`, `[computation].backbone_single_ties` and `jobs`, and on the crawl `[environment].depth` (the table in docs/operations-defaults.md; every other number takes the default its `--help` states, whatever the file says, while `calibrate` takes the panel's defaults for every graph option left out). `structural_analysis` refuses a number out of range before it builds anything (`Command._check_numbers`: `_NUMBER_FLOORS`, the limits of the panel's inputs, plus the FA2 iterations' form and an end date before the start date).

Key options:
- `[graph]` in `.operations-structural` — `community_palette` (committed baseline `vaporwave` with `community_palette_reversed = true`, so the most-vivid colours land on the largest communities; factory default `""`). Colouring by a label group uses each label's own colour; algorithmic strategies take the palette. `dead_leaves_color` (default `#596a64`), `output_dir` (default `graph`).
- `[scope].channel_types` in `.operations-crawl` (default `["CHANNEL"]`) — channel types in scope; becomes the `DEFAULT_CHANNEL_TYPES` setting.
