# Network measures

A network measure assigns a numerical score to each channel based on its position in the directed citation graph. Pulpit constructs edges from forwards and, when *Include mentions as edges* is on (`--mentions`: on in the Operations panel as shipped, off in a command-line run that does not ask for it), from mentions (`t.me/` links and @handles): a directed edge from channel A to channel B means A cited B at least once in the period analysed, weighted by `--edge-weight-strategy` — by default the share of A's citing messages that cite B.

All measures can be used to size nodes in the graph viewer, making the most significant channels visually prominent.

<figure>
<img src="../webapp_engine/static/screenshot_01.jpg" alt="Channel table with network measures">
<figcaption><em>Channel table: every computed measure as a sortable column. Click any header to rank channels by that measure.</em></figcaption>
</figure>
<br>

---

## What this catalogue covers

Pulpit's edges record **one-degree** amplification: Telegram attributes every forward to the original author, so a citation points straight at the source and the graph is a *citation* network, not a transmission network — its multi-hop paths carry no flow. This is borne out empirically on Telegram, where forwarding cascades form depth-1 stars with no onward propagation, unlike the multi-hop retweet trees of other platforms (Bakenova, Kuznetsov *et al.* 2026). The claim has a precise shape: multi-hop *relaying* certainly happens behaviourally — a channel often discovers content through an intermediary it follows — but the record of that journey jumps straight to the origin, so mediation is *unobservable in the data*, not absent from the platform. The one trace relay dynamics do leave is **timing**, which is why the battery includes a timing measure ([Diffusion lag](#diffusion-lag)) rather than a path measure.

One optional edge type has a different evidential status. With [near-copies as edges](configuration.md#near-copies-as-edges) on, a post whose text is near-identical to an earlier post of another channel also counts as a citation of that earliest publication. It is still a one-degree dyad — copier → earliest in-scope publication, no path asserted — but its provenance is *inferred* from the text rather than recorded by Telegram, so it can credit a common third source, the first in-scope poster of an outside text, or a successor channel's own predecessor. Every measure below treats a copy like a forward when the option is on; the raw copy count stays separate on each edge (`weight_copies`) and the detected links are listed in `data/near_copies.csv`, so the pure forward graph is always recoverable. Read the caveat there before interpreting a copy edge.

The selection principle follows Borgatti (2005): every centrality index carries an implicit model of *what* moves across the ties and *how*, and a measure is informative exactly when the recorded ties match that model. Applied to forward-attribution data, the measures that stay well-defined are those of degree and prestige (endorsement received, one attribution at a time), local structure (the shape of a channel's immediate citation neighbourhood), community role, and behavioural ratios read from the message ledger. Those are the measures documented below.

### Measures deliberately not computed

The measures in this list are established, well-validated instruments — on data that records what they assume: conversations, collaborations, hyperlink browsing, physical proximity. Pulpit leaves them out not as a judgement on the measures, nor on the research traditions built on them, but as a matter of fit: forward attribution produces a graph whose paths are chains of *attribution*, and these instruments answer questions about chains of *transmission*. Where assumption and data part ways the number still computes — it just no longer means what its literature validated. Listing the absences, with reasons, saves every future reader the "where is betweenness?" question:

| Not computed | What it assumes about the ties | Why that does not hold here |
| :--- | :--- | :--- |
| **Betweenness centrality** (and its flow, current-flow, and load variants) | Traffic transits *through* intermediaries along paths, so standing between others confers importance | A forward is attributed to the origin, never to a relay: nothing observable transits through anyone. Borgatti (2005) names the mismatch — betweenness models flow that moves by *transfer*, while forwarding replicates by *copying*. It is computed in one place, the [robustness analysis](robustness-analysis.md#attack-strategies), as the order in which an attack removes channels: an order of removal on the graph's structure, never a channel's score. |
| **Closeness / harmonic centrality** | Short path distance means reaching, or being reached, sooner | Multi-hop distances in an attribution graph correspond to no observed propagation: a channel two steps away never received anything *through* the channel between them. (Borgatti 2005 counts closeness as fitting what spreads by copying to every contact at once; that still supposes something passing from neighbour to neighbour, which a forward does not record. The verdict here is Pulpit's own.) |
| **Gould–Fernandez brokerage census** (Gould & Fernandez 1989) | Every A→B→C two-path is a transaction that B relays | Formally a constrained 2-betweenness (Borgatti & Everett 2006), so it inherits the transfer assumption. The positional *concept* survives in the [vacancy analysis](vacancy-analysis.md)'s **brokerage overlap**, which claims position, not mediation. |
| **Eigenvector and Katz centrality** (Katz 1953) | Recursive prestige — sound for this graph, like PageRank | Excluded for redundancy and stability rather than semantics: on sparse directed graphs eigenvector centrality concentrates on the strongly connected core and zeroes much of the network, and Katz's attenuation α must be re-tuned per export (Bonacich 1987). PageRank covers the same prestige family with neither pathology. The *negative-β* (power) end of the family was trialled and dropped: on citation graphs it is empirically redundant with in-strength (rank correlation ≈ 1 under the default weights), and at strong β its alternating higher-order terms reward being cited by promiscuous amplifiers — the exchange-theory logic of exclusive partners does not transfer to non-rival forwards. Dominance is read from the dyads instead: see [Dominance analysis](dominance.md). |
| **k-shell / coreness as a "super-spreader" score** | Deep-core nodes seed the largest cascades (Kitsak *et al.* 2010) | The spreader claim presupposes a transmission process — and falters even on genuine transmission networks when core-like groups are present (Liu *et al.* 2015). The decomposition itself, read as *structure*, remains available as the [K-core community strategy](community-detection.md#k-core). |
| **Spreading-model rankings** (SIR spreading efficiency, VoteRank — Zhang *et al.* 2016 —, collective influence) | An explicit contagion process runs along the edges | No contagion process is observed; simulating one over attribution edges would rank channels by a dynamic the data cannot exhibit. Collective influence (Morone & Makse 2015) orders one of the [robustness attacks](robustness-analysis.md#attack-strategies), as a way of taking the graph apart and not as a ranking of spreaders. |
| **Structural virality** (Goel *et al.* 2016) | Diffusion trees can be reconstructed, so deep chains can be told from broadcast bursts | Telegram cascades are depth-1 stars by construction — every forward points at the origin — so the tree the measure needs is not recoverable. |
| **Follower counts as an importance score** | Audience size proxies influence | Subscriber totals are shown as context (the *Subscribers* column) but never enter a ranking: nominal audience and realised amplification diverge routinely — the "million-follower fallacy" (Cha *et al.* 2010; full reference under [Amplification factor](#amplification-factor)). |

One nuance keeps the boundary honest in the other direction. A few *network-level* statistics on the [whole-network page](whole-network-statistics.md) are path-based (average path length, diameter, global efficiency). They are reported as **shape descriptors** of the citation topology — how compact, how fragmented — and are meant to be read comparatively across exports; none of them credits an individual channel for sitting on a path, which is where the one-degree constraint bites.

**References:**
- Bonacich, P. (1987) "Power and centrality: A family of measures." *American Journal of Sociology* 92(5):1170–1182. [doi:10.1086/228631](https://doi.org/10.1086/228631) — the β-attenuation family containing eigenvector and Katz prestige, and its parameter dependence.
- Borgatti, S.P. (2005) "Centrality and network flow." *Social Networks* 27(1):55–71. [doi:10.1016/j.socnet.2004.11.008](https://doi.org/10.1016/j.socnet.2004.11.008) — Freeman's betweenness assumes traffic that *moves or transfers* from node to node along shortest paths, so that "it would seem completely inappropriate to use Freeman's centrality measure as an index of the importance of a given node for the spread of infections or the movement of information" (p. 61).
- Borgatti, S.P. & Everett, M.G. (2006) "A graph-theoretic perspective on centrality." *Social Networks* 28(4):466–484. [doi:10.1016/j.socnet.2005.11.005](https://doi.org/10.1016/j.socnet.2005.11.005) — "Similarly, Gould and Fernandez (1989) develop brokerage measures that are specific variants of 2-betweenness measures" (p. 474).
- Gould, R.V. & Fernandez, R.M. (1989) "Structures of mediation: A formal approach to brokerage in transaction networks." *Sociological Methodology* 19:89–126. [doi:10.2307/270949](https://doi.org/10.2307/270949) — the census of the five brokerage roles a channel can hold on a two-path.
- Katz, L. (1953) "A new status index derived from sociometric analysis." *Psychometrika* 18(1):39–43. [doi:10.1007/BF02289026](https://doi.org/10.1007/BF02289026) — status as the count of the walks reaching a node, each step attenuated.
- Goel, S., Anderson, A., Hofman, J. & Watts, D.J. (2016) "The structural virality of online diffusion." *Management Science* 62(1):180–196. [doi:10.1287/mnsc.2015.2158](https://doi.org/10.1287/mnsc.2015.2158) — virality as depth-versus-breadth of the reconstructed diffusion tree.
- Kitsak, M. *et al.* (2010) "Identification of influential spreaders in complex networks." *Nature Physics* 6:888–893. [doi:10.1038/nphys1746](https://doi.org/10.1038/nphys1746) — the core-equals-spreader claim the k-shell row refers to.
- Bakenova, K., Kuznetsov, O. *et al.* (2026) "Delay-driven information diffusion in Telegram: modeling, empirical analysis, and the limits of competition." *Big Data and Cognitive Computing* 10(1):30. [doi:10.3390/bdcc10010030](https://doi.org/10.3390/bdcc10010030) — 5,000+ Pushshift cascades form perfect depth-1 stars (zero multi-hop propagation), an API-forced property of forward attribution, vs. Twitter chains of depth 5+.
- Liu, Y., Tang, M., Zhou, T. & Do, Y. (2015) "Core-like groups result in invalidation of identifying super-spreader by k-shell decomposition." *Scientific Reports* 5:9602. [doi:10.1038/srep09602](https://doi.org/10.1038/srep09602) — in networks with "core-like groups", high-k-shell nodes are *not* good spreaders, breaking the Kitsak et al. (2010) core-equals-spreader claim.
- Morone, F. & Makse, H.A. (2015) "Influence maximization in complex networks through optimal percolation." *Nature* 524(7563):65–68. [doi:10.1038/nature14604](https://doi.org/10.1038/nature14604) — collective influence, the spreaders as the nodes whose removal breaks the network up.
- Zhang, J.-X., Chen, D.-B., Dong, Q. & Zhao, Z.-D. (2016) "Identifying a set of influential spreaders in complex networks." *Scientific Reports* 6:27823. [doi:10.1038/srep27823](https://doi.org/10.1038/srep27823) — VoteRank.

---

## Quick reference

| Measure | CLI key | Question it answers |
| :------ | :------ | :------------------ |
| PageRank | `PAGERANK` | Which channels do the network's key players treat as authoritative? |
| HITS Hub | `HITSHUB` | Which channels actively amplify others — the distributors? |
| HITS Authority | `HITSAUTH` | Which channels are the original sources that distributors spread? |
| In-degree centrality | `INDEGCENTRALITY` | Which channels are cited by the largest fraction of others? |
| Out-degree centrality | `OUTDEGCENTRALITY` | Which channels cite the largest fraction of others? |
| Burt's constraint | `BURTCONSTRAINT` | Which channels bridge structural holes between otherwise separate groups? |
| Local clustering | `LOCALCLUSTERING` | Do this channel's contacts also cite each other — is its immediate neighbourhood closed in on itself? |
| Reciprocity | `RECIPROCITY` | What share of this channel's citation ties, in and out, are returned — two-way alliances or one-way audience? |
| Independent amplifiers | `INDEPENDENTAMPLIFIERS` | Is this channel carried by one milieu of channels that read each other, or taken up by many that do not? Emits the independent and the effective number of amplifiers |
| h-degree | `HDEGREE` | Is this channel cited again and again by many channels, or by one heavy fan or many one-off mentions? |
| Within-module role | `MODULEROLE` | Is this channel a within-community hub or a cross-community connector? Emits within-module z, the participation coefficient and the role label, with the share of the channel's neighbours inside its own community and how firm the role is |
| Amplification factor | `AMPLIFICATION` | Whose content spreads furthest relative to its output volume? |
| Content originality | `CONTENTORIGINALITY` | Which channels produce original content vs. redistribute others'? |
| Visual originality | `VISUALORIGINALITY` | Which channels post their own pictures, and which re-post images first seen elsewhere? |
| Diffusion lag | `DIFFUSIONLAG` | When this channel forwards a narrative, is it an early adopter or a late amplifier? |
| Uptake lag | `UPTAKELAG` | How long do the other channels take to forward this channel's posts: at once, or long after? Emits the lag and the number of forwards it rests on. |

For the familiar measures deliberately *not* in this table — betweenness and its relatives — see [Measures deliberately not computed](#measures-deliberately-not-computed) above; for how the columns are meant to be read together, see [Reading the battery as a whole](#reading-the-battery-as-a-whole) at the end.

<figure>
<img src="../webapp_engine/static/screenshot_05.jpg" alt="Measure comparison scatter plot">
<figcaption><em>Measure comparison: drag any two measures onto the axes to compare their distributions across channels.</em></figcaption>
</figure>
<br>

---

## PageRank

*A channel scores high when other influential channels amplify it — being cited by a giant counts for more than being cited by many small accounts.*

PageRank measures prestige by propagation. Instead of simply counting citations, it asks who the citers are: a forward from a channel that is itself heavily forwarded counts for more than one from a channel nobody listens to. The score is set self-consistently across the whole network, so prestige flows from the most-cited channels back through the network's main relay layers, settling on the channels that the ecosystem's own key players treat as authoritative.

As computed: the damping factor is 0.85 (Page *et al.* 1999), a walk that restarts lands on any channel with the same chance, and the weight of a channel that cites nobody in the graph — every dead leaf is one — is spread evenly over all the channels. Self-citations are left out. Should the iteration not converge, which is rare, the column is left out of the export and the log says so.

**References:**
- Brin, S. & Page, L. (1998) "The anatomy of a large-scale hypertextual web search engine." *Computer Networks and ISDN Systems* 30(1–7). [doi:10.1016/S0169-7552(98)00110-X](https://doi.org/10.1016/S0169-7552(98)00110-X)
- Page, L., Brin, S., Motwani, R. & Winograd, T. (1999) "The PageRank citation ranking: Bringing order to the web." Technical Report 1999-66, Stanford InfoLab. [link](http://ilpubs.stanford.edu:8090/422/) — the damping factor and what becomes of the weight of a page that links to nothing.
- Pinski, G. & Narin, F. (1976) "Citation influence for journal aggregates of scientific publications: Theory, with application to the literature of physics." *Information Processing & Management* 12(5):297–312. [doi:10.1016/0306-4573(76)90048-0](https://doi.org/10.1016/0306-4573(76)90048-0) — the recursive citation-prestige fixed point that PageRank later popularised; the citation-network reading Pulpit relies on.

**In practice:** PageRank identifies the channels that *the rest of the network's leading channels* treat as authoritative — the ideological reference points of the ecosystem, even when their subscriber counts are modest. It complements raw citation counts, which can be inflated by attention from peripheral accounts that themselves carry no weight.

**Example.** In a network of nationalist Telegram channels, PageRank typically surfaces the two or three outlets whose framing and narratives are picked up and redistributed by everyone else — the ecosystem's ideological anchors. A small commentary channel with 4,000 subscribers can rank above a 50,000-subscriber party channel if it is the one the network's main aggregators forward most often. Subscriber size says little; PageRank reads who *the influential channels themselves* listen to.

**Caveats:** two reading notes. *(1)* PageRank is a **prestige** score, not a diffusion forecast. The walk it sums is a chain of attributions, so what it aggregates is recursive endorsement — who the well-cited cite — and that is the entire claim; where content will travel next is not part of it. This is the original citation-analysis reading (Pinski & Narin 1976), and it is exactly the reading that survives the one-degree model. *(2)* The ranking does not change across the three weighted `--edge-weight-strategy` options: `TOTAL`, `PARTIAL_MESSAGES` and `PARTIAL_REFERENCES` scale each amplifier's outgoing weights by a per-amplifier constant, and PageRank re-normalises every channel's outgoing weights to sum to 1 anyway, so the constants cancel. Only `NONE` (unweighted) yields a different PageRank.

---

## HITS Hub score

*A high hub score flags a channel that actively redistributes other people's content — a distributor, not a producer.*

The HITS algorithm splits influence into two roles: *hubs* (channels that distribute) and *authorities* (channels whose content gets distributed). The two are defined together: a channel scores high as a hub when the channels it forwards from are recognised authorities, and as an authority when the channels that forward it are recognised hubs. This separates the question of "who produces?" from "who spreads?", which a single prestige score cannot do.

**References:**
- Kleinberg, J. (1999) "Authoritative sources in a hyperlinked environment." *Journal of the ACM* 46(5). [doi:10.1145/324133.324140](https://doi.org/10.1145/324133.324140)

**In practice:** Hub score is Pulpit's answer to *who are the distributors?* — the relay channels that shape what the rest of the ecosystem sees. A high hub score combined with low content originality is the signature of a pure aggregator: a channel whose subscribers are exposed to a curated stream of other channels' content. Removing such a channel severs many citation relationships at once without silencing any original source.

**Example.** A daily-digest aggregator with 8,000 subscribers forwards from twenty consistently-cited commentators in a far-right Telegram ecosystem. PageRank places it mid-pack because few channels cite *it back*, and its own citation count looks unremarkable. But its hub score is the highest in the network — its outgoing forwards land precisely on the channels everyone else treats as authoritative. Read alongside PageRank, this correctly identifies the channel as the ecosystem's main redistribution layer, not just another commentator.

**Caveats:** Pulpit's HITS is weighted: a tie counts by its weight, in both scores, where Kleinberg's counts links. It runs its own power iteration, from equal scores for at most 1,000 rounds, and each of the two score lists sums to 1; if the rounds run out the last one is kept and the log warns that small differences are then not to be trusted. Dead-leaf channels have no hub score (empty) — only their *received* citations are in scope, so their outgoing ties are unobserved, not absent. Unlike PageRank, hub scores also respond to `--edge-weight-strategy`: under the `PARTIAL_*` strategies each amplifier's outgoing votes are scaled by its own output, which deliberately keeps hyperactive channels from dominating on volume alone.

---

## HITS Authority score

*A high authority score means this channel is one of the original sources the network's main distributors choose to spread.*

Authority is the counterpart to hub in the same Kleinberg system: a channel scores high as an authority when the channels that cite it are themselves recognised hubs. Where PageRank rewards being cited by anyone with high prestige, authority specifically rewards being cited by *good distributors*. The two need not agree — a channel can rank high on PageRank because of broad citation patterns, yet rank lower on authority because the citers, while many, are not the main relays of the ecosystem.

**References:**
- Kleinberg, J. (1999) "Authoritative sources in a hyperlinked environment." *Journal of the ACM* 46(5). [doi:10.1145/324133.324140](https://doi.org/10.1145/324133.324140)
- Lempel, R. & Moran, S. (2001) "SALSA: The stochastic approach for link-structure analysis." *ACM Transactions on Information Systems* 19(2):131–160. [doi:10.1145/382979.383041](https://doi.org/10.1145/382979.383041) — identifies the tightly-knit-community effect in HITS-style mutual reinforcement (see caveats below).

**In practice:** Authority is the prestige-side answer to *who is the source?* The most informative use is together with Hub: the pair gives a two-axis snapshot of the network's producer/distributor structure. A channel high on authority but middling on PageRank is a niche source the broader network reaches only through the distribution layer — the kind of source moderation rules typically target.

**Example.** A political strategist's channel with 5,000 subscribers ranks as the top authority in a network because fifteen high-traffic aggregator channels — themselves top-ten hubs — forward its posts daily. Subscriber count would lead an analyst to ignore it; PageRank ranks it high but not first; authority puts it at the top because the channels citing it are precisely those with the highest hub scores. Together with the daily-digest aggregator from the Hub example, this is the canonical producer/distributor pair: one is mostly cited, the other mostly cites.

**Caveats:** HITS concentrates. The hub and authority scores form the leading eigenvector of a mutual-reinforcement system, and on graphs with pronounced community structure that eigenvector can localise in the densest cluster — the *tightly-knit community* effect (Lempel & Moran 2001) — leaving well-cited channels in other clusters with scores near zero. Rankings *within* one community are trustworthy; small differences *across* communities are not. Corroborate any cross-community comparison with PageRank and in-degree, which do not localise this way.

---

## In-degree centrality

*The simplest prestige measure: what fraction of the network's other channels cite this one?*

In-degree centrality counts how many distinct channels cite or forward from a given channel, divided by the number of other channels in the network, the most there could be. With dead leaves drawn (`--draw-dead-leaves`) that number counts them although they never cite, so the highest value reachable is the observed channels' share of the graph and the column is not comparable between exports with and without them. It is the most direct prestige measure available: no random walks, no iteration, just a count of citers normalised for network size. The score ignores how often each citer cites — a channel cited once by ten others has the same in-degree as one cited a hundred times by the same ten.

**References:**
- Freeman, L.C. (1978) "Centrality in social networks: Conceptual clarification." *Social Networks* 1(3). [doi:10.1016/0378-8733(78)90021-7](https://doi.org/10.1016/0378-8733(78)90021-7)
- Costenbader, E. & Valente, T.W. (2003) "The stability of centrality measures when networks are sampled." *Social Networks* 25(4):283–307. [doi:10.1016/S0378-8733(03)00012-1](https://doi.org/10.1016/S0378-8733(03)00012-1) — degree-type measures are the most stable under sampling.
- Borgatti, S.P., Carley, K.M. & Krackhardt, D. (2006) "On the robustness of centrality measures under conditions of imperfect data." *Social Networks* 28(2):124–136. [doi:10.1016/j.socnet.2005.05.001](https://doi.org/10.1016/j.socnet.2005.05.001) — the accuracy of a centrality falls smoothly and predictably as nodes and ties go missing or are added by mistake, for the measures studied alike.
- Smith, J.A. & Moody, J. (2013) "Structural effects of network sampling coverage I: Nodes missing at random." *Social Networks* 35(4):652–668. [doi:10.1016/j.socnet.2013.09.003](https://doi.org/10.1016/j.socnet.2013.09.003) — with nodes missing at random, in-degree and closeness stay close to their true values where betweenness does not.

**In practice:** In-degree answers the most direct prestige question Pulpit can ask: *which channels are the most-cited sources?* The informative use is together with PageRank or HITS Authority — a channel high on in-degree but middling on PageRank is *broadly* cited, often by peripheral accounts, whereas a channel high on PageRank but middling on in-degree is cited *selectively* by the network's main hubs. The two together separate "popular" from "prestigious".

**Example.** The official channel of a political party often tops the in-degree ranking — it is a routine reference point for many small accounts across the network. Its PageRank may be only middling, however, because most citations come from peripheral channels that themselves carry little prestige. A second channel — say, a strategist's commentary feed with much lower in-degree — may sit higher on PageRank because the few channels that cite it are precisely the network's main hubs. In-degree identifies the most-named channel; PageRank reveals which of the two is *strategically* central.

**Caveats:** mostly the reassuring kind. In-degree is among the centralities that hold best when network data is incomplete or sampled (Costenbader & Valente 2003; Smith & Moody 2013), and a centrality's accuracy falls smoothly with the amount of error, not at once (Borgatti, Carley & Krackhardt 2006) — and crawled Telegram data is always somewhat incomplete: deleted messages and channels take their citations with them, and forwards whose origin cannot be resolved (hidden or vanished senders) are lost. When coverage is in doubt, in-degree is the score to trust first; the subtler measures refine its picture and should not overturn it without a reason you can articulate.

---

## Out-degree centrality

*The simplest expansiveness measure: what fraction of the network's other channels does this one cite?*

Out-degree centrality is the mirror image of in-degree: it counts how many distinct channels a given channel forwards from or references, divided by the maximum possible. It measures *expansiveness* — how widely a channel casts its citation net — independent of how often it cites each source. A channel forwarding from ten sources once each has the same out-degree as one forwarding from those same ten sources a hundred times each.

**References:**
- Freeman, L.C. (1978) "Centrality in social networks: Conceptual clarification." *Social Networks* 1(3). [doi:10.1016/0378-8733(78)90021-7](https://doi.org/10.1016/0378-8733(78)90021-7)

**In practice:** Out-degree answers the dual question to in-degree: *which channels cast the widest net?* Paired with in-degree, it gives the classical role classification: pure producers (high in, low out), pure distributors (high out, low in), true hubs (high on both), and peripheral leaves (low on both). It is the simplest way Pulpit can sort channels into roles from raw citation counts alone.

**Example.** A daily-digest aggregator that links to thirty distinct sources each day routinely tops the out-degree ranking — its outgoing references fan across a large fraction of the network. Its in-degree is often low (few channels cite a curator back), so the pair clearly labels it as a distributor. A second channel — an opinion writer with much lower out-degree — forwards from only five sources, but those five are the network's most-cited authorities. Out-degree identifies the digest as the broadest amplifier; the comparison with HITS Hub reveals that the opinion writer's narrower citation pattern is the more strategically targeted one.

**Caveats:** dead leaves have no out-degree centrality (empty): their own citations are never read, so their out-degree is unknown rather than 0. Out-degree is under the channel's own control. It records chosen behaviour — how widely a channel decides to cite — not recognition conferred by others, so read it as a role descriptor rather than a standing: a channel can raise its own out-degree at will, which is precisely what no channel can do to its in-degree. The same asymmetry applies to out-strength and, inversely, to content originality.

---

## Burt's constraint

*A low Burt's constraint score means this channel sits at a structural hole — its contacts cluster into groups that do not interact, so it is the only bridge between them.*

Burt's constraint quantifies how much of a channel's interaction is invested in contacts that already interact with each other — a measure of *ego-network redundancy*. A channel whose contacts all cite each other has high constraint: its information environment is closed in on itself. A channel whose contacts are mutually disconnected has low constraint: it sits at a *structural hole*, the only direct path between otherwise-separated groups. The framework is Burt's; its transposition to citation data deserves one precision. In Burt's original interpersonal setting, structural holes confer information and control advantages — the broker decides what crosses the gap. A citation graph records no flow for anyone to gate, so Pulpit's reading is strictly **positional**: a low-constraint channel maintains a *non-redundant citation portfolio* — its contacts sit in parts of the ecosystem that do not otherwise cite each other. The score certifies that position; what the channel does with it is the analyst's question.

**References:**
- Burt, R.S. (1992) *Structural Holes: The Social Structure of Competition*. Harvard University Press. [doi:10.4159/9780674029095](https://doi.org/10.4159/9780674029095)
- Everett, M.G. & Borgatti, S.P. (2020) "Unpacking Burt's constraint measure." *Social Networks* 62:50–57. [doi:10.1016/j.socnet.2020.02.001](https://doi.org/10.1016/j.socnet.2020.02.001) — the smallest and largest values the measure can take: above 1 in a small ego network, short of 1 in a large one.

**In practice:** Burt's constraint catches brokers that prestige measures can miss. A small channel connecting two otherwise-disconnected, low-traffic clusters can have an unremarkable in-degree yet very low constraint — its handful of contacts simply do not talk to each other. Paired with local clustering, it gives the canonical structural-holes-vs-echo-chamber decomposition.

**Example.** In a mapped Italian political network, a channel with modest PageRank and a few thousand subscribers has a Burt's constraint of 0.08 — the lowest in the network. Investigation reveals it is run by a political operative who curates content from both far-right and religious-nationalist ecosystems, forwarding selectively to each. Its in-degree is unremarkable, but its contacts on each side do not cite each other. Burt's constraint flags this channel as a structural broker while every prestige column reads unremarkable; when the two ecosystems fall into different communities under the chosen partition, the [within-module role](#within-module-role) will usually corroborate with a *Connector* label.

**Caveats:** three reading notes. *(1)* Low-degree egos are degenerate: with a single contact, constraint is 1 by construction, and with two or three contacts the score is coarse and can pass 1 (a channel with two contacts that also cite each other, all ties equal, reads 1.125), while a channel with many contacts cannot come near 1 (Everett & Borgatti 2020): the column has no fixed range. A channel without any contact has no score — the measure is most informative for channels with several contacts, so keep the degree columns in view when sorting by it. *(2)* Boundary bias: dead-leaf contacts never show ties among themselves (their own messages are out of scope), so a channel whose contacts are mostly out-of-target can appear to span holes that the wider Telegram graph might close. Constraint is most trustworthy for channels whose neighbourhood lies inside the target; a dead leaf itself gets no score (its ego network is only seen from the citing side), and a channel's citations of itself (`--self-references`) never count as a contact. *(3)* The score responds to `--edge-weight-strategy`, since the proportional investments *p* are computed from edge weights.

---

## Local clustering

*A high local clustering score means this channel's immediate neighbourhood is closed in on itself — its contacts also cite each other, forming tight mutual-amplification triangles.*

Local clustering measures the density of citations *among a channel's contacts*: how many of the channel's neighbours also cite each other directly. A score of 1 means every pair of the channel's contacts cite each other in both directions (a one-way tie between two contacts counts half); a score of 0 means none are tied — or that the channel has fewer than two contacts, where there is no pair to be tied: that is written 0, not left empty. It captures the difference between a channel sitting inside a tight echo chamber (where all contacts mutually amplify each other) and one drawing from a diverse, unconnected set of sources.

**References:**
- Fagiolo, G. (2007) "Clustering in complex directed networks." *Physical Review E* 76(2), 026107. [doi:10.1103/PhysRevE.76.026107](https://doi.org/10.1103/PhysRevE.76.026107)
- Watts, D.J. & Strogatz, S.H. (1998) "Collective dynamics of 'small-world' networks." *Nature* 393(6684). [doi:10.1038/30918](https://doi.org/10.1038/30918)
- Soffer, S.N. & Vázquez, A. (2005) "Network clustering coefficient without degree-correlation biases." *Physical Review E* 71, 057101. [doi:10.1103/PhysRevE.71.057101](https://doi.org/10.1103/PhysRevE.71.057101) — how the usual coefficient is held down for a much-connected node by the degrees of its neighbours, whatever its neighbourhood is like, and a coefficient corrected for that (not computed here).

**In practice:** Local clustering pinpoints channels embedded in mutual-amplification triangles — the footprint a tight cell leaves in the citation graph. No other Pulpit measure singles out this pattern: a five-channel cell can look unremarkable on every prestige column yet have local clustering near 1.0 across all five members. One caution on the word *cell*: closed triangles establish cohesion, not intent. Ideologically aligned channels produce the same shape organically, and a static citation graph records no timing — so whether the cohesion is spontaneous affinity or deliberate arrangement has to be settled at the message level (synchrony, ordering, who consistently boosts whom), not from this score alone — that follow-up is exactly what the [coordination analysis](coordination-analysis.md) operationalises. Clustering's job is to hand the analyst the right candidates. Paired with Burt's constraint, it gives the canonical structural-holes-vs-echo-chamber decomposition.

**Example.** In a mapped extremist-channel ecosystem, five channels all cross-forwarding each other show up with local clustering between 0.6 and 0.8 per member — even though three of them have low PageRank and unremarkable citation counts, so none of the global-prestige measures flag them. By contrast, a mainstream news aggregator drawing from twelve unrelated sources (a national newswire, an academic blog, a sports outlet, a foreign-policy magazine, and so on) scores near 0 on clustering: its sources do not cite each other.

**Caveats:** clustering falls mechanically with degree (Soffer & Vázquez 2005) — a hub with two hundred contacts almost cannot score high, while a three-contact channel easily does — so compare channels of similar degree rather than ranking the raw column network-wide. The dead-leaf boundary bias applies here as the mirror image of Burt's constraint: ties among out-of-target contacts are out of scope, so neighbourhoods at the target boundary read as more open (lower clustering) than they may really be. A dead leaf itself gets no score: the triangles its own citations would close are unobserved.

---

## Reciprocity

*What share of this channel's citation ties are returned? A high score marks two-way alliances; a low score marks a purely one-way position — a source that never cites back, or an amplifier never cited back.*

Node-level reciprocity is the fraction of a channel's ties, incoming and outgoing, that are reciprocated: `r(v) = 2·|P ∩ S| / (|P| + |S|)`, where `P` is the set of channels citing v and `S` the set v cites (self-citations excluded). A mutual partner counts twice, once for each direction, and a one-way partner once: it is the share of *ties* returned, as in the whole-network statistic (Garlaschelli & Loffredo 2004), not the share of *partners* that are mutual, which is lower (a channel cited by two others and citing one of them back scores 2/3; one of its two partners is mutual). It ranges from 0 (every tie is one-way) to 1 (every partner is mutual), and is undefined (`null`) for isolated channels. It is the node-level rung of a ladder Pulpit already reports: the whole-network *Reciprocity* statistic says how hierarchical the ecosystem is overall, the per-community reciprocity says which communities are peer-like — this column says **which channels** form the mutual-amplification pairs. Purely dyadic, so fully at home in the [one-degree model](#what-this-catalogue-covers): a reciprocated dyad is simply two channels that each cite the other.

**Unweighted by design**, like the degree centralities: mutuality is about *whether* a return tie exists, not how heavy it is, so the ranking is invariant to `--edge-weight-strategy`. Direction-invariant (reversing every edge swaps citers and cited but leaves mutual pairs mutual).

**References:**
- Garlaschelli, D. & Loffredo, M.I. (2004) "Patterns of link reciprocity in directed networks." *Physical Review Letters* 93(26), 268701. [doi:10.1103/PhysRevLett.93.268701](https://doi.org/10.1103/PhysRevLett.93.268701) — reciprocity as a fundamental dyadic quantity of directed networks, measured against its density baseline. Their own index, ρ, takes away what a random graph of the same density would show; this column is the plain share r that ρ starts from.
- Squartini, T., Picciolo, F., Ruzzenenti, F. & Garlaschelli, D. (2013) "Reciprocity of weighted networks." *Scientific Reports* 3, 2729. [doi:10.1038/srep02729](https://doi.org/10.1038/srep02729) — the weighted extension (not implemented here; noted for the road not taken).
- Wasserman, S. & Faust, K. (1994) *Social Network Analysis*, ch. 13 — the dyad-census tradition reciprocity descends from.

**In practice:** forwarding networks are strongly hierarchical — most citation relationships run one way, from amplifiers up to sources — so the *exceptions* are informative. A channel with high reciprocity keeps symmetric relationships: it is amplified by the same channels it amplifies, the signature of an alliance or a peer circle rather than an audience. Read it with the prestige columns: high in-strength with near-zero reciprocity is the classic broadcaster profile; modest in-strength with high reciprocity is a member of a mutual-support cell. The map's info panel already lists each channel's *Two ways connections* — this column turns that count into a normalised, sortable score, so "size nodes by Reciprocity" lights up the alliance cores against the hierarchical bulk.

**Example.** In a monitored ecosystem, a cluster of five regional channels shows reciprocity between 0.7 and 1.0 — they systematically re-forward each other, a stable mutual-amplification pact. The ecosystem's most-cited channel, by contrast, scores 0.04: two hundred channels forward it, it forwards almost none of them back. Both are "important", but the two columns describe different kinds of standing — conferred attention versus maintained alliances — and only the reciprocity column separates them.

**Caveats:** three reading notes. *(1)* The chance baseline rises with degree and density: in a dense milieu some mutual pairs arise by coincidence, so read individual scores against the whole-network Reciprocity figure as the floor. *(2)* Dead leaves have no score (empty) — their outgoing citations are out of scope, so whether they cite back is unknown, not "never" (the same rule as the HITS hub score). A tie *to* a dead leaf still counts, as a tie not returned, in the score of the channel that cites it: with `--draw-dead-leaves` a channel citing many out-of-target channels reads lower than without them, and the whole-network Reciprocity, which leaves the dead leaves out, is no longer on the same footing. *(3)* Static mutuality is not coordination: a mutual tie says the relationship is symmetric, not that it is synchronised. The [coordination analysis](coordination-analysis.md) is the timing instrument; the two read well together, and a pair that is both mutual *and* coordinated is the strongest structural signal this toolkit can produce.

---

## Independent amplifiers

*How many channels effectively carry this one — and how many of them are independent of each other? Ten regional channels of one organisation that cite it and each other are one source of uptake; ten channels that never read each other are ten.*

The measure writes two columns. Each channel citing v (its *amplifiers*, self-citations aside) has a share `p_u` of v's in-strength. The **effective amplifiers** column is the inverse Simpson concentration of those shares, `1 / Σ p_u²` — the Hill number of order 2 (Hill 1973), the inverse of the disparity of Barthélemy *et al.* (2005): ten amplifiers citing alike count ten, one amplifier carrying nearly all the weight counts about one. The **independent amplifiers** column discounts the amplifiers that read each other, as the similarity-sensitive diversity of Leinster & Cobbold (2012) at order 2:

`independent(v) = 1 / Σ_u Σ_w p_u Z_uw p_w`, with `Z_uw` = 1 when u = w or u and w are tied (either direction), 0 otherwise.

Both lie between 1 and the number of amplifiers, and the independent number is never above the effective one: equal when no amplifier cites another, 1 when every amplifier cites every other. Their ratio is the share of the uptake that is independent. `null` for a channel nobody cites; defined on dead leaves (they are cited, and the ties between their amplifiers — monitored channels — are observed). The shares follow `--edge-weight-strategy`; under `NONE` the effective number is the in-degree.

Only a **direct** tie joins two amplifiers — the evidence Burt's constraint and local clustering read, inside the [one-degree model](#what-this-catalogue-covers). The first idea was the structural diversity of Ugander *et al.* (2012): the connected components of the amplifiers, each component one bloc. On a real corpus (395 channels, 7,799 ties) it said nothing: a few ties chain every amplifier of a much-cited channel together, and 98% of the 238 channels with ten or more amplifiers came out at exactly one bloc. Stricter readings of a bloc did no better: keeping only the ties inside triangles — Ugander's k-brace — left every one of them at one bloc, and so did mutual ties for 97% once the amplifiers without one are set aside (counted each as a bloc of its own, they make a number that follows how many amplifiers only cite). Counting direct ties keeps the gradient: on the same corpus the independent number of those channels ran from 1.1 to 2.8 (10th to 90th percentile), the independent share of their uptake from 13% to 64%.

**Against random networks.** On graphs rewired with the same degrees, reciprocity and tie weights (the modularity test's random graphs, 50 of them), the same channels had about twice as many independent amplifiers: the observed number was 0.52 of the rewired mean at the median (0.40–0.77 from the 10th to the 90th percentile), lower for 98% of the channels. That is the milieu's clustering — channels citing the same sources also cite each other —, not a property of any one channel. Read the column **between channels of one export**, not against a structure-free level: a channel whose uptake is more independent than its peers' is reached by more separate circles.

**References:**
- Leinster, T. & Cobbold, C.A. (2012) "Measuring diversity: the importance of species similarity." *Ecology* 93(3), 477–489. [doi:10.1890/10-2402.1](https://doi.org/10.1890/10-2402.1) — diversity counting similar species as partly the same; order 2 with a 0/1 similarity is what this column computes.
- Hill, M.O. (1973) "Diversity and evenness: a unifying notation and its consequences." *Ecology* 54(2), 427–432. [doi:10.2307/1934352](https://doi.org/10.2307/1934352) — effective numbers; order 2 is the inverse Simpson concentration.
- Barthélemy, M., Barrat, A., Pastor-Satorras, R. & Vespignani, A. (2005) "Characterization and modeling of weighted networks." *Physica A* 346, 34–43. [doi:10.1016/j.physa.2004.08.047](https://doi.org/10.1016/j.physa.2004.08.047) — the disparity of a node's weights, whose inverse is the effective number.
- Ugander, J., Backstrom, L., Marlow, C. & Kleinberg, J. (2012) "Structural diversity in social contagion." *PNAS* 109(16), 5962–5966. [doi:10.1073/pnas.1116502109](https://doi.org/10.1073/pnas.1116502109) — uptake follows the number of separate circles among one's contacts, not their number; the idea this column keeps, without the components.

**In practice:** the column for relevance without a leader. Prestige columns rank a channel by how much it is cited; this one asks by how many *separate* circles. A channel carried mostly by one organisation's interlinked channels has many amplifiers and few independent ones; a channel cited by channels that otherwise ignore each other is relevant across the milieu, not inside one corner of it. Read it with the effective number beside it: a low ratio means the uptake comes from channels that read each other.

**Example.** Two channels each have twelve amplifiers with an effective number near 8. One is cited by a party's regional channels, which forward each other daily: 1.4 independent amplifiers. The other is cited by commentary channels, two ideological camps and a regional aggregator that hardly cite one another: 4.9. Their in-degree, in-strength and PageRank are close; only this column tells the party organ from the channel the whole milieu reads.

**Caveats:** *(1)* Independence is what the citations show: two amplifiers run by the same people but never citing each other count as two. *(2)* A tie joins two amplifiers whatever its weight — one forward between them is enough. *(3)* The number grows with the number of amplifiers, though more slowly than the effective number (rank correlation with the in-degree 0.67 on the corpus above, 0.74 for the effective number): compare channels of similar uptake, or read the ratio.

---

## h-degree

*How many channels cite this one again and again? One heavy fan, or a crowd of one-off mentions, both give little; many channels each citing it many times give a lot.*

The largest h such that h distinct channels each cited v at least h times (the in-side h-degree: the h-degree of Zhao, Rousseau & Ye 2011, taken on the incoming ties as in Zhao & Ye 2012, after Hirsch's 2005 h-index), on the raw counts of each tie — forwards plus mentions, plus near-copies and image copies when those edges are on —, self-citations aside. 0 for a channel nobody cites; defined on dead leaves. Invariant to `--edge-weight-strategy`, like the degree centralities.

It reads breadth and depth together: in-degree counts the channels and ignores how often each cites, in-strength adds the citations up and lets one heavy fan dominate. A high h-degree needs both — sustained uptake by many channels —, and is expensive to fake: it takes many channels each citing many times.

**References:**
- Zhao, S.X., Rousseau, R. & Ye, F.Y. (2011) "h-Degree as a basic measure in weighted networks." *Journal of Informetrics* 5(4), 668–677. [doi:10.1016/j.joi.2011.06.005](https://doi.org/10.1016/j.joi.2011.06.005) — the h-index of a node's tie weights.
- Zhao, S.X. & Ye, F.Y. (2012) "Exploring the directed h-degree in directed weighted networks." *Journal of Informetrics* 6(4), 619–630. [doi:10.1016/j.joi.2012.06.007](https://doi.org/10.1016/j.joi.2012.06.007) — the in- and out-h-degree of a directed network.
- Hirsch, J.E. (2005) "An index to quantify an individual's scientific research output." *PNAS* 102(46), 16569–16572. [doi:10.1073/pnas.0507655102](https://doi.org/10.1073/pnas.0507655102) — the h-index.

**In practice:** a top-of-the-list column. On a real corpus it ran from 0 to 28 and followed the in-degree closely (rank correlation 0.90; 0.85 with the in-strength): across the whole table it says little the in-degree does not. Its use is among the most-cited channels, where it tells a channel many channels keep returning to from one that many cited once, or one that a single aggregator cites by the hundred.

**Caveats:** *(1)* Integer and coarse: many channels share each low value. *(2)* It grows with the length of the window, like every count: compare channels within one export or one timeline period.

---

## Within-module role

*Is this channel a hub inside its own community, a bridge between communities, or a peripheral member? The within-module role names the position directly, on top of any community partition.*

The within-module role characterises every channel by two scores measured *against its own community*: the **within-module degree z-score** (how unusually well-connected the channel is *within* its community) and the **participation coefficient** (how evenly the channel's ties spread *across* communities: 0 = every tie inside one community, approaching 1 = ties spread evenly over many). Both are exported as sortable numeric columns — `within_module_z` and `participation` — and the pair is additionally collapsed into seven canonical labels, from *ultra-peripheral* (a channel that barely interacts outside its own community) to *connector hub* (a channel that is both internally central and spans communities widely). The participation coefficient is the direct, continuous answer to the mainstreaming question — *which channels bridge milieus?* — with the role labels as its readable legend.

**References:**
- Guimerà, R. & Amaral, L.A.N. (2005) "Functional cartography of complex metabolic networks." *Nature* 433(7028). [doi:10.1038/nature03288](https://doi.org/10.1038/nature03288)
- Guimerà, R. & Amaral, L.A.N. (2005) "Cartography of complex networks: modules and universal roles." *Journal of Statistical Mechanics* P02001. [doi:10.1088/1742-5468/2005/02/P02001](https://doi.org/10.1088/1742-5468/2005/02/P02001) — the fuller statement of z, P and the seven regions.
- Benjamini, Y. & Hochberg, Y. (1995) "Controlling the false discovery rate: a practical and powerful approach to multiple testing." *Journal of the Royal Statistical Society B* 57(1):289–300. [doi:10.1111/j.2517-6161.1995.tb02031.x](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x) — the adjustment behind `inside_share_q`.

**In practice:** The role labels turn a coloured-blob community map into a concrete job description: a *provincial hub* is a kingpin of one community that rarely speaks outside it; a *connector hub* is both central within and spanning out, the most strategically significant broker; a non-hub *connector* is a low-profile bridge with modest internal weight but ties that systematically cross community boundaries. The label pairs naturally with global prestige measures: a top-decile PageRank channel can be either a *provincial hub* (locally dominant but not network-spanning) or a *connector hub* (both), and the label tells you which.

**Example.** In a 400-channel political ecosystem, two channels look nearly identical on the static prestige columns — comparable PageRank, similar citation strength. The role taxonomy separates them. The first lands as a *connector hub* — both internally central in its community *and* with ties that span multiple distinct communities. The second is a *provincial hub* — the kingpin of its own community, but with ties that do not systematically cross out. Reading PageRank alone, the two look like equivalent leaders; reading the role labels, they are different jobs. Removing the first severs both internal cohesion and the cross-community ties it carried; removing the second only fragments one community.

**Empty values.** A channel with no tie has no role. Under a label-group basis, a channel whose neighbours all lack a label (it cites only dead leaves or environment channels) keeps its z but has no participation and no role: none of its ties is known to be inside any community, so the coefficient is undefined, not zero. The role is read from z and P as reported (four decimals), so a label always agrees with the two numbers beside it. A dead leaf has no role under any basis: its neighbours are only the channels that cite it, so its figures would be read off half its ties. It stays out of its community's mean and standard deviation and still counts as a neighbour of the channels citing it.

**What a role rests on.** A role is a bin on two figures, and many channels sit next to a boundary: on a real corpus four in ten were within 0.05 of a participation threshold. Three more columns say what each name is worth.

- **Inside share** (`inside_share`): the share of the channel's neighbours that are in its own community, among those that hold one (under a label-group basis an unlabelled neighbour, a dead leaf for instance, counts on neither side). It is the plain figure the role names speak of (*most links within its module*), and the participation coefficient does not give it: P is 0 whenever all the neighbours sit in one community, the channel's own or another, and it falls as the community grows. Under a label-group basis two columns follow it. `inside_share_expected` is the share of the other labelled channels that hold the channel's label: what a channel choosing its neighbours without regard to the label would show. `inside_share_q` tests the difference with the labels permuted and the graph fixed, the null of the [homophily statistics](whole-network-statistics.md#assortativity-and-e-i-network-table-homophily-rows): for one channel that is an exact hypergeometric test, taken two-sided by doubling the smaller tail and corrected over the channels (Benjamini–Hochberg). There is no test under a detected basis, whose groups were fitted on these very ties.
- **Role stability** (`role_stability`): the share of the basis's other seeded fits under whose partition the channel has the same role. The reported partition is one of several near-equal ones ([best of many fits](community-detection.md#best-of-many-fits-and-how-stable-the-answer-is)), and a role read off it can be another under the next. Empty under a label group, which has no fits. Under a `CONSENSUS` basis the fits are those of the consensus step alone and do not carry the uncertainty of its inputs.
- **Role kept, one neighbour less** (`role_leave_one_out`): the share of the channel's neighbours without which its role would be the same. Each neighbour is taken away in turn (the tie in both directions, the partition left as it is) and the role read again. 1 means the role survives the loss of any one tie; a channel with a single neighbour reads 0. One citation in the period makes a neighbour, so a role that hangs on one tie hangs on one message. This is a leave-one-out check of Pulpit's own, not a published index.

The run log, `PARAMETERS.md` and `summary.json` (`module_roles`) count each role and how many of them are **firm**: the same without any one neighbour and, where the basis has fits, under at least 75% of them.

**What the names are worth.** The thresholds were drawn on other networks, so it helps to know what a network without groups gives. On a real corpus (384 channels with a tie, directed Leiden as the basis) and on 100 group-less graphs with its degrees and its reciprocated ties, communities detected again on each:

| Role | Data | Group-less graphs: mean (range) |
| :--- | ---: | ---: |
| Ultra-peripheral | 37 | 13 (10–15) |
| Peripheral | 199 | 20 (15–30) |
| Connector | 116 | 51 (38–74) |
| Kinless | 26 | 287 (264–301) |
| Hubs, all kinds | 6 | 13 (8–17) |

- *Peripheral* and *ultra-peripheral* are what the communities add. A graph without groups has almost none, beyond the channels with one neighbour, which are ultra-peripheral by arithmetic.
- *Kinless* is what a graph without groups gives nearly every channel. In the data it marks the channels no community holds.
- A *hub* is mostly a channel with many neighbours. z followed the number of neighbours (rank correlation 0.84) and the group-less graphs produced more hubs than the data. z cannot reach 2.5 in a community of fewer than 8 channels, where its ceiling is √(n − 1).
- The names move more than the figures. Of the 384 roles, 274 were firm; over the hundred fits the connectors numbered from 89 to 175. A channel's z varied by 0.09 across the fits and its P by 0.04 (median standard deviations).
- The number of communities caps P at 1 − 1/c. With five communities P cannot exceed 0.80 and the kinless role cannot occur.
- One citation makes a neighbour. Four in ten of that corpus' ties rested on a single citation, and leaving them out changed 132 of the 384 roles. The role describes the breadth of a channel's contacts, on the tie every unweighted measure of the export uses.

**Under a label group, read the inside share.** Where the labels differ much in size the role follows the size. On the same corpus, with a label group in which one label held half the channels, the participation coefficient fell with the size of the channel's label (rank correlation −0.64). Of the 47 channels of the labels held by fewer than 8 channels, 46 were a connector, kinless or ultra-peripheral, and one was peripheral. With the ties rewired and the labels left where they were, 84 channels (68–101) still read *peripheral*, against 188 in the data: those of the large label, where half of anyone's neighbours hold it by composition alone. The inside share against its expected value says what the role cannot. 229 channels cited their own label more than the composition gives (q < 0.05) and none less, and 70 of those 229 were named connector or kinless. On the rewired graphs the same test singled out at most two channels in 384. It has little to say for a channel with few neighbours: a high q there means *cannot tell*, not *no preference*.

**Caveats:** the seven labels are conventions, not measurements. The z/P thresholds behind them come from the original study's calibration on metabolic networks (Guimerà & Amaral 2005) and have travelled to social networks as *useful bins* rather than validated cut-points — so sort and reason with the continuous columns, `within_module_z` and `participation`, read the labels as a legend, and rest nothing on a name that the stability and one-neighbour columns do not hold up. Both continuous scores count distinct neighbours, unweighted and whatever the direction of the tie — Guimerà & Amaral's own definition, on which the role thresholds were calibrated. A third column, `participation_weighted`, weighs each neighbour by its tie (both directions summed): it says how evenly a channel's citation *volume* spreads across communities, responds to `--edge-weight-strategy`, and does not drive the role. (Earlier releases fed the weighted coefficient into the role. On a real corpus 159 of 384 channels change role between the two.) Channels with no tie at all get no role. The basis must be a *cohesive* partition: a bare `MODULEROLE` picks the first of LEIDEN_DIRECTED, LEIDEN, LOUVAIN, SBM_ASSORTATIVE, CONSENSUS, LEIDEN_CPM, LEIDEN_TEMPORAL, then a label group. `basis=KCORE` is refused (k-shells are nested layers, not modules), and `basis=SBM` runs with a warning, since SBM blocks can be role classes that cite outwards rather than modules. Roles are also relative to the chosen basis partition: a different community strategy can assign different roles (on the corpus above, 256 of 384 channels had the same role under directed Leiden and under the label group of 37 labels, and 189 under one of 4; strategies are seeded, so identical re-runs agree). And in very small or degree-uniform communities the z-score degenerates to 0 — a five-channel community cannot produce a meaningful within-module hub.

---

## Amplification factor

*How many times each of this channel's messages is re-broadcast, on average, by other channels in the network — a per-post measure of intra-network virality.*

Amplification factor is the ratio of *forwarding events received* to *posts made*: if a channel publishes 200 messages and other channels in the network forward those messages a combined 800 times, the score is 4.0. A value of 1.0 means each post is, on average, re-broadcast once somewhere in the network; values above 1 mean the network forwards the channel's output faster than the channel produces it. On an export with dates, or a timeline period, the two counts are not of the same posts: the forwards are all those made inside the dates, of posts of any age, and the posts only those made inside them. Forwards of a channel's earlier posts then raise the ratio with no post to answer for them, and a channel whose old posts keep circulating reads high in a period where it posted little. The measure reads off raw forwarding activity, so it captures behavioural reach rather than structural position.

**References:**
- Bakshy, E., Hofman, J.M., Mason, W.A. & Watts, D.J. (2011) "Everyone's an influencer: quantifying influence on Twitter." *WSDM '11*. [doi:10.1145/1935826.1935845](https://doi.org/10.1145/1935826.1935845)
- Cha, M., Haddadi, H., Benevenuto, F. & Gummadi, K.P. (2010) "Measuring user influence in Twitter: the million follower fallacy." *ICWSM 2010*. [link](https://ojs.aaai.org/index.php/ICWSM/article/view/14033) — retweets and mentions as influence that followers do not predict. The authors count them raw: divided by a user's tweets, they report, the ranking went to local opinion leaders and missed the most retweeted accounts. The amplification factor is that divided reading, taken on purpose: it says whose posts travel post for post, and the raw count is the *In-strength* column.

**In practice:** Amplification factor is the most direct Pulpit measure of *whose voice carries the furthest, post for post*. Paired with content originality, it sorts channels into four roles: high amplification + high originality = a primary source whose content travels (usually the most consequential channel for an analyst); high originality + low amplification = an original niche nobody re-broadcasts; low originality + high amplification = an aggregator whose curated forwards are themselves re-amplified; low on both = a passive consumer.

**Example.** In an analyst's target ecosystem, a commentary channel with 3,000 subscribers publishes 200 detailed messages; ten mainstream aggregators forward it regularly, producing 850 forwarding events. Its amplification factor is 4.25 — each post is, on average, re-broadcast more than four times. A political party's official channel with 50,000 subscribers publishes 1,200 messages, but only a handful of small accounts forward them, totalling 220 events — score 0.18, so most party messages never leave their own audience. Subscriber count would rank the party channel first; amplification factor reverses the ordering and correctly identifies the commentator as the network's most-amplified voice on a per-post basis.

**Which posts are counted.** The posts are the channel's stored messages of the analysis, the ones deleted since included, plus the posts known only from the forwards made of them: a forward carries the number and the date of the post it forwards, and it outlives that post. Counting only the messages still up would divide the forwards of everything a channel ever posted by the few posts that are left: on a real corpus the seven highest factors, 15 to 259, belonged to channels with one to seven messages left, removed before the crawl or emptied since. A channel whose stored messages are less than half of its known posts has no score (empty): what it posted and nobody forwarded is unknown, and forwards per forwarded post is at least 1 for any channel. On that corpus 126 of 395 channels had such a post; for 105 of them the stored messages were over three quarters of the known posts, for 14 under a quarter, and 8 channels were left without a score. The run log and `PARAMETERS.md` say how many.

**Caveats:** a ratio with a small denominator is volatile — a channel that posted a handful of messages and landed one viral hit can top this column. Read it alongside *Messages* and *In-strength*: high amplification on a large output is the strong signal; high amplification on ten posts is an anecdote. Channels with no in-window messages of their own (dead leaves in particular) have no score (empty): a rate per post is undefined without posts. With [near-copies as edges](configuration.md#near-copies-as-edges) on, a copy another channel made of this channel's text (same post re-typed without the forward header) counts as a forward received.

---

## Content originality

*The share of a channel's posts that are not forwards from someone else — a simple producer-vs-redistributor measure.*

Content originality is the fraction of a channel's own messages that are not native Telegram forwards. Every message carrying a forward header counts as a forward, whatever its source: a channel Pulpit stored, a private channel it cannot open, a user account that hides its identity, or a source the crawler has not resolved yet. A score of 1.0 means everything the channel publishes is original; 0.0 means everything is a forward; intermediate values give the production-to-redistribution mix. The score reads off the channel's own publishing ledger — not the citation network around it — so it is independent of structural choices that change other measures, and it can be read on its own.

**References:**
- Boyd, D., Golder, S. & Lotan, G. (2010) "Tweet, Tweet, Retweet: Conversational Aspects of Retweeting on Twitter." *HICSS-43*. [doi:10.1109/HICSS.2010.412](https://doi.org/10.1109/HICSS.2010.412)
- Kwak, H., Lee, C., Park, H. & Moon, S. (2010) "What is Twitter, a Social Network or a News Media?" *WWW 2010*. [doi:10.1145/1772690.1772751](https://doi.org/10.1145/1772690.1772751)

**In practice:** Content originality is Pulpit's most direct answer to *whose voice is genuinely original, post-for-post, and whose is curatorial?* It is the behavioural counterpart to the structural measures. Paired with amplification factor it spans four roles — primary source whose content travels (high on both), original niche (high originality, low amplification), curated aggregator (low originality, high amplification), and passive consumer (low on both).

**Example.** A commentary outlet that publishes its own analyses emits 600 messages over the analysis window, 30 of which are forwards from peer channels — originality score 0.95: almost every post is original, with a thin layer of curated forwards. A content aggregator on the same topics emits 800 messages, 720 of which are forwards from a handful of sources — originality 0.10: by volume, almost all content is other people's. Subscriber count might rank the aggregator first, but originality flips the framing: the first channel is the local *producer*, the second the local *amplifier*.

**Caveats:** the score counts native Telegram forwards only, so it is an *upper bound* on originality: text copied without the forward header, screenshots of other channels' posts, and re-uploads all read as original content, and a `t.me` reference does not lower the score either (a post that links another channel is still an original post). Republication that bypasses the forward mechanic is invisible to this measure — as it is to the citation graph itself — unless [near-copies as edges](configuration.md#near-copies-as-edges) is on, in which case a post whose text is near-identical to an earlier post in scope counts as a forward here too, and so does a picture post re-uploading an earlier post's image with [image copies as edges](image-copies.md) (the score becomes a tighter bound, not an exact one: screenshots of text and cropped images still pass as original).

---

## Diffusion lag

*The median time a channel waits before re-broadcasting someone else's content — a timing signature that separates early adopters from late amplifiers.*

Diffusion lag is the median number of hours between when a piece of content is first published and when a given channel forwards it. Channels with low lag are *early adopters* — fast-reacting in the network's content cycle; channels with high lag are *late amplifiers* — picking up content well after it has circulated. The median is used instead of the mean because waiting times follow a heavy-tailed distribution where a few extremely delayed forwards would otherwise dominate the average.

**Which forwards are read.** Every dated forward the channel made of another channel inside the analysis dates, whatever the source: a channel of the graph or one outside it. With a window (`DIFFUSIONLAG(window=30)`, the default; a bare `DIFFUSIONLAG` takes `--diffusion-window`) a forward made more than that many days after the post is left out, and `window=0` reads them all. A forward dated before the post it forwards is dropped, and a channel with no dated forward has no value.

**References:**
- Vosoughi, S., Roy, D. & Aral, S. (2018) "The spread of true and false news online." *Science* 359(6380). [doi:10.1126/science.aap9559](https://doi.org/10.1126/science.aap9559)
- Iribarren, J.L. & Moro, E. (2009) "Impact of human activity patterns on the dynamics of information diffusion." *Physical Review Letters* 103(3), 038702. [doi:10.1103/PhysRevLett.103.038702](https://doi.org/10.1103/PhysRevLett.103.038702)

**In practice:** Diffusion lag answers a question no structural measure can: *when* does a channel typically react? It is the temporal companion of the volume and position measures. Paired with amplification factor, it splits forwarders into agenda-setters (low lag, high amplification — fast and well-amplified), consolidators (high lag, high amplification — slow takes that still travel), followers (low lag, low amplification — quick but unheard), and peripheral re-broadcasters (high lag, low amplification). The dimension is invisible to any static-graph measure.

**Example.** Two channels in a nationalist commentator network each forward roughly 60% of a primary broadcaster's posts, with comparable in-degree. One has a diffusion lag of 1.8 hours, the other 17. On every static and behavioural-volume measure they look interchangeable; temporally they are not. The first is part of the broadcaster's same-day distribution chain — an agenda-setter that extends the broadcaster's news window. The second re-broadcasts after the news cycle has moved on — a consolidator whose role is reinforcing narratives rather than seeding them.

**Caveats:** the references above validate *timing* as an analytical dimension; the per-channel median lag is Pulpit's own operationalisation of it, so read it as a role descriptor rather than a ranking of importance. The lag also conflates two things the data cannot separate — how fast a channel reacts to content it has seen, and how late it discovered that content. And the reaction window (default 30 days) deliberately right-censors archival re-shares: a channel that mostly resurfaces old material contributes few qualifying forwards rather than a huge median. With [near-copies as edges](configuration.md#near-copies-as-edges) on, a channel's near-copies of other channels' posts contribute their publication lag (copy date − origin date) exactly like forwards; copies of its own earlier posts are excluded, like self-forwards. [Image copies](image-copies.md) contribute their lag the same way.

---

## Uptake lag

*The median time the other channels wait before forwarding a channel's post — whose content the network takes up at once, and whose old posts keep circulating.*

Uptake lag is the [diffusion lag](#diffusion-lag) read from the other side. Every forward has one lag, the hours between the original post and the forward. The diffusion lag credits it to the channel that forwarded; the uptake lag credits it to the channel that wrote the post, and is the median over the forwards the other channels of the graph made of its posts — the forwards the [amplification factor](#amplification-factor) counts. A low value marks a channel whose posts are taken up at once. It comes with **Forwards timed**, the number of forwards the median is taken over, and is empty for a channel none of whose posts was forwarded with a date.

**Which posts are read.** With a window (`UPTAKELAG(window=30)`, the default; a bare `UPTAKELAG` takes `--diffusion-window`) each post is followed for that many days, and only the posts that have had their whole window count: those made inside the analysis dates and at least the window before they end — at `--enddate`, or on the last day with an analysed message when that comes first. A post of the last days could only show short lags, and one made before the start date only long ones; both are left out, so every post is followed for the same time whatever the channel's history. The run log and `PARAMETERS.md` say which posts were followed (*posts made up to 2024-12-01, each followed for 30 days*). A window as long as the dates leaves no post to follow: the log says so and the column is empty, so with a monthly timeline ask for a shorter one (`UPTAKELAG(window=7)`). With `window=0` every dated forward made inside the dates counts, whatever the age of the post: nothing is corrected then, and a high value marks a channel whose old posts keep being forwarded.

**References:**
- Schubert, A. & Glänzel, W. (1986) "Mean response time — a new indicator of journal citation speed with application to physics journals." *Czechoslovak Journal of Physics B* 36(1):121–125. [doi:10.1007/BF01599743](https://doi.org/10.1007/BF01599743) — a speed indicator credited to the cited side: the time between a paper's publication and its first citation, averaged over a journal's papers. The uptake lag takes every forward, not the first.
- Glänzel, W. (2004) "Towards a model for diachronous and synchronous citation analyses." *Scientometrics* 60(3):511–522. [doi:10.1023/B:SCIE.0000034391.06240.2a](https://doi.org/10.1023/B:SCIE.0000034391.06240.2a) — following a given set of publications forward in time (diachronous) against looking back from the citing side (synchronous): the lag with a window is the first, the lag without one the second.
- Ke, Q., Ferrara, E., Radicchi, F. & Flammini, A. (2015) "Defining and identifying Sleeping Beauties in science." *PNAS* 112(24):7426–7431 — papers recognised only years after publication: what a high lag without a window points to, there measured paper by paper.

**In practice:** the two lags answer different questions, and not about quite the same forwards: the diffusion lag times every forward a channel made, of channels outside the graph too, and the uptake lag those the other channels of the graph made of it. The diffusion lag says how a channel behaves as a reader; the uptake lag says how it is read. A channel with a low uptake lag and many citers is where the network gets its news; one with a low lag and one or two citers usually has a relay, a channel set up to pass its posts on. On a real corpus a fifth of the timed forwards came within three minutes of the post and half within the hour: a lag of minutes is automation, not a reader's choice. Without a window, the high end picks out the channels the others use as an archive.

**Example.** Two channels are each cited by about forty others. The first has an uptake lag of 0.4 hours over 900 forwards: whatever it posts is across the network within the half hour, the mark of a source the others follow live. The second has 31 hours over 250 forwards with the default window, and 400 with `window=0`: its posts are picked up the next day, and its older ones are still forwarded months later. On every count of citations they look alike; one sets the day's agenda, the other is a reference shelf.

**Caveats:**
- **A median over a few forwards is not a habit.** On a real corpus, two random halves of a channel's forwards ordered the channels alike at a rank correlation of 0.59 for the channels with ten forwards or fewer, 0.74 from eleven to fifty and 0.92 above fifty. Read a value resting on fewer than about ten forwards as an anecdote; sort by *Forwards timed* before comparing channels.
- **It is no copy of a column the battery has.** On the same corpus its rank correlation with the diffusion lag was 0.40 (channels that forward fast tend to be forwarded fast) and with the number of channels citing −0.08.
- **Forwards only.** A mention carries no date of what it mentions. Each forwarded message counts, so an album forwarded whole counts once per message, as in the amplification factor; a channel's forwards of its own posts do not count. With [near-copies as edges](configuration.md#near-copies-as-edges) or [image copies](image-copies.md) on, the copies other channels made of its posts count with their lag.
- **The lag cannot tell** how soon the other channels saw a post from how fast they reacted to it, like the diffusion lag.
- **It describes the readers, not the channel**, so it is not among the features of the behavioural-equivalence matrix. A channel out of target that the network forwards (a dead leaf) gets a value too: the date of its post travels in the forward.
- The references above are precedents from citation analysis, on journals and papers; the median over every forward of a channel's posts, and the rule for which posts are followed, are Pulpit's own.

---

## Visual originality

*The share of a channel's picture posts whose images it shows first — documenting its own activity, or redistributing a shared visual stock?*

Visual originality is `1 − posts copying another channel's earlier image / picture posts`, over the channel's picture posts without a forward header inside the window. An album is one post. A post has one origin: the earliest post, in any channel in scope, that shows one of its pictures — the same Telegram photo, or a perceptual hash within the image-copy distance (default 6) ([Image copies](image-copies.md)). The post *copies* when that earliest post is another channel's; when it is the channel's own, the post stays original, also if another of its pictures was first shown elsewhere later. Empty for a channel with no such picture post. The measure runs the image-copy detection itself, so it does not need image-copy edges on; it does need the stored pictures fingerprinted (`hash_media`) to see re-uploads — without fingerprints only server-side re-posts (same photo id) are caught, and the score is an upper bound.

**In practice:** For a movement whose chapters advertise themselves through photographs of their own training, hikes and actions, visual originality separates chapters that document themselves from those that recycle a shared poster kit or other chapters' photos. It is the visual counterpart of content originality: a channel can be textually original (it writes its own captions) and visually derivative (the pictures are someone else's), which is a common signature of a franchise network.

**Caveats:** cropped, mirrored or captioned versions beyond the hash distance read as original. Images that were never downloaded (*Image download* off) are compared by photo id only. A channel's logos and banners are ignored — an image on at least a fifth of its picture posts and on two or more of them, counted over its whole in-target history, for a channel with five such posts or more —, so they neither raise nor lower the score.

---

## Reading the battery as a whole

### Five dimensions, not one per column

The prestige columns — in-degree, in-strength, PageRank, HITS authority, amplification factor — all draw on the same underlying fact (*being cited*) and will usually correlate strongly. That is expected, not redundant: each refines the fact differently (breadth, intensity, endorser quality, distributor quality, per-post rate), and the **disagreements** between them are where a reading starts — broadly cited but not prestigious, prestigious but narrow, amplified beyond its size. Taken together the battery spans roughly five distinct dimensions:

1. **Conferred prestige** — in-degree, in-strength, h-degree, PageRank, HITS authority, amplification factor, and how independent the amplifiers are (independent and effective amplifiers)
2. **Curatorial activity** — out-degree, out-strength, HITS hub, (low) content originality
3. **Tie structure** — Burt's constraint, local clustering, reciprocity
4. **Community role** — within-module z, participation coefficient, inside share, module role
5. **Temporal signature** — diffusion lag (how fast the channel forwards), uptake lag (how fast it is forwarded)

Treat the columns as five questions, not as one verdict per column. The measure-comparison scatter (drag two measures onto the axes) is the built-in tool for finding the informative disagreements.

### Which columns respond to `--edge-weight-strategy`

| Measure | Responds? | Why |
| :--- | :--- | :--- |
| PageRank | Only to `NONE` | The weighted strategies differ per amplifier by a constant factor, which PageRank's own out-weight normalisation removes |
| HITS hub & authority | Yes | Computed from raw weights, with no per-amplifier normalisation |
| In/out-degree centrality | No | Unweighted by definition: distinct partners |
| In/out-strength | Yes | Sums of raw weights |
| Burt's constraint | Yes | Proportional investments *p* come from weights |
| Local clustering | No | Unweighted triangle census |
| Reciprocity | No | Unweighted share of the channel's ties that are returned |
| Independent and effective amplifiers | Yes | The amplifiers' shares of the in-strength come from the weights (under `NONE` the effective number is the in-degree) |
| h-degree | No | Raw citation counts per tie |
| Within-module z | No | Counts distinct same-module neighbours |
| Participation coefficient | No | Counts distinct neighbours per community |
| Weighted participation | Yes | Community attachments are summed edge weights |
| Inside share, role stability, role kept with one neighbour less | No | Counted in distinct neighbours, like z and the participation coefficient |
| Module role label | No | Binned from z and the unweighted participation coefficient (the basis partition itself may respond) |
| Amplification, originality, the two lags | No | Computed from the message ledger, not the graph |

### Self-citations and dead leaves

Two boundary rules apply across the catalogue. **Self-citations** (kept in the graph by `--self-references`) never enter PageRank, HITS, the degree centralities, Burt's constraint, the amplifier numbers or the h-degree: a channel forwarding itself casts no vote of prestige and is not its own contact. Local clustering and reciprocity already ignore them. **Dead leaves** — out-of-target channels drawn only because a monitored channel cited them — have no score in the measures that need a channel's *own* citations: out-degree centrality, HITS hub, Burt's constraint, local clustering, reciprocity, the within-module role and amplification. Their own messages are never read, so those values are unknown, not 0; content originality, visual originality and the diffusion lag, which are read off a channel's own messages, are empty for them too, as they are for any channel without a message in the analysis. Their *received* citations are fully observed, so in-degree, in-strength, PageRank and HITS authority keep their values. The two strengths are the exception to both rules: they are the plain sums of the weights on a channel's ties, so a self-citation kept by `--self-references` is in its in-strength and in its out-strength, and a dead leaf's out-strength is written 0 where its out-degree centrality is empty.

### Coverage is a floor, not a census

Crawled Telegram data understates citation. Forwards whose sender hides its identity cannot be resolved to a source channel; deleted messages and deleted channels take their citations with them; private channels never enter. These losses are not uniform — a channel configured for stricter privacy sheds in-citations — so prestige scores are best read as **lower bounds**, and a difference between two channels' scores should be larger than the plausible coverage gap before it is treated as a finding. This is also why in-degree, the most missing-data-robust column (see its caveats), anchors the reading.

### Every score is boundary-relative

All measures are computed inside the analyst-defined in-target universe, plus its dead-leaf fringe and, with an environment level, its environment. A channel's rank therefore answers "how important within *this* milieu, in *this* window" — never "how important on Telegram". Redrawing the boundary (label periods, date window, in-target flags) legitimately changes every score: the boundary is part of the research design, not a nuisance parameter (Laumann, Marsden & Prensky 1983).

**Checking how much the boundary matters.** Where the boundary is drawn can change the statistics of a network a great deal (Kossinets 2006), and the harm is worst when the channels left out are central ones (Smith, Moody & Morgan 2017). The channels an analysis leaves out and its own channels cite are exactly the ones Pulpit can go and fetch: the **environment** (see [The environment](environment.md)). That gives a check any project can run. Make the analysis twice with the same options, without the environment and with it, and compare the two exports:

```sh
python manage.py structural_analysis --name alone  …                          # the in-target channels
python manage.py structural_analysis --name around … --environment-depth 1    # and the channels they cite
python compare_exports.py exports/alone exports/around
```

Over the channels the two exports share, the in-target ones, the comparison gives the rank correlation of every measure and the Adjusted Rand Index of every partition. A measure whose order holds does not depend on the channels the boundary left out, as far as the crawl reached. One whose order moves describes the boundary as much as the channels.

On a real corpus of 395 in-target channels, the environment one citation hop out brought in 2,175 channels more and thirteen times the ties. The in-target channels kept their order under most measures:

| Measure | Rank correlation, without and with the environment | Of the ten highest, kept |
| :-- | --: | --: |
| PageRank | 0.97 | 8 |
| Out-degree centrality | 0.96 | 5 |
| In-degree centrality | 0.94 | 7 |
| Burt's constraint | 0.92 | 9 |
| Reciprocity | 0.92 | 9 |
| Local clustering | 0.81 | 6 |
| HITS authority | 0.55 | 0 |
| HITS hub | 0.28 | 0 |

HITS did not hold, and the reason is the one given [under its caveats](#hits-authority-score): its scores settle on the most tightly knit group of the graph, and with the environment in the graph that group was no longer the target's. The communities moved too. The in-target channels' partition under directed Leiden agreed at an Adjusted Rand Index of 0.39 between the two networks, where two detections on the same network agreed at 0.96. So on this corpus the prestige and the local structure of a channel could be reported as they stood, while its HITS scores and its community were those of the network *as bounded*, and had to be said so.

The check has one blind side. The environment is made of the channels the target cites. A channel that cites the target without being cited by it is never fetched, so the incoming side of the boundary stays unobserved, and the prestige scores stay the floor described above.

**References:**
- Kossinets, G. (2006) "Effects of missing data in social networks." *Social Networks* 28(3):247–268. [doi:10.1016/j.socnet.2005.07.002](https://doi.org/10.1016/j.socnet.2005.07.002) — boundary specification among the mechanisms of missing data, and what it does to network-level statistics.
- Laumann, E.O., Marsden, P.V. & Prensky, D. (1983) "The boundary specification problem in network analysis." In Burt, R.S. & Minor, M.J. (eds) *Applied Network Analysis: A Methodological Introduction*. Sage.
- Smith, J.A., Moody, J. & Morgan, J.H. (2017) "Network sampling coverage II: The effect of non-random missing data on network measurement." *Social Networks* 48:78–99. [doi:10.1016/j.socnet.2016.04.005](https://doi.org/10.1016/j.socnet.2016.04.005) — the bias is worse when the missing nodes are the central ones.

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
