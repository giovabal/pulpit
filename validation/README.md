# Validation

The simulations and measurements behind figures the documentation quotes. Each can be run again to obtain the figure, or to
see what it becomes after a change to the test it concerns. They are records more than tools: nothing in
Pulpit calls them, and the test suite does not run them.

| Script | What it shows | The docs it backs | Data | Time |
| :-- | :-- | :-- | :-- | :-- |
| `dominance_link_null.py` | How often the dominance analysis validates a link on networks without any preference: 26–85% when the correction runs over the tested links alone, about 1% over every pair of a citing and a cited channel, as Pulpit does. With ten planted preferences, ten links are validated on average. | [Dominance § Validation](../docs/dominance.md) | synthetic | 3 min |
| `dominance_ranking_unknown_pairs.py` | Which ranking finds a planted order when most pairs of channels never interact: with 95% of the pairs unknown SpringRank recovers it at 0.97 and David's score at 0.90, and David's score follows a channel's number of partners. With `--export`, the same on a real network: both rankings fitted on four fifths of an export's pairs and read on the rest. | [Dominance § Channels](../docs/dominance.md#channels-springrank-davids-score-roles) | synthetic; an export's `dominance.json` with `--export` | 10 s |
| `event_placebo_null.py` | How often the placebo test flags an event on pure noise: about half the time for an event near the end of the data ranked against full-window placebos, about one in twenty with placebos cut as the event is; and 10–14% on two years of weeks for an event with its whole window in the data, about 6% from three and a half years. | [Event impact § Inference](../docs/event-impact.md#inference) | synthetic | 6 min |
| `vacancy_q_null.py` | How often a vacancy shows a candidate at q < 0.05 when its channels forward at random: 13–61% when the correction runs over the candidates kept, about 1% over every channel that could have been one, as Pulpit does. | [Vacancy analysis § Statistical calibration](../docs/vacancy-analysis.md#statistical-calibration) | synthetic | < 1 min |
| `uptake_lag_split_half.py` | How many forwards an uptake lag needs before it says something of the channel: two random halves of a channel's forwards order the channels alike at 0.57 with ten forwards or fewer, 0.72 from eleven to fifty, 0.93 above. Also the share of forwards made within minutes of the post, and how far the lag follows the diffusion lag and the number of citers. | [Network measures § Uptake lag](../docs/network-measures.md#uptake-lag) | the project's corpus, read-only | seconds |
| `vacancy_planted_successor.py` | When a vacancy has enough data: how often a successor planted by construction is found, by the number of orphaned amplifiers and by the days observed after the closure. The source of the two thresholds, 10 orphans and 2 months. | [Vacancy analysis § When the data are enough](../docs/vacancy-analysis.md#when-the-data-are-enough) | the project's corpus, read-only | 1–2 min |
| `coordination_albums.py` | What reading an album as one origin changes in the coordination layer: how many forwards are part of an album (22%), whether the album of the forwarding channel is the album of the origin (3,695 of 3,696 where both are stored), and the ties with an album counted once or picture by picture (948 against 1,216, the ties that stay 43% lighter). | [Coordination analysis § How ties are built](../docs/coordination-analysis.md#how-ties-are-built) | the project's corpus, read-only | < 1 min |
| `baselines_structure_free.py` | What the whole-network baselines read on graphs with the network's degrees and weights and nothing else: over the four kinds of such graphs, the three weighted centralisations between −0.2 and +0.4 standard deviations on average with 0–8% beyond 2, the statistics of the wiring −0.4 to +0.5 with 0–12%. | [Whole-network statistics § SIGNIFICANCE](../docs/whole-network-statistics.md#significance), and the note of the rewired baselines in `PARAMETERS.md` | the project's network, read-only | 40 min on 16 processors |
| `robustness_structure_free.py` | What the robustness null reads on backbones with the backbone's degrees and weights and nothing else: over the four kinds of such graphs and the four damage metrics, the out-strength attack between −0.3 and +0.5 standard deviations on average with 2–15% beyond 2, eight attacks together −0.2 to +0.2 with 4–9%. Also the backbone's own z-scores, three seeds. | [Robustness analysis § The null model and the z-score](../docs/robustness-analysis.md#the-null-model-and-the-z-score) | the project's network, read-only | 35 min on 20 processors |
| `colinking_nulls.py` | Three nulls for two channels linking to the same sites: the plain hypergeometric test validates 16,733 of 42,778 pairs, the bipartite configuration model 73, and the null that keeps both degree sequences exactly (curveball graphs) 300, the 73 among them. The configuration model's p-values are about ten times the exact null's. | [Outbound links § What the layer reports](../docs/outbound-links.md#what-the-layer-reports) (co-linking pairs) | the project's corpus, read-only | 2 min on 20 processors |
| `style_own_hand.py` | How well the Writing style score finds a channel's own hand: a channel's later posts ranked first against its earlier ones among 31 channels for 71% of the channels with 100–200 words in each half up to 94% above 1,000, and the hidden successor of 162 simulated vacancies ranked first 125 times. With `--ngram 4` or `--no-distortion`, the choices the score was preferred to. | [Vacancy analysis § Score S](../docs/vacancy-analysis.md#score-s--writing-style) | the project's corpus, read-only | 2 min on 22 processors |
| `block_models_read.py` | What the block models find and how firmly, on the whole range and on every period: the nested SBM's blocks beside the Leiden communities (31 blocks holding 20% of the ties, 51% for 13 communities), the fits that return a single block and the stability within reach of the best (0.10 over all the fits, 0.63 within reach, in one yearly network), what sets of 30 and of 60 fits report, and the assortative SBM's split into citing and cited channels in another. | [Community detection § Best of many fits](../docs/community-detection.md#where-the-partition-is-settled), [§ What each block is](../docs/community-detection.md#what-each-block-is), [§ Assortative SBM](../docs/community-detection.md#assortative-sbm); [Calibration § Partitions are reproducible](../docs/calibration.md#partitions-are-reproducible) | the project's network, read-only; needs graph-tool | 2 min on 22 processors |
| `label_flows_null.py` | How often the label-flow tests flag a flow where none should be, on graphs made from the network three ways (labels shuffled, ties by the degrees alone, labels keeping to themselves): the test as it is in 1–8% of the graphs and its second reading in 3–8%, where, under a group of 37 labels, the z read on a normal curve flags 29% and 36% and the counts against label permutation 99% of the graphs made by the degrees alone. Also what the network's own flows read under the two readings. | [Whole-network statistics § Citation flows between labels](../docs/whole-network-statistics.md#citation-flows-between-labels) | the project's network and labels, read-only | 2.5 h on 22 processors |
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

Three things to know:

- **They call the analysis' own functions**, some of them internal (`_fit_at`, `_bh_adjust`, …), so that what
  is simulated is what Pulpit computes. A refactoring that renames one breaks the script that uses it: fix the
  call, and run the script again to check that the figure still stands.
- **Nine scripts read the database** (*the project's corpus* or *network* in the table): the forwards between
  channels as ids and dates, the links of the messages as site names, for `style_own_hand.py` the text of the
  channels' own posts, and those that take `--like-export` build the network as an analysis does. They write
  nothing to it, and print figures only: no name, no text. Their figures are those of the
  corpus they are run on. On another corpus, or after much more crawling, run them again: if the chance of
  finding the planted successor passes one half at another number of orphans, `MIN_ORPHANED_AMPLIFIERS` and `MIN_MONTHS_OBSERVED` in
  `network/vacancy_analysis.py` are the two values to revisit.
- **The figures vary a little from run to run** with `--runs`; the seeds are fixed, so the same command gives
  the same output.

To see what a change of code does to a real export, there are two tools at the repository root:
`rerun_export.py` prints the command that makes an export again with its recorded options, and
`compare_exports.py` lists what differs between two exports.
