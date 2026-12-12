# Measure proposals: political relevance in leaderless far-right networks

Node-level measure candidates for Pulpit, developed against the one-degree constraint: a
measure must be a function of observed citation dyads incident to the node, its neighbours'
attributes, and dyad timestamps — no path or walk aggregation beyond one step, with
Burt-constraint-style ego locality (ties among a node's own neighbours) as the outer limit.

**TL;DR.** Three of the proposals shipped in 0.32: the independent amplifiers, the h-degree
(`INDEPENDENTAMPLIFIERS`, `HDEGREE`) and the uptake lag (`UPTAKELAG`, the origin-side mirror of
`DIFFUSIONLAG`; docs/network-measures.md). Left: two cheap imports and one pilot-grade idea. Rejections and
reasons at the end.

## 1. What "relevance" means when nobody leads

In the leaderless-resistance / groupuscular model (Beam 1992; Griffin 2003's "rhizomatic"
groupuscules; Urman & Katz 2022 for Telegram specifically), relevance is not command
authority — it is being *load-bearing infrastructure for a milieu of nominally independent
cells*. That decomposes into distinct axes:

1. breadth of uptake across **structurally independent** actors,
2. **sustained** rather than spike-driven uptake,
3. temporal position — agenda-setter vs archive,
4. uptake **across organizational boundaries**,
5. the **dependence** a node creates in others.

The current battery covers recursive status (`PAGERANK`/`HITSHUB`/`HITSAUTH`), volume
(strength, `AMPLIFICATION`), cross-community evenness (`MODULEROLE` participation),
adopter-side timing (`DIFFUSIONLAG`), dependence (5: satellites, two-sided dependence —
docs/dominance.md), independent breadth (1: `INDEPENDENTAMPLIFIERS`), sustained uptake
(2: `HDEGREE`) and origin-side timing (3: `UPTAKELAG`) — and (4) only partially: the inside share of
`MODULEROLE` on a label-group basis counts neighbours of both directions together.

## 2. Existing measures worth importing

### 2.1 Weighted average amplifier strength (knn^w)

Pastor-Satorras et al. 2001; Barrat et al. 2004 — restricted to in-neighbours: are you
amplified by hubs (elite consecration) or by the small periphery (grassroots uptake)? This
is exactly one recursion step — strictly less inference than PageRank, which the battery
already accepts. The *low* end is the interesting pole for leaderless milieus: relevance
from below. Adversarial note: correlates with PageRank at the high end, so its marginal
value is asymmetric — worth having, not worth headlining.

### 2.2 Directional E-I / external-uptake share

Krackhardt & Stern 1988, rescaled to [0, 1]: the fraction of in-strength arriving from
channels whose representative label in a chosen basis group differs from yours — with the
in/out split as the twist, since `MODULEROLE`'s participation is deliberately
direction-invariant. In-side external share = *post-organizational audience*; out-side =
post-organizational curation. On a `LABELGROUP` basis this directly quantifies
"post-organizational" behaviour per channel. Convention needed for unlabelled channels
(own bucket). Same evidence class as `MODULEROLE`.

## 3. New proposals (adversarially vetted)

### 3.1 Uptake lag — shipped in 0.32

`UPTAKELAG(window=…)`, with the number of forwards behind each value. The right-censoring this note warned
of is handled on both sides: with a window, only the posts that have had the whole window inside the analysis
count. On a real corpus the lag needed more than ten forwards to say something of a channel, and its rank
correlation with the diffusion lag was 0.39 (`validation/uptake_lag_split_half.py`).

### 3.2 Amplification burstiness (pilot only)

Goh & Barabási 2008's B = (σ − μ)/(σ + μ) over inter-arrival times of *received*
citations: steady infrastructural relevance vs event-driven/stochastic spikes — a
genuinely interesting distinction for stochastic-mobilisation dynamics. But: unstable
below ~10 events (use Kim & Jo 2016's finite-size estimator, null below a floor), and
confounded by network-wide event waves that spike everyone at once. Pilot before
committing it to the battery.

## 4. Rejected after adversarial review

| Candidate | Reason for rejection |
| :-- | :-- |
| Simmelian-tie share (Krackhardt 1999) | Empirically ≈ f(clustering × reciprocity); redundant with two existing columns |
| Local/multiscale assortativity (Peel et al. 2018) | Random-walk multiscale — violates one-degree; knn is its legitimate one-degree rung |
| ECI / fitness-complexity on the channel×origin bipartite matrix | Measures curation *distinctiveness*, not relevance; leans on the opt-in coordination data |
| Irreplaceability (1 − max neighbour-set similarity) | O(n²), noise-dominated by near-duplicate small channels; the vacancy module already answers the substantive question with temporal evidence |
| A composite "far-right relevance index" | Hides weighting judgments inside a scalar; against the battery's philosophy of separable, referenced columns |

## 5. Fit with the battery

The proposals left slot into the existing token grammar: the imports parameter-free (the external-uptake share takes a `basis` like
`MODULEROLE`). Null conventions follow the Burt/reciprocity precedent (null when no
amplifiers). Dead leaves score legitimately on all in-side measures (they are cited; their
own citations stay out of scope, consistent with the `RECIPROCITY` convention). Each measure
has an out-side dual, but relevance is audience-side — skip the duals for now.

**Suggested build order.** The external-uptake share first (it closes axis 4), then knn.

## References

- Barrat, A., Barthélemy, M., Pastor-Satorras, R., & Vespignani, A. (2004). The architecture of complex weighted networks. *PNAS*.
- Beam, L. (1992). Leaderless resistance. *The Seditionist*.
- Goh, K.-I., & Barabási, A.-L. (2008). Burstiness and memory in complex systems. *EPL*.
- Griffin, R. (2003). From slime mould to rhizome: an introduction to the groupuscular right. *Patterns of Prejudice*.
- Ke, Q., Ferrara, E., Radicchi, F., & Flammini, A. (2015). Defining and identifying Sleeping Beauties in science. *PNAS*.
- Kim, E.-K., & Jo, H.-H. (2016). Measuring burstiness for finite event sequences. *Physical Review E*.
- Krackhardt, D. (1999). The ties that torture: Simmelian tie analysis in organizations. *Research in the Sociology of Organizations*.
- Krackhardt, D., & Stern, R. N. (1988). Informal networks and organizational crises: an experimental simulation. *Social Psychology Quarterly*.
- Pastor-Satorras, R., Vázquez, A., & Vespignani, A. (2001). Dynamical and correlation properties of the Internet. *Physical Review Letters*.
- Peel, L., Delvenne, J.-C., & Lambiotte, R. (2018). Multiscale mixing patterns in networks. *PNAS*.
- Urman, A., & Katz, S. (2022). What they do in the shadows: examining the far-right networks on Telegram. *Information, Communication & Society*.
