# Validation

The simulations and measurements behind figures the documentation quotes. Each can be run again to obtain the figure, or to
see what it becomes after a change to the test it concerns. They are records more than tools: nothing in
Pulpit calls them, and the test suite does not run them.

The pages quote the figures and do not name the scripts: this table is the way from a figure to its script,
by the section it stands in (*The docs it backs*), and each of those pages ends with a line that leads here.
`webapp_engine/tests_validation.py` keeps the table whole: a row for every script, a page behind every row,
no script named in a page.

| Script | What it shows | The docs it backs | Data | Time |
| :-- | :-- | :-- | :-- | :-- |
| `dominance_link_null.py` | How often the dominance analysis validates a link on networks without any preference: 26–85% when the correction runs over the tested links alone, about 1% over every pair of a citing and a cited channel, as Pulpit does. With ten planted preferences, ten links are validated on average. | [Dominance § Validation](../docs/dominance.md) | synthetic | 3 min |
| `dominance_ranking_unknown_pairs.py` | Which ranking finds a planted order when most pairs of channels never interact: with 95% of the pairs unknown SpringRank recovers it at 0.97 and David's score at 0.90, and David's score follows a channel's number of partners. With `--export`, the same on a real network: both rankings fitted on four fifths of an export's pairs and read on the rest. | [Dominance § Channels](../docs/dominance.md#channels-springrank-davids-score-roles) | synthetic; an export's `dominance.json` with `--export` | 10 s |
| `event_placebo_null.py` | How often the placebo test flags an event on pure noise: about half the time for an event near the end of the data ranked against full-window placebos, about one in twenty with placebos cut as the event is; and 10–14% on two years of weeks for an event with its whole window in the data, about 6% from three and a half years. | [Event impact § Inference](../docs/event-impact.md#inference) | synthetic | 6 min |
| `vacancy_q_null.py` | How often a vacancy shows a candidate at q < 0.05 when its channels forward at random: 13–61% when the correction runs over the candidates kept, about 1% over every channel that could have been one, as Pulpit does. | [Vacancy analysis § Statistical calibration](../docs/vacancy-analysis.md#statistical-calibration) | synthetic | < 1 min |
| `uptake_lag_split_half.py` | How many forwards an uptake lag needs before it says something of the channel: two random halves of a channel's forwards order the channels alike at 0.59 with ten forwards or fewer, 0.74 from eleven to fifty, 0.92 above. Also the share of forwards made within minutes of the post, and how far the lag follows the diffusion lag and the number of citers. | [Network measures § Uptake lag](../docs/network-measures.md#uptake-lag) | the project's corpus, read-only | seconds |
| `vacancy_planted_successor.py` | When a vacancy has enough data: how often a successor planted by construction is found, by the number of orphaned amplifiers and by the days observed after the closure. The source of the two thresholds, 10 orphans and 2 months. | [Vacancy analysis § When the data are enough](../docs/vacancy-analysis.md#when-the-data-are-enough) | the project's corpus, read-only | 1–2 min |
| `coordination_albums.py` | What reading an album as one origin changes in the coordination layer: how many forwards are part of an album (22%), whether the album of the forwarding channel is the album of the origin (3,695 of 3,696 where both are stored), and the ties with an album counted once or picture by picture (948 against 1,216, the ties that stay 43% lighter). | [Coordination analysis § How ties are built](../docs/coordination-analysis.md#how-ties-are-built) | the project's corpus, read-only | < 1 min |
| `baselines_structure_free.py` | What the whole-network baselines read on graphs with the network's degrees and weights and nothing else: over the four kinds of such graphs, the three weighted centralisations between −0.2 and +0.4 standard deviations on average with 0–8% beyond 2, the statistics of the wiring −0.4 to +0.5 with 0–12%. With `--earlier`, the baselines that refitted the weights, read from the repository's history: HITS hub −2.0 to −1.7 with 35–45% beyond 2. Also the network's own readings against the two baselines. | [Whole-network statistics § SIGNIFICANCE](../docs/whole-network-statistics.md#significance); [Calibration § Reading the result](../docs/calibration.md#reading-the-result); the note of the rewired baselines in `PARAMETERS.md` | the project's network, read-only | 40 min on 16 processors |
| `robustness_structure_free.py` | What the robustness null reads on backbones with the backbone's degrees and weights and nothing else: over the four kinds of such graphs and the four damage metrics, the out-strength attack between −0.3 and +0.5 standard deviations on average with 2–15% beyond 2, eight attacks together −0.2 to +0.2 with 4–9%. With `--earlier`, the null of earlier releases, read from the repository's history: +2.2 to +3.8 for the out-strength attack. With `--mutual-ties`, what the mutual ties alone do against the configuration null (−1.0 at the median). Also the backbone's own z-scores, three seeds. | [Robustness analysis § The null model and the z-score](../docs/robustness-analysis.md#the-null-model-and-the-z-score); [Calibration § Tests on graphs without structure](../docs/calibration.md#tests-on-graphs-without-structure) | the project's network, read-only | 35 min on 20 processors |
| `colinking_nulls.py` | Three nulls for two channels linking to the same sites: the plain hypergeometric test validates 16,733 of 42,778 pairs, the bipartite configuration model 73, and the null that keeps both degree sequences exactly (curveball graphs, the test `--colinking-fixed-degrees` adds to an export, run by the same function) 301, the 73 among them. The configuration model's p-values are about ten times the exact null's; the exact null's list moves by a handful of pairs with the number of graphs and of trades (296 and 294). | [Outbound links § What the layer reports](../docs/outbound-links.md#what-the-layer-reports) (co-linking pairs) | the project's corpus, read-only | 1 min on 12 processors |
| `style_own_hand.py` | How well the Writing style score finds a channel's own hand: a channel's later posts ranked first against its earlier ones among 31 channels for 71% of the channels with 100–200 words in each half up to 94% above 1,000, and the hidden successor of 162 simulated vacancies ranked first 125 times. With `--ngram 4` or `--no-distortion`, the choices the score was preferred to. | [Vacancy analysis § Score S](../docs/vacancy-analysis.md#score-s--writing-style) | the project's corpus, read-only | 2 min on 22 processors |
| `block_models_read.py` | What the block models find and how firmly, on the whole range and on every period: the nested SBM's blocks beside the Leiden communities (31 blocks holding 20% of the ties, 51% for 13 communities), the fits that return a single block and the stability within reach of the best (0.10 over all the fits, 0.63 within reach, in one yearly network), what sets of 30 and of 60 fits report, and the assortative SBM's split into citing and cited channels in another. | [Community detection § Best of many fits](../docs/community-detection.md#where-the-partition-is-settled), [§ What each block is](../docs/community-detection.md#what-each-block-is), [§ Assortative SBM](../docs/community-detection.md#assortative-sbm); [Calibration § Partitions are reproducible](../docs/calibration.md#partitions-are-reproducible) | the project's network, read-only; needs graph-tool | 2 min on 22 processors |
| `label_flows_null.py` | How often the label-flow tests flag a flow where none should be, on graphs made from the network three ways (labels shuffled, ties by the degrees alone, labels keeping to themselves): the test as it is in 1–8% of the graphs and its second reading in 3–8%, where, under a group of 37 labels, the z read on a normal curve flags 29% and 36% and the counts against label permutation 99% of the graphs made by the degrees alone. Also what the network's own flows read under the two readings. | [Whole-network statistics § Citation flows between labels](../docs/whole-network-statistics.md#citation-flows-between-labels) | the project's network and labels, read-only | 2.5 h on 22 processors |
| `partitions_on_corpus.py` | How far the fits of a detection agree and what the detectors leave apart: two single runs of directed Leiden agree at a median Adjusted Rand Index of 0.85 and find 9 to 13 communities; one fit in 400 reaches the best modularity, and the partition most sets of 50 seeds stop at is 0.94 from it; the fits settle 351 of 384 channels; CPM leaves 40 channels alone at the network's density and never fewer than 25; two SBM instances among five inputs move the consensus to 0.60. | [Community detection § Best of many fits](../docs/community-detection.md#best-of-many-fits-and-how-stable-the-answer-is), [§ Channels that belong to no community](../docs/community-detection.md#channels-that-belong-to-no-community), [§ Consensus](../docs/community-detection.md#consensus) | the project's network, read-only; graph-tool for the block models | 1 min on 12 processors |
| `measures_on_corpus.py` | Figures of the node measures: the connected components of a channel's amplifiers put 98% of the much-cited channels at one bloc, where the independent number runs from 1.1 to 2.8 and is half what rewired graphs give; the h-degree runs from 0 to 28, at 0.90 of the in-degree by rank; what the amplification factor read over the messages still up alone, and how many channels have posts known only from their forwards (126); transitivity the earlier way and now; the channels with nothing but their two volumes. | [Network measures § Independent amplifiers](../docs/network-measures.md#independent-amplifiers), § h-degree, § Amplification factor; [Whole-network statistics](../docs/whole-network-statistics.md) § Transitivity, § Behavioural equivalence | the project's corpus, read-only | 15 s |
| `module_roles_on_corpus.py` | What a within-module role rests on: the roles of the data beside those of 100 group-less graphs (199 peripheral against 20, 26 kinless against 287), the channels next to a threshold (four in ten), the firm roles (274 of 384), what a single citation and the weighted coefficient change, and under each label group the roles that follow the label's size and what the inside share's test says. | [Network measures § Within-module role](../docs/network-measures.md#within-module-role) | the project's network and labels, read-only | 2 min on 12 processors |
| `robustness_on_corpus.py` | The robustness battery under the two rules for a single tie of the backbone (1,162 ties against 1,136; the largest shift in R 0.05); where the collective influence scores run out (after 17 to 23% of the channels) and the attack's critical share with equal scores ordered as now and by id alone, as until 0.31; the efficiency lost with one channel in twenty removed, and the curve of earlier releases, which rose. The two earlier modules are read from the repository's history. | [Robustness analysis § The backbone](../docs/robustness-analysis.md#the-backbone-disparity-filter), § Dismantling attacks, § The weighted efficiency curve | the project's network, read-only; the repository's history | 2 min on 12 processors |
| `random_graphs_keep.py` | What the random graphs keep of every channel's weights, now and when the weights were refitted: out-strengths exact and in-strengths at r = 0.74 with the data's now; under the refit, the Gini index of the weights from 0.77 to 0.83 on the whole network and from 0.51 to 0.70 on the backbone, where the out-strengths were left 7% off. | [Robustness analysis § The null model and the z-score](../docs/robustness-analysis.md#the-null-model-and-the-z-score); [Whole-network statistics § SIGNIFICANCE](../docs/whole-network-statistics.md#significance) | the project's network, read-only; the repository's history | 15 s |
| `label_flows_graphs.py` | The random graphs behind the label flows: the spread's formula within 11% of the spread measured across the graphs for nine tested flows in ten; the rescaled table that was set aside, up to five spreads from the graphs' mean on the largest flows; the graphs of the second reading settled at the usual attempts (0.1 to 0.2 spreads from their value at twenty times as many). | [Whole-network statistics § Citation flows between labels](../docs/whole-network-statistics.md#citation-flows-between-labels) | the project's network and labels, read-only | 8 min on 3 processors |
| `temporal_starts.py` | What the three starts and the re-linking change in the temporal communities: on seven yearly periods the stability across the periods goes from 0.49 to 0.84 at ω = 0.5; where the fits come from by coupling, how many channels keep their community from one period to the next (59% at ω = 0.5, 95% at 5), and the same on a quarterly timeline (0.50 to 0.74). | [Community detection § Leiden temporal](../docs/community-detection.md#leiden-temporal) | the project's network, read-only | 35 min on 12 processors |
| `modularity_structure_free.py` | What the modularity test reads on graphs without groups, under seven rules for where the heavier weights go, with the present random graphs and with those of the release before the test was calibrated (from the repository's history): −0.4 to 0.0 now where the habits are the network's, against −1.8 to +4.0 before. Also the three optimisers, the test's power on the network with half and two thirds of its wiring shuffled away (14 and 7 graphs of 20 flagged), and the network's own Q against its random graphs, whole range, year by year and with the dead leaves drawn. | [Whole-network statistics § Modularity significance](../docs/whole-network-statistics.md#modularity-significance); [Calibration § Reading the result](../docs/calibration.md#reading-the-result) | the project's network, read-only; the repository's history | 1 h on 10 processors |
| `image_bands.py` | Which images get no fingerprint for varying along one axis only: none of 840 made-up flags is hashed (their energy off the axis stays under a hundred-thousandth, the threshold is a ten-thousandth), where half the pairs of different flags lay within the default distance without the rule; mirror-symmetric pictures keep a fingerprint on half the bits, and 0.6% of their pairs lie within that distance; of 60,721 stored pictures two are images of bands and the lowest of the others stands at twice the threshold. | [Image copies § Fingerprints](../docs/image-copies.md#1-fingerprints) | made-up images; the project's stored pictures, read-only | 80 s on 8 processors |
| `centralisation_random_graph.py` | What the two centralisation formulas read on a network without structure: on random graphs of 200 channels sending ten ties each, 0.48 by the top-score formula (PageRank, and the in-degrees) against 0.05 by Freeman's index. | [Whole-network statistics § Centralisation](../docs/whole-network-statistics.md#centralisation-per-centrality-measure) | synthetic | 10 s |

Run them from the repository root, with the project's interpreter:

```sh
python validation/dominance_link_null.py
python validation/dominance_ranking_unknown_pairs.py --export exports/NAME/data/dominance.json
python validation/vacancy_planted_successor.py --csv runs.csv
python validation/robustness_structure_free.py --like-export NAME     # the network built as exports/NAME was
```

Each takes an option for a quicker, noisier look (`--runs`, `--bootstrap`, `--graphs`, `--samples`, `--fits`),
and says in its first lines what it does and what it found when it was written.

## The corpus the scripts read

The scripts marked *the project's corpus* or *network* read a database. Read from the one the installation
works on, a figure moves with every crawl: it cannot be checked again, and a figure that moved cannot be told
from one a change of the code moved. So they read one frozen copy of it:

```sh
python validation/snapshot.py make --like-export NAME    # once: copy the database, link the pictures
python validation/snapshot.py show --check               # what the scripts read, and that it is what was made
```

`make` writes `validation/snapshot/`, which is never part of the repository and holds no credential: the
database, copied whole in one read (a SQLite installation only); the pictures of its messages, as links to the
installation's files, which take no room and keep the files if the installation deletes them; and
`snapshot.json`, which says when it was made and from which state of the code, the copy's size and SHA-256,
and the options of the export the scripts are run with. From then on every script that opens the database
reads the copy, and says so as it opens it. `PULPIT_VALIDATION_SNAPSHOT=live` reads the installation's own
database, and a folder's path there names a snapshot made elsewhere (`make --to DIR`).

**The figures the pages quote from the scripts that read a database are those of one snapshot**: made on
2026-12-23 with the code of 0.33, from a database last written on 2026-12-16 whose last message is of
2026-12-15 (SHA-256 `1d117bf743b90c1c…`), the network built with the options of one export of that corpus.
(`dominance_ranking_unknown_pairs.py --export` reads an export's own file, which does not change.)

Moving to another snapshot is a decision, taken with `make --replace`: every script that reads the corpus is
then run again and the pages take the new figures, all of them, in one change. Between two snapshots, a figure
that moves was moved by the code.

## Four things to know


- **They call the analysis' own functions**, some of them internal (`_fit_at`, `_bh_adjust`, …), so that what
  is simulated is what Pulpit computes. A refactoring that renames one breaks the script that uses it: fix the
  call, and run the script again to check that the figure still stands.
- **Most scripts read the database** (*the project's corpus* or *network* in the table): the forwards between
  channels as ids and dates, the links of the messages as site names, for `style_own_hand.py` the text of the
  channels' own posts, and those that take `--like-export` build the network as an analysis does. They write
  nothing to it, and print figures only: no name, no text. Their figures are those of the corpus they are run
  on (the snapshot, above). On another corpus, or after much more crawling, run them again: if the chance of finding the planted
  successor passes one half at another number of orphans, `MIN_ORPHANED_AMPLIFIERS` and `MIN_MONTHS_OBSERVED`
  in `network/vacancy_analysis.py` are the two values to revisit.
- **Some set an earlier release beside the present code** (*the repository's history* in the table, and the
  `--earlier` options): `_setup.earlier(revision, path)` loads a module as it was at a commit, with `git show`,
  so the figure of what Pulpit used to compute is computed by the code that computed it. They need a clone with
  its history; the commits are named at the top of each script.
- **The figures vary a little from run to run** with `--runs`; the seeds are fixed, so the same command gives
  the same output.

To see what a change of code does to a real export, there are two tools at the repository root:
`rerun_export.py` prints the command that makes an export again with its recorded options, and
`compare_exports.py` lists what differs between two exports.
