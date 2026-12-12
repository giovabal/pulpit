# Audit: the analysis code against the literature and the docs

Done on 2026-12-11 at commit `e917572e`. Ten independent reviews, one per area, each comparing three things: what
the code computes, what the cited papers define, what `docs/` (and the docstrings and `FIXED_PARAMETERS`) say.
Checks ran on synthetic graphs only; line numbers are those of that commit.

**Result.** The formulas themselves match their papers almost everywhere, and most were confirmed numerically
against an independent computation (networkx, scipy, graph-tool, brute force). 100 disagreements were reported:
6 where an exported number is wrong or does not mean what it is said to mean, 24 where the docs or a citation
mislead, 70 small ones (a few of the small ones are merged below, and one is listed under D).

**How far each item was verified.** *rerun* = the check was run again after the review; *read* = confirmed in
the code after the review; *reviewer* = reported with evidence by the reviewer, not rechecked. Simulation figures
are the reviewers'.

**Status.** A, B and C are done (0.32). D was read on 2026-12-12, the real-corpus figures aside. Where an item could be
settled in the code or in the docs, this is what was done:

- *Code changed:* A1–A6; B3 (shell order), B5 (MRQAP without a tie), B8 (no fence when the quartiles coincide),
  B10 (`uniform=False` passed and declared), B22 (q over every channel that could have been a candidate), B23
  (an out-of-target vacancy read from its own posts), B24 (mean place for ties); C4 (label flows read *too low*
  when the readings together flag too many), C14 (self-forwards out of the imported share), C28 (100 posterior
  samples), C41 (two column names), C61 (a declared constant), C66 (the closure day under a western time zone).
- *Docs only, the behaviour kept as designed — to revisit if wanted:*
  - B1: with a timeline a parameter still *holds* when it holds somewhere and fails nowhere (the rule is now
    stated). Reading "cannot tell" on any period as "cannot tell" overall would leave most timelines without a
    verdict, small periods never being able to tell.
  - B11: only a channel's earliest forward of an origin counts, so a period can show a tie the full range lacks
    (now said). Pairing any two forwards within the window would make the layer monotone and catch re-shares in
    step after an earlier solitary share; it changes the definition of an event.
  - B16: settled. `--backbone-single-ties test` applies Serrano's rule; the default keeps the tie. On the
    corpus the two backbones differ by 24 ties of 1,150 (not the several-fold gap of sparse synthetic graphs)
    and the robustness battery reads the same on both.
  - B21: an edge's raw counts are per type, so one re-post can count under two (now said). Counting each
    re-post once on the edge needs the same dedupe in `dyads.citation_events`, whose per-pair counts must equal
    the edge's.
  - C5: the combined weight-classes suggestion is still the largest number named (a test pins it; the workflow
    re-checks a saved value).
  - C39: a deleted origin is still listed (its forwards happened); the docs said it was not.

---

## A. A number is wrong, or is not what it is said to be

**All six are fixed** (uncommitted at the time of writing), each with a test that fails on the old code:
A1 the answer part is signed, so the habit rises with it all along the range; A2 the layout is the largest
component's, the other channels around it; A3 no p without an observed value; A4 placebos are fitted on the
event's own window shape (on pure noise an event 10 weeks from the end now reads p ≤ 0.05 about 5% of the time);
A5 the q-values are adjusted over every pair of a citing and a cited channel (about 1% of null networks get a
validated link); A6 the degree centralities get Freeman's index, PageRank and HITS are named "against the top
score".

**A1. Calibration: the "answer" habit of the structure-free graphs is fitted wrongly when the data's value is at
or below zero** (rerun). `network/calibration.py:768-774, 828-838`. The coefficient enters as `answer * shared`,
so the habit it produces is an even function of it, and the bisection over [−12, 12] assumes it rises. With a
data value ≤ ~0 the search runs to −12 and the graphs show a habit of about +0.55 the network lacks (3 of 8
habit-free toy graphs). `MUTUAL_WEIGHT_CLASSES` and the modularity / baselines / robustness rows of the kinds
"weights as in the data" are judged on those graphs. Fix: search [0, `HABIT_RANGE`], leave the part at 0 for a
goal below the value at 0, warn when the habit shown ends away from the data's.

**A2. SPECTRAL layout collapses the main component to one point with four or more components** (rerun).
`network/layout.py:902-910`. `nx.spectral_layout` skips one zero eigenvalue; a graph with c components has c, so
with three isolated channels all three axes are constant on each component. The eigensolver does not fail, so the
documented fallback never runs. It also uses the unnormalised Laplacian where `docs/graph-layouts.md:61` says
normalised. Fix: lay out the largest component (or skip as many eigenvectors as there are components).

**A3. Homophily by label: q-values too small when a label's internal share is undefined** (read).
`network/label_mixing.py:292-299, 314-321, 686-695`. A label of ≥ 2 channels that sends (or receives) no tie to a
labelled channel has a NaN observed share; `_Tally.p()` then returns the floor 2/(n+1), which enters the
Benjamini–Hochberg family although its own row shows nothing. Every other label's `q (out)` / `q (in)` shrinks.
Fix: mask the p where the observed value is not finite, as the flows already do.

**A4. Event impact: the placebo p is not comparable for an event whose window is cut by the edge of the data**
(read; simulation reviewer). `network/event_impact.py:440` fits the event on the short side, `:557-561` ranks it
against placebos with full windows. On pure noise, an event 10 weeks from the end reads placebo p ≤ 0.05 about
half the time for the slope, 10–15% for the level, whatever the length of the series. `docs/event-impact.md:36,
43, 49` tell the reader to read that p first. Fix: fit the placebos on the event's own window shape, or give no
placebo p / q for a truncated fit.

**A5. Dominance: "validated at q < 0.05" does not hold a 5% rate** (read; simulation reviewer).
`network/dominance.py:401-410`. BH runs only over the links with `c ≥ min_events` (3): the family is selected on
the statistic. Under the test's own null, 26–85% of simulated networks get at least one validated link; BH over
every link with a citation gives 4–13%. Affects the relation, the *allied* role and the validated counts.
`docs/dominance.md:29, 31`; `FixedParameter` `:131-140`. Fix: adjust over every link with ≥ 1 citation and require
the floor in addition.

**A6. "Freeman centralisation" is not Freeman's index** (read). `network/community_stats.py:760-783`. The code
divides by `(n−1) ×` the *observed* maximum, i.e. `1 − mean(others)/max`; Freeman (1978) divides by the maximum
over all graphs (`n−1` for normalised directed degree). The value is Freeman's ÷ C_max, always ≥ Freeman's
(a G(n, p) graph of 200 nodes: 0.526 against 0.056), and the docstring / PARAMETERS note (`:279-287`) calls it "a
conservative lower bound". `docs/whole-network-statistics.md:180-190` cites Freeman with no caveat. The formula
printed equals the code and the SIGNIFICANCE z-scores are unaffected. Fix: divide by `n−1` for the two degree
centralities; for PageRank / HITS rename the index and drop the citation.

---

## B. The docs or a citation mislead

### Calibration, layouts
- **B1. With a timeline a parameter reads *Holds* when it holds on one network and cannot be told on the others**
  (read). `calibration.py:1728` orders `holds` before `unclear`; inside one network the order is the other way
  (`:1975`, `:2015`). `docs/calibration.md:157, 76`.
- **B2. "Reads low → what it flags stands" is unsound for the two-sided tests** (reviewer). `calibration.py:1220-1238`;
  the robustness rows never pass the flagged share (`:1406`). `docs/calibration.md:169`.
- **B3. COMMUNITY_SHELL draws the largest community innermost** (rerun). `layout.py:826-827`; docs
  `graph-layouts.md:101`, docstring `:804` and PARAMETERS `:322` say outermost; isolated nodes are not centred.
- **B4. HYPERBOLIC reading guidance contradicts the radius** (reviewer). `graph-layouts.md:159, 161` (amplifiers at
  the periphery, centre = sources) against in + out degree in `layout.py:885-893`.

### Label mixing, MRQAP
- **B5. MRQAP reports p = 1/(N+1) for every predictor when no two actors are tied** (read). `mrqap.py:204-215,
  281-285, 303`: t is NaN, nothing exceeds. Reachable in a sparse timeline period. Fix: skip a constant dependent
  variable; p `None` when t is not finite.
- **B6. Dekker, Krackhardt & Snijders (2007) cited for more than it says** (reviewer, paper read).
  `docs/dyadic-models.md:32`, `mrqap.py:18-20`: DSP is one of *two* recommended schemes (with Freedman–Lane); the
  paper attributes *partialling* to Krackhardt (1988); its simulations do not cover a binary outcome (the tie
  model).

### Event impact, audience
- **B7. Placebo p presented as assumption-free** (reviewer). Placebo windows overlap week by week: on about two
  years of weeks it rejects 1.5–3 times too often for the slope, and `MIN_PLACEBOS` = 19 does not guard.
  `event_impact.py:479-482`; `docs/event-impact.md:43`. The Abadie et al. citation is for the idea, not this p.
- **B8. Hyperactive accounts: the fence collapses to Q3 when ≥ 75% of accounts wrote one reply** (read).
  `webapp/audience/participation.py:152-162, 230-242`: IQR = 0, so everyone with two replies is "hyperactive";
  just under that share the threshold jumps to about 32. `docs/audience.md:29`.

### Measures
- **B9. Reciprocity is worded as "share of partners that are mutual"; the formula is the share of *ties*
  reciprocated** (reviewer; the formula is plainly Dice, not Jaccard). `docs/network-measures.md:62, 207, 209`;
  `data_dictionary.py:1367`; `_centrality.py:408`. 0.667 against 0.5 on a three-arc example. Docs fix.

### Community detection
- **B10. The assortative SBM is not the model the docs describe** (read: `PPBlockState.entropy(uniform=False)`).
  `community.py:2535-2538, 2565`; `docs/community-detection.md:349` says one within rate and one between: the code
  fits the non-uniform, degree-corrected planted partition (Zhang & Peixoto 2020, Sec. III.A), one internal rate
  per community. Docs fix; pass `uniform=False` explicitly and declare it.

### Dominance, coordination, interesting messages
- **B11. Coordination: "a period's ties are always a subset of the full range's" is false** (read). The earliest
  forward per channel and origin is taken after the date filter (`coordination.py:183-193`), so widening the dates
  can remove an event. `docs/coordination-analysis.md:82`; `structural_analysis.py:2937` (comment) and `:4257-4260`,
  which skips every period's layer when the full range has no tie; CLAUDE.md repeats the claim.
- **B12. Interesting messages: windowed exports recompute the interest score** (reviewer).
  `docs/interesting-messages.md:199` says the hot layer is global only; `structural_analysis.py:2904-2917,
  4048-4063` recompute it against the window's own baseline (the payload says so in `hot_layer_scope`).
- **B13. The 0.5 / 0.3 / 0.2 weights are called "literature-default"** (reviewer; Cha et al. read).
  `interesting-messages.md:42-52`, `webapp/scoring.py:7-8, 26-28`: neither Suh et al. 2010 nor Cha et al. 2010
  gives weights or a composite. The 30-message floor (`:56`) has no source either.
- **B14. "Cha et al.'s weighted indegree" does not exist in that paper** (reviewer, paper read).
  `interesting-messages.md:106, 110`; `interest_structural.py:8-10`; `structural_analysis.py:1618`. Same line 110:
  "a 30-PageRank channel" against "0.001" is not "an order of magnitude".

### Robustness
- **B15. The stated range of R is wrong: 0.5 is the ceiling, not the midpoint** (verified by the algebra:
  S(q) ≤ (N−q)/N). `docs/robustness-analysis.md:220-223, 229`; `metrics.py:15-18`. Schneider et al. (2011): between
  1/N and 0.5; REACH and uniform-weight STRENGTH top at about 1/3. A reader takes 0.45 as middling.
- **B16. The backbone keeps every tie with a degree-1 end; Serrano et al. keep it only if it passes at the other
  end** (read). `disparity_filter.py:164-166, 171-173`; the docstring (`:13-17`) calls the rule "standard". On
  sparse synthetic graphs the backbone is about four times Serrano's. Deliberate and pinned by tests, but nowhere
  marked as a departure; everything behind `--robustness-alpha` and `--community-backbone-alpha` runs on it.
- **B17. `R_strength` attributed to Bellingeri & Cassi (2018)**, whose weighted measure is weighted efficiency; the
  weight carried by the largest component is Dall'Asta, Barrat, Barthélemy & Vespignani (2006), "Vulnerability of
  weighted networks" (reviewer; 2018 full text not obtained). `robustness-analysis.md:194, 196`; `metrics.py:18-23`.
- **B18. The efficiency curve attributed to Bellingeri, Cassi & Vincenzi (2014)**, who measure damage by component
  size only (reviewer, paper read). `robustness-analysis.md:204`; `metrics.py:21-23, 447-451`. Pulpit's variant,
  renormalised to the surviving core, can also *rise* under removal.

### Whole-network statistics
- **B19. Algebraic connectivity** (read). `community_stats.py:628-645` reports the weighted λ₂ of the *largest
  component* (never 0, dependent on the weighting); `docs/whole-network-statistics.md:115-125` and the tooltip
  `network_table.js:136` say λ₂ of the projection, "zero for a disconnected network". The Cheeger inequality quoted
  is the normalised-Laplacian form.

### Edges, copies
- **B20. `docs/configuration.md:270`: "Empty disables edge weighting"** (read). Empty becomes
  `PARTIAL_REFERENCES` (`structural_analysis.py:3098`).
- **B21. One re-post can count twice on the edge and once everywhere else** (read). `graph_builder.py:639-643,
  666-670`: a text copy and an image copy of the same origin, or a copy that also links its source, add 2–3 to the
  raw count but 1 to the citing-message denominator and 1 to the content measures. `configuration.md:282, 295`,
  `image-copies.md:41` say every re-post counts once; a `PARTIAL_REFERENCES` weight can pass 1.

### Vacancy analysis
- **B22. The candidates' q-values are adjusted over a list selected by the statistic** (reviewer, simulated).
  `vacancy_analysis.py:347-361, 601-626`: top `max_candidates` by orphan overlap, BH over those. Under the null
  13–38% of vacancies show a q < 0.05, against about 1% with BH over every channel. `docs/vacancy-analysis.md:293,
  296` ("exactly the scheme applied here"). Fix: p for every in-target channel forwarded after the closure, BH
  over that family, cap for display.
- **B23. A vacancy with no in-target period is scored from none of its own posts** (reviewer, run on the test
  database). Every query on the vacancy's own messages carries `channel_cutoff_q()` (`vacancy_analysis.py:524, 778,
  789-796, 980`): Neighbour-set Equivalence cannot pass 0.5, Brokerage and Writing style are empty, Content
  Continuity *rises*. The docs say any stored channel can be a vacancy, "in target or not" (`:19`, a sentence of
  the last feature). Decide: lift the gate for the vacancy's own side, or say so.
- **B24. hits@k and MRR give tied candidates the best rank** (read). `vacancy_analysis.py:1079`: a successor
  scoring 0 where every candidate scores 0 is "ranked first". `docs/vacancy-analysis.md:306`; export page `:22,
  :180`. Fix: mid-rank, or say that ties count in the successor's favour.

---

## C. Small

### Calibration, layouts, activity
- C1. `graph-layouts.md:45, 53`: Kamada–Kawai described as hop distances; it is directed paths of length 1/weight.
- C2. `graph-layouts.md:31` vs `:37`: ForceAtlas2 both "the same on every run" and "can rotate between runs"; it is
  deterministic, for a fixed number of iterations (not "until forces balance").
- C3. `graph-layouts.md:33, 77`, `layout.py:166-173`: LinLog is Noack's energy model for cluster separation, not
  "designed for scale-free networks"; Fruchterman–Reingold's forces are not linear.
- C4. `calibration.py:2033-2059`: the label-flows row gives a verdict on 200 reference graphs when 40–50 were
  tested (quick / standard effort); "too few graphs to tell" when the pooled count is significantly too high.
- C5. `calibration.py:1757-1761`: `_suggested_together` returns the largest number before testing `more_is_safer`
  (against the module's own rule at `:241-243`).
- C6. `docs/calibration.md`: `:90` the Bonferroni family is per graph *and rewiring mode*; `:98` "doubling the
  fits" is 2× or 4×; `:158` the weight-classes suggestion; `:100, :237` LEIDEN_CPM and the CONSENSUS step are not
  checked and not listed as such.
- C7. `layout.py:234-241` "with the unweighted pass every weight is 1" is stale; `:175-181` fa2 divides by the mass
  of the first endpoint in node order, not Gephi's source; `:871` "Boguña et al. 2010 Mercator" (Mercator is
  García-Pérez et al. 2019).
- C8. `stats/series.py:609-610`: the Forwards chart says "from other monitored channels"; it counts every stored
  source, the channel's own included.
- C9. `docs/configuration.md:229`: "Empty disables FA2"; empty means 7 × channels.

### Label mixing, MRQAP, dyads
- C10. `whole-network-statistics.md:246, 266`, `label_mixing.py:169-170`: the flows' p is twice the smaller tail of
  the signed z, not the share with |z| at least as large (up to a factor of two apart).
- C11. `label_mixing.py:92-95`, `dyadic-models.md:21`: "citations" omit image copies.
- C12. `dyadic-models.md:76`: yearly timeline only; the code runs on every period.
- C13. `dyads.py:37-40, 319`: "absent" means not observed (a dead leaf is absent); its cells are 0, not empty.

### Event impact
- C14. `event_impact.py:218, 326-329`: "imported share" counts a channel's forwards of itself as imported.
- C15. `event_impact.py:398-406, 445-449`: with missing weeks the HAC lags pair adjacent rows, not adjacent weeks
  (1–3% on the standard errors in a toy case).
- C16. `event_impact.py:387`: ⌊4(T/100)^{2/9}⌋ is a rule of thumb from Newey & West's (1994) lag-selection
  parameter, not their automatic lag.

### Measures
- C17. `network-measures.md:136-138`, `_centrality.py:279-295`: with dead leaves drawn, in-degree centrality's
  ceiling is below 1 (they cannot cite).
- C18. `network-measures.md:177`: Burt (1992) carries another book's DOI; the right one is `10.4159/9780674029095`.
- C19. `network-measures.md:17, 46`: "Kuznetsov et al. (2026)" — the first author is Bakenova.
- C20. `network-measures.md:33, 47`, `community-detection.md:272, 277`: Liu, Tang, Zhou **& Do** (2015).
- C21. `network-measures.md:258`, `_centrality.py:492`, `data_dictionary.py:1376`: the in-side h-degree is Zhao &
  Ye (2012), *J. Informetrics* 6(4):619–630; the 2011 paper defines the undirected one.
- C22. `network-measures.md:183`, `_centrality.py:353-355`: Burt's constraint is 1 with a single contact, not
  "maximal"; with equal *edge* weights it can pass 1.125 (1.389 in a toy case).
- C23. `network-measures.md:191`: a clustering of 1 needs the contacts tied in both directions; docstring
  `_centrality.py:387-391` is off by a factor 2 in Fagiolo's symbols.
- C24. `network-measures.md:3`, `whole-network-statistics.md:39`: "regularly amplifies … relative to A's total
  output" (one citation makes an edge; the default divides by A's citing messages); `:39` also names the removed
  `DRAW_DEAD_LEAVES` setting.
- C25. `_base.py:250-253`, `data_dictionary.py:1352`: `activity_start` / `activity_end` use the channel's creation
  date, not "first and last month with a message".
- C26. `_base.py:142-143, 59-60`: stale docstrings (`alive=False`, a `_spreading` module).
- C27. `network-measures.md:289`: inside share is over the neighbours *holding a community*.

### Community detection
- C28. `community.py:737, 2640-2646`: `refine=MCMC` collects 99 partitions, not the 100 declared.
- C29. `community-detection.md:236, 25, 498`: LEIDEN_TEMPORAL "requires `--timeline-step year`"; any disjoint
  timeline does.
- C30. `community-detection.md:440`: the consensus matrix excludes five kinds of strategy, not two (`:432` is right).
- C31. `community.py:890-898`: the identity-link weight is in `community_fits`, not `community_resolutions`.
- C32. `community.py:1606`: K-core folds tie-less channels into its outermost shell; `community-detection.md:396,
  85` say every algorithmic strategy sets them apart.
- C33. `community-detection.md:374, 376`: the consensus note omits that Lancichinetti & Fortunato reattach the
  vertices left with no entry above τ, and overstates the fixed-point argument.
- C34. `community-detection.md:255, 262`, `community.py:2293`: the resolution limit belongs to modularity, not to
  the optimiser; Leiden does not expose it "less sharply".
- C35. `community-detection.md:234`: a channel *absent* from a period is not carried across it (identity links join
  consecutive periods only).
- C36. `community-detection.md:150`: "RBER" is leidenalg's class name, not a term of Traag et al. (2011).
- C37. `community.py:331`: panel help "Empty = single greedy fit" is stale.

### Dominance, interesting messages
- C38. `interesting-messages.md:34-36`, `scoring.py:3-6`: per-channel z-scoring attributed to Salganik, Dodds &
  Watts (2006), which does nothing of the kind.
- C39. `interest_structural.py:231, 250-257`: lost origins are not excluded (docs `:123` say both sides); the
  reaction window is skipped for an origin that is not stored.
- C40. `dominance.py:93, 526`: SpringRank's p uses at most 100 nulls (docs `:61` say the permutations); the p is
  add-one, not a plain share (`:65`).
- C41. `dominance.py:580, 692, 694`: the satellite criterion is `≥ 0.5`, so not "tie-free"; headers "Supplies (sum
  of content shares)" and "Relies (max content share)" name the wrong quantity (content and reach).
- C42. `interesting-messages.md:56, 152, 94, 38`: the floor is per facet; the partition cannot be chosen; 121 is
  about ten dozen.

### Robustness
- C43. `robustness-analysis.md:340-355`: the ban replay "requires `--timeline-step year`"; any disjoint timeline.
- C44. `robustness-analysis.md:235`: `f_c = None` "never crossed even at q = N" cannot happen; `None` means the
  metric is zero before any removal.
- C45. `robustness-analysis.md:285`, `null_model.py:584`, `runner.py:489`: "cells whose p is nan are excluded" — a
  degenerate null gives p = 1 or the floor, and enters the BH family.
- C46. `null_model.py:557`, `structural_analysis.py:1473`, docs `:279`: "K ≥ 79" does not follow from the floor
  (0.05 is reached at K = 39).
- C47. `attacks.py:67-69, 273`: Morone & Makse test ℓ = 1–5 and find saturation at 3–4, not "small radii 2–3".
- C48. `runner.py:505`, docs `:309, 313`: the modular curve of `random` is one order, not the mean; `ratio` is a
  ratio of counts.
- C49. `runner.py:118` "10·|E|" (50 under the reciprocal null); the `--robustness-strategies` help omits three
  strategies.

### Whole-network statistics
- C50. `whole-network-statistics.md:79`: "mutual pairs / edges" is half of what is computed.
- C51. `whole-network-statistics.md:359`, `community_stats.py:122-126`, `network_table.js:194`: "z is known to about
  a tenth of itself, whatever the number of networks" — it is about 1/√(2K): 7% at 100.
- C52. `network_table.js:153`: the configuration baseline's tooltip still says "(and, approximately, strength)".
- C53. `whole-network-statistics.md:159-172`: the four degree-assortativity coefficients are Foster, Foster,
  Grassberger & Paczuski (2010), PNAS 107(24):10815–10820.
- C54. `whole-network-statistics.md:182, 190`: centralisation is computed for five measures, not "every active" one.
- C55. `whole-network-statistics.md:464`: the behavioural-equivalence features omit visual originality.
- C56. `whole-network-statistics.md:407`: "Mean E-I" is weighted by each community's ties.

### Edges, copies
- C57. `crawler/image_hash.py:55-60`: the pHash has 63 informative bits and a constant one, so every distance is
  even (0–62): `--image-copy-distance 7` equals 6. Zauner (2010) uses a mean filter and 64 coefficients. Docs
  `image-copies.md:21, 33`, help "0–64 bits".
- C58. `network-measures.md:376`: a post has one origin, the earliest of any of its pictures; an album whose first
  picture is its own channel's is a self-copy even if another picture copies a channel.
- C59. `configuration.md:297`, `near_copies.py:15`: Tao, Abel, Hauff, Houben **& Gadiraju** (2013).
- C60. `configuration.md:297`, `near_copies.py:6-7`: "Smith, Cordell, Dillon & Stramp 2015" matches no paper (JCDL
  2014, five authors with Wilkerson).
- C61. `image_hash.py:9`: dHash is "kept for … tie-breaks", but nothing reads it; `image_copies.py:174` has an
  undeclared minimum of 2.
- C62. `runner/templates/runner/operations.html:620, 625`: "count / total messages from source channel" — the
  denominator is the citing channel's.

### Vacancy analysis
- C63. `vacancy-analysis.md:182`: Brokerage is not "—" when the neighbourhood is one organisation.
- C64. `vacancy-analysis.md:197-204`: Content Continuity's universe holds the vacancy's own posts of the
  before-window (plus older ones others forwarded), not its back-catalogue.
- C65. `stylometry.py:150-169`, docs `:227, 229`: the z-scores include the vacancy's own text; the kept words are
  the 300 most frequent of the texts compared, not of a reference corpus as in Stamatatos (2017).
- C66. `vacancy_analysis.py:558`: an orphan's organisation is read the day before the closure when `TIME_ZONE` is
  west of UTC.
- C67. `vacancy-analysis.md:288`: the amplifier universe is the in-target channels that forwarded *an in-target
  channel*.
- C68. `vacancy-analysis.md:373`: "the six scores" (seven).

### CLAUDE.md
Not separate findings: CLAUDE.md repeats three of the statements above and needs the same corrections — a
period's coordination ties "provably a subset of the full range's" (B11), `STRENGTH` "of Bellingeri & Cassi 2018"
(B17), and in-/out-degree centrality feeding "Freeman centralisation … (the star bound is exact for it)" (A6, C17).

---

## D. Could not be verified at the time — read since

A second pass on 2026-12-12 read the papers. *Full text* unless said otherwise; the docs are corrected.

- **Bright, Koskinen & Malm (2019)** — not supported. The paper models tie formation in a drug-trafficking
  network (triadic closure, ties through intermediaries) and says nothing of replacement. Removed; the premise
  that replacements are found at short social distance is now cited to Duijn, Kashirin & Sloot (2014), who take
  it from the literature and build it into their simulation (their recovery sections read, not the whole paper).
- **Carley, Lee & Krackhardt, "Destabilizing Networks"** — *Connections* 24(3):79–92 is right (31–34 holds other
  pieces of the issue). Two illustrative simulations: the new leader emerges nearby, is not the most central
  agent and "cannot be predicted just from the social network". "Low-profile" and "often" were not in it.
- **Borgatti (2005), Borgatti & Everett (2006)** — both quotations exist; the first had lost its hedge ("it would
  seem completely inappropriate"), the second its first word. Borgatti counts closeness as fitting what spreads
  by parallel duplication: the exclusion of closeness is Pulpit's own argument, now said so.
- **Shizuka & McDonald (2012)** — the definition and the 0.75 are theirs. A tied pair is left out in their main
  analysis, as in the code; their Appendix 2 keeps it and weights its triads. They show the bias of h′, and cite
  earlier work for h. A value of 1 means no cyclic triad, not a perfect order. The 2014 erratum (on
  randomisations without a triangle, by the first author's lab page) could not be read.
- **Krackhardt & Stern (1988)** — define the E-I index with neither a test nor an expected value, and compute
  it per organisation. The permutation test is UCINET's (Hanneman & Riddle 2005, ch. 8; UCINET's own manual not
  read).
- **Zehring & Domahidi (2023)** — supported: disparity filter at α = 0.05, 10.9% of the ties kept, as a binary
  network, then Infomap.
- **Papakyriakopoulos et al. (2019)** — the Hubert–Vandervieren rule is theirs. 5.3% of commenters wrote 25.8%
  of the comments; that they "set the content of discussions" is the abstract's claim, the results are weaker.
  The 2020 paper: abstract and a secondary source only.
- **The layouts page** — eight statements corrected: LinLog (the logarithmic pull is ForceAtlas2's version of
  Noack's model), *Dissuade Hubs* (meant for directed graphs), Kamada–Kawai (a local minimum), the spectral
  layout (no minimum cut; the plain Laplacian), Spring, UMAP (neighbourhoods, not global distances: on synthetic
  graphs a channel without a tie lands on the rim of the main mass, a separate group far away), the hyperbolic
  layout (the native representation's radius, not a Poincaré disk; Mercator is not exact). Kamada & Kawai and
  Hubert & Arabie were checked from secondary sources only.
- **Still open:** every figure quoted "on a real corpus" without a script in `validation/` (calibration tables,
  stabilities, validated pairs): they need the project's data and the options of the run that gave them.

## E. Checked and found consistent (code = paper = docs)

PageRank, HITS, degree centralities, Burt's constraint, Fagiolo's clustering, reciprocity's formula, effective
and independent amplifiers, h-degree, the Guimerà–Amaral roles and thresholds with the leave-one-out and stability
companions; the exact prefix-filter join (236,122 pairs against brute force, none missed, none spurious), the
rational threshold arithmetic, the Hamming distance on signed storage, the four edge-weight strategies; Leiden
(undirected and directed modularity), CPM and the automatic resolution (= the Reichardt–Bornholdt model at γ = 1),
Louvain, k-core, the SBM family and its confidence column, the multislice construction and ω, every stability
measure; density, transitivity, assortativity, path statistics, modularity and its significance test, ARI / AMI /
NMI / VI, both equivalences, the rewirings' invariants (degrees, mutual ties, own weights, weight classes) in both
modes; Newman's r, E-I, Coleman's index, the flow z and its permutation p, double semi-partialling (identical to
full refits); the disparity p-value, R as Schneider et al.'s equation, the exact reachable-pairs shortcut,
Collective Influence, greedy fragmentation, the Phipson–Smyth p, Benjamini–Hochberg everywhere it is used;
David's score with de Vries' correction, SpringRank, triangle transitivity, the hypergeometric link test's
arguments; every vacancy score, its hypergeometric tails, DV-MA and Cosine Delta; segmented regression,
Newey–West, Gini, the medcouple and the adjusted-boxplot fences, rarefaction, the conditional-Poisson null, the
BiCM fixed point and the Poisson-binomial tail. Constants and defaults in the docs equal the code's throughout.
