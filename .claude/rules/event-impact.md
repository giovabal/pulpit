---
paths:
  - "network/event_impact.py"
  - "network/templates/network/event_impact.html"
  - "webapp_engine/map/js/event_impact.js"
---

# Event impact

**`network/event_impact.py`** — `--event-impact` (panel *Event impact*, `[outputs].event_impact`, `--event-window-weeks` / `[computation].event_window_weeks`, default 26): interrupted time series around each recorded `events.Event` (which now has an optional `labels` M2M scope, edited in Manage → Events). Weekly (local Monday) series of the full-range graph's observed channels — messages, forwards, active/new channels, in-scope citations (via `graph_builder.forward_messages_qs` / `reference_rows_qs`), imported share, Herfindahl concentration, cross-label share per partition group (labels resolved at the message date via `ChannelLabel.build_cache`; container groups through `LabelParent`) — counts on log1p, shares with a `MIN_SHARE_DENOMINATOR` floor. Unscoped event: segmented regression (level β2, slope β3); scoped: comparative ITS affected-vs-rest (group × post terms). Newey–West HAC within each stacked series (`_ols_hac`), in-time placebo p over every admissible break week (`_placebo_weeks(shape, …)`: the weeks holding the event's own window shape — as many weeks before and after as the event's fit, so an event cut by an edge of the data is ranked against placebos cut the same way, `_fit_at(…, shape)`), BH q across events × metrics per effect; confounded / insufficient / truncated flags. Outputs `data/event_impact.json`, `event_impact.html` (`event_impact.js`, Chart.js + annotation plugin), `event_impact.xlsx` / `.csv` (`effect_rows`, `series_rows`). `timeline_events` puts the events in `timeline.json`.
