---
paths:
  - "network/tokens.py"
  - "network/community.py"
  - "runner/static/runner/js/token_builder.js"
  - "webapp_engine/map/js/labels.js"
---

# Measure and community-strategy tokens

**`network/tokens.py`** — the registry-agnostic core shared by measures and community strategies: `TokenParam` / `TokenSpec` / `TokenInstance` (token round-trip, parameter-suffix `key`, label annotation), `parse_tokens` (ordered, keyword + positional-shorthand params, `ALL` expansion, drop-once vs repeatable, dup detection; numbers must be finite, and a caller's `defaults` meet the same range checks), and `canonical_key`. `network.measures` and `network.community` each supply their own registry + a thin `*Instance` subclass.

**Community-strategy tokens.** Community strategies use the **same machinery**: `--community-strategies` is parsed by `network.community.parse_strategies` into `StrategyInstance` objects. `LEIDEN_CPM(resolution=…)` takes parameters and may repeat (e.g. a multi-resolution CPM scan), and so do the other entries of `community.PARAMETERISED_STRATEGIES` — `SBM`, `LEIDEN_TEMPORAL`, `SBM_ASSORTATIVE`, `CONSENSUS`; the rest are drop-once. Each instance's partition is stored under its suffixed `node['communities']` key and surfaces as a parameter-suffixed community column in CSV/GEXF/GraphML; `canonical_strategy_key` / `strategy_display_label` (Python) and `strategy_label` (`webapp_engine/map/js/labels.js`) strip/label it. The shared token grammar/parsing/suffixing lives in `network/tokens.py`; the Operations-panel drag-and-drop builder is the shared `runner/static/runner/js/token_builder.js`, instantiated once for measures and once for community strategies. A measure's community `basis` names a strategy **family** (e.g. `LEIDEN_CPM`) and resolves to the first selected instance of that family at compute time. CPM resolution now lives in the per-instance token, not in `[computation]` (a loader migration folds the old keys + `LEIDEN_CPM_COARSE/FINE` presets into tokens).
