# Boundary

*Which channels around the target behave like its members?*

A project studies the channels you labelled in target. Around them are the channels they cite without being in target themselves: the **environment**, which Crawl Channels collects when its *Environment* switch is on (see [The environment](environment.md)). Some of those channels are large sources everybody cites. Others are members you have not found yet. The Boundary page tells the two apart as far as the citations can, and lists the environment channels with the likeliest members first.

It decides nothing and labels nothing. It is a list to read from the top: open the first channels, look at what they post, and label in target those that belong (Manage → Channels, *Environment* filter).

There is no switch for it. An analysis with an **Environment level** of 1 or more (`--environment-depth`) writes it whenever the network holds environment channels: `data/boundary.json` always, `boundary.html` with `--html`, `boundary.xlsx` with `--xlsx` and `boundary.csv` with `--csv`.

---

## Why a ranking is needed

An environment channel was found from one side only: an in-target channel cited it. That side says little. A news agency cited by forty in-target channels is no member of the movement, and a small chapter cited by two may be.

The environment crawl stored the channel's own messages, so the other side is known too: what *it* cites. A member turns to the target. A general source turns to the rest of Telegram. The scores below read both sides, on the citations of the analysis: forwards and mentions, and the text and image copies when those options are on. A channel's citations of itself are left out.

## The scores

| Score | What it is | What it says |
| :-- | :-- | :-- |
| **Share to target** | The channel's citations of in-target channels, over all the citations it makes, of a channel of the analysis or not | How far its attention goes to the target |
| **Share to target, at least** | The same share with the number of citations behind it counted: the lower end of its 95% Wilson interval | The share its citations support. One citation, of an in-target channel, is a share of 100% and at least 21%; ninety of a hundred, 90% and at least 83% |
| **Seed PageRank** | Personalised PageRank with the in-target channels as the seed set: where a walk along the ties ends up when it keeps restarting from an in-target channel | How close it stands to the target, through its own ties and those of its neighbours |
| **Mutual** | In-target channels that cite it and that it cites | Ties that run both ways |
| **Cited by** | In-target channels citing it | What the crawl found it by, and all a [dead leaf](network-measures.md#self-citations-and-dead-leaves) shows |
| **Cites** | In-target channels it cites | The other side, as a count |

**All the citations it makes** counts the channels outside the analysis too. About half of the environment channels' citations leave the network: on a real corpus 48% of them, against 6% of the in-target channels'. Counted inside the network alone, a general source that cited the target ten times and the rest of Telegram a thousand times would look wholly turned to the target.

**The lower bound** is there for the small counts. A channel with a single citation has a share of 0% or 100%, and a list ordered by the share opens with such channels. The Wilson interval (Wilson 1927) is the one recommended for small counts (Brown, Cai & DasGupta 2001). It is used here to order shares that rest on unequal numbers of citations, not as a confidence statement: a channel forwards in bursts, and its citations are not independent draws.

**The seed PageRank** follows Kloumann & Kleinberg (2014), who compared the ways of finding the members of a community from some of them and found the rankings by personalised PageRank from the known members the clear winners. The walk steps along ties in either direction; a tie weighs the share of the citing channel's citations it carries, whatever the edge-weight strategy of the analysis; the damping factor is that of the [PageRank measure](network-measures.md#pagerank), 0.85. The score is not divided by the channel's degree: in two of the three networks they studied the undivided score found more members.

## Which score to trust: the check

No score is the right one for every network, so each is tested on the network at hand. The test uses the only members that are known: the channels already in target.

1. A fifth of the in-target channels are **hidden**. The others are the target for this run.
2. The **candidates** are the channels a crawl from that smaller target would have reached, by as many citation hops as the analysis' environment level: the environment channels it cites, and the hidden channels it cites.
3. Each score ranks the candidates against the smaller target.
4. This is done 30 times, with other channels hidden.

Two figures come out for each score:

- **Found again** — of the hidden channels, the share the score ranks among the first *k* candidates, *k* being their number. It is recall among a fixed number of first guesses, as Kloumann & Kleinberg measure it. A score that told nothing would find about one hidden channel in twenty-five on the corpus below.
- **Above an environment channel** — how often a hidden channel has a higher score than an environment channel (the area under the ROC curve). 50% is chance.

The candidates are ordered by the score that found most. The page shows the figures of all the scores, and for each the usual value of a hidden in-target channel beside that of an environment channel: a yardstick for the table under it.

The check also says how much an environment crawl can find at all: the share of hidden channels that the others cite, and that a crawl from them would therefore have **reached**.

It is not run with fewer than 20 in-target channels with a tie. The candidates are then ordered by the lower bound of their share to target.

### What the check found on a real corpus

On a network of 395 in-target channels with 2,175 environment channels one citation hop out:

| Score | Found again | Above an environment channel |
| :-- | --: | --: |
| Share to target, at least | 61% | 89% |
| Share to target | 58% | 89% |
| Mutual | 44% | 83% |
| Seed PageRank | 43% | 88% |
| Cited by | 32% | 85% |
| Cites | 28% | 83% |

A crawl from four fifths of the in-target channels reached 97% of the fifth hidden, and never under 92%. The channels citing a candidate, which is all that was known before the environment was crawled, found a third of the hidden channels; the candidate's own citations found six in ten. A hidden in-target channel sent half of its citations to the rest of the target (51% at the median, 27 to 70% for the middle half); an environment channel, none (the middle half between 0 and 1%). Of the 2,175 environment channels, 38 sent half of their citations or more to the target, and 87 three tenths or more.

## Reading it

- **Start from the top, and stop when the channels stop belonging.** The page does not say where that is. The usual value of a hidden in-target channel is the nearest thing to a line: a candidate whose share is in the range of the in-target channels' own turns to the target as they do.
- **Look at the counts beside a share.** *Citations to target* and *Citations made* are in the table. The *Min. citations made* filter hides the channels whose share rests on a handful.
- **Citing is not belonging.** A channel that watches the target to denounce it sends its citations there too, and so does a fan who belongs to nothing. The scores find the channels turned to the target; you say which of them are members.
- **Label, crawl, look again.** A channel you label in target becomes a monitored channel: the next environment crawl reads its citations too, and the next analysis has a new boundary to look across. Stop when the top of the list no longer holds a channel that belongs.

## Guardrails

- **How many of the first candidates belong, the check cannot say.** It measures how well a score separates in-target channels from environment channels. How many members the environment holds is what is not known, and the share of real members among the first fifty depends on it.
- **A candidate found before a hidden channel counts as a miss.** If the environment holds members, the check takes each one ranked above a hidden channel for an error. The figures are therefore a floor.
- **The check assumes the missing members resemble the known ones.** A target built from one kind of channel finds more of its kind. A member that cites nobody is invisible to every score.
- **Only the channels the target cites are here.** A channel that cites the target without being cited by it was never crawled. The crawl follows citations outward; Telegram offers no way to list who forwards a channel.
- **No line is drawn.** The usual way to turn a seed PageRank into a set is a sweep for the cut of lowest conductance, over the scores divided by the degree (Andersen, Chung & Lang 2006). A channel's degree is not known here: its ties beyond the last level crawled are not in the network. And the boundary of a study is a decision of its design (Laumann, Marsden & Prensky 1983), which a threshold would only hide.
- **The scores follow the analysis' options.** The date window, `--mentions`, the channel types and the scope filter decide which citations count. Dead leaves are no candidates: their own citations were never read.

## Outputs

- `data/boundary.json` — the check (per score: found again, its lowest and highest run, the share of hidden channels ranked above an environment channel, the quartiles of the two kinds of channel) and one entry per environment channel with its scores and the counts behind them.
- `boundary.html` (with `--html`) — the check, then the candidates in a table you can sort, filter and search.
- `boundary.xlsx` (with `--xlsx`: `Candidates`, `Scores`) and `boundary.csv` (with `--csv`, the candidates).

The page covers the whole range of the analysis; a timeline adds no page per period. The fixed parameters — the walk's damping, the interval of the lower bound, the share hidden and the number of runs with their seed, the fewest in-target channels the check needs — are listed in each export's `PARAMETERS.md`.

## References

- Andersen, R., Chung, F. & Lang, K. (2006) "Local graph partitioning using PageRank vectors." *47th Annual IEEE Symposium on Foundations of Computer Science (FOCS)*: 475–486. [doi:10.1109/FOCS.2006.44](https://doi.org/10.1109/FOCS.2006.44) — the sweep over a personalised PageRank vector, in the order of the scores divided by the degrees, for a cut of low conductance.
- Brown, L.D., Cai, T.T. & DasGupta, A. (2001) "Interval estimation for a binomial proportion." *Statistical Science* 16(2):101–133. [doi:10.1214/ss/1009213286](https://doi.org/10.1214/ss/1009213286) — the Wilson interval recommended for small counts.
- Kloumann, I.M. & Kleinberg, J.M. (2014) "Community membership identification from small seed sets." *Proceedings of the 20th ACM SIGKDD International Conference on Knowledge Discovery and Data Mining*: 1366–1375. [doi:10.1145/2623330.2623621](https://doi.org/10.1145/2623330.2623621) — personalised PageRank from the known members as the best ranking of the others; the undivided score ahead of the degree-normalised one in two networks of three; recall among the first *k* of a ranking.
- Laumann, E.O., Marsden, P.V. & Prensky, D. (1983) "The boundary specification problem in network analysis." In Burt, R.S. & Minor, M.J. (eds) *Applied Network Analysis: A Methodological Introduction*. Sage.
- Wilson, E.B. (1927) "Probable inference, the law of succession, and statistical inference." *Journal of the American Statistical Association* 22(158):209–212. [doi:10.1080/01621459.1927.10502953](https://doi.org/10.1080/01621459.1927.10502953)

*The figures this page quotes from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
