# The environment

*What surrounds your channels, and what can it tell you about them?*

A project studies the channels you labelled in target. Those channels forward and mention many others that are not in target: news agencies, bigger allies, rivals, and members of the same milieu you have not found yet. Pulpit can collect them too. They are the **environment** of your target.

This page says what the environment is, how to collect it, how to bring it into an analysis, and what to do with it. Each use has a page of its own; this one is the way in.

---

## What it is

The environment is counted in **levels**, by citation hops from your in-target channels:

- **level 1** — the out-of-target channels your in-target channels forward from or mention (`t.me/` link or @handle);
- **level 2** — the channels *those* cite;
- and so on.

For each of them Pulpit stores what it stores for a channel of yours: its details, its profile picture, and its messages, limited to the dates your own channels are in target. Text only, unless you ask for the pictures and videos.

Three things it is not:

- **It is not in target.** An environment channel holds no in-target label. It is in no map and no table until an analysis asks for it, and what you do with your target stays as it was.
- **It is not everything around you.** It is found by following citations *outward*. A channel that cites yours without ever being cited by one of yours is not in it: Telegram offers no way to list who forwards a channel.
- **It is not a dead leaf.** A [dead leaf](network-measures.md#self-citations-and-dead-leaves) is the same channel before it is collected: Pulpit knows your channels cite it, and nothing of what it posts. Once collected, its own citations are read, and that is what every use below rests on.

## Step 1 — Collect it

Open **Operations → Crawl Channels**, expand *Options*, and in the **Environment** box:

1. switch on **Crawl the environment**;
2. leave **How deep** at `1`;
3. leave the five media boxes unticked, unless you need the pictures.

Then run the crawl as usual. After its normal passes Pulpit fetches the environment.

Expect it to take longer than the crawl of your own channels: on a real corpus of 395 in-target channels the first level held 2,175. A second level is usually larger still, so start with one.

```sh
python manage.py crawl_channels --get-new-messages --environment                    # one level, text only
python manage.py crawl_channels --environment --environment-depth 2                 # two levels
```

Once collected, an environment channel shows an *Environment · 1* badge on its page, and **Manage → Channels** has an *Environment* filter that lists them. Their messages are kept when you purge the out-of-target ones. [Workflow](workflow.md#step-3--collect-messages) has every option of the box.

## Step 2 — Bring it into an analysis

Collecting changes nothing in your results. An analysis uses the environment only when you say so: in **Operations → Structural Analysis**, under *Outputs*, set **Environment level** to `1` (or `--environment-depth 1`). `0`, the default, means in-target channels only.

```sh
python manage.py structural_analysis --graph-2d --html --xlsx --environment-depth 1
```

With a level, the environment channels **take part in the network**: their ties, the measures, the communities, the coordination and dominance analyses, the outbound links and the interesting messages all count them. On the map, *Community coloring* gains an **Environment depth** entry that tells them from your channels at a glance.

Some things stay your target's own: the label groups (an environment channel has no label), the [Activity](activity.md) and [Audience](audience.md) pages, and the weekly series of [Event impact](event-impact.md).

**Keep two analyses.** One without the environment, which describes your target and is the one you report. One with it, made with the same options, which is your check and your source of leads. The uses below say why: with the environment in, the statistics of the whole network describe a network several times larger, most of it not yours.

## What to do with it

### Find the channels that belong in your target

An analysis with an environment level writes a **Boundary** page. It ranks the environment channels by how far their own citations go back to your target, so that the members you have not found come before the large sources everybody cites. It also measures, on your own network, how well that ranking finds channels you already have: on a real corpus it found six in ten of the in-target channels hidden among the environment, where the number of your channels citing a candidate found three in ten.

Read the list from the top, open the channels, and label in target those that belong. Then crawl again: the new members bring an environment of their own. → [Boundary](boundary.md)

### Check how much your results depend on where you drew the line

Every score is computed inside the boundary you chose. Make the analysis twice, without and with the environment, and compare the two exports:

```sh
python compare_exports.py exports/WITHOUT exports/WITH
```

For each measure you get how far the order of your channels held, and for each grouping how far it stayed the same. On a real corpus PageRank, the degree centralities, Burt's constraint and reciprocity held (0.92 to 0.97), while the HITS scores and the communities did not. What holds you can report as it stands; what moves is a statement about your boundary, and should be reported as one. → [Network measures § Every score is boundary-relative](network-measures.md#every-score-is-boundary-relative)

### Tell a change of your network from a change of the whole platform

An event you recorded without labels is tested on your network's own weekly series, so anything else that happened that week reads as its effect. With an environment level, the event is tested a second time against the environment's series. A change both share is not counted: an outage, a new rule of Telegram, a news cycle everybody followed. Both results are shown, to be read together. → [Event impact § With an environment level](event-impact.md#with-an-environment-level-the-control-series)

### Read each channel's surroundings in full

Some scores describe a channel by its contacts, and the contacts outside your target were half blind:

- **[Burt's constraint](network-measures.md#burts-constraint) and [local clustering](network-measures.md#local-clustering)** ask whether a channel's contacts are tied to each other. The ties among the out-of-target channels it cites were unknown; with the environment they are read.
- **Who posted it first.** With text or image copies on (`--near-copy-edges`, `--image-copy-edges`), the earliest publication is looked for among the environment channels too, so a channel that copies an outside source is no longer taken for the origin.
- **[Coordination](coordination-analysis.md)** counts the forwards of the environment channels, so a pair moving in step shows even when one of the two is outside your target.

For these, read the rows of your own channels in the analysis made with the environment (*Environment depth* 0 in the channel table).

### Browse it

The environment channels and their messages are in the web interface like any other: open one from **Manage → Channels** (*Environment* filter) to see what your channels are citing when they cite it.

## What it cannot tell you

- **Who cites you from outside.** Only the channels your target cites are collected. The citations your channels receive from the rest of Telegram stay unknown, and their prestige scores stay a floor.
- **What the wider network looks like.** The environment is not a sample of Telegram: every channel in it was chosen because one of yours cites it, which favours the large and the much-cited. Do not report the density, the reciprocity or the communities of an analysis made with the environment as those of a milieu.
- **A clean comparison for an event.** The environment is tied to your target by construction. An event that hits your channels can reach it, and the test against the environment then shows less than the whole effect.
- **Who belongs.** A channel that sends all its citations to your target may be a member, a fan, or an opponent keeping watch. The Boundary page orders the candidates; you decide.

## A routine that works

1. Crawl with the environment on, one level.
2. Make the analysis you would make anyway, without the environment. These are your results.
3. Make it again with **Environment level** 1 and the same options.
4. Open its **Boundary** page, read the first candidates, label the members in target.
5. Crawl again, and repeat from 2 until the top of the list holds no channel that belongs.
6. Run `compare_exports.py` on the last pair, and say in your report which scores held when the environment was brought in.

## Housekeeping

- **Storage.** The environment is several times your target in channels and in messages. Leave its media boxes unticked unless you study its pictures.
- **A member you label** in target becomes a monitored channel from then on: its *Environment* badge is no longer shown, and its messages are collected under the rules of your own channels.
- **The *Inspect* box** on a channel is another thing: it has one channel you chose collected in full, to look at it. The environment is collected by itself, by citation, and only inside your target's dates.
- **Deeper levels** reach the channels your environment cites. Each level multiplies the channels to collect; the Boundary page and its check follow the level of the analysis.

*The figures this page quotes from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
