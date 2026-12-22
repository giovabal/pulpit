# Graph layouts

A graph layout is an algorithm that assigns a spatial position to every channel node so that the resulting picture carries analytical meaning. Two channels placed close together in the layout are structurally similar; two channels placed far apart are structurally distant — according to whatever definition of distance the algorithm uses.

Layouts to compute are selected with `--layouts-2d` (2D) and `--layouts-3d` (3D). When neither flag is passed, only **ForceAtlas2** (FA2) is computed. Pass a comma-separated list to compute multiple layouts; they become selectable from a dropdown in the graph viewer with smooth animated transitions — no re-export required.

Every layout answers a different question about the same network. Switching between them on the same graph is a rapid way to triangulate structure: patterns that survive across multiple layouts are more likely to be genuine, while patterns that appear only in one layout may be artefacts of that layout's assumptions.

---

## Quick reference

| Layout | Availability | Key question |
| :----- | :----------- | :----------- |
| ForceAtlas2 | 2D · 3D (default) | Which channels naturally cluster together by citation strength? |
| Kamada-Kawai | 2D · 3D | How far apart are channels in the actual citation network? |
| Spectral | 3D | What is the main axis of variation in this network's structure? |
| Spring (Fruchterman-Reingold) | 3D | Does the clustering pattern hold under another force model, without FA2's repulsion by degree? |
| Circular | 2D | Are there hidden ordering patterns when position has no meaning? |
| Community shells | 2D | Where do community boundaries fall as concentric spatial zones? |
| t-SNE | 2D · 3D | What fine-grained sub-clusters exist within the broad communities? |
| UMAP | 2D · 3D | Which groups of channels are cut off from the rest of the network? |
| Hyperbolic | 2D | What is the core-periphery structure — who drives the network vs. who merely echoes? |

Three layouts fall back on another when they cannot be computed, and the map keeps the name that was asked for: t-SNE and UMAP on Kamada-Kawai for a network of fewer than four channels (t-SNE) or five (UMAP), UMAP on t-SNE when the `umap-learn` package is not installed, and Spectral on Spring should the eigenvectors not be found.

---

## ForceAtlas2

*Channels that cite each other heavily are pulled together; channels that ignore each other are pushed apart — producing spatial blobs that correspond to the ideological communities in the data.*

ForceAtlas2 is a continuous force-directed layout. Every node repels every other node (like charged particles), and every edge pulls its two endpoint nodes together with a force proportional to edge weight — the run's `--edge-weight-strategy` weight, with a mutual tie's two directions added together. The simulation runs for a fixed number of iterations (`--fa2-iterations`, by default seven per channel and at least 100). Pulpit seeds each run with a Kamada-Kawai initial placement (channels at their shortest-path distance, each edge as long as 1/weight, so strongly tied channels start close), and both passes are seeded, so a map comes out the same on every run. A period of a timeline starts from the positions of the full-range map instead, so that all the periods keep one orientation; Kamada-Kawai then places only the channels the full-range map does not hold.

Pulpit uses **log-linear mode** (`linLogMode`), which replaces the usual linear attraction with a logarithmic one: ForceAtlas2's version of Noack's LinLog model, in which a tie pulls equally at any length (Noack 2007). A long tie then pulls little more than a short one, so densely tied groups contract and loosely tied ones drift apart; for his model Noack (2009) shows that the layouts of least energy are consistent with the clusters of highest modularity. *Dissuade Hubs* is also on: the pull along a tie is divided by the degree plus one of one of its ends. The paper means it for directed graphs, to move the channels that cite many outward and the much-cited ones inward; on the undirected graph Pulpit lays out it only weakens the pull of high-degree channels.

**Reference:** Jacomy, M., Venturini, T., Heymann, S. & Bastian, M. (2014) "ForceAtlas2, a Continuous Graph Layout Algorithm for Handy Network Visualization Designed for the Gephi Software." *PLOS ONE* 9(6):e98679. [doi:10.1371/journal.pone.0098679](https://doi.org/10.1371/journal.pone.0098679). Noack, A. (2007) "Energy models for graph clustering." *Journal of Graph Algorithms and Applications* 11(2):453–480. [doi:10.7155/jgaa.00154](https://doi.org/10.7155/jgaa.00154). Noack, A. (2009) "Modularity clustering is force-directed layout." *Physical Review E* 79(2), 026102. [doi:10.1103/PhysRevE.79.026102](https://doi.org/10.1103/PhysRevE.79.026102)

**In practice:** FA2 is the most interpretable general-purpose layout for political Telegram networks. Communities tend to appear as convex spatial blobs, hub channels sit near the dense centres of their clusters, and channels that bridge communities appear between those blobs. The layout is the same across re-exports of the same network. Use `--layouts-3d FA2` to include it in the 3D viewer's dropdown.

**Example.** A network of ~600 channels produces five FA2 clusters that closely match the five organizations assigned in the admin interface, with two small "bridge" channels sitting in the white space between the far-right and mainstream-right blobs — channels that the algorithm, without any organizational information, identifies as inter-community connectors.

---

## Kamada-Kawai

*Every pair of channels is placed at a geometric distance proportional to the length of the shortest citation path between them, a strong tie counting as a short step — the most faithful translation of graph topology into spatial coordinates.*

The Kamada-Kawai algorithm minimises a **stress function**: the sum, over every pair of nodes, of the squared difference between the graph-theoretic shortest-path distance and the Euclidean distance, each pair weighted by the inverse square of its path distance so that near pairs count most. The path follows the direction of the citations, each tie as long as 1/weight; a pair with no path either way is left free: its target distance is so large that it weighs nothing in the sum, and the two channels land where their other pairs put them, so two parts of the network with no citation path between them can end up side by side. When the stress is zero, geometric distance perfectly mirrors network distance. In practice, stress is never zero (embedding a graph into a plane is mathematically impossible without distortion); the solver lowers it by moving all the channels together (networkx's quasi-Newton minimisation, L-BFGS-B, where the original paper moves one node at a time) and stops at a placement no small move improves, which is not always the one that distorts least.

Pulpit uses KK as the **seed layout for ForceAtlas2** in both 2D and 3D, giving FA2 a principled starting point. KK is also available as a standalone extra layout — it shows you the "ground truth" topology before FA2 applies its aesthetic refinements.

**Reference:** Kamada, T. & Kawai, S. (1989) "An algorithm for drawing general undirected graphs." *Information Processing Letters* 31(1):7–15. [doi:10.1016/0020-0190(89)90102-6](https://doi.org/10.1016/0020-0190(89)90102-6)

**In practice:** Kamada-Kawai is slower than FA2 — expect a few seconds for networks above 300 nodes — but gives a purer picture of topological distances. Channels that appear isolated in FA2 because they are attached to a large cluster are placed at their shortest-path distance from other nodes. Use it to double-check whether the spatial separation you see in FA2 is real or a force-balance artefact.

---

## Spectral

*Channels are positioned along axes derived from the network's own mathematics — revealing the main structural fault lines.*

Spectral layout places channels using the eigenvectors of the **Laplacian matrix** (D − A, on the tie weights of the undirected W+Wᵀ graph). The Laplacian encodes the network's connectivity: its lowest non-trivial eigenvectors are the coordinates that make the weighted sum of squared tie lengths smallest (Koren 2005), so channels tied to each other land close. Splitting the channels by the sign of the first of them (the Fiedler vector) is a common way to cut a graph into two loosely tied halves, a heuristic and not a guaranteed minimum cut. Successive eigenvectors reveal progressively finer structure. Pulpit uses the plain Laplacian; where degrees vary much Koren prefers the degree-normalised one, because with the plain one dense groups are drawn very tightly and most of the map goes to sparse groups and outliers.

In 3D, Pulpit uses the three smallest non-trivial eigenvectors as the three spatial coordinates. This is mathematically equivalent to computing the graph's principal spectral decomposition.

The eigenvectors are those of the **largest connected component**. Over a network in several parts the smallest eigenvectors only tell the parts from one another, and say nothing of what is inside each; the channels outside the largest component (those without a tie, small separate groups) are therefore set on a sphere around it, the members of a group side by side.

**Reference:** Koren, Y. (2005) "Drawing graphs by eigenvectors: theory and practice." *Computers & Mathematics with Applications* 49(11–12):1867–1888. [doi:10.1016/j.camwa.2004.08.015](https://doi.org/10.1016/j.camwa.2004.08.015)

**In practice:** spectral layout is the cleanest way to see the network's main axis of variation. In politically polarised networks, the first spectral axis often runs from one pole to the other — channels on the left of the layout cite the left pole's anchors; channels on the right cite the right pole's anchors. The layout is **deterministic**: the same network gives the same picture on every export. An eigenvector is defined only up to its sign, so which way an axis runs is a convention and a mirror image is the same layout. For a component of 500 channels or more the eigenvectors come from an iterative solver; Pulpit starts it from a fixed vector and turns every axis so that its largest coordinate is positive (until 0.32 the solver started at random, and such a network could come out mirrored along one axis or another from one export to the next).

**Example.** A network of 400 Ukrainian channels arranges itself along a clear left-right axis in the spectral view, with pro-government channels at one end and opposition channels at the other, even though no political labels were provided to the algorithm. The Fiedler vector has recovered the primary ideological divide from citation patterns alone.

---

## Spring (Fruchterman-Reingold)

*A force-directed layout that distributes nodes more evenly than ForceAtlas2, trading hub emphasis for visual balance.*

The Fruchterman-Reingold algorithm applies the same attract/repel mechanics as ForceAtlas2 with forces of its own: attraction grows with the square of the distance and repulsion falls with the distance, without ForceAtlas2's logarithmic attraction and degree-weighted repulsion. Hubs do not disproportionately repel their surroundings — every edge pulls by the same rule whatever a node's total degree. The result is a more spatially balanced picture in which peripheral channels are not compressed into the hub's shadow.

In Pulpit, Spring is computed in **3D** with 200 iterations, on the directed graph, and what that means depends on the size of the network. Under 500 channels the forces are applied step by step and a citation pulls one way only: the citing channel is drawn toward the one it cites, and a channel that is only cited is moved by repulsion alone. From 500 channels up, networkx minimises the energy of the same forces instead (the 200 iterations are then the limit of that search), on the symmetrised ties, where a citation pulls both ends. A network that grows past 500 channels changes method, and its Spring picture with it; `PARAMETERS.md` records the setting. It has neither ForceAtlas2's repulsion by degree nor its log-linear attraction, which makes it a check that a pattern does not rest on those two choices.

**Reference:** Fruchterman, T.M.J. & Reingold, E.M. (1991) "Graph drawing by force-directed placement." *Software: Practice and Experience* 21(11):1129–1164. [doi:10.1002/spe.4380211102](https://doi.org/10.1002/spe.4380211102)

**In practice:** switch to Spring when FA2 produces layouts where the periphery appears as an undifferentiated cloud around a few dense hubs. Spring's even distribution of repulsive force gives peripheral channels room to reveal their own substructure.

---

## Circular

*All channels are placed at equal intervals on a ring — removing spatial meaning so that only the edge patterns remain visible.*

The circular layout assigns positions purely by rank along a circle, with no information about network structure determining who ends up next to whom. It is a **neutral baseline**: because positions carry no meaning, the only information visible in the picture is the edge connections themselves. Crossing patterns, arc lengths, and edge bundles become the primary signals.

**In practice:** circular is useful when you want to confirm that a pattern in FA2 or t-SNE is driven by edge structure rather than by the layout algorithm's own assumptions. If two channels appear spatially close in FA2 and also have a dense bundle of edges between them in the circular view, the similarity is real. If the FA2 proximity disappears in circular, the spatial grouping may have been a layout artefact.

---

## Community shells

*Channels are placed in concentric rings, one ring per detected community — making community membership the primary organizing principle.*

Community shells uses NetworkX's `shell_layout` algorithm with community assignments as input. The largest community occupies the outermost ring and progressively smaller communities fill the inner rings; the smallest sits at the centre when it is a single channel. Channels without a community form a ring of their own, placed by its size like the others. Each ring's nodes are arranged at equal angular intervals around their shell.

Pulpit picks the community strategy in this order of preference: **LEIDEN → LEIDEN_DIRECTED → CONSENSUS → LOUVAIN → first available strategy**. If no community strategy has been computed, it falls back to a plain shell layout without community grouping.

**In practice:** community shells is the most *presentation-ready* layout. It makes community boundaries spatially unambiguous in a way that force-directed layouts cannot guarantee — communities that appear as overlapping blobs in FA2 are cleanly separated as distinct rings. Use it for reports, publications, or any situation where the audience needs to immediately understand which channels belong to which group.

**Example.** A presentation showing how a disinformation campaign recruited amplifiers from five distinct political communities uses community shells: each ring corresponds to one community, and the density of edges crossing between rings is immediately visible without needing to explain the graph structure.

---

## t-SNE

*A non-linear embedding that preserves local neighbourhood structure — revealing fine-grained sub-clusters and outliers that linear spectral methods compress into undifferentiated mass.*

t-SNE (t-distributed Stochastic Neighbour Embedding) converts high-dimensional similarity between data points into 2D or 3D positions, optimising so that nodes that are similar are placed close together and dissimilar nodes are placed far apart. Unlike spectral methods, t-SNE can represent complex curved or non-convex cluster geometry: communities that curve around each other, or clusters within clusters, are faithfully preserved.

Pulpit feeds t-SNE the **top-10 normalised Laplacian eigenvectors** of the undirected graph as input features (a mutual tie enters at the weight of one of its two directions here, where ForceAtlas2 and Spectral add the two). These eigenvectors capture the spectral community structure; t-SNE then non-linearly compresses them into 2D or 3D. Perplexity is set to `min(30, max(5, n÷4), n−1)` and a fixed random seed (`random_state=42`) ensures reproducible results.

**Reference:** van der Maaten, L. & Hinton, G. (2008) "Visualizing data using t-SNE." *Journal of Machine Learning Research* 9:2579–2605. [http://jmlr.org/papers/v9/vandermaaten08a.html](http://jmlr.org/papers/v9/vandermaaten08a.html)

**In practice:** t-SNE is best at revealing **local structure** — the existence of sub-communities that FA2 and spectral methods merge into a single blob. A broad "mainstream right" cluster in FA2 may split into three distinct sub-groups in t-SNE: regional channels, youth-oriented channels, and channels focused on a specific political figure. The separation reflects genuine differences in citation micro-patterns that force-directed methods smooth over.

**Important caveat:** global distances in t-SNE are not meaningful. Two clusters being far apart in the t-SNE view does not necessarily mean they are far apart in the network. Use t-SNE for within-cluster structure; use Kamada-Kawai for global topology.

---

## UMAP

*A neighbourhood-preserving embedding, like t-SNE, that sets groups with no tie to the rest clearly apart.*

UMAP (Uniform Manifold Approximation and Projection) builds a graph of approximate nearest neighbours in the input space and then optimises a low-dimensional layout to preserve its topology. Like t-SNE, UMAP mainly preserves neighbourhoods: it reads each channel's 15 nearest channels and no distance beyond them. Its authors say it arguably keeps more of the global structure than t-SNE, and advise against it where global distances are what matters. Kobak & Linderman (2021) trace that difference to how the two are started and not to the methods: from the same start they keep the global structure about alike.

Pulpit feeds UMAP the **all-pairs shortest-path distance matrix** of the undirected graph (with `metric='precomputed'`). This means the input to UMAP is network hop-distance — how many citation steps separate each pair of channels — rather than spectral features. Channels that cannot reach each other at all are assigned the maximum distance (network order n). This gives UMAP a different input from t-SNE: hop distances, not spectral features.

**References:** McInnes, L., Healy, J. & Melville, J. (2018) "UMAP: Uniform Manifold Approximation and Projection for Dimension Reduction." *arXiv* 1802.03426. [https://arxiv.org/abs/1802.03426](https://arxiv.org/abs/1802.03426); Kobak, D. & Linderman, G.C. (2021) "Initialization is critical for preserving global data structure in both t-SNE and UMAP." *Nature Biotechnology* 39:156–157. [doi:10.1038/s41587-020-00809-z](https://doi.org/10.1038/s41587-020-00809-z)

**In practice:** UMAP is best for seeing **which groups of channels are cut off** from the main network. A group whose channels cite each other and nobody else is placed far from the central mass, many times its width away. A channel with no tie at all is not: it is as far from every other channel as from any, UMAP gives it 15 arbitrary neighbours, and it lands on the rim of the central mass (on synthetic graphs, at the distance of the mass's own outer channels). To find the channels without a tie, sort the channel table by degree.

**Example.** A set of 50 newly discovered channels, added to the database after the main network was well-established, cite each other and none of the original 500. In the UMAP view they form an island far from the dense central mass: they have not yet formed citation ties into the existing ecosystem, despite posting similar content.

---

## Hyperbolic

*Hub channels are placed at the centre; peripheral channels radiate outward — mapping the hierarchical core-periphery structure of the information ecosystem.*

This layout borrows one idea from the hyperbolic model of networks of Krioukov et al. (2010), in which a node's distance from the centre falls with the logarithm of its degree and stands for its depth in the network's hierarchy. In hyperbolic geometry space expands exponentially away from the centre: there is room for vastly more nodes at the edge than near the centre, which suits networks with a few hubs near the centre and many low-degree channels at the edge.

Pulpit implements the approximation without external dependencies: **angular position** comes from a 2D spring layout seed (preserving rough neighbourhood relationships), and **radial position** is derived from the node's log-scaled total degree. Formally:

> r = (1 − log(1 + degree) / log(1 + max_degree)) × scale

A channel with the highest total degree (in + out) lands at r = 0 — the centre of the disk. A channel with degree 0 lands at r = scale — the outermost edge. Intermediate nodes are placed logarithmically between the two.

This is not a hyperbolic embedding: only the radius follows the model, and the angles come from a spring layout. An embedding proper, such as Mercator (García-Pérez et al. 2019), which mixes machine learning and maximum likelihood, infers the angles too; it requires an external library and is substantially slower. For the question Pulpit puts to this layout — who is at the core and who at the edge — the radius is what answers.

**Reference:** Krioukov, D., Papadopoulos, F., Kitsak, M., Vahdat, A. & Boguñá, M. (2010) "Hyperbolic geometry of complex networks." *Physical Review E* 82, 036106. [doi:10.1103/PhysRevE.82.036106](https://doi.org/10.1103/PhysRevE.82.036106). García-Pérez, G., Allard, A., Serrano, M.Á. & Boguñá, M. (2019) "Mercator: uncovering faithful hyperbolic embeddings of complex networks." *New Journal of Physics* 21, 123033. [doi:10.1088/1367-2630/ab57d2](https://doi.org/10.1088/1367-2630/ab57d2)

**In practice:** the hyperbolic layout answers one question particularly clearly: *who is at the centre of the information ecosystem and who merely echoes at its edge?* Channels with many ties, cited or citing, land near the centre; channels with few land toward the periphery. The radius counts both directions together: a channel that forwards from a great many others and is cited by none sits as near the centre as a much-cited source, so read the direction from the map's arrows or the in- and out-degree columns, not from the radius. The radial distance is an independent signal from community membership — a peripheral channel may still belong to a politically central community, and the combination of colour (community) and radial distance (centrality) encodes two structural dimensions simultaneously.

**Example.** In a right-wing Telegram network, the hyperbolic view places three channels at the absolute centre — a news aggregator, a political commentator, and a meme channel — surrounded by rings of regional channels, then single-issue channels, then foreign-language reposters at the outermost edge. The visual immediately answers the editorial question: *which three channels are tied to the largest part of this ecosystem?*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
