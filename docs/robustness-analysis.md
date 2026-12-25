# Robustness analysis

A *robustness analysis* asks: **how well does this network hold up when channels start disappearing?** Telegram channels go silent for many reasons — platform moderation, legal pressure, voluntary shutdown, sheer inactivity — and the consequences are very uneven. Losing a peripheral amplifier costs the ecosystem almost nothing; losing a hub or a bridge between communities can fragment the citation web across half the network.

Pulpit's robustness analysis turns this intuition into measurable curves and a single score per attack strategy, with a statistical sanity check against a randomised version of the same network. The whole battery runs on the directed citation graph that the rest of `structural_analysis` already builds, so no extra crawl is needed.

Enable with `--robustness` on `structural_analysis` (off by default; see [Workflow § Robustness](workflow.md#robustness-resistance-to-node-removal) for the CLI block and [Configuration § Robustness](configuration.md#robustness) for the `[robustness]` section in `.operations-structural`).

---

## Quick reference

| Metric / output | What it surfaces |
| :-------------- | :--------------- |
| `R_wcc`, `R_scc`, `R_reach`, `R_strength` | Four robustness indices per attack strategy: the smaller R is, the faster the network fragments under that attack |
| `f_c` (5% threshold) | Fraction of channels that would have to disappear before the residual network collapses below 5% of its initial size |
| `R` z-score + empirical p/q vs null | How extreme the observed R is compared to networks with the *same in/out degrees and the same weights, channel by channel,* but randomised wiring — the p column makes the K-draw resolution explicit, the q column BH-corrects across the whole strategy×metric grid |
| Weighted efficiency curve `E(f)` | How closely what is left stays tied as the attack proceeds, over the pairs of the intact network — weighted damage the size curves can miss |
| Intra/inter community survival | Does the attack strip the bridges between communities first (decoupling), or the ties within them first (eroding cohesion)? |
| Ban-wave scenarios | Residual network after removing each whole community/label block in one step, vs removing the same number of channels at random |
| Ban-replay validation | For each year with recorded closures: predicted residual (remove the channels that actually vanished from the prior-year graph) vs the observed next-year structure — the out-of-sample check |
| Backbone α-sensitivity | R recomputed across several disparity-filter α thresholds, so you can tell a real vulnerability ranking from a backbone artefact |

---

## The backbone (disparity filter)

*Before any attack runs, Pulpit can prune edges that carry no meaningful weight — what's left is the structural skeleton of the citation network.*

The filter tests each tie against the null hypothesis that a channel spreads its weight uniformly across its ties, and it tests it twice: at the citing channel's end, among the ties that channel sends, and at the cited channel's end, among the ties it receives. A tie of weight w, one of k ties of total weight s at that end, scores (1 − w/s)^(k−1), the chance of so large a share under the null. It survives when the score at either end is below the threshold (Serrano et al. keep an edge that is significant for at least one of its two nodes), so a tie that is a small part of what a prolific channel sends is still kept when it is a large part of what the other channel receives, and the reverse; the rest are pruned. The threshold is set with `--robustness-alpha` (default `0.05`); pass `0` to skip the filter and attack the full graph.

A channel all of whose ties are pruned stays in the backbone, without a tie: it is still one of the N channels the curves and the removal orders count, so on a sparse backbone the weak component starts below 1 and part of a random failure falls on channels that hold nothing. The same goes for dead leaves and environment channels when they are in the graph.

**References:** Serrano, M. Á., Boguñá, M. & Vespignani, A. (2009) "Extracting the multiscale backbone of complex weighted networks." *PNAS* 106(16):6483–6488. [doi:10.1073/pnas.0808904106](https://doi.org/10.1073/pnas.0808904106). The filter judges a tie against its own two ends; two later filters judge it otherwise, and a result that rests on the backbone is worth a thought about them: Radicchi, F., Ramasco, J.J. & Fortunato, S. (2011) "Information filtering in complex weighted networks." *Physical Review E* 83, 046101. [doi:10.1103/PhysRevE.83.046101](https://doi.org/10.1103/PhysRevE.83.046101) — a null for the whole network, keeping its weight distribution and its topology; Coscia, M. & Neffke, F.M.H. (2017) "Network backboning with noisy data." *2017 IEEE 33rd International Conference on Data Engineering (ICDE)*, 425–436. [doi:10.1109/ICDE.2017.100](https://doi.org/10.1109/ICDE.2017.100).

**In practice:** real Telegram networks are noisy. A channel that occasionally forwards from hundreds of marginal sources looks structurally identical to a channel that forwards from three core sources if you don't account for weight. The disparity filter discards the long tail of casual citations and keeps only the "load-bearing" edges, so the attack analysis answers *"what fails if we knock out the structurally important channels?"* rather than *"what fails if we knock out the most-frequently-mentioned channel by raw count?"*.

**Example.** In a ~700-node nationalist Telegram network with ~9 000 weighted edges, α=0.05 typically retains roughly 1 500 edges (around 15–20% of the original). The pruned edges are almost all very low-weight: occasional cross-mentions that don't represent a genuine propagation relationship. The 1 500 surviving edges are the structural skeleton that the attack analysis actually works on.

Channels with a single edge in a given direction always keep that edge — there is no statistical test to perform on a one-element distribution, and discarding it would needlessly isolate the channel. This is Pulpit's own variant of the filter: Serrano et al. keep such a tie only when it passes the test at its *other* end (their footnote 1), so their backbone is smaller. `--backbone-single-ties test` (panel *Single ties in the backbone → Tested at the other end*; `[computation].backbone_single_ties`) applies their rule, to this backbone and to the [community backbone](community-detection.md#detection-on-a-noise-filtered-backbone); the default, `keep`, never cuts off a channel the data tie to the network.

How much the two differ depends on how many ties hang from a channel with no other. On a real corpus of 395 channels and 7,799 ties the backbones at α = 0.05 held 1,162 ties and 1,136: 26 ties, 2%. The robustness battery read much the same on both — the largest shift in R 0.05, the attacks in the same order by R on the weak component and on reach (two close ones changed places on the other two metrics), and every z-score of 2 or more on the same side of zero, though of another size (the random-failure WCC curve read −16.0 standard deviations against random networks under `keep` and −10.6 under `test`: the 26 ties attach channels that fall off the component at once without them). On sparse synthetic graphs, where most channels have a single tie in one direction, the paper's backbone is several times smaller. If a result of yours rests on the backbone, run both and say whether it holds.

**Uniform weights skip the filter.** When every edge carries the same weight — `--edge-weight-strategy NONE`, or a `TOTAL` graph whose ties are all single citations — the test has nothing to measure: each edge of a channel with `k` ties scores α = (1 − 1/k)^(k−1), which is at least 1/e ≈ 0.37 for every `k ≥ 2`, so any α below 0.37 would keep only the edges of single-tie channels and hollow the graph out for purely combinatorial reasons (a 300-node, 2 700-edge uniform graph goes to zero edges at α = 0.05). Pulpit therefore logs a warning and runs on the full graph instead; `robustness.json` records it as `graph.filter_skipped = "uniform_weights"` (with `filtered: false`). The same rule applies to the [community backbone](community-detection.md) (`--community-backbone-alpha`). Pick a weighted strategy (`TOTAL`, `PARTIAL_*`) when you want a backbone.

---

## Attack strategies

Thirteen strategies are available, partitioned into *static* (rank the channels once and remove them in that fixed order) and *dynamic* (recompute the ranking after every deletion — `_dyn` suffix). Pick any subset with `--robustness-strategies` (default: `random`, `in_strength`, `out_strength`, `pagerank`, `betweenness`); at least one must be selected.

The strategies are described in detail below — they cover six "what makes a channel critical?" axes (random / degree / prestige / bridges / dismantling / visibility); see [Network measures](network-measures.md) for the underlying definitions.

| Strategy | Mode | What it models |
| :------- | :--- | :------------- |
| `random` | static (mean of `--robustness-runs`) | Indiscriminate channel loss — the baseline that targeted attacks should look much worse than |
| `in_strength` | static | "Take down everything that's heavily cited" — moderation aimed at popular destinations |
| `out_strength` | static | "Take down everything that cites heavily" — moderation aimed at aggregators (a reading that needs `TOTAL` weights: see below) |
| `pagerank` | static | "Take down the highest-prestige channels" — moderation aware of inherited prestige |
| `betweenness` | static | "Take down the bridges" — moderation aimed at the channels whose removal cuts the network apart |
| `collective_influence` | static | "Take down a near-optimal dismantling set" — an attacker who aims at the channels whose removal fragments the network fastest |
| `subscribers` | static | "Take down the biggest audiences" — moderation as it actually happens, targeting visibility |
| `in_strength_dyn` / `out_strength_dyn` | dynamic | Degree-based attacks with cascade awareness — re-rank after every removal |
| `pagerank_dyn` | dynamic | Prestige attack with cascade awareness |
| `betweenness_dyn` | dynamic | Bridge attack with cascade awareness — the most destructive order on most of the networks Holme et al. compared, and by far the costliest |
| `collective_influence_dyn` | dynamic | The canonical adaptive Collective-Influence algorithm — remove the top-CI node, rescore, repeat |
| `fragmentation_dyn` | dynamic | Greedy key-player dismantling — repeatedly remove the channel whose deletion most shatters the network |

The whole point of running multiple strategies is comparison. If they all produce similar R values, the network has no specific weak class of channels — it is *homogeneously* resilient or fragile. If one strategy gives a much lower R than the others, you have found the network's specific vulnerability: an attacker following that strategy would do disproportionate damage.

### Random failure

*The baseline. Indiscriminate channel loss — what every targeted attack is compared against.*

For each random run Pulpit shuffles the channel list and removes channels in that order. The full attack curve is averaged over `--robustness-runs` independent runs (default 100) to smooth out the noise.

**In practice:** random failure is the comparator, not the result. A network that survives random failure but collapses under PageRank attack has a small number of critical channels; a network whose targeted-attack R is barely below random has structural resilience because importance is *distributed* rather than concentrated.

**Example.** A loosely federated network of regional channels might lose 30% of its nodes to random failure and still keep 60% connected. The same network under PageRank attack might lose only 8% of its nodes before fragmenting — revealing that a small handful of channels were carrying the connectivity.

### Degree-based attacks (`in_strength`, `out_strength`)

*Target the most-cited or most-citing channels first.*

`in_strength` ranks channels by the total weight of incoming edges; `out_strength` by the total weight of outgoing edges. Both are weighted: a channel cited 100 times with weight 0.1 ranks above one cited 5 times with weight 1.

**Reference:** Albert, R., Jeong, H. & Barabási, A.-L. (2000) "Error and attack tolerance of complex networks." *Nature* 406(6794). [doi:10.1038/35019019](https://doi.org/10.1038/35019019); Holme, P. et al. (2002) "Attack vulnerability of complex networks." *Phys. Rev. E* 65(5). [doi:10.1103/PhysRevE.65.056109](https://doi.org/10.1103/PhysRevE.65.056109)

**In practice:** these are stand-ins for "most popular destination" and "most active aggregator", the second under `--edge-weight-strategy TOTAL` only. Under the default `PARTIAL_REFERENCES`, and under `PARTIAL_MESSAGES`, a tie weighs a share of the citing channel's own messages, so a channel's out-strength does not grow with how much it cites: it is the part of its citing that lands on the ties attacked, at most about 1 on the full graph, and on the backbone highest for the channels that concentrate on a few sources. In-strength adds up shares across the citing channels and keeps its reading under every strategy. Out-strength attacks tend to be less destructive than in-strength on Telegram ecosystems because aggregators are usually replaceable; in-strength attacks remove the channels that everyone forwards.

**Example.** On a `TOTAL` graph a daily-digest aggregator might rank top under out-strength: it forwards from twenty sources each day, accumulating a high outgoing weight. Removing it under out-strength attack costs the network those twenty outgoing pointers, but the source channels themselves stay. Under in-strength the same network's top target might be a respected commentator that twenty channels forward from — removing it severs the relationship the aggregator and its siblings all depended on.

### Prestige attack (`pagerank`)

*Target the channels that the network's own key players treat as authoritative.*

Uses the same PageRank logic described in [Network measures § PageRank](network-measures.md#pagerank): a high-PageRank channel is one that is forwarded by other high-PageRank channels — prestige flows recursively through the citation graph. The order is not the channel table's PageRank column, though: it is computed on the backbone, self-citations are kept when `--self-references` has them in the graph, and should the iteration fail on what is left of the network the channels are ordered by in-strength for that step.

**In practice:** removing a high-PageRank channel strips the network of an *ideological anchor*, a channel whose narratives are picked up and re-amplified. This is different from in-strength: a channel with high in-strength but low PageRank is cited by many *small* peripheral accounts; a channel with high PageRank is cited by other influential channels. The PageRank attack damages the *prestige-distribution structure* of the network, not just the raw citation count.

**Example.** A nationalist commentator whose posts are routinely reposted by the three most-followed party-aligned channels might have a modest in-strength (only three forwarders) but very high PageRank (because those three forwarders are themselves prestigious). PageRank attack removes it first; in-strength attack might leave it untouched until much later.

### Bridge attack (`betweenness`)

*Target the channels sitting on the most weighted shortest paths between other channels — the cut positions of the citation web.*

Channels are ranked by directed betweenness centrality (Freeman 1977) with edge distance `1/w`, so heavily weighted citation ties count as short distances. A high-betweenness channel is one that many of the network's strongest indirect connections run through — remove it and channels that were joined through it fall apart.

**References:** Freeman, L. C. (1977) "A set of measures of centrality based on betweenness." *Sociometry* 40(1). [doi:10.2307/3033543](https://doi.org/10.2307/3033543) — betweenness, there for undirected and unweighted graphs; Brandes, U. (2001) "A faster algorithm for betweenness centrality." *Journal of Mathematical Sociology* 25(2):163–177. [doi:10.1080/0022250X.2001.9990249](https://doi.org/10.1080/0022250X.2001.9990249) — the algorithm, run here on the directed graph; Opsahl, T., Agneessens, F. & Skvoretz, J. (2010) "Node centrality in weighted networks: Generalizing degree and shortest paths." *Social Networks* 32(3):245–251. [doi:10.1016/j.socnet.2010.03.006](https://doi.org/10.1016/j.socnet.2010.03.006) — a strong tie as a short step, the distance 1/weight used here; Holme, P. et al. (2002), cited above, who found *recalculated betweenness* to be the most destructive attack strategy on most topologies.

**In practice:** this is the canonical fragmentation attack, and the one that most directly targets the *brokers* of an ecosystem — the channels bridging otherwise-separate milieus (party-aligned, neo-fascist, conspiracist clusters). A hub can be structurally redundant (its neighbours also cite each other); a bridge by definition is not. Networks whose betweenness-attack R is far below their degree-attack R are held together by a small set of brokers rather than by their hubs.

**Interpretation guardrail (one-degree):** Pulpit's measure catalogue deliberately excludes betweenness as a *per-channel score* — under [one-degree attribution](network-measures.md#what-this-catalogue-covers), multi-hop paths carry no content flow, so "this channel brokers information between A and B" is not a claim the data can support. The attack strategy makes no such claim. It uses betweenness purely as a *topological cut heuristic* — a way of ordering removals — and the result is judged solely by what happens to the S(f) curves, which measure the recorded citation web's connectivity (the same epistemic status as the REACH metric). Read "high betweenness" here as "removing this channel disconnects the recorded structure fastest", never as "content flows through this channel".

**Example.** In a coalition network where the nationalist and the conspiracist camps share only three channels that both sides cite, those three channels top the betweenness ranking even if their degree and PageRank are unremarkable. A betweenness attack removes them first and splits the recorded web into two components within a handful of removals — something the in-strength attack, busy with each camp's internal hubs, might not achieve until much later.

### Dismantling attacks (`collective_influence`, `fragmentation_dyn`)

*Target a near-optimal removal set — the worst case a structural attacker could achieve.*

Every strategy above ranks channels by a *single score* (a degree, a prestige, a cut position). Because they are heuristics, "R under the best of them" only tells you the network is *at least this vulnerable* — it bounds the worst case from **above**. The dismantling strategies are heuristics too, and bound it from the same side: the R of any removal order is at least that of the most damaging order there is, and nothing here bounds the worst case from below. What sets them apart is their aim: they approximate the *smallest set of channels whose removal fragments the network* directly, and so usually come closer to the worst case than a single score does. Both read the undirected, unweighted projection of the graph attacked — a tie in either direction joins two channels, whatever its weight — where the strength, PageRank and betweenness orders read direction and weight.

- **`collective_influence`** ranks each channel by its Collective Influence, `CI_ℓ(i) = (k_i − 1) · Σ_{j on the frontier of the radius-ℓ ball} (k_j − 1)` (ball radius ℓ = 2, a fixed value: Morone & Makse find the result settled from ℓ = 3–4, and 2 is the cheaper approximation). A channel scores high when it has many connections *and* sits amid other well-connected channels — the signature of a node holding a whole region together. This is the optimal-percolation heuristic of Morone & Makse (2015): minimising the largest surviving component is equivalent to finding the minimal set of these high-CI nodes. The static variant applies the one-shot ranking; **`collective_influence_dyn`** is the canonical adaptive algorithm (remove the top-CI channel, recompute, repeat) and is the single strongest dismantling order Pulpit ships.
  The score is zero for a channel with nothing connected two steps away — the centre of a star, whose neighbours cite nobody else —, and on a network of a few hundred channels every score reaches zero long before the channels run out: on a real corpus and on its yearly networks after about a fifth of them were removed (18 to 23%), with a weak component of 2 to 7% of the channels still holding, on either side of the 5% at which the critical share is read (in the smallest network, of 24 channels, at the first removal, a quarter of them still holding). Channels with the same score are therefore ordered by the score at radius 1, then by their number of neighbours, and only then by their id (Pulpit's own rule; the paper's networks are large enough for the ties not to matter). Ordered by id alone, as until 0.31, most of the removal order was arbitrary: on that corpus the adaptive attack's critical share read 0.47 to 0.57 in three of the yearly networks where it is 0.19 to 0.21 (the earlier order as the code of that release gave it, read from the repository's history).
- **`fragmentation_dyn`** greedily maximises Borgatti's (2006) key-player fragmentation objective: at each step it removes the channel whose deletion most reduces network cohesion (it shatters components into small pieces, targeting articulation points directly). It is inherently adaptive — there is no static variant, because before any removal almost every channel has the same marginal fragmentation effect. Ties are frequent here too (every channel of a component without a cut point scores the same) and this strategy has no rule for them beyond the channel's id, read as text: within a tie its order is arbitrary, as it is among the channels a single score leaves at zero under the other strategies.

**References:** Morone, F. & Makse, H. A. (2015) "Influence maximization in complex networks through optimal percolation." *Nature* 524(7563). [doi:10.1038/nature14604](https://doi.org/10.1038/nature14604); Borgatti, S. P. (2006) "Identifying sets of key players in a social network." *Computational & Mathematical Organization Theory* 12(1). [doi:10.1007/s10588-006-7084-x](https://doi.org/10.1007/s10588-006-7084-x); Braunstein, A., Dall'Asta, L., Semerjian, G. & Zdeborová, L. (2016) "Network dismantling." *PNAS* 113(44):12368–12373. [doi:10.1073/pnas.1605083113](https://doi.org/10.1073/pnas.1605083113) — dismantling as a problem of its own, with an algorithm reported to beat the earlier heuristics by a large margin: neither strategy here is the optimum, and the best dismantling set "cannot be viewed as a collection of individually well-performing nodes". The key-player framing is the network-science lineage counter-extremism analysts already use (Everton, S. F. (2012) *Disrupting Dark Networks*, Cambridge University Press).

**Interpretation guardrail (one-degree):** both dismantling strategies use multi-hop topology, which Pulpit's per-channel measure catalogue excludes under [one-degree attribution](network-measures.md#what-this-catalogue-covers). They are exempt for the same reason `betweenness` is: an attack *order* makes no per-channel content-flow claim — it is judged only by its effect on the S(f) curves. Read "high CI" as "removing this channel fragments the recorded structure fastest", never as "content flows through this channel".

**In practice:** the gap between the dismantling R and the best single-score R is itself a finding. If `pagerank` already gets close to `collective_influence_dyn`, then targeting prestige is nearly optimal — a moderator does not need a graph algorithm, the obvious hit list works. If the dismantling R is far lower, the network's true fragility is hidden from any simple ranking: it takes a coordinated set, not the individually-important channels, to break it.

**Example.** A network with three mid-degree channels that each bridge a different pair of clusters might leave every single-score attack unimpressed (none of the three is a top hub or top bridge alone), yet `collective_influence_dyn` removes exactly those three first and fragments the network in three steps — the coordinated-set vulnerability the one-at-a-time rankings each miss.

### Visibility attack (`subscribers`)

*Target the biggest audiences first — moderation as it actually happens.*

Channels are ranked by their Telegram member count (`participants_count`), highest first; channels whose member count is unknown are removed last. This is the only strategy that ranks on *metadata* rather than network structure.

**Reference:** Rogers, R. (2020) "Deplatforming: Following extreme Internet celebrities to Telegram and alternative social media." *European Journal of Communication* 35(3). [doi:10.1177/0267323120922066](https://doi.org/10.1177/0267323120922066)

**In practice:** real deplatforming does not follow PageRank. Platforms and regulators target the channels that are *visible* — large subscriber counts, media attention, legal exposure. The subscribers attack simulates that pressure, and the gap between its R and the structural attacks' R is itself a finding: it measures how much of the network's structural load is carried by channels that visibility-driven moderation would *not* prioritise. A network whose subscribers-attack R is close to random while its PageRank-attack R is far lower is one where realistic moderation pressure would be structurally ineffective.

**Example.** A monitoring project finds `R_wcc(subscribers) = 0.41` against `R_wcc(random) = 0.45` and `R_wcc(pagerank) = 0.18`. Interpretation: banning the biggest channels barely beats banning channels at random, because the network's connectivity is carried by mid-sized, low-visibility prestige anchors — the ecosystem is structurally robust to exactly the kind of moderation it is most likely to face.

### Dynamic variants (`*_dyn`)

*The same attacks, but with the ranking recomputed on the residual network after every removal — so cascading effects shape the order of subsequent deletions.*

Static attacks rank once and remove in that fixed order; dynamic attacks ask, after every removal, *who is the most critical now?* This matters because the structurally-second-most-important channel before any removal might become the most-important after the first one is gone — especially under PageRank, where prestige redistributes through the residual.

Pulpit ships six dynamic variants: `in_strength_dyn`, `out_strength_dyn`, `pagerank_dyn`, `betweenness_dyn`, `collective_influence_dyn`, and `fragmentation_dyn` (the last is dynamic-only). Pick whichever ones you want via `--robustness-strategies`. (`subscribers` has no dynamic variant: audience size is a node property, so re-ranking after each removal would reproduce the static order.)

**In practice:** dynamic attacks are usually strictly more destructive than their static counterparts because they adapt to the network's response. Use them when you want the worst-case scenario, not the average. The cost is real: `O(N · (N+m))` for degree, `O(N · power-iteration)` for PageRank, and `O(N · (Nm + N² log N))` for betweenness — a full Brandes pass per removal. On a 1 000-node graph with 10 000 edges expect minutes for the degree/PageRank dyn variants and considerably longer for `betweenness_dyn`.

**Example.** Under static PageRank the first ten removals are the ten highest-PageRank channels at q=0. Under `pagerank_dyn`, after removing #1 PageRank is recomputed: the original #2 might or might not still be #2 (it might have inherited prestige from the removed #1, or lost prestige if its incoming edges came from it). Networks where dynamic gives a much lower R than static are ones whose importance distribution is *fragile* — knocking out one channel makes its neighbours suddenly critical.

---

## Four "size" metrics

The R-index is computed four times per attack strategy, each tracking a different definition of *"how much network is left"* after each removal.

### `R_wcc` — weakly connected component

*The most permissive measure. An edge in either direction is enough to keep two channels "connected".*

After each removal, Pulpit asks: how many channels remain in the largest weakly connected component? Direction is ignored — if A → B exists, A and B are connected whether or not B → A also exists.

**In practice:** `R_wcc` is the right metric for *"is the network still in one piece at all?"*. A low `R_wcc` means the attack is shattering the network into disconnected fragments.

**Example.** In a directed star (one central channel that every other channel cites), `R_wcc` for a centre-first attack drops to 1/N immediately on step 1 — removing the centre leaves every leaf isolated. Centre-last gives a smooth linear decay.

### `R_scc` — strongly connected component

*The strictest measure. Both A → B and B → A reachability are required for two channels to be "connected".*

A strongly connected component is a group of channels that all ultimately cite each other in a closed loop. `R_scc` tracks how much of the network's mutually-reinforcing core survives the attack.

**In practice:** `R_scc` is meaningful when the network has a non-trivial core — an "echo chamber" or "coordinated nucleus" of channels that cite each other along closed citation cycles, like the tight nucleus surfaced by the [K-core](community-detection.md#k-core) partition. On sparse trees or one-way fan-out structures, `R_scc` will be near zero from `q=0` and won't tell you much. Use `R_wcc` or `R_reach` for those.

**Example.** In a coordinated disinformation network where 8 channels repost each other in a cycle (the SCC), `R_scc` drops sharply the moment the first of those 8 is removed — the cycle breaks into chains and no SCC larger than 1 remains. The network's overall directed connectivity might decay more gradually, which is why `R_scc` is compared against `R_wcc` and `R_reach`.

### `R_reach` — directed reachability

*The fraction of ordered channel pairs (A, B) such that A can still reach B by following citation direction.*

This is the metric most sensitive to the directed architecture: it counts how many ordered pairs are still joined by an unbroken directed chain of citations. Read it as surviving *connectivity of the citation web* — under one-degree attribution a directed path certifies recorded structure, not a route content takes (see [Measures → what this catalogue covers](network-measures.md#what-this-catalogue-covers)).

**In practice:** `R_reach` answers *"how much of the network's directed connectivity survives?"* — the share of ordered channel pairs still joined by the citation web. On graphs above `--robustness-sample` nodes (default 500), Pulpit estimates the reachable-pair count from a uniform random sample of `--robustness-sample` sources drawn fresh at every step; smaller graphs use exact computation, and so does a large one once the removals have left it with no more channels than the sample.

**Example.** Many amplifiers cite one relay channel and the relay cites many sources, so every amplifier reaches every source through it; a few amplifiers also cite a source directly. Removing the relay takes away almost all of those reachable pairs in a single step, and `R_reach` falls with them — while `R_wcc` still looks healthy, because the few direct citations keep the two sides in one piece in undirected terms. (In a pure star nothing holds the leaves together once the centre is gone, and the two metrics fall at once, as in the `R_wcc` example above.)

### `R_strength` — surviving citation weight

*The weighted metric. The share of the network's total citation weight still carried inside the heaviest surviving component.*

The three metrics above count nodes and node pairs — they are blind to edge weights, so an attack that leaves the component *large* but guts the citation weight it carries looks harmless to them. `R_strength` closes that gap: after each removal it sums the edge weights inside the heaviest residual weakly-connected component and divides by the graph's original total weight. This is the strength still carried by the largest connected component, the integrity measure of Dall'Asta et al. (2006) for weighted networks. The point it serves is Bellingeri & Cassi's (2018): on real weighted networks, unweighted largest-component curves systematically *understate* attack damage.

**References:** Dall'Asta, L., Barrat, A., Barthélemy, M. & Vespignani, A. (2006) "Vulnerability of weighted networks." *Journal of Statistical Mechanics* P04006. [doi:10.1088/1742-5468/2006/04/P04006](https://doi.org/10.1088/1742-5468/2006/04/P04006); Bellingeri, M. & Cassi, D. (2018) "Robustness of weighted networks." *Physica A* 489. [doi:10.1016/j.physa.2017.07.020](https://doi.org/10.1016/j.physa.2017.07.020)

**In practice:** compare `S_strength(f)` against `S_wcc(f)` for the same attack. When the strength curve falls much faster, the attack is stripping the load-bearing citation relationships while the component's node count stays up — the network is still "in one piece" but the piece is hollow.

**Example.** A network where five channels carry 80% of all citation weight inside one big component: an in-strength attack removes those five first. `S_wcc(5/N)` barely moves (the component loses five nodes), but `S_strength(5/N)` collapses below 0.2 — the residual network is a large, weakly knit shell.

### The weighted efficiency curve `E(f)`

Alongside the four size curves, Pulpit samples the **weighted global efficiency** (Latora & Marchiori 2001) of the residual network along each attack: the mean, over every ordered pair of channels of the intact network, of the inverse weighted distance from one to the other, with edge distance `1/w`; a pair no directed path joins counts 0, which is what lets efficiency be read on a network that falls apart where the mean distance cannot (Crucitti et al. 2003), and so does every pair with a removed channel (Pulpit's choice of divisor: the paper does not say which network's pairs it divides by once channels are removed). Efficiency weighs *how closely* what is left is tied rather than how many channels remain — the weighted functioning measure Bellingeri & Cassi (2018) set beside the size curves —, so it can collapse while every size curve still looks healthy, and it can only fall along an attack. Until 0.31 the mean was taken inside the largest strongly connected group, over that group's own pairs: it then *rose* whenever an attack cut the group down to a few tightly tied channels, and on a real corpus the curve of every targeted attack did — under the betweenness attack from 0.13 to 6.9 with 45% of the channels removed, when two channels were left in the group. Over the intact network's pairs the same curves separate the attacks: with 5% of the channels removed the efficiency had lost 17% under random failure, 61% under the betweenness attack and 76% under the adaptive Collective Influence one.

Each efficiency evaluation costs an all-pairs shortest-path pass, so the curve is sampled on a coarse grid (21 evaluation points across the attack) rather than per removal, computed on the observed backbone only (no null band), and the `random` strategy's curve is averaged over at most 10 of its orders. The `q = 0` point is the baseline efficiency reported in the page header: that of the intact network the attacks run on (the backbone), weighted, so not the unweighted *Global efficiency* of the network statistics table. Like the baseline, it is a *relative* indicator — compare pre/post attack and across strategies, not across differently weighted networks.

**References:** Latora, V. & Marchiori, M. (2001) "Efficient behavior of small-world networks." *Physical Review Letters* 87(19):198701. [doi:10.1103/PhysRevLett.87.198701](https://doi.org/10.1103/PhysRevLett.87.198701); Crucitti, P., Latora, V., Marchiori, M. & Rapisarda, A. (2003) "Efficiency of scale-free networks: error and attack tolerance." *Physica A* 320:622–642. [doi:10.1016/S0378-4371(02)01545-5](https://doi.org/10.1016/S0378-4371(02)01545-5)

---

## The R-index and the critical threshold

For every attack strategy and every size metric Pulpit records the residual size `S(q)` after `q = 0, 1, …, N` removals — that's the *curve* you see plotted in `robustness_table.html`. The R-index compresses the whole curve into one number:

> **R = (1/N) · Σ_{q=1..N} S(q)**

— the average residual size across the entire attack.

**Reference:** Schneider, C. M., Moreira, A. A., Andrade, J. S., Havlin, S. & Herrmann, H. J. (2011) "Mitigation of malicious attacks on networks." *PNAS* 108(10). [doi:10.1073/pnas.1009440108](https://doi.org/10.1073/pnas.1009440108) — the index R. Bellingeri, M., Cassi, D. & Vincenzi, S. (2014) "Efficiency of attack strategies on complex model and real-world networks." *Physica A* 414. [doi:10.1016/j.physa.2014.06.079](https://doi.org/10.1016/j.physa.2014.06.079) — attack orders compared, computed once or again after every removal, by the size of the largest component along the way; it does not use R. The references for the critical fraction: Cohen, R., Erez, K., ben-Avraham, D. & Havlin, S. (2000) "Resilience of the Internet to random breakdowns." *Physical Review Letters* 85(21):4626–4628. [doi:10.1103/PhysRevLett.85.4626](https://doi.org/10.1103/PhysRevLett.85.4626); Cohen, R., Erez, K., ben-Avraham, D. & Havlin, S. (2001) "Breakdown of the Internet under intentional attack." *Physical Review Letters* 86(16):3682–3685. [doi:10.1103/PhysRevLett.86.3682](https://doi.org/10.1103/PhysRevLett.86.3682); Callaway, D.S., Newman, M.E.J., Strogatz, S.H. & Watts, D.J. (2000) "Network robustness and fragility: Percolation on random graphs." *Physical Review Letters* 85(25):5468–5471. [doi:10.1103/PhysRevLett.85.5468](https://doi.org/10.1103/PhysRevLett.85.5468)

Range and rough interpretation:
- **R near 0** (1/N at the lowest) — immediate collapse (e.g. the centre of a star removed on the first step)
- **R = 0.5** — the ceiling, not the midpoint: a network that stays whole until its last channel, since the residual can never hold more than the channels left (a complete graph gives (N − 1)/2N; Schneider et al.: "between 1/N and 0.5"). This holds for `R_wcc` and `R_scc`; for `R_reach`, and for `R_strength` when the ties weigh alike, the ceiling is about 1/3, because pairs and weight are lost faster than channels. `R_strength` alone can pass 0.5, when the weight sits on the channels removed last.
- Read a value against that ceiling: `R_wcc = 0.45` is nine tenths of it.

The diagnostic of interest is `R_observed < R_random`. When a targeted strategy (PageRank, in-strength) gives a much lower R than random, the network has identifiable critical channels. When all targeted strategies give R values close to random, the network is *homogeneous* — no single class of channels is uniquely critical.

**In practice:** read the per-(strategy, metric) cells in the summary table top-to-bottom. The strategy with the *lowest* R is the one this particular network is most vulnerable to. If PageRank attack and in-strength attack both score very low, the same channels are both prestige-anchors *and* the most-cited destinations (a common signature of tightly-coordinated propaganda networks). If only in-strength scores low, the prestige is widely distributed but the raw citation structure is brittle.

**Example.** A research group monitoring a far-right ecosystem might find `R_wcc(random) = 0.45`, `R_wcc(pagerank) = 0.18`, `R_wcc(in_strength) = 0.42`. Interpretation: the network's resilience to *random* attrition is high (0.45 of a possible 0.5); it is not particularly sensitive to removing the most-cited destinations (in-strength R is barely below random); but it is extremely vulnerable to prestige-targeted removal (PageRank R is 2.5× lower than random). The PageRank ranking is structurally a hit list for moderation that wants to fragment this ecosystem.

### Critical threshold `f_c`

*The fraction of channels that have to be removed before the residual collapses below 5% of its initial size.*

It is the working counterpart of the critical fraction of percolation theory, the share of nodes whose removal makes the giant component vanish, under random failure (Cohen et al. 2000; Callaway et al. 2000) and under attack on the most connected (Cohen et al. 2001). Those are results for very large networks; on a few hundred channels there is no sharp transition to locate, and the 5% is Pulpit's own convention. For `random` the threshold is read on the mean curve of the runs, not averaged over them.

A network with `f_c = 0.10` under PageRank attack loses 95% of its connectivity after only 10% of its channels are targeted — extreme vulnerability. `f_c = 1` means the residual only falls below 5% with the last channels; `f_c = None` means there is no threshold to cross: the metric is already zero before any removal (reachable pairs or weight on a backbone without ties), or 5% of the largest component is one channel or less. A single channel is still a component of one, so with a largest weak or strong component of twenty channels or fewer the size cannot fall under 5% before the last channel goes, and `f_c` would read 1 whatever the attack. The small networks of a timeline's first periods are in that case, and the strongly connected component, which is much smaller than the weak one, in larger networks too.

**In practice:** `f_c` is the most operationally meaningful number for *deplatforming scenario planning*. It answers, roughly, *"how many specific channels would a moderator have to ban before this network falls apart?"*. Comparing `f_c` across strategies tells you what kind of moderation pressure would actually be effective on this network.

**Example.** Two networks: A has `f_c(pagerank) = 0.08`, B has `f_c(pagerank) = 0.35`. Network A could be effectively dismantled by removing the top 8% of channels by PageRank — 80 channels out of 1 000. Network B would need 35% removed to achieve the same effect — practically infeasible. The structural vulnerability of A is far worse, even if both have similar raw R values.

---

## The null model and the z-score

A low R from a targeted strategy by itself doesn't say much: maybe the network is just sparse, or just small. The right comparison is *"low compared to what?"* — and the standard answer in network science is a **null model** that preserves some properties of the network and randomises the rest.

Pulpit uses a *directed weighted configuration-model null*: it preserves each channel's in/out **degree** and each channel's own **tie weights** — hence its out-strength and the distribution of the weights — while randomising the wiring. Concretely, each draw applies Maslov–Sneppen degree-preserving edge swaps and then hands every channel's weights back onto its new ties in the order of its targets' in-degree: the weight it gave to its most cited target goes to the most cited of its new ones. In-strengths are *not* held: how much weight a channel receives is redrawn with the wiring. Self-loops (present only with `--self-references`) are held fixed in both nulls: a swap can break a self-citation but never create one, so letting them into the swap pool would gradually migrate their weight onto inter-channel ties and leave the null more connected than the observed network. Each null is therefore a network with the same degrees and, channel by channel, the same weights as the real one but a randomised topology — so the comparison isolates higher-order structure (clustering, motifs, which channels the heavy ties converge on) rather than the degree sequence the attacks already rank on. The runner draws `--robustness-null` independent samples (default 20) and re-runs every attack strategy on each one, producing K null R values per (strategy, metric).

**Why the weights are not refitted.** Earlier releases rescaled the weights of every random graph, by iterative proportional fitting, to bring both the in- and the out-strengths back. On a backbone that cannot be done: with two or three ties per channel there is no set of weights on the rewired ties that gives both. The fitting ended on the in-strengths, so on a real corpus' backbone (395 channels, 1,162 ties) the out-strengths were left 7% off at the median, three in ten of the channels ranked in the first tenth by out-strength in a random graph were other channels than in the data, and the weights had become more unequal (Gini index 0.51 → 0.70). The null did not keep what it said it kept, and the sparser the backbone the less it did (the earlier rewiring is run from the repository's history).

The check is a calibration, as for the [whole-network baselines](whole-network-statistics.md#significance): graphs with that backbone's degrees and weights and nothing else, of four kinds, each put through eight attacks (the five ranked ones, and PageRank, betweenness and collective influence recomputed after every removal) against 20 random graphs that keep what the graph was built with. A calibrated null reads z ≈ 0 on them and passes |z| > 2 on about one in twenty (z spreads to about 1.1 with 20 random graphs). On the backbone of a real corpus (395 channels, 1,162 ties), 40 graphs of each kind for the present null and 22 for the earlier one, which is read from the repository's history:

| Attack | Weights refitted (earlier releases): mean z, share beyond 2 | Weights handed back (now): mean z, share beyond 2 |
| :-- | :-- | :-- |
| `out_strength` | +2.2 to +3.8, 55–100% | −0.3 to +0.5, 2–15% |
| `pagerank` | −2.2 to −0.5, 9–55% | −0.4 to +0.4, 0–15% |
| `betweenness` | −2.1 to −0.7, 9–59% | −0.4 to +0.5, 2–10% |
| all eight attacks together, per damage metric | −0.6 to +0.8, 16–35%; z spreads to 1.5–1.9 | −0.2 to +0.2, 4–9%; z spreads to 1.0–1.2 |

The ranges run over the four damage metrics and the four kinds of graph (with and without reciprocity kept; weights unrelated to the targets, or dealt as in the corpus). On the corpus' own backbone the refit read the out-strength attack as 1.9 standard deviations *more robust* than random on the weak component and 2.6 on the surviving weight; with the weights handed back those read −1.8 and −0.2 (means of three seeds each). z-scores from earlier exports are not comparable with these. To run the check on your own backbone: [Calibration](calibration.md#tests-on-graphs-without-structure), which puts each graph through the five ranked attacks (in-strength, out-strength, PageRank, betweenness, collective influence), not the eight of the table above.

**Choosing the null (`--robustness-null-model`).** Two nulls are available:

- **`configuration`** (default) — the null just described.
- **`reciprocal`** — additionally holds each channel's **reciprocated degree** and the network's **global reciprocity** fixed, by running the Maslov–Sneppen swaps *within dyad classes* (mutual `a⇄b` pairs are only ever swapped against other mutual pairs; single edges only against single edges, under a constraint that never creates or destroys a mutual tie). Two mutual pairs exchange partners only when their ties are of the same two weight classes, five to a channel, so a heavy tie answered by a heavy one stays so: one thing more than the constraint keeps. This is the reciprocal-configuration-model constraint of Squartini & Garlaschelli (2011), realised by rewiring rather than analytically. (The `configuration` null makes 10 attempts per tie.) The two kinds of swap are drawn at random at every attempt, 50 attempts per tie: each kind is refused where a tie of the other is in the way, so making all of one and then all of the other, as earlier releases did, stopped short of a random graph ([whole-network statistics § SIGNIFICANCE](whole-network-statistics.md#significance)).

Use `reciprocal` when **mutual citation is itself the structure under test**. Echo-chamber cores — clusters of channels that reciprocally repost each other — inflate a network's robustness, and the `configuration` null randomises those mutual ties away. Against the `configuration` null, a reciprocity-heavy network will look "significantly structured" partly *because* it has reciprocated dyads; the `reciprocal` null removes that explanation, so a deviation that survives it is genuinely higher-order (which specific edges carry the load, clustering beyond reciprocity, motifs) and not just "the network has mutual pairs." How far the mutual ties alone move each attack can be measured: the [calibration](calibration.md#tests-on-graphs-without-structure) builds backbones with your network's degrees and mutual ties and nothing else, and reads them against the `configuration` null. On a real corpus whose backbone had a fifth of its ties mutual they read *more fragile* than random under most attacks, by one standard deviation at the median and by up to four under the collective influence attacks: a mutual pair spends two ties on one connection. A negative z of that size against the `configuration` null is then the mutual ties' doing, not evidence of more. **Reference:** Squartini, T. & Garlaschelli, D. (2011) "Analytical maximum-likelihood method to detect patterns in real networks." *New Journal of Physics* 13, 083001. [doi:10.1088/1367-2630/13/8/083001](https://doi.org/10.1088/1367-2630/13/8/083001).

The **z-score** quantifies how extreme the observed R is compared to that null distribution:

> **z = (R_observed − μ_null) / σ_null**

A z-score with magnitude ≥ 2 is the rule-of-thumb threshold for "this didn't happen by chance under the null"; a positive z means the observed network is *more* robust than the random ones, a negative z *more* fragile. The per-strategy summary table writes z with its sign and no colour; significance is marked on the q column, with stars.

### The empirical p-value

The z-score has a hidden assumption: that the K null R values are approximately normally distributed, which nobody has checked and which small backbones routinely violate. The **p column** next to it makes the same comparison without that assumption: a **two-sided add-one empirical p-value** — each tail is `(b + 1) / (K + 1)` with `b` the number of null draws at least as extreme as the observed R, the observed value counting as one member of the null distribution, and the two-sided p doubling the smaller tail. This is the standard Monte-Carlo convention (North, Curtis & Sham 2002; Phipson & Smyth 2010 — "permutation p-values should never be zero").

The add-one correction makes the simulation's *resolution* explicit: with K draws the smallest reportable two-sided p is `2 / (K + 1)`. At the default `--robustness-null 20` that floor is ≈ 0.095 — **the default run cannot certify significance at α = 0.05, by construction**. That is not a defect of the p-value; it is the honest statement of what 20 draws can support (the z-score just hid it). The floor reaches 0.05 at 39 draws, and 79 leave room for one draw beyond the observed value; a q-value needs far more, since the correction multiplies a lone p at the floor by the number of cells (twenty cells: about 800 draws for q ≤ 0.05). For publication-grade claims raise `--robustness-null` to several hundred; for exploratory runs the default is fine — read the p column as a check on the z-scores, and treat any p at its floor as "as extreme as this simulation can measure".

Unlike the z-score, the empirical p also survives a degenerate null: when every rewired draw yields the same R (σ = 0, z = `nan`), an observed R inside the degenerate distribution gets p = 1 and one outside it gets the floor — still informative.

### The q column (multiple-comparison correction)

The runner tests many hypotheses at once: one empirical p per (strategy × metric) cell, so a default five-strategy run produces 5 × 4 = 20 simultaneous tests. At α = 0.05, roughly one of those twenty would clear the bar by chance even if nothing were structured. The **q column** next to p is the Benjamini–Hochberg false-discovery-rate adjustment applied across the whole grid: read q, not p, when you are scanning the table for "which cells are significant?" A per-cell p that looks significant in isolation but whose q does not is exactly the false positive the correction is there to catch. This mirrors the BH step the [vacancy analysis](vacancy-analysis.md) already applies across its candidate list. (A degenerate null still gives a p — 1, or the floor — and its cell counts in the correction like any other: a metric that cannot move on a backbone, typically SCC on one without cycles, adds cells at p = 1 and raises every other q.) The cells are not independent tests: they are read on the same random networks, and the metrics move together. The adjustment still holds its level under the positive dependence such cells have (Benjamini & Yekutieli 2001), which is assumed here and not checked. **References:** Benjamini, Y. & Hochberg, Y. (1995) "Controlling the false discovery rate: a practical and powerful approach to multiple testing." *Journal of the Royal Statistical Society B* 57(1):289–300. [doi:10.1111/j.2517-6161.1995.tb02031.x](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x); Benjamini, Y. & Yekutieli, D. (2001) "The control of the false discovery rate in multiple testing under dependency." *Annals of Statistics* 29(4):1165–1188. [doi:10.1214/aos/1013699998](https://doi.org/10.1214/aos/1013699998)

**Reference:** North, B. V., Curtis, D. & Sham, P. C. (2002) "A note on the calculation of empirical P values from Monte Carlo procedures." *American Journal of Human Genetics* 71(2). [doi:10.1086/341527](https://doi.org/10.1086/341527); Phipson, B. & Smyth, G. K. (2010) "Permutation P-values should never be zero." *Statistical Applications in Genetics and Molecular Biology* 9(1), Article 39. [doi:10.2202/1544-6115.1585](https://doi.org/10.2202/1544-6115.1585); Opsahl, T., Colizza, V., Panzarasa, P. & Ramasco, J.J. (2008) "Prominence and control: The weighted rich-club effect." *Physical Review Letters* 101, 168702. [doi:10.1103/PhysRevLett.101.168702](https://doi.org/10.1103/PhysRevLett.101.168702) — each node's weights reshuffled over its own ties, which is what this null does with them; Serrano, M. Á. & Boguñá, M. (2005) "Weighted configuration model." *AIP Conference Proceedings* 776. [doi:10.1063/1.1985381](https://doi.org/10.1063/1.1985381) — the name borrowed here: their model joins weighted stubs at random, which this null does not do; Maslov, S. & Sneppen, K. (2002) "Specificity and stability in topology of protein networks." *Science* 296(5569). [doi:10.1126/science.1065103](https://doi.org/10.1126/science.1065103)

**In practice:** the z-score answers *"is the observed vulnerability a generic property of the degrees and of how heavy each channel's ties are, or of the specific higher-order wiring?"*. If your network has a low R under PageRank attack but |z| is small (say below 1), it means *any* network with the same in/out degrees and the same weights per channel but randomly rewired connections would behave similarly — the vulnerability is generic to those, not to the specific arrangement (which channels the heavy ties converge on, clustering, reciprocity, motifs). If z is large and negative, that *specific* higher-order arrangement is what makes your network especially vulnerable relative to a randomly-rewired graph with the same degrees and weights.

**Example.** A coordinated disinformation network typically shows large negative z-scores under PageRank attack — meaning its higher-order arrangement (which specific edges carry the load, beyond what the degrees and each channel's weights fix) is what makes it fragile, in a way that rewiring the connections while preserving the degrees and the weights would produce a noticeably more robust network. That's a fingerprint of coordination: load is non-randomly concentrated on a few load-bearing edges. An organically-grown ecosystem with a similar degree profile typically shows z ≈ 0 under the same attack — its vulnerability is generic, not coordinated.

### What this null does *not* control for

The directed weighted configuration-model null is the *minimum-acceptable* baseline, not the ideal one. It preserves each channel's in/out degree, each channel's own weights (hence its out-strength), and the total edge count and total weight, all exactly. It does *not* hold the topology fixed — the wiring is randomised by Maslov–Sneppen degree-preserving edge swaps — and it does *not* hold the in-strengths: how much weight a channel receives is redrawn with the wiring, and comes back only as far as channels give their heavier ties to their more cited targets (a rank correlation of about 0.5 with the data's on a sparse backbone; a correlation of 0.8 on a full graph). A departure from the null under an attack ranked by in-strength or PageRank therefore includes whatever the network owes to *who the heavy ties converge on*, which is structure in its own right. Nor does it preserve reciprocity, the clustering coefficient, or higher-order motifs.

Practical consequence: networks whose attack response is driven by their degree sequence (e.g. a scale-free degree distribution) will show R values close to their configuration-model nulls — that is *not* a "negative result" about robustness, it is a property of the null choice. If reciprocity is the property you want to hold fixed, switch to `--robustness-null-model reciprocal` (above), which preserves it on top of the degrees and the weights. For a null that also preserves higher-order motifs, generate the appropriate ensemble externally and feed the comparison values manually.

**Strategies with no null variance report z = `nan`.** The z-score is `(R_observed − μ_null) / σ_null`; when every rewired draw yields the same R for a strategy, its standard deviation collapses to zero and the z-score is reported as `nan` (see `null_model.z_score`). This typically happens only on small or degenerate backbones, where the rewiring has too little freedom to change the residual-size curves. The empirical p column stays defined in that case and is the number to read; the observed R and `f_c` also remain meaningful in their own right and are worth comparing against the *random* R baseline.

Set `--robustness-null 0` to skip the null model entirely — only the observed R and `f_c` values get reported, no z-scores or p-values.

---

## Modular robustness

*When a community partition is active, Pulpit additionally tracks whether the attack erodes the network from within (intra-community ties go first) or from across (inter-community ties go first).*

For every (partition, strategy) combination, the runner records three curves: the fraction of intra-community edges surviving (`intra`), the fraction of inter-community edges surviving (`inter`), and the ratio of the two *counts* of surviving edges (`ratio`, which therefore starts at the partition's own intra / inter ratio, not at 1). Under `random` the curves follow one random order, not the mean over the runs the size curves average. Trivial partitions (where every channel ends up in the same community) are silently skipped.

The partition is whatever you ran with `--community-strategies`. See [Community detection](community-detection.md) for what each strategy detects.

**In practice:** the modular curves tell you whether the attack is *decoupling sub-ecosystems* or *eroding cohesion within them*. Under a targeted attack on a network whose cross-camp ties hang off a few high-prestige channels, `inter` can drop to zero well before `intra` does — the network fragments into still-cohesive sub-blobs that no longer communicate. Under random attack on the same network, `intra` and `inter` decay in proportion (no targeting bias). Comparing the two patterns is often the clearest evidence that the network's vulnerability is specifically structural and not just statistical.

**Example.** In a far-right + religious-conservative coalition network, a PageRank attack can take `inter` from 1.0 down sharply within the first removals when the channels bridging the two camps are also the network's highest-prestige ones. The `intra` curves stay near 1.0 for much longer — each ideological camp internally survives the attack just fine. Operationally: a moderator following that ranking would effectively split the coalition without dismantling either side.

---

## Ban-wave scenarios

*What if a whole community — or every channel of one organisation — disappeared at once?*

The attack curves remove channels one at a time, but real moderation on Telegram has repeatedly removed *groups* of channels in one sweep — the January 2021 wave against US far-right channels being the canonical example (Rogers 2020 traces the deplatforming lineage). For every community of every active partition, the ban-wave scenario removes the whole block in a single step and reports the four residual sizes, **next to the damage that removing the same number of channels uniformly at random would cause** (the `random` strategy's mean curve evaluated at the same removal count; computed on demand if `random` was not selected).

The equal-count random baseline is the point of the exercise:

- A block whose residual `S` falls far **below** the baseline is a *load-bearing sub-ecosystem*: banning it damages the network far beyond what its size alone explains. The HTML table writes the baseline next to each value, *(random …)*, for the comparison.
- A block at or **above** the baseline is *structurally replaceable in place*: however large it is, the rest of the network holds together without it.

Because Pulpit's partitions include the analyst's own label groups (any `LABELGROUP<id>` selected as a community strategy), *"what if every channel of organisation O were banned?"* is a first-class query — run the label-group partition through `--community-strategies` and its blocks appear in the ban-wave table alongside the algorithmic communities.

**In practice:** on a timeline export this composes with real events. If a documented mass-removal event falls inside the study period, compare the scenario's predicted residual against the observed next-year network — the strongest validation this kind of simulation can get. The **ban-replay validation** below automates exactly that comparison against the analyst's recorded closures. Blocks smaller than 2 channels are skipped, as is any block covering the entire graph, and so is the group a detection method puts its channels without a tie in: it is no community, and removing it takes nothing from the network but its own channels (until 0.31 it had a row, which read "safer than random" and meant nothing). The same group is left out of the [modular curves](#modular-robustness): a tie between two of its members is not a tie inside a community.

---

## Ban-replay validation

*The out-of-sample test: did the channels that actually disappeared damage the network the way the simulation predicts?*

Everything above is counterfactual — it asks what *would* happen. When the corpus records channels that *actually* vanished (the analyst's [vacancy](vacancy-analysis.md) closures, entered under Manage → Vacancies; one recorded without a date closes the day after its last stored message, and the lost channels the vacancy analysis may add are not closures here), the same machinery becomes an out-of-sample prediction you can score against reality. Enable it with `--robustness-replay` (requires a timeline of disjoint periods: `--timeline-step`, without `--timeline-window`). The steps below speak of years; with `--timeline-step quarter` or `month` the waves are the quarters or the months, each compared with the period before and the period after.

For each **wave year** Y — a calendar year with recorded closures — the replay:

1. takes the **pre-wave** graph `G_{Y-1}` (the network the year before);
2. removes the channels that closed during Y and were present in `G_{Y-1}` — the **predicted** residual (four sizes, normalised against `G_{Y-1}` exactly as the ban-wave scenarios are);
3. compares that against the **equal-count random baseline** (remove the same number of channels at random, averaged over `--robustness-runs`);
4. compares it against the **observed** post-wave structure: the `G_{Y+1}` graph restricted to the pre-wave survivors, normalised against the same `G_{Y-1}` baseline so predicted and observed sit on one scale. Because `strength` divides one year's edge weight by another's, it sums the raw tie weights (`weight_raw` — the `--edge-weight-strategy` value before the per-graph ×10/max display rescale): each year graph is rescaled to its *own* heaviest tie, so with the display weights a closed hub that carried `G_{Y-1}`'s heaviest tie would inflate every `G_{Y+1}` weight and fake a "healing".

Read the three numbers in each cell (`predicted / random / observed`) together:

- **observed ≈ predicted** — the static removal captured what happened; the network did not rewire around the gap.
- **observed > predicted** — the ecosystem *healed*: survivors formed new ties the static simulation, blind to adaptation, could not foresee. This is the re-wiring the [vacancy analysis](vacancy-analysis.md) measures channel by channel. (`strength` can exceed 1 when the survivor core grew denser than the whole pre-wave network.)
- **observed < predicted** — the wave triggered *cascading* abandonment beyond the banned block itself.

Only *interior* wave years get a full row (both `G_{Y-1}` and `G_{Y+1}` must exist); the observed column is blank when Y is the last year, and a wave with no closure present in the pre-wave graph is skipped. The backbone filter (`--robustness-alpha`) is applied to each year graph, so the replay attacks the same skeleton the rest of the battery does. The channels recorded as closed are in these graphs even when they are now marked lost or private and the analysis leaves such channels out (`--include-lost`, `--include-private`), and their posts are read even when marked lost since (a channel emptied before it stopped answering): the replay is about the network as it was. A closed channel is kept that way up to the period of its closure; after it, it follows the options like any other. A closure the period before does not hold (the channel posted nothing in it, or its type is left out) cannot be replayed: the row counts the others, and the run's log says how many are missing.

This is the strongest validation a static removal simulation can get. The deplatforming-effectiveness literature measures the other half of it — what the banned communities and their members did afterwards — and does not compare a predicted with a realised network; the comparison here is Pulpit's own. **References:** Chandrasekharan, E. et al. (2017) "You Can't Stay Here: The Efficacy of Reddit's 2015 Ban Examined Through Hate Speech." *Proc. ACM Hum.-Comput. Interact.* 1(CSCW), Article 31. [doi:10.1145/3134666](https://doi.org/10.1145/3134666); Jhaver, S., Boylston, C., Yang, D. & Bruckman, A. (2021) "Evaluating the Effectiveness of Deplatforming as a Moderation Strategy on Twitter." *Proc. ACM Hum.-Comput. Interact.* 5(CSCW2), Article 381. [doi:10.1145/3479525](https://doi.org/10.1145/3479525); Horta Ribeiro, M. et al. (2021) "Do Platform Migrations Compromise Content Moderation? Evidence from r/The_Donald and r/Incels." *Proc. ACM Hum.-Comput. Interact.* 5(CSCW2), Article 316. [doi:10.1145/3476057](https://doi.org/10.1145/3476057).

---

## Backbone α-sensitivity

*Is a strategy's vulnerability ranking real, or an artefact of the backbone threshold?*

Every R value on this page is conditional on one disparity-filter α (default 0.05). A fair question — and one a methods reviewer will ask — is whether the rankings would survive a different cut-off. `--robustness-alpha-grid` answers it directly: pass a comma-separated list of α values (e.g. `0,0.01,0.05,0.1`, where `0` means the full graph) and Pulpit recomputes R for every strategy and metric at each α, in one extra table. No null model, efficiency curve, or modular pass runs for the sweep — it is a cheap stability check, not a second full battery.

**In practice:** read down each column. If PageRank is the most destructive strategy at α = 0.01, 0.05, *and* 0.1, the finding is robust to the backbone choice — you can report "this network is vulnerable to prestige-targeted removal" without the caveat "at α = 0.05". If the ranking reshuffles as α changes, the vulnerability is entangled with the filtering, and the honest statement is conditional on the threshold. Either way, showing the sweep pre-empts the artefact objection.

---

## Interpretation guardrails: the one-degree assumption

Pulpit's edges record **one-degree** amplification (see [Measures → what this catalogue covers](network-measures.md#what-this-catalogue-covers)): a forward points straight at the origin, so multi-hop paths in the citation graph certify *recorded structure*, not routes content actually travelled. Three consequences for reading this page:

1. **The damage metrics are structural claims, not diffusion claims.** `R_reach` counts ordered pairs joined by directed chains of *citations*; a collapse in reach means the recorded web has fallen apart, not that information can no longer travel (channels can follow each other invisibly).
2. **Attack orders are heuristics, not scores.** A removal ranking — betweenness and the dismantling strategies (`collective_influence`, `fragmentation_dyn`) included — is justified purely by its effect on the S(f) curves. That is why they are legitimate attack strategies here while `BETWEENNESS` is deliberately absent from the per-channel measure catalogue: ordering removals by cut position or fragmentation impact makes no claim that content flows through the removed channel, whereas publishing a per-channel brokerage score would.
3. **The simulation is static.** No strategy models the ecosystem's response — backup channels, rebrands, audience migration. The [vacancy analysis](vacancy-analysis.md) is the empirical counterpart: it measures, on the channels that actually disappeared from this corpus, how quickly and completely the network re-wired around them. Read the two together — structural fragility under static removal, and the measured recovery dynamics that erode it.

---

## When the results are interpretable (and when they aren't)

Robustness analysis is most informative on networks that satisfy three conditions:

1. **More than just isolated dyads.** Very small graphs (fewer than ~30 nodes) produce noisy curves and unstable z-scores because the null sample size is tiny relative to the topology.
2. **A non-trivial strongly-connected component.** `R_scc` is meaningless if the largest SCC at `q = 0` is a single node. Sparse trees and forests will show `R_scc ≈ 0` regardless of attack strategy. Use `R_wcc` or `R_reach` for those.
3. **Heterogeneous edge weights.** The disparity filter is most useful when some edges carry much more weight than the per-channel average. On networks with perfectly uniform weights the filter is uninformative and is skipped (see [the backbone](#the-backbone-disparity-filter)); nearly uniform weights still leave it close to a degree-only cut.

The analysis is **not** meant to predict actual deplatforming outcomes — that depends on which specific channels get banned, on the moderation rules, on the network's adaptation. It is meant to characterise *structural* vulnerability: which kinds of removals would matter most, and whether the network has identifiable critical channels at all. Two networks of similar size with very different R profiles will react very differently to any given moderation pressure; one with similar profiles will react similarly. That comparative insight is what the analysis delivers.

---

## What gets written

When `--robustness` is on, the export receives:

- **`data/robustness.json`** — the full payload (config, graph metadata, per-strategy curves and R/f_c values, the efficiency curves, optional null model statistics with BH-adjusted q-values, optional modular curves and ban-wave scenarios per partition, the optional α-sensitivity sweep, and the optional ban-replay validation). Mirrors the single-file convention of `data/vacancy_analysis.json`. `None` is used for undefined ratios instead of `Infinity`/`NaN`, so the file is plain JSON.
- **`robustness_table.html`** (when `--html` is set) — a page with the summary table (including the `q` column), four `S(f)` line charts (one per size metric) plus the `E(f)` efficiency chart, the ban-replay table, the α-sensitivity tables, the ban-wave tables per partition, and an accordion of intra/inter curves per partition.
- **`robustness_table.xlsx`** (when `--xlsx` is set) — one table per sheet: `Summary` (one row per strategy and measure, with `p` and `q`), `Curves` (the residual size `S(f)` of every strategy and measure at each share removed, with the random networks' mean and SD), `Efficiency` (the coarse `E(f)` grid), `Ban waves` and `Modular` (per method), and, for the full range, `Ban replay` and `Alpha sensitivity`. The About sheet describes every column; a table too long for one sheet (the curves of a large network over many periods) continues in `Curves (2)`, `Curves (3)`…
- A link card on `index.html`.

The new files honour the existing atomic-publish convention (`exports/<name>.tmp/` → `exports/<name>/`), so an aborted run never corrupts a previous one.

### Timeline export

When a timeline (`--timeline-step`) is active alongside `--robustness`, the analysis runs once on the global graph *and* once per period. Per-period payloads land in `data_<period>/robustness.json` next to the period's communities and channels, and the HTML page picks them up via the same period navigator as the channel, network, and community tables. The Excel workbook keeps its sheets, each table gaining a leading `Period` column ("All periods", then each period). Same RNG seed across periods — each period's graph is different, so the same seed still produces independent null draws. The **α-sensitivity sweep and the ban-replay validation are global-only** (they belong to the whole range): the sweep would multiply every period's cost by the grid length, and the replay is by construction a comparison across periods.

Cost scales with `K_null × N_strategies × N_years`, so expect noticeably longer runtimes than the global-only case on long time spans. For fast iteration, drop `--robustness-null` to 5–10 (or 0) and re-enable it once the configuration is settled.

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
