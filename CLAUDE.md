# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Working rules

- **NEVER run `git add`, `git commit`, or `git push` unless the user explicitly requests that exact operation in their message.** Each operation requires its own explicit instruction: "commit" authorises a commit only; "push" authorises a push only; "commit and push" authorises both. After finishing any code change — however large or small — stop completely. Do not commit. Do not push. Do not revert and push. Wait for the user to send a separate message.
- Committing and pushing directly to the `main` branch is fine — no need to create a feature branch first when the user asks to commit or push (still only do so when explicitly requested, per the rule above).
- Run `ruff check . --fix && ruff format .` before declaring any code change done.
- **Every `.js` and `.css` file you edit must be beautified before committing** — run `python beautify.py` (all tracked JS/CSS) or `python beautify.py <paths>` for just the files you touched; `--check` reports what would change without writing. `beautify.py` wraps `jsbeautifier` / `cssbeautifier` (in `requirements_dev.txt`) and is the single home of the house style — JS 4-space indent with inline braces preserved, CSS 2-space indent — so never call `js-beautify` / `css-beautify` directly, or the next run will churn the file back. This is the JS/CSS counterpart of `ruff format` and applies to `webapp_engine/map/`, `backoffice/static/`, `webapp/static/`, and `runner/static/`; inline `<script>` / `<style>` blocks in Django templates are out of scope.
- Smoke-test changes with a quick `python -c "..."` call where practical before finishing.
- The whole suite: `python manage.py test --parallel auto` (about a minute). A test class that starts real processes (`network.workers.Workers(2)`, a calibration with `jobs=2`) must carry `@tag(STARTS_PROCESSES)` (`webapp_engine/test_runner.py`): Django's parallel pool processes are daemonic and cannot start any, and a worker of that pool that dies leaves the run waiting for ever; tagged classes run in the main process after the pool.
- CI (`.github/workflows/ci.yml`) runs the linters in check mode and the suite on Python 3.12, 3.13 and 3.14 with what `requirements.txt` installs, so without graph-tool, then once through `setup.sh` with it. A test that needs graph-tool skips without it (`HAS_GRAPH_TOOL`), and no test reads the words of one of Python's own errors: they change from a version to the next.
- When you touch any first-party JavaScript (`webapp_engine/map/js/`, `backoffice/static/`, `webapp/static/`), run `npm run lint:js` (ESLint flat config in `eslint.config.mjs`; requires `npm install` once). Inline `<script>` JS in Django templates is not in scope of this linter.
- When you touch the static-export HTML files (`webapp_engine/map/*.html`), run `npm run lint:html` to catch accessibility regressions (requires `npm install` once). Django templates are not in scope of this linter.
- `npm run lint` runs both JS and HTML linters.
- **Never mention a specific project in the CHANGELOG, the code or the docs**: no corpus, organisation, group, channel or handle from anyone's data, in comments, tests and examples included. Write "a real corpus" for an empirical figure and use invented names.
- A figure the docs quote from a simulation has its script in `validation/` (README there: which doc section each backs — the pages quote the figure and never name the script, `webapp_engine/tests_validation.py` checks both; synthetic data, but those its table marks as reading the project's corpus or network, read-only, from the frozen copy `validation/snapshot.py make` wrote when there is one: a figure of a real corpus is that snapshot's, and a new snapshot means measuring them all again; `_setup.earlier` loads a module from the git history for the figures of earlier releases). They call internal functions (`_fit_at`, `_bh_adjust`, `compute_dominance`, …): when a refactoring renames one, fix the call and run the script again. A new simulation-backed claim gets its script there too. `summary.json` must record every option that shapes a result (`exporter._OPTION_KEYS`; `SummaryRecordsEveryOptionTests`, and `network/tests_tools.py` checks that the recorded options resolve to the same analysis): `rerun_export.py` and `calibrate --like-export` read them back.
- A new page under `docs/` gets a line in `docs/README.md`, under the group it fits, and the footer the other pages end with. `README.md` stays a landing page for someone who has never used Pulpit (what it is, the questions, the four steps, how to try it): a reference table goes in the page that owns it. `webapp_engine/tests_docs.py` checks the index, the footer and every relative link of `README.md`, `CHANGELOG.md` and the docs.
- CHANGELOG entries should be informative but short: one tight paragraph (or a few bullets for larger changes) that names *what* shipped and *why it matters*, not a feature-by-feature walkthrough. Avoid long flag inventories and configuration dumps — link to the relevant docs instead.
- **Keep this file short.** It holds the rules, the commands and the map of the code. What a module does in detail — its invariants, its constants, what was tried and dropped — is in a note, `.claude/rules/<name>.md`, which loads by itself when a file under its `paths:` is read, written or edited (read the note directly to answer a question without opening the code). When a change alters what a note says, update the note, not this file; a new module gets one line in the map below and, when it needs more, a note of its own with its `paths:`. A note over 40,000 characters is only read in part: split it.

## Commands

```bash
sh setup.sh                          # Create .venv and install dependencies
python manage.py migrate
python manage.py runserver           # Web UI at localhost:8000
python manage.py search_channels     # Find channels via search terms
python manage.py crawl_channels        # Crawl channels and resolve references
python manage.py structural_analysis      # Build graph, detect communities, export
python manage.py purge_out_of_target_messages --dry-run   # Preview cleanup of out-of-target channels' messages + in-target channels' out-of-period messages
python manage.py purge_orphan_media --dry-run             # Preview cleanup of media files with no DB reference (skips files touched in the last hour; the Maintenance page reports the skips)
python manage.py calibrate --list                         # The parameters that can be calibrated, and the checks (docs/calibration.md)
python manage.py calibrate --like-export NAME --effort quick   # Check the values fixed in the code on the project's own network (also Manage → Calibration)
python export_installation.py DEST --media ALL            # Bundle DB + session + config + media into a drop-in export dir (docs/backup-and-migration.md)
python rerun_export.py NAME --name NEW                    # Print the structural_analysis command that makes exports/NAME again (from its summary.json)
python compare_exports.py exports/OLD exports/NEW         # List what differs between two exports (statistics, tests, counts, roles, partitions, per period)
```

See [docs/workflow.md](docs/workflow.md) for all flags and options.

## Architecture

**Pulpit** crawls Telegram channels, analyzes their network relationships, and generates an interactive force-directed graph visualization.

### Data flow

1. User adds `SearchTerm` entries in Django admin
2. Operations panel (`/operations/`) or `search_channels` finds channels via Telegram API → `Channel` records
3. User labels channels over time via `ChannelLabel` periods in the `/manage/` channel editor; labels live in `LabelGroup` axes (a *partition* group holds ≤1 label per channel at a time; exactly one group is *primary*), are defined under `/manage/labels/`, and a channel is *in-target* during any period whose `Label` has `is_in_target=True`
4. Operations panel or `crawl_channels` fetches messages and resolves cross-channel references
5. Operations panel or `structural_analysis` builds the graph, detects communities, runs layout, writes output to `graph/`

### Module map

One line per module; `[name]` is its note, `.claude/rules/<name>.md`.

**Crawling** (`crawler/`)

- `crawler/channel_crawler.py` (`ChannelCrawler`) — Core Telegram crawler: rate limiting, flood-wait handling, message fetching, reference resolution orchestration.
- `crawler/client.py` — `TelegramAPIClient` wrapper around Telethon.
- `crawler/hole_fixer.py` — Detects and fills gaps in per-channel message ID sequences.
- `crawler/media_handler.py` — Media download and storage. Message-media files are stored once per Telegram file id (`get_media_path` keys the path on the id, so forwards share one file); before downloading, `_existing_sibling_file` links a new message to an already-stored sibling file instead of re-fetching it from Telegram.
- `crawler/management/commands/crawl_channels.py` — the crawl: `--environment` (the out-of-scope channels the scope cites, by citation distance) and the media toggles. `[crawl-options]`
- `crawler/waits.py` — where a crawl's time goes: the closing log line of `crawl_channels` / `search_channels` (pacing, Telegram's answers, flood waits, own work). `[crawler-waits]`
- `crawler/degrees.py` — the stored `Channel.in_degree` / `out_degree`: distinct citing / cited channels. `[crawler-degrees]`
- `crawler/reference_resolver.py`, `crawler/mention_backfill.py` — `t.me/` links and `@handles` → `Channel` rows (`message_references` is the single parser); `backfill_mentions` for posts stored before handles were read. `[references]`
- `crawler/custom_emoji.py` — custom emoji packs, spans and reactions; the emoji pages and Manage → Emoji. `[custom-emoji]`
- `crawler/history.py` — the history of what Telegram only shows as it is now (channel states, subscriber counts, similar channels, lost dates, message versions, first counts); never read by the graph pipeline. `[history]`
- `crawler/wayback.py` — `--search-wayback`: the link and date of the Wayback Machine's capture of a lost post or a lost channel's page; the capture is never read. `[history]`
- `crawler/commenting_channels.py` — channels commenting as themselves get a `Channel` row; crawl- and graph-neutral. `[commenting-channels]`
- `crawler/image_hash.py` — perceptual hashes of stored pictures (`hash_media`, `--hash-images`). `[image-copies]`
- `crawler/coverage.py` — the `Channel.history_coverage` intervals: the days whose required messages are stored. `[models]`

**Graph and analysis** (`network/`)

- `network/graph_builder.py`, `network/utils.py` — builds the NetworkX `DiGraph` from the ORM: citations → edges, weights, dead leaves, the environment (`--environment-depth`), window-resolved labels; `utils.channel_cutoff_q()` is the period chokepoint. `[graph-builder]`
- `network/measures/` — All centrality and influence measures; `apply_*` functions split across `_centrality.py` and `_content.py`; registry in `_registry.py`. `[measures]`
- `network/tokens.py` — the token grammar shared by `--measures` and `--community-strategies` (parameters, repeatable instances, parameter-suffixed keys). `[tokens]`
- `network/community.py` — community detection (Leiden family, Louvain, SBM, assortative SBM, k-core, CONSENSUS, LEIDEN_TEMPORAL, label groups as `LABELGROUP<id>`); every stochastic detector is best-of-N, with fit and assignment stability. `[community]`
- `network/community_stats.py` — whole-network and per-community statistics, modularity significance, group flows, partition comparisons. `[community-stats]`
- `network/label_mixing.py` — the `HOMOPHILY` stat group: assortativity, E-I, label × label citation flows and their nulls. `[label-mixing]`
- `network/network_nulls.py` — the opt-in `SIGNIFICANCE` stat group: tie statistics and centralisations against three random baselines. `[network-nulls]`
- `network/robustness/` — `--robustness`: disparity-filter backbone, attack curves, ban waves and replay; `null_model.rewire_profile_preserving` is the one rewiring behind the robustness nulls, the modularity test, the baselines and the label flows. `[robustness]`
- `network/calibration.py`, `network/calibration_worker.py` — `calibrate` and Manage → Calibration: whether the values fixed in the code hold on the project's own network; saved calibrations (`--calibration NAME`). `[calibration]`
- `network/workers.py` — worker processes (`--jobs`); the rule: the files of an analysis do not depend on the number of workers. `[workers]`
- `network/layout.py` — Spatial layout: Kamada-Kawai seed (edge length 1/weight; 3D start seeded by `KK_SEED_3D`) → ForceAtlas2 (`fa2`), weighted by `FA2_WEIGHT_ATTR` on the W+Wᵀ projection (`_fa2_graph`).
- `network/periods.py` — the timeline's periods (`--timeline-step`, `--timeline-window`) and `data/timeline.json`. `[periods]`
- `network/near_copies.py`, `network/image_copies.py` — optional citation types: a near-identical text / a re-posted image read as a forward of the earliest publication. `[near-copies]` `[image-copies]`
- `network/coordination.py` — the co-forwarding coordination layer (`--coordination-2d` / `-3d`, `data_coordination/`). `[coordination]`
- `network/dominance.py` — `--dominance`: pair dependence, David's score, SpringRank, hierarchy tests. `[dominance]`
- `network/mrqap.py`, `network/dyads.py` — `--mrqap` dyadic regression; the `--dyadic-export` bundle (`dyads/`). `[dyadic]`
- `network/event_impact.py` — `--event-impact`: interrupted time series around each recorded event; with an environment level, the environment as the control series. `[event-impact]`
- `network/boundary.py` — with `--environment-depth`: the environment channels ranked as candidates for the target, and the check of the scores. `[boundary]`
- `network/links.py`, `network/link_layer.py` — outbound links: capture, site normalisation, the `Domain` index, the `--links` layer. `[links]`
- `network/activity_layer.py`, `network/audience_layer.py` — the home charts and the Audience sections in an export (`--activity`, `--audience`, both on by default). `[activity]` `[audience]`
- `network/vacancy_analysis.py`, `network/stylometry.py` — the vacancy scorers shared by the channel card and the export. `[vacancy]`

**The export** (`network/`)

- `network/management/commands/structural_analysis.py` — orchestrates the pipeline; atomic (`exports/<name>.tmp/`, renamed once `summary.json` is written), one run per name (`<name>.lock`). `[structural-analysis]`
- `network/exporter.py` — builds `GraphData`; writes `data/*.json`, the CSVs (always through `network.utils.csv_writer`), GEXF/GraphML, `summary.json`. `[export-files]`
- `network/tables.py`, `network/workbooks.py` — the HTML pages and the workbooks' tables; the workbooks' formatting and About sheet. `[export-files]`
- `network/data_dictionary.py` — every file, sheet and column described (`DATA.md`, `data.html`); a new column needs an entry. `[export-files]`
- `network/ai_guide.py` — `AGENTS.md`: the guide an AI assistant reads before answering from an export; no text other people wrote goes into it. `[export-site]`
- `network/pages.py`, `network/site.py`, `network/publication.py` — the catalogue of pages (a new page = a new card), the final pass (`finalise`: landing page, menus, methods and data pages), private vs `--seo` publication. `[export-site]`
- `network/parameters.py` — `PARAMETERS.md`: the options as resolved and each module's `FIXED_PARAMETERS`; a constant, threshold, seed or library default that changes a result must be declared. `[parameters]`

**Operations panel** (`runner/`)

- `runner/tasks.py`, `runner/control.py`, `runner/tmp_dir.py`, `runner/views.py` — commands launched as subprocesses, their log and status, pause and abort, cleanup after a kill, `tmp/` and the exports' leftovers, argv validation; the page's notification when a run ends (`static/runner/js/notify.js`). `[runner]`
- `runner/resources.py` — what a running task takes of the machine (processor, memory, disk, network): the log's closing line and the graphs under each log. `[runner-resources]`

**Manage** (`backoffice/`)

- `backoffice/views.py` — Staff-only section views for `/manage/`: Channels, Labels, Commenters, Search Terms, Events, Users, Vacancies, Project, Calibration, Maintenance.
- `backoffice/api/views.py`, `backoffice/api/maintenance.py`, `backoffice/api/palettes.py` — the DRF viewsets behind each section, database maintenance, colorcet palettes. `[backoffice]`
- `backoffice/api/serializers.py` — Serializers for all backoffice viewsets.
- `backoffice/api/permissions.py` (`BackofficePermission`) — Allows all requests when `WEB_ACCESS=ALL`; requires `is_staff` otherwise.
- `backoffice/api/authentication.py` — the CSRF check on every write to the API, signed in or not. `[backoffice]`

**Web app** (`webapp/`, `stats/`, `events/`, `webapp_engine/`)

- `webapp/models/` — `Channel`, `Message`, `LabelGroup` / `Label` / `LabelParent` / `ChannelLabel` (the time-bounded channel → label membership; a channel is in target during a period whose label is), `Project`, `ChannelVacancy`, message tags, media models. `[models]`
- `webapp/views.py` — the pages; the vacancies list and the Vacancy Analysis card (`VacancyAnalysisView`). `[vacancy]`
- `webapp/commenters.py` — commenter accounts, their automatic flags and reviews; every audience figure goes through `audience_replies`. `[commenters]`
- `webapp/audience/` — the Audience page: participation, breadth, overlap, retention, channel commenters; aggregates only. `[audience]`
- `stats/series.py`, `stats/split.py` — the home charts' figures (`PANELS`) and their *Split by*. `[stats]`
- `stats/settling.py` — at what age a post's views, shares and reactions have settled: the calibration's `counts` check. `[calibration]`
- `webapp_engine/middleware.py` (`WebAccessMiddleware`) — Enforces `WEB_ACCESS` policy: `ALL` (no login, so only requests made on this computer are answered: `is_this_computer`), `OPEN` (staff required for `/operations/` and `/manage/`), `PROTECTED` (login required everywhere; staff required for `/operations/` and `/manage/`). Django admin's own auth handles `/admin/` in non-`ALL` modes.
- `webapp/context_processors.py` — Exposes `WEB_ACCESS` to all templates.
- `webapp/login_throttle.py` — five wrong passwords for an account from one address pause its logins there for 15 minutes; a backend first in `AUTHENTICATION_BACKENDS`, so the admin's login is covered too.
- `webapp_engine/exports.py` — `export_folder(name)`: the export a URL names, looked up among the folders `exports/` lists, never joined onto a path (serving an export, its summary and its deletion).
- `events/models.py` — `EventType` (name, description, hex color; default red) and `Event` (date, subject, FK to `EventType`). Both registered in Django admin.
- `events/views.py` (`EventsDataView`) — `GET /events/data/events/` returns all events as a JSON array `[{date, subject, action, color}, …]`.
- `webapp/templates/webapp/index.html` — `buildEventAnnotations(labels, events)` groups events by month and builds `chartjs-plugin-annotation` vertical-line annotations; `renderChart(canvas, data, events)` passes them to every Chart.js instance. Lines are dashed, colored by `EventType.color`; hovering shows a popup with date, action and subject.

### Edges and scope

- An edge is a citation, **citing → cited**: amplifier X forwarding (`Message.forwarded_from`) or mentioning (`Message.references`: a `t.me/` link or an `@handle`) source Y gives X→Y. `Channel.in_degree` counts the channels citing this one (audience), `out_degree` the channels it cites. Optional citation types: near-copies (`--near-copy-edges`) and image copies (`--image-copy-edges`).
- Weight (`--edge-weight-strategy`): `NONE`, `TOTAL`, `PARTIAL_MESSAGES`, `PARTIAL_REFERENCES` (default: the count divided by the amplifier's citing messages).
- Only messages dated **within a channel's in-target label periods** contribute: the single chokepoint is `network/utils.channel_cutoff_q()` (`channel_period_date_q(channel)` for one channel). `to_inspect` channels are crawled in full but enter the graph only as dead leaves.
- Which measures and strategies read direction, and how a node's label is resolved: `[graph-builder]`.

### Measures and community strategies

`--measures` and `--community-strategies` are ordered comma-separated token lists; a parameterised token (`DIFFUSIONLAG(window=)`, `UPTAKELAG(window=)`, `MODULEROLE(basis=)`, `LEIDEN_CPM(resolution=)`, `SBM(mode=)`, …) may repeat, and its node keys are parameter-suffixed. Measure keys: `PAGERANK`, `HITSHUB`, `HITSAUTH`, `INDEGCENTRALITY`, `OUTDEGCENTRALITY`, `BURTCONSTRAINT`, `LOCALCLUSTERING`, `RECIPROCITY`, `INDEPENDENTAMPLIFIERS`, `HDEGREE`, `MODULEROLE`, `AMPLIFICATION`, `CONTENTORIGINALITY`, `VISUALORIGINALITY`, `DIFFUSIONLAG`, `UPTAKELAG`, `ALL`. Each one's definition: `[measures]`; the strategies: `[community]`; the grammar: `[tokens]`.

### Code style

- Python 3.12–3.14 (`setup.sh` prefers the interpreter that can import the system graph-tool; numpy has no upper bound so a `--system-site-packages` venv keeps the numpy graph-tool was compiled against), line length 120, double quotes (see `ruff.toml`)
- `ruff` for linting and formatting

### Configuration

Configuration is split across four files:

| File | Content | Gitignored | Example | Format |
|:-----|:--------|:----------:|:-------:|:-------|
| `configuration/.env` | Credentials + deployment (Telegram creds, DB, secret key, web access, locale, `RESOURCE_MONITOR`) | ✓ | `configuration/env.example` | KEY=value |
| `configuration/.operations-crawl` | Committed "Pulpit defaults" baseline for the Crawl Channels form | ✗ | — | TOML |
| `configuration/.operations-structural` | Committed "Pulpit defaults" baseline for the Structural Analysis form | ✗ | — | TOML |
| `configuration/.operations-{crawl,structural}-<timestamp>` | Named snapshots written by **Save as defaults** | ✓ | — | TOML |
| `.system` (repo root) | `APP_VERSION`, `REPOSITORY_URL` — managed by the project, do not edit | ✗ | — | KEY=value |

Required (in `configuration/.env`): `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_PHONE_NUMBER`.

The bare `.operations-*` baselines are committed and never written by the app (**Save as defaults** writes a new gitignored snapshot); factory defaults in `webapp_engine/config/defaults.py`. Which keys reach a command-line run: `[configuration]`; `[environment]` and `[downloads]`: `[crawl-options]`.
