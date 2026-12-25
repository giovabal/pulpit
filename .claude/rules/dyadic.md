---
paths:
  - "network/mrqap.py"
  - "network/dyads.py"
---

# Dyadic regression and the dyadic bundle

**`network/mrqap.py`** — `--mrqap` (panel *Dyadic regression*, `[outputs].mrqap`, `--mrqap-permutations` / `[computation].mrqap_permutations`, default 1000): OLS of `tie` (LPM) and `log1p(citations)` over every ordered pair of observed channels labelled in every used partition group (`build_design` → `Design`; groups need ≥ 2 labels and ≥ `MRQAP_MIN_GROUP_COVERAGE` coverage) on same-label dummies, reverse tie, sender/receiver log activity and log audience; p-values by double semi-partialling (Dekker, Krackhardt & Snijders 2007) via Frisch–Waugh–Lovell updates. Not fitted (`skipped`) without a tie between the actors or with no more pairs than parameters (three channels). A model whose outcome does not vary or is given back exactly (1 − R² ≤ `MRQAP_EXACT_FIT_TOLERANCE`) has `t` and `p` None on every coefficient. Computed before the community metrics and attached as `CommunityTableData["mrqap"]` → `network_metrics.json`, the `MRQAP models` / `MRQAP coefficients` XLSX sheets and `data/mrqap.json` (+ per period). See docs/dyadic-models.md.

**`network/dyads.py`** — `--dyadic-export` (`[outputs].dyadic_export`): `write_dyadic_bundle` writes `dyads/` (`actors.csv`, `edgelist.csv`, `events.csv`, `dyads.csv` with `--mrqap`, `waves/wave_<period>.csv` + `presence.csv` from the timeline years via `wave_of` and the timeline entries' private `_dyad_wave`, `README.md`). `citation_events` lists forwards / mentions through `graph_builder.forward_messages_qs` / `reference_rows_qs` — the querysets `build_graph` aggregates — plus the graph's near-copies and image copies, kept only on graph edges, so per-pair counts equal `weight_forwards` / `weight_mentions` / `weight_copies` / `weight_image_copies`.
