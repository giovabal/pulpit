---
paths:
  - "network/activity_layer.py"
  - "network/templates/network/activity.html"
  - "webapp_engine/map/js/activity.js"
---

# Activity over time in an export

**`network/activity_layer.py`** — The home page's monthly charts and cards in a `structural_analysis` export (`--activity`, **on by default** — `ResolvedOptions.do_activity`, panel *Outputs → Activity over time*, config `[outputs].activity`; `--no-activity` skips). `compute_activity(graph, start_date, end_date)` → `ActivityExport` (`payload` = `data/activity.json`, `tables` = `{monthly, reactions, totals}`), over `Scope(observed_channel_ids(graph), start, end)`: every `stats.series` figure (the `PANELS`' and the undrawn `FILE_SERIES`) for the whole scope (`Series.plain`, a mean / median / rate left empty in a month without a message) and for each `LabelGroup.splittable()` group, twice — the page's lines (`SPLIT_MAX_LABELS` + *Other*) and every label for the files (`max_labels=None`) —, the emoji breakdown (`series.emoji_series`, top `TOP_EMOJI` on the page, all in the file), the totals (`home_split.card_figures`, period-gated like the series, unlike the home cards) and the events. `payload["provisional"]` `{months, days, share}` and each panel's `growing` flag: `activity.js` shades those months and names them under the chart (`theme.band`). Whole range only, no per-period copy. Outputs: `exporter.write_activity_json` / `write_activity_csv` (`activity_<stem>.csv`, `TABLES`), `tables.write_activity_html` (`activity.html`, sections from `series.PANELS`, `webapp_engine/map/js/activity.js`, Chart.js + annotation plugin, *Split by* selector) / `write_activity_xlsx`; card `activity` in `network.pages`; `summary.json` options `activity`; `RunFacts.activity_months` → PARAMETERS.md. See docs/activity.md.
