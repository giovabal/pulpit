# Export formats

Every export is written by the **Structural Analysis** operation (or `structural_analysis` on the CLI) into a named subdirectory of `exports/`. This document describes each output file and how to use it.

---

## Directory structure

Every page and download is named after what it shows, and a page and its downloads share their name
(`dominance.html`, `dominance.xlsx`, `dominance_pairs.csv`). An export holds only the pages it has data for.

```
exports/
  <name>/
    index.html              ← landing page: the study, every page by research question, every file, how to cite
    methods.html            ← the methods record (PARAMETERS.md as a page)
    data.html               ← the data dictionary: every file and column (DATA.md as a page)
    graph.html              ← structural 2D map (with --graph-2d)
    graph3d.html            ← structural 3D map (with --graph-3d)
    coordination.html       ← 2D co-forwarding coordination map (with --coordination-2d)
    coordination3d.html     ← 3D co-forwarding coordination map (with --coordination-3d)
    channel_table.html      ← channels (with --html)
    channel_table.xlsx      ← … as a spreadsheet (with --xlsx)
    nodes.csv, edges.csv    ← channels and ties as CSV (with --csv)
    scope.csv               ← the project's scope decisions: notes and review flags (always)
    network_table.html / .xlsx      ← whole-network statistics
    network_label_flows.csv         ← label → label citation flows (HOMOPHILY group + --csv)
    community_table.html / .xlsx    ← community statistics
    consensus_matrix.html           ← agreement of the grouping methods (with --consensus-matrix)
    structural_equivalence.html     ← structural equivalence matrix (with --structural-similarity)
    behavioural_equivalence.html    ← behavioural equivalence matrix (with --behavioural-equivalence)
    dominance.html / .xlsx          ← dominance analysis (with --dominance)
    dominance_channels.csv, dominance_pairs.csv
    event_impact.html / .xlsx / .csv  ← event impact (with --event-impact)
    boundary.html / .xlsx / .csv    ← the environment channels as candidates for the target (with --environment-depth)
    links.html / .xlsx              ← outbound links (with --links)
    links_channel_sites.csv, links_colinking.csv
    activity.html / .xlsx           ← the home page's monthly charts and totals (on unless --no-activity)
    activity_monthly.csv, activity_reactions.csv, activity_totals.csv
    audience.html / .xlsx           ← the commenters (on unless --no-audience)
    audience_<section>.csv
    interesting_messages.html       ← posts ranked by structural reach (with --interest-structural)
    robustness_table.html / .xlsx   ← node-removal robustness (with --robustness)
    vacancy_analysis.html           ← replacement candidates of closed channels (with --vacancy-measures)
    network_compare_table.html      ← comparison of two analyses (compare_analysis)
    <page>_2.html, <table>_2.xlsx   ← the compared analysis' pages and workbooks (compare_analysis)
    methods_2.html, PARAMETERS_2.md ← the compared analysis' methods record (compare_analysis)
    network.gexf, network.graphml   ← the network for Gephi, igraph, NetworkX, Cytoscape (with --gexf / --graphml)
    dyads/                  ← data for network-modelling tools (with --dyadic-export; see docs/dyadic-models.md)
      README.md, actors.csv, edgelist.csv, events.csv, dyads.csv (with --mrqap), waves/
    PARAMETERS.md           ← every parameter behind the numbers (always)
    DATA.md                 ← the data dictionary as plain text (always)
    AGENTS.md, CLAUDE.md    ← the guide for AI assistants, and the line that points Claude Code at it (always)
    summary.json            ← name, counts and CLI options, machine-readable (always)
    robots.txt              ← crawler rules (always; see Publishing an export)
    .htaccess, _headers     ← no-index HTTP headers for Apache / Netlify / Cloudflare Pages (without --seo)
    sitemap.xml             ← the indexable pages (with --seo --public-url)
    css/, js/, favicon.ico, pulpit_logo.svg  ← what the pages share
    vendor/                 ← the libraries and fonts the pages use, each with its licence (always; about 2.8 MB)
    data/                   ← the JSON the pages read
      channels.json, channel_position.json, channel_position_3d.json, communities.json, meta.json,
      network_metrics.json, timeline.json (with --timeline-step), and each analysis' own file:
      structural_equivalence.json, behavioural_equivalence.json, robustness.json, dominance.json, mrqap.json,
      event_impact.json, boundary.json, links.json, activity.json, audience.json, interesting_messages.json,
      vacancy_analysis.json
      near_copies.csv, image_copies.csv  ← copy audit lists (with --near-copy-edges / --image-copy-edges)
    data_<period>/          ← the same for one period of a timeline: data_2024/, data_2024Q1/, data_2024-03/
    data_2/                 ← the compared analysis' data and its summary.json (compare_analysis)
    data_coordination/      ← the coordination maps' data and ties.csv, the list of their ties
                              (data_coordination_<period>/ per period with ties)
    media/channels/<username or id>/profile/  ← channel pictures the maps show
```

### Atomic writes

All output first goes to a `<name>.tmp` staging directory. Only after every file — including `PARAMETERS.md` and `summary.json` — has been successfully written is the staging directory renamed to `<name>`. Aborting an in-progress export (via the Abort button or Ctrl-C) leaves any previous export with the same name untouched, and deletes the unfinished `<name>.tmp`; so does a run that fails. A stale `<name>.tmp` directory left by a run that was killed otherwise (from a terminal, or by the system) is removed automatically at the start of the next export with the same name, and **Manage → Maintenance → Temporary files** removes the others ([Web interface § Maintenance](web-interface.md#maintenance--managemaintenance)). An analysis holds `exports/<name>.lock` for as long as it runs, so Maintenance leaves its folders alone, and a second analysis of the same name stops at once instead of overwriting them.

---

### Opening the output files: HTTP server vs. direct file access

The landing page, the methods record and the data dictionary open straight from disk (`file://`). Every other page
reads its data with JavaScript (`fetch()`), which browsers block for pages opened from disk: serve the folder over
HTTP. The downloads (spreadsheets, CSV, GEXF, GraphML) open in any program.

**No internet connection is needed.** The folder holds everything its pages use: Pulpit's own styles and scripts
(`css/`, `js/`) and, in `vendor/`, the libraries that draw the maps and charts, the icons and the fonts, with their
licences and a `README.md` naming each version. No page asks another host for anything, so an export served on a
computer with the network off, or on a closed network, shows every map and chart, and a published one does not tell
a third party who opens it. The `vendor/` folder is about 2.8 MB whatever the size of the network; it must travel
with the pages, so copy or upload the whole export folder
([Technology stack § The libraries are part of Pulpit](technology-stack.md#the-libraries-are-part-of-pulpit)).
An export written by Pulpit 0.33 or earlier loads its libraries from the internet instead, and keeps doing so.

**Quickest way to serve locally:**

```sh
cd exports/<name>
python -m http.server 8001
```

Open [http://localhost:8001](http://localhost:8001) in your browser. This works on macOS, Linux, and Windows — run it from any terminal with Python on the PATH.

If the Pulpit web interface is already running (`python manage.py runserver`), the export is also accessible at `http://localhost:8000/exports/<name>/index.html` without starting a separate server.

---

## Publishing an export

An export is a static web site: upload the folder to any web server and it works there. Before you upload it, choose whether search engines should find it. **Presentation → SEO-optimised** (`--seo`) decides this for every page and file in the export, and it is **off by default**.

### Private (default): kept out of search engines and AI crawlers

Without `--seo`, the export asks every crawler to stay away, and asks AI crawlers explicitly:

- **Every page** asks not to be indexed, followed, cached, quoted in snippets, translated or used for AI (`<meta name="robots" content="noindex, nofollow, noarchive, nosnippet, noimageindex, notranslate, noai, noimageai">`). It also carries `<meta name="tdm-reservation" content="1">`, the [TDMRep](https://www.w3.org/community/reports/tdmrep/CG-FINAL-tdmrep-20240510/) machine-readable reservation of text and data mining under Article 4 of EU Directive 2019/790. Pages send no referrer, so clicking a link out of the export does not tell the other site where the export lives.
- **`robots.txt`** refuses every crawler (`User-agent: *` / `Disallow: /`) and repeats the refusal for each AI crawler by name: OpenAI's, Anthropic's, Perplexity's, Common Crawl's, ByteDance's, Meta's, Google's and Apple's AI-training tokens, and more (the list is `AI_USER_AGENTS` / `AI_ROBOTS_TOKENS` in `network/publication.py`).
- **`.htaccess`** (Apache) and **`_headers`** (Netlify, Cloudflare Pages) send the same refusal as an `X-Robots-Tag` HTTP header on every file, including the JSON data, CSV, spreadsheets and channel pictures, which a meta tag cannot cover. On Apache, `.htaccess` also answers the AI crawlers with *403 Forbidden*, since several ignore `robots.txt`.

These are requests that reputable search engines and AI companies honour, not access control. Anyone who has the address can still open the export, and so can a crawler that ignores the rules. For material that must stay confidential, put the folder behind a password (HTTP authentication on the server) or do not upload it.

### Search-optimised (`--seo`): made to be found

With `--seo`, the export is built to rank and to show well when shared:

- Every page the landing page links to is indexable and has its own `<title>`, a `<meta name="description">`, and Open Graph and Twitter tags for link previews. A page the landing page does not link to (a page of your own dropped into the folder) stays `noindex`. An export holds only the pages it has data for: a map page is written only when its map was requested.
- The landing page describes the export as a schema.org [`Dataset`](https://developers.google.com/search/docs/appearance/structured-data/dataset), which Google Dataset Search reads. The description has the number of channels and ties and the date range, and its downloads are the export's CSV, XLSX, GEXF and GraphML files. The other pages have a breadcrumb back to the landing page.
- `robots.txt` lets every crawler in.

Set **Public URL** (`--public-url https://example.org/report/`) to the address the export will have once uploaded. Pages then get a canonical link and `og:url`, and `sitemap.xml` lists the indexable pages, with `robots.txt` pointing to it. Both need full addresses, so without a public URL neither is written, and the run warns you. The address is recorded in `summary.json`, and **Compare Analysis** reuses it, as it keeps the export's `--seo` choice unless told otherwise.

### Where the files take effect

- `robots.txt` counts only at the root of a site (`https://example.org/robots.txt`). If the export goes into a subfolder, copy its rules into the site's own `robots.txt`, adding the folder to each path. With `--seo`, submit `sitemap.xml` in Google Search Console or Bing Webmaster Tools. The page tags work wherever the folder sits.
- `.htaccess` is read by Apache wherever `AllowOverride` permits it. If the server answers *500 Internal Server Error* after you upload the folder, the host does not allow these settings: delete `.htaccess`. `_headers` is read only at the root of a Netlify or Cloudflare Pages site. GitHub Pages reads neither file, and some upload tools skip files whose names start with a dot.
- When you replace an online export with one made under the other setting, delete the old folder first, so a stale `.htaccess` or `sitemap.xml` does not stay behind.
- Disallowing a page in `robots.txt` keeps crawlers from reading it. Search engines can still list its bare address, with no title or snippet, if another site links to it. The `noindex` tags and headers cover crawlers that do fetch the page.

---

## index.html — landing page

The entry point. It opens with the study: the analysis' title, its author and description (**Manage › Project**,
as they stood when the analysis ran), the number of channels and ties, the period, what a
tie is and how it is weighted, the timeline, the date it was generated and the Pulpit version, the project's
*Channel selection criteria* (folded; **Manage › Project** → *Criteria*, as they stood when the analysis ran), with
links to the methods record, the data dictionary and *How to cite*. The pages follow in cards grouped by research question:
*Maps*, *Network structure*, *Channels*, *Change over time* (with the timeline's periods), *Content and audience*,
*Resilience and succession*, and *Comparison* when Compare Analysis has added the compared analysis' pages. Each
card opens its page, downloads its files and links its method document. *Data and methods* lists every file of the
export, by kind, with its format, size and what it holds; *How to cite* gives a citation of the analysis and one of
the software.

The landing page is written last, from the files actually on disk, so it never links a page or a file the export
does not hold.

### Navigation

Every page shares one top bar: the Pulpit logo and a breadcrumb lead back to the landing page, and the *Contents*
menu lists every page of the export, grouped as on the landing page, the current page marked. Each page opens with its
title, the question it answers and, on the right, its *Method* document and a *Download* menu of its own files. Long
pages list their sections under *On this page*; the method details sit in a *How to read this page* block. The maps
carry the same bar, floating over the canvas.

Method links point at the documentation of the version that produced the export (the release tag; `main` for a
development build), so they keep describing the method the numbers came from.

### Spreadsheets

Every workbook opens on an **About** sheet: the analysis and its scope, when and with what it was made, its method
document, then every sheet and every column with its meaning. Each other sheet holds one table, its header row frozen
and filtered, its columns sized and formatted: shares as percentages of the 0–1 fractions the cells hold, p- and
q-values with three decimals (`< 0.001` below that), counts with thousands separators; every cell keeps its exact
value, and a yes/no column holds `1` / `0`. A table given for every period of a timeline opens with a **Period** column
("All periods" for the whole range, then each period's key), so every period sits in the same table and a filter on
that column shows one; a table without that column covers the whole range only. A table too long for one sheet (a
sheet holds 1,048,576 rows) continues in a sheet of the same name followed by `(2)`, `(3)`… A table with one row per
channel, or per pair of channels, carries the channels' ids (`Channel ID`), the same in every file of the export.

---

## graph.html — structural 2D map

<figure>
<img src="../webapp_engine/static/screenshot_08.jpg" alt="Options panel in the interactive graph">
<figcaption><em>Options panel: switch community strategy, resize nodes by any computed measure.</em></figcaption>
</figure>
<br>

Generated with `--graph-2d`. **Requires an HTTP server** — see [Opening the output files](#opening-the-output-files-http-server-vs-direct-file-access).

**Controls:**

- **Search** — type a channel name to highlight and zoom to it
- **Community filter** — colour nodes by any active community strategy; switch strategies via the options panel
- **Node size** — resize nodes by any computed measure (PageRank, amplification, etc.)
- **Click a node** — opens a detail panel with subscriber count, all computed measures, and direct links to the channel and to its detail page in the web interface
- **Period navigator** — appears when the export has a timeline; step through its periods (years, quarters or months) with animated transitions (see [Workflow § Timeline export](workflow.md#timeline-see-how-the-network-changed-over-time))

**On a large network** the controls answer at once: a change of colouring, of size, of style or of an edge option, a
selection, a group filter repaint what changed without reading the whole network again, whatever its size. What still
grows with the network is drawing its edges, all of which are drawn: the map hides them while it is dragged or zoomed
and shows them again when it rests. With a timeline of at most twelve periods, a map of up to 2,000 channels reads
its periods ahead, so that every transition starts at once; a larger map, or a longer timeline, reads a period when
it is first shown, and the two next to it in the background.

<figure>
<img src="../webapp_engine/static/screenshot_16.jpg" alt="Structural 2D map">
<figcaption><em>Details of the structural 2D map (fully opaque edges, vaporwave palette).</em></figcaption>
</figure>
<br>

> **[PLACEHOLDER: `images/workflow-timeline-nav.gif`]** Period navigator: step through the timeline's periods with animated transitions.

### Keyboard, screen reader and phone

The map can be read without a mouse. **Tab** reaches it (the first stop of the page is a *Skip to the map* link), and
while it holds the focus its keys show at the top of the screen:

| Key | What it does |
|:----|:-------------|
| Arrow keys | Move the view |
| `+` `-` `0` | Zoom in, zoom out, show the whole map |
| `N` `P` | Select the next / the previous channel, in the order of the measure that sets the channels' size, largest first |
| `Home` `End` | Select the first / the last channel of that order |
| `Enter` | Move to the selected channel's panel |
| `/` | Open the search |
| `Escape` | Close the panel, clear the selection and return to the map |

Selecting a channel — with a click, from the search or with the keys — is announced to a screen reader with its name
and how many channels it cites and is cited by (stepping with the keys also says its place in the order); a selected channel outside the view is brought
into it. In the panel, *Mutual ties*, *Cited by* and *Cites* are lists of buttons: choosing a channel there selects it,
so the network can be walked from neighbour to neighbour. Choosing a search result closes the search and moves to the
channel's panel. The 3D map answers its own keys, listed in its *About* dialog. On the 2D map and on the pages, the
reader's *reduce motion* setting turns the animated transitions into immediate changes.

On a phone the controls become a bar along the bottom and the channel's panel a sheet over the lower half of the
screen, the map staying visible above it; two fingers zoom the map, and the page itself can still be zoomed from any
panel or dialog. Every page of the export follows the same rules (WCAG 2.2 AA): a skip link, one main heading, a visible
focus indicator in both themes, and targets of at least 24 px. The equivalence and consensus matrices are a single
Tab stop: the arrow keys, `Home` and `End` move between their cells, each read with its two channels and its value.

---

## graph3d.html — structural 3D map

Generated with `--graph-3d`. **Requires an HTTP server** — see [Opening the output files](#opening-the-output-files-http-server-vs-direct-file-access).

- Rotate, zoom, and pan the graph in three dimensions
- Click a node to open the same detail panel as in the 2D view
- The period navigator is also present when the export has a timeline

<figure>
<img src="../webapp_engine/static/screenshot_07.jpg" alt="Node detail panel in the structural 3D map">
<figcaption><em>Node detail panel: subscriber count, all computed measures, direct channel link.</em></figcaption>
</figure>
<br>
<figure>
<img src="../webapp_engine/static/screenshot_06.jpg" alt="Structural 3D map">
<figcaption><em>Structural 3D map (~800 nodes, ~5,000 edges): rotate, zoom, click nodes to inspect measures.</em></figcaption>
</figure>

---

## channel_table.html / .xlsx — per-channel metrics

One row per channel. All computed measures appear as sortable columns. Generated with `--html`; the Excel version with `--xlsx`.

Columns: the channel's id, name and Telegram address, its label in the primary label group, its environment depth, subscribers and messages, its in- and out-strength, every computed measure (PageRank, amplification factor, …), its community under each grouping method (`Community: <method>`), its label in each label group used as a partition (`Label: <group>`), how far each method's seeded fits agree on its community (`Assignment stability: <method>`, see [Community detection § Where the partition is settled](community-detection.md#where-the-partition-is-settled)), and its first and last month of activity. On a timeline export the workbook's `Channels` sheet holds every period, one row per channel and period.

Click any column header to sort. Download the `.xlsx` for further analysis in a spreadsheet application.

**Filter rows**, above the table, keeps the rows whose text holds every word typed, whatever the case; it shows how many rows are kept, is emptied by its *Clear* button or the Esc key, and stays as typed when another period is chosen.

**Long tables.** A table of the export with up to 1,000 rows is whole in the page. A longer one, on any page, holds only the rows in view and takes the others in as it is scrolled, so that sorting and filtering stay immediate at tens of thousands of rows. Three things then differ, and a line above the table says so: the browser's own search (Ctrl+F) finds only the rows in view, so the filter box is the way to find a row (such a table gets one when its page has no filter of its own); each row is on one line, where a short table wraps long names; and printing gives every row the filter keeps, which takes a moment on a very long table. The sort order is the same either way.

---

## network_table.html / .xlsx — whole-network statistics

Whole-network metrics organized by group (SIZE, PATHS, COHESION, etc.), one row per metric. Includes an interactive scatter plot: drop any two measures on the axes to compare their distributions across channels. A modularity-by-strategy table shows partition quality for every active community detection algorithm. (The cross-strategy **Partition comparison** matrices are rendered on `community_table.html`; the workbook has them in its `Partition comparison` sheet, one row per index and pair of methods.) The workbook holds one table per sheet: `Statistics`, `Modularity`, `Partition comparison`, and the sheets of the options below.

- With the `SIGNIFICANCE` group, the metrics table gains one **vs …** column per random-graph baseline (z and p); the `HOMOPHILY` rows fill the *vs label permutation* column. The workbook's `Statistics` sheet carries the same z / p columns.
- With the `HOMOPHILY` group, a **Homophily by label group** section follows: per partition label group the assortativity and E-I line, a per-label table (inbreeding homophily citing / cited with BH stars, net-exporter index, out-of-scope share) and the label → label **citation-flow heat map**, coloured by the ties of each flow over those its channels' degrees give, with a second one that reads each flow between two labels among the ties that leave a label. The workbook adds the `Homophily` (one row per label group), `Homophily by label` and long-format `Label flows` sheets, each with a `Period` column; with `--csv`, `network_label_flows.csv` is the `Label flows` table.
- With `--mrqap`, a **Dyadic regression (MRQAP)** section shows the two models' coefficients, standardised β, t and permutation p; the workbook adds the `MRQAP models` and `MRQAP coefficients` sheets. Raw payload: `data/mrqap.json` (and `data_<period>/mrqap.json`).

`network_metrics.json` carries all of it per period: `summary_rows` (each with its `significance`), `significance_columns`, `label_mixing` and `mrqap`.

For a full explanation of each metric, see [Whole-network statistics](whole-network-statistics.md).

---

## community_table.html / .xlsx — per-community metrics

One section per active community detection strategy. For each strategy: a table of per-community structural metrics (node count, internal/external edges, density, reciprocity, clustering, E-I index, path lengths), each group's *cohesion* against chance and its *citation balance* ([Community detection § What each block is](community-detection.md#what-each-block-is)), a modularity-contribution column, for the methods that report the best of several fits a *Stability* column and a line on how many channels the fits settle ([Community detection § Where the partition is settled](community-detection.md#where-the-partition-is-settled)), and a collapsible label × community distribution panel (when the channels hold more than one label of the primary group). Under the stochastic block model's table, a *Who cites whom between blocks* matrix sets every pair of blocks against chance. The workbook's `Communities` sheet has one row per community of every method (and period), with its colour and its members, and its `Group flows` sheet the ties between every pair of groups of each detection method, with the number chance gives. The group a detection method puts its channels without a tie in is shown as *Without ties*, the channels it leaves alone are listed together as *Single channels*, and neither is counted as a community ([Community detection § Channels that belong to no community](community-detection.md#channels-that-belong-to-no-community)).

A **Partition comparison** block (cross-strategy ARI / AMI / NMI / VI heat-maps, with a period selector) sits below the per-strategy tables — see [Whole-network statistics § Partition comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi).

When the export has a timeline of two or more periods (`--timeline-step`), the full-range view additionally renders, under each strategy, a **Community flow** alluvial diagram — one column per period, communities stacked as boxes, and ribbons tracking how channels move between communities from one period to the next (thickness ∝ channel count). It is built client-side from the per-period `data_<period>/communities.json` files; with overlapping sliding windows it says so, since consecutive columns then share most of their messages. See [Community detection § Community flow across years](community-detection.md#community-flow-across-years) for how to read it.

At the foot of the page is an interactive **Community intersection** Sankey: pick any two strategies and a period (or the whole range) to see, as flows, how many channels each pair of their communities shares — the two partitions' cross-tabulation rendered as a bipartite Sankey. See [Community detection § Community intersection (Sankey)](community-detection.md#community-intersection-sankey).

For a full explanation of the metrics, see [Whole-network statistics](whole-network-statistics.md) and [Community detection](community-detection.md).

---

## structural_equivalence.html — structural equivalence matrix

Generated with `--structural-similarity` (the option keeps its earlier name; the page and its data file are named after what they show, structural equivalence).

A lower-triangle SVG heatmap where each cell (i, j) shows the **structural equivalence** (Lorrain & White 1971) of channels i and j: the cosine similarity of their weighted *tie profiles* — each channel's weighted out-citations to, and in-citations from, every other channel (`P = [A | Aᵀ]`, self-ties dropped), compared over third channels (the tie between the two channels compared is left out). Two channels score high when they cite, and are cited by, the same channels.

Color scale: white (similarity = 0, no shared neighbours) → steel-blue (similarity = 1, identical neighbourhood). Diagonal is always 1 and is marked in grey. Hover a cell for a tooltip: "Channel A × Channel B: 0.8742."

A sort dropdown above the matrix controls channel ordering:
- **Community** (default): groups channels by their plurality community assignment, making block-diagonal structure visible when communities are structurally cohesive.
- **Any measure** (e.g. PageRank): sorts channels descending by that value.

Pre-computed data is stored in `data/structural_equivalence.json` (lower-triangle float matrix + node labels and measure list). The page loads `channels.json` and `communities.json` at runtime for sorting.

See [Whole-network statistics § Structural equivalence matrix](whole-network-statistics.md#structural-equivalence-matrix) for interpretation guidance.

---

## behavioural_equivalence.html — behavioural equivalence matrix

Generated with `--behavioural-equivalence`.

A lower-triangle SVG heatmap where each cell (i, j) shows the Gower similarity (1 − mean absolute difference) of channels i and j's **behavioural-measure profiles**: amplification factor, content originality, visual originality, diffusion lag, and audience/activity volume (followers, message count) — whichever were computed. A share is compared as it is, any other measure by its rank among the channels; a measure either channel lacks (e.g. diffusion lag for a channel with no dated forwards) is left out of that pair's comparison. Two channels score high when they behave alike, independent of their network position.

Sort controls and rendering match the structural equivalence matrix, but for the colours, which run between the 2nd and the 98th percentile of the similarities (the two values beside the scale). Pre-computed data is stored in `data/behavioural_equivalence.json`: the same layout as `structural_equivalence.json`, plus `measures_present` (which of the measures each channel has) and `color_range` (the two ends of the colour scale); a cell is `null` for a pair with no measure of behaviour in common (followers and message count alone do not make one).

See [Whole-network statistics § Behavioural equivalence matrix](whole-network-statistics.md#behavioural-equivalence-matrix) for interpretation guidance.

---

## consensus_matrix.html — cross-strategy agreement

Generated with `--consensus-matrix` (requires at least two non-metadata (non-LABELGROUP) community strategies).

A lower-triangle balloon plot where each cell shows how many active strategies co-assign a pair of channels to the same community. Larger, redder circles indicate higher agreement. Channels are sorted by plurality community assignment so that consistently co-clustered pairs appear near the diagonal.

Hover a cell for a tooltip: "Channel A × Channel B: N/K partitions agree."

See [Community detection § Consensus matrix](community-detection.md#consensus-matrix) for interpretation guidance.

---

## vacancy_analysis.html — vacancy succession analysis

Generated when at least one `--vacancy-measures` algorithm is selected (the vacancies are those recorded in Manage → Vacancies and, with `--vacancy-lost-channels`, every lost channel). **Requires an HTTP server** — see [Opening the output files](#opening-the-output-files-http-server-vs-direct-file-access).

Loads `data/vacancy_analysis.json` at runtime and renders an accordion: one panel per vacancy channel with [enough data](vacancy-analysis.md#when-the-data-are-enough), each listing scored replacement candidates with sortable columns for every selected measure, then a folded table of the vacancies not analysed and why.

See [Vacancy analysis](vacancy-analysis.md) for a full description of the algorithms and how to interpret the scores.

---

## robustness_table.html / .xlsx — node-removal robustness

Generated when `--robustness` is enabled, with the HTML produced when `--html` is also set and the XLSX when `--xlsx` is set. **The HTML requires an HTTP server** — it loads `data/robustness.json` at runtime.

The HTML page contains a sortable summary table (one row per strategy and measure with R, the random networks' mean and SD, z, p, q and the critical share), one chart per measure overlaying every attack strategy's residual-size curve on its random-network band, the efficiency chart, and the scenario tables. The workbook has the same data, one table per sheet (`Summary`, `Curves`, `Efficiency`, `Ban waves`, `Modular`, `Ban replay`, `Alpha sensitivity`); see [Robustness analysis](robustness-analysis.md).

`data/robustness.json` carries the full payload (config, graph metadata, per-strategy curves and R/f_c values, optional null-model statistics, optional modular curves). `None` is used for undefined ratios so the file is plain JSON (no `Infinity` / `NaN`).

See [Robustness analysis](robustness-analysis.md) for what each metric measures, how to interpret the z-score, and the limits of the null model.

---

## dominance.html / .xlsx / .csv — dominance analysis

Generated when `--dominance` is enabled: `data/dominance.json` always, the HTML page with `--html`, the workbook with `--xlsx`, the two CSVs with `--csv`. **The HTML requires an HTTP server** — it loads `data/dominance.json` (and `timeline.json` for the period navigator) at runtime.

The page opens with the whole-network hierarchy tests (SpringRank energy, triangle transitivity and rank consistency, each against orientation-shuffled nulls), then a **Channels** table — one row per ranked channel with its role (dominant / dependent / broker / allied / peripheral), SpringRank and its rank, David's score, satellites, supplies, its own largest dependence and reach concentration — and a **Pairs** table oriented dependent → dominant with each side's content and reach dependence, the validation of each link and the net balance. The workbook has `Channels`, `Pairs` and `Hierarchy` sheets (each with a `Period` column on a timeline export); the two CSVs carry the `Channels` and `Pairs` tables of the full range, with the same columns in snake_case. With `--dominance` on, the channel table and map also gain a **David's score** column. With a timeline each `data_<period>/` carries its own `dominance.json`.

See [Dominance analysis](dominance.md) for the method, the null model and how to read the roles.

---

## coordination.html / coordination3d.html — co-forwarding coordination maps

Generated per toggle — `coordination.html` with `--coordination-2d`, `coordination3d.html` with `--coordination-3d` — when at least one channel pair survives the thresholds. **Both require an HTTP server** — they are the standard 2D/3D graph viewers re-pointed at `data_coordination/` (`channels.json`, `channel_position.json`, `channel_position_3d.json`, `communities.json`), which holds the coordination network: channels tied when they repeatedly forwarded the same origin message within `--coordination-window` seconds, with edge weight equal to the number of distinct co-forwarded origins and the coordination node measures (`coordination_strength`, `coordination_partners`, `coordination_ratio`) driving the *Nodes dimension* selector. Only channels with at least one retained tie appear. Node colours and community assignments match the main maps, so the two layers read side by side. Beside the four files, `data_coordination/ties.csv` lists the ties of the map, one row per pair of channels, with the origins they forwarded in step and what chance alone gives the tie (`expected_in_step`, `ratio`, `p`): see [Coordination analysis § What chance gives a tie](coordination-analysis.md#what-chance-gives-a-tie).

With a timeline (`--timeline-step`), each period with surviving ties additionally gets a `data_coordination_<period>/` directory (the same four files and its own `ties.csv`), and `data_coordination/timeline.json` lists those periods — the coordination pages then show the same period navigator as the main maps, with per-period layouts seeded from the full-range coordination layout for a stable orientation.

See [Coordination analysis](coordination-analysis.md) for the method and interpretation guardrails.

---

## network_compare_table.html — network comparison

Generated by Compare Analysis, which writes into an existing export (`--target <name>`, *this analysis*) the comparison with another one (the compared analysis). It stops with a message when the target is not an export, when the two are the same export, when a structural analysis is writing either of them, when the compared folder holds a link (a symlink), and on an export made by an earlier version of Pulpit (one whose pages do not carry the shared navigation) — run its structural analysis again, then compare. The compared analysis' workbooks are copied into the export as `<name>_2.xlsx`, the `.json` and `.csv` files of its data as `data_2/` (with its own `summary.json`) and its methods record as `PARAMETERS_2.md`, shown as `methods_2.html`. Its pages are not copied: each is written again as `<name>_2.html` from this installation's own templates, with the compared analysis' data, label-group names and layouts, so that a compared export received from someone else brings no script of its own; the landing page lists them under *Comparison*, and each of those workbooks' About sheet states the compared analysis' own scope. Both analyses are compared over their whole period: the compared analysis' copied pages have no period selector. The whole-network statistics need an analysis made with HTML or Excel output; for one made without, the page shows its channels only. A new comparison into the same export replaces the previous one; a new structural analysis of the export removes it.

Contains:
- *The two analyses*: each one's export name, size, period, tie definition and weight, date and version, and a link to its methods record
- The whole-network statistics of both, side by side (a dash where an analysis did not compute one)
- The modularity of each grouping method in both
- The in-strength or out-strength distribution of both, on shared bins
- A scatter plot of the channels of both on any two measures they share, with each one's power-law trend, and a "Normalise axes to 0–1 per analysis" toggle that min-max-scales each analysis independently, so that size-dependent measures can be compared across networks of different sizes

See [Workflow § Network comparison](workflow.md#compare-two-networks) for how to generate it.

---

## scope.csv — scope decisions

Written in every export. One row per channel the analyst gave a **scope note** or a **needs review** flag in the
channel editor (Manage › Channels), in target or not: in target first, then by name. It is read from the database
when the analysis runs, so editing a note later does not change an export already made. Its columns:
`channel_id`, `channel` and `url` as in `nodes.csv`; `in_target` (1 when the channel holds an in-target label
period, i.e. belongs to the population the project studies); `in_target_periods` (each period as start – end, `…` for an open side, `always` for an undated one);
one `label_<group>` column per label group, container groups included (its label there on the day the analysis ran;
every active label, joined by `; `, for a group allowing several; the parent of the label held below, for a container
group); `in_graph` (1 when the channel is a node of this export's graph: an in-target
channel with ties in the analysed period, or an out-of-target one entering as a dead leaf or an environment channel);
`needs_review`; and `scope_note`. The landing page offers it from the selection criteria, and the methods page
among its downloads. With `--seo` every page may be indexed but this file: it is never listed among the dataset's downloads,
`robots.txt` disallows it, and `.htaccess` / `_headers` serve it with `X-Robots-Tag: noindex` (written only where the
site has no such file of its own).

## nodes.csv / edges.csv — CSV node and edge lists

Generated with `--csv`. Two plain-text CSV files, the most portable format for downstream analysis in R, Python, pandas, or shell scripts.

### nodes.csv

One row per channel: the channel table, the same columns as `channel_table.xlsx` in snake_case. Every CSV of an
export follows the same conventions: UTF-8, snake_case headers (the letters and digits of any script are kept, so a
label group named in Greek or Cyrillic keeps its name), an empty cell for a value that does not exist, booleans
as `0` / `1`, shares as fractions from 0 to 1, dates in ISO 8601. Text that a spreadsheet would run as a formula — a channel title beginning with `=`, `+`, `-` or `@` — is written behind an apostrophe (`'=…`), so opening a file in Excel or LibreOffice never executes it; strip that leading apostrophe when reading such a column with other software (channel ids are the keys to join on, never titles).

| Column | Content |
| :----- | :------ |
| `channel_id` | Pulpit's id of the channel: the id every file of the export uses (`edges.csv`, `dyads/`, the dominance and link CSVs) |
| `channel` | Channel name |
| `url` | Telegram URL |
| `label` | The channel's label in the primary label group |
| `environment_depth` | 0 for an observed channel, k for a channel of the environment reached at citation distance k |
| `subscribers` | Subscriber count |
| `messages` | Message count |
| `in_strength`, `out_strength` | Weighted in- and out-degree: the strength of the ties received and sent |
| *measure columns* | One per computed measure (`pagerank`, `amplification_factor`, …): only the measures the run computed |
| `community_<method>` | The channel's community under each grouping method, as a number (`community_leiden_directed`) |
| `label_<group>` | The channel's label in each label group used as a partition (`label_nation`) |
| `activity_start`, `activity_end` | The channel's creation month (or that of its first message in the period, if earlier) and the month of its last message in the period (`YYYY-MM`) |

Rows are sorted by in-strength, most cited first, as in the HTML and spreadsheet channel tables. The
[data dictionary](#datamd--datahtml--the-data-dictionary) of each export lists its columns with their meaning.

### edges.csv

One row per directed tie, from the citing channel to the cited one:

| Column | Content |
| :----- | :------ |
| `source_id`, `source` | The citing channel: its id (`channel_id` in `nodes.csv`) and name |
| `target_id`, `target` | The cited channel |
| `weight` | Tie weight computed by the active `--edge-weight-strategy` |
| `weight_forwards` | Raw count of message forwards contributing to this tie (before normalisation) |
| `weight_mentions` | Raw count of mentions (`t.me/` links and @handles) contributing to this tie (before normalisation) |
| `weight_copies` | Raw count of near-copies contributing to this tie — posts of the source channel whose text re-posted an earlier post of the target channel without the forward header; always `0` unless `--near-copy-edges` was on (see [Configuration § Near-copies as edges](configuration.md#near-copies-as-edges)) |
| `weight_image_copies` | Raw count of image copies contributing to this tie — picture posts of the source channel re-posting an image of an earlier post of the target channel without the forward header; always `0` unless `--image-copy-edges` was on (see [Image copies](image-copies.md)) |

`weight_forwards + weight_mentions + weight_copies + weight_image_copies` equals the raw total from which `weight` is computed (with the exception of the `NONE` strategy, where `weight` is always 1.0 regardless of counts). This lets you re-apply any normalisation or filter to only forwards vs. only mentions vs. only copies — in particular to drop the *inferred* copy citations and keep Telegram's own forward provenance.

**Quick start in Python:**

```python
import pandas as pd

nodes = pd.read_csv("exports/my-export/nodes.csv")
edges = pd.read_csv("exports/my-export/edges.csv")

# Top 10 channels by PageRank
print(nodes.nlargest(10, "pagerank")[["channel", "pagerank", "subscribers"]])

# Ties where forwards outweigh mentions
forward_heavy = edges[edges["weight_forwards"] > edges["weight_mentions"]]
```

**Quick start in R:**

```r
nodes <- read.csv("exports/my-export/nodes.csv")
edges <- read.csv("exports/my-export/edges.csv")

library(igraph)
g <- graph_from_data_frame(edges[, c("source_id", "target_id", "weight")],
                           directed = TRUE, vertices = nodes)
```

### data/near_copies.csv

Written whenever **Include near-copies as edges** (`--near-copy-edges`) is on, whatever the other outputs — it is the audit trail of the copy citations the graph was built with. One row per detected copy → origin link; on a timeline export each `data_<period>/` carries the period's own list.

| Column | Content |
| :----- | :------ |
| `copy_channel`, `copy_channel_id`, `copy_message_id`, `copy_date` | The later post (the one read as a forward) and its channel |
| `origin_channel`, `origin_channel_id`, `origin_message_id`, `origin_date` | The earliest in-scope post with near-identical text and its channel — the edge target |
| `lag_hours` | `copy_date − origin_date` in hours (what the diffusion lag and the uptake lag receive) |
| `similarity` | Jaccard resemblance of the two posts' word-shingle sets (≥ the threshold by construction) |
| `copy_tokens`, `origin_tokens` | Normalised word counts of the two posts |
| `cluster_size` | Number of in-scope posts near-identical to this one, transitively — a text shared by ten channels is more likely a common quotation or meme than a copy of one specific post |
| `self_copy` | `1` when the origin is the copier's own earlier post (an archive re-post; it enters the graph only with *Include self-references*), else `0` |

A match proves the same text appeared earlier in another in-scope channel, not who copied whom; read this file before interpreting a copy edge.

### data/image_copies.csv

Written whenever **Include image copies as edges** (`--image-copy-edges`) is on; per timeline period too. One row per copy → origin **post** (an album is one post, identified by its first message):

| Column | Content |
| :----- | :------ |
| `copy_channel`, `copy_channel_id`, `copy_message_id`, `copy_date` | The later picture post and its channel |
| `origin_channel`, `origin_channel_id`, `origin_message_id`, `origin_date` | The earliest in-scope post showing the same image — the edge target |
| `lag_hours` | `copy_date − origin_date` in hours |
| `distance` | pHash Hamming distance of the matched images (0 = the same Telegram photo or an identical hash) |
| `cluster_size` | Posts in scope showing the image, transitively — a picture shown by many posts is more likely a common meme |
| `self_copy` | `1` when the origin is the copier's own earlier post |

See [Image copies](image-copies.md) for the guardrails.

---

## data/timeline.json — the timeline's periods

Written with `--timeline-step`. `{"step", "window_months", "overlapping", "periods": [...], "events": [...]}`:

- `step` — `year`, `quarter` or `month`; `window_months` — the sliding-window length (`null` = tumbling); `overlapping` — whether consecutive periods share days.
- `periods` — one entry per exported period, in time order: `key` (its `data_<key>/` directory: `2024`, `2024Q1`, `2024-03`; a sliding window takes the key of the step it ends with), `label` (`2024 Q1`, `Mar 2024`, `Apr 2023 – Mar 2024`), inclusive `start` / `end`, node and edge counts, the `has_*` flags the viewers filter on, and the period's `community_resolutions` / `community_fits`.
- `events` — the events recorded in Manage → Events inside the timeline: `date`, `subject`, `type`, `color`, `labels` (scope) and the `period_key` of the step containing the date (the navigators mark that period).

`data_coordination/timeline.json` has the same shape, listing only the periods with coordination ties. Exports before 0.29 wrote `{"years": [{"year", …}]}`; the viewers still read that form.

## event_impact.html / event_impact.xlsx / .csv — event impact

Written with `--event-impact` (`data/event_impact.json` always; the page with `--html`). For every event recorded inside the data: the weekly series of each metric around it, the fitted segments and the counterfactual continuation of the pre-event trend, and an effects table — level change (and its % for count metrics), slope change, HAC p, placebo p and BH q, plus notes (window cut by the data edge, few placebo dates, other events inside the window). A network-wide chart shows any metric's whole weekly series with the events marked. The XLSX has an `Effects` sheet (one row per event × metric × design, the CSV's layout) and a `Weekly series` sheet. With an environment level (`--environment-depth`) the series are those of the in-target channels, each event without a scope has a second table, the same series set against the environment's (rows of their own in the sheet and the CSV, `Compared with`: *the environment*), and the workbook has an `Environment series` sheet. See [Event impact](event-impact.md).

## boundary.html / boundary.xlsx / .csv — the boundary of the target

Written by every analysis with an environment level (`--environment-depth` 1 or more) whose network holds environment channels: `data/boundary.json` always, the page with `--html`, the workbook with `--xlsx`, the CSV with `--csv`. **The HTML requires an HTTP server** — it loads `data/boundary.json`.

The page ranks the environment channels, those the in-target channels cite without being in target, as candidates for the target. It opens with a check of the scores: some in-target channels are hidden among the environment, and each score is read on how many of them it ranks first. Then the **Candidates** table — one row per environment channel with its share of citations going to the target and the lower bound of that share, its seed PageRank, the in-target channels tied to it (mutual, citing it, cited by it) and the counts behind them — ordered by the score that found most, with filters by citations made, depth and name. The XLSX has a `Candidates` sheet (the CSV's layout) and a `Scores` sheet (the check). The page covers the whole range; a timeline adds no copy per period. See [Boundary](boundary.md).

## links.html / links.xlsx / links_channel_sites.csv — outbound links

Written with `--links` (`data/links.json` always, per timeline period too; the page with `--html`). The categories' share of link events, a label × category matrix per partition label group, one row per observed channel (linking posts share, distinct sites, platform diversity, monetisation / mainstream / alternative shares, categorised share, top sites), one row per site (category, messages, channels, first and last link, the labels linking most) and the co-linking pairs (shared sites against the number expected by chance, BH q, the shared sites rarest first; with `--colinking-fixed-degrees`, the expected number, p, q and verdict of the fixed-degree test beside them). The per-channel measures also join the channel table, `nodes.csv` and GEXF/GraphML. The XLSX has `Channels` / `Sites` (with a `Period` column on a timeline export), `Categories`, `Co-linking`, `Channel sites` and `Matrix <group>` sheets; `links_channel_sites.csv` is the long channel × site table with message counts, `links_colinking.csv` the pairs. See [Outbound links](outbound-links.md).

## activity.html / activity.xlsx / activity_*.csv — activity over time

Written unless `--no-activity`, when the scope holds at least one message (`data/activity.json` always; the page with `--html`). The monthly charts and the totals of the web app's home page, computed on the export's own scope: the observed in-target channels of the graph and their messages inside their in-target periods and `--startdate` / `--enddate`. The page's *Split by* selector switches between the whole network and each partition label group. The whole range only, whatever the timeline.

- `activity_monthly.csv` (sheet *Monthly*) — one row per month, label group and label: messages, active channels, channels new and gone silent, the median channel's messages, forwards, the four kinds of post as fractions (own, forwarded from the analysis, from outside, from a source not stored), views, views per post (mean of all posts, median of active channels, and the median channel's own posts and forwards), the part of the views held by the most viewed tenth of the channels, reactions, reactions and shares per 1,000 views (all own posts together, and the median channel), and the part of the posts whose counts were read too early to compare (`counts_read_early_share`, see [Activity over time § Counts read too early](activity.md#counts-read-too-early)). The rows with an empty `label_group` are the whole network. **Every label has its own rows**, where the page draws the five with the most active channels and the others together.
- `activity_reactions.csv` (sheet *Reactions*) — reactions per month and emoji over the whole network, every emoji.
- `activity_totals.csv` (sheet *Totals*) — the home page's cards over the whole range, for the whole network and for each label: channels, subscribers, messages, replies, commenters, media by kind, views, forwards and mentions inside and outside the analysis, first and last message.

Definitions and reading notes: [Activity over time](activity.md).

## audience.html / audience.xlsx / audience_*.csv — the commenters

Written unless `--no-audience`, when the scope holds at least one reply (`data/audience.json` always; the page with `--html`). The five sections of the web app's [Audience](audience.md) page, computed on the export's own scope: the observed in-target channels of the graph (so `--channel-types`, `--filter-labels` and the lost / private switches apply; dead leaves and environment channels are left out) and their posts inside their in-target periods and `--startdate` / `--enddate`. With `--timeline-step` each period is computed again on its own graph and days (`data_<period>/audience.json`, `has_audience` in `timeline.json`, a period navigator on the page; periods without comments are left out). The page shows each section's figures, charts and tables; the XLSX has a `Summary` sheet, the five main tables (`Participation`, `Breadth labels`, `Overlap pairs`, `Retention by month`, `Channel commenters` — the CSVs' columns with readable names, numbers kept numeric; on a timeline export `Summary`, `Participation` and `Overlap pairs` carry a `Period` column) and the tables beside them (`Activity`, `Breadth classes`, `Overlap channels`, `Overlap labels`, `Cohorts`); the CSVs cover the full range only; `audience_participation.csv`, `audience_breadth.csv`, `audience_overlap.csv`, `audience_retention.csv` and `audience_channel_commenters.csv` are the page's CSVs. Aggregates only — no commenting account is identified; channels are named, as on the page.

## network.gexf / network.graphml — network exchange formats

Generated with `--gexf` and `--graphml`. Import directly into [Gephi](https://gephi.org/), [Cytoscape](https://cytoscape.org/), or any other network analysis application that reads GEXF or GraphML.

Both files include all node attributes (channel name, its primary-group label as `organization`, subscriber count, environment depth — `0` in target, `k` for an environment channel *k* citation hops out, `1` for a dead leaf — all computed measures, community assignments for each active strategy) and edge weights.

---

## PARAMETERS.md — the parameters of the run

`PARAMETERS.md`, at the root of every export, is the reproducibility record of the run: everything that shaped its numbers, in one readable document — paste it into a methods appendix, or diff two of them to see why two exports differ. It is written at the end of the run, just before `summary.json` and inside the staging directory, so it is published atomically with the export it describes (one file per export; the per-year exports of a timeline run share it).

- **Header** — export name, generation time, Pulpit version, the project's author, and the size of the full-range graph.
- **Channel selection** — the project's criteria for admitting a channel to the corpus (**Manage › Project** → *Criteria*) as they stood when the analysis ran; left out when the project states none.
- **Run options** — what was chosen for this run (CLI flags, the Operations panel, or the configuration fallbacks), *as resolved*: defaults filled in and automatic values replaced by the value actually used — the CPM resolution γ of a bare `LEIDEN_CPM` (the network density), the basis a `MODULEROLE` resolved to, the ForceAtlas2 iteration count an `Nx` value became, the vacancy candidate cap, the structural-interest basis. Grouped by topic (scope & data window, edges & weights, near-copies, measures — one row per measure token —, communities — one row per strategy instance, plus a per-year γ table for the CPM-family strategies on a timeline run —, network statistics, layout, robustness, coordination, dominance, vacancy, structural interest, timeline). Each row gives the value, the CLI flag and what the option controls; the features the run did not compute are listed in one closing line. A run made with a [saved calibration](calibration.md#saved-calibrations) (`--calibration`) has a *Calibration* topic: its name, its description, the timeline it was saved for (and whether that is the run's), and the value of each calibrated parameter next to Pulpit's own.
- **Fixed parameters** — the values set in Pulpit's code (seeds, iteration counts, thresholds, and the library defaults the code relies on, which it passes explicitly), one table per section, listed only for the parts of the analysis that ran. Each row names the parameter, its value, what it affects, and where it is set (`module.py: CONSTANT`). Every analysis module declares these next to the constants it uses (a `FIXED_PARAMETERS` tuple, `network/parameters.py`), so the document is read from the very values the computation used. A value a calibration set is listed as the run read it, marked *Set by the run's calibration* with Pulpit's own.
- **Software** — Python and the versions of the libraries that compute results (networkx, python-igraph, leidenalg, graph-tool, numpy, scipy, scikit-learn, umap-learn, fa2, Django); a library that is absent reads *not installed*.

`summary.json` carries the same run options in machine-readable form, to reproduce a run; `PARAMETERS.md` is the human-readable counterpart that also records the fixed parameters and the software.

## DATA.md / data.html — the data dictionary

Every export describes its own files. `data.html` (a page of the export, in its navigation) and `DATA.md` (the same as
plain text) list every downloadable file by kind (methods and records, spreadsheets, CSV tables, network files,
folders) with what it holds, then every column of every CSV and every sheet of every workbook with its meaning. The
tables kept inside folders are listed too: the copy audit lists `data/near_copies.csv` and `data/image_copies.csv`, and
the files of the `dyads/` bundle. The folders and files written once per timeline period make one row each
(`data_<period>/`, `data_coordination_<period>/`, `dyads/waves/wave_<period>.csv`), which says how many there are.

The columns are read from the files themselves, so the dictionary always matches them. The meanings come from
`network/data_dictionary.py`. A column is described in the table it stands in: *Ratio* is observed over expected ties in
the label flows, and surviving ties inside over between communities in the modular robustness table. A column the
table does not single out takes its general meaning, keyed by its snake_case form, so a spreadsheet header
(`In-strength`) and its CSV counterpart (`in_strength`) share one entry. The workbooks' About sheets read the same
meanings. A file that cannot be read is listed with a note instead of its columns.

## AGENTS.md — asking an AI assistant about an export

An assistant that can open the files of a folder (Claude Code, Codex, Cursor and others) can answer questions about an
export in plain language: *who cites this channel most*, *which channels rose from one year to the next*, *is this
sentence of my draft what the figures say*. `AGENTS.md` is the guide it reads first, in place of searching the folder.
It is written from the files the export holds, and says:

- **where each answer is**: the file, and the keys or columns to read, with a few lines of Python to start from;
- **how to read the figures**: which way a tie points, that `in_deg` is a weight and not a count, that an empty value is
  not a zero, that a community's number means nothing in the next period, that an unfinished last period is not a decline;
- **what to say beside a figure**: how stable a community or a role is, what random networks give, which dependences
  passed their test;
- **what the export cannot answer**: it holds no post text, and nothing the run did not compute;
- **what each measure means**, under the name it has in `data/channels.json`.

**To use it**, open the export's folder in the assistant and ask. Most assistants look for a file of that name. Claude
Code leaves it aside when a folder above has a `CLAUDE.md`, as Pulpit's own folder has: the one-line `CLAUDE.md` beside
it brings it in.

**Before you do, decide whether the data may leave your computer.** What an assistant reads is sent to the company that
runs it, unless the model runs on your own machine. An export names channels, and `scope.csv` holds your own notes. The
guide tells the assistant when the export is private (made without `--seo`), and not to publish it; that is a request,
not a lock. Check what your project's ethics or data protection terms allow.

**Check what it tells you.** An assistant can misread a figure, with the guide as without it: ask for the file and the
figure behind an answer, and look at them before you quote it.

The guide holds no channel name, no post and no scope note: an assistant takes the file for instructions, and a name
somebody chose on Telegram must not become one.

An export made before the guide existed can be given one. Nothing else in it changes:

```sh
python manage.py shell -c "from network import ai_guide; ai_guide.write('exports/NAME')"
```

## methods.html — the methods record as a page

`PARAMETERS.md` (above) rendered as a page of the export, in its navigation and linked from the landing page's study
header: the run options, the fixed parameters and the software versions, the plain-text file one click away.

## summary.json / meta.json — machine-readable metadata

`summary.json` records the name, creation timestamp, Pulpit version, `project_author` and `project_description` (the project's author and description when the analysis ran, `null` when empty), `selection_criteria` (the project's channel selection criteria when the analysis ran, `null` when it states none: the landing page shows them from here, so editing the project later never changes an export), `scope_review` (`{"in_target": n, "in_graph": k}`: the in-target channels flagged *needs review* when the analysis ran, within the run's `--filter-labels` selection when there is one, k of them graph nodes; the Analysis page notes an export with any), node and edge counts, `first_message` / `last_message` (the first and last local day of the analysed messages: the period the landing page states when no `--startdate` / `--enddate` bounds the run), `near_copies` / `image_copies` (the number of copy → origin links the graph was built with, `null` when that option was off), `calibration` (the [saved calibration](calibration.md#saved-calibrations) the run read its fixed values from: `{"name", "description", "values", "timeline_step", "timeline_window", "saved_for_this_timeline"}` — the last is `false` when the run went on with a calibration saved for another timeline —, `null` for Pulpit's own values), and every CLI option used to generate this export. Useful for reproducing an export or documenting methodology. It also records `community_resolutions`: the CPM resolution γ each `LEIDEN_CPM` partition of the full-range graph was computed with (its explicit value, or the network density for a bare token), and for each `LEIDEN_TEMPORAL` partition a `{"<year>": γ}` object over its year slices — `{}` when neither strategy ran. On a timeline export each period's entry in `data/timeline.json` carries the same `community_resolutions` object for that period's partitions (present only when a CPM-family strategy ran). See [Leiden CPM](community-detection.md#leiden-cpm). `community_fits` records, per partition key, how each stochastic strategy was fitted: `objective`, `runs` (seeded fits), `best` and `worst` objective value, `stability` (mean Adjusted Rand Index of the other fits to the reported partition), `identical_share` (share of fits that found exactly it), `compared` (channels the fits are compared on: those with a tie), `settled` (how many of them at least `settled_at` of the other fits put in the community reported for them), and `split_half` / `split_half_settled` (Adjusted Rand Index between the best of the even-numbered fits and the best of the odd-numbered ones, over the compared and over the settled channels); a `LEIDEN_TEMPORAL` entry counts channel-period pairs, with `stability` / `settled` / the split-half taken across the periods (the communities' identities from one period to the next included) and `stability_within` / `settled_within` taken with each period's communities matched on their own, and adds `interslice_weight`, the absolute identity-link weight its relative ω resolved to, `starts`, how many of the fits each of its three starting partitions gave (`singletons`, `periods`, `channels`), and `reported_start`, the one behind the reported fit. Each period entry of `data/timeline.json` carries its own `community_fits`. See [Best of many fits](community-detection.md#best-of-many-fits-and-how-stable-the-answer-is). `module_roles` records, per `MODULEROLE` instance (its token with the basis resolved), the full-range count of each role and of the firm ones: `channels`, `firm`, `fits` (the basis's other fits the roles were read under, 0 for a label group), `firm_at`, `roles` (`{role: {channels, firm}}`) and, under a label-group basis, `inside_share` (`{tested, above, below, alpha}`: the channels whose inside share is above or below what the composition gives). `{}` when the measure was not computed. See [Within-module role](network-measures.md#within-module-role).

`meta.json` records export date, project title, edge direction description, edge weight strategy, date range, total node/edge counts, and configuration flags.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
