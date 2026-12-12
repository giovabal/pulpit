---
paths:
  - "network/management/commands/structural_analysis.py"
---

# The structural_analysis command

**`network/management/commands/structural_analysis.py`** — Orchestrates the full export pipeline. Writes atomically: all output goes to `exports/<name>.tmp/`, which is renamed to `exports/<name>/` only after `summary.json` is written as the final step (each timeline period is staged in a `.period-*` folder inside it, not the system temp). The run holds `runner.tmp_dir.export_in_progress(name)` (`exports/<name>.lock`, entered after the no-op bail through the `self._held` ExitStack) from start to end, so a second run of the same name gets a `CommandError`; leaving it removes `<name>.tmp/` however the run ends (published = already renamed; error, Ctrl-C), never `.old/`. The panel's Abort kills it outright (no `sigterm_exits`: a Python handler would wait for the current C-level computation), and the wrapper deletes the staging from the cleanup note (`runner.control.removed_if_killed`). A `.tmp` left by any other kill is removed at the start of the next export with the same name, or by Maintenance → Temporary files.
