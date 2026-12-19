---
paths:
  - "backoffice/api/views.py"
  - "backoffice/api/maintenance.py"
  - "backoffice/api/palettes.py"
---

# The /manage/ API

**`backoffice/api/views.py`** — DRF viewsets backing each section: `ChannelViewSet` (list/retrieve/update; exposes read-only `current_labels` + nested `labels` — the channel's `ChannelLabel` periods; `bulk-assign` replaces each selected channel's periods *within one label's group* with a single period), `ChannelLabelViewSet` (full CRUD with overlap validation inside a partition group; `?channel=` filter — drives the per-channel periods editor), `LabelGroupViewSet`, `LabelViewSet`, `SearchTermViewSet`, `EventTypeViewSet`, `EventViewSet`, `UserViewSet` (full CRUD; email = username), `ChannelVacancyViewSet` (full CRUD), `MessageTagViewSet` (CRUD + `merge` + `next-color`; backs Manage → Tags) and `MessageTaggingViewSet` (list — `?message=` returns that message's post's tags — create/note-update/delete, plus `for-messages/?ids=` for a page's chips; create by `tag_name` makes the tag on the fly), and `ProjectView` (a `RetrieveUpdateAPIView` at `GET/PUT /manage/api/project/` backing the singleton project dossier — not a router viewset, since there is exactly one row).

**`backoffice/api/maintenance.py`** — `GET /manage/api/maintenance/` returns engine, on-disk size, and the catalog of available strategies; `POST /manage/api/maintenance/optimize/` runs the selected strategies (default = all) sequentially, stopping at the first failure, and returns per-step timings plus size before/after. `_run` returns the reason a step could not complete (a busy WAL checkpoint), shown as the step's error; a database exception is logged and the step's error names only its kind, as its text can carry the statement and the installation's paths. Supports SQLite (`ANALYZE`, `PRAGMA optimize`, `wal_checkpoint(TRUNCATE)`, `VACUUM`) and PostgreSQL (`ANALYZE`, `VACUUM ANALYZE`).

**`backoffice/api/palettes.py`** — `GET /manage/api/palettes/<name>/colors/?count=N` returns `N` hex colours sampled from a [colorcet](https://colorcet.holoviz.org/) palette (categorical glasbey palettes in order, continuous palettes evenly-spaced across the gradient). Backs the Manage › Labels **Recolor** button, which applies a palette across a label group's labels. The sampling helpers (`colorcet_palette_names`, `colorcet_colors`) live in `webapp/utils/colors.py` alongside the pypalettes graph-palette helpers; the friendly palette names are injected into the Labels page via `LabelsView` context + `json_script`.
