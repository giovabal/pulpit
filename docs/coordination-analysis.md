# Coordination analysis

The *coordination analysis* asks: **which channels move in step?** Two channels form a coordination tie when they repeatedly forward the **same origin message** within a short time window of each other. This is a second network layer, deliberately distinct from the citation graph: the citation graph records *who amplifies whom* (volume and direction of attention), the coordination graph records *who acts in synchrony with whom* (timing). A channel pair can be prominent in one layer and absent from the other — and the difference is the finding.

Enable with `--coordination-2d` and/or `--coordination-3d` on `structural_analysis` — the coordination counterparts of `--graph-2d` / `--graph-3d` — or with the two **Coordination map** toggles on the second row of the Operations panel's **Outputs** fieldset. The output is a dedicated data directory (`data_coordination/`, with the list of the ties and what chance gives each of them) and, per selected toggle, an **interactive map with its own force-directed layout**: `coordination.html` (2D) and `coordination3d.html` (3D), rendered by the same viewers as the main network maps.

---

## Why a separate layer

None of the citation-graph measures can see synchrony. [Local clustering](network-measures.md#local-clustering) finds closed triangles, and reciprocity finds mutual citation — but both shapes arise organically among ideologically aligned channels, and a static graph records no timing, so neither can distinguish spontaneous affinity from arranged amplification. The distinction lives at the message level: *when* did each channel forward *what*. The coordination layer operationalises exactly that, following the coordinated-behaviour detection literature: build ties from repeated near-simultaneous identical actions. What repetition does and does not rule out is in [What chance gives a tie](#what-chance-gives-a-tie).

The layer is fully consistent with Pulpit's [one-degree attribution model](network-measures.md#what-this-catalogue-covers): every event is a dyadic fact carrying its own timestamp — channel X forwarded origin message M at time t — and no path, relay, or flow claim is ever made. Telegram's forward attribution, which *prevents* multi-hop cascade reconstruction, is precisely what makes co-forwarding detection reliable: every forward names its origin, so "the same content" is an exact identity, not a fuzzy text match.

---

## How ties are built

1. **Collect forwards.** All alive, in-window forwards by the export's in-target channels (and by its environment channels, when `--environment-depth` has them in the graph), period-aware via the same chokepoint as the citation graph (`channel_cutoff_q()` — a message counts only while its channel is in an in-target period). Self-forwards are excluded. The *origin* channel does not need to be in-target: two in-target channels co-forwarding an out-of-target origin is still coordination *between them*.
2. **Identify the origin message.** Primarily `(forwarded_from, fwd_from_channel_post)` — the origin channel plus the original post id that Telegram carries in the forward header. Forwards missing the post id fall back to `(forwarded_from, fwd_from_date)` (origin channel + original timestamp); forwards carrying neither are skipped. **An album is one origin.** Telegram stores an album as one message for each picture or video, each with a post id of its own, and a forward of the album as as many forwards, which it keeps together in one album of the forwarding channel. The origin posts a channel forwarded in one album are therefore read as one origin, for every channel that forwarded any of them: one that forwarded a single picture of it forwarded that origin too. Counted message by message, two channels forwarding the same album of three pictures once met the default threshold of three shared origins: on a real corpus, where a fifth of the forwards were part of an album, 268 of 1,216 ties rested on that alone, and the ties that stayed counted 43% fewer shared origins. The album is read from the forwards because they are always stored and the origin channel's own messages often are not; where both are, they agree (in 3,695 of 3,696 forwarded albums of that corpus).
3. **Deduplicate.** Per channel and origin message, only the **earliest** forward counts — a channel re-sharing the same origin twice is not two events.
4. **Pair events.** For each origin message, every pair of channels whose (first) forwards lie within `--coordination-window` seconds of each other scores one co-forwarding event for that pair.
5. **Keep repeated pairs.** A pair's tie survives only with at least `--coordination-min-events` events on **distinct origin messages**: a pair in step once is not a tie.
6. **Optionally, keep the backbone.** With `--coordination-backbone-alpha`, only the ties of the [disparity-filter backbone](#the-backbone) of those pairs stay.

Edge weight is the number of distinct co-forwarded origins. Each tie is symmetric and is rendered in both directions, so the map viewer lists partners under *Two ways connections* — the truthful rendering of a mutual relation.

### Node measures

The coordination map carries its own columns (also offered by the *Nodes dimension* selector):

| Key | Meaning |
| :-- | :------ |
| `coordination_strength` | Total co-forwarding events across the channel's retained ties (sum of its edge weights) — the default node size |
| `coordination_partners` | Distinct channels it keeps a retained tie with |
| `coordination_ratio` | Share of the channel's forwarded origins that were co-forwarded with at least one retained partner, in [0, 1] — how much of its forwarding behaviour is synchronised |

Node colours, community assignments, and channel metadata are copied verbatim from the main citation graph, so the two maps are directly comparable: a cluster that is one colour on the citation map stays that colour on the coordination map.

---

## What chance gives a tie

The window and the repetition threshold are conventions. The studies that use such thresholds set them by judgement: a review of the field finds them "typically selected arbitrarily, without a strong underlying theoretical motivation", and the field itself without "well-defined null models against which coordinated behavior can be rigorously assessed" (Mannocci et al. 2026). Repetition does not by itself tell arrangement from coincidence, for two reasons a count cannot see:

- **Bursts.** An origin that many channels forward within minutes puts every two of them in step. On a real corpus of 395 channels, 21% of all the pairs of forwards of one origin fell within the default window, whatever the two channels.
- **Volume.** Two channels that share many origins reach any fixed count. On that corpus one of the heaviest ties, 122 origins forwarded in step, joined two channels that shared 365.

Pulpit therefore gives two things beside the ties. Neither changes which pairs are ties unless you ask for it.

### The list of the ties, against chance

`data_coordination/ties.csv` lists every tie of the map, heaviest first:

| Column | Meaning |
| :----- | :------ |
| `in_step_origins` | Origins the two channels forwarded within the window of each other: the weight of the tie |
| `shared_origins` | Origins the two channels both forwarded, in step or not |
| `expected_in_step` | In-step origins chance gives the pair, over the origins it shares |
| `ratio` | `in_step_origins` over `expected_in_step` |
| `p` | Probability of at least as many in-step origins by chance |

**What chance is here.** Within each origin, the moments at which it was forwarded stay as they are, and it does not matter which channel forwarded at which of them. Two of an origin's *k* forwarders are then in step with probability *m* / C(*k*, 2), where *m* is the number of pairs of its forwards that are in step: all of them in a burst, few when the forwards are spread over days. The origins a pair shares are independent draws of this kind, so the expected count is the sum of those probabilities and the p the upper tail of their sum. Both are exact: no random draw, and the same figures at every run.

**What it holds fixed, and what it does not.** It holds fixed who forwarded what (the two channels' volumes and their common sources) and each origin's own burst. It does not hold fixed a channel's own speed: two channels that are each quick on the same sources are in step more often than it expects, with no arrangement between them. And an origin that only the two channels forwarded says nothing, since there is no other moment either could have taken: its probability is 1 when they are in step. On that corpus half of the origins forwarded by two channels or more (49%) were forwarded by two only.

**How to read it.** A ratio of 1 or under says the tie has what chance gives it. On that corpus the 948 ties counted 6 in-step origins at the median against 6.2 expected, and 29% of them had no more than chance gives: the tie of 122 in-step origins above was one, with 137 expected. A small p (248 of the 948 ties had one of 0.05 or under) says the pair is in step more than the bursts and the volumes explain. It does not say the pair is arranged, and it is **not an error probability**:

- It is one tie's own figure, not corrected for the number of ties read: among hundreds of ties, some small p-values come with no cause at all.
- A channel's own speed is not in it (above).
- This reading of chance is the one Iannucci, Matakos & Kivelä (2026, a preprint) call the *item-virality* null model; they redraw the times with replacement. Of the four null models they compare on labelled information operations, it leaves the least of the operations' own signal, the p-values of the pairs known to coordinate being close to uniform. A null model that attributes more timing patterns to chance, they write, "also absorbs the coordination itself", and "the choice of a null model is a compromise": a tie this reading of chance explains is not thereby shown to be a coincidence.

No tie is dropped by these columns. They are there to say, of each tie, how much of it the bursts and the volumes already account for.

### The backbone

`--coordination-backbone-alpha α` keeps, of the pairs that met the two thresholds, the ties of their disparity-filter backbone (Serrano et al. 2009): a tie stays when it carries more of the in-step origins of either of its channels than an even spread over that channel's ties would give, at significance α. It is the filter coordination studies apply in place of a fixed threshold on the tie weights (Nizzoli et al. 2021; on Telegram, Venâncio et al. 2024). A study of backbone methods for networks of online collective behaviour found it, with the Pólya urn filter, the best at bringing out evidence of coordinated sharing in messaging groups, and a fixed threshold worse than both (Gomes Ferreira et al. 2022).

The filter compares a tie with the other ties of its two channels. It knows nothing of time or of bursts, so it answers another question than the columns above: which ties stand out among a channel's own, not which ones chance explains. On that corpus it kept 76 of the 948 ties at α = 0.05, among 89 channels, 13% of them with no more in-step origins than chance gives; with `--backbone-single-ties test`, the rule of the paper for a channel with one tie, 46 among 45 channels, 9% of them.

With a backbone the node measures are those of the backbone, and `ties.csv` lists its ties. The filter runs on the pairs that met `--coordination-min-events`; to filter every pair that was ever in step, as Nizzoli et al. (2021) filter their whole similarity network, set it to 1. A channel with a single tie follows `--backbone-single-ties` (see [Robustness analysis](robustness-analysis.md)), and when every tie has the same weight the filter has nothing to compare: it is skipped, and the log says so.

---

## Parameters

| Flag | Default | Meaning |
| :--- | :------ | :------ |
| `--coordination-2d` | off | Build the layer and its 2D map (`coordination.html` + `data_coordination/`) |
| `--coordination-3d` | off | Also (or only) build the 3D map (`coordination3d.html`, with its own 3D layout) |
| `--coordination-window` | `300` s | Two forwards of the same origin count as coordinated when they land within this many seconds of each other |
| `--coordination-min-events` | `3` | Minimum distinct shared origins before a pair's tie is kept |
| `--coordination-backbone-alpha` | `0` (off) | Keep, of those pairs, the ties of their disparity-filter backbone at this α; `0.05` is the usual choice when filtering |

**Choosing the window.** Lower values are stricter: at 60 seconds you are essentially selecting automation-scale synchrony (bots, cross-posting tools, simultaneous operators); at 300 seconds (the default) you also catch human-paced pushes ("everyone forward this now"); above ~15 minutes you increasingly admit ordinary fast reaction to the same feeds. There is no universally correct value — the coordinated-behaviour literature typically derives thresholds from the data (e.g. the fast tail of the co-share delay distribution), so treat the default as a starting point and check the sensitivity of your ties to the window before reading them. On a real corpus the same repetition threshold gave 542 ties at 60 seconds, 948 at 300, 1,252 at 900 and 1,884 at an hour. Which window to take is an open question of method: a first study of the parameter finds that its length decides which coordination patterns can be detected at all (Panayiotou, Mannocci & Tesconi 2026, a preprint).

**Choosing the repetition threshold.** `--coordination-min-events` sets how often a pair must be in step before it is a tie. It is a convention, and no count separates arrangement from coincidence: the more origins two channels share, and the more those origins are forwarded in bursts, the sooner the pair passes any fixed number (see [What chance gives a tie](#what-chance-gives-a-tie)). Raise it on dense, high-volume ecosystems; lower it to 2 for small or slow corpora — and say which you did when reporting. Giglietto et al. (2020) read both the interval and the repetition off the data; here both are fixed numbers, and what the count leaves out is in `ties.csv`, tie by tie.

**Choosing the backbone.** `--coordination-backbone-alpha` is off by default, and the map then shows every pair that met the two thresholds. Turn it on (0.05 is the usual level) for a map of the ties that stand out among each channel's own, and say that you did: it is a filter on the ties, not a test of them against chance ([The backbone](#the-backbone)).

---

## Interpretation guardrails

- **Synchrony is evidence, not proof.** A retained tie means *repeated, tightly-timed identical behaviour* — the standard trace of arranged amplification, and also the possible trace of two channels automated onto the same source or run by the same person. The map identifies the pairs worth investigating; intent is established by looking at the channels, not at the score. Tested on ordinary communities, network measures of this kind tell known campaigns apart well and unseen activity much less well, with more false alarms; whether they serve as a detector, the authors conclude, "is still an open question" (Vargas, Emami & Traynor 2020).
- **Breaking news compresses timing organically.** During major events, many channels forward the same origin post quickly, and every two of them are in step. The repetition threshold is no guard against it: an event-heavy period makes ties of its own. A burst is what the chance columns of `ties.csv` hold fixed, so read a tie's `ratio` there, and compare a quiet period before concluding.
- **The chance columns describe; they do not decide.** A ratio of 1 or under is a reason to set a tie aside. A small p is a reason to look at the pair, not a finding, and never the probability that the tie is a coincidence: see [how to read it](#the-list-of-the-ties-against-chance).
- **Absence of a tie is weak evidence.** Coordination via copy-paste, screenshots, or link sharing bypasses the forward header entirely and is invisible to this layer (as it is to the citation graph). Forwards whose origin cannot be resolved are skipped. The layer's ties are a *floor* on coordinated behaviour, never a census.
- **The two maps answer different questions.** High citation-graph prestige with no coordination ties is the profile of an organically amplified source; modest prestige with strong coordination ties is the profile of an amplification arrangement. Read them side by side.

---

## Output files

| File | Content |
| :--- | :------ |
| `coordination.html` | 2D interactive map of the coordination network (with `--coordination-2d`; requires an HTTP server, like `graph.html`) |
| `coordination3d.html` | 3D interactive map (with `--coordination-3d`; requires an HTTP server) |
| `data_coordination/channel_position.json` | 2D layout + ties |
| `data_coordination/channel_position_3d.json` | 3D layout + ties (only with `--coordination-3d`) |
| `data_coordination/channels.json` | Node metadata, coordination measures, community assignments |
| `data_coordination/communities.json` | Community-strategy payload of the matching citation-graph scope (drives colour-by and the legend) |
| `data_coordination/ties.csv` | The ties of the map, one row per pair of channels, with [what chance gives each](#the-list-of-the-ties-against-chance) |
| `data_coordination/timeline.json` | Year switcher entries (only with `--timeline-step year`; lists only years with surviving ties) |
| `data_coordination_<year>/` | Per-year coordination network and its own `ties.csv`, one directory per timeline year with ties (only with `--timeline-step year`) |

Channels with no retained tie do not appear on the coordination map — it shows the coordinated core, not the whole network. When no pair survives the thresholds, the maps are skipped with a console note (widen the window or lower the repetition threshold to loosen them).

### Timeline years

With a timeline (`--timeline-step`), the coordination layer is recomputed **per period** with the same thresholds and the same backbone option, and the coordination maps gain the same period navigator as the main maps. Each period's folder holds its own list of ties, with the chance figures read on that period's forwards. Each period's layout is seeded from the full-range coordination layout and orientation-aligned to it, so channels stay put as you step through the periods and what moves is the *tie structure* — pairs appearing, thickening, and dissolving. Only periods whose network survived the thresholds are listed — a period with forwards but no surviving synchrony simply does not appear. A period is computed on its own forwards, and since only a channel's *earliest* forward of an origin inside the dates counts, a period can now and then show a tie the full range lacks: two channels re-sharing old posts in step, one of which had already shared them alone before the period — over the full range that earlier, solitary share is the one that counts. Such a tie is real synchrony inside its period; its channels are placed by the period's own layout. When the full range has no tie at all there is no coordination page, and no period map is written.

---

## References

- Giglietto, F., Righetti, N., Rossi, L. & Marino, G. (2020) "It takes a village to manipulate the media: coordinated link sharing behavior during 2018 and 2019 Italian elections." *Information, Communication & Society* 23(6):867–891. [doi:10.1080/1369118X.2020.1739732](https://doi.org/10.1080/1369118X.2020.1739732) — coordinated *link sharing*: the same content shared by the same accounts within an unusually short interval, repeatedly.
- Keller, F.B., Schoch, D., Stier, S. & Yang, J. (2020) "Political astroturfing on Twitter: How to coordinate a disinformation campaign." *Political Communication* 37(2):256–280. [doi:10.1080/10584609.2019.1661888](https://doi.org/10.1080/10584609.2019.1661888) — the same message posted or re-posted by several accounts within a short time as the trace of a campaign.
- Pacheco, D., Hui, P.-M., Torres-Lugo, C., Truong, B.T., Flammini, A. & Menczer, F. (2021) "Uncovering coordinated networks on social media: methods and case studies." *ICWSM 2021*. [doi:10.1609/icwsm.v15i1.18075](https://doi.org/10.1609/icwsm.v15i1.18075) — the general framework: build a coordination network from traces of unexpectedly similar behaviour.
- Nizzoli, L., Tardelli, S., Avvenuti, M., Cresci, S. & Tesconi, M. (2021) "Coordinated behavior on social media in 2019 UK general election." *ICWSM 2021*. [doi:10.1609/icwsm.v15i1.18074](https://doi.org/10.1609/icwsm.v15i1.18074) — coordination as a *spectrum* measured by tie weight, rather than a binary label; the multiscale backbone in place of a fixed threshold on the ties.
- Magelinski, T., Ng, L.H.X. & Carley, K.M. (2022) "A synchronized action framework for detection of coordination on social media." *Journal of Online Trust and Safety* 1(2). [doi:10.54501/jots.v1i2.30](https://doi.org/10.54501/jots.v1i2.30) — synchronised identical actions in short windows as the coordination primitive.
- Schoch, D., Keller, F.B., Stier, S. & Yang, J. (2022) "Coordination patterns reveal online political astroturfing across the world." *Scientific Reports* 12:4572. [doi:10.1038/s41598-022-08404-9](https://doi.org/10.1038/s41598-022-08404-9) — the same patterns across campaigns in several countries, set against ordinary users.
- Mannocci, L., Mazza, M., Monreale, A., Tesconi, M. & Cresci, S. (2026) "Detection and characterization of coordinated online behavior: A survey." *ACM Computing Surveys* 58(16), article 401. [doi:10.1145/3839225](https://doi.org/10.1145/3839225) — the review of the field: how the studies filter their coordination networks (fixed thresholds, statistical validation, timing), and the lack of an agreed null model.
- Serrano, M.Á., Boguñá, M. & Vespignani, A. (2009) "Extracting the multiscale backbone of complex weighted networks." *Proceedings of the National Academy of Sciences* 106(16):6483–6488. [doi:10.1073/pnas.0808904106](https://doi.org/10.1073/pnas.0808904106) — the disparity filter.
- Venâncio, O.R., Ferreira, C.H.G., Almeida, J.M. & da Silva, A.P.C. (2024) "Unraveling user coordination on Telegram: A comprehensive analysis of political mobilization during the 2022 Brazilian presidential election." *ICWSM 2024*, 18:1545–1556. [doi:10.1609/icwsm.v18i1.31408](https://doi.org/10.1609/icwsm.v18i1.31408) — the disparity filter on a network of co-sharing in Telegram groups.
- Gomes Ferreira, C.H., Murai, F., Silva, A.P.C., Trevisan, M., Vassio, L., Drago, I., Mellia, M. & Almeida, J.M. (2022) "On network backbone extraction for modeling online collective behavior." *PLOS ONE* 17(9):e0274218. [doi:10.1371/journal.pone.0274218](https://doi.org/10.1371/journal.pone.0274218) — how to choose a backbone method for a network of co-behaviour; coordinated sharing in messaging groups as one of its two cases.
- Iannucci, L., Matakos, A. & Kivelä, M. (2026) "Statistical detectability of coordination." Preprint, [arXiv:2610.37970](https://arxiv.org/abs/2610.37970) — coordination as a test of each pair against a null model; four null models of timing compared on labelled operations, the item-virality one among them.
- Panayiotou, G., Mannocci, L. & Tesconi, M. (2026) "Setting the clock: Evaluating temporal window parameters for coordinated behavior detection." Preprint, [arXiv:2609.21959](https://arxiv.org/abs/2609.21959) — what the length of the window changes in what is detected.
- Vargas, L., Emami, P. & Traynor, P. (2020) "On the detection of disinformation campaign activity with network analysis." *CCSW '20: Proceedings of the 2020 ACM SIGSAC Conference on Cloud Computing Security Workshop*, 133–146. [doi:10.1145/3411495.3421363](https://doi.org/10.1145/3411495.3421363) — coordination-network features tested as a detector against legitimate communities.

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
