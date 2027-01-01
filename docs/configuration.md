# Configuration reference

This page lists every individual setting in every Pulpit configuration file. For the conceptual walk-through (how the form, the CLI, and the snapshot files relate, what the **Save / Load / Write CLI** buttons do, what the `[meta]` block carries, why `.env` and `.operations-*` use different formats), see [Operations defaults](operations-defaults.md).

| File | Format | Role |
| :--- | :----- | :--- |
| `configuration/.env` | `KEY=value` (dotenv) | Credentials and deployment — Telegram keys + client tuning, database, secret key, web-access policy, locale, project identity. Bootstrapped from `configuration/env.example` by `setup.sh` / `setup.bat`. |
| `configuration/.operations-crawl` | TOML | Bundled "Pulpit defaults" baseline that pre-populates the **Crawl Channels** form. Committed in git. |
| `configuration/.operations-structural` | TOML | Bundled "Pulpit defaults" baseline that pre-populates the **Structural Analysis** form. Committed in git. |
| `configuration/.operations-{crawl,structural}-{timestamp}` | TOML | Optional named snapshots written by **Save as defaults**. Gitignored. |
| `.system` (repo root) | `KEY=value` | `APP_VERSION` and `REPOSITORY_URL`. Managed by the project — do not edit. |

Built-in factory-empty defaults from `webapp_engine/config/defaults.py` apply when an `.operations-*` file is missing or omits a key. The "Built-in default" columns below reflect those factory values; the committed baselines override most of them with curated values.

Fill in at least the three Telegram credentials in `configuration/.env` before running any management command. All other settings have working defaults.

---

# `configuration/.env` — credentials and deployment

## Telegram credentials

| Option | Description | Default |
| :----- | :---------- | ------: |
| `TELEGRAM_API_ID` | API ID from Telegram | **required** |
| `TELEGRAM_API_HASH` | API hash from Telegram | **required** |
| `TELEGRAM_PHONE_NUMBER` | Phone number linked to your Telegram account | **required** |

See [Getting started § Telegram API credentials](getting-started.md#step-2--get-telegram-api-credentials) for the registration walk-through.

## Telegram client tuning

Optional knobs for the Telethon client.

| Option | Description | Default |
| :----- | :---------- | ------: |
| `TELEGRAM_SESSION_NAME` | Telethon session file name (no `.session` extension) | `anon` |
| `TELEGRAM_CONNECTION_RETRIES` | How many times Telethon retries a failed connection before giving up | `10` |
| `TELEGRAM_RETRY_DELAY` | Seconds to wait between connection retry attempts | `5` |
| `TELEGRAM_FLOOD_SLEEP_THRESHOLD` | Telethon auto-sleeps through flood-wait errors shorter than this value (seconds); errors longer than this are raised as exceptions | `60` |
| `TELEGRAM_IGNORE_FLOODWAIT` | `False` = sleep `TELEGRAM_FLOODWAIT_SLEEP_SECONDS` on FloodWait; `True` = skip the operation silently and continue | `True` |
| `TELEGRAM_FLOODWAIT_SLEEP_SECONDS` | Seconds to sleep when `TELEGRAM_IGNORE_FLOODWAIT=False` and a long flood-wait fires | `900` |
| `TELEGRAM_CRAWLER_GRACE_TIME` | Seconds to wait between API requests. Usually most of a crawl's time: the log's closing *Where the time went* line says how much ([Workflow § Where a crawl's time goes](workflow.md#where-a-crawls-time-goes)) | `1` |
| `TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT` | Give up on any single media file after this many seconds and skip it, so one stalled transfer can't hang the whole crawl (`0` = wait forever). A timed-out file is not re-attempted during the same run (a later `--fix-missing-media` pass in the same crawl skips it too); the next run tries it again. Raise it if large videos get skipped with "Media download timed out". Per-run override: `--download-timeout` on `crawl_channels`, or the **Timeout (s)** input in the Media types fieldset of the Operations panel | `240` |

---

## Database

| Option | Description | Default |
| :----- | :---------- | ------: |
| `DB_ENGINE` | Backend: `sqlite`, `postgresql`, `mysql`, `mariadb`, or `oracle` | `sqlite` |
| `DB_NAME` | SQLite: filename (resolved from project root). Oracle: service name or full DSN. All others: database name. | `db.sqlite3` |
| `DB_USER` | All non-SQLite backends: database user | _(empty)_ |
| `DB_PASSWORD` | All non-SQLite backends: database password | _(empty)_ |
| `DB_HOST` | All non-SQLite backends: host | `localhost` |
| `DB_PORT` | All non-SQLite backends: port | `5432` (PostgreSQL), `3306` (MySQL/MariaDB), `1521` (Oracle) |

The minimum version of each engine and the Python driver a server engine needs (installed separately) are in [Technology stack § Databases](technology-stack.md#databases).

> MySQL and MariaDB connections use `utf8mb4` charset; create the database with `CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci` to match. For Oracle, `DB_NAME` accepts a service name (`ORCL`), an Easy Connect string (`host/service`), or a full TNS alias defined in `tnsnames.ora`.

---

## Project and access control

The **project title** — the name used in the `<title>` tag of the HTML files and as
the title of the spreadsheets produced by `structural_analysis` — lives in the
database alongside its **author** (who made the study, as it should be cited: "Rossi, M. & Bianchi, L." or an
organisation) and a free-text **description**, **criteria**, and **notes**, all editable in the web UI at
**Manage › Project**. Every `structural_analysis` export records the author and the description as they stood
when it ran: the landing page shows them under the title (the description as its lede, also its meta description),
its suggested citation reads *Author (year). Title. …*, the workbooks' About sheets and the methods record name
the author, and every page carries an `author` meta tag. The **criteria**, which say which channels are *in target* (part of the population the project studies),
travel with every `structural_analysis` export: they are recorded in its `summary.json` and its methods record
and shown on its landing page, as they stood when the analysis ran. Bullet lines (`- `) become a list, and
web addresses become links. Each channel's own decision against them, in target or not and since when, is its **scope note**,
written in its editor (**Manage › Channels**, then the channel).

| Option | Description | Default |
| :----- | :---------- | ------: |
| `WEB_ACCESS` | Access control for the web interface: `ALL` (no login required, default; only the computer Pulpit runs on is answered, see below), `OPEN` (public pages open; `/operations/` and `/manage/` require staff), `PROTECTED` (all pages require login; `/operations/` and `/manage/` additionally require staff). **Comments must live on their own line**, not inline after the value — `python-decouple` does not strip inline `#` comments. | `ALL` |
| `SECRET_KEY` | Django secret key. Generated by `setup.sh` / `setup.bat` on first install, in place of the placeholder `xxx` of `env.example`. An installation set up before version 0.33 may still hold the placeholder: `python webapp_engine/config/secret_key.py configuration/.env` replaces it (and leaves a key of your own alone), and the server warns at startup when the placeholder guards accounts. | _(generated)_ |
| `DEBUG` | Django debug mode. Leave `True` for local use; set `False` for any deployment. | `True` |
| `ALLOWED_HOSTS` | Comma-separated list of hostnames Django will serve. Required when `DEBUG=False`. | _(empty)_ |
| `RESOURCE_MONITOR` | Read what a task launched from the web interface takes of the machine: processor, memory, disk and, for the two tasks that talk to Telegram, the network. On, a *Resources* handle under the task's log unfolds into graphs and the log ends with one line of what the run took ([Web interface § Operations panel](web-interface.md#operations-panel--operations)). `False` switches all of it off: nothing is read, the pages show no handle, the log has no closing line. Restart the server after changing it; a task already running keeps what it started with. | `True` |
| `LANGUAGE_CODE` | Django language code. | `en-us` |
| `TIME_ZONE` | Django time zone. | `UTC` |

> **`ALL` is for your own computer.** Under `ALL` whoever reaches the port is an administrator: there is no login, and the Operations panel, Manage and the admin are open. So Pulpit then answers only requests made on the machine it runs on (a loopback address, through no proxy) and refuses the others with a page saying what to do: set `OPEN` or `PROTECTED` and create an account. An SSH tunnel to the machine counts as the machine itself.

> **User accounts:** `WEB_ACCESS=ALL` requires no accounts. For `OPEN` or `PROTECTED`, create a staff account first with `python manage.py createsuperuser`. Staff accounts (`is_staff=True`) can reach `/admin/`, `/operations/`, and `/manage/`; regular accounts can reach everything else in `PROTECTED` mode but are blocked from those paths. The login form is always at `/login/`. Five wrong passwords for one account from one address pause its logins from that address for a quarter of an hour, on that form and on the admin's. See [Getting started § Access control](getting-started.md#access-control) for the full guide.

---

# `configuration/.operations-crawl` — crawler form defaults

TOML file. Built-in factory-empty defaults live in `webapp_engine/config/defaults.py:CRAWL_DEFAULTS`; the committed baseline at `configuration/.operations-crawl` overrides them with the curated "Pulpit defaults" set. The file pre-populates the **Crawl Channels** form; the keys with reach beyond the form are `[scope].channel_types`, which becomes the `DEFAULT_CHANNEL_TYPES` setting — the web app's in-target scope and the `--channel-types` default of both `crawl_channels` and `structural_analysis` — and `[environment].depth`, the `--environment-depth` default. Click **Save as defaults** below the form (with a title) to write a new timestamped snapshot alongside this baseline; **Load defaults** lets you pick any saved snapshot back.

## `[downloads]` — media type toggles

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `downloads.images` | Download images attached to messages | `false` |
| `downloads.video` | Download videos (including GIFs/animations and round videos) attached to messages | `false` |
| `downloads.audio` | Download audio attached to messages — both voice notes and uploaded audio documents | `false` |
| `downloads.stickers` | Download stickers attached to messages (static webp, animated TGS, video webm) and the custom emoji used in posts and reactions | `false` |
| `downloads.other_media` | Download non-photo, non-video, non-audio, non-sticker documents (PDFs, archives, etc.) | `false` |

> **How downloaded files are named and served.** A file posted to Telegram is named by whoever posted it. Pulpit stores it under its own extension only when that is harmless: a picture, video, audio or sticker keeps one of its kind's formats, and a document keeps its extension unless a web server would show it as a page or run it (`.html`, `.svg`, `.xml`, `.js`, `.php`…). Anything else is stored as `.bin`; the type Telegram declared stays in the database. The web interface opens pictures, videos, audio and PDFs in the browser and sends every other stored file as a download.

> **Message statistics:** view counts, forward counts, reply counts, and reactions are recorded when a message is first crawled and are not automatically updated on subsequent runs. Use `--refresh-messages-stats` on `crawl_channels` to re-fetch them; combine with `--refresh-limit N`, `--refresh-from YYYY-MM-DD`, and `--refresh-to YYYY-MM-DD` to restrict the scope. The refresh also records which chat a cross-chat reply answers, for messages crawled before Pulpit stored it.

## `[scope]` — channel-type filter

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `scope.channel_types` | Telegram entity types considered monitored: any of `CHANNEL` (broadcast), `GROUP` (supergroups/gigagroups), `USER`. Pre-populates the **Channel types** fieldset of the Crawl Channels form. | `["CHANNEL"]` |

## `[channels]` — channel-pass step toggles

Pre-populates the *1. Channels* fieldset of the Crawl Channels form. The CLI flag for each (`--get-channels-info`, `--update-type-excluded-info`, `--mine-about-texts`, `--fetch-recommended`, `--retry-lost-and-private`) and its `--no-X` counterpart are emitted by the panel on Run.

| Path | Step | Built-in default |
| :--- | :--- | ---------------: |
| `channels.get_channels_info` | Update channel metadata (profile pictures, subscriber counts, about text, …) | `false` |
| `channels.update_type_excluded_info` | When `get_channels_info` runs, also refresh metadata for in-target channels whose type is excluded by the current `scope.channel_types` filter | `false` |
| `channels.mine_about_texts` | Scan channel descriptions for `t.me/` links and ingest referenced channels | `false` |
| `channels.fetch_recommended` | Ask Telegram for related-channel suggestions and add them to the database | `false` |
| `channels.retry_lost_and_private` | Re-attempt channels previously marked inaccessible | `false` |

## `[messages]` — message-pass step toggles

| Path | Step | Built-in default |
| :--- | :--- | ---------------: |
| `messages.get_new_messages` | Download messages published since the last crawl | `false` |
| `messages.fetch_replies` | Fetch reply threads from linked discussion groups | `false` |
| `messages.refresh_messages_stats` | Re-fetch view counts, forward counts, edited text, reactions, fact-check labels | `false` |
| `messages.fix_holes` | Scan per-channel message ID sequences for gaps and refetch missing messages | `false` |
| `messages.fix_missing_media` | Re-download photos and videos that were never saved or are missing from disk | `false` |
| `messages.retry_lost_messages` | Bulk-refetch every message currently marked `is_lost=True`; rows Telegram returns are unmarked (`--retry-lost-messages`) | `false` |
| `messages.search_wayback` | Together with `messages.retry_lost_messages`, asks the Wayback Machine for a capture of each post still lost and of each lost channel's page, and keeps its link and date (`--search-wayback`; see [Workflow § Archived copies](workflow.md#archived-copies)) | `false` |
| `messages.retry_references` | Re-attempt mentions (`t.me/` links and @handles) that could not be resolved in a previous run | `false` |
| `messages.force_retry_unresolved_references` | Together with `messages.retry_references`, also retries references previously marked permanently unresolvable (`--force-retry-unresolved-references`) | `false` |

> The loader silently translates the pre-0.21 spellings `messages.fixholes` → `messages.fix_holes` and `messages.force_retry_unresolved` → `messages.force_retry_unresolved_references` at parse time, so older snapshots load unchanged; re-saving them through the panel rewrites the file with the canonical keys.

## `[degrees]` — bulk degree-recompute toggles

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `degrees.in_degrees` | Recompute in-degree and out-degree for all in-target channels (pure DB; no Telegram connection) | `false` |
| `degrees.out_degrees` | Recompute citation degree for out-of-target channels referenced by in-target ones | `false` |

## `[index]` — offline steps after the crawl

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `index.hash_images` | Fingerprint the stored message pictures not fingerprinted yet, for image-copy detection (`--hash-images`; same as `hash_media`) — see [Image copies](image-copies.md) | `false` |
| `index.domains` | Rebuild the outbound-link domain index of Manage → Domains (`--index-domains`; same as `index_domains`) — see [Outbound links](outbound-links.md) | `false` |

## `[environment]` — citation-neighbourhood crawl

Pre-populates the **Environment** fieldset of the Crawl Channels form (CLI: `--environment`, `--environment-depth N`, `--environment-download-{images,video,audio,stickers,other-media}` and their `--no-` counterparts). When enabled, the crawler also fetches the out-of-scope channels the in-scope ones cite — forwards, `t.me/` links and @handles — up to `depth` citation hops away: full channel details plus every message dated inside the in-scope channels' in-target window. Reached channels are stamped with their distance (`Channel.environment_depth`) and their messages survive `purge_out_of_target_messages`. `depth` is the only key with reach beyond the form: it is the `--environment-depth` fallback. Media downloads for these channels follow the five toggles here, **not** `[downloads]`.

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `environment.enabled` | Run the environment pass | `false` |
| `environment.depth` | Citation hops from the in-scope channels (1 = the channels they cite, 2 = also the channels those cite, …) | `1` |
| `environment.images` | Download images attached to environment channels' messages | `false` |
| `environment.video` | Download videos attached to environment channels' messages | `false` |
| `environment.audio` | Download audio attached to environment channels' messages | `false` |
| `environment.stickers` | Download stickers attached to environment channels' messages, and the custom emoji they use | `false` |
| `environment.other_media` | Download other documents attached to environment channels' messages | `false` |

---

# `configuration/.operations-structural` — structural-analysis form defaults

TOML file. Built-in factory-empty defaults live in `webapp_engine/config/defaults.py:STRUCTURAL_DEFAULTS`; the committed baseline at `configuration/.operations-structural` overrides them with the curated "Pulpit defaults" set. The file pre-populates the **Structural Analysis** form; the keys with reach beyond the form are `[edges].weight_strategy` (the `--edge-weight-strategy` default), the `[graph]` entries — community palette, dead-leaves colour, output dir — which back the matching flags, and a few tuning values a command-line run reads when their flag is left out: the near-copy parameters and the image-copy distance (`[edges]`), `[computation].backbone_single_ties` and `jobs`, `[vacancy].max_candidates`. Every other key only sets the form's starting value: see [Operations defaults § what a command-line run reads](operations-defaults.md).

## `[graph]` — palette and base options

Edge direction is fixed: a forward of Y's content by X produces an X→Y edge (citing→cited, citation convention); every measure uses the as-built citation orientation. A `reversed_edges = …` line in an `.operations-structural` file is silently ignored.

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `graph.community_palette` | Colour palette for communities. Any palette name from [python-graph-gallery.com/color-palette-finder](https://python-graph-gallery.com/color-palette-finder/) (case-sensitive — explicit palette names are kept in their canonical order). The value `"ORGANIZATION"` is accepted as an alias for `"vaporwave"` *reversed*. Empty `""` disables palette rendering. | `""` |
| `graph.community_palette_reversed` | Reverse the palette so the most-vivid colours land on the largest communities (`--community-palette-reversed` / `--no-community-palette-reversed`) | `false` |
| `graph.dead_leaves_color` | Hex colour for dead-leaf nodes (out-of-target channels that an in-target one has forwarded from or mentioned: `t.me/` link or @handle) | `#596a64` |
| `graph.output_dir` | Directory where `structural_analysis` writes all output files. Relative paths resolve from the project root. | `graph` |

## `[outputs]` — what to write

| Path | Effect | Built-in default |
| :--- | :----- | ---------------: |
| `outputs.graph` | Write `graph.html` (the structural 2D map) | `false` |
| `outputs.graph_3d` | Write `graph3d.html` (the structural 3D map) | `false` |
| `outputs.html` | Write HTML tables (channel, network, community) | `false` |
| `outputs.xlsx` | Write Excel workbooks alongside HTML tables | `false` |
| `outputs.gexf` | Write `network.gexf` (Gephi-compatible) | `false` |
| `outputs.graphml` | Write `network.graphml` (igraph / Cytoscape) | `false` |
| `outputs.csv` | Write `nodes.csv` and `edges.csv` | `false` |
| `outputs.seo` | Make the export findable once published: indexable pages with descriptions, link-preview tags, a schema.org Dataset description and a `robots.txt` that lets crawlers in. Off, the export keeps search engines and AI crawlers out (no-index tags, a refusing `robots.txt`, `.htaccess` / `_headers` headers). See [Publishing an export](export-formats.md#publishing-an-export) | `false` |
| `outputs.public_url` | The address the export will be published at (`https://example.org/report/`): with `seo`, canonical links and `sitemap.xml` | `""` |
| `outputs.vertical_layout` | Orient the graph viewport vertically (`--vertical-layout`) | `false` |
| `outputs.structural_similarity` | Generate the pairwise structural equivalence matrix (Lorrain & White 1971: cosine of weighted in+out tie profiles over third channels) | `false` |
| `outputs.behavioural_equivalence` | Generate the pairwise behavioural equivalence matrix (Gower similarity of behavioural-measure profiles) | `false` |
| `outputs.dominance` | Run the dominance analysis: SpringRank ranking (with David's score) and roles per channel, two-sided dependence per connected pair with hypergeometric validation, SpringRank / transitivity / consistency tests of the whole network ([docs](dominance.md)) | `false` |
| `outputs.mrqap` | Fit the dyadic regression of citation ties — same label per partition group, reverse tie, activity and audience — with MRQAP permutation p-values ([docs](dyadic-models.md)) | `false` |
| `outputs.dyadic_export` | Write `dyads/`: actors, ties, timestamped citation events and yearly waves for ERGM, relational event models and RSiena ([docs](dyadic-models.md)) | `false` |
| `outputs.consensus_matrix` | Generate the community-detection consensus matrix (requires ≥ 2 non-metadata (non-LABELGROUP) strategies in `communities.strategies`) | `false` |
| `outputs.draw_dead_leaves` | Include dead leaves in the graph: out-of-target channels that an in-target one has forwarded from or mentioned (`t.me/` link or @handle) | `false` |
| `outputs.timeline_step` | Timeline granularity: `"none"`, `"year"`, `"quarter"` or `"month"` | `"none"` |
| `outputs.timeline_window` | Sliding-window length in months (a multiple of the step, larger than it); `0` = consecutive, non-overlapping periods | `0` |
| `outputs.event_impact` | Test each recorded event with an interrupted time series of the network's weekly activity ([docs](event-impact.md)) | `false` |
| `outputs.links` | Outbound-link layer: the sites the channels link to by domain category, per-channel link measures, label × category matrix, co-linking pairs ([docs](outbound-links.md)) | `false` |
| `outputs.activity` | The home page's monthly charts and totals over the export's channels and dates, for the whole network and by label ([docs](activity.md)); skipped when no message is in scope | `true` |
| `outputs.audience` | The Audience page's sections over the export's commenters: participation, breadth, overlap, retention, channels as commenters ([docs](audience.md)); skipped when no reply is in scope | `true` |

## `[layouts]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `layouts.layouts_2d` | 2D layouts to pre-compute. Available: `FA2`, `CIRCULAR`, `KAMADA_KAWAI`, `COMMUNITY_SHELL`, `TSNE`, `UMAP`, `HYPERBOLIC`. Use `["ALL"]` for every layout. | `[]` |
| `layouts.layouts_3d` | 3D layouts to pre-compute. Available: `FA2`, `SPECTRAL`, `SPRING`, `KAMADA_KAWAI`, `TSNE`, `UMAP`. Use `["ALL"]` for every layout. | `[]` |

> Pre-0.21 spellings `layouts.two_d` and `layouts.three_d` are silently translated to the canonical names on load.

## `[computation]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `computation.fa2_iterations` | ForceAtlas2 iteration count. Either an integer (e.g. `5000`) or a multiplier of the channel count expressed as `"Nx"` (e.g. `"7x"` → 7 × channels in the graph). Floored at 100 regardless. Empty `""` = `"7x"`. | `""` |
| `computation.community_distribution_threshold` | Minimum % a community must reach in at least one organisation row to appear in the cross-tabulation tables, from 0 to 100 (`--community-distribution-threshold`). `0` keeps every community. | `0` |
| `computation.diffusion_window` | Reaction window in days a `DIFFUSIONLAG` or `UPTAKELAG` chip starts with in the form. `0` = no window. | `30` |
| `computation.dominance_min_events` | Dominance: minimum citation events for a directed link to be statistically tested, for a satellite tie to count and for a channel's own dependence to be assessed (links below the floor are listed but never validated). | `3` |
| `computation.dominance_permutations` | Dominance: number of orientation-shuffled null networks behind the SpringRank, triangle-transitivity and rank-consistency p-values; `0` skips the tests. Cost grows with the square of the ranked channels. | `200` |
| `computation.event_window_weeks` | Event impact: weeks on each side of an event's week the model is fitted on. | `26` |
| `computation.colinking_fixed_degrees` | Outbound links: test the co-linking pairs a second time, against random channel × site links keeping every channel's and every site's number of links exactly. Minutes of processor, again for every timeline period ([docs](outbound-links.md#what-the-layer-reports)) | `false` |
| `computation.calibration` | The saved calibration (Manage → Calibration) the Structural Analysis form starts on, by name: the values of the parameters a [calibration](calibration.md#saved-calibrations) checks. Empty = Pulpit's own values. The command line names one with `--calibration`. | `""` |
| `computation.mrqap_permutations` | MRQAP: channel relabellings per predictor behind each dyadic-regression p-value (the smallest p is 1/(N+1)); `0` = coefficients only. | `1000` |
| `computation.jobs` | Worker processes a structural analysis spreads its work over (`--jobs`). `0` = left to Pulpit: half the processors, eight at most. It changes how long a run takes, never its results ([Workflow § Other useful analysis options](workflow.md#other-useful-analysis-options)). | `0` |
| `computation.backbone_single_ties` | What the disparity-filter backbone (`--robustness-alpha`, `--community-backbone-alpha`, `--coordination-backbone-alpha`) does with a tie of a channel that has no other in that direction (`--backbone-single-ties`; panel *Single ties in the backbone*): `keep` it always, or `test` it at its other end, the rule of Serrano et al. (2009). See [Robustness analysis](robustness-analysis.md) | `"keep"` |

## `[interest]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `interest.structural` | Compute the per-message structural-reach sidecar — cross-community reach (C; Goel et al. 2016) and authority-weighted reach (D; Cha et al. 2010) — and write `data/interesting_messages.json` + `interesting_messages.html`. Requires at least one community strategy (and ideally `PAGERANK` in `measures.selected`). | `false` |
| `interest.window_days` | Reaction window in days for the structural scoring: only forwards within this many days of the origin post count toward C and D. `0` disables the window. | `30` |
| `interest.include_mentions` | Accepted for forward compatibility; currently a no-op (logs a warning when set). | `false` |

## `[measures]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `measures.selected` | Measures to compute. See [Network measures](network-measures.md) for the catalogue. Use `["ALL"]` to enable every measure. | `[]` |

## `[communities]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `communities.strategies` | Algorithmic community detection strategies. See [Community detection](community-detection.md). Use `["ALL"]` for every strategy. | `[]` |
| `communities.backbone_alpha` | Run the algorithmic detections on the disparity-filter backbone at this α instead of the full network (`--community-backbone-alpha`; see [Community detection](community-detection.md)). `0` = the full network. | `0.0` |
| `communities.label_groups` | Manual partition label groups to include as `LABELGROUP<id>` partitions (Operations panel → **Label groups**). Merged into `--community-strategies` at run time, so they behave like detected communities. DB-keyed, so the bundled baseline leaves this empty. | `[]` |

## `[network_stats]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `network_stats.groups` | Whole-network statistic groups. Available: `SIZE`, `PATHS`, `COHESION`, `COMPONENTS`, `DEGCORRELATION`, `CENTRALIZATION`, `CONTENT`, `HOMOPHILY`, `SIGNIFICANCE`. Use `["ALL"]` for every group but `SIGNIFICANCE` (random-graph tests, minutes on a large graph), which must be listed explicitly. See [Whole-network statistics](whole-network-statistics.md). | `[]` |

## `[edges]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `edges.weight_strategy` | Edge-weighting method: `PARTIAL_REFERENCES`, `PARTIAL_MESSAGES`, `TOTAL`, `NONE`. Empty `""` = `PARTIAL_REFERENCES`; `NONE` gives an unweighted graph. | `""` |
| `edges.include_mentions` | Treat mentions (`t.me/` links and @handles in a post) as edges alongside forwards | `false` |
| `edges.include_self_references` | Include self-loop edges where a channel forwards or mentions itself | `false` |
| `edges.near_copy_edges` | Read **near-copies** as citations: an original post whose text is near-identical to an earlier original post counts as a forward of the earliest publication (panel: *Include near-copies as edges*; CLI `--near-copy-edges`). See [Near-copies as edges](#near-copies-as-edges) | `false` |
| `edges.near_copy_threshold` | Minimum Jaccard resemblance of the two posts' word-shingle sets for the later one to count as a copy (`--near-copy-threshold`; panel *Near-copy similarity ≥*) | `0.8` |
| `edges.near_copy_min_tokens` | Posts with fewer normalised word tokens are ignored by the near-copy search (`--near-copy-min-tokens`) | `8` |
| `edges.near_copy_shingle_size` | Word-shingle length the resemblance is computed over (`--near-copy-shingle-size`) | `3` |
| `edges.image_copy_edges` | Read **image copies** as citations: a picture post re-posting an earlier post's image without a forward header counts as a citation of the earliest one (panel: *Include image copies as edges*; CLI `--image-copy-edges`). See [Image copies](image-copies.md) | `false` |
| `edges.image_copy_distance` | Largest pHash Hamming distance at which two images count as the same (distances are even numbers from 0 to 62, so 7 acts as 6); also used by `VISUALORIGINALITY` (`--image-copy-distance`; panel *Image-copy distance ≤*) | `6` |

### Edge-weight strategies

For an amplifier X that forwards or mentions a cited channel Y, let `n(X→Y)` be the count of X's messages contributing the citation, `total(X)` the amplifier's full message count, and `citing(X)` the count of X's messages that carry at least one `forwarded_from` or mention (a single message can contribute several citations but counts as one citing message; a message citing a channel that is not in the graph counts too, so the weights a channel gives under the default strategy add up to less than 1 when part of what it cites lies outside; with copy edges on, the citations are counted by type, so one re-post can count under more than one — see below).

| Strategy | Weight formula | Semantics | Academic basis |
| :------- | :------------- | :-------- | :------------- |
| `NONE` | `1` | binary — citation present / absent | Brin & Page 1998; Kleinberg 1999; Wasserman & Faust 1994 |
| `TOTAL` | `n(X→Y)` | raw citation volume | Newman 2004 (a weight as a count of interactions); Granovetter 1973 (tie *frequency*) |
| `PARTIAL_MESSAGES` | `n(X→Y) / total(X)` | share of X's whole output that cites Y — the right denominator for diffusion / share-of-attention questions | No paper defines this weight. The nearest published quantity is a node's *normalised weights*, each tie over the node's total (the proportional strength of Burt 1992; Serrano, Boguñá & Vespignani 2009), here with the channel's whole output as the total |
| `PARTIAL_REFERENCES` (default) | `n(X→Y) / citing(X)` | share of X's *citing decisions* that pick Y — original-content posts don't dilute the denominator, matching Brin-Page's random-surfer reading (a surfer follows links, never just "stays on the page") | The same normalised weight with the channel's citing messages as the total: the share of its citations that go to Y, which is what a random walk over the ties reads (Brin & Page 1998). Pulpit's own choice of denominator |

**Practical note — PageRank is invariant across `TOTAL`, `PARTIAL_MESSAGES`, and `PARTIAL_REFERENCES`.** NetworkX's `pagerank` divides every channel's outgoing weights by their sum, and those three strategies differ only by a per-row constant in the numerator — they collapse to the same stochastic transition matrix after normalisation. `NONE` is the only strategy that materially changes the PageRank ranking (it flattens each row to a uniform out-distribution). The choice *does* affect every other weight-sensitive measure (HITS, Burt's constraint through the row-normalised mutual weight, Leiden modularity), so the strategy still matters end-to-end — just not for PageRank.

**References:**
- Brin, S. & Page, L. (1998) "The anatomy of a large-scale hypertextual Web search engine." *Computer Networks and ISDN Systems* 30(1–7):107–117. [doi:10.1016/S0169-7552(98)00110-X](https://doi.org/10.1016/S0169-7552(98)00110-X)
- Burt, R.S. (1992) *Structural Holes: The Social Structure of Competition*. Harvard University Press. [doi:10.4159/9780674029095](https://doi.org/10.4159/9780674029095)
- Granovetter, M.S. (1973) "The strength of weak ties." *American Journal of Sociology* 78(6):1360–1380. [doi:10.1086/225469](https://doi.org/10.1086/225469)
- Kleinberg, J.M. (1999) "Authoritative sources in a hyperlinked environment." *Journal of the ACM* 46(5):604–632. [doi:10.1145/324133.324140](https://doi.org/10.1145/324133.324140)
- Newman, M.E.J. (2004) "Analysis of weighted networks." *Physical Review E* 70, 056131. [doi:10.1103/PhysRevE.70.056131](https://doi.org/10.1103/PhysRevE.70.056131)
- Serrano, M.Á., Boguñá, M. & Vespignani, A. (2009) "Extracting the multiscale backbone of complex weighted networks." *PNAS* 106(16):6483–6488. [doi:10.1073/pnas.0808904106](https://doi.org/10.1073/pnas.0808904106)
- Wasserman, S. & Faust, K. (1994) *Social Network Analysis: Methods and Applications*. Cambridge University Press. [doi:10.1017/CBO9780511815478](https://doi.org/10.1017/CBO9780511815478)

### Near-copies as edges

Off by default. When `edges.near_copy_edges` is on (`--near-copy-edges`; panel **Edge weights → Include near-copies as edges**), Pulpit also reads *near-copies* as citations: an original post — one carrying no forward header of any kind — whose text is near-identical to an **earlier** original post in scope counts as if its channel had forwarded the earliest publication. The copier gets an edge toward the origin's channel, every copying message counts once as a text copy (as every forward does), the copying message joins the citing-message denominator of `PARTIAL_REFERENCES`, `TOTAL` becomes forwards + mentions + copies, and the four content measures follow: a copy counts as a forward *received* for the origin's **Amplification factor**, as a non-original post for the copier's **Content originality**, and contributes its publication lag to the copier's **Diffusion lag** and to the origin's **Uptake lag**. The dominance analysis reads the raw counts, so it follows too. A copy whose earliest match is the channel's *own* earlier post is a self-copy and follows `include_self_references` like a self-forward. The raw counts on an edge are kept **by type** (forwards, mentions, text copies, image copies), and one re-post can count under more than one: a copied text that also links its source is a mention *and* a copy, a captioned picture re-posted with both copy options on a text copy *and* an image copy. It is still one citing message in the denominator, and one re-post for the four content measures — so with copy edges on a pair's `PARTIAL_REFERENCES` weight can pass 1, and an edge's total can exceed the re-posts behind it. Nothing else changes when the option is off.

**Criterion.** Broder's (1997) *resemblance* — the Jaccard similarity of the two posts' word-shingle sets — at or above `near_copy_threshold`. Shingling is the standard definition of near-duplicate text since the AltaVista web clustering (Broder, Glassman, Manasse & Zweig 1997; Henzinger 2006 at web scale); for tweets, Tao et al. (2013) grade near-duplicates in five levels and learn to tell them apart. The nearest precedents for reading reuse over time are the Viral Texts project's reprinting networks of 19th-century newspapers (Smith, Cordell & Dillon 2013; Smith, Cordell, Dillon, Stramp & Wilkerson 2014) and the tracking of a phrase's variants across news sites and blogs, with who publishes first and how far the others lag (Leskovec, Backstrom & Kleinberg 2009). The reprinting networks are undirected: two newspapers are tied by the texts they share, and the first printing serves to time the reprints. Pointing every copy at the earliest publication, as a forward points at its origin, is Pulpit's own step, and the caveat below is its price. Pulpit's pipeline, deterministic and dependency-free: Unicode NFKC + lower-case, URLs / `t.me` links / `@handles` / e-mails removed, word tokens only (punctuation and emoji drop out — a copy that only swaps the link scores 1.0); word `near_copy_shingle_size`-grams; posts under `near_copy_min_tokens` tokens ignored; a channel's recurring shingles (a shingle in ≥ 20 % of its eligible posts and in at least two of them, channels with ≥ 5 such posts) removed as header/signature boilerplate, and a post left with fewer than three shingles dropped; an exact all-pairs similarity join by prefix filtering (Chaudhuri, Ganti & Kaushik 2006; Bayardo, Ma & Srikant 2007; the PPJoin family of Xiao et al. 2008, without its positional filter) — no MinHash approximation; each copy pointing to the earliest of its direct matches (date, then id). The threshold is application-dependent in the literature — the AltaVista study formed its clusters at a resemblance of 0.5, and for Broder two documents are "roughly the same" when their resemblance is close to 1 — and the default 0.8 was chosen by reading the pairs of a real corpus band by band (a judgement on texts, with no figure a script could give): the 0.7–0.8 band is dominated by organisational *templates* with a substitution (the same announcement for another city), which are not copies of a specific post, while 0.8 and above is verbatim text with a prefix or suffix added.

**Interpretive caveat — read before using copy edges.** A forward edge carries Telegram's own provenance: the platform recorded that channel X took that post from channel Y. A near-copy edge is *inferred* provenance: Pulpit only observes that the same text appeared in Y before it appeared in X, both inside your scope. Four situations produce a copy edge without X having copied from Y:

- **Common third source.** Two channels quote the same manifesto, song lyric, press release or agency wire. The earlier poster gets the credit although both copied from outside Telegram.
- **Scope boundary.** The true origin may be an out-of-scope channel, an environment channel below the chosen level, or a message dated outside the in-target period. Whoever posted the text first *within scope* becomes the origin, so channels that entered the target earlier, or were crawled deeper into the past, are structurally favoured as origins.
- **Same operator.** A successor channel re-posting its banned predecessor's archive links the two although nobody copied anyone — on a corpus with many ban-and-rebrand cycles these are typically the heaviest copy edges. Evidence for the vacancy analysis; a confound for a reading of influence.
- **Templates and slogans.** A recurring organisational slogan re-posted daily yields one copy event per re-post, like a daily forward would. The default threshold keeps out an announcement template with a city swapped, but an identical slogan is, by definition, a near-copy, and a single pair can account for a large share of all copy events.

Three safeguards follow. The copy count travels in its own counter — `weight_copies` next to `weight_forwards` and `weight_mentions` in `edges.csv`, GEXF and GraphML — so any consumer can subtract it and recover the pure forward graph. Every detected link is written to `data/near_copies.csv` (per year on a timeline export) with its similarity, the publication lag in hours and the size of its text cluster, so a text shared by ten channels can be recognised as a meme or quotation rather than a copy of one specific post. And the rule is stated plainly wherever the option appears: a copy edge means *the same text appeared earlier there*, not *this channel copied from that one*.

**References:**
- Bayardo, R.J., Ma, Y. & Srikant, R. (2007) "Scaling up all pairs similarity search." *WWW '07*, 131–140. [doi:10.1145/1242572.1242591](https://doi.org/10.1145/1242572.1242591)
- Broder, A.Z. (1997) "On the resemblance and containment of documents." *Proceedings. Compression and Complexity of SEQUENCES 1997*, 21–29. [doi:10.1109/SEQUEN.1997.666900](https://doi.org/10.1109/SEQUEN.1997.666900) — resemblance, the Jaccard similarity of two documents' shingle sets.
- Broder, A.Z., Glassman, S.C., Manasse, M.S. & Zweig, G. (1997) "Syntactic clustering of the Web." *Computer Networks and ISDN Systems* 29(8–13):1157–1166. [doi:10.1016/S0169-7552(97)00031-7](https://doi.org/10.1016/S0169-7552(97)00031-7) — the AltaVista study.
- Chaudhuri, S., Ganti, V. & Kaushik, R. (2006) "A primitive operator for similarity joins in data cleaning." *22nd International Conference on Data Engineering (ICDE '06)*. [doi:10.1109/ICDE.2006.9](https://doi.org/10.1109/ICDE.2006.9) — prefix filtering.
- Henzinger, M. (2006) "Finding near-duplicate web pages: a large-scale evaluation of algorithms." *SIGIR '06*, 284–291. [doi:10.1145/1148170.1148222](https://doi.org/10.1145/1148170.1148222)
- Leskovec, J., Backstrom, L. & Kleinberg, J. (2009) "Meme-tracking and the dynamics of the news cycle." *KDD '09*, 497–506. [doi:10.1145/1557019.1557077](https://doi.org/10.1145/1557019.1557077)
- Smith, D.A., Cordell, R. & Dillon, E.M. (2013) "Infectious texts: Modeling text reuse in nineteenth-century newspapers." *2013 IEEE International Conference on Big Data*, 86–94. [doi:10.1109/BigData.2013.6691675](https://doi.org/10.1109/BigData.2013.6691675)
- Smith, D.A., Cordell, R., Dillon, E.M., Stramp, N. & Wilkerson, J. (2014) "Detecting and modeling local text reuse." *IEEE/ACM Joint Conference on Digital Libraries*, 183–192. [doi:10.1109/JCDL.2014.6970166](https://doi.org/10.1109/JCDL.2014.6970166)
- Tao, K., Abel, F., Hauff, C., Houben, G.-J. & Gadiraju, U. (2013) "Groundhog day: near-duplicate detection on Twitter." *WWW '13*, 1273–1284. [doi:10.1145/2488388.2488499](https://doi.org/10.1145/2488388.2488499)
- Xiao, C., Wang, W., Lin, X. & Yu, J.X. (2008) "Efficient similarity joins for near duplicate detection." *WWW '08*, 131–140. [doi:10.1145/1367497.1367516](https://doi.org/10.1145/1367497.1367516)

## `[scope]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `scope.include_lost` | Include channels currently flagged `is_lost=True` | `false` |
| `scope.environment_depth` | Environment level pre-filled in the **Environment level** field of the Outputs fieldset (`--environment-depth`): `0` = None (in-target channels only), `N` = also the environment channels within `N` citation hops of the monitored ones, as full participants — their messages counted only inside the span of the in-target periods (earliest start to latest end) | `0` |
| `scope.include_private` | Include channels currently flagged `is_private=True` | `false` |

## `[vacancy]`

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `vacancy.measures` | Vacancy-succession algorithms. Available: `AMPLIFIER_JACCARD`, `NEW_ADOPTERS`, `STRUCTURAL_EQUIV`, `BROKERAGE`, `ORIGIN_OVERLAP`, `STYLE`, `TEMPORAL`. Empty list disables vacancy analysis. See [Vacancy analysis](vacancy-analysis.md). | `[]` |
| `vacancy.months_before` | Look-back window (months) for orphaned-amplifier detection | `12` |
| `vacancy.months_after` | Forward window (months) for candidate adoption | `24` |
| `vacancy.max_candidates` | Maximum candidates ranked per vacancy | `30` |
| `vacancy.lost_channels` | Analyse every lost channel as a vacancy too (`--vacancy-lost-channels`), closed the day after its last stored message | `false` |

## `[robustness]`

Resistance to node removal: residual-size R-index per attack strategy, z-score + BH-adjusted empirical p against a null model, intra/inter community edge survival, ban-wave scenarios per partition, an optional backbone-sensitivity sweep, and an optional historical ban-replay validation. See [Robustness analysis](robustness-analysis.md).

There is no `robustness.enabled` knob — robustness analysis runs iff `robustness.strategies` is non-empty (`SA_ROBUSTNESS = bool(strategies)` in `settings.py`). The Operations panel's strategy checkboxes drive both the strategy list and the master switch.

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `robustness.alpha` | Serrano-Boguñá-Vespignani disparity-filter threshold applied before the attacks. Values in `(0, 1)` keep statistically significant edges only; `0` disables the filter and uses the full graph | `0.05` |
| `robustness.runs` | Number of independent random-failure runs averaged for the `random` strategy | `100` |
| `robustness.null` | Number of null-model simulations per strategy; `0` disables the null model (no z-scores / p-values). The empirical p-value's floor is `2/(K+1)` — the default 20 cannot certify α = 0.05; 79 or more give a single p room under it, and a q, corrected over the whole grid, needs several hundred (about 800 for twenty cells) | `20` |
| `robustness.null_model` | Which null to rewire against: `configuration` (keeps each channel's degrees and its own tie weights) or `reciprocal` (also preserves each node's reciprocated degree and global reciprocity — Squartini & Garlaschelli 2011) | `configuration` |
| `robustness.strategies` | Attack strategies. Static: `random`, `in_strength`, `out_strength`, `pagerank`, `betweenness`, `collective_influence`, `subscribers`. Dynamic (re-rank per removal): `in_strength_dyn`, `out_strength_dyn`, `pagerank_dyn`, `betweenness_dyn`, `collective_influence_dyn`, `fragmentation_dyn`. Use `["ALL"]` for every strategy. | `[]` |
| `robustness.seed` | Single seed driving every stochastic component of the robustness analysis | `42` |
| `robustness.sample` | Source-sample size for the R_reach metric on graphs larger than this many nodes | `500` |
| `robustness.alpha_grid` | List of disparity-filter α values for the backbone-sensitivity sweep (R recomputed per strategy×metric at each; `0` = full graph). Empty skips the sweep | `[]` |
| `robustness.replay` | Run the historical ban-replay validation (needs a timeline of disjoint periods — `outputs.timeline_step` set, `outputs.timeline_window` at 0 — and recorded `ChannelVacancy` closures) | `false` |

## `[coordination]`

Temporal co-forwarding coordination maps: channels tied when they repeatedly forward the same origin message within a short time window. The two map toggles sit on the second row of the Operations panel's **Outputs** fieldset and mirror `outputs.graph` / `outputs.graph_3d`. See [Coordination analysis](coordination-analysis.md).

| Path | Description | Built-in default |
| :--- | :---------- | ---------------: |
| `coordination.map_2d` | Generate the 2D coordination map (`coordination.html`, `--coordination-2d`) | `false` |
| `coordination.map_3d` | Generate the 3D coordination map (`coordination3d.html`, `--coordination-3d`) | `false` |
| `coordination.window_seconds` | Two forwards of the same origin message count as one coordinated event when they land within this many seconds of each other | `300` |
| `coordination.min_events` | Minimum distinct shared origins before a channel pair's coordination tie is kept | `3` |
| `coordination.backbone_alpha` | Keep, of the pairs that met the two thresholds, the ties of their disparity-filter backbone at this α (`--coordination-backbone-alpha`; see [Coordination analysis § The backbone](coordination-analysis.md#the-backbone)). `0` = every such pair is a tie; `0.05` is the usual choice when filtering | `0.0` |

---

# `.system` — project-managed metadata

A small, committed file containing `APP_VERSION` and `REPOSITORY_URL`. These values are surfaced in the About modal and the export footer, and the writer stamps `APP_VERSION` into every `.operations-*` file it writes. The project maintains them — do not edit.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
