---
paths:
  - "network/periods.py"
  - "webapp_engine/map/js/year_nav.js"
---

# The timeline's periods

**`network/periods.py`** — The timeline's periods (`Period(key, label, start, end, index)`, `build_periods(step, window_months, first_day, last_day, clamp_start=, clamp_end=)`): `--timeline-step year|quarter|month` (keys `2024` / `2024Q1` / `2024-03`, sorting in time order, never colliding with the compare `data_2/`) and optional `--timeline-window N` trailing sliding windows (key = the step the window ends with; only full windows kept; `overlapping()`). The command's `_timeline_periods` (DB bounds in local days, clamped to --startdate/--enddate) feeds the period loop (`_run_period_export(period, …)` → `data_<key>/`, timeline entry `**period.as_dict()`), `_compute_temporal_partitions` and `_compute_ban_replay` through the shared `_build_period_graph`. LEIDEN_TEMPORAL (slices keyed by period key, in order), the ban replay (`ban_replay_rows(..., order=, labels=)`, pre/post = neighbouring periods, rows carry `period` + `label`) and the dyadic waves (`wave_<key>.csv`) need disjoint periods: refused / skipped under a window. `data/timeline.json` = `{step, window_months, overlapping, periods, events}`; the viewers read it through `utils.js` `readTimeline` (old `{years}` still accepted), `periodDataDir`, and skip the timeline on a compare page (`isCompareDataDir`); `year_nav.js` switches to ◀ select ▶ above 12 periods and marks periods holding events; `graph.js`/`graph3d.js` preload up to 12 periods, beyond that lazy-load with neighbour prefetch.
