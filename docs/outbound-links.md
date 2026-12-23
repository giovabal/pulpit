# Outbound links

*Where do the channels send their readers?*

A movement that lives on Telegram still depends on the open web: donation pages, merchandise shops, video hosting, mirrors on mainstream platforms, its own sites. `--links` (Outputs → *Outbound links*) reads the web links of the observed channels' messages and reports who links where, by category.

---

## What counts as a link

A message can link out in four places, all read:

- URLs written in its text (`http(s)://…` and `www.…`);
- **hidden links** — link text whose URL is not in the text — and auto-linked bare domains (`example.com` written without a scheme), captured by the crawler from Telegram's message entities (`Message.link_urls`);
- its inline **URL buttons** (also in `link_urls`);
- its **link preview** (`Message.webpage_url`).

Messages crawled before `link_urls` existed have only their text and preview until **Refresh message stats** (`--refresh-messages-stats`) backfills the field. It does so only while Telegram still serves the text stored at first crawl, so a ban stub never writes links.

Every URL is reduced to its **site**:

- host lower-cased, port dropped, an internationalised name written as punycode, a leading `www.`, `m.`, `mobile.` or `amp.` stripped; a dash or dot written against the address is dropped (Telegram makes a link of `-example.org` as written), and an address with a label no host name can have, such as one ending in a hyphen, is not a site;
- the **registered domain**: the *public suffix*, under which names are registered (`com`, `co.uk`, `gov.br`), and one label more. `news.example.co.uk` is `example.co.uk`, and two ministries under `gov.br` are two sites. The suffixes are those of the [Public Suffix List](https://publicsuffix.org/), the list browsers use for the same question: Pulpit reads the section of the registries (*ICANN*) from a copy it ships, `network/public_suffix_list.dat`, and each export's `PARAMETERS.md` gives its version. A newer list is taken by replacing the file; a site then changes only where a suffix was added or dropped. The list's other section, of suffixes that companies declare under their own domains, is left to the platforms of the next point, with one registry of second-level names (`com.ru`) read from it. An IP address is a site whole;
- except on **hosting platforms** — `*.substack.com`, `*.blogspot.com`, `*.wordpress.com`, `*.myshopify.com`, `*.bigcartel.com`, `*.carrd.co`, `*.github.io`, … — where each subdomain is somebody's own outlet and stays a site of its own, and a few **service hosts** (`docs.google.com`, `drive.google.com`, …) whose subdomain names a different service;
- Telegram's own hosts (`t.me`, `telegram.me`, `telegra.ph`, …) are left out: a t.me link is a citation, already in the graph.

Two addresses of one service stay two sites (`youtu.be` and `youtube.com`, `x.com` and `twitter.com`): only a category they share joins them. A site counts **once per message**, however often the message repeats it. Shortened links (`bit.ly`, `t.co`, …) are not resolved, which would take a network request per link; shorteners are a category of their own.

## Categories — Manage → Domains

The analyst files sites under **domain categories** in *Manage → Domains*. A starter list ships with Pulpit:

- Mainstream social, Video, Alternative platform, Messaging;
- Crowdfunding / donations, Shop / merch;
- Blog / newsletter, Archive, File hosting, Shortener.

Everything else starts *uncategorised*. A movement's own shop or a party's site is the analyst's call. Categories can be renamed, recoloured, added or deleted. Three **roles** drive the share measures: *Monetisation* (by default crowdfunding and shops), *Mainstream platform* (mainstream social and video) and *Alternative platform*.

The site list there is the **domain index**: every site the in-target channels link to inside their in-target periods, with the messages and channels linking to it and the first and last link. Rebuild it with `python manage.py index_domains`, the crawl option **Index → Index link domains** (`crawl_channels --index-domains`), or *Rebuild index* on the page. A new outlet on a hosting platform starts in its platform's category (a new `name.substack.com` goes under Blog / newsletter). So does a site under a suffix that used to be one name: until 0.32 every site under `gov.pl` was the site `gov.pl`, and a category given to that name passes to `mf.gov.pl` and the others when they are first listed, and counts for them in an export made before the index is rebuilt. Each can then be filed on its own. A site no message links to any more keeps its category and note.

## What the layer reports

Over the observed channels of the export's graph (dead leaves excluded), inside their in-target periods and the date window, and per timeline period. With `--environment-depth` the environment channels are observed channels too: they enter every figure below, their messages counted inside the environment's date window, where the [Audience](audience.md) and [Activity](activity.md) sections of the same export leave them out.

**Per channel** — node measures, in the channel table's *Links* group, the map's size-by menu, CSV, XLSX and GEXF/GraphML:

| Column | Definition |
| :-- | :-- |
| Linking posts share | messages carrying at least one outbound link / messages |
| Distinct sites | sites linked to |
| Platform diversity | Hill number of order 2 over the categories of the channel's *categorised* links: 1/Σp², the effective number of equally used categories (Hill 1973; Jost 2006); empty when none is categorised |
| Monetisation / Mainstream / Alternative link share | links to sites whose category has that role / all the channel's links |

The three shares count uncategorised links in the denominator, so they are **lower bounds** while sites stay uncategorised. The *Categorised* column of `links.html` says how much of each channel's linking is covered.

**Per site** — messages, channels, first and last link, and the labels linking to it most.

**Label × category matrix** — for every partition label group (e.g. Nation): the link events of each label's channels by category, as counts or as row shares. *Who relies on which infrastructure.* A channel counts under the one label the graph gives it for the analysis window, the one it held longest there, and not under the label of each post's date as on the [Audience](audience.md) and [Activity](activity.md) pages: a channel that changed label has all its links under one.

**Co-linking pairs** — two channels linking to more of the same sites than their activity and the sites' popularity explain. The channel × site links are compared with the **bipartite configuration model** (BiCM; Saracco et al. 2015, 2017): the maximum-entropy ensemble of random channel × site graphs in which every channel links, on average, to as many sites as it does and every site is linked by as many channels as it is. Under it, a pair's number of shared sites is a sum of independent site-by-site coin flips (probability p₁ₛ · p₂ₛ for site *s*), so its p-value is the exact Poisson-binomial tail (on very large networks, the Poisson approximation with the same mean; `colinking.p_method` records which). The p-values are Benjamini–Hochberg-corrected over **every** pair of linking channels, and q < 0.05 is validated. Pairs sharing at least 2 sites are listed, most significant first, with the expected number of shared sites and the shared sites themselves (rarest first), up to 2,000 pairs and 8 sites a pair; the number of validated pairs given above the list is taken over every pair, so it can pass the validated pairs listed. The test is not timed: the two channels linked to the same sites at some point of the window, where the coordinated link sharing of Giglietto et al. (2020) asks for the same link within seconds or minutes ([Coordination analysis](coordination-analysis.md) is the timed layer, for forwards).

*How conservative it is.* The model keeps each channel's number of sites and each site's number of linking channels on average only: in its random graphs a channel of 15 sites has 11 of them or 19, and a site linked by one channel can be shared by two. Both widen what chance can give. Against the null that keeps the two numbers exactly in every random graph — the fixed degree sequence model (Zweig & Kaufmann 2011) — the model expected 1.5% more shared sites at the median on a real corpus (293 linking channels, 1,243 sites, 700 of them linked by a single channel) and 7% more for the pairs expecting the most, and its p-values were about ten times larger where pairs are validated: 73 pairs validated where the exact null validated 301, the 73 among them. A validated pair therefore stands under the exact null too; a pair that is not validated has not been shown to be chance, and the list is the firmest part of the co-linking, not all of it (Neal, Domagalski & Sagan 2021 compare the two families and find the fast model a conservative but close approximation of the exact one). The model is the test of every export because its p-values are exact however small, cost nothing and are the same at every run. A validated pair across labels points to infrastructure shared beyond what activity explains — a common shop, a common donation page, the same local news sites.

**The fixed-degree test** (`--colinking-fixed-degrees`, Linked parameters → *Co-linking fixed-degree test*; off by default) adds that exact null beside the model, for when the pairs the model leaves out matter. The fixed degree sequence model has no formula. Pulpit draws random channel × site graphs with every channel's and every site's number of links as in the data, by curveball trades (Strona et al. 2014: two channels keep the sites both link to and deal the others between them at random), and a pair's p is the share of the graphs in which it shares at least as many sites as in the data, the data counted as one graph (Phipson & Smyth 2010). Each listed pair then carries a second expected number of shared sites, a second p, q and verdict: four more columns in the workbook and the CSV, a second q and two more filters on the page. Nothing of the first test changes: a pair reads as validated by both, by the fixed-degree test alone, or by neither. Three things set it apart from the first:

- **It takes time.** On the corpus above its 200,000 graphs took twelve minutes of processor, a little over a minute on 12 worker processes, and a timeline pays again for every period.
- **Its p-values are counts.** None is under one over the number of graphs. Pulpit draws enough of them for a single pair to be validated alone (the pairs of linking channels ÷ 0.05), up to 200,000. From about 140 linking channels the cap applies: pairs are then validated only if several of them are reached in no graph at all (five on the corpus above, where 99 of the 301 were). The page says how many are needed, and `colinking.fixed` in `links.json` records it.
- **Its list has a soft edge.** The last pairs validated rest on a few dozen graphs out of 200,000, so a handful of them change with the draw: 301 pairs on the seed Pulpit uses, 296 on 48,000 graphs, and 294 on as many with four times the trades between two graphs. The seed is fixed and each chain of graphs seeds itself, so one export gives the same list again on any number of workers.

Turn it on when the number of co-linking pairs, or the absence of a pair from the list, is something you will report; leave it off to read the strongest overlaps.

*Why not a simpler null?* The hypergeometric test, taken plainly, draws each channel's sites uniformly from the sites in scope. (The statistically validated networks of Tumminello et al. 2011 rest on that test, applied after the elements of one side are divided by their degree, for the very reason that follows.) On link data the plain test is badly wrong: a handful of sites — a video platform, a mainstream network, a donation service, a movement shop — are linked by most channels, so any two active channels share them, and the uniform null validates them for it. On the corpus above it validated 16,733 of the 42,778 pairs; the configuration model, which knows those sites are popular, validated 73.

## Reading it

- **A link is a pointer the channel published**, not a visit, a payment or an affiliation. A channel linking to a mainstream news site may be quoting it to mock it.
- **Few validated pairs is a finding, not a failure.** When channels' overlaps are explained by how much each links and how popular the sites are, the test says so. Sort by p to see the strongest overlaps even when the correction over thousands of pairs leaves few below q < 0.05, and read the shared sites listed with each pair. The test of every export is the stricter of two: the fixed-degree test lists the pairs it is too strict for.
- **Categories are the analyst's.** Every share depends on the filing. The export records the categories as they stood when it ran (`data/links.json` carries their names, colours and roles).
- **Coverage.** Messages crawled before hidden links were captured carry their text URLs and preview only, until a stats refresh backfills them.

## Outputs

- `data/links.json` (and `data_<period>/links.json` on a timeline export): summary, categories, per-channel rows with every site linked, sites, matrices, co-linking pairs. With the fixed-degree test, `colinking.fixed` (its graphs, its validated pairs, those validated by both tests, the smallest p it can give and the pairs needed at that p) and `expected_fixed`, `p_fixed`, `q_fixed`, `validated_fixed` on each pair.
- `links.html` (with `--html`): the category bar and table, the label × category matrix, the channel, site and pair tables, with a period navigator.
- `links.xlsx` (with `--xlsx`): `Channels`, `Sites` (with a `Period` column on a timeline export), `Categories`, `Co-linking`, `Channel sites`, one `Matrix <group>` sheet per label group.
- `links_channel_sites.csv` (long format: channel, site, category, messages) and `links_colinking.csv` (with `--csv`). The fixed-degree test adds four columns at the end of the pairs, in the sheet and in the CSV.

The fixed rules — the site rule, the version of the public suffix list, the platform, service and Telegram hosts, the co-linking null, its convergence and exact-tail budget, the validation level and listing floor, the fixed-degree test's trades, chains, seed and cap, the diversity index — are listed in each export's `PARAMETERS.md`.

## References

- Benjamini, Y. & Hochberg, Y. (1995) "Controlling the false discovery rate: a practical and powerful approach to multiple testing." *Journal of the Royal Statistical Society B* 57(1):289–300. [doi:10.1111/j.2517-6161.1995.tb02031.x](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x)
- Giglietto, F., Righetti, N., Rossi, L. & Marino, G. (2020) "It takes a village to manipulate the media: coordinated link sharing behavior during 2018 and 2019 Italian elections." *Information, Communication & Society* 23(6):867–891. [doi:10.1080/1369118X.2020.1739732](https://doi.org/10.1080/1369118X.2020.1739732)
- Hill, M.O. (1973) "Diversity and evenness: a unifying notation and its consequences." *Ecology* 54(2):427–432. [doi:10.2307/1934352](https://doi.org/10.2307/1934352)
- Jost, L. (2006) "Entropy and diversity." *Oikos* 113(2):363–375. [doi:10.1111/j.2006.0030-1299.14714.x](https://doi.org/10.1111/j.2006.0030-1299.14714.x)
- Mozilla Foundation, *Public Suffix List*. [publicsuffix.org](https://publicsuffix.org/) — the suffixes names are registered under and the algorithm that reads a host against them; what a *registered domain* is.
- Neal, Z.P., Domagalski, R. & Sagan, B. (2021) "Comparing alternatives to the fixed degree sequence model for extracting the backbone of bipartite projections." *Scientific Reports* 11:23929. [doi:10.1038/s41598-021-03238-3](https://doi.org/10.1038/s41598-021-03238-3) — the model that keeps both degree sequences on average as a conservative approximation of the one that keeps them exactly.
- Phipson, B. & Smyth, G.K. (2010) "Permutation p-values should never be zero." *Statistical Applications in Genetics and Molecular Biology* 9(1), Article 39. [doi:10.2202/1544-6115.1585](https://doi.org/10.2202/1544-6115.1585) — the p of the fixed-degree test: the data counted among the random graphs.
- Saracco, F., Di Clemente, R., Gabrielli, A. & Squartini, T. (2015) "Randomizing bipartite networks: the case of the World Trade Web." *Scientific Reports* 5:10595. [doi:10.1038/srep10595](https://doi.org/10.1038/srep10595)
- Saracco, F., Straka, M.J., Di Clemente, R., Gabrielli, A., Caldarelli, G. & Squartini, T. (2017) "Inferring monopartite projections of bipartite networks: an entropy-based approach." *New Journal of Physics* 19(5):053022. [doi:10.1088/1367-2630/aa6b38](https://doi.org/10.1088/1367-2630/aa6b38)
- Strona, G., Nappo, D., Boccacci, F., Fattorini, S. & San-Miguel-Ayanz, J. (2014) "A fast and unbiased procedure to randomize ecological binary matrices with fixed row and column totals." *Nature Communications* 5:4114. [doi:10.1038/ncomms5114](https://doi.org/10.1038/ncomms5114) — the curveball trades, by which the fixed-degree test draws its random graphs.
- Tumminello, M., Miccichè, S., Lillo, F., Piilo, J. & Mantegna, R.N. (2011) "Statistically validated networks in bipartite complex systems." *PLoS ONE* 6(3):e17994. [doi:10.1371/journal.pone.0017994](https://doi.org/10.1371/journal.pone.0017994) — the hypergeometric test of a number of shared neighbours, there applied within classes of equal degree; its plain form is the uniform-draw null not used here.
- Zweig, K.A. & Kaufmann, M. (2011) "A systematic approach to the one-mode projection of bipartite graphs." *Social Network Analysis and Mining* 1(3):187–218. [doi:10.1007/s13278-011-0021-0](https://doi.org/10.1007/s13278-011-0021-0) — the fixed degree sequence model: both sides' degrees kept exactly.

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
