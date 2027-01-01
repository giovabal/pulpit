# Activity over time

How much the channels post, and how much their posts are seen and reacted to, month by month: the charts and totals of the web app's [home page](web-interface.md#home-page--), carried by every export.

## Where it lives

- **Web app** — the home page (`/`): summary cards and thirteen monthly charts, for every in-target channel or for the channels of one label (*Scope*), and optionally one line per label of a group (*Split by*).
- **Exports** — `activity.html`, with `activity.xlsx`, `activity_monthly.csv`, `activity_reactions.csv` and `activity_totals.csv` beside it. Written by every `structural_analysis` run unless `--no-activity` (panel: **Outputs → Activity over time**). See [Export formats](export-formats.md#activityhtml--activityxlsx--activity_csv--activity-over-time).

The two share one definition of every figure. They differ only in what they count: the home page takes every in-target channel and all its in-target history, an export takes its own channels and dates (see [What an export counts](#what-an-export-counts)).

## The figures

Every figure counts messages that still exist on Telegram, inside the periods in which their channel is in target. Months follow the installation's time zone.

| Chart | What it shows |
| :-- | :-- |
| **Messages** | Messages posted in the month. |
| **Active channels** | Channels that posted at least one message in the month. |
| **Channels joining and going silent** | The two flows behind the active channels: channels posting for the **first time** in the month, and channels posting for the **last time**. A channel has gone silent when nothing follows for three months, so the last three months of the chart cannot tell yet and are left empty. A channel that leaves the study (its in-target period ends) goes silent too. |
| **Messages per active channel** | The median channel's messages in the month, among the channels that posted. With *Messages* and *Active channels* it tells whether more messages come from more channels or from each one posting more. |
| **Forwards** | Messages forwarded from a stored channel. |
| **What the posts are** | Each month's posts by where they come from, as parts of 100%: the channels' **own posts** (no forward header), **forwards from the network** (another channel of the scope, or the channel itself), **forwards from outside** (a stored channel that is not in the scope), and **forwards from a source not stored** (a private channel, a hidden account, a channel never crawled). Whether the network writes or relays, and whether it relays itself or others. |
| **Views** | Sum of the messages' view counts, as last read from Telegram. |
| **Views per post: mean and median** | Two readings of the same thing. The **mean of all posts** takes the month's posts together, so channels posting a lot weigh more. The **median of active channels** counts each channel once, through its own mean. When the two part, a few large or busy channels carry the mean. |
| **Views per post: own posts and forwards** | The median channel's views per post, its own posts apart from the posts it forwards. Forwards usually get far fewer. |
| **Concentration of views** | The part of the month's views held by the most viewed tenth of the channels (a tenth rounded to whole channels: one of 14, two of 15 to 25): whether attention is carried by a few channels or spread. Given only for the months with at least ten channels with views; with fewer, one channel is already a tenth of them or more. |
| **Reactions** | Reactions to the month's messages. For the whole network the chart stacks the eight most used emoji; split by label, it counts every reaction. |
| **Reactions per 1,000 views** | How often a view turns into a reaction, on own posts only (forwards left out). **All own posts** takes them together; the **median of active channels** counts each channel once. An album is one post: Telegram puts its reactions on one message and views on all of them. Empty before January 2022, when Telegram had no reactions. |
| **Shares per 1,000 views** | How often a view turns into a share, on own posts only. A share is Telegram's own count of how many times a post was forwarded: to channels, groups and private chats alike, monitored or not. It is the one figure here that reaches beyond the monitored channels, where *Forwards* counts only what they forward themselves. **All own posts** together, and the **median of active channels**; an album is one post. |

**Views, shares and reactions keep growing** after a post is published, and each is stored as it was last read. The months where too many posts were read early are shaded as *provisional* on the charts of those counts: see [Counts read too early](#counts-read-too-early).

**With a date window**, a channel that posted before the window is not new in it, and one that posts after it has not gone silent: both are read from the channel's whole in-target history.

## Counts read too early

A crawl reads a post's views, shares and reactions once, as it stores it. They stay as they were read until the post is refreshed (**Refresh message stats**), however old the post gets: a post stored at six days and never refreshed still shows, two years later, the views of its first six days. A month crawled as it went by therefore looks less viewed than a month crawled long after, and the difference says nothing about the channels.

How much is missing depends on the age of the post when it was read. On a real corpus, what the median channel's own posts had at each age, of what its posts had at 90 to 180 days (590 to 710 channels):

| Read after | Views | Shares | Reactions |
| :-- | --: | --: | --: |
| 0–3 days | 39% | 60% | 69% |
| 3–7 days | 60% | 75% | 85% |
| 14–21 days | 83% | 82% | 94% |
| 30–45 days | 93% | 90% | 99% |
| 45–60 days | 95% | 91% | 99% |

Posts of that corpus read twice, which compares each post with itself, settle a little later for views and sooner for shares: 88% of the later views at 30–45 days and 90% at 45–60, with 94% and 98% of the shares and 98% and 99% of the reactions (44 and 49 channels). Reactions settle first, in two or three weeks; views take about six, and go on creeping up for months.

Another corpus may settle sooner or later. [Calibration](calibration.md#counts-have-settled) measures it on your own posts, in seconds (`python manage.py calibrate --checks counts`), and a saved calibration sets another number of days for an export.

Pulpit takes **45 days** as the age at which a count has settled, and shows what falls short of it:

- a month with **more than a tenth** of its posts read too early is **provisional**: shaded on the charts of views, shares and reactions, and named under them. Its views read low; its reactions per 1,000 views read high, since reactions come faster. The tenth is a convention. Nothing is corrected or left out;
- the Operations page names those months beside **Refresh message stats**, with the dates to refresh and the day from which the youngest posts are old enough;
- an export's `activity_monthly.csv` gives the part of each month's posts read before that age, as `counts_read_early_share`.

A refresh settles a month only once its posts are 45 days old: run sooner, it reads them too early again. It also marks as lost the posts deleted since, which takes their citations out of the network, so export the network first if it has to stay as it is. The posts of a channel that no longer answers keep the counts they have, and their month may stay provisional.

None of this touches the map, the measures or the communities: they read no view, share or reaction count. The engagement scores of the [interesting messages](workflow.md#interesting-messages) do, and a post read too early scores low in them.

## Split by label

*Split by* redraws every chart with one line per label of a partition label group:

- the **five labels with the most active channels** over the whole span, each with its own line;
- the **remaining labels together**, as *Other (n)*;
- the channels holding **no label** of the group.

A label is read **at the date of each post**, so a channel that changed label counts under each in turn. A container group (continents above nations) is read through the labels held below it.

Totals add up over the lines: the messages, views, forwards and reactions of the labels sum to the whole network's. A mean or a median does not add up, and each is computed for the label itself.

A chart with several readings draws **one chart per reading** when split: the mean of all posts and the median of active channels, all own posts and the median channel, new channels and channels gone silent, or each of the four kinds of post. A label's **median is drawn only for the months in which at least five of its channels have one**: the median of two channels says little. Its mean has no such minimum, since it is a total over a total. The concentration of views needs ten channels with views, for a label as for the whole network.

## What an export counts

An export computes the figures on its own scope, as the [Audience](audience.md) sections are:

- the graph's **observed in-target channels** — so `--channel-types`, `--filter-labels` and the lost / private switches apply; dead leaves and environment channels are left out;
- their messages **inside their in-target periods** and inside `--startdate` / `--enddate`.

So an export's figures equal the home page's only when it covers the same channels and days. The totals differ in one more way: the home page's cards count every stored message of the in-target channels, while an export's totals count the same messages as its monthly series, so the two tables of an export agree with each other.

The page draws a group as the home page does, five labels and the rest, and keeps the chosen split in its address (`activity.html?split=labelgroup5`), so a split view can be linked. **The files give every label its own row**, and list every emoji, so nothing is folded away. The whole range only: the series are already month by month, so a timeline adds no per-period copy.

## Totals

The export's totals table, and the home page's cards, by label:

- **Channels** and **Subscribers** — a channel counts under the label it holds today, or failing one under the last it held (the first to come, for a channel whose periods all lie ahead). Subscribers are a sum of the channels' counts: a person following two channels counts twice.
- **Messages**, **Media** (pictures, videos, audio, stickers, other), **Views** — a message counts under the label of its day.
- **Replies** and **Commenters** — the comments stored under those messages, all of them, and the distinct accounts writing them, without bots and bulk posters: the replies of the accounts left out of the second are still in the first, so one divided by the other is not the Audience page's replies per commenter. An account commenting under several labels counts in each, so this column does not add up.
- **Forwards** and **Mentions** — *inside* names another channel of the scope, *self* the channel itself, *outside* a stored channel that is not in the scope.

*The figures this page quotes from a real corpus can be measured again: each has a script, listed in [validation/README.md](../validation/README.md) with the section it backs.*

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
