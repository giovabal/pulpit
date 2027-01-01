# Calibration

*Do the values fixed in Pulpit's code hold on your network?*

Several results of an analysis rest on values that are fixed in the code: how many swap attempts turn a rewired network into a random one, how many seeded fits make a reported partition reproducible, how the random networks carry the weights. The code that uses them runs on each project's own data, so the random networks of your analysis are built from your network. But the evidence that those values are *enough* was measured once, on one real corpus. A network of another size, density or share of mutual ties may need more. One more value is about the posts and not the network: the age at which their views, shares and reactions have settled.

A calibration repeats the checks on the network at hand and says, for each value it can check, whether it holds. The check itself changes nothing: it reads the network, computes, and reports. What it finds can then be **saved** as a set of values under a name, and **chosen for an analysis** in place of Pulpit's own.

Run it from **Manage → Calibration** (`/manage/calibration/`) or from a terminal with `python manage.py calibrate`. Its place is between the analyses you explore with and the one you report: once the corpus is collected and labelled and the options of the analysis are settled, and again when the network has changed much ([Workflow § Before you rely on the numbers](workflow.md#before-you-rely-on-the-numbers)).

---

## What can be calibrated

| Parameter | Value | What it does | Checked by |
| :-------- | ----: | :----------- | :--------- |
| Swap attempts per tie (`SWAPS_PER_EDGE`) | 10 | A random network that keeps the degrees is made by swapping the targets of two ties, again and again. Behind the *configuration* baseline of the whole-network statistics and the default random networks of the robustness analysis. | Random graphs settle |
| Swap attempts per tie, reciprocity kept (`RECIPROCAL_SWAPS_PER_EDGE`) | 50 | The same for the random networks that also keep every channel's mutual ties. Behind the modularity test, the *reciprocal* baseline, the label flows and the reciprocal choice of the robustness analysis. | Random graphs settle |
| Weight classes of mutual ties (`MUTUAL_WEIGHT_CLASSES`) | 5 | In the random networks that keep reciprocity, a heavy mutual tie stays answered by a heavy one: each channel's mutual ties are sorted by weight into this many classes, and pairs exchange partners within the same two classes only. | Modularity test |
| Leiden: seeded fits (`LEIDEN_RUNS`) | 100 | Every Leiden detection runs this many times and reports the best fit. | Partitions are reproducible |
| Louvain: seeded fits (`LOUVAIN_RUNS`) | 50 | The same for Louvain. | Partitions are reproducible |
| SBM: seeded fits (`SBM_FIT_RESTARTS`) | 30 | Every stochastic block model, the assortative one included, is fitted this many times and reports the fit with the shortest description length. | Partitions are reproducible, on request |
| Label flows: reference graphs (`FLOW_REFERENCE_GRAPHS`) | 200 | The ties each label is expected to send to each other label are the mean over this many rewirings. | Label flows |
| Days for a post's counts to settle (`SETTLED_AFTER_DAYS`) | 45 | Views, shares and reactions last read before this many days are read too early: an export's [Activity page](activity.md#counts-read-too-early) marks the months with too many such posts as provisional. | Counts have settled |

The page lists them with Pulpit's own values, which are read from the code. An analysis uses those unless a [saved calibration](#saved-calibrations) is chosen for it. The values an analysis read are recorded in its export's [`PARAMETERS.md`](export-formats.md#parametersmd--the-parameters-of-the-run).

Three checks test a whole procedure instead of a single value: the **modularity test**, the **whole-network baselines** (the `SIGNIFICANCE` statistics) and the **robustness null**. They answer one question: does the test read nothing where there is nothing? (The first of them also judges one value, the weight classes of the table above, by trying other numbers of them.)

---

## Running it

**From the Structural Analysis form.** **Calibrate these settings**, at the foot of the options in **Operations → Structural Analysis** (next to *Write CLI command*), opens the Calibration page on the network the form would build as it is set at that moment, saved or not: its dates, scope, edge weights and the rest, with its Timeline and Window and the calibration chosen in its *Calibration* box. This is the way to calibrate the analysis you are about to run. Nothing starts until you press *Run calibration* there.

**From the page.** Choose the checks, the effort, the network, the timeline and its window (as in Structural Analysis), the values to check (Pulpit's own, or a saved calibration's) and the number of worker processes, and press **Run calibration**. The run goes on in the background; the page follows its log, and **Stop** ends it, keeping the checks it finished. Every calibration is kept in the database and listed at the bottom of the page.

**From a terminal.**

```sh
python manage.py calibrate --list                          # the parameters and the checks
python manage.py calibrate                                 # every check, standard effort
python manage.py calibrate --checks rewiring,fits --effort quick
python manage.py calibrate --like-export my_export         # the network that export was made from
python manage.py calibrate --timeline-step year            # the whole range and the network of every year
python manage.py calibrate --timeline-step quarter --timeline-window 12   # 12-month windows, one per quarter
python manage.py calibrate --checks modularity --weight-classes 1,3,8
python manage.py calibrate --checks counts                 # only the posts' counts: seconds
python manage.py calibrate --checks fits --block-models     # also the number of fits of the block models
python manage.py calibrate --calibration "Spring corpus"    # check a saved calibration's values
```

| Option | What it does |
| :----- | :----------- |
| `--checks` | Comma-separated: `rewiring`, `fits`, `modularity`, `baselines`, `robustness`, `flows`, `counts`, or `ALL` (default). |
| `--effort` | `quick`, `standard` (default) or `thorough`: how many graphs each check reads ([the numbers](#the-efforts)). More graphs tell smaller deviations apart. |
| `--jobs N` | Worker processes. Default: half the processors, at most 8. |
| `--like-export NAME` | Build the network with the options the export `exports/NAME/` was made with. |
| `--calibration NAME` | Check the values of a saved calibration in place of Pulpit's own. |
| `--timeline-step` | `none` (default), `year`, `quarter` or `month`: also check the network of every period, as an analysis with that timeline computes on each. |
| `--timeline-window MONTHS` | With a step: sliding windows of this many months, as in `structural_analysis`. |
| `--optimisers` | Optimisers the modularity check tests: `leiden_directed`, `leiden` (both by default), `louvain` (slow). |
| `--weight-classes` | Other numbers of weight classes for the modularity check to try. The number in use is always tested. |
| `--block-models` | Also check the number of fits of the stochastic block models (`SBM`, `SBM_ASSORTATIVE`). Slow, and it needs graph-tool; for a network analysed with one of them. On the page: *Also check the number of fits of the stochastic block models*, under *More options*. |
| `--seed` | Seed of every random draw (default 42). A calibration with the same seed on the same network gives the same result. |
| `--no-save` | Do not keep the result. |
| `--json PATH` | Also write the result to a file. |

**Which network.** The checks read the network *as an analysis builds it*, so every option that shapes the graph has the name it has in `structural_analysis`: `--startdate`, `--enddate`, `--channel-types`, `--filter-labels`, `--edge-weight-strategy`, `--mentions`, `--self-references`, `--near-copy-edges` (with `--near-copy-threshold`, `--near-copy-min-tokens`, `--near-copy-shingle-size`), `--image-copy-edges` (with `--image-copy-distance`), `--draw-dead-leaves`, `--include-lost`, `--include-private`, `--environment-depth`, `--community-backbone-alpha`, `--robustness-alpha`, `--backbone-single-ties`, `--robustness-null-model`, `--robustness-null`, `--robustness-sample`. An option left out takes the Operations panel's default, or the export's with `--like-export`.

On the page, *Network built as in* offers three choices:

| Choice | The network |
| :----- | :---------- |
| **The Structural Analysis form, as set …** | The form's settings when *Calibrate these settings* was last pressed there, in this browser. Listed once that has been done. |
| **The export …** | The options that export was made with. |
| **The Operations panel's defaults** | What an analysis run from an untouched form would read. |

Each is today's data with those options: the checks never read an export's files. The page starts on the form's settings when it was opened from the form, on the export it was opened for from the Analysis page, and otherwise on the most recent export. Choosing the form's settings or an export sets the Timeline and Window to its own; both can then be changed.

**With a timeline.** An analysis with a timeline computes on the network of every period as well as on the whole range, and a year of 90 channels is another network than seven years of 400. `--timeline-step` and `--timeline-window` are the two options of Structural Analysis, with the same periods: the checks run on the whole range, then on each period's network. A period is checked from 20 channels with a tie and 50 ties up; a smaller one is listed as too small, since the checks have too little to read there and the analysis' own tests too little power. The result opens with a table, **Network by network**, of what each parameter needs on each of them, and the page shows the tables of the network chosen under *Network shown below*. A parameter is **too low** when it is too low on any network, and the value suggested is the largest any of them suggests. It reads **No value settles it** when that is the verdict on any network and it is too low on none. It **holds** when it holds on at least one network and neither of the two on any: a network on which the check could not tell, often a small period, does not take the verdict away, and the row names it. That is a number only when every such network names one: where one of them found no value that is enough, the suggestion is worded (*more than 100*, *at least 200*) and no value is taken from it.

**How long.** On a real corpus of 388 channels and 7,700 ties, on 12 worker processes: about 10 minutes at quick effort and half an hour at standard. A timeline adds its periods: on that corpus five yearly networks were large enough to check, and together they took about as long again as the whole range. The robustness null, the modularity test and the label flows take most of it. On one processor a standard calibration of that network takes several hours: choose the checks you need, or the quick effort first.

**How many worker processes.** Each worker holds its own copy of the graphs, so memory, not the number of processors, is what limits them. The **Resources** handle under the log shows what the run takes at the moment, and unfolds into graphs that show both as the run goes: the *Processor* line should sit near the number of workers, and the *Memory* line well below the machine's total. If the whole machine's memory line climbs to the top, stop the run and start it again with fewer workers. When the system itself stops a worker for want of memory, the run ends as failed and says that a worker process ended before its work was done. The log's last line says what the run took, for the next time.

### The efforts

What each effort computes. The last two rows are why a verdict on the label flows below the thorough effort is about the numbers of that effort.

| | Quick | Standard | Thorough |
| :-- | --: | --: | --: |
| Chains of swaps followed, for each graph and kind of rewiring | 60 | 200 | 600 |
| Fits drawn, as a multiple of the number in use | 4 | 4 | 8 |
| Graphs without structure of each kind (modularity test, baselines) | 8 | 20 | 50 |
| Random graphs each of them is tested against | 20 | 30 | 50 |
| Graphs without structure of each kind (robustness null) | 4 | 10 | 22 |
| Graphs of each case (label flows) | 8 | 20 | 40 |
| Reference graphs of the label flows | 40 | 50 | the analysis' own, 200 |
| Permutations of the label flows | 1,000 | 2,000 | the analysis' own, 10,000 |

The robustness null is tested against as many random networks as `--robustness-null` asks, at every effort. The posts' counts are all read at every effort.

---

## The checks

### Random graphs settle

A rewired network is random only if the swaps went on long enough. Chains of swaps are followed from the data to four times the number of attempts in use. The statistics of the networks they pass through at a quarter, a half, once and twice that number are set against those at four times: reciprocity, clustering, transitivity, the component sizes, the four degree correlations and, where the modularity test reads them, the best modularity.

A statistic has **settled** when it lies within 0.1 of its standard deviations of its value at four times the attempts, or within what the number of chains can tell apart, whichever is wider. The table gives, for each number of attempts, the statistic that lies furthest and the smallest deviation the chains could have told from none. Every statistic is read at every budget, so a deviation counts only beyond the standard errors that keep the chance of one false alarm at 1% for each graph and kind of rewiring (a parameter read on three graphs is therefore held to about 3%). At the efforts on offer those standard errors are wider than 0.1 standard deviations, so *settled* means that no deviation of the size given in the *Told apart from* column was found.

Each graph the random networks are drawn from is checked on its own: the whole network, the robustness backbone, and the community backbone when one is set. A sparse backbone and the full network do not settle alike.

The random graphs of the label flows are not followed here. They are drawn on the citations between labelled channels, and for the second reading with every tie held to its status, inside a label or between two, where the swaps move less and rotations of three ties are added. How those settle on a real corpus is told [where they are described](whole-network-statistics.md#citation-flows-between-labels); on your network the [label flows](#label-flows) check reads what they give, not whether they have settled.

### Partitions are reproducible

Leiden, Louvain and the block models report the best of many seeded fits. More fits than an analysis runs are drawn here (four times as many, eight at thorough effort). Then, many times over, two separate sets of N fits are taken from them and the partitions the two would report are compared by Adjusted Rand Index, over all the channels with a tie and over those the fits [settle](community-detection.md#where-the-partition-is-settled).

The number in use **holds** when two sets agree at 0.95 or more where the fits settle. It is **too low** when a larger number tested does. And **no value settles it** when the largest number of fits tested (twice the number in use, four times at the thorough effort) gains nothing over it: the network then has several partitions of nearly the same quality (Good, de Montjoye & Clauset 2010), which no number of fits tells apart, and a statement about a community should rest on the settled channels.

**The block models** are read on request only (`--block-models`; *More options* on the page): a fit of theirs takes seconds where a Leiden fit takes milliseconds, and an analysis without them has nothing to learn from it. The check then draws the same pools for the `SBM` in its default mode and for `SBM_ASSORTATIVE`, and both answer for one value, the number of fits of every block model. A block-model fit stops at the first partition it cannot improve, and on a few hundred channels few fits stop near the shortest description there is: on a yearly network of a real corpus (77 channels with a tie) two sets of 30 fits of the nested SBM agreed at 0.78 where the fits settle and a set held the best fit known 76% of the time, against 0.975 and 98% for sets of 60, so the check read *too low* and suggested 60; in the largest yearly network (285 channels) 60 fell just short as well (0.92, then 0.946 where 0.95 is asked), and two others held at 30 (0.98 on 109 channels, 1.00 on 167). On the whole range of that corpus the value held, at 0.96 where the fits settle and 0.76 over all the channels: the fits differ there on the channels they do not settle. The assortative SBM held at 30 on all of them, at 1.00 (the fits were drawn apart from the check, 120 for each model and network, and read as the check reads them). Without graph-tool the value is listed as not checked. With `refine=MCMC` the reported partition is sampled from the best fit, which depends on the fits in the same way.

`LEIDEN_TEMPORAL`, `LEIDEN_CPM` and the Leiden step of `CONSENSUS` are not checked here, though the last two run the same number of fits. Their fit summary, in every export, gives the split-half agreement of the fits that run.

### Tests on graphs without structure

The modularity test, the whole-network baselines and the robustness null compare the network with random versions of it. Each is only as good as those random versions. The check builds **structure-free graphs**, with the network's own degrees and weights and no groups, and runs the analysis' own test on each. A calibrated test reads z near 0 on them and flags about one in twenty. A flag is a p below 0.05, and the baselines cannot always give one: their p is two-sided and cannot go below 2/(K + 1) with K random graphs, which is 0.095 with the 20 of the quick effort, 0.065 with the 30 of the standard one and 0.039 with the 50 of the thorough one. Below the thorough effort the baselines flag no graph by construction, and their verdict rests on the mean z alone. The modularity test, read on one side, can flag at every effort.

A structure-free graph is built in two steps.

1. **The wiring** is the data's, rewired with four times the swaps in use, so a budget that turns out too small does not leave the data's structure in it. It keeps every channel's degrees, and in two of the four kinds its mutual ties too.
2. **The weights** are each channel's own, dealt again over its new ties. Not by the rule the random networks themselves use, which would make the check circular. Every tie gets a score: a part for how cited its target is, a part for being returned, a part shared by the two ties of a mutual pair (set against each other where the network answers a heavy tie with a light one), and noise. A channel's heaviest weight goes to its highest score.

The three parts are fitted until the graphs show three **habits** as strongly as the data does:

| Habit | How it is read |
| :---- | :------------- |
| Heavier ties to the more cited channels | The correlation, over the ties, of a tie's rank among its channel's weights with its target's rank by in-degree among that channel's targets. |
| Heavier ties to the channels that cite back | The mean rank of a channel's mutual ties less that of its one-way ties. |
| A heavy tie answered by a heavy one | The correlation, over the mutual pairs, of a tie's rank among its channel's mutual ties with the rank of the tie that answers it. |

Each alone makes a graph without groups look modular, or the reverse, when the random networks lose it. The log gives the habits of the data and those the graphs show, and says so when a habit of the data is stronger than the graphs could be given.

| Kind | Wiring keeps | Weights |
| :--- | :----------- | :------ |
| Degrees kept, weights dealt at random | the degrees | no habit |
| Degrees kept, weights dealt as in the data | the degrees | the data's habits |
| Mutual ties kept too, weights dealt at random | the degrees and the mutual ties | no habit |
| Mutual ties kept too, weights dealt as in the data | the degrees and the mutual ties | the data's habits |

Where every tie weighs the same (`--edge-weight-strategy NONE`) there is no habit to carry, and only the two kinds without one are built.

**Modularity test.** The test of an analysis, with fewer random networks per graph, on every kind, with directed and undirected Leiden. The row *All kinds* is the test's reading. The **weight classes** are judged on the kind that carries the habit they keep: mutual ties kept, weights as in the data. `--weight-classes` tries other numbers on the same graphs.

**Whole-network baselines.** Each graph is set against the baseline that keeps what it was built with: the configuration baseline for the kinds that keep the degrees, the reciprocal one for those that also keep the mutual ties. One row per statistic and baseline, with the three centralisations that read the weights (PageRank, HITS hub, HITS authority). A statistic every random network agrees on, such as the largest component of a network in one piece, has no z and is left out.

**Robustness null.** The graphs are built from the backbone the robustness analysis runs on, and each is put through the ranked attacks (in-strength, out-strength, PageRank, betweenness, collective influence) against its own random networks, as many as `--robustness-null` and of the model `--robustness-null-model` names. One row per attack, the mean z of the R-index for each of the four damage metrics.

The null is judged on the graphs it can account for. The default *configuration* null redraws the mutual ties, so to it they are structure, and it is judged on the two kinds that keep the degrees only. The graphs that also keep the mutual ties are read in rows of their own, *with the mutual ties only*, and not judged: they say how far the network's mutual ties alone move each attack. On a real corpus whose backbone had a fifth of its ties mutual, such graphs read more fragile than their random versions under most attacks, by one standard deviation at the median and up to four, with nothing else in them. A z of that size in a robustness analysis is then no evidence of structure beyond the mutual ties. `--robustness-null-model reciprocal` keeps them, and is judged on all four kinds.

### Label flows

Two cases, each with the labels left where they are.

- **Ties by the degrees alone.** The whole network is rewired. No label explains anything: no flow should be flagged, in either [reading](whole-network-statistics.md#citation-flows-between-labels), and the ties inside labels should not be either.
- **Labels keep to themselves.** Every tie keeps its status, inside a label or between two, and the rest is redrawn, one label group at a time. Among the ties that leave a label, no flow should be flagged. The first reading flags flows in every such graph by construction, so it is not read here.

The figure is the share of graphs with at least one flow flagged (q < 0.05). The target is 5%. A reading is **calibrated** when at most one graph in ten is flagged and the graphs read rule out one in three; it **reads high** when significantly more than one in ten is. With twenty graphs that is up to two flagged, and five or more. The reference graphs hold when no reading is off and all the readings together stay within one in ten: one reading alone is flagged three times in twenty by chance too often to ask it for more.

Below the thorough effort the check uses fewer reference graphs and permutations than an analysis, to stay within minutes: the verdict is then about the number it used, which the row gives, not about the 200 of an analysis nor about a saved calibration's value. The row gives the reference graphs; the permutations matter as much, since they set the smallest p a flow can reach — 0.002 with the 1,000 of the quick effort, 0.001 with the 2,000 of the standard one, 0.0002 with the 10,000 of an analysis. After the correction over every tested flow, a q under 0.05 then needs several flows at that floor at once where the group has many: with about 220 tested flows, nine of them at the quick effort and five at the standard one, against one in an analysis. On a label group with many labels a *calibrated* at those efforts says less than it seems; run the thorough one. The table's intervals say how much the graphs it read can tell.

### Counts have settled

A post's views, shares and reactions stay as they were last read, and read too soon they are short ([Activity over time § Counts read too early](activity.md#counts-read-too-early)). This check asks the project's own posts whether those read at the age Pulpit takes for settled, 45 days, have nearly what posts have later. It reads the posts, not the network: no random graph is drawn, no effort changes it, and a timeline does not repeat it.

Only a channel's own posts are read, since a forward shows its source's views. What they have at each age is set against what they have at two to four times the value (90 to 180 days for 45), in two ways:

| Reading | What is compared | |
| :------ | :--------------- | :-- |
| **The same post read twice** | A post's first counts with its last ones, read at 90 days or later and at least 30 days after the first. | The better of the two: each post is compared with itself. It needs posts refreshed since Pulpit keeps [their first counts](workflow.md#what-changes-on-telegram). |
| **Posts of different ages** | A channel's posts read at one age with its other posts read late. | Any project can be read this way. A channel whose audience grows or shrinks moves the figure too. |

Each channel gives one figure for each age: the median post for views, the mean for shares and reactions, which are mostly zeros on a small channel. It counts at an age with five posts there, and, when different posts are compared, twenty read late. The **median channel** is judged, with the 95% interval of a median, which assumes nothing of how the channels are spread (Thompson 1936).

The value **holds** when the median channel's posts have 90% or more of their later views, shares and reactions, with less than 80% ruled out by the interval. It is **too low** when the interval rules 90% out for any of the three. The value suggested is the next age tested that holds, or *more than N* when none does. In between, the channels **cannot tell**. When posts read twice show that an earlier age would do as well, the row says so and suggests nothing: waiting longer is never wrong, only slower.

**Whose posts.** First those of the analysis' channels, between its dates, as its Activity page counts them; then those of every channel collected, in the target or not. A reading is judged when enough channels have posts at the value's age (30 for posts read twice, 100 for posts of different ages); the first one that has them is taken, and when none has, the one nearest to it. The choice looks at the number of channels, never at what they say. The table gives the reading judged at every age, and the others at the value in use.

On a real corpus, with the first counts taken from older copies of its database, 49 channels with posts read twice had 90% of their later views at 45 to 60 days (87–92%), 98% of the shares and 99% of the reactions, and 88% of the views at 30 to 45 days: 45 days held there, with little to spare.

**What backs it.** No published measure of how fast Telegram's counts settle was found (a search of January 2027). The 90% and 80%, the ages and the numbers of channels are conventions of Pulpit's, not values from the literature. Elsewhere things go faster: on Twitter half of a post's impressions came within 80 minutes (Pfeffer, Matter & Sargsyan 2023).

---

## Reading the result

For a parameter:

| Verdict | Meaning |
| :------ | :------ |
| **Holds** | The value is enough on this network. With a timeline: on every network where the check could tell, and the row names those where it could not. |
| **Too low** | It is not. The suggested value is the smallest one tested that is, or *more than N* when none tested was: check again with a larger value. For the weight classes it is the alternative tested that reads closest to zero, which may be smaller than the value in use; for the label flows no value is suggested. |
| **No value settles it** | For the fits only: more fits do not help. |
| **Cannot tell** | Too few graphs or chains at this effort. Run a higher one. For the posts' counts: too few channels with posts read at both ages, which only later crawls and refreshes add. |
| **Not checked** | The check was not run, or the network has nothing to check it on. |

For a test:

| Verdict | Meaning | What to do |
| :------ | :------ | :--------- |
| **Calibrated** | Its mean z on graphs without structure is within 0.5 of zero, and two standard errors rule out a mean beyond 1. | Read the test as it is. |
| **Reads high** | Its mean z lies above 0.5 by more than two standard errors, or it flags significantly more than one graph in ten. It sees structure that is not there. | Take its borderline results as not significant: a z of 2 or 3 is no evidence. A z of 30 still is. |
| **Reads low** | Its mean z lies below −0.5 by more than two standard errors. | The modularity test is read on one side: what it flags stands, and what it does not flag may still be there. The baselines and the robustness z are read on both: there a test that reads low also flags, on the low side, what is not there. Take a borderline result *below* random as no evidence. |
| **Cannot tell** | The graphs read do not decide. | Run a higher effort. |

The share of graphs flagged is read for the modularity test and the baselines — for the baselines at the thorough effort only, since with 20 or 30 random graphs they cannot flag ([above](#tests-on-graphs-without-structure)). The robustness rows are judged on their mean z alone.

No test is exact. The thresholds are those a real corpus' calibration found for the present random networks: mean z within half a standard deviation of zero where the habits are as strong as in the data (−0.4 to +0.4 over the modularity test and the baselines). A result that is off by less than the tolerance is within what the method can promise.

**Which exports a calibration covers.** A calibration speaks of the networks it read. The **Analysis** page sets every export against the finished calibrations, for the four results an export can read against random networks:

| Result in the export | Check that reads it |
| :------------------- | :------------------ |
| The modularity test (Leiden, Leiden Directed, Louvain, with the tables) | `modularity` |
| The whole-network baselines (`SIGNIFICANCE`, with the tables) | `baselines` |
| The label flows (`HOMOPHILY` with a partition label group, with the tables) | `flows` |
| The robustness z-scores | `robustness` |

An export that carries one of them shows a note under its name, *Not calibrated on this network*, as long as no finished calibration ran that result's check on the same networks; the note names the results concerned when you point at it. The networks are the same when the options that shape them are: dates, channel types, scope filter, edge weights, mentions, self-references, near-copies and image copies (with their parameters), dead leaves, lost and private channels, environment level, community backbone, timeline and window. An export made with a saved calibration shows no note, unless that calibration was saved for another timeline (*Made with a calibration for another timeline*). The link in the note opens this page with that export as the network.

Two limits. The note compares options, never data: a calibration made before a large crawl still counts for an export made after it, so calibrate again when the network has changed much. And it says that the checks were run, not that every value held: read the result.

---

## Saved calibrations

A saved calibration is a set of values for the eight parameters, kept under a name with a description. It is how a value the checks found too low gets used.

**Saving one.** On the Calibration page, under *Saved calibrations*, give it a name and a description, say which timeline it is for, and set the values. **Take the values of the result shown** fills them from the calibration run on the page: the suggested value where one was too low, the value checked elsewhere, and the run's timeline and window. Each value can be changed by hand, within its bounds (whole numbers from 1; up to 50 weight classes, 180 days, 10,000 for the others). A saved calibration can be edited and deleted; it remembers the run its values were taken from.

**Using it.** In **Operations → Structural Analysis**, the *Calibration* box under *Edge weights* lists the saved calibrations. The first choice, **Pulpit's own values**, is what every analysis uses until you choose another. From a terminal:

```sh
python manage.py structural_analysis --calibration "Spring corpus" --community-strategies LEIDEN_DIRECTED --html
```

The days for a post's counts to settle are read by the export's Activity page. The home page and the Operations panel, which belong to no analysis, keep Pulpit's 45.

The run reads the calibration's values in place of Pulpit's own, for the whole range and for every period of a timeline alike: a calibration is one set of values, with no separate ones for the periods. A name that is not saved stops the run. *Save as defaults* keeps the choice with the rest of the form.

**A calibration is for a timeline.** Its values were checked on the networks of one timeline: the whole range alone, or the whole range and every year, quarter, month or window. The whole range is always among them, so a calibration for a yearly timeline covers both the whole-range analysis and every year of the same run, and the page names those networks next to each timeline (*Year: the whole range and every year*). An analysis with another timeline computes on networks the calibration never saw. The form says so under the select as soon as the two differ, and asks before it runs or writes its command line: *The calibration "Yearly" was saved for timeline by year; this analysis runs with no timeline: its values were not checked on these networks. Run with it anyway?* Confirmed, the analysis goes on and its log carries the warning. From a terminal the same run stops unless it is told to go on:

```sh
python manage.py structural_analysis --calibration "Yearly" --confirm-calibration --html
```

The better answer is to check the values for the new timeline (*Values checked*, with that timeline) and save a calibration for it.

**What the export records.** `PARAMETERS.md` gains a *Calibration* topic among the run options, with the name, the description, the timeline the calibration was saved for (marked **Not this run's** when the run was told to go on with another) and the value of each of the eight parameters next to Pulpit's own. Among the *Fixed parameters*, each of them shows the value the run read, marked *Set by the run's calibration*. `summary.json` carries a `calibration` object with the name, the description, the values, the timeline it was saved for and `saved_for_this_timeline` (`null` for Pulpit's own). The export keeps this record whatever becomes of the saved calibration later.

**Checking it.** Choose a saved calibration under *Values checked* (`calibrate --calibration NAME`) and the checks run with its values: the swap budget read is the saved one, the fits compared are as many as it says. Do this after saving, to confirm that the new values hold. Checking it with another timeline than its own asks nothing: that is how its values are tried on new networks.

**Comparing exports.** Two exports made with different values are not comparable where a result rests on them: a z-score against random networks drawn with other swap budgets, a partition that is the best of another number of fits. Keep one calibration for the analyses of a study, and name it in your methods.

---

## When a value does not hold

If a parameter is too low on your network:

1. **Run the check again at a higher effort**, to rule out chance, with the timeline of your analyses. A verdict at quick effort is a first look.
2. **Save a calibration** with the suggested value, for that timeline, and say in its description what it was checked on.
3. **Check the saved calibration**, to confirm that its values hold.
4. **Choose it** in the Structural Analysis form for the analyses of this project.
5. **Say so in your methods**, with the name and the values: `PARAMETERS.md` lists them.
6. **Report it** to the project: a network on which a default fails is a reason to revisit the default.

If a test reads high and no parameter explains it, the random networks lose something your network does that the three habits do not cover. Read that test with the caution the table above gives, and report it.

---

## What it does not check

- **The smallest periods.** A period under 20 channels with a tie or 50 ties is not checked. The tests have little power on such a network, calibrated or not, and a result there says little either way.
- **Leiden temporal**, whose fits are costly, **Leiden CPM and the consensus step**, and the block models unless asked for (`--block-models`), in their weighted and flat forms never. Read their fit summaries.
- **The numbers of random networks** behind a z-score (`MODULARITY_NULL_SAMPLES`, `NETWORK_NULL_SAMPLES`, `LABEL_PERMUTATIONS`). They set how precisely a z or a p is known, not whether it is right, and their effect is stated with each result.
- **Structure the three habits do not describe.** The structure-free graphs carry the network's degrees, its mutual ties and the three habits of its weights. A habit of another kind, kept by neither the graphs nor the random networks, goes unseen.
- **The measures and the thresholds taken from the literature**, such as the role thresholds of Guimerà & Amaral or the near-copy similarity: those are conventions, discussed where they are used.

---

## References

- Maslov, S. & Sneppen, K. (2002) "Specificity and stability in topology of protein networks." *Science* 296(5569), 910–913. [doi:10.1126/science.1065103](https://doi.org/10.1126/science.1065103) — the degree-preserving swaps.
- Squartini, T. & Garlaschelli, D. (2011) "Analytical maximum-likelihood method to detect patterns in real networks." *New Journal of Physics* 13, 083001. [doi:10.1088/1367-2630/13/8/083001](https://doi.org/10.1088/1367-2630/13/8/083001) — the reciprocal configuration model.
- Guimerà, R., Sales-Pardo, M. & Amaral, L.A.N. (2004) "Modularity from fluctuations in random graphs and complex networks." *Physical Review E* 70, 025101. [doi:10.1103/PhysRevE.70.025101](https://doi.org/10.1103/PhysRevE.70.025101) — why a test of modularity needs random networks.
- Good, B.H., de Montjoye, Y.-A. & Clauset, A. (2010) "Performance of modularity maximization in practical contexts." *Physical Review E* 81, 046106. [doi:10.1103/PhysRevE.81.046106](https://doi.org/10.1103/PhysRevE.81.046106) — many partitions of nearly the best modularity that disagree with one another.
- Hennig, C. (2007) "Cluster-wise assessment of cluster stability." *Computational Statistics & Data Analysis* 52(1), 258–271. [doi:10.1016/j.csda.2006.11.025](https://doi.org/10.1016/j.csda.2006.11.025) — stability of a cluster across resampled data sets; here, across seeded fits.
- Pfeffer, J., Matter, D. & Sargsyan, A. (2023) "The half-life of a tweet." *Proceedings of the International AAAI Conference on Web and Social Media* 17, 1163–1167. [doi:10.1609/icwsm.v17i1.22228](https://doi.org/10.1609/icwsm.v17i1.22228) — how fast a post's impressions come, on another platform.
- Thompson, W.R. (1936) "On confidence ranges for the median and other expectation distributions for populations of unknown distribution form." *The Annals of Mathematical Statistics* 7(3), 122–128. [doi:10.1214/aoms/1177732502](https://doi.org/10.1214/aoms/1177732502) — the interval of a median read from the values' own order.
- Hubert, L. & Arabie, P. (1985) "Comparing partitions." *Journal of Classification* 2, 193–218. [doi:10.1007/BF01908075](https://doi.org/10.1007/BF01908075) — the Adjusted Rand Index.

*The figures this page quotes from simulations and from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
