# Operations defaults & configuration

This page describes how the Operations panel, the CLI, and the saved snapshot files relate, and what the **Save as defaults**, **Load defaults**, and **Write CLI command** buttons actually do.

The short version: every analyst-tunable option flows through one of three layers — `.env`, the `.operations-*` snapshot files, or the live form — and each layer has a single responsibility. The Operations panel reads the snapshot files to pre-populate the form; the CLI reads the explicit flags you pass — feature toggles never fall back to the files, only a few scope and cosmetic defaults do (listed below). There is no silent settings-fallback chain for what the commands *do*.

For the exhaustive per-setting tables (every key, type, and built-in default) see the [Configuration reference](configuration.md).

---

## The three layers

1. **`configuration/.env`** — credentials and deployment infrastructure: Telegram API keys + client tuning, database, secret key, `WEB_ACCESS`, locale, project identity. Read once at startup by `python-decouple`; restart the server after editing. Comments must live on their own line — `python-decouple` does not strip inline `#` comments.
2. **`configuration/.operations-{crawl,structural}`** — bundled "Pulpit defaults" TOML baselines that pre-populate the Operations-panel forms. Each opens with a `[meta]` block (`title`, `pulpit_version`, `generated_at`) and is committed in git so a fresh checkout already has working form defaults. Primarily the Operations panel reads these; a few keys also serve as runtime defaults beyond the panel — `[scope].channel_types` becomes the `DEFAULT_CHANNEL_TYPES` setting (the web app's in-target scope and both commands' `--channel-types` default), `[edges].weight_strategy` is the `--edge-weight-strategy` fallback, and the `[graph]` keys (community palette, dead-leaves colour, output dir) back the matching flags. Feature toggles (phases, outputs, measures, strategies) are never read from these files by the CLI. When a file is missing or omits a key, the loader fills in from the factory-empty defaults in `webapp_engine/config/defaults.py` (everything off, every list empty).
3. **`configuration/.operations-{stem}-{timestamp}`** — gitignored timestamped snapshots written by **Save as defaults**. They never overwrite the baseline and never affect startup pre-population; they're loaded on demand when the user picks one from the **Load defaults** picker. Each snapshot's `[meta]` block records the title (max 120 chars; required), the Pulpit version, and the UTC timestamp.

For the per-key reference of each TOML section, see [Configuration reference](configuration.md).

---

## The three Operations-panel buttons

All three sit in the footer of the Crawl-channels and Structural-analysis forms, styled in the project's indigo accent palette.

### Save as defaults

Click → modal asks for a **title** (e.g. *"Production crawl, no media"*) → `POST /operations/defaults/<task>/` with the form data + the title → server writes a new `.operations-{stem}-{timestamp}` file with a `[meta]` block carrying the title.

The committed baseline is read-only via the API. Saves always create a new file; duplicate titles are allowed (uniqueness comes from the filename's timestamp). Same-second collisions advance the timestamp by 1 second so concurrent saves don't overwrite each other.

Server-side validation (`_validate_post_constraints` in `runner/views.py`) rejects inconsistent inputs before writing — e.g. a `consensus_matrix` request with fewer than two non-metadata (non-LABELGROUP) community strategies, a negative `amount` (`< 0`) for `search_channels`, an empty `project_dir` for `compare_analysis`.

### Load defaults

Click → modal calls `GET /operations/defaults/<task>/` → renders a list of every available snapshot (baseline + user files), newest first, each row showing the title, a human-readable timestamp (`YYYY-MM-DD HH:MM UTC`), and the Pulpit version that wrote it → clicking a row fetches `GET /operations/defaults/<task>/<id>/` and applies its values to the live form via JS.

Loading is purely client-side: nothing is persisted until you click Save or Run again. The baseline always appears (you can always reset to "Pulpit defaults"); user snapshots only appear if they exist.

### Write CLI command

Click → `POST /operations/write-cli-command/<task>/` runs the same `_validate_post_constraints` + `_build_args` path the Run endpoint uses, and returns the exact `python manage.py <task> --flag1 --flag2 …` string the form would launch. The string is rendered in a red preview pane below the form; the args are `shlex.quote`-d so multi-word values stay shell-safe.

The same validation rules apply: an inconsistent form returns 400 with a clear error toast instead of a preview.

The preview persists until you click **Write CLI command** again (or refresh the page).

---

## CLI semantics — every flag is explicit

Bare invocations are now no-ops:

```sh
python manage.py crawl_channels         # exits in <1 s, no Telegram traffic
python manage.py structural_analysis    # exits with "Nothing to do — …"
```

If you want the CLI to do work, pass the flags explicitly. The Operations panel does this automatically for every checkbox (using `--flag` / `--no-flag` pairs), so panel-driven runs are unaffected. The "Write CLI command" button is the easiest way to discover the right flag combination — copy what it generates and paste into a script.

The no-op rule covers feature toggles. Scope and cosmetic options keep config-derived defaults so an explicitly requested phase behaves sensibly when they're omitted: `--channel-types` falls back to `DEFAULT_CHANNEL_TYPES` (`[scope].channel_types`), `--edge-weight-strategy` to `[edges].weight_strategy`, and `--community-palette` / `--dead-leaves-color` to the `[graph]` entries.

A few tuning values read the file too when their flag is left out, and only these:

| Flag left out | Read from |
|---|---|
| `--near-copy-threshold`, `--near-copy-min-tokens`, `--near-copy-shingle-size` | `[edges].near_copy_threshold` / `near_copy_min_tokens` / `near_copy_shingle_size` |
| `--image-copy-distance` | `[edges].image_copy_distance` |
| `--backbone-single-ties` | `[computation].backbone_single_ties` |
| `--jobs` | `[computation].jobs` |
| `--vacancy-max-candidates` | `[vacancy].max_candidates` |
| `--environment-depth` (`crawl_channels`) | `[environment].depth` in `.operations-crawl` |
| `--download-timeout` (`crawl_channels`) | `TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT` in `.env` |

Every other number — the robustness, dominance and vacancy settings, the windows, the thresholds — takes the default its `--help` states, whatever the file says: `[robustness].alpha = 0.1` in the file changes the form's starting value, not a command-line run. Whichever way a value was resolved, the export's `summary.json` records it, and `python rerun_export.py NAME` writes every one of them out as a flag.

`calibrate` reads the file for more: a graph option left out there takes the Operations panel's default (or the export's, with `--like-export`), since a calibration is meant to check the network an analysis run from the form would build. The same flags left out of `structural_analysis` and of `calibrate` can therefore give two networks; the Analysis page says when an export's network was not the one calibrated.

Both spellings are accepted for these flags:

| Canonical | Alias |
|---|---|
| `--graph-2d` | `--2dgraph` |
| `--graph-3d` | `--3dgraph` |
| `--layouts-2d` | `--2dlayouts` |
| `--layouts-3d` | `--3dlayouts` |
| `--fix-holes` | `--fixholes` |
| `--fetch-recommended` | `--fetch-recommended-channels` |

---

## Editing a snapshot file by hand

You can. The loader silently strips:
- `[meta]` (never deep-merged into the live settings — it's informational).
- Top-level `pulpit_version` / `generated_at` keys.
- `[telegram]` blocks (those settings live in `.env`).
- Alternative key spellings (e.g. `messages.fixholes`, `layouts.two_d`) — automatically translated to their canonical form.

Re-saving a hand-edited file through the Operations panel rewrites it with the canonical key names + a fresh `[meta]` block.

---

## Wiring a new option through the system

When you add an option that the analyst should be able to tweak:

1. **Schema** — add the key + factory-empty default value to `CRAWL_DEFAULTS` / `STRUCTURAL_DEFAULTS` in `webapp_engine/config/defaults.py`, under the matching section.
2. **Settings binding** — read it from `_crawl.X.Y` / `_structural.X.Y` in `webapp_engine/settings.py` and expose it under a `CRAWL_*` / `SA_*` name.
3. **Form** — add an `<input name="…">` in `runner/templates/runner/operations.html`, with a `{% if ad.X %}checked{% endif %}` / `{% if "X" in ad.sa_X %}…` clause referencing the matching `ad` key.
4. **OperationsView ad dict** — add `"X": settings.X` in `runner/views.py`'s `OperationsView.get`.
5. **TASK_DEFAULT_SPECS** — add `(post_key, "section.key", kind)` so "Save as defaults" persists the value through the round-trip.
6. **TASK_ARG_SPECS** — add the kind that emits the matching CLI flag(s).
7. **CLI argparse** — add the flag in the management command, with `default=None` and the appropriate type/action; resolve via `_o(key, default)` (structural_analysis) or `_resolve_optional_bool(options[key])` (crawl_channels).
8. **Bundled baseline** — if you want the option non-empty by default, add it under the matching section in the committed `.operations-{crawl,structural}` file.

The `TASK_DEFAULT_SPECS` walker (`_form_to_toml_payload` and `_toml_to_form_payload` in `runner/views.py`) drives both Save and Load. Anything in the spec round-trips automatically; anything outside the spec (export name, start/end dates, scope filter, etc.) is per-run only.

---

## Why two formats?

`.env` uses dotenv (`KEY=value`) because that's the universal convention for environment variables — Docker Compose's `env_file`, CI/CD secret injectors, IDE runtime configs, and `direnv` all read it natively. Pulpit's `.env` carries exactly what the convention serves: credentials and per-deployment switches.

The `.operations-*` files use TOML because their schema is hierarchical (per-section), typed (booleans, integers, floats, strings, lists), and benefits from comment preservation across rewrites (`tomlkit`). TOML is the modern Python project-config standard (`pyproject.toml`). YAML's indentation-sensitive type inference would be a hand-edit hazard; JSON disallows comments; INI loses both types and comments on rewrite; Python config files are an execution-time security hole.

The split mirrors the audience: `.env` is sysadmin / deployment territory; `.operations-*` is analyst territory. They have different update cadences and different sets of consumers, and keeping them in their respective natural formats avoids forcing one user group to learn the other's idiom.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
