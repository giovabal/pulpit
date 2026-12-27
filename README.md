# Pulpit

### **P**olitical **U**ndercurrents: **L**inkage, **P**ropagation, **I**nfluence on **T**elegram

**Map influence, information flow, and community structure in Telegram networks.**

Telegram channels constantly reference each other — forwarding messages, linking to one another, amplifying certain voices and ignoring others. These cross-references are not random: they reveal alliances, ideological clusters, and influence structures that are otherwise invisible. Which channels set the agenda? Who redistributes their content? Where do otherwise separate ecosystems overlap? Who is the only bridge connecting two communities that never directly interact?


<figure>

![Example graph — ~700 channels, ~10,000 edges, Leiden directed community detection, PageRank nodes size, vapoRwave palette](webapp_engine/static/2d_graph_example.jpg)

<figcaption><em>~700 channels, ~10,000 edges. Leiden directed community detection, PageRank node size, vapoRwave palette.</em></figcaption>
</figure>
<br>

Pulpit collects messages from a set of Telegram channels you define, traces every forward and every mention (`t.me/` link or @handle) between them, and turns the result into an interactive network map you can explore in a browser — zooming in on individual channels, filtering by detected community, comparing the reach of different actors, stepping through how the network evolved year by year.

The analytical layer is built on established methods from network science: [PageRank](docs/network-measures.md#pagerank), [Burt's structural holes](docs/network-measures.md#burts-constraint), [Leiden community detection](docs/community-detection.md#leiden), [k-core decomposition](docs/community-detection.md#k-core), and more — applied to the specific dynamics of Telegram forwarding networks. See the [changelog](CHANGELOG.md) for recent additions.

---

## Who uses it and for what

- **Investigative journalists** mapping political influence networks, tracing disinformation ecosystems, or documenting coordinated information campaigns across Telegram
- **Academic researchers** in political communication, network science, computational social science, and disinformation studies
- **Activists and NGOs** monitoring specific Telegram ecosystems — far-right networks, health misinformation communities, foreign-influence operations
- **Students** in digital methods, computational journalism, or media studies courses

---

## Questions you can answer

Pulpit answers both structural and dynamical questions about a Telegram information ecosystem.

**About individual channels:**

- Which channels are the hidden agenda-setters — forwarded by all the key players, regardless of subscriber count? *([PageRank](docs/network-measures.md#pagerank))*
- Which channels are pure distributors — aggregating and reposting from many sources without producing original content? *([HITS Hub](docs/network-measures.md#hits-hub-score), [Content Originality](docs/network-measures.md#content-originality))*
- Which channels bridge ideologically separate communities — the only link between two groups that otherwise share no direct contact? *([Burt's Constraint](docs/network-measures.md#burts-constraint))*
- Whose content spreads farthest per post published, despite a modest following? *([Amplification Factor](docs/network-measures.md#amplification-factor))*
- Which channels repeatedly forward the same content within minutes of each other — moving in step rather than merely citing one another? *([Coordination Analysis](docs/coordination-analysis.md))*
- Who re-posts whose pictures without forwarding them, and which channels photograph their own activity? *([Image copies](docs/image-copies.md))*
- Who depends on whom: which channels are taken up by the others, and which mostly take? *([Dominance](docs/dominance.md))*
- Which channels around your network behave like its members, and are not in it yet? *([The environment](docs/environment.md), [Boundary](docs/boundary.md))*
- Where do the channels send their readers — donation pages, shops, mainstream or alternative platforms — and who shares that infrastructure? *([Outbound links](docs/outbound-links.md))*
- How much do the channels post, and how much are they seen and reacted to, month by month and label by label? *([Activity over time](docs/activity.md))*
- Who comments on these channels — a crowd or a few regulars — and which channels share their commenters? *([Audience](docs/audience.md))*

**About communities:**

- How does the network cluster when the citation data decides the boundaries — not your own labels? *([Leiden](docs/community-detection.md#leiden), [Leiden (directed)](docs/community-detection.md#leiden-directed), [Leiden CPM](docs/community-detection.md#leiden-cpm), and more)*
- Which channels form the tight, mutually-reinforcing nucleus of the network? *([K-core](docs/community-detection.md#k-core))*
- Which community detection algorithms agree on a grouping, and which disagree? *([Consensus matrix](docs/community-detection.md#consensus-matrix))*
- Why does one channel cite another: the same organisation, the same country, a citation returned? *([Dyadic models](docs/dyadic-models.md))*
- How cohesive or competitive are the communities? How much do they interact? *([E-I Index, Modularity](docs/whole-network-statistics.md))*

**About change over time:**

- How did the network evolve year by year? Which channels rose, fell, or switched communities? *([Timeline export](docs/workflow.md#timeline-see-how-the-network-changed-over-time))*
- How does the network today compare to a snapshot from six months ago? *([Network comparison](docs/workflow.md#compare-two-networks))*
- Did the network change when something happened: a ban, an arrest, an election? *([Event impact](docs/event-impact.md))*
- After a key channel went silent — removed, banned, or simply abandoned — who filled its structural role? *([Vacancy Analysis](docs/vacancy-analysis.md))*
- How resilient is this ecosystem if a moderation wave starts pulling channels offline — and which kinds of removals would damage it most? *([Robustness Analysis](docs/robustness-analysis.md))*
- Which messages punched above their channel's own baseline, and which ones escaped their origin community to spread across the network? *([Interesting messages](docs/interesting-messages.md))*

---

## How it works

A Pulpit project runs in four steps, all of them from the browser:

<figure>

![The Operations page with its four cards: Search Channels, Crawl Channels, Structural Analysis, Compare Analysis](webapp_engine/static/pipeline.jpg)

<figcaption><em>The Operations page: the cards a project is run from.</em></figcaption>
</figure>
<br>

1. **Find channels** — type a few keywords and Pulpit searches Telegram for the channels that match, or give it the channels you already know. *(Operations: Search Channels)*
2. **Organize** — sort the channels with labels of your own (an organisation, a political area, a country, or any axis that fits your research) and mark the ones your study is about. Labels can change over time, and only the channels you mark *in target* go on to the next steps. *(Manage: Labels and Channels)*
3. **Collect messages** — Pulpit downloads what those channels posted and records every forward and every mention (`t.me/` link or @handle) of another channel. *(Operations: Crawl Channels)*
4. **Generate the map** — Pulpit builds the network, finds its communities, scores each channel, and writes the map and the tables. *(Operations: Structural Analysis)*

With two maps you can then **compare** them: the same network at two dates, the same milieu in two countries, or two different networks. *(Operations: Compare Analysis)*

The core data model is a **directed, weighted citation graph**: a directed edge from channel A to channel B means A regularly amplifies B's content. Edge weight reflects how much of A's output references B relative to A's overall citing activity.

---

## What you get

Each analysis writes an *export*: a small web site that you open in your browser, hand to a colleague as a folder, or put online. Several exports can sit side by side.

- **An interactive map** of the network, in 2D and 3D: search, zoom, filter by community, click a channel for its figures and its neighbours, and change layout, colours and sizes without running anything again.
- **Tables you can sort**, as web pages and as Excel files: every channel with its scores, every community, the network as a whole.
- **The analyses you switch on** for the questions above: who replaced a channel that closed, how the network stands the loss of channels, who depends on whom, which channels move in step, where they send their readers, how it all changed year by year.
- **Files for other tools**: CSV, GEXF and GraphML, for Gephi, Cytoscape, R or Python.
- **A methods record**: every option the run used and every value fixed in Pulpit's code, ready for a methods section.

[Export formats](docs/export-formats.md) describes every file. Looking at an export needs no Pulpit, only a browser and an internet connection ([why a connection](docs/technology-stack.md#what-needs-an-internet-connection)).

---

## Try it

You need a computer with Python (3.12, 3.13 or 3.14) and a Telegram account. **No programming is needed.** If you have never opened a terminal, [Getting started](docs/getting-started.md) explains every step below, one click at a time.

1. **Download the latest stable release:** open the **[releases page](https://github.com/giovabal/pulpit/releases/latest)**, download **Source code (zip)** under *Assets*, and unzip it. You'll get a folder such as `pulpit-0.33`.
2. **Open a terminal in that folder** and run the setup for your platform:

**macOS / Linux**
```sh
sh setup.sh
# Edit configuration/.env: set TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_PHONE_NUMBER
python manage.py runserver
```

**Windows**
```cmd
setup.bat
rem Edit configuration/.env: set TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_PHONE_NUMBER
python manage.py runserver
```

Open [http://localhost:8000](http://localhost:8000). From here everything runs from the browser: **[Your first map](docs/first-map.md)** takes a small project from a few keywords to a map you can click through.

> **Prefer Git?** Run `git clone https://github.com/giovabal/pulpit`, then `cd pulpit`, then setup as above — this gives you the latest *development* code instead of the stable release. The [Getting started](docs/getting-started.md#alternative-install-with-git) guide covers this path.

---

## Documentation

**Start here**

| Page | What it is for |
| :--- | :------------- |
| [Getting started](docs/getting-started.md) | Install Pulpit, connect it to your Telegram account, open it in the browser. Written for readers who have never used a terminal. |
| [Your first map](docs/first-map.md) | One small project from a few keywords to a map you can click through, with the options left as they are and a picture of each screen. |
| [Workflow](docs/workflow.md) | The four steps with every option explained, what else an analysis can do, and the command line. |

**Everything else** is in the [documentation index](docs/README.md), grouped by what you want to do: [read your results](docs/README.md#read-your-results), [go deeper](docs/README.md#go-deeper) with the analyses you switch on, [run and maintain](docs/README.md#run-and-maintain) an installation. The [changelog](CHANGELOG.md) lists what each version brought.

---

## Technical foundation

Pulpit is a Python web application built on Django. The libraries, databases and browser components behind it, and what each needs, are listed in [Technology stack](docs/technology-stack.md).

**Crawling.** The official Telegram API downloads messages from the channels you select. For each message, Pulpit records forwards (which channel's content was reposted) and mentions of other channels (`t.me/` links and @handles). The result is a directed, weighted graph. Edge weight is computed as the number of forwards and references from A to B divided by the number of A's messages that contain any outward reference — not A's total message count — so channels that mostly publish original content and channels that are mostly aggregators are treated symmetrically.

**Analysis.** Node-level measures rank channels by influence, reach, or structural importance; the battery is deliberately matched to what Telegram's forward-attribution data can support, and the measures left out are documented with the same care as the ones included ([why](docs/network-measures.md#measures-deliberately-not-computed)). Community detection algorithms identify clusters. Whole-network statistics — density, reciprocity, algebraic connectivity (Fiedler 1973), E-I index (Krackhardt & Stern 1988), global efficiency (Latora & Marchiori 2001), and more — characterise the ecosystem as a system. Cross-strategy partition-comparison matrices (ARI, AMI, NMI, VI) quantify how much any two community partitions agree, independently of community labels.

**Layout and visualisation.** Nodes are placed using ForceAtlas2 seeded from a Kamada-Kawai initial layout, improving reproducibility across re-exports. Alternative spatial layouts (Spectral, Spring, Circular, Community shells, t-SNE, UMAP, and Hyperbolic) are pre-computed at export time and selectable at viewing time with smooth animated transitions. The structural 2D map is an interactive web page; the optional structural 3D map adds full mouse rotation, zoom, and pan.

**Storage and access control.** Data is stored in a single SQLite file by default, with no database server to run; server databases are supported for multi-user deployments. The browser interface supports three access modes: fully open (personal use on your own machine), semi-protected (public channel browser, restricted operations panel), and fully protected (login required for all pages).

**CLI access.** Every operation is also available as a management command for scripting, scheduling, and automation. See the [Workflow](docs/workflow.md#advanced-running-from-the-command-line) documentation for the full command reference.

**Accessibility.** Even though Pulpit is a data-intensive interface, we care about accessibility, and most of the interface tries to be friendly in this regard: keyboard-reachable controls, visible focus indicators, screen-reader announcements for asynchronous updates, hidden data-table companions for charts, labelled landmarks, and a skip-to-content link on every page.

---

## Limits

Pulpit shows what is in the data you collected, as far as Telegram records it. Before you read a map, know where that stops.

- **It is built for networks of a few thousand channels and a few tens of thousands of ties**: a movement, a milieu, a country's scene, not a whole platform. Several analyses compare every pair of channels, the maps draw every tie in your browser, and everything runs on one computer. The figures quoted across the documentation were measured on networks of a few hundred to a few thousand channels; larger ones are outside what Pulpit was designed for.
- **The results are only as good as the data.** Pulpit analyses what was collected. A channel that belongs to your subject and is not in the project yet, or a channel whose messages are only partly downloaded, shows up as missing ties, and a missing tie moves the scores of everything around it. A map made too early describes your collection, not the network.
- **Completeness and closure take time.** Collecting is slow on purpose, to stay within Telegram's limits: hours for dozens of channels with years of daily posts ([where the time goes](docs/workflow.md#where-a-crawls-time-goes)). And a project goes round more than once: collect, look at whom your channels cite, decide who belongs, label, collect again; [The environment](docs/environment.md) and the [Boundary](docs/boundary.md) page are made for this. The network is ready to be read when another round no longer changes it. For anything beyond a small trial, count that work in days or weeks, not in an afternoon.
- **Every score depends on where you drew the boundary.** Which channels are in the study is your decision, and Pulpit ranks them among themselves: important *in this milieu, in these dates*, never important on Telegram ([why, and how to check it](docs/network-measures.md#every-score-is-boundary-relative)).
- **A tie is a citation, not a route.** Telegram credits every forward to its original author, so Pulpit sees who cites whom and never through whom a post travelled ([what the measures cover](docs/network-measures.md#what-this-catalogue-covers)). It sees only what Telegram still showed when you collected: a post deleted or a channel closed before that is not there. A text or a picture copied without forwarding is invisible unless you switch on [near-copies](docs/configuration.md#near-copies-as-edges) or [image copies](docs/image-copies.md).
- **The figures are evidence, not verdicts.** A community, a role, a coordination tie or a p-value tells you where to look. Why two channels behave alike is settled by reading them, and each analysis page says what its tests assume and where they fail.

---

## Disclaimer

Pulpit is intended for academic research, investigative journalism, and analytical work on publicly accessible Telegram channels. It was written with the aim of complying with applicable laws and with [Telegram's Terms of Service](https://telegram.org/tos) as they stood at the time of development.

Laws governing data collection, storage, and analysis of public communications vary across jurisdictions and change over time. Telegram's Terms of Service are likewise subject to revision. It is your responsibility to verify that your use of this software complies with the laws of your country and with Telegram's current Terms of Service before running it. The authors accept no liability for uses that fall outside lawful research and analysis.

<img src="webapp_engine/static/pulpit_logo.svg" alt="" width="80">
