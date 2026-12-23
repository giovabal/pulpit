# Whole-network statistics

If network measures score individual channels, whole-network statistics score the ecosystem as a whole. They do not rank individual channels; they characterise the network as a system.

"Reciprocity" answers: is this an ecosystem of peers who cite each other, or a hierarchy where content flows one way from producers to amplifiers? "Algebraic Connectivity" answers: how firmly does the main body of the network hold together, or is it one weak link from splitting? These are questions about the information environment itself, not about any single actor within it.

<figure>
<img src="../webapp_engine/static/screenshot_04.jpg" alt="Whole-network statistics table">
<figcaption><em>Whole-network statistics table: density, reciprocity, clustering, centralisation, E-I index, and more.</em></figcaption>
</figure>
<br>

---

## Metric groups

Metrics are organized into selectable groups. Controlled via `--network-stat-groups` on the CLI, or the checkboxes in the Operations panel.

| Group | Metrics | Cost |
| :---- | :------ | :--- |
| `SIZE` | Nodes, Edges, Density | Low |
| `PATHS` | Reciprocity, mean clustering, mean path length, diameter, directed variants | Medium–High |
| `COHESION` | Transitivity, global efficiency, algebraic connectivity, degree CV | High |
| `COMPONENTS` | Weakly and strongly connected components, and the share of the channels in the largest of each | Low |
| `DEGCORRELATION` | Directed assortativity (4 coefficients) | Low |
| `CENTRALIZATION` | Centralisation per centrality measure, Mean Burt's Constraint | Low–Medium |
| `CONTENT` | Content Originality, Amplification Ratio | Low |
| `HOMOPHILY` | Per partition label group: assortativity, E-I against its expectation, inbreeding homophily and net-exporter index per label, label → label citation flows set against random graphs that keep every channel's ties — all tested against label permutations | Moderate (about a minute and a half on a few hundred channels, per timeline period in proportion) |
| `SIGNIFICANCE` | z and p of the other selected groups' tie statistics against three random-graph baselines | High (minutes); **not included in `ALL`** |

> Deselect `PATHS` and `COHESION` to skip the expensive O(n·m) path-length and eigendecomposition calculations on large networks. `SIGNIFICANCE` must be named explicitly (`--network-stat-groups ALL,SIGNIFICANCE`); the panel's *All* button leaves it unticked.

---

## SIZE

### Channels and ties

The raw count of channels (nodes) and directed connections (edges) in the graph. An edge from A to B means A has forwarded content from B or referenced B's username at least once, weighted by `--edge-weight-strategy`. These counts depend on whether dead leaves are drawn (`--draw-dead-leaves`) and on any date range filters applied at export time.

**Dead leaves.** With dead leaves drawn, a **Dead leaves (own citations not observed)** row counts them. A dead leaf is in the graph only because a monitored channel cited it; its own messages are never read, so its outgoing citations are unknown rather than absent. The statistics that read a channel's own citations — **Reciprocity**, **Average Clustering**, **Transitivity**, the **out-degree CV** and the **degree assortativity** coefficients — therefore describe the observed channels only (reciprocity on the subgraph among them, clustering and transitivity over the triangles centred on them, assortativity over the ties between them). Counting dead leaves would add one-way ties and zero out-degrees by construction. Path lengths, efficiency, components and density keep every node. Self-citations (`--self-references`) never enter these statistics either. They are counted in the **Ties** row, in **Ties per channel** (the ties divided by the channels) and in the density, which take the ties as stored.

### Density

The fraction of all possible directed edges that actually exist. For a directed graph with *n* nodes, the maximum number of edges is *n(n−1)*; density is the observed edge count divided by that maximum.

**In practice:** density is low in almost all real-world networks. What matters is the comparative value across exports or sub-networks. A rising density over time suggests a network becoming more tightly integrated; a very low density combined with low Burt's-constraint scores for a few nodes indicates a sparse network held together by a small number of critical brokers.

---

## PATHS

> Path-based statistics appear in Pulpit only here, at the network level, as **shape descriptors** of the citation topology — how compact or fragmented the recorded web of attribution is — and they are best read comparatively, across exports or over time. No per-channel path measure exists (see [Measures → what this catalogue covers](network-measures.md#what-this-catalogue-covers)): under one-degree attribution a multi-hop path is a chain of attributions, not a route content travelled, so no individual channel is credited for sitting on one. Read "distance" below as *degrees of citation separation*, not as hops content takes.

### Mean path length

The mean of the shortest path lengths between all reachable pairs of nodes, computed on the **largest weakly connected component** (treated as undirected).

**In practice:** average path length is the network's "diameter in practice" — the typical number of citation steps separating two channels. Short values indicate a compact, small-world citation topology; long values suggest a fragmented ecosystem of loosely connected sub-networks. Read it as compactness of the recorded structure, not as a transit time for content.

### Diameter

The longest shortest path in the network, computed on the largest weakly connected component (undirected).

**In practice:** the diameter is the network's span — the longest chain of citation separation it contains. A small diameter (common in social networks) means every channel sits within a few citation steps of every other.

### Directed mean path length

The mean of all directed shortest-path distances between node pairs in the **largest strongly connected component** (SCC), following edge direction. Where the undirected path length ignores direction, this metric measures separation when only the citation direction is followed.

**In practice:** comparing directed and undirected path lengths reveals how much directionality constrains the structure. A large gap means many links are one-way — channels that cite without being cited back — so the mutually-citing core is far smaller than the connected whole.

### Directed diameter

The longest directed shortest path in the largest strongly connected component.

### Reciprocity

The fraction of edges that are mutual — if A→B exists, does B→A also exist? Computed as (ties that are returned) / (ties) — twice the number of mutual pairs over the number of edges —, over the ties between observed channels (dead leaves and self-citations excluded — see [Dead leaves](#channels-and-ties)). This is the plain share r; how much of it a network of the same density would show by chance is what the *vs random digraph* column of [SIGNIFICANCE](#significance) tells (Garlaschelli & Loffredo 2004 build their index ρ on that comparison).

**Reference:** Garlaschelli, D. & Loffredo, M.I. (2004) "Patterns of link reciprocity in directed networks." *Physical Review Letters* 93, 268701. [doi:10.1103/PhysRevLett.93.268701](https://doi.org/10.1103/PhysRevLett.93.268701)

**In practice:** reciprocity measures how symmetric information exchange is. A low reciprocity means the network is predominantly hierarchical: content flows from producers to distributors in one direction. A high reciprocity suggests peer-like mutual amplification. In political networks, high reciprocity within a community usually signals tight ideological cohesion; it is also a natural place to *look* for arranged mutual amplification, though the static graph alone cannot tell arrangement from affinity — that distinction lives in message-level timing, which the [coordination analysis](coordination-analysis.md) tests directly.

### Mean clustering

For each channel, the clustering coefficient measures how interconnected its immediate neighbours are — are the channels A cites or is cited by tied to each other? It is the directed coefficient of Fagiolo (2007), the same as the per-channel [local clustering](network-measures.md#local-clustering): every kind of triangle through the channel counts, a one-way tie between two neighbours for half, and the weights are not read, so it does not move with `--edge-weight-strategy`. The average is taken over all observed channels (every channel but the dead leaves), those with fewer than two neighbours counting as 0.

**Reference:** Fagiolo, G. (2007) "Clustering in complex directed networks." *Physical Review E* 76, 026107. [doi:10.1103/PhysRevE.76.026107](https://doi.org/10.1103/PhysRevE.76.026107); Watts, D.J. & Strogatz, S.H. (1998) "Collective dynamics of 'small-world' networks." *Nature* 393. [doi:10.1038/30918](https://doi.org/10.1038/30918) — the mean of the local coefficients, for undirected graphs.

**In practice:** a high average clustering coefficient means channels tend to form tight triangles of mutual reference — characteristic of ideologically homogeneous clusters. A low clustering coefficient indicates a more tree-like or hub-and-spoke structure.

---

## COHESION

### Transitivity

The fraction of all connected triples in the graph that form closed triangles — `3 × triangles / connected triples` — computed on the **undirected** projection (a tie in either direction connects two channels), so the value is comparable with the transitivity reported in the literature. Also called the global clustering coefficient. Unlike Avg Clustering (which averages each channel's local coefficient separately), transitivity is a global fraction that gives more weight to high-degree channels. With dead leaves drawn it counts the triples centred on observed channels.

*Correction (2026):* earlier releases computed it with NetworkX's `transitivity` on the directed graph, which only follows outgoing ties and so measured something narrower — how often two channels cited by the same channel cite each other (a directed 3-cycle scored 0). On a real corpus that read 0.235 where the global clustering coefficient is 0.366 (`validation/measures_on_corpus.py`).

**References:** Newman, M.E.J. (2003) "The structure and function of complex networks." *SIAM Review* 45(2). [doi:10.1137/S003614450342480](https://doi.org/10.1137/S003614450342480) — the fraction of connected triples that are closed, set against the mean of the local coefficients of Watts & Strogatz (1998), the statistic [above](#mean-clustering).

**In practice:** high transitivity means channels that both reference a third channel tend to reference each other — information loops are closed and the network is echo-chamber-like. Low transitivity indicates a more open, tree-like structure.

### Global efficiency

The mean reciprocal directed shortest-path length over all ordered pairs of channels, including disconnected pairs (which contribute 0). Ranges from 0 (no pairs reachable) to 1 (all pairs at distance 1).

*E = (1 / n(n−1)) × Σ_{i≠j} 1/d(i,j)*

**Reference:** Latora, V. & Marchiori, M. (2001) "Efficient behavior of small-world networks." *Physical Review Letters* 87. [doi:10.1103/PhysRevLett.87.198701](https://doi.org/10.1103/PhysRevLett.87.198701)

**In practice:** global efficiency is the single most direct one-number summary of how compact and integrated the citation topology is, disconnected parts included. A rising value over time indicates the ecosystem is becoming better integrated; a falling value signals fragmentation. Because it averages *inverse* distances, it is dominated by short paths rather than long ones.

> Note: computation requires all-pairs shortest paths (O(n·(n+m))); for large graphs (n > 3,000) this is the most expensive metric in the summary.

### Algebraic connectivity (Fiedler value)

The second-smallest eigenvalue λ₂ of the graph Laplacian — the *Fiedler value* (Fiedler 1973) — of the **largest connected component** of the undirected W+Wᵀ projection, on its tie weights. Over a whole graph λ₂ is 0 exactly when the graph is disconnected, which a network with one channel without a tie already is; taken on the largest component it is always positive, and says how firmly that component holds together (the table marks the row † when the component is not the whole network, provided the `PATHS` group is selected too: the mark is computed with the path lengths). Larger values indicate stronger cohesion. The weights are the graph's rescaled ones — every tie divided by the heaviest tie of that graph and multiplied by 10 — and λ₂ grows in proportion to them. The value therefore depends on `--edge-weight-strategy` and on the graph's own heaviest tie: it compares two networks, or two periods of a timeline, only when they are weighted the same way and their heaviest ties are alike (under `NONE` every tie weighs 10, and the value is ten times that of the unweighted graph). Approximated using the trace-minimization algorithm (`tracemin_pcg`).

Two fundamental properties make λ₂ particularly meaningful:
- **Cheeger inequality:** λ₂/2 ≤ edge expansion ≤ √(2·d_max·λ₂), d_max the largest weighted degree — it lower-bounds the edge expansion, hence the weight of the cheapest cut (Mohar 1989; the form λ₂/2 ≤ h ≤ √(2λ₂) is that of the *normalised* Laplacian)
- **Spectral gap:** λ₂ is tied to the mixing time of a random walk — how quickly a random walker forgets its starting position. The exact statement is for the normalised Laplacian; for the plain one used here, read it as a tendency: larger λ₂, faster mixing, a more integrated topology.

**References:** Fiedler, M. (1973) "Algebraic connectivity of graphs." *Czechoslovak Mathematical Journal* 23(2):298–305. [doi:10.21136/CMJ.1973.101168](https://doi.org/10.21136/CMJ.1973.101168); Mohar, B. (1989) "Isoperimetric numbers of graphs." *Journal of Combinatorial Theory, Series B* 47(3):274–291. [doi:10.1016/0095-8956(89)90029-4](https://doi.org/10.1016/0095-8956(89)90029-4) — the bounds on the edge expansion from λ₂ of the plain Laplacian.

**In practice:** algebraic connectivity answers *how robustly cohesive is this network?* A value near 0 means the network is on the verge of fragmentation. Unlike component counts (which detect existing disconnection), λ₂ detects *imminent* fragmentation of the main component — it can be in one piece yet close to breaking apart.

**Example.** Before a platform content-moderation wave: Fiedler value = 0.14. After: 0.03, on a network whose heaviest tie weighs what it did before (under the default strategy it is usually a full share, 1.0, in both). The network is now one targeted removal away from splitting into disconnected fragments.

### Degree CV (in-degree and out-degree coefficient of variation)

The coefficient of variation (σ/μ) of the in-degree and out-degree distributions. CV normalises the spread of the distribution by its centre, allowing networks of different sizes or densities to be compared directly. The out-degree CV runs over observed channels only: a dead leaf's out-degree is unknown, and counting it as 0 would inflate the spread.

**Reference:** Pastor-Satorras, R. & Vespignani, A. (2001) "Epidemic spreading in scale-free networks." *Physical Review Letters* 86. [doi:10.1103/PhysRevLett.86.3200](https://doi.org/10.1103/PhysRevLett.86.3200) — why the spread of the degrees matters and not only their mean: where it is very large the threshold for something to spread over the network vanishes. The coefficient of variation itself is the textbook one, and the paper does not define it.

**In practice:** degree CV is the quickest diagnostic for the presence of hub structure. High in-degree CV reveals a few central channels cited by many others — potential amplification bottlenecks. High out-degree CV reveals a few channels driving most of the citation activity — a concentrated aggregator layer. Comparing in- and out-degree CV characterises the asymmetry of influence.

---

## COMPONENTS

### Weakly connected components

The total number of weakly connected components. Most real-world networks have one large component and many small satellite islands. A high WCC count means the network is fragmented: many channels have no relationship at all to the main ecosystem.

### Largest weakly connected component, share

The share of all channels belonging to the single largest weakly connected component. A value close to 1 means nearly all channels are part of one connected ecosystem.

### Strongly connected components

The total number of strongly connected components. In most directed networks, the SCC decomposition produces one large component (the core of the "bow tie" Broder et al. 2000 drew of the Web) and many singleton or small components.

**Reference:** Broder, A., Kumar, R., Maghoul, F., Raghavan, P., Rajagopalan, S., Stata, R., Tomkins, A. & Wiener, J. (2000) "Graph structure in the Web." *Computer Networks* 33(1–6):309–320. [doi:10.1016/S1389-1286(00)00083-9](https://doi.org/10.1016/S1389-1286(00)00083-9)

### Largest strongly connected component, share

The share of all channels in the largest strongly connected component — the network's mutually reinforcing core. Comparing this to the Largest WCC fraction reveals the ratio of the network that is connected but asymmetric versus genuinely mutually reinforcing.

---

## DEGCORRELATION

### Directed degree assortativity (four coefficients)

Assortativity measures whether channels tend to connect to channels with similar degree. For directed graphs there are four Pearson correlation coefficients, computed over all edges between observed channels (a tie to a dead leaf would pair a degree with an unobserved out-degree), each channel at its degree in the whole graph — its ties to dead leaves counted, its self-citations not:

| Coefficient | Source property | Target property |
| :---------- | :-------------- | :-------------- |
| **in→in** | in-degree of source | in-degree of target |
| **in→out** | in-degree of source | out-degree of target |
| **out→in** | out-degree of source | in-degree of target |
| **out→out** | out-degree of source | out-degree of target |

Values range from −1 (disassortative: high-degree nodes connect to low-degree nodes) to +1 (assortative: high-degree nodes connect to high-degree nodes).

**References:** Newman, M.E.J. (2003) "Mixing patterns in networks." *Physical Review E* 67. [doi:10.1103/PhysRevE.67.026126](https://doi.org/10.1103/PhysRevE.67.026126) — the degree correlation coefficient; Foster, J.G., Foster, D.V., Grassberger, P. & Paczuski, M. (2010) "Edge direction and the structure of networks." *PNAS* 107(24):10815–10820. [doi:10.1073/pnas.0912671107](https://doi.org/10.1073/pnas.0912671107) — the four directed coefficients (in or out degree of the source × in or out degree of the target).

**In practice:** most information networks are disassortative on in-degree — popular channels (high in-degree) tend to be referenced by channels that are themselves not widely referenced. Strong disassortativity on out→in (high-out-degree channels point to low-in-degree targets) can indicate hub-and-spoke amplification of marginal content. Positive assortativity on out→out means the busiest citers tend to cite one another — a distribution layer that watches itself; whether by arrangement or by shared habit is a timing question the static graph does not settle.

---

## CENTRALIZATION

### Centralisation (per centrality measure)

A centralisation summarises how unequally a centrality is distributed across the network: the gaps between the top channel and each of the others, added up and divided by the largest value that sum could take. It is computed for the five centrality measures selected in the run — in-degree centrality, out-degree centrality, PageRank, HITS hub and HITS authority —, in one of two ways, named on each row of the table.

**In- and out-degree centrality: Freeman's index.** The largest sum any network of n channels can give is known: a star, where one channel is cited by (or cites) every other and the others by no one, gives n − 1.

> C = Σᵢ (C_max − Cᵢ) / (n − 1)

This is Freeman's (1978) centralisation, comparable with the degree centralisations published for other networks. 1 is a star; 0 means every channel has the same degree. With dead leaves drawn, n counts them on the in-degree side, and since they cannot cite that side stays below 1; on the out-degree side, where a dead leaf has no value, the sum runs over the observed channels alone. The divisor is that of a directed star. Freeman's own degree index is for undirected graphs, where the star gives a smaller sum (n − 2 on these normalised centralities) and the divisor is that one: set the value beside in- or out-degree centralisations, not beside an undirected one.

**PageRank and HITS: against the top score.** For these scores no such maximum is established, so the gaps are read against the top score observed:

> H = Σᵢ (C_max − Cᵢ) / [(n − 1) · C_max] = 1 − (mean score of the other channels) / (top score)

1 means one channel holds everything, 0 that all channels share the same score. It is **not** Freeman's index: dividing by the top score observed where Freeman divides by the largest possible one makes it larger, and a network without any structure reads well above 0 (a random graph of 200 channels sending ten ties each reads about 0.5 on PageRank, and as much on the same formula applied to its in-degrees, against a Freeman value of 0.05; with forty ties each 0.3 against 0.08: `validation/centralisation_random_graph.py`). Use it to compare networks, periods, or a network with random versions of itself ([SIGNIFICANCE](#significance)); do not set it beside a published centralisation.

Until 0.31 the two degree centralities were computed the second way too, and labelled *approx.*: their values in earlier exports are Freeman's divided by the top channel's centrality, and not comparable with the present ones.

**Reference:** Freeman, L.C. (1978) "Centrality in social networks: Conceptual clarification." *Social Networks* 1(3). [doi:10.1016/0378-8733(78)90021-7](https://doi.org/10.1016/0378-8733(78)90021-7)

**In practice:** a centralisation turns a channel ranking into a single network-level verdict. High PageRank centralisation signals a network controlled by a small number of agenda-setting channels; low centralisation indicates a more distributed information ecosystem.

### Mean Burt's constraint

The average Burt's constraint score across the channels that have one (dead leaves and channels without a contact have none). A low mean indicates a network rich in structural holes — most channels keep citation portfolios that are not redundant with their contacts' — while a high mean indicates an ecosystem of dense, mutually citing clusters.

---

## CONTENT

### Content originality (network-level)

The fraction of all messages across in-target channels that are original, meaning they carry no Telegram forward header: total non-forwarded messages / total messages. As with the per-channel [content originality](network-measures.md#content-originality), a forward counts whatever its source: a stored channel, a private channel, a hidden user account or a source not yet resolved.

**In practice:** this single number characterises the network as a production system. A value near 1.0 means the network is primarily a content-creation ecosystem; a value near 0.0 means it is primarily a redistribution and amplification machine.

### Amplification ratio

The share of the network's messages that forward another channel of the network: the forwards the graph's channels made of one another (a channel's forwards of itself left out), divided by all the messages they published. It runs from 0 to 1, and it cannot pass 1 − content originality, which counts every forward: the difference between the two is what the network forwards from outside it, and what a channel forwards of its own.

**In practice:** the amplification ratio says how much of the network's output is its own content going round. Above 0.5, the network forwards its own channels more often than it publishes anything else. It is not the mean of the per-channel [amplification factors](network-measures.md#amplification-factor): those divide the forwards a channel receives by its own posts, and can pass 1.

---

## HOMOPHILY

*Do citations stay inside the analyst's labels — nation, region, organisation — more than the labels' sizes predict?*

The raw readings of that question mislead whenever the labels differ in size. A label holding half the channels keeps about half its ties inside by pure chance, so its E-I looks inward-looking; a label of one channel cannot cite inside at all, so its E-I is +1 by construction. The `HOMOPHILY` group answers the question for **every partition label group** (no `LABELGROUP<id>` strategy has to be selected) with statistics that carry their own chance baseline, and tests each against one null: **label permutation**. The labels are shuffled over the labelled channels while the graph stays fixed (the node-label permutation of the quadratic assignment procedure; Mantel 1967; Hubert & Schultz 1976; Krackhardt 1987; UCINET also tests the E-I index by permutation — Hanneman & Riddle 2005, ch. 8, who describe it as redistributing the ties at random with the groups and the density kept, a looser null than this one —, an index Krackhardt & Stern 1988 define with neither a test nor an expected value). Group sizes and every channel's ties are kept, so all the citations of a channel move together, and the test asks only whether *which label a channel carries* predicts whom it cites. 10,000 permutations per group, two-sided add-one p (Phipson & Smyth 2010; floor ≈ 0.0002), Benjamini–Hochberg q (Benjamini & Hochberg 1995) within the group (over the sides that can be tested: a label that sends, or receives, no tie to a labelled channel has no share on that side, and no test). A statistic at the floor is reported with its z, which says how far beyond it the data lie.

What the permutations do not give is an expected count that knows the channels. Their mean for the ties from one label to another follows the two labels' sizes and nothing else. Assortativity, E-I and inbreeding homophily carry their own size baseline, and are read against the permutations as they are. The [flows between labels](#citation-flows-between-labels) are first set against what the channels' own activity and popularity give.

Only **observed** channels holding a label in the group take part, and only the ties between two of them (dead leaves' own citations are never read, self-citations are left out). Ties to unlabelled or out-of-target channels are reported separately as the *out-of-scope share* — not counted as "external", as the community-table E-I counts them.

### Assortativity and E-I (network table, *Homophily* rows)

- **Nominal assortativity r** (Newman 2003, directed form), on ties and on citations: (Σ e_ii − Σ a_i b_i) / (1 − Σ a_i b_i) on the label mixing matrix. 1 = every tie stays inside its label, 0 = labels unrelated to ties, negative = ties prefer other labels. Unlike modularity it is normalised by its own maximum, so it compares across groups with different numbers of labels.
- **E-I index, labelled ties**, next to its **expected value** under the permutations. The gap between the two is the size-corrected reading.
- **Ties inside labels** against the number the channels' degrees give ([below](#citation-flows-between-labels)): the reading that discounts the channels' activity and popularity as well. It is given above each group's flow matrix and in the *Homophily* sheet.

The rows sit in the *Homophily* group of the whole-network table; their *vs label permutation* column gives z and p.

### Per label (network table, *Homophily by label group* section)

- **Inbreeding homophily** IH = (H − w) / (1 − w) (Coleman 1958; Currarini, Jackson & Pin 2009), for the label's **sent** ties ("citing": the share of its ties to labelled channels that stay inside) and its **received** ties ("cited"). The baseline w = (n − 1)/(N − 1) is the share of partners inside the label when they are chosen regardless of label. 0 = no preference beyond its size, 1 = cites only its own label, negative = avoids it. The same formula serves on both sides of zero, as in Currarini, Jackson & Pin (Coleman's own index divides by w below zero, so that a label never citing itself reads −1): the lowest value is −w / (1 − w), so a small label that never cites itself reads just under 0, and negative values compare only between labels of similar size. Undefined for a one-channel label.
- **Net-exporter index** (cross-label ties received − given) / (received + given): positive = channels of other labels cite this one more than it cites them — the label exports its content.
- **Out-of-scope share**: the share of the label's citations that go to channels holding no label in the group, or to out-of-target channels. Out-of-target sources are in the graph only with dead leaves drawn (`--draw-dead-leaves`) or the environment admitted (`--environment-depth`); without them the share counts only in-target channels unlabelled in the group, often none.

### Citation flows between labels

The label × label matrix of ties (and citations), each flow next to the ties **its channels' degrees give**, their ratio, and a test.

**Why not the permutations' mean.** Under shuffled labels a flow from label A to label B expects *all ties × n_A × n_B / (N × (N − 1))*: the sizes of the two labels, whatever their channels do. A label of few, much-cited channels then reads as sought after by every other label, and a label of busy channels as fond of all. On a real corpus a label of 4 much-cited channels received from another label 3.3 times the ties its size gave, and 1.05 times what its channels' popularity gave; of the 193 tested flows between different labels of that group, 40 stood on opposite sides of "as expected" under the two readings (`validation/label_flows_null.py` prints these, and the figures of the corpus further down).

**Expected ties.** The ties between the labelled channels are rewired 200 times, each from the data, so that every channel sends and receives as many ties as it does, as many of them mutual: the random graphs of the [modularity test](#modularity-significance), with the citation counts as weights. The expected ties of a flow are its mean over them, the expected citations likewise (each channel keeps its own counts, handed back onto its new ties in the order of their targets' in-degree). Every label keeps the ties it sends and receives, so the rows and columns of the expected matrix add up to those of the observed one. Label groups that label the same channels share the random graphs.

**The test.** For each flow, z = (ties − expected) / spread. The spread is the square root of a variance that comes from how often each pair of channels is tied across the random graphs: the sum over the pairs of the flow of f × (1 − f), narrowed by the two margins the random graphs hold fixed, (1 − the citing label's share of all ties sent) × (1 − the cited label's share of all ties received). On a real corpus, under a group of 37 labels, it stood within 8% of the spread measured directly across the random graphs for eight tested flows in ten and within 11% for nine (`validation/label_flows_graphs.py`). It is a formula so that it can be computed again under any labelling, which the p-value needs: **the z is not read against a normal curve**. Its p is twice the share of the 10,000 shuffled labellings whose own z, for the same flow against the same random graphs, lies at least as far on the same side of them (add-one, capped at 1; the shuffled z's are skewed, so the two sides are not alike). A flow is flagged when the labels as they are put it further from what the degrees give than labels dealt at random do. The z is Pulpit's own construction; the two parts it joins are standard (degree-preserving random graphs for the expectation, label permutation for the test).

Why both parts: a flow can lie far from the random graphs because of what a few channels do whichever label they hold, which the permutations know and a normal curve does not; and a count is exchangeable under shuffled labels only around the labels' sizes, so permuting it tests the wrong expectation.

**Which flows are tested.** Those the sizes of the two labels alone would give at least 3 ties (*all ties × the ordered pairs of channels between the two labels / all ordered pairs*), and each label's flow to itself from three channels on. The others are listed with their counts, expected ties and ratio, untested; the tested flows of a group share one Benjamini–Hochberg correction. The family is read off the labels' sizes because nothing else is the same under every shuffled labelling. Testing instead the flows whose observed count, or whose expected ties, reach a floor picks the flows with the widest deviations of the labelling at hand and compares them with labellings in which the same flow is an ordinary one: under a group of 37 labels such families flagged a flow in 7 to 10% of the graphs where none should be.

**Calibration.** Share of graphs with at least one flow flagged (q < 0.05) where no flow should be, on the graph of a real corpus (395 channels, 7,799 ties), 100 graphs per case, under its label groups of 37, 7 and 4 labels (`validation/label_flows_null.py`; the two tests set aside are read on the flows tested now). The target is 5%, which 100 graphs give to about ±4 points:

| Test | Labels shuffled, graph as it is | Ties drawn by the degrees alone, labels as they are |
| :-- | --: | --: |
| Counts against label permutation (earlier versions) | 2%, 2%, 6% | 99%, 100%, 0% |
| z against the random graphs, read on a normal curve | 29%, 4%, 7% | 36%, 11%, 3% |
| **z against the random graphs, judged by label permutation** | 3%, 3%, 2% | 8%, 7%, 1% |

Dividing by the spread is what keeps the test indifferent to how the family is drawn: without it, the 37-label group read 4.5% on the family above and 16 to 18% on the families that let in the flows of small labels with much-cited channels. These figures are one corpus'. Those of the variants that were set aside (other families of tested flows, the deviation without its spread, the second reading without its floor) are the ones measured when the test was designed, on 400 graphs of an earlier state of that corpus: the variants are not in the code, and no script measures them again. To repeat the check under your own label groups: [Calibration](calibration.md#label-flows).

**Ties inside labels.** The diagonal taken together: how many ties stay inside a label, the number the degrees give, and the same test (z from the diagonal's summed deviations, p by label permutation of that z). It is the reading of the E-I index and of assortativity that also discounts how active and how cited each label's channels are. Those two are tests of *labels unrelated to ties*, and the degrees are part of what they detect: on the same degree-only graphs the E-I index stood 1.1 to 1.6 standard deviations from its permutation expectation on average, on one side for each group (never far enough to be flagged on this state of the corpus; on an earlier one the four-label group stood at 2.1 and was flagged in 78% of the graphs), and assortativity was flagged in 11% and 28% of the graphs of two groups, where the ties inside labels were flagged in 4 to 5%. An E-I or an r that is 30 standard deviations out is not the degrees' doing; one that is 2 or 3 out can be.

**Among the ties that leave a label.** A second reading of every flow between two labels. Every label's ties are fixed, so those it keeps inside are missing from all its other flows: on a real corpus 48% of the ties stayed inside the labels of a group where the degrees gave 29%, and the flows between different labels stood at 0.72 of their expected ties taken together. A flow under its expected ties may then say only that its two labels keep to themselves. The second reading takes that as given: it is the quasi-independence of a mobility table (Goodman 1968: the diagonal set aside), with the channels' degrees in place of equal odds and random graphs in place of a fitted table. Its random graphs leave every tie inside a label where it is and rewire the ties between labels among themselves: every channel keeps the ties it sends and receives outside its label, as many of them mutual, and only which other label a tie reaches is redrawn. The expected ties of a flow are its mean over 200 such graphs, its spread their standard deviation, and z = (ties − expected) / spread. They reach the sheet and the CSV as the columns marked *(leaving)*, and the page as a second matrix, *Where the ties that leave a label go*.

Its p is twice the share of the 10,000 shuffled labellings whose own flow lies at least as far, on the same side, from its expected ties *in the first reading*. Under shuffled labels no label keeps to itself, so of a shuffled labelling the two readings ask the same thing; and the random graphs of this reading belong to the labelling at hand, so they cannot be built for each of the 10,000. The tested flows are those between two labels in the family above that expect at least 3 ties in this reading too, with a Benjamini–Hochberg correction of their own. The floor on the expected ties is there because the comparison is between two different z: where this reading expects next to nothing, two or three ties lie many spreads out, which the shuffled labellings' deviations do not reproduce (without it, the third kind of graph below read 12% under the 37-label group). The calibration adds a third kind of graph, in which the labels keep to themselves exactly as in the data and the ties that leave them go by the degrees alone. Share of graphs with at least one flow flagged, the same 100 graphs per case, label groups of 37, 7 and 4 labels:

| Reading | Labels shuffled | Ties by the degrees alone | Labels keep to themselves, the rest by the degrees |
| :-- | --: | --: | --: |
| Against the degrees (first reading) | 3%, 3%, 2% | 8%, 7%, 1% | 100%, 100%, 100% |
| **Among the ties that leave a label** | 5%, 3%, 4% | 4%, 5%, 3% | 8%, 3%, 8% |

With 100 graphs a share of 5% is known to about ±4 points: none of the second reading's figures can be told from the target (8 graphs in 100 or more come up one time in eight when the share is 5%). The first reading is given over all its tested flows, a label's own included. In the third column it flags flows in every graph, by construction, and flows between two labels among them (in each of six graphs of every group read for it): it reads the labels' keeping to themselves as each pair's avoidance. On the real corpus the two readings part where it matters. Under the group of 37 labels the first flagged 69 flows between two labels, 58 of them as low; the second 42, 29 as low, and three flows the first called low it called high (one of 74 ties where the degrees gave 103, and 40 among the ties that left the label). Between the two largest labels of the 7-label group the first reading found 659 ties against 1,510, the second 659 against 661.

Three things the second reading does not do. It says nothing of a label's own flow. With two labels there is nothing to read, since a tie that leaves one can only reach the other, and on a graph too small or too dense for a tie between labels to move it is left out. And its expected ties are not a formula: rescaling the first reading's expected flows until every label sends and receives outside itself what it does (iterative proportional fitting) is cheaper and wrong here, because it gives single pairs of much-cited channels more than one tie, which no graph holds; on the real corpus it stood up to five spreads from the graphs' mean on the ten largest flows of a group (4.5, 2.1 and 5.7 under the three groups; `validation/label_flows_graphs.py`).

**How the random graphs of the second reading are drawn.** A swap of two ties can move a tie from one label to another only where four different labels meet: with three labels nothing moves, and with four to seven so little does that the graphs took many times the usual attempts to settle. Half the attempts are therefore rotations of three ties between labels (a→b, c→d, e→f to a→d, c→f, e→b, or the reverse; three mutual pairs alike), under the same rules as a swap. With them the flows of all three label groups of the real corpus settled within the usual 50 attempts per tie (within 0.1 to 0.2 spreads of their value at 1,000 attempts, at the median, which is what two means over a few hundred graphs differ by; `validation/label_flows_graphs.py`).

**Reading it.**

- **The diagonal** is each label's preference for itself with the degrees held: the reading of inbreeding homophily that discounts not the label's size but its channels' activity and popularity.
- **A flow between two labels above its expected ties** is a preference: it stands above although the ties kept inside the labels are missing from it.
- **A flow between two labels below its expected ties** says that the tie went elsewhere, most often home: under a group of four labels that kept 74% of the ties inside, ten of the twelve flows between two labels were flagged in the first reading, six of them as below. Whether the two labels avoid each other is the second reading's question: a flow that is low there is low among the ties that do leave the label.
- **The two readings answer two questions.** The first: does this label cite that one more than its channels' activity and the other's popularity give? The second: when its channels cite outside their label, do they go there more than elsewhere? A label can cite another less than the degrees give and still prefer it to every other.
- **An untested flow** is a count: a ratio of 12 on 7 ties against 0.6 expected, between a handful of channels, is theirs and not their labels'. A label's own flow can be flagged on two or three ties when the degrees give it next to none; say how many ties it is.

In the heat map (rows cite columns) blue cells are over-represented flows, orange under-represented ones, for the tested flows; `*` marks q < 0.05. The line above it gives the ties inside labels against their expected number. A second matrix below it colours the same counts by the second reading. The same data is in the *Label flows* sheet of `network_table.xlsx` and in `network_label_flows.csv` (with `--csv`), one row per label pair with both readings, for the full range and every timeline period; the *Homophily* sheet carries the ties inside labels with their expected number, z and p.

**Cost.** The random graphs of the first reading take about half a minute for 5,000 ties, once per set of labelled channels and per timeline period; those of the second 10 to 20 seconds per label group; the permutations a few seconds per label group, growing with the square of the number of labelled channels.

**In practice:** on a transnational network labelled by nation, a clearly positive r with a strongly negative E-I-minus-expected says national scenes are real; per-label IH then tells *which* nations are inward-looking once their size is discounted, the net-exporter index which ones supply content across borders, and the flows between two nations that stand above their expected ties which national pairs are tied beyond what their channels' activity and popularity give. A small label's statistics rest on few ties — read its q, not its point value. For a model that holds activity, audience and reciprocity fixed while estimating the same-nation effect, see the [dyadic regression](dyadic-models.md).

**References:** Coleman, J.S. (1958) "Relational analysis: the study of social organizations with survey methods." *Human Organization* 17(4). Currarini, S., Jackson, M.O. & Pin, P. (2009) "An economic model of friendship: homophily, minorities, and segregation." *Econometrica* 77(4). [doi:10.3982/ECTA7528](https://doi.org/10.3982/ECTA7528). Goodman, L.A. (1968) "The analysis of cross-classified data: independence, quasi-independence, and interactions in contingency tables with or without missing entries." *Journal of the American Statistical Association* 63(324). [doi:10.1080/01621459.1968.10480916](https://doi.org/10.1080/01621459.1968.10480916). Maslov, S. & Sneppen, K. (2002) "Specificity and stability in topology of protein networks." *Science* 296(5569). [doi:10.1126/science.1065103](https://doi.org/10.1126/science.1065103). Hanneman, R.A. & Riddle, M. (2005) *Introduction to Social Network Methods.* University of California, Riverside, ch. 8 — the permutation test of the E-I index in UCINET. Hubert, L.J. & Schultz, J. (1976) "Quadratic assignment as a general data analysis strategy." *British Journal of Mathematical and Statistical Psychology* 29(2):190–241. [doi:10.1111/j.2044-8317.1976.tb00714.x](https://doi.org/10.1111/j.2044-8317.1976.tb00714.x). Krackhardt, D. (1987) "QAP partialling as a test of spuriousness." *Social Networks* 9(2):171–186. [doi:10.1016/0378-8733(87)90012-8](https://doi.org/10.1016/0378-8733(87)90012-8). Krackhardt, D. & Stern, R.N. (1988) "Informal networks and organizational crises: An experimental simulation." *Social Psychology Quarterly* 51(2):123–140. [doi:10.2307/2786835](https://doi.org/10.2307/2786835). Mantel, N. (1967) "The detection of disease clustering and a generalized regression approach." *Cancer Research* 27(2):209–220 — the permutation of one matrix's rows and columns against another. Newman, M.E.J. (2003) "Mixing patterns in networks." *Physical Review E* 67, 026126. [doi:10.1103/PhysRevE.67.026126](https://doi.org/10.1103/PhysRevE.67.026126). Benjamini, Y. & Hochberg, Y. (1995) "Controlling the false discovery rate: a practical and powerful approach to multiple testing." *Journal of the Royal Statistical Society B* 57(1):289–300. [doi:10.1111/j.2517-6161.1995.tb02031.x](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x). Phipson, B. & Smyth, G.K. (2010) "Permutation p-values should never be zero." *Statistical Applications in Genetics and Molecular Biology* 9(1), Article 39. [doi:10.2202/1544-6115.1585](https://doi.org/10.2202/1544-6115.1585).

Two cautions from the literature on these indices. Newman's r is pulled by the sizes of the groups and by how unevenly they mix: Karimi & Oliveira (2023) show it failing where groups are of unequal size and mix asymmetrically, which is the usual case of a label group, so read it with the per-label figures and the flows and not alone. And the indices do not rank networks alike: Bojanowski & Corten (2014) set E-I, Coleman's index, assortativity and others side by side by the properties each has.

- Karimi, F. & Oliveira, M. (2023) "On the inadequacy of nominal assortativity for assessing homophily in networks." *Scientific Reports* 13:21053. [doi:10.1038/s41598-023-48113-5](https://doi.org/10.1038/s41598-023-48113-5)
- Bojanowski, M. & Corten, R. (2014) "Measuring segregation in social networks." *Social Networks* 39:14–32. [doi:10.1016/j.socnet.2014.04.001](https://doi.org/10.1016/j.socnet.2014.04.001)

---

## SIGNIFICANCE

*Is the network more reciprocal, more clustered, more centralised than a random network would be?*

A whole-network statistic on its own says little: sparse citation graphs have low clustering and heavy-tailed ones high centralisation, whatever their organisation. With `SIGNIFICANCE` selected, every statistic of the other selected groups that a random graph can move is set against three baselines, 100 random graphs each, and the network table gains a column per baseline showing **z (p)** (two-sided add-one p, floor ≈ 0.02; hover for the null mean).

| Baseline | What the random graphs keep | Reads as |
| :-- | :-- | :-- |
| **vs configuration** | every channel's in/out-degree and its own tie weights (Maslov–Sneppen rewiring; each channel's weights go back onto its new ties in the order of its targets' in-degree) | structure beyond the degree sequence |
| **vs reciprocal** | the same, plus every channel's mutual and one-way ties (Squartini & Garlaschelli 2011) and how far a heavy mutual tie is answered by a heavy one: the random networks of the [modularity test](#modularity-significance) | structure beyond the degrees *and* mutual citation — e.g. clustering that reciprocity alone does not explain |
| **vs random digraph** | only the number of channels and ties: ties placed uniformly, each from an observed channel (dead leaves never cite), the observed tie weights shuffled onto them and self-citations left where they are | the baseline of the degree statistics the two rewirings hold fixed |

Tested: reciprocity and average clustering (`PATHS`), transitivity and the in/out-degree CV (`COHESION`), the largest WCC and SCC fractions (`COMPONENTS`), the four degree assortativities (`DEGCORRELATION`), and the centralisation of PageRank, HITS and in/out-degree centrality (`CENTRALIZATION`, for the measures selected). A statistic a baseline holds fixed by construction — the degree CV and degree centralisation under both rewirings, reciprocity under the reciprocal null — shows *held fixed*, not a p of 1. Path lengths, efficiency and algebraic connectivity stay descriptive: they are expensive on every random graph and are shape descriptors rather than claims. The observed values are recomputed with the very functions applied to the random graphs. The whole group takes about a minute on a graph of five thousand ties, plus each timeline year.

**How the weights are carried.** Most of these statistics read the wiring alone. Three read the weights too: the centralisations of PageRank, HITS hub and HITS authority. For them it matters what a random graph does with the weights once the ties are rewired. Both rewirings leave every channel its own weights and hand them back onto its new ties in the order of its targets' in-degree: the weight it gave to its most cited target goes to the most cited of its new ones. A channel's out-strength and the distribution of the weights are exact, nothing is refitted, and in-strengths follow by habit (r = 0.74 with the data's on a real corpus; `validation/random_graphs_keep.py`). The [robustness analysis](robustness-analysis.md#the-null-model-and-the-z-score) draws its random graphs the same way.

Earlier releases rescaled the weights after the rewiring until every channel's in-strength was back. That held the strengths exactly and stretched the weights apart to do so (their Gini index went from 0.77 to 0.83 on that corpus), and HITS, which follows the heaviest ties, then read the random graphs as more concentrated than the data. The check is a calibration: graphs with the degrees and weights of a real corpus (395 channels, 7,799 ties) and nothing else, of four kinds, each tested against 100 random graphs — 40 of each kind for the present baselines and 20 for the earlier ones, which are read from the repository's history (`validation/baselines_structure_free.py`, with `--earlier`). A calibrated baseline reads z ≈ 0 on them and passes |z| > 2 on about one in twenty.

| Centralisation of | Weights refitted (earlier releases): mean z, share beyond 2 | Weights handed back (now): mean z, share beyond 2 |
| :-- | :-- | :-- |
| PageRank | +0.1 to +0.9, 0–10% | −0.2 to +0.4, 2–5% |
| HITS hub | −2.0 to −1.7, 35–45% | −0.1 to 0.0, 0–2% |
| HITS authority | −1.7 to −0.9, 10–30% | 0.0 to +0.4, 2–8% |

The ranges run over four kinds of graph: with and without reciprocity kept, with weights unrelated to the targets and with the corpus' own habit of giving heavier ties to more cited channels. The largest means of the present baselines, +0.4, are those of the graphs that keep the mutual ties and the corpus' habits, where a z of 2 is weaker evidence than elsewhere. On the corpus itself the two HITS centralisations read +1.6 and +0.3 against the earlier configuration baseline and +3.9 and +1.0 against the present one (+1.4 and 0.0, then +3.5 and +1.0, against the reciprocal one). The unweighted statistics were calibrated before and still are (means between −0.4 and +0.5, 0–12% beyond 2). z-scores of the weighted centralisations from earlier exports are not comparable with these, nor are the degree correlations against the reciprocal baseline, for the reason given next. To run the same check on graphs with your own network's degrees and weights: [Calibration](calibration.md#tests-on-graphs-without-structure).

**The reciprocal baseline swaps in turn.** A rewiring that keeps reciprocity has two kinds of swap: two mutual pairs exchange partners, or two one-way ties exchange targets. Each is refused where a tie of the other kind is in the way, so each kind moves only within what the other leaves free. Earlier releases made all the swaps of the first kind and then all of the second. That is a single alternation, and it stops short of the random graphs the rewiring stands for: on the corpus above, the degree correlations of such graphs sat 1 to 3 of their standard deviations from where they settle (in–in −0.128 against −0.144, in–out −0.078 against −0.099). The two kinds are now drawn at random at every attempt, 50 attempts per tie, at which the statistics of the random graphs are within a tenth of a standard deviation of their settled values, from the data and from an already rewired graph alike. On that corpus the in–in correlation went from z = 10.2 to 11.7 against the reciprocal baseline and the in–out one from +1.9 to +4.8 (the same script prints the network's own readings).

**In practice:** for a "leaderless" reading, the relevant pattern is high reciprocity and clustering vs configuration (peers citing each other) with PageRank centralisation *not* above the configuration baseline (no more concentrated than the degree sequence forces). A centralisation far above it says prestige concentrates on a few channels beyond what their degrees explain.

**What the swaps cannot reach.** On a directed graph a swap of two ties does not lead to every graph with the same degrees: three channels citing each other in a circle cannot be turned to cite each other the other way round by swaps of two, and a move of three ties is needed for that (Rao, Jana & Bandyopadhyay 1996). The two rewirings make swaps of two only, so the random graphs are drawn among the graphs swaps reach from the data, a set that differs from all of them by the direction of such circles. On a network of hundreds of channels this is a small part of the wiring; it is the part a statistic reading which way such circles run would feel, and none of those tested here does (clustering and transitivity count a circle the same in either direction). A swap that is refused counts as an attempt, which is what keeps the draws even among the graphs reached (Fosdick et al. 2018 review these samplers).

**References:** Maslov, S. & Sneppen, K. (2002) "Specificity and stability in topology of protein networks." *Science* 296(5569):910–913. [doi:10.1126/science.1065103](https://doi.org/10.1126/science.1065103). Squartini, T. & Garlaschelli, D. (2011) "Analytical maximum-likelihood method to detect patterns in real networks." *New Journal of Physics* 13, 083001. [doi:10.1088/1367-2630/13/8/083001](https://doi.org/10.1088/1367-2630/13/8/083001). Erdős, P. & Rényi, A. (1959) "On random graphs I." *Publicationes Mathematicae* 6:290–297. Phipson, B. & Smyth, G.K. (2010) "Permutation p-values should never be zero." *Statistical Applications in Genetics and Molecular Biology* 9(1), Article 39. [doi:10.2202/1544-6115.1585](https://doi.org/10.2202/1544-6115.1585). Opsahl, T., Colizza, V., Panzarasa, P. & Ramasco, J.J. (2008) "Prominence and control: The weighted rich-club effect." *Physical Review Letters* 101, 168702. [doi:10.1103/PhysRevLett.101.168702](https://doi.org/10.1103/PhysRevLett.101.168702) — reshuffling each node's weights over its own ties. Rao, A.R., Jana, R. & Bandyopadhyay, S. (1996) "A Markov chain Monte Carlo method for generating random (0,1)-matrices with given marginals." *Sankhyā: The Indian Journal of Statistics, Series A* 58(2):225–242. Fosdick, B.K., Larremore, D.B., Nishimura, J. & Ugander, J. (2018) "Configuring random graph models with fixed degree sequences." *SIAM Review* 60(2):315–355. [doi:10.1137/16M1087175](https://doi.org/10.1137/16M1087175).

---

## Per-community statistics

Beyond the whole-network level, community statistics appear in `community_table.html` for each active strategy. Key metrics per community:

### Modularity (per strategy)

Modularity measures the quality of a community partition — the share of the tie weight that falls within communities minus the share that would fall within them in a random graph where every channel keeps its strength. It is read on what the strategy optimised: the undirected W+Wᵀ projection for `LEIDEN`, `LEIDEN_CPM`, `LEIDEN_TEMPORAL`, `LOUVAIN`, `KCORE`, the assortative SBM and the consensus; the directed graph, with out- and in-strengths in the expectation, for `LEIDEN_DIRECTED`, the SBM and the label groups. And it is read on the graph the detection ran on — the [backbone](community-detection.md#detection-on-a-noise-filtered-backbone) when one is set —, a label group always on the full graph. A "0.3 or above" rule of thumb circulates, but it is not evidence on its own: sparse, tree-like networks — hub-and-spoke citation graphs above all — reach high modularity even when random (Guimerà, Sales-Pardo & Amaral 2004). Read it with the significance columns below.

**References:** Newman, M.E.J. & Girvan, M. (2004) "Finding and evaluating community structure in networks." *Physical Review E* 69, 026113. [doi:10.1103/PhysRevE.69.026113](https://doi.org/10.1103/PhysRevE.69.026113) — modularity; Leicht, E.A. & Newman, M.E.J. (2008) "Community structure in directed networks." *Physical Review Letters* 100, 118703. [doi:10.1103/PhysRevLett.100.118703](https://doi.org/10.1103/PhysRevLett.100.118703) — its directed form.

#### Modularity significance

For the strategies that maximise modularity — `LEIDEN`, `LEIDEN_DIRECTED` and `LOUVAIN` — the network table's *Modularity by method* section adds four columns, and the community table states them next to *Network modularity Q*:

- **Random networks**: the best modularity the strategy's own optimiser reaches on 100 random versions of the graph the partition was detected on, mean ± standard deviation.
- **Excess**: the best modularity it reaches on the data, minus that mean. This is the size of the effect, in modularity units, and the steadiest figure of the four.
- **Modularity z**: the excess in standard deviations of the random networks, ± its standard error.
- **p (random)**: the one-sided Monte-Carlo p-value `(random networks at least as modular + 1) / 101` (North, Curtis & Sham 2002; Phipson & Smyth 2010), whose floor is 0.0099.

The data and each random network get the same effort: the best of 5 runs of the optimiser — Leiden for `LEIDEN` and `LEIDEN_DIRECTED`, Louvain for `LOUVAIN` — with the same objective, directed or undirected. So the test is about the graph, like for like. The partition reported in the *Modularity* column is the best of many more runs, and its Q can be a little higher than the tested one.

**What the random networks keep.** Only who is tied to whom is redrawn. Each random network keeps the first three of these exactly, and the habits of the fourth as far as a redrawn wiring can show them:

- every channel's in- and out-degree;
- its reciprocity: how many of its ties are mutual and how many one-way (mutual pairs exchange partners with mutual pairs, one-way ties exchange targets with one-way ties, [the two kinds drawn at random at every attempt](#significance));
- its own weights, so its out-strength and the distribution of the weights;
- three habits of how a channel deals those weights, each of which alone makes a network without groups look more or less modular than its random versions: it gives its heavier ties to the channels everyone cites (its weights go to its new targets in the order of their in-degree); it gives heavier ties to the channels that cite it back (mutual and one-way ties are dealt separately); and a heavy tie tends to be answered by a heavy one (each channel's mutual ties are sorted by weight into five classes, and two mutual pairs exchange partners only when they hold the same two classes).

In-strengths are left to chance, and so is everything above the pair. A significant result therefore says the network is more modular than its channels' degrees, reciprocity and citing habits make it, pair by pair: that there are groups.

**Reading it.** Quote the excess with the random networks' mean (*Q = 0.62 against 0.41 for random networks*), and z as an order of magnitude. z divides by a standard deviation that is itself estimated from 100 networks, so a large z is known to about z/√(2K) — 7% of itself with the 100 networks used, 13% with 30 —: that is its standard error, √(1/K + z²/(2(K−1))). A non-significant result on a small graph, such as a single early year with a few dozen channels, says little: the test has few ties to work with.

**How the null was checked.** A test of this kind is only as good as its null, and this one is not an off-the-shelf model: the swaps within mutual and one-way ties are those of the reciprocal configuration model (Squartini & Garlaschelli 2011), keeping each channel's weights with it is the local weight reshuffle of Opsahl et al. (2008), and the order and the classes in which the weights are dealt are Pulpit's own. Its warrant is a calibration. Graphs were built with the degrees and weights of a real corpus of 395 channels and **no groups**, under different rules for where the heavier weights go, and tested; a calibrated test reads z ≈ 0 on them. Fifty graphs per row, each tested against 30 random networks, with which about 3% are flagged at p < 0.05 by chance; the random graphs of the previous release are read from the repository's history (`validation/modularity_structure_free.py`):

| Group-less graphs in which… | Weights only carried (previous release): mean z, flagged | This null: mean z, flagged |
| :-- | :-- | :-- |
| weights are unrelated to the target | +0.1, 0% | 0.0, 2% |
| heavier weights go to more cited channels, as in the corpus | −1.8, 0% | −0.3, 0% |
| the same, as strongly as the rule allows | −10.8, 0% | −2.0, 0% |
| the corpus' reciprocity is kept (38% of ties mutual) and mutual ties are heavier, as in the corpus | +4.0, 94% | 0.0, 0% |
| the same, with heavier weights to more cited channels | +0.8, 14% | −0.4, 0% |
| the same, and a heavy tie is answered by a heavy one as often as in the corpus | +2.2, 48% | −0.4, 2% |
| the same, as often as the rule allows | +7.7, 100% | +0.4, 8% |

So the earlier null was wrong in both directions, which partly cancelled on real data. This one reads between −0.4 and 0.0 where the habits are as strong as in the corpus, flags 2% of such graphs at most, and errs on the cautious side where weights follow popularity very closely. It is not exact: read a z of 2 or 3 as weak evidence of groups, above all on a network of very close mutual pairs. Undirected Leiden and Louvain read the same graphs as directed Leiden does, between −0.4 and +0.1. The test's power has an end: on the corpus with half of its wiring shuffled away it still flagged 14 graphs in 20, with two thirds shuffled away 7 in 20. The calibration is one corpus': [Calibration](calibration.md) repeats it on graphs built with your network's degrees and weights, and says whether the swap budget and the weight classes are enough there.

On that corpus directed Leiden read Q = 0.62 against 0.41 ± 0.005 for random networks: an excess of 0.22, z = 44 ± 3. Year by year the excess was not significant with 12 channels (p = 0.68), barely so with 28 (z = 2.0, p = 0.03), and significant from 90 channels on (z = 5.9 ± 0.4, then 16, 18 and 43). With the 2,081 dead leaves drawn, Q = 0.62 against a random-network mean of 0.47: a third of the excess is gone, because much of the larger graph's apparent modularity is the star shape of its citations, not communities.

Earlier releases compared the reported partition with 20 random graphs that kept the degrees and carried the weights (on that corpus those read z = 51), and before that refitted the weights to the in-strengths: z values from those exports are not comparable with these. Nor, by a little, are those from before the two kinds of swap were [put in turn](#significance): with all the mutual-pair swaps made before any one-way swap the random networks of that corpus are as modular within a fifth of their standard deviation (0.407 against 0.406), and z read 47 where it reads 44, inside its own error.

The other strategies get no test: CPM, the SBM family, K-core, the consensus partition and the label groups optimise (or encode) something other than modularity, so setting their modularity against the random graphs' *best* would always make them look insignificant. Their modularity remains a descriptive figure.

**References:** Guimerà, R., Sales-Pardo, M. & Amaral, L.A.N. (2004) "Modularity from fluctuations in random graphs and complex networks." *Physical Review E* 70, 025101. [doi:10.1103/PhysRevE.70.025101](https://doi.org/10.1103/PhysRevE.70.025101); Reichardt, J. & Bornholdt, S. (2006) "When are networks truly modular?" *Physica D* 224. [doi:10.1016/j.physd.2006.09.009](https://doi.org/10.1016/j.physd.2006.09.009); Maslov, S. & Sneppen, K. (2002) "Specificity and stability in topology of protein networks." *Science* 296. [doi:10.1126/science.1065103](https://doi.org/10.1126/science.1065103); Squartini, T. & Garlaschelli, D. (2011) "Analytical maximum-likelihood method to detect patterns in real networks." *New Journal of Physics* 13, 083001. [doi:10.1088/1367-2630/13/8/083001](https://doi.org/10.1088/1367-2630/13/8/083001); Opsahl, T., Colizza, V., Panzarasa, P. & Ramasco, J.J. (2008) "Prominence and control: the weighted rich-club effect." *Physical Review Letters* 101, 168702. [doi:10.1103/PhysRevLett.101.168702](https://doi.org/10.1103/PhysRevLett.101.168702).

Some partitions leave channels without a community. A label-group partition, for example, has no label for dead leaves, environment channels or channels never labelled in that group. When that happens, each channel left out counts as a community of its own, which is the standard convention. It keeps its degree in the random-graph baseline, and its edges count as edges between communities. The rule is the same for the directed and the undirected modularity. The table's per-community contributions list only the real communities, so when some channels are left out the contributions no longer add up exactly to the headline figure. The difference is the left-out channels' own terms, which are zero or negative unless a channel cites itself.

**In practice:** compare a label group's modularity with that of `LEIDEN_DIRECTED`, which is read on the same directed graph (when no community backbone is set): the two are then the same quantity. If they are close, your manual categorisation captures most of the network's structural organization; if `LEIDEN_DIRECTED`'s is substantially higher, there is structure your categorisation does not capture. `LEIDEN`'s figure is read on the undirected projection, where the same partition scores differently, so its distance from a label group's is not all structure.

### Inter-community edge ratio (per strategy)

The fraction of all directed edges whose source and target belong to different communities. Range 0–1. A tie with an end that holds no community in the partition — an unlabelled channel or a dead leaf, under a label group — counts as crossing, and the ties are those of the full graph also where the detection ran on a backbone.

**In practice:** a ratio near 0 means almost all links stay within communities — a cohesive ecosystem. A ratio near 1 means most links cross boundaries. Comparing this across snapshots reveals whether cross-community interaction is growing or shrinking over time.

### E-I index (per community and method)

Krackhardt & Stern's E-I Index for a group:

> E-I = (E − I) / (E + I)

where E = external ties (to non-members) and I = internal ties (between members). Range −1 (every tie inside the group) to +1 (every tie leaving it). Krackhardt and Stern compute one index for a whole organisation, over the friendship ties inside and between its subunits; taking it group by group is the common later use.

**Reference:** Krackhardt, D. & Stern, R.N. (1988) "Informal networks and organizational crises: An experimental simulation." *Social Psychology Quarterly* 51(2):123–140. [doi:10.2307/2786835](https://doi.org/10.2307/2786835)

**In practice:** E-I index directly captures the cohesion-versus-competition distinction at the community level. A community with E-I ≈ −1 is self-referential; a community with E-I ≈ +1 is outward-facing. The mean E-I across all communities, each weighted by its ties (so the figure is Σ(E − I) / Σ(E + I)), summarises the overall balance. A tie between two communities is external to both and counts twice in that sum, a tie inside one once: with X ties between communities and I inside them the figure is (2X − I) / (2X + I), above Krackhardt and Stern's index for the whole network, (X − I) / (X + I). A network with as many ties inside its communities as between them reads +0.33, not 0.

**Label groups.** For a label-group partition this E-I counts every tie to a channel without a label in the group — including dead leaves and out-of-target sources — as external, and it is not corrected for the label's size. For "how inward-looking is this nation?", read the [HOMOPHILY](#homophily) statistics instead: labelled ties only, the size discounted, a permutation test attached.

Use E-I index together with reciprocity and inter-community edge ratio for a composite reading:
- **High reciprocity + negative mean E-I:** peer-like mutual amplification within cohesive camps
- **Low reciprocity + positive mean E-I:** hierarchical cross-community citation, typical of competitive or monitoring dynamics
- **Mixed:** intermediate communities with both internal amplification and active external engagement

### Partition comparison matrices (ARI, AMI, NMI, VI)

The **Partition comparison** block appears on `community_table.html` (and in the `Partition comparison` sheet of `network_table.xlsx`, one row per index and pair of methods) whenever two or more comparable partitions are active. It renders **four** strategy × strategy heat-maps — one per index — that quantify, from complementary angles, how much any two partitions of the channels agree. On a timeline export it carries its own **period selector** (*All periods* or a single period), so you can compare the partitions of the full-range analysis or of any one period in isolation.

**What the rows and columns are.** Every active **community-detection strategy** (LEIDEN, LEIDEN_DIRECTED, LEIDEN_CPM, LOUVAIN, SBM, CONSENSUS, …) *and* every **label-group partition** (each partition `LabelGroup` — the primary one is the analyst's organisation grouping). `KCORE` is excluded: it is a shell decomposition, not a community detection, so partition similarity against it is uninformative (the [consensus matrix](export-formats.md#consensus_matrixhtml--cross-strategy-agreement) excludes it for the same reason). Including the label groups is the point: it turns the block into a validation of the algorithms' structural communities against the analyst's manual labels — and including the [consensus partition](community-detection.md#consensus) lets you read how much of each input strategy (and of the manual labels) survives cross-method agreement.

**What each cell measures.** Build the contingency table of the two partitions over the channels each pair shares (see *intersection* below), then:

| Index | Formula | Range | Identical | Independent | Chance-corrected |
| :---- | :------ | :---- | :-------- | :---------- | :--------------: |
| **ARI** — Adjusted Rand Index | (RI − E[RI]) / (max RI − E[RI]) | ≤ 1 (can be < 0) | 1 | 0 | ✓ |
| **AMI** — Adjusted Mutual Information | (I − E[I]) / (mean(H) − E[I]) | ≤ 1 (can be < 0) | 1 | ≈ 0 | ✓ |
| **NMI** — Normalised Mutual Information | 2 · I(U; V) / (H(U) + H(V)) | [0, 1] | 1 | 0 | ✗ |
| **VI** — Variation of Information | H(U) + H(V) − 2 · I(U; V) | [0, log₂ N] bits | 0 | H(U)+H(V) | — (a distance) |

where I(U; V) is the mutual information of the two partitions and H(·) is Shannon entropy. ARI counts agreeing channel **pairs** (do U and V put the same two channels together / apart?); AMI, NMI and VI are information-theoretic (how much does knowing a channel's community under U tell you about its community under V?). All four are invariant to how the communities are *labelled* — only the grouping matters.

- **ARI / AMI are chance-corrected** — they subtract the agreement two *random* partitions with the same cluster sizes would score, so they do not reward partitions merely for having many clusters. Prefer them when the two partitions have very different numbers of communities (e.g. a fine LEIDEN_CPM scan vs a coarse label group). A value near 0 means "no better than chance"; a negative value means "worse than chance".
- **NMI is *not* chance-corrected** — it is the familiar [0, 1] score, but it is biased upward when either partition has many small clusters (Vinh, Epps & Bailey 2010; Zhang 2015). It is kept for comparability with the large body of literature that reports NMI.
- **VI is a true metric** on the space of partitions (it satisfies the triangle inequality; Meilă 2007), reported here in **bits**. It is a *distance*: **0 means identical** and larger means more different, bounded above by log₂ N for N co-assigned channels. In the heat-map its colour scale is therefore inverted (darker = smaller VI = more agreement) and normalised within the matrix; because VI is unnormalised, compare VI values cautiously across pairs whose channel coverage differs a lot.

**Intersection.** Each pair is computed on the **intersection** of channels assigned by *both* partitions. This matters for label-group partitions, which only assign the channels that carry one of the group's labels; channels missing from a group are silently excluded from that group's pairs but not from others. Channels with **no tie** in the graph the detections ran on are left out of every pair: each algorithm parks them in one shared residual community, so including them would count as agreement between any two algorithms.

**References:** Hubert, L. & Arabie, P. (1985) "Comparing partitions." *Journal of Classification* 2. [doi:10.1007/BF01908075](https://doi.org/10.1007/BF01908075) (ARI). Vinh, N.X., Epps, J. & Bailey, J. (2010) "Information theoretic measures for clusterings comparison." *JMLR* 11. (AMI). Kvalseth, T.O. (1987) "Entropy and correlation: Some comments." *IEEE Transactions on Systems, Man and Cybernetics* 17(3). [doi:10.1109/TSMC.1987.4309069](https://doi.org/10.1109/TSMC.1987.4309069) (NMI). Meilă, M. (2007) "Comparing clusterings — an information based distance." *Journal of Multivariate Analysis* 98(5). [doi:10.1016/j.jmva.2006.11.013](https://doi.org/10.1016/j.jmva.2006.11.013) (VI). Zhang, P. (2015) "Evaluating accuracy of community detection using the relative normalized mutual information." *Journal of Statistical Mechanics* P11006. [doi:10.1088/1742-5468/2015/11/P11006](https://doi.org/10.1088/1742-5468/2015/11/P11006) (the bias of NMI). The chance-corrected indices are computed with [scikit-learn](https://scikit-learn.org/stable/modules/clustering.html#clustering-performance-evaluation).

**In practice:** read each **label-group row** against the algorithmic columns. High agreement (ARI/AMI > ~0.5, NMI > ~0.7, VI near 0) means the analyst's manual grouping captures most of the structure the algorithm finds on its own — the network really does split along those lines. Low agreement (ARI/AMI near 0, NMI < ~0.3, VI large) means the structural communities cut across the labels: channels sharing a label are scattered across several structural clusters, or one structural cluster spans several labels. Comparing two **algorithmic** strategies (e.g. LEIDEN vs LEIDEN_DIRECTED, or successive LEIDEN_CPM resolutions) instead measures how *robust* the partition is: agreement across methods validates the finding; disagreement flags an ambiguous or resolution-sensitive community structure. When the four indices disagree, trust the chance-corrected pair (ARI/AMI): a high NMI with a near-zero AMI is the classic signature of an over-fragmented partition.

## Structural equivalence matrix

Generated with `--structural-similarity`. Available as the page `structural_equivalence.html` (see [Export formats](export-formats.md#structural_equivalencehtml--structural-equivalence-matrix)).

Each cell (i, j) shows the **structural equivalence** (Lorrain & White 1971) of channels i and j: the cosine similarity between their weighted *tie profiles*. A channel's profile is its weighted out-citations to every other channel concatenated with its weighted in-citations from every other channel (self-ties dropped). When i and j are compared, the entries for the tie between them are left out of both profiles (Burt 1976; Wasserman & Faust 1994 §9.4). They sit at different positions in the two profiles, so they could only lower the similarity: two channels that cite each other and share every other neighbour score 1.0.

> **What this measures.** Two channels score 1.0 when they cite — and are cited by — the *same* channels with the *same relative intensity*, i.e. they occupy interchangeable positions in the citation network. This is genuinely relational: it depends on *who* a channel connects to, not on its centrality scores. (It need not require the two channels to cite each other.) For "channels that behave alike by the numbers" see the [behavioural equivalence matrix](#behavioural-equivalence-matrix) instead.

**Computation:**
1. The weighted directed adjacency `A` is built over the channels (self-loops zeroed).
2. Each channel's profile is the row of `A` (out-ties) concatenated with the column of `A` (in-ties): `P = [A | Aᵀ]`.
3. `S_ij = P_i · P_j / (‖P_i‖ ‖P_j‖)`, where both norms leave out the pair's own tie (`‖P_i‖² − A_ij² − A_ji²`); the dot product already skips it. Clipped to [0, 1] with the diagonal forced to 1.0. Built with sparse linear algebra so it scales to large graphs.

**Range:** 0 (no shared neighbours) to 1 (identical neighbourhood with identical tie strengths).

The matrix is built on the full graph. With dead leaves drawn, a dead leaf is compared on the citations it receives alone, its own being unobserved: two of them cited by the same single channel score 1.0.

**References:** Lorrain, F. & White, H.C. (1971) "Structural equivalence of individuals in social networks." *Journal of Mathematical Sociology* 1(1):49–80. [doi:10.1080/0022250X.1971.9989788](https://doi.org/10.1080/0022250X.1971.9989788); Burt, R.S. (1976) "Positions in networks." *Social Forces* 55(1):93–122. [doi:10.1093/sf/55.1.93](https://doi.org/10.1093/sf/55.1.93); Wasserman, S. & Faust, K. (1994) *Social Network Analysis: Methods and Applications*. Cambridge University Press, §9.4. [doi:10.1017/CBO9780511815478](https://doi.org/10.1017/CBO9780511815478). The cosine of the two profiles is one of several measures of how nearly equivalent two positions are; none of the three sources prescribes it.

The heatmap colours cells from white (low similarity) to steel-blue (high similarity). The diagonal is marked in grey (always 1.0 by definition). Only the lower triangle is rendered; the upper triangle is masked.

## Behavioural equivalence matrix

Generated with `--behavioural-equivalence`. Available as a standalone page `behavioural_equivalence.html` (see [Export formats](export-formats.md#behavioural_equivalencehtml--behavioural-equivalence-matrix)).

Each cell (i, j) shows the **Gower similarity** (Gower 1971) between channels i and j's **behavioural-measure profiles** — built from the behavioural measures that were computed: amplification factor, content originality, visual originality, diffusion lag, plus audience/activity volume (followers, message count). A measure asked for more than once, such as two `DIFFUSIONLAG` windows, enters once, as its first instance.

> **What this measures.** Two channels score 1.0 when they *behave* alike — originate vs amplify, fast vs slow, narrow vs wide reach, similar audience size — regardless of their position in the citation network. It is the behavioural counterpart of structural equivalence: a channel can be structurally equivalent to another (same neighbours) yet behaviourally very different, or vice versa.

**Computation:**
1. Each measure is put on a 0–1 scale. A **share** (content originality, visual originality) is on one already and is compared as it is. Any other measure (followers, message count, amplification factor, diffusion lag) has no upper bound and is replaced by its **rank** among the channels that have a value, from 0 (lowest) to 1 (highest); channels with the same value share the mean of their ranks.
2. `S_ij = 1 − mean_k |x_ik − x_jk|` over the measures **both** channels have, in [0, 1], diagonal 1.0. A measure either channel lacks is left out of that pair's mean, as in Gower's coefficient: diffusion lag for a channel with no dated forwards, say. No value is made up for it. A cell's tooltip says on how many measures the pair is compared when not on all of them; a pair with no measure in common has no similarity (`null` in the file, an empty cell). Neither has a pair whose only measures in common are the two volumes, followers and message count: a channel without a message in the analysis has nothing else, and two audiences of the same size are not two channels behaving alike. On a real corpus 21 of 395 channels were in that case, and a tenth of the cells rested on those two figures alone (`validation/measures_on_corpus.py`). For the same reason a run that asks for the matrix with none of `AMPLIFICATION`, `CONTENTORIGINALITY`, `VISUALORIGINALITY` and `DIFFUSIONLAG` among its measures is refused at the start, in the command and in the Operations panel: followers and message count are always computed, and alone they would compare the channels' sizes.

**Why ranks.** The largest channel sets the scale of a measure without an upper bound: with one amplification factor in the hundreds beside a median under one, nearly every channel sits at the bottom of the scale and the measure tells none from another. A logarithm does not help where most values are under one and some are zero. On ranks the difference of two channels is the share of the channels standing between them, whatever the size of the largest. The price is the magnitude: the largest channel is one step above the second, however far above it is. The measures are quantities, not ranks, and are read as ranks for this reason; Podani (1999) gives Gower's coefficient for ranked variables.

**Why the shares are not ranked.** A share has a scale of its own, and a difference of 0.05 on it means the same in every corpus. Where most channels post only pictures of their own, ranks would spread the few hundredths between the others over the whole scale and make the measure on which the channels differ least the one that separates them most. Compared as it is, a share on which the channels hardly differ hardly tells them apart.

**Range:** 0 (opposite ends of every measure) to 1 (identical behavioural profile). Two channels taken at random stand a third of the scale apart on a ranked measure, so with ranked measures alone the similarities centre near 0.67 in any corpus: the level of the matrix says little, the contrasts within it do.

Earlier releases set every measure between its lowest and highest value (the two volumes after a logarithm) and gave a channel lacking a measure the median. Where one channel set the range the measure was the same for all the others, and the channels lacking it were identical on it: the similarities then sat in a narrow band near 1 and the page was one colour. Before that the matrix was the cosine of the profiles, which compares only their *direction*: a channel low on every measure scored 1.0 against one high on every measure.

**References:** Gower, J.C. (1971) "A general coefficient of similarity and some of its properties." *Biometrics* 27(4). [doi:10.2307/2528823](https://doi.org/10.2307/2528823). Podani, J. (1999) "Extending Gower's general coefficient of similarity to ordinal characters." *Taxon* 48(2). [doi:10.2307/1224438](https://doi.org/10.2307/1224438).

The heatmap is drawn as the structural equivalence matrix is (white → steel-blue, grey diagonal, lower triangle only), but for the range of the colours. Most pairs fall in a narrow band of similarity, so the colours run between the 2nd and the 98th percentile of the similarities, the two values given beside the scale, and a cell beyond them takes the end colour. The file and the tooltips hold the similarities as computed.

**Sorting:** A dropdown above the matrix controls the row/column order. "Community" groups channels by their plurality community assignment across all strategies (revealing a block-diagonal structure if the network has clear clusters); any individual measure (e.g. PageRank) sorts channels descending by that score.

**In practice:** a dark square along the diagonal after community-sorting says that the channels of a community also behave alike: a community of small, slow amplifiers beside one of large sources. Where no square shows, behaviour does not follow the communities — the channels of one community are no more alike than any two channels — and sorting by a measure shows what the similarities do follow. Dark cells off the diagonal are channels that behave alike though the partition set them in different groups. A pale row is a channel whose combination of measures is unusual in the network, or one compared on few measures, where one difference weighs more: the tooltip tells which.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
