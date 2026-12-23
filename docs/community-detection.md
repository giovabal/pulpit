# Community detection

Community detection finds groups of channels that interact more with each other than with the rest of the network. Each algorithm uses a different notion of "interact" — citing each other, sharing sources, forming closed loops — and reveals a different facet of the same data.

Imagine you have a map of 400 channels. Community detection automatically draws the borders between neighbourhoods, without you having to decide in advance where the lines should fall.

Multiple strategies can be computed simultaneously and switched between in the graph viewer and table outputs.

<figure>
<img src="../webapp_engine/static/screenshot_00.jpg" alt="Structural 2D map coloured by communities">
<figcaption><em>Structural 2D map coloured by Leiden directed communities, print layout. Each colour cluster is one detected community.</em></figcaption>
</figure>
<br>

---

## Quick reference

| Strategy | CLI key | Type | Preserves direction? |
| :------- | :------ | :--- | :------------------- |
| Label groups | `LABELGROUP<id>` | Domain knowledge | — |
| Leiden | `LEIDEN` | Modularity | No |
| Leiden (directed) | `LEIDEN_DIRECTED` | Modularity | Yes |
| Leiden CPM | `LEIDEN_CPM` (γ = network density) or `LEIDEN_CPM(resolution=γ)` | Constant Potts Model | No |
| Leiden temporal | `LEIDEN_TEMPORAL(interslice=ω)` (γ = each year's density) or `LEIDEN_TEMPORAL(resolution=γ, interslice=ω)` | Multislice CPM over the timeline's periods | No |
| Louvain | `LOUVAIN` | Modularity (classic baseline) | No |
| K-core | `KCORE` | Structural hierarchy | No |
| Stochastic block model | `SBM(mode=…, weights=…, refine=…)` | Generative block model | Yes |
| Assortative SBM | `SBM_ASSORTATIVE(refine=…)` | Generative planted partition | No |
| Consensus | `CONSENSUS(threshold=τ)` | Cross-method agreement | Inherited from inputs |

All algorithmic strategies can optionally run on the **disparity-filter backbone** of the citation graph instead of the full graph — see [Detection on a noise-filtered backbone](#detection-on-a-noise-filtered-backbone).

---

## Best of many fits, and how stable the answer is

*Every algorithmic strategy but K-core is a stochastic optimiser: run it with another random seed and it can return a different, equally plausible partition. Pulpit runs each one many times, reports the best fit, and records how much the fits disagree.*

Community detection searches an enormous space of partitions, and for real networks that space is **degenerate**: many very different partitions score almost the same (Good, de Montjoye & Clauset 2010). A single run therefore reports one of them more or less at random. On a real corpus of 384 channels with a tie, single runs of directed Leiden with different seeds agreed with each other at a median Adjusted Rand Index of 0.85, two of them at 0.43 only, and found anywhere from 9 to 13 communities; single fits of the assortative SBM stopped at 5 to 43 groups where the best fit found 6 (`validation/partitions_on_corpus.py`, which prints the figures of this section). Every export now guards against this:

| Strategies | Fits per partition | Reported fit |
| :--------- | :----------------- | :----------- |
| `LEIDEN`, `LEIDEN_DIRECTED`, `LEIDEN_CPM`, the `CONSENSUS` clustering | 100 seeded Leiden runs, each iterated until it stops improving | highest quality (modularity, directed modularity, CPM quality) |
| `LEIDEN_TEMPORAL` | 100 seeded fits, each the best of [three starting partitions](#leiden-temporal), re-linked across the periods | highest joint CPM quality over the periods |
| `LOUVAIN` | 50 seeded runs | highest modularity |
| `SBM`, `SBM_ASSORTATIVE` | 30 fits, each with a seed of its own, each a multilevel minimisation refined by zero-temperature merge-split sweeps | lowest description length — the most probable partition |

K-core alone is a single computation, with no fits and no stability. The numbers of fits are Pulpit's own; a [saved calibration](calibration.md#saved-calibrations) can set others, the Leiden one also for `LEIDEN_TEMPORAL` and the consensus clustering. Of fits that tie, the one with the earliest seed is reported, and communities are numbered by size, the largest first.

The seeds are fixed, so an export is still reproducible run for run, and since every fit has its own seed, on any number of worker processes. (Until version 0.30 the 30 block-model fits drew on one continuing random stream: an export of an earlier version reports the best of other fits, as good a choice but not the same one.) Next to every partition, `summary.json` → `community_fits` (per year: each `data/timeline.json` entry), `PARAMETERS.md` and the run log record the fit summary: the number of fits, the best and worst objective value (not in the run log), the **stability** — the mean Adjusted Rand Index of the other fits to the reported partition (1 = every fit found it) —, how many channels the fits settle and the split-half check, both [described below](#where-the-partition-is-settled). The fits are compared on the channels that have a tie: one without any is placed by no tie, so where it lands says nothing about the fit. ([`LEIDEN_TEMPORAL`](#leiden-temporal) is the exception: its fits are compared on every channel of every period, one without a tie in a period included, its copies in the neighbouring periods placing it.) With `refine=MCMC` the reported partition is the posterior one, which need not equal any single fit; the stability is then every fit's agreement with it, and the summary says so (`reported: posterior max-marginal`).

### Where the partition is settled

*The best fit is one of several nearly as good. They agree on most channels and differ on a few, and the fits already run say which.*

More seeds do not make the best fit unique. On that corpus the best of 400 Leiden runs was found by a single seed, and one set of 50 seeds in eight held it; the partition most sets stopped at, a third of them, differed from it at an Adjusted Rand Index of 0.94, for a modularity 0.0003 lower. The assortative SBM's two shortest answers, both of six groups, were 0.1 nats apart. What the fits do settle is *where* the partition is firm, and three figures say so.

- **Assignment stability** of a channel: the share of the other fits that put the channel in the community reported for it. Community numbers mean nothing from one fit to the next, so each fit's communities are first matched one-to-one to the reported ones by largest overlap (Peixoto 2021). 1 means every fit agrees. A channel at 0.75 or more counts as **settled**; below that the method does not decide where the channel belongs, and a statement about its community should say so. Channels without a tie have no value (under `LEIDEN_TEMPORAL` they have one, in each period's table). The channel table, `nodes.csv`, GEXF and GraphML carry one *Assignment stability: \<method\>* column per strategy.
- **Stability** of a community: its mean Jaccard similarity with the most similar community of each other fit — the cluster-wise stability of Hennig (2007), taken over seeds instead of bootstrap samples. 1 means every fit found the community whole; a community the fits split, merge or scatter reads lower. The guide given with Hennig's own implementation of the bootstrap figure is a usable one here: 0.75 or more for a stable cluster, between 0.6 and 0.75 a pattern whose members are in doubt, below 0.6 a cluster not to be trusted. (A cluster *dissolves* in a single re-run when its best match there is at 0.5 or less: Hennig 2008.) It is a column of the community table and of `community_table.xlsx`.
- **Split-half**: the detection is repeated on two halves of the fits, the even-numbered and the odd-numbered ones, and the two best fits are compared by Adjusted Rand Index, over all channels and over the settled ones. 1 over all channels means half the fits, with other seeds, report the same partition. Lower, the halves stop at different partitions: too few fits, or several partitions of nearly equal quality, which no number of fits tells apart. The figure over the settled channels says whether that disagreement reaches them; near 1, the two would-be answers differ only where channels are unsettled anyway. Both are in the fit summary and under each method's heading in the community table.
- **Fits within reach** (the block models only): how many of the other fits have a description length within 4.6 nats of the reported one's, and how far those agree with it. A description length is a log-probability, so a difference in nats is a log of odds: 4.6 nats is a partition the model finds 100 times less probable, and a fit that stopped ten nats above the best one says where the search stops, not where the channels belong. The stability over all the fits counts it like the others. In a yearly network of a real corpus (86 channels with a tie), 99 of 120 fits of the nested SBM returned a single block, 8.9 nats above the best partition found, and the stability over all the fits read 0.10: that figure was the search stopping short. Among the 19 fits within reach it was 0.63, and that one was the data: partitions of four blocks and of three, 1.3 nats apart (`validation/block_models_read.py`, which draws the fits of every period). Read the two together. Low over all the fits and high within reach: the search often stops short and the partition is firm. Low in both: several partitions the model cannot tell apart, and the settled channels are the result. No other fit within reach: the reported fit stands alone and more fits could find a shorter description still — raise their number ([Calibration](calibration.md#partitions-are-reproducible)), or sample the posterior with `refine=MCMC`.

On the corpus above, directed Leiden settled 351 of the 384 channels with a tie; one community of 33 channels had stability 1.00, one of 6 channels 0.25. Whether the number of fits is enough on your network, and whether more would help: [Calibration](calibration.md#partitions-are-reproducible), which reads the block models on request. On that corpus the best of 30 fits of the nested SBM was also the best of 120, and three of the others came within reach of it: two sets of 30 fits agreed at 0.96 on the channels the fits settle and at 0.76 over all of them, and in two of its yearly networks at 0.93 and 0.92 on the settled ones, which the check reads as too few fits (`validation/block_models_read.py`).

The same fits are read once more by the [within-module role](network-measures.md#within-module-role): a channel's role is computed again under the partition of each fit, and its *role stability* is the share of the fits that give the role reported for it.

With `refine=MCMC` the stabilities are measured against the posterior partition, and the confidence column stays beside them. The two answer different questions: the sampler starts from the best fit and explores around it, so its confidence does not see a second answer of nearly equal description length; the independent fits do.

`LEIDEN_TEMPORAL` gives its stabilities per period, and its fits are compared twice: within each period, and across the periods with the communities' identities included. A channel's assignment stability is the within-period one; a community's stability covers all the periods it spans. Its full-range column, a summary of the periods, has none. See [Leiden temporal](#leiden-temporal).

**Reading the stability.** High overall stability (≳ 0.9) means the data pin the partition down. Lower values do not make the reported partition wrong — it is still the best fit found — but some of its boundaries are soft, and the per-channel and per-community figures say which. Describe the settled part as the method's result and name the unsettled channels as boundary cases; lean on the groupings that also survive in [Consensus](#consensus) and in the [assortative SBM](#assortative-sbm). Whether a partition beats chance at all is a separate question, answered by the [modularity significance](whole-network-statistics.md#modularity-significance) column of the network table.

**References:**
- Good, B.H., de Montjoye, Y.-A. & Clauset, A. (2010) "Performance of modularity maximization in practical contexts." *Physical Review E* 81, 046106. [doi:10.1103/PhysRevE.81.046106](https://doi.org/10.1103/PhysRevE.81.046106) — the degenerate modularity landscape: exponentially many high-modularity partitions that disagree.
- Peixoto, T.P. (2021) "Revealing consensus and dissensus between network partitions." *Physical Review X* 11, 021003. [doi:10.1103/PhysRevX.11.021003](https://doi.org/10.1103/PhysRevX.11.021003) — multiple fits and posterior samples as the honest account of an uncertain partition; aligning the communities of two partitions by maximum overlap.
- Hennig, C. (2007) "Cluster-wise assessment of cluster stability." *Computational Statistics & Data Analysis* 52(1), 258–271. [doi:10.1016/j.csda.2006.11.025](https://doi.org/10.1016/j.csda.2006.11.025) — a cluster's stability as its Jaccard similarity with the most similar cluster of each re-run.
- Hennig, C. (2008) "Dissolution point and isolation robustness: Robustness criteria for general cluster analysis methods." *Journal of Multivariate Analysis* 99(6), 1154–1176. [doi:10.1016/j.jmva.2007.07.002](https://doi.org/10.1016/j.jmva.2007.07.002) — when a cluster counts as dissolved in a re-run.
- Hubert, L. & Arabie, P. (1985) "Comparing partitions." *Journal of Classification* 2(1), 193–218. [doi:10.1007/BF01908075](https://doi.org/10.1007/BF01908075) — the Adjusted Rand Index the stability figures are read in.
- Calatayud, J., Bernardo-Madrid, R., Neuman, M., Rojas, A. & Rosvall, M. (2019) "Exploring the solution landscape enables more reliable network community detection." *Physical Review E* 100, 052308. [doi:10.1103/PhysRevE.100.052308](https://doi.org/10.1103/PhysRevE.100.052308) — the single best partition can miss what the other good ones show, and a consensus can blur it.

---

## Channels that belong to no community

*A detection method may leave a channel alone. That is its answer — attached to no group — and not a community of one.*

Two kinds of channels end up outside every community, and the export shows and counts both apart:

- **Channels without a tie** in the graph the detection ran on. No tie places them, so the single-graph detectors put them all in one group of their own (K-core aside, which counts them in its outermost shell) (see [the backbone section](#detection-on-a-noise-filtered-backbone) for what that group is left out of).
- **Single channels**: a channel alone in its group. A modularity method rarely leaves one; a density criterion often does. CPM (`LEIDEN_CPM`, `LEIDEN_TEMPORAL`) admits a channel into a group only when its tie weight into the group exceeds γ times the group's size. Under the default weights a tie weighs a share of the *citing* channel's output, so a channel that cites nobody holds only the small shares others give it, and seldom qualifies. On a real corpus of 384 tied channels, CPM at the network's density left 40 alone; four in five of them cited nobody, and their tie weight was a sixteenth of the other channels'. From a twentieth of that resolution to four times it there were never fewer than 25: no resolution removes them (`validation/partitions_on_corpus.py`). The [consensus partition](#consensus) returns single channels too, the ones no sufficient share of its inputs places together.

So the run log and the community table count them apart (*16 communities, and 35 single channels and 11 channels without a tie, kept apart*). The table lists the single channels together in a folded *Single channels* list, with the ties each receives and sends, instead of one row apiece; the workbook keeps a row for each, marked in its *Single channel* and *Without ties* columns. On the maps both kinds take one neutral colour, so the palette goes to the communities and none of its colours is repeated on a lone channel; the legend and the group filter list each kind on one line. The [flow diagram across periods](#community-flow-across-years) draws one band for the single channels and one for those without a tie. A k-core shell or a label that holds one channel is what it says, and is shown like any other.

Nothing changes in the partition itself: each single channel keeps a group of its own, because putting them all in one group would make the partition comparisons, the consensus and modularity read them as placed together.

---

## Label groups

*Communities are the groupings you defined yourself — your own label-group partitions, used as a baseline.*

This is the only strategy family in Pulpit that is not an algorithm: the communities come from the **labels** you attach to channels in **Manage → Labels**. Labels live in *groups*, and any group you mark as a **partition** (a channel holds at most one of its labels at a time) can be carried into the analysis as a baseline — a political affiliation, a country, an editorial group, a funding source, whatever axis fits your investigation. Each partition group is selected on the CLI by the token `LABELGROUP<id>` (its database id; the Operations panel and the viewer show it by name). Because the labels come from you, this baseline is the most interpretable reference against which to read every algorithmic result. A partition group flagged as a **container** (whose labels collect labels of other groups and are never assigned to channels directly) resolves through the child assignments: a channel labelled “Italy” falls into the “Europe” community of a “Continents” container, coloured with Europe's own colour.

One group is the **primary** group (conventionally named *Organization*): it supplies the node colour, the "Label" export column, and the vacancy-analysis actor identity. Label memberships are **time-bounded**, so a channel can hold different labels over different date intervals and its grouping can change over the study period; for each analysis window, a channel's "representative" label is the one whose periods cover the most days of the window. The days are added up across all of a label's periods, so a label held from January to April and again from September to December beats a label held only from May to August. On a tie, the label whose period started first wins.

**In practice:** use a partition label group as your reference grid. When an algorithmic community cuts across one of your labels — splitting one bloc into two, or merging two into one — the network is telling you something your labels do not capture, and that disagreement is where the most actionable findings tend to live. The label-group × community panel and the [partition-comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi) are designed exactly for this comparison. Neither side is the answer key of the other: labels describe the channels, a detection describes their ties, and the two need not coincide. A detection that does not recover your labels has not failed for that (Peel, Larremore & Clauset 2017).

**Reference:** Peel, L., Larremore, D.B. & Clauset, A. (2017) "The ground truth about metadata and community detection in networks." *Science Advances* 3(5), e1602548. [doi:10.1126/sciadv.1602548](https://doi.org/10.1126/sciadv.1602548) — metadata are not ground truth for communities.

**Example.** You sort 200 channels into five labels in your *Organization* group: far-right, mainstream right, centrist, left, and state media. The map coloured by that group shows that far-right and mainstream right channels sit close together and cross-reference heavily, while state media forms an isolated cluster that gets cited but rarely cites back. This already tells you something about who is amplifying whom — and gives you the baseline against which the algorithmic strategies below can be compared.

---

## Leiden

*Leiden groups channels that connect to each other more than chance would predict, and guarantees every detected community is internally well-connected — no channel stranded in a group it doesn't really belong to.*

Leiden looks for partitions where the density of connections inside each group is significantly higher than what would be expected if edges were placed at random. It runs a fast greedy search and then adds a refinement step that checks, after every merge, that every community is genuinely cohesive on the inside — so no channel ends up stranded in a group it isn't really connected to. The result is a clean, reliable partition that has become the standard modularity-based community detector across network science. Pulpit runs Leiden on the symmetrised view of the citation graph: direction is dropped but edge weights from `--edge-weight-strategy` shape the partition. When citation direction carries the meaning, use [Leiden (directed)](#leiden-directed) instead; when small dense clusters need to survive merging, see [Leiden CPM](#leiden-cpm).

**References:**
- Newman, M.E.J. & Girvan, M. (2004) "Finding and evaluating community structure in networks." *Physical Review E* 69, 026113. [doi:10.1103/PhysRevE.69.026113](https://doi.org/10.1103/PhysRevE.69.026113) — modularity, the quality Leiden, Leiden (directed) and Louvain maximise.
- Traag, V.A., Waltman, L. & van Eck, N.J. (2019) "From Louvain to Leiden: guaranteeing well-connected communities." *Scientific Reports* 9, 5233. [doi:10.1038/s41598-019-41695-z](https://doi.org/10.1038/s41598-019-41695-z) — the algorithm and the connectivity guarantee.
- Fortunato, S. & Barthélemy, M. (2007) "Resolution limit in community detection." *PNAS* 104(1). [doi:10.1073/pnas.0605965104](https://doi.org/10.1073/pnas.0605965104) — the resolution-limit result, which [Leiden CPM](#leiden-cpm) escapes at a resolution you set.
- Lancichinetti, A. & Fortunato, S. (2011) "Limits of modularity maximization in community detection." *Physical Review E* 84, 066122. [doi:10.1103/PhysRevE.84.066122](https://doi.org/10.1103/PhysRevE.84.066122) — the limit has two sides: small groups merged and large ones split, on the same network.

**In practice:** Leiden is the recommended default whenever you don't have a specific reason to honour citation direction (the Operations panel as shipped starts on `LEIDEN_DIRECTED`, which does). A channel's citations of itself, when `--self-references` keeps them, stay in what Leiden and Louvain optimise: they add to the channel's strength in what chance would give. It is the reliable baseline against which the more specialised strategies (Leiden (directed), the CPM variants) are read in the consensus matrix. When Leiden splits a category you treated as a single bloc, the network is telling you the bloc has internal substructure worth investigating.

**Example.** A researcher monitors 200 channels labelled as "national press". Leiden returns three communities of similar size, spread across the analyst's single "national press" label. Inspection reveals one community centred on a regional aggregator hub, another on foreign-correspondent outlets, and a third on opinion-style channels. The same split also appears under Leiden (directed) — strong evidence that "national press" is, at this snapshot, three distinguishable sub-networks operating under one banner.

---

## Leiden (directed)

*Leiden (directed) works like Leiden but scores partitions against a null model that knows who cites and who gets cited. A worthwhile sensitivity check — but a weaker use of direction than its name suggests; for genuinely direction-driven grouping, reach for the [SBM](#stochastic-block-model).*

Standard Leiden compares each candidate community's internal density against what a random, direction-blind network would produce. The directed variant (Leicht & Newman 2008) refines only the *comparison*: the expected weight of an edge A→B becomes proportional to A's out-degree times B's in-degree, so a group of channels whose density is fully explained by "prolific citers pointing at popular targets" no longer scores as a community. Pulpit runs it on the original directed citation graph, with edge weights from `--edge-weight-strategy`. It is also the default community basis for the [within-module role measure](network-measures.md#within-module-role) — the role formula itself is direction-blind (it counts neighbours on both sides), so this choice of basis is where direction enters the role classification.

**Know the limit.** Direction enters *only* through that expected-weight term. The score still sums w(A→B) and w(B→A) under the same "are they in the same community?" test, so the objective **cannot distinguish the orientation of the links themselves** — a chain of one-way citations and a set of mutual alliances with the same weights and degrees score identically (Kim, Son & Jeong 2010 construct explicit counterexamples; the Malliaros & Vazirgiannis 2013 survey lists this as the directed modularity's first limitation). In practice, expect partitions close to undirected Leiden's, with occasional splits where the in/out-degree null bites. The strategy that actually *models* citation orientation — asymmetric block-to-block rates, source vs. amplifier roles — is the [stochastic block model](#stochastic-block-model).

**References:**
- Leicht, E.A. & Newman, M.E.J. (2008) "Community structure in directed networks." *Physical Review Letters* 100, 118703. [doi:10.1103/PhysRevLett.100.118703](https://doi.org/10.1103/PhysRevLett.100.118703) — the directed-modularity formulation.
- Kim, Y., Son, S.-W. & Jeong, H. (2010) "Finding communities in directed networks." *Physical Review E* 81, 016103. [doi:10.1103/PhysRevE.81.016103](https://doi.org/10.1103/PhysRevE.81.016103) — shows the generalised modularity "does not distinguish the direction of links".
- Malliaros, F.D. & Vazirgiannis, M. (2013) "Clustering and community detection in directed networks: A survey." *Physics Reports* 533(4), 95–142. [doi:10.1016/j.physrep.2013.08.002](https://doi.org/10.1016/j.physrep.2013.08.002) — the survey cataloguing that limitation.
- Traag, V.A. et al. (2019) "From Louvain to Leiden: guaranteeing well-connected communities." *Scientific Reports* 9, 5233. [doi:10.1038/s41598-019-41695-z](https://doi.org/10.1038/s41598-019-41695-z) — the Leiden refinement, inherited from [`LEIDEN`](#leiden).

**In practice:** run Leiden (directed) alongside plain Leiden as a degree-null sensitivity check: where the two agree, the grouping doesn't hinge on how direction is handled; where they diverge, the directed null is discounting hub-and-spoke density, which is worth inspecting. Picking it also matches the default basis of Pulpit's within-module-role classification, which resolves to this partition when no explicit basis is given. When the research question is genuinely about direction — who produces, who amplifies, which blocs cite which — pair it with (or prefer) the SBM rather than reading directional structure off this partition alone.

**Example.** Seven regional nationalist channels all forward from a single national aggregator with enormous in-degree. Under undirected Leiden, the aggregator's hub density pulls all eight into one community. Under Leiden (directed), the expected-weight term absorbs much of that density — it is exactly what "high out-degree channels citing a high in-degree target" predicts — so the seven amplifiers separate from the aggregator. The same data under the SBM goes further: it puts the seven in one *role block* (same citation profile) and the aggregator in another, and its block matrix states the direction of the relationship explicitly.

---

## Leiden CPM

*A tunable-granularity Leiden variant — useful for surfacing small, tight clusters that other strategies would merge into bigger ones. By default a community is a group denser than the network as a whole; set an explicit resolution per instance, and add it more than once for a multi-scale view.*

Standard Leiden compares each candidate group against what would be expected at random, which has the side effect of absorbing small dense clusters into bigger ones (the resolution limit). The Constant Potts Model replaces that comparison with a threshold γ: a community is kept only if its internal connection density exceeds γ. Higher γ produces more, smaller communities; lower γ produces fewer, larger ones. With a γ you set, the threshold does not depend on the size of the network, and the partition escapes the modularity resolution limit (Traag, Van Dooren & Nesterov 2011); the density default below does not keep that property. The internal machinery is the same as standard Leiden: same symmetrised projection, same connectivity guarantee, edge weights honoured.

**Default: γ = the network's own density.** A bare `LEIDEN_CPM` (an empty resolution on the Operations-panel chip, or `LEIDEN_CPM(resolution=auto)`) sets γ to the weighted edge density of the graph it runs on — the total tie weight of the symmetrised W+Wᵀ projection divided by its number of channel pairs, n(n−1)/2, self-citations excluded. CPM at that γ is exactly the Reichardt–Bornholdt quality function with an Erdős–Rényi null model at its natural resolution γ_RB = 1 (Reichardt & Bornholdt 2006; Traag, Van Dooren & Nesterov 2011: the RB model with an Erdős–Rényi null, which the leidenalg library calls "RBER"): a community is a group of channels whose citation ties are denser than the network as a whole. Because the density scales with the weights, the bare partition is unaffected by a uniform rescale of the weights, and it adapts to each graph it is computed on — every year of a timeline export, and the backbone when `--community-backbone-alpha` is set (the density is the backbone's: the graph CPM actually sees). The γ actually used is printed in the run log and recorded in the export: `summary.json` → `community_resolutions` for the full-range graph, and each year's `data/timeline.json` entry for the per-year graphs. This is a principled reference point, not an optimum — the network-density null is one choice among many, and its partition is still worth checking against neighbouring resolutions (see below). It is also not free of the resolution limit: that property belongs to a γ set independently of the graph, and the density of a graph falls as the graph grows. Traag, Van Dooren & Nesterov (2011) say so of the model CPM equals at this γ; set a resolution to have the property.

`LEIDEN_CPM` carries its resolution as a per-instance parameter, so you set it on the chip (Operations panel) or in the token (CLI) — and you can request it **more than once** at different resolutions for a multi-scale view, each producing its own partition column (the bare instance is `leiden_cpm`, an explicit one e.g. `leiden_cpm_resolution_0_01`):

| Token | γ | Effect |
|:------|:--|:-------|
| `LEIDEN_CPM` | the network density | Groups denser than the network as a whole — the reference partition |
| `LEIDEN_CPM(resolution=…)` below the density | explicit | Fewer, larger communities — groups channels that share even weak citation ties |
| `LEIDEN_CPM(resolution=…)` above the density | explicit | More, smaller communities — only groups channels with strong mutual citation density |

An explicit γ is absolute — it means the same density on every graph — and `--leiden-cpm-resolution γ` sets it for every bare `LEIDEN_CPM` token of a run. (Earlier releases shipped two fixed presets, `LEIDEN_CPM_COARSE` / `LEIDEN_CPM_FINE`, and later a fixed default of γ = 0.05 with no theoretical grounding; saved configs upgrade to the parameterised form automatically, and an explicitly saved γ keeps its value.)

**An explicit γ is measured in the units of `--edge-weight-strategy`.** Unlike modularity, the CPM objective is not invariant to rescaling the edge weights — doubling every weight is the same as halving γ — so an explicit γ only means something relative to a weight scale. Pulpit runs CPM on the **raw tie weights** (the strategy's own value, before the per-graph ×10/max rescale used for display; the W+Wᵀ projection sums them), so the same explicit γ is the same density threshold on every graph, year and dataset:

| `--edge-weight-strategy` | A tie weighs | γ reads as | Where to start |
|:--|:--|:--|:--|
| `NONE` | 1 | plain edge density — γ = 0.05: a community needs ≥ 5% of its possible pairs tied (a pair that cites both ways weighs 2, so the density of a network with mutual ties runs up to 2) | 0.01–0.1 |
| `PARTIAL_REFERENCES` (default) / `PARTIAL_MESSAGES` | the citing channel's share of its citing (or all) messages, ≤ 1 and usually ≈ 0.01 | citation-share density — an order of magnitude or more stricter than the same γ under `NONE` | 0.001–0.01 |
| `TOTAL` | the citation count | citation-count density — much looser than the same γ under `NONE` | 0.1–10, scaling with citation volume |

The ranges are rough guides; the density default (recorded in `summary.json`) is a useful anchor for them. Releases before 0.28 applied γ to the per-graph rescaled weights, so the same γ meant a different density on every graph and every year; under `PARTIAL_REFERENCES` an old γ corresponds to roughly a tenth of it now (old 0.05 ≈ new 0.005 when the graph's heaviest tie is a full 1.0 share — the usual case).

**Choosing γ: scan, don't guess.** No single resolution is right for every network. Traag, Krings & Van Dooren (2013) show how to find the *significant* scales: scan γ, and prefer resolutions where the partition stays stable over a range of γ and is unlikely under a random-graph comparison. In Pulpit, add the strategy at the density default plus a few explicit values on either side of it (the recorded density tells you where "either side" is) and compare the partitions in the [partition-comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi): a block of resolutions whose partitions agree closely (high ARI/AMI) marks a scale the network genuinely has; a partition that changes at every step does not describe a stable structure.

**References:**
- Reichardt, J. & Bornholdt, S. (2006) "Statistical mechanics of community detection." *Physical Review E* 74, 016110. [doi:10.1103/PhysRevE.74.016110](https://doi.org/10.1103/PhysRevE.74.016110) — the Potts-model quality function with a tunable null model; with an Erdős–Rényi null at γ = 1 it is CPM at γ = the network density (the default).
- Traag, V.A., Van Dooren, P. & Nesterov, Y. (2011) "Narrow scope for resolution-limit-free community detection." *Physical Review E* 84, 016114. [doi:10.1103/PhysRevE.84.016114](https://doi.org/10.1103/PhysRevE.84.016114) — the CPM quality function, its resolution-limit-free property, and its relation to the Reichardt–Bornholdt Erdős–Rényi model.
- Kumpula, J.M., Saramäki, J., Kaski, K. & Kertész, J. (2007) "Limited resolution in complex network community detection with Potts model approach." *European Physical Journal B* 56, 41–45. [doi:10.1140/epjb/e2007-00088-4](https://doi.org/10.1140/epjb/e2007-00088-4) — the Reichardt–Bornholdt Potts model has a resolution threshold too.
- Traag, V.A., Krings, G. & Van Dooren, P. (2013) "Significant scales in community structure." *Scientific Reports* 3, 2930. [doi:10.1038/srep02930](https://doi.org/10.1038/srep02930) — choosing γ by scanning for stable, statistically significant partitions.

**Single channels.** At any resolution CPM leaves a number of channels alone, mostly channels that are cited and cite nobody: see [Channels that belong to no community](#channels-that-belong-to-no-community). They are counted and shown apart from the communities.

**In practice:** run Leiden, the bare Leiden CPM, and one or two explicit CPM resolutions above the density side by side for a multi-scale view of the same network. Communities that survive across all of them are the most structurally robust. Communities appearing only at the higher resolutions are tight local cores embedded inside broader blocs — useful for identifying small coordinated nuclei within bigger ideological movements.

**Example.** A 600-channel anti-vaccine network is partitioned by Leiden into six communities. A Leiden CPM instance at a resolution well above the network density returns 14 — eight of them sitting *inside* a single Leiden community. Inspection reveals these eight are language- or country-specific cores of coordinated activity (one Italian, one French, one Brazilian Portuguese, etc.). The Leiden partition revealed the broad movement; the fine CPM partition revealed the operational coordination cells that share content within their language before it crosses over.

---

## Leiden temporal

*Leiden temporal partitions the whole timeline at once: each year is a layer, every channel is tied to itself across adjacent years, and communities keep the same identity — and colour — from year to year. Persistence, splits, and merges become properties of the partition instead of guesses read off the year switcher.*

On a year-timeline export every other strategy partitions each year *independently*: "community 3" in 2021 has nothing to do with "community 3" in 2022, and continuity has to be reconstructed visually from the [Community flow](#community-flow-across-years) ribbons. Multislice community detection (Mucha, Richardson, Macon, Porter & Onnela 2010) fixes this at the source. Each year's citation graph becomes one **slice** (the same symmetrised, weighted projection `LEIDEN_CPM` uses); an **identity link** ties each channel to itself in adjacent years; and a single optimisation of the CPM objective runs over all slices at once. Every slice carries the **raw** tie weights, so an explicit γ sits on one scale across all years (a year is not rescaled to its own heaviest tie).

**ω is relative.** The coupling `interslice` (ω, default 1.0) is a multiple of the **mean tie weight** of the year slices: ω = 1 makes an identity link as strong as an average citation tie, ω = 0.1 a tenth of one, under every `--edge-weight-strategy`. (Earlier releases used ω in raw tie units, so the same ω = 1 froze the years together under `PARTIAL_REFERENCES` — where a tie is a citation share below 1 — and barely coupled them under `TOTAL` — where ties are counts.) The absolute identity-link weight a run used is printed in the log and recorded in `summary.json` → `community_fits` → `interslice_weight` and in `PARAMETERS.md`.

**γ per slice.** With `resolution` omitted (the default, as in a bare `LEIDEN_CPM`), each year's slice uses **its own** weighted edge density as γ — the multislice analogue of the [network-density default](#leiden-cpm): Mucha et al. give every slice its own null model (theirs is the slice's configuration model inside modularity, here it is CPM's constant one), so a year is partitioned against its own density and a sparse early year is not held to the standard of a dense later one. The γ of every slice is printed in the run log and recorded in `summary.json` → `community_resolutions` (`{"<year>": γ}`) and in each year's `data/timeline.json` entry. An explicit `resolution=γ` applies the same absolute density to every year instead. ω stays relative either way, so with the density default the whole partition is unchanged by a uniform rescaling of the tie weights.

**Each fit is the best of three starts.** Leiden normally starts with every node alone. Here that means every channel alone in every year, and the optimiser then has to form each year's communities and to link them across the years with the same moves. It stops far from the best partition, and at a different place with every seed. So each of the 100 fits optimises the same joint quality three times, with one seed, and keeps the highest:

- from **every channel alone**, the usual start;
- from **each period's own partition**, which is the exact answer at ω = 0. Each period is partitioned by itself (CPM at its own γ), and a community takes the number of the community of the period before that it shares most channels with, one to one;
- from **one community per channel** over all the periods, which is the exact answer under a coupling without bound: the periods' summed quality is optimised over the channels, a channel weighing nothing in a period it is absent from.

The two computed starts are each the best of 10 runs seeded for that fit alone, so the fits stay independent and their agreement still measures how well the partition is pinned down. After each optimisation the result is **re-linked**: the communities of consecutive periods are matched again by largest overlap, which is the best naming across the periods for the periods' partitions as they stand, and the optimiser runs again from there until the quality stops rising, ten times at most. This is the post-processing Bazzi et al. (2016) propose for the same failure, a Louvain-type optimiser that keeps fewer channels in their community from one layer to the next than its own partitions allow: consecutive layers matched by the Hungarian algorithm, the partition of each layer left as it is. The optimiser moves single channels and whole communities; handing one period's part of a community to another community is neither. The usual start is one of the three, with the same seeds as before, and re-linking never lowers the quality, so the reported quality can only be equal or higher.

**Two questions, two stabilities.** A temporal partition says two things about a channel in a period: which channels it is with in that period, and which community of the period before that group continues. The fits are compared on each, and the fit summary gives both.

- **Within the periods** (`stability_within`, `settled_within`): each period's communities are matched on their own. This is how firm each period's partition is. The ribbons of the [flow diagram](#community-flow-across-years) rest on it alone: who moves with whom from one period to the next does not depend on what the communities are called.
- **Across the periods** (`stability`, `settled`, the split-half): every channel of every period at once, so a community must also be the *same one* from a period to the next. This asks more. Where a community draws about equally on two communities of the period before, a merger, which of the two it continues is decided by a handful of channels, and two fits that agree on every period can still name it differently. The same holds for a split.

In a period's tables a channel's *Assignment stability* is the within-period one, and a community's *Stability* is measured over all the periods the community spans, its identity included.

On a real corpus of seven yearly slices (740 channel-years), 100 fits, the usual start alone against the three starts with re-linking (`validation/temporal_starts.py`):

| ω | Best quality | Stability across the periods | Settled across | Stability within the periods | Settled within | Fits by start: alone / periods / one community |
| --: | :-- | :-- | :-- | :-- | :-- | :-- |
| 0.25 | 688.0 → 691.8 | 0.65 → 0.83 | 399 → 610 | 0.78 → 0.90 | 586 → 676 | 0 / 100 / 0 |
| 0.5 | 696.1 → 699.2 | 0.49 → 0.84 | 342 → 604 | 0.74 → 0.91 | 553 → 668 | 2 / 98 / 0 |
| 1 | 711.8 → 715.0 | 0.54 → 0.83 | 326 → 617 | 0.71 → 0.90 | 543 → 657 | 4 / 95 / 1 |
| 2 | 753.4 → 753.4 | 0.56 → 0.70 | 371 → 498 | 0.68 → 0.75 | 485 → 557 | 18 / 32 / 50 |
| 5 | 889.3 → 889.5 | 0.63 → 0.68 | 475 → 520 | 0.65 → 0.70 | 500 → 525 | 22 / 9 / 69 |

On twenty-seven quarterly slices of the same corpus at ω = 0.5, the stability across the periods went from 0.50 to 0.74 and within them from 0.83 to 0.93. The price is time: about five minutes for the yearly timeline where the usual start took half a minute, and seven times as long as before on the quarterly one, half an hour.

The run log, `PARAMETERS.md` and `summary.json` → `community_fits` record the two stabilities, how many fits each start gave (`starts`) and which start is behind the reported partition (`reported_start`; the run log gives the counts by start only).

**Choosing ω.** There is no validated default coupling: ω = 1 (an identity link as strong as an average tie) is a neutral starting point, not a calibrated value. Mucha et al. (2010) and Bassett et al. (2013) treat ω — together with γ — as a parameter to scan, reading which community structure is robust across a range of couplings (Bassett et al. also compare against null models that shuffle the network in time). Do the same here: add the strategy at a few couplings and keep the transitions that persist. The identity link connects a channel only to *itself* across time — no multi-hop flow claim — so the method sits comfortably inside the one-degree model.

The fit summary helps to choose. With a weak coupling nearly every fit comes from the periods' own partitions: the result is each period's communities, linked where they continue and little changed by the coupling. With a strong one the fits come from the one-community partition, and a channel hardly ever changes community (on the corpus above 84% of the channels kept theirs from one year to the next at ω = 2, 95% at ω = 5, against 59% at ω = 0.5). In between lies a range where the two kinds of solution are worth about the same: around ω = 2 on that corpus, where the fits divided between the starts and the eight best partitions found were within 0.14% of one another in quality and agreed at 0.62 to 0.92, against 0.88 to 0.99 at ω = 0.5. No further effort settles a partition there. Prefer a coupling at which the fits agree, and read persistence, splits and mergers on the settled channel-periods.

The result, in Pulpit's outputs:

- **Stable identities.** One global community-id space (and one palette) spans every year: the same cohort keeps its number and colour across the year switcher, and the Community flow alluvial for this strategy becomes an evolution diagram of persistent objects rather than independently re-coloured snapshots.
- **A full-range summary column.** The full-range map and tables show each channel's *plurality* community — the one it belonged to in most of the periods it appears in; a tie goes to the latest period's community when that is among the tied, else to the tied community that is largest over the whole timeline. Read it as "this channel's home community over the study period", not as a detection of the full-range graph (for that reason the strategy is excluded from the [consensus](#consensus) inputs and the consensus matrix).
- **Tunable smoothing.** ω = 0 decouples the years: each is partitioned alone, and nothing in the quality then says which community of one year continues which of the year before. The ids are carried all the same, by the re-linking above, so a community keeps its id where it continues; at ω = 0 that matching is a convention, not a detection (until 0.32 it was dropped, and the same community had another id in every year). Raising ω makes identities stickier — a channel isolated in one period inherits its neighbouring periods' community instead of falling out (a channel *absent* from a period is not carried across it: the identity links join a channel's copies in consecutive periods only; a period without any tie is left out of the timeline here, and the periods on either side of it are then consecutive). Add the strategy more than once (`LEIDEN_TEMPORAL(interslice=0.1)`, `…(interslice=1)`, `…(interslice=10)`) to see which transitions survive stronger smoothing: splits that persist at high ω are real reorganisations, not year-boundary noise.

**Requires a timeline of disjoint periods** — `--timeline-step year`, `quarter` or `month`, without `--timeline-window`, whose overlapping windows are refused (the strategy couples the periods' slices; without a timeline there is nothing to couple) and is deliberately **not included in `ALL`** — request it explicitly. Computed once over all years before the exports, then applied to the full-range and per-year outputs; with `--community-backbone-alpha` each year's slice is backbone-filtered first, like every other detection.

**References:**
- Mucha, P.J., Richardson, T., Macon, K., Porter, M.A. & Onnela, J.-P. (2010) "Community structure in time-dependent, multiscale, and multiplex networks." *Science* 328(5980), 876–878. [doi:10.1126/science.1184819](https://doi.org/10.1126/science.1184819) — the multislice framework with identity interslice coupling and a per-slice null model.
- Bazzi, M., Porter, M.A., Williams, S., McDonald, M., Fenn, D.J. & Howison, S.D. (2016) "Community detection in temporal multilayer networks, with an application to correlation networks." *Multiscale Modeling & Simulation* 14(1), 1–41. [doi:10.1137/15M1009615](https://doi.org/10.1137/15M1009615) — persistence, the number of nodes that keep their community between consecutive layers; the quality as the layers' own plus the coupling times the persistence, so that without coupling the labels across layers are free; and the re-labelling that maximises persistence without changing any layer's partition, which is Pulpit's re-linking.
- Bassett, D.S., Porter, M.A., Wymbs, N.F., Grafton, S.T., Carlson, J.M. & Mucha, P.J. (2013) "Robust detection of dynamic community structure in networks." *Chaos* 23, 013142. [doi:10.1063/1.4790830](https://doi.org/10.1063/1.4790830) — choosing γ and ω by scanning, and null models for multislice partitions.
- Traag, V.A., Waltman, L. & van Eck, N.J. (2019) "From Louvain to Leiden: guaranteeing well-connected communities." *Scientific Reports* 9, 5233. [doi:10.1038/s41598-019-41695-z](https://doi.org/10.1038/s41598-019-41695-z) — the optimiser (leidenalg's multiplex machinery optimises the slices and their identity links together, as Mucha et al. set the problem out).

**In practice:** this is the strategy for longitudinal questions — did the movement's blocs survive the platform's deplatforming wave, did two communities merge after an event, when did a splinter group actually split? Where the per-year strategies + alluvial show you *that* membership changed, Leiden temporal *decides* what counts as the same community across years, using the data on both sides of the boundary. Cross-check its year columns against plain per-year Leiden in the partition-comparison matrices: large disagreement in one year means the temporal coupling is smoothing over a genuine single-year anomaly — which is itself worth investigating.

**Example.** A monitoring project tracks a movement across 2020–2023. Per-year Leiden shows 2021 splitting one bloc into two clusters that the 2022 partition seems to re-merge — but with independently numbered communities nobody can say whether the 2022 group is "the same" bloc re-formed. Leiden temporal returns one community that persists 2020→2023 plus a second that exists only in 2021: the split was a one-year fracture (a leadership dispute, as the messages confirm), and the re-merge is now a property of the partition, not an interpretation of ribbon widths.

---

## Louvain

*Louvain groups channels that connect to each other more than chance would predict — the classic, field-standard community detector. Kept mainly for comparison with the large body of older studies that report Louvain results; for new analyses, [Leiden](#leiden) (or [Leiden (directed)](#leiden-directed)) is the better choice.*

Louvain looks for partitions where the density of connections inside each group is much higher than what would be expected if edges were placed at random, and finds them with a fast greedy procedure that needs no prior guess at how many groups exist. Published in 2008, it became the de-facto baseline for community detection across network science, which is the one reason to keep it in Pulpit: when you are replicating or comparing against a study that reports Louvain communities, running the same algorithm removes "different method" as an explanation for any difference you see. Pulpit runs Louvain on the symmetrised view of the citation graph (forwards in both directions collapsed into one tie, so direction is dropped) with edge weights from `--edge-weight-strategy` honoured, and a fixed seed so the partition is reproducible.

**Why prefer Leiden.** [Leiden](#leiden) optimises the *same* modularity objective on the *same* symmetrised graph, so it is a drop-in upgrade, and it fixes Louvain's two well-known weaknesses. First, Louvain can occasionally return a community that is **not internally connected** — a channel can be stranded in a group it has no real link to — whereas Leiden adds a refinement step that guarantees every community is internally well-connected (Traag et al. 2019). Second, Leiden reaches partitions of higher modularity, faster. What neither fixes is the **resolution limit** (Fortunato & Barthélemy 2007) — the tendency to absorb small dense clusters into bigger ones —, a property of modularity itself that both share in full; the [CPM variants](#leiden-cpm) escape it at a resolution you set, not at their density default. Unless you specifically need a Louvain partition for comparability, reach for Leiden; when citation direction carries the meaning, reach for [Leiden (directed)](#leiden-directed).

**References:**
- Blondel, V.D., Guillaume, J.-L., Lambiotte, R. & Lefebvre, E. (2008) "Fast unfolding of communities in large networks." *Journal of Statistical Mechanics* 2008(10), P10008. [doi:10.1088/1742-5468/2008/10/P10008](https://doi.org/10.1088/1742-5468/2008/10/P10008) — the original algorithm.
- Fortunato, S. & Barthélemy, M. (2007) "Resolution limit in community detection." *PNAS* 104(1). [doi:10.1073/pnas.0605965104](https://doi.org/10.1073/pnas.0605965104) — the resolution-limit result.
- Traag, V.A., Waltman, L. & van Eck, N.J. (2019) "From Louvain to Leiden: guaranteeing well-connected communities." *Scientific Reports* 9, 5233. [doi:10.1038/s41598-019-41695-z](https://doi.org/10.1038/s41598-019-41695-z) — why Leiden supersedes Louvain.

**In practice:** select Louvain when you are reproducing or benchmarking against external work that used it, or when a reviewer expects the familiar baseline. Read it next to Leiden in the consensus matrix: groupings that survive both are robust; a group one of them splits and the other keeps whole is a near-tie between two partitions of almost the same modularity, and a Louvain community that turns out to be internally disconnected is exactly the failure mode Leiden was built to remove. For everything else, treat Leiden as the default and Louvain as the cross-check for older literature.

**Example.** A team is extending a published study that reported eight Louvain communities in a far-right Telegram ecosystem. Re-crawling the network and running Louvain in Pulpit reproduces eight comparable communities, confirming the earlier finding still holds on fresh data. Switching to Leiden on the same graph splits one of the eight into two tightly-knit halves that Louvain had merged — a substructure the original study missed. Reporting both keeps the result comparable to the literature *and* surfaces the finer split.

---

## K-core

*K-core peels the network like an onion, revealing the tight inner nucleus versus the peripheral amplifiers.*

K-core decomposition repeatedly removes channels with too few internal connections, exposing progressively denser cores. A channel's "coreness" is the deepest layer it survives in: high coreness means it sits inside a tightly interconnected nucleus where every member is similarly embedded; low coreness means it gets shed in the first peeling rounds and lives on the periphery. The shell index is reported as **structure** — a nested hierarchy of embeddedness in the citation ties, whichever way they point — and deliberately *not* as a spreading-influence score: the influential-spreader reading of coreness (Kitsak et al. 2010) presupposes a transmission process that forward-attribution data does not record, and it falters even on genuine transmission networks when core-like groups are present (Liu et al. 2015; see [Measures → what this catalogue covers](network-measures.md#what-this-catalogue-covers)). Pulpit's K-core is computed on the symmetrised view of the citation graph and is **unweighted** — it depends only on whether citations exist, not on how often. The partition is therefore invariant to the choice of `--edge-weight-strategy`. A channel without a tie (coreness 0) is counted in the outermost shell, with those of coreness 1. Communities are numbered from the innermost shell outwards, not by size: community 1 is the deepest core, community 2 the next shell out, and so on — the shell index *is* the information being reported.

**References:**
- Seidman, S.B. (1983) "Network structure and minimum degree." *Social Networks* 5(3). [doi:10.1016/0378-8733(83)90028-X](https://doi.org/10.1016/0378-8733(83)90028-X) — the k-core decomposition.
- Kitsak, M. et al. (2010) "Identification of influential spreaders in complex networks." *Nature Physics* 6(11). [doi:10.1038/nphys1746](https://doi.org/10.1038/nphys1746) — the influential-spreaders reading of coreness (cited for context; not adopted here — see above).
- Liu, Y., Tang, M., Zhou, T. & Do, Y. (2015) "Core-like groups result in invalidation of identifying super-spreader by k-shell decomposition." *Scientific Reports* 5:9602. [doi:10.1038/srep09602](https://doi.org/10.1038/srep09602) — why the spreader reading fails when core-like groups are present.

**In practice:** K-core is uniquely useful for identifying the ideological engine of a network — the small group of channels that drive the conversation and are all in dialogue with each other — as opposed to the much larger periphery that amplifies without originating. Because the partition is unweighted, a grouping that survives k-core peeling *and* modularity-based detection is structurally cohesive on two independent grounds.

**Example.** In a disinformation network of 300 channels, k-core decomposition reveals an innermost core of just eight channels. These eight regularly forward each other, share a consistent narrative frame, and publish the stories that the outer shells amplify hours later. They are the producers; the rest are distributors.

---

## Stochastic block model

*The SBM asks a different question from every other strategy here: not "where are the dense clusters?" but "which channels play the same role in the citation web?" — grouping channels that cite, and are cited by, the rest of the network in the same way.*

Every other detector in this list looks for **assortative** structure: groups that are dense inside and sparse outside. The stochastic block model drops that assumption. It is a *generative* model — it asks which assignment of channels to blocks best explains the observed pattern of citations, where the probability of a citation depends only on the two channels' blocks. Because the block-to-block citation rates are free to take any values, the SBM recovers structure the modularity family is blind to: not just assortative communities, but **disassortative** groups (channels that avoid each other), **core-periphery** layers, and the **bipartite source / amplifier** pattern that dominates a forward-attribution network — a set of amplifiers that all cite the same sources but never cite each other is a perfectly good block, even though it has zero internal density.

Pulpit fits a **directed, degree-corrected** SBM via [graph-tool](https://graph-tool.skewed.de/) (Peixoto). *Directed*: citation direction is preserved, so the block-affinity matrix is asymmetric — "block A cites block B" is distinct from the reverse, which is exactly the source-vs-amplifier signal. *Degree-corrected* (Karrer & Newman 2011): the model accounts for each channel's degree, so the blocks reflect citation structure **beyond** the raw in-degree heterogeneity of the star topology rather than simply lumping all the high-in-degree hubs together. By default the fit is **unweighted** (binary citation structure), so the partition is invariant to `--edge-weight-strategy` — set `weights=` to change that (below). Inference is by minimum description length, which is **self-regularising**: unlike modularity, the SBM will not invent blocks the data don't support, so it does not hallucinate community structure in a near-random graph.

The strategy takes three per-instance parameters and may be added once per parameter combination:

`mode` selects the inference variant:
- **`NESTED`** (default) — the nested SBM (Peixoto 2017) fits a hierarchy of blocks and Pulpit reports the partition at the finest level. Better model selection on large graphs; avoids the underfitting the flat model suffers on big networks.
- **`FLAT`** — a single-level SBM.

`weights` selects the edge model (Peixoto 2018, nonparametric *weighted* SBM):
- **empty** (default) — binary fit on the bare citation structure; how often channels cite each other doesn't influence the blocks, only *whether* they do.
- **`POISSON`** — edge weights enter the model as discrete counts. Pair with `--edge-weight-strategy TOTAL` (raw forward+mention counts); the run is refused at the start under a `PARTIAL_*` weighting, whose weights are shares.
- **`EXPONENTIAL`** — edge weights enter as positive reals. Pair with the ratio-valued `PARTIAL_MESSAGES` / `PARTIAL_REFERENCES` strategies.

Both read the **raw** tie weights (the strategy's own values), not the ×10/max rescale used for display — which is what keeps `TOTAL`'s counts integer for `POISSON`.

A weighted fit separates blocks the binary fit cannot: forty channels that each forwarded a source once and three channels that forward it daily have identical binary profiles but very different weighted ones. The block structure then reflects citation *intensity*, not just citation *existence* — at the cost of the partition now depending on your `--edge-weight-strategy` choice.

`refine` selects the inference depth:
- **empty** (default) — a single minimum-description-length point estimate: the one best partition found.
- **`MCMC`** — after the fit, the sampler explores the posterior distribution of partitions (multiflip MCMC equilibration, then a fixed sample of partitions) and reports each channel's **most probable block** across the samples (aligned via Peixoto 2021's partition-mode machinery), plus a new per-channel **SBM confidence** column: the share of posterior samples agreeing with the reported block. 1.0 means the data pin the channel's role down; a low value means the channel sits between roles and its assignment should not be leaned on. The column appears in the channel table, CSV/XLSX, and GEXF/GraphML exports, suffixed by the instance's parameters like every parameterised output (e.g. `sbm_confidence_mode_nested_refine_mcmc`). Slower — expect the SBM step to take several times longer.

> **Interpretation guardrail — a block is defined by role, and may or may not be cohesive.** An SBM block is a set of channels that are *stochastically equivalent* (Holland, Laskey & Leinhardt 1983) — they have the same chances of citing, and of being cited by, each of the other blocks —: a **citation-role class**, the statistical relaxation of the structural-equivalence class of Lorrain & White (1971), whose members have the very same ties. It is **not** necessarily a community of mutually-citing channels: two channels can share a block while having no tie between them, simply because they cite the same sources and are cited by the same amplifiers. Read an SBM block as "these channels occupy the same structural position in the citation ecosystem", and call it cohesive only when [its figures](#what-each-block-is) say so. Likewise, a block-affinity entry is a one-step, group-to-group **direct citation rate** — not a claim that content flows from one block through to another. This keeps the SBM consistent with Pulpit's one-degree attribution model (see [Measures → interpretation guardrails](network-measures.md#what-this-catalogue-covers)), where multi-hop flow is not recoverable from the data.

### What each block is

*Whether a block is a group of channels that cite each other, a class of sources or a class of amplifiers is not for the name of the method to say: two figures per block say it.*

The export calls the SBM's groups **blocks**, and the community table gives, for every group of every method:

- **Cohesion (× chance)**: the ties inside the group, divided by the ties inside that its channels' in- and out-degrees give when who cites whom is random (ties sent by them × ties received by them / all ties: the expectation modularity subtracts). Above 1 the group is more tied within than chance makes it. At or below 1 it is not a cohesive group, whatever the method calls it; empty when chance gives it no tie inside.
- **Citation balance (−1 to 1)**: (ties received from other groups − ties sent to them) / their sum. +1 is a group the others cite and that cites nobody outside, a class of *sources*; −1 one that only cites others, a class of *amplifiers*; near 0 the two balance. The workbook carries the two counts, *Ties received* and *Ties sent*.

Under the block model's table, **Who cites whom between blocks** sets every pair of blocks against chance in the same way: the cell is the ties from the row's block to the column's, divided by the expected number. It is the block model's own picture of the network — which blocks cite which — and the diagonal repeats the cohesion. The workbook's `Group flows` sheet holds the same pairs for every detection method. No p-value goes with any of these figures: the groups were found on these same ties, so a test against shuffled groups would be circular (the label groups, which come from outside the graph, get one in the [network table](whole-network-statistics.md)).

Do not assume the answer. On a real corpus of 384 tied channels the nested SBM found 31 blocks holding 20% of the ties, against 51% for the 13 Leiden communities; but 25 of the blocks, with 96% of the channels, held at least twice the ties their degrees give them, and only two were mainly cited or mainly citing (three quarters or more of their ties with other blocks going one way; `validation/block_models_read.py`). There the blocks were small cohesive groups, most of whose ties leave the group, far more than classes of sources and amplifiers.

Because a block answers "who cites and is cited alike?" and not "where are the cohesive groups?", the SBM does not feed the [consensus partition](#consensus) or the [consensus matrix](#consensus-matrix). It stays in the partition-comparison matrices, where its distance from the cohesive methods is the result.

**Dependency.** The SBM needs graph-tool, an optional package that pip cannot install ([Technology stack § graph-tool](technology-stack.md#graph-tool-optional)). Without it, requesting `SBM` fails with a clear error and the other strategies are unaffected. `ALL` asks for both block models: without graph-tool a run with `ALL` stops when it reaches the first of them.

**References:**
- Holland, P.W., Laskey, K.B. & Leinhardt, S. (1983) "Stochastic blockmodels: First steps." *Social Networks* 5(2), 109–137. [doi:10.1016/0378-8733(83)90021-7](https://doi.org/10.1016/0378-8733(83)90021-7) — the stochastic block model and stochastic equivalence.
- Karrer, B. & Newman, M.E.J. (2011) "Stochastic blockmodels and community structure in networks." *Physical Review E* 83(1), 016107. [doi:10.1103/PhysRevE.83.016107](https://doi.org/10.1103/PhysRevE.83.016107) — the degree-corrected SBM.
- Peixoto, T.P. (2014) "Efficient Monte Carlo and greedy heuristic for the inference of stochastic block models." *Physical Review E* 89(1), 012804. [doi:10.1103/PhysRevE.89.012804](https://doi.org/10.1103/PhysRevE.89.012804) — the MDL inference Pulpit calls.
- Peixoto, T.P. (2014) "Hierarchical block structures and high-resolution model selection in large networks." *Physical Review X* 4, 011047. [doi:10.1103/PhysRevX.4.011047](https://doi.org/10.1103/PhysRevX.4.011047) — the nested model, and why a flat one misses small blocks in a large network.
- Peixoto, T.P. (2017) "Nonparametric Bayesian inference of the microcanonical stochastic block model." *Physical Review E* 95(1), 012317. [doi:10.1103/PhysRevE.95.012317](https://doi.org/10.1103/PhysRevE.95.012317) — the nested SBM.
- Peixoto, T.P. (2018) "Nonparametric weighted stochastic block models." *Physical Review E* 97, 012306. [doi:10.1103/PhysRevE.97.012306](https://doi.org/10.1103/PhysRevE.97.012306) — the edge-covariate model behind `weights=`.
- Peixoto, T.P. (2020) "Merge-split Markov chain Monte Carlo for community detection." *Physical Review E* 102, 012305. [doi:10.1103/PhysRevE.102.012305](https://doi.org/10.1103/PhysRevE.102.012305) — the merge-split ("multiflip") moves of the refinement and of `refine=MCMC`.
- Peixoto, T.P. (2021) "Revealing consensus and dissensus between network partitions." *Physical Review X* 11, 021003. [doi:10.1103/PhysRevX.11.021003](https://doi.org/10.1103/PhysRevX.11.021003) — the partition-alignment machinery behind `refine=MCMC`'s max-marginal partition and confidence column.
- Lorrain, F. & White, H.C. (1971) "Structural equivalence of individuals in social networks." *Journal of Mathematical Sociology* 1(1). [doi:10.1080/0022250X.1971.9989788](https://doi.org/10.1080/0022250X.1971.9989788) — structural equivalence, the same ties to the same others, which a block relaxes into the same chances of them.

**In practice:** reach for the SBM when modularity-based detection feels like it is fighting the data — when you suspect the network is hub-and-spoke or two-mode rather than a set of cohesive cliques. Because it separates *role* from *cohesion*, the SBM is the natural complement to Leiden: where Leiden tells you which channels cluster together, the SBM tells you which channels are interchangeable in the citation structure (e.g. "these forty amplifiers are structurally the same actor, pointed at the same three sources"). Compare it against `LEIDEN_DIRECTED` and against your label-group baseline in the partition-comparison matrices — but remember the partitions answer different questions, so disagreement is expected and informative, not a failure.

**Example.** A network of 500 channels yields six tidy Leiden communities. The SBM, on the same graph, returns a block of 120 channels with almost no internal edges — channels Leiden had scattered across all six communities. Inspection shows they are pure amplifiers: each forwards from the same handful of source channels and is never cited by anyone. Leiden, hunting for density, distributed them by which source-neighbourhood they sat nearest; the SBM, hunting for role, recognised them as a single structural class — the network's audience, distinct from its producers.

---

## Assortative SBM

*The assortative SBM answers the same question as Leiden — where are the cohesive blocs? — but as a statistical model: it draws a community boundary only where the data actually support one. A partition boundary that survives here is evidence, not an optimiser's preference.*

Modularity-family detectors always return *some* partition — including on random graphs, whose fluctuations alone produce high-modularity divisions (Guimerà, Sales-Pardo & Amaral 2004): the method has no way to say "there is nothing here". The Bayesian **planted partition model** (Zhang & Peixoto 2020) closes that gap. It is the [SBM](#stochastic-block-model) constrained to *assortative* structure — a within-community citation rate for each community and one rate between communities (the paper's non-uniform variant, §III.A, degree-corrected: graph-tool's default) — fitted by the same description-length machinery, so it inherits the SBM's statistical discipline while answering Leiden's question. Zhang & Peixoto show the approach "succeeds in finding statistically significant assortative modules … unlike alternatives such as modularity maximization, which systematically overfits", can uncover any number of communities the evidence supports, and has **no resolution limit**.

Pulpit fits it on the **undirected W+Wᵀ projection** (assortativity is a symmetric notion — the same projection the Leiden family uses), **unweighted** (binary citation structure, invariant to `--edge-weight-strategy`), parameter-free, and seeded. Each of its [30 fits](#best-of-many-fits-and-how-stable-the-answer-is) starts from graph-tool's multilevel minimisation and is refined by zero-temperature merge-split sweeps; the lowest description length wins. (A single greedy sweep from a random start, as earlier releases ran, routinely stopped in a poor local minimum. One of the present fits alone is no answer either: on a real corpus the thirty stopped at 5 to 43 groups where the best has 6; `validation/partitions_on_corpus.py`.) `refine=MCMC` works exactly as on the SBM: posterior sampling, max-marginal communities, and a per-channel **Assortative SBM confidence** column (share of posterior samples agreeing) in the channel table and every export.

**When it finds no communities.** The model gives each group its own rate of ties inside and all groups one rate between them, and nothing in that form asks the first to be the higher. Where the channels divide into those that cite and those that are cited, the shortest description is that division: two groups with *fewer* ties inside than between. In one yearly network of a real corpus all 30 fits returned such a split, and so did 120 drawn to check — 34 channels citing 88 others (851 ties one way, 142 the other), 462 ties inside the two groups where their degrees give 686 — 16 nats better than a single group (`validation/block_models_read.py`). The fit is right and the groups are not communities. Pulpit therefore reads every result against the ties each group's degrees give it, on the graph the model was fitted on: a result whose groups together hold no more ties inside than expected (modularity of 0 or less) is reported with a warning in the run log, in `PARAMETERS.md` and under the method's heading in the community table, is left out of the [consensus](#consensus) inputs while two others remain, and is never the automatic basis of the [within-module roles](network-measures.md#within-module-role). When only some groups fall short — a handful of much-cited channels set apart, say — the result stays, and the fit summary counts them. The count is taken as the warning is: on the undirected ties of the graph the model was fitted on, each group against the ties its degrees give it. The *cohesion* column of the community table is another reading — on the directed ties of the full graph, the ties a group sends × those it receives — and need not agree: a handful of much-cited channels that hardly cite expect almost no tie among themselves there, and two such ties read as several times chance. A single group is the model's "nothing here", and no warning.

The three-way division of labour: **Leiden** = descriptive cohesive communities (always returns a partition, fast, interpretable); **SBM** = inferential *role* blocks (source/amplifier structure cohesion methods can't see); **assortative SBM** = inferential *cohesive* communities (Leiden's question, with statistical support). When Leiden reports twelve communities and the assortative SBM reports five, the difference is a measurement: seven of Leiden's divisions don't have statistical evidence behind them at this data size, in the ties alone. The assortative SBM reads whether two channels are tied and Leiden how heavily (unless `--edge-weight-strategy NONE`), so a division that rests on heavy, repeated citation can be real and still go unseen by it.

**Dependency.** Like the SBM, it needs [graph-tool](technology-stack.md#graph-tool-optional); a missing package fails with a clear message and the other strategies are unaffected.

**References:**
- Zhang, L. & Peixoto, T.P. (2020) "Statistical inference of assortative community structures." *Physical Review Research* 2, 043271. [doi:10.1103/PhysRevResearch.2.043271](https://doi.org/10.1103/PhysRevResearch.2.043271) — the Bayesian planted-partition model and the modularity-overfits result.
- Guimerà, R., Sales-Pardo, M. & Amaral, L.A.N. (2004) "Modularity from fluctuations in random graphs and complex networks." *Physical Review E* 70, 025101. [doi:10.1103/PhysRevE.70.025101](https://doi.org/10.1103/PhysRevE.70.025101) — random graphs have high-modularity partitions, the failure mode this strategy exists to avoid.
- Newman, M.E.J. (2016) "Equivalence between modularity optimization and maximum likelihood methods for community detection." *Physical Review E* 94, 052315. [doi:10.1103/PhysRevE.94.052315](https://doi.org/10.1103/PhysRevE.94.052315) — maximising modularity is fitting a planted-partition model by maximum likelihood: why this strategy and Leiden ask the same question.
- Peixoto, T.P. (2023) *Descriptive vs. Inferential Community Detection in Networks.* Cambridge University Press. [doi:10.1017/9781009118897](https://doi.org/10.1017/9781009118897) — the descriptive/inferential distinction this strategy operationalises.

**In practice:** run it alongside Leiden whenever the communities will be *published or contested* — for an observatory whose outputs name real organisations, "there is statistical evidence for this boundary" is a materially stronger claim than "the optimiser drew it". High ARI between Leiden and the assortative SBM in the comparison matrices means the descriptive partition rests on real structure; a Leiden community the assortative SBM dissolves was likely noise, a resolution-limit artefact, or a group held together by the weight of its ties, which the assortative SBM does not read. Pair with `refine=MCMC` and sort by the confidence column to find the channels whose community membership the data genuinely pin down.

**Example.** Leiden partitions a 250-channel network into nine communities, three of them small (6–10 channels each). The assortative SBM returns six: the three small ones are absorbed, and their former members carry low assignment confidence under MCMC refinement. The write-up reports six statistically supported communities — and flags the three dissolved groupings as candidate substructure that the current data cannot yet distinguish from noise, to be re-tested after the next crawl.

---

## Consensus

*The consensus strategy turns "which groupings survive across methods?" from a visual judgement into a partition of its own: two channels are linked only when at least a threshold share of the other selected algorithms put them together, and the communities are read from those links.*

Every detector in this catalogue embodies one notion of community, and each can be led astray by its own blind spot — modularity's resolution limit, a weighting choice, one algorithm's tie-breaking. Consensus clustering (Lancichinetti & Fortunato 2012) hedges across them: take the partitions the run has already computed, count for every pair of channels the fraction of partitions that co-assign them (the **co-assignment matrix**), keep only pairs at or above the **threshold τ** (`threshold`, default 0.5: at least half, so half of an even number of inputs is enough, and with two inputs one method's word links a pair), and cluster the resulting agreement graph (Pulpit uses the same seeded Leiden machinery as `LEIDEN`, weighted by the agreement fractions). The threshold decides which pairs are linked, not which channels end up together: two channels that few inputs co-assign can share a community when both are linked to a third, and a pair above the threshold can be separated. The output is an ordinary partition: it colours the map, fills a column in every table and export, and — most usefully — joins the [partition-comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi), where "how much of the analyst's labelling survives cross-method agreement" becomes a single ARI/AMI number.

**Inputs.** The other selected strategies that detect *cohesive* groups feed it — the Leiden family, Louvain and the assortative SBM — with four exclusions: `KCORE` (a shell decomposition, not a community detection), `SBM` (its blocks group the channels that cite and are cited alike, which is another question: see [What each block is](#what-each-block-is); on a real corpus two SBM instances among five inputs moved the consensus to an Adjusted Rand Index of 0.6 from that of the three cohesive methods alone, and from 13 communities to 8: `validation/partitions_on_corpus.py`), `LEIDEN_TEMPORAL` (its full-range column is a plurality summary across timeline slices, not an independent detection of this graph), and your `LABELGROUP<id>` partitions (the consensus should stay a purely structural result you can then compare *against* the labels). At least **two eligible inputs** must be selected or the run refuses to start. An assortative SBM that [found no communities](#assortative-sbm) on the network at hand is left out, as long as two other inputs remain; the run log and `PARAMETERS.md` name it. Each input is one vote, and two methods that return one and the same partition are one opinion cast twice: the run log, `PARAMETERS.md` and the consensus matrix page say so when it happens (directed and undirected Leiden often coincide), and it is then for you to decide whether both belong among the inputs. Add the strategy more than once with different thresholds (`CONSENSUS(threshold=0.5),CONSENSUS(threshold=0.9)`) to see agreement cores tighten as τ rises. Channels that no sufficient coalition of algorithms can place end up as singletons — an honest "no consensus" rather than a forced assignment. Channels with no tie at all are left out of the co-assignment counts: every algorithm parks them in the same residual community, and counting that as unanimous agreement would weld unrelated channels into a fake consensus community.

**Adaptation note.** Lancichinetti & Fortunato iterate their procedure — recluster the co-assignment matrix repeatedly until it turns block-diagonal — because their inputs are many runs of one *stochastic* algorithm. Pulpit's inputs are deterministic (every strategy is seeded and reports its [best fit](#best-of-many-fits-and-how-stable-the-answer-is)), so one deterministic clustering of the co-assignment matrix gives one answer and there is nothing to iterate; the single pass Pulpit runs is a one-pass variant of their procedure, not the procedure. It departs from it in two more ways: the matrix is clustered by Leiden whatever produced the inputs (they re-run the algorithm that produced them), and a channel left with no pair at or above τ stays alone, where they reattach it to its strongest neighbour to keep the graph connected. This is *method* consensus — one partition from each of several algorithms — rather than *run* consensus over the restarts of one, which is what the ensembles of applied political-network research usually are (the Ensemble Louvain of Evkoski et al. 2021 joins 100 runs of Louvain).

**References:**
- Lancichinetti, A. & Fortunato, S. (2012) "Consensus clustering in complex networks." *Scientific Reports* 2, 336. [doi:10.1038/srep00336](https://doi.org/10.1038/srep00336) — the co-assignment/threshold/recluster procedure.
- Evkoski, B., Mozetič, I., Ljubešić, N. & Kralj Novak, P. (2021) "Community evolution in retweet networks." *PLOS ONE* 16(9), e0256175. [doi:10.1371/journal.pone.0256175](https://doi.org/10.1371/journal.pone.0256175) — Ensemble Louvain: the consensus of 100 runs of one algorithm, the run consensus this strategy is not.

**In practice:** run it alongside `LEIDEN`, `LEIDEN_DIRECTED`, `LOUVAIN`, and `SBM_ASSORTATIVE`, and treat its communities as the *defensible core* of the analysis — groupings you can report without the caveat "under algorithm X". It is the partition-valued companion of the [consensus matrix](#consensus-matrix): the balloon plot shows pairwise agreement for inspection, the consensus strategy commits to the partition those agreements imply (and is excluded from the matrix's own inputs, which it would double-count). Report contested channels too: a channel that is a singleton here but confidently placed by individual algorithms is exactly the kind of boundary case worth a qualitative look.

**Example.** Four strategies partition a 300-channel network. Three of them keep a cluster of twelve regional channels together; the fourth splits it. At τ = 0.5 the consensus keeps the twelve intact (3/4 ≥ τ) — but two other channels that only ever co-cluster with them under a single strategy fall out as singletons. The write-up can now say "these twelve channels form a community under every reasonable structural definition", and the two singletons get flagged for manual review instead of being silently absorbed.

---

## Detection on a noise-filtered backbone

*`--community-backbone-alpha` runs every algorithmic strategy on the statistically significant skeleton of the citation graph, so one-off forwards of a viral post don't glue unrelated blocs together.*

A long crawl accumulates many **incidental** edges: a channel forwarded something from another exactly once, two years ago. Each such edge is individually negligible, but collectively they blur community boundaries — modularity-family detectors happily merge two blocs connected by enough one-off noise. The disparity filter (Serrano, Boguñá & Vespignani 2009) removes them on a principled, *per-channel* basis: an edge is kept only when it carries significantly more of one of its endpoints' citation weight than an even spread across that channel's partners would predict (significance < α). Because the test is local, it preserves the strong ties of small channels rather than just keeping the globally heaviest edges — which is what a naive weight threshold would do.

Setting `--community-backbone-alpha 0.05` (0 = off, the default; the Operations panel exposes it as *Community backbone α* under Computation) makes **community detection alone** run on this backbone:

- Every algorithmic strategy — the Leiden family, Louvain, K-core, SBM, and (through its inputs) the consensus partition — sees the filtered graph. Channels whose every edge is filtered away become isolated for detection purposes and are folded into one residual community, exactly like channels that were isolated to begin with (K-core has no such group: it keeps them in its outermost shell, with the channels of coreness 1). That residual community is a display convenience, not a community: the community table shows it as *Without ties* and does not count it (*12 communities, and 11 channels without a tie*), the workbook marks it in a *Without ties* column, and its channels are left out of the consensus counts, the consensus matrix, the partition-comparison matrices and the fits' stability. It is always a group of its own, also for the SBM family, whose model would otherwise leave such a channel inside one of its blocks; such a channel gets no assignment confidence either. A channel whose only tie is to itself (`--self-references`) counts as having none.
- Label-group partitions are untouched (they read your labels, not the graph).
- A tie of a channel that has no other tie in that direction is always kept, so the backbone cuts no channel off for having a single tie (a channel with several can still lose them all, as above). That is Pulpit's own rule; `--backbone-single-ties test` keeps such a tie only if it passes at its other end, as the paper does ([Robustness analysis](robustness-analysis.md) gives the difference on a real corpus).
- **Everything else stays on the full graph** — measures, layout, node/edge counts, tables, exports. The backbone is a lens for detection, not a modified dataset.
- Reported **modularity** for the detected partitions is computed against the backbone they were optimised on (the community table's preamble says so when the flag was used); all other per-community metrics keep describing the full graph.

The same filter, with the same α convention, already powers the [robustness analysis](robustness-analysis.md)'s attack backbone — this flag brings it to the detection stage. The precedent for backboning *before* community detection on Telegram forwarding networks is Zehring & Domahidi (2023), who kept the ties passing the disparity filter at α = 0.05 (10.9% of them), as a binary network, before running Infomap on the German corona-protest network. Pulpit keeps the weights of the ties that pass.

**References:**
- Serrano, M.Á., Boguñá, M. & Vespignani, A. (2009) "Extracting the multiscale backbone of complex weighted networks." *PNAS* 106(16), 6483–6488. [doi:10.1073/pnas.0808904106](https://doi.org/10.1073/pnas.0808904106) — the disparity filter.
- Zehring, M. & Domahidi, E. (2023) "German Corona Protest Mobilizers on Telegram and Their Relations to the Far Right: A Network and Topic Analysis." *Social Media + Society* 9(1). [doi:10.1177/20563051231155106](https://doi.org/10.1177/20563051231155106) — disparity-filter backboning before community detection on a Telegram forwarding network.
- Coscia, M. & Neffke, F.M.H. (2017) "Network backboning with noisy data." *2017 IEEE 33rd International Conference on Data Engineering (ICDE)*, 425–436. [doi:10.1109/ICDE.2017.100](https://doi.org/10.1109/ICDE.2017.100) — a later backbone, built on the remark that earlier ones "only considered nodes as emitters of edges"; as applied here the disparity filter tests each tie at its two ends, and the remark is the reason to know of an alternative when a result rests on the backbone.

**In practice:** leave the flag off for a first look, then re-run with α = 0.05 and compare partitions in the [partition-comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi): communities that survive backboning rest on repeated, significant citation ties; groupings that dissolve were held together by incidental edges. On a year timeline the filter is re-applied within each year's graph. Note that the weight-dependence of the filter means `--edge-weight-strategy` now matters even for the otherwise weight-blind detectors (K-core, unweighted SBM) — the α test runs on the edge weights. Under `--edge-weight-strategy NONE` (every tie weighs the same) the test has nothing to measure — it would keep only the edges of single-tie channels — so the flag is skipped with a warning and detection runs on the full graph (see [robustness analysis § The backbone](robustness-analysis.md#the-backbone-disparity-filter)).

---

## Cross-strategy analysis

<figure>
<img src="../webapp_engine/static/screenshot_03.jpg" alt="Community table">
<figcaption><em>Community table: structural metrics per community for each detection strategy side by side.</em></figcaption>
</figure>
<br>

### Label group × community distribution

For each algorithmic strategy, the community table includes a collapsible **‹label group› × community distribution** panel — one for the primary label group and one for each partition label group selected among the strategies (so for a default install the first panel is *Organization × community distribution*). A community that reaches the distribution threshold in no row is hidden, so the rows shown need not add up to 100%. Each panel holds two cross-tabulation tables:

- **% of label nodes per community** (rows sum to 100%): for each label, what fraction of its channels ended up in each detected community? A row concentrated in one column means that label maps cleanly to a single algorithmic cluster; a spread-out row means the label was split across multiple communities.
- **% of community nodes per label** (columns sum to 100%): for each detected community, what fraction comes from each label? A column dominated by one label means the community is label-pure; a mixed column means the algorithm grouped channels from different labels together.

Columns are sorted so that each label's dominant community falls as close to a diagonal as possible (Hungarian algorithm), making alignment easy to read at a glance.

**In practice:** compare the two tables to understand mismatches between your domain-knowledge groupings and the algorithm's output. High purity on both sides confirms the algorithm. A spread-out row for one label signals that the algorithm sees structure *within* what you treated as a single bloc — a prompt to investigate whether that label should be split.

### Consensus matrix

Generated with `--consensus-matrix` (it needs at least two strategies that detect cohesive communities — i.e. excluding your label-group partitions, K-core, the SBM and Leiden temporal — active: the Operations panel refuses a run with fewer, and a command-line run writes a page that says so). Counting for each pair of items how many clusterings put them together is the co-association matrix of evidence accumulation (Fred & Jain 2005) and the consensus matrix of resampling-based clustering (Monti et al. 2003).

<figure>
<img src="../webapp_engine/static/screenshot_14.jpg" alt="Community consensus matrix">
<figcaption><em>Consensus matrix: larger red circles indicate channel pairs co-assigned to the same community by more algorithms.</em></figcaption>
</figure>
<br>

The consensus matrix answers: **across the partition-based strategies (the detections of cohesive groups: every strategy except your label-group partitions, the K-core shell decomposition, the SBM's blocks, Leiden temporal and the consensus partition itself, as [above](#consensus)), how consistently is each pair of channels placed in the same community?** For every pair, the count of strategies that co-assign them is computed and displayed as a lower-triangle balloon plot:

- **Radius** grows with agreement count
- **Colour** shifts from blue (low agreement) to red (full agreement)

Channels are sorted by plurality community assignment so that pairs from the same detected community cluster along the diagonal.

**References:**
- Fred, A.L.N. & Jain, A.K. (2005) "Combining multiple clusterings using evidence accumulation." *IEEE Transactions on Pattern Analysis and Machine Intelligence* 27(6), 835–850. [doi:10.1109/TPAMI.2005.113](https://doi.org/10.1109/TPAMI.2005.113)
- Monti, S., Tamayo, P., Mesirov, J. & Golub, T. (2003) "Consensus clustering: A resampling-based method for class discovery and visualization of gene expression microarray data." *Machine Learning* 52, 91–118. [doi:10.1023/A:1023949509487](https://doi.org/10.1023/A:1023949509487)

**In practice:** the consensus matrix reveals which groupings are robust and which are algorithm-dependent. A pair of channels with near-full agreement (large red balloon) is co-clustered by every algorithm — that grouping is stable regardless of which method you trust. A pair with low agreement is structurally ambiguous: the network evidence for placing them together or apart is genuinely weak. Pairs in the same manual label group that consistently appear in different algorithmic communities are candidates for review.

### Community intersection (Sankey)

At the foot of the community table is an interactive **Community intersection** Sankey: pick **any two strategies** and a **year** (or *All years*), and it draws the two partitions side by side — strategy A's communities as boxes on the left, strategy B's on the right — with a ribbon for every pair of communities that share channels. Each ribbon's thickness is the **number of channels in both** communities, i.e. the cross-tabulation (contingency table) of the two partitions rendered as flows. Hovering a ribbon gives the exact count, and **clicking a ribbon lists the shared channels** beneath the diagram as channel cards in the `/channels/` layout (avatar, organisation, message/follower counts, activity span). Box colours come from each strategy's own palette and ribbons take their left-hand community's colour. Columns are ordered to minimise crossings, so a clean near-one-to-one mapping shows up as straight, roughly horizontal bands.

<figure>
<img src="../webapp_engine/static/screenshot_18.jpg" alt="Community intersection">
<figcaption><em>Community intersection.</em></figcaption>
</figure>
<br>

This is the per-pair, per-community companion to the whole-graph agreement scores in the **Partition comparison** matrices higher up the same page (ARI / AMI / NMI / VI; see [Partition comparison matrices](whole-network-statistics.md#partition-comparison-matrices-ari-ami-nmi-vi)): where those give a single number for how well two partitions agree, the Sankey shows *where* they agree and where they diverge. The year selector reuses the timeline snapshots (when the export was built with `--timeline-step year`), so you can inspect a single year in isolation.

**In practice:** intersect an algorithmic strategy against a manual label group (e.g. *Leiden × Organisation*) to see, community by community, which detected clusters line up with which organisations and which cut across them — a single fat ribbon means the detected community *is* that organisation; a box fanning into several ribbons means the algorithm split (or merged) what the labels treat as one bloc. Intersecting two algorithms (e.g. *Leiden × Louvain*) localises exactly which communities are stable across methods and which are the source of any disagreement the summary indices report.

---

## Community flow across years

When the export was built with a timeline (`--timeline-step`: years, quarters or months, sliding windows included; see [Workflow § Timeline export](workflow.md#timeline-see-how-the-network-changed-over-time)), the community table's full-range (**All**) view shows, beneath each strategy's table, a **Community flow** alluvial diagram (Rosvall & Bergstrom 2010) — one column per period (the text below says *year*), that period's communities stacked as boxes, and ribbons carrying the channels that moved from one year's community into the next. Ribbon thickness is proportional to the number of channels; hovering a ribbon or box gives the exact count, and **clicking a ribbon lists the channels travelling along that flow** beneath the diagram as channel cards in the `/channels/` layout.

<figure>
<img src="../webapp_engine/static/screenshot_17.jpg" alt="Community flow across years">
<figcaption><em>Community flow across years with `LEIDEN_TEMPORAL`.</em></figcaption>
</figure>
<br>

**Read continuity from the ribbons, not the colours.** Each year is partitioned *independently*, so a community's label, colour, and position carry no meaning across years — "community 3" in 2021 has nothing to do with "community 3" in 2022. The one exception is [`LEIDEN_TEMPORAL`](#leiden-temporal), whose whole point is a shared id space: for that strategy the labels and colours *are* stable across years, and its alluvial reads as the evolution of persistent communities. For every other strategy, what is meaningful is how a year's box flows into the next:

- **One thick ribbon** leaving a box → that cohort stayed together (whatever it was re-labelled). The community persisted.
- **A box fanning into several ribbons** → the community fragmented; its members dispersed into different clusters the following year.
- **Several ribbons converging on one box** → previously separate cohorts merged.
- **A box taller than the ribbons touching it** → churn: the unfilled part is channels that were not in the adjacent year's graph (they entered, left, or fell outside the in-target set that year). Ribbons stack from the top of each box, so this slack sits at the bottom.

Box colours come from each year's own community palette; a ribbon takes its **source** community's colour, so you can follow where one community's members disperse to. Communities within a column are ordered (and ribbons stacked) to minimise crossings, so straighter, more horizontal bands indicate a more stable partition over time. A year in which the strategy produced no communities is omitted, and the diagram is drawn only for strategies present in at least two timeline years. The channels that are alone in their group are drawn as one band, *Single channels*, and those without a tie as another: neither is a community. With sliding windows consecutive columns share most of their messages, so part of the continuity between them is built in, and the page says so.

**Reference:** Rosvall, M. & Bergstrom, C.T. (2010) "Mapping change in large networks." *PLoS ONE* 5(1), e8694. [doi:10.1371/journal.pone.0008694](https://doi.org/10.1371/journal.pone.0008694) — the alluvial diagram of how the modules of a network change from one period to the next.

**In practice:** a strategy whose alluvial is mostly straight, thick bands describes a stable community structure — the same blocs persist year over year. Heavy criss-crossing and fragmentation means the partition is volatile: either the underlying network is genuinely reorganising, or the strategy is resolution-sensitive on this data (compare against a steadier strategy, or against [Leiden CPM](#leiden-cpm) at a coarser resolution). Manual label-group partitions (e.g. an organisation axis) should flow almost perfectly straight — visible turbulence there points to channels whose labels changed over the period.

---

## Choosing a strategy

| Research goal | Recommended strategy |
| :------------ | :------------------- |
| Use your own domain knowledge as the baseline | `LABELGROUP<id>` |
| Find all community structure, no prior knowledge | `LEIDEN` or `LEIDEN_DIRECTED` |
| Direction of citation matters | `SBM` (and `LEIDEN_DIRECTED` as a sensitivity check) |
| Find the ideological core vs. periphery | `KCORE` |
| Group channels by structural *role* (incl. source/amplifier, non-cohesive groups) | `SBM` |
| Cohesive communities with statistical support (publishable boundaries) | `SBM_ASSORTATIVE` |
| Track communities across periods with stable identities | `LEIDEN_TEMPORAL` (+ `--timeline-step`, no window) |
| Probe at multiple granularities | `LEIDEN` + `LEIDEN_CPM` (γ = network density) + `LEIDEN_CPM(resolution=…)` at a few explicit γ around it |
| Reproduce / compare against an older study's classic modularity baseline | `LOUVAIN` (prefer `LEIDEN` for new work) |
| One robust partition where the methods agree | `CONSENSUS` (with at least two of the strategies it reads: not `KCORE`, `SBM` or `LEIDEN_TEMPORAL`) |
| Compare algorithms for robustness | `ALL` + `--consensus-matrix` |
| Keep incidental one-off forwards out of the communities | any of the above + `--community-backbone-alpha 0.05` |

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
