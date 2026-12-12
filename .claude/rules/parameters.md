---
paths:
  - "network/parameters.py"
---

# PARAMETERS.md and the fixed parameters

**`network/parameters.py`** — `PARAMETERS.md`, written at every export's root (inside the atomic `.tmp`, before `summary.json`): the run options as resolved (`ResolvedOptions` + `RunFacts` — γ used, resolved MODULEROLE basis, FA2 iterations, …) and the **fixed parameters**, which each analysis module declares next to its constants in a module-level `FIXED_PARAMETERS` tuple of `FixedParameter(name, value, scope, affects, source, note)` — the live constant, never a copy. Library defaults the code relies on are named as constants and passed explicitly so they are declared too. `scope` (`graph`, `measure:<TOKEN>`, `strategy:<FAMILY>`, `layout:<TOKEN>`, `robustness`, … — `SCOPES` / `SCOPE_PREFIXES`) decides whether a parameter is listed: `active_scopes(opts)` derives the scopes that ran; one setting serving several scopes is declared once per scope with identical text and listed once (`(name, source)` dedupe). Modules collected: `PARAMETER_MODULES`. When you add a constant, threshold, seed or library default that changes a result, declare it.
