# Activity over time

How much the channels post, and how much their posts are seen and reacted to, month by month: the charts and totals of the web app's [home page](web-interface.md#home-page--), carried by every export.

## Where it lives

- **Web app** — the home page (`/`): summary cards and eight monthly charts, for every in-target channel or for the channels of one label (*Scope*), and optionally one line per label of a group (*Split by*).
- **Exports** — `activity.html`, with `activity.xlsx`, `activity_monthly.csv`, `activity_reactions.csv` and `activity_totals.csv` beside it. Written by every `structural_analysis` run unless `--no-activity` (panel: **Outputs → Activity over time**). See [Export formats](export-formats.md#activityhtml--activityxlsx--activity_csv--activity-over-time).

The two share one definition of every figure. They differ only in what they count: the home page takes every in-target channel and all its in-target history, an export takes its own channels and dates (see [What an export counts](#what-an-export-counts)).

## The figures

Every figure counts messages that still exist on Telegram, inside the periods in which their channel is in target. Months follow the installation's time zone.

| Chart | What it shows |
| :-- | :-- |
| **Messages** | Messages posted in the month. |
| **Active channels** | Channels that posted at least one message in the month. |
| **Forwards** | Messages forwarded from a stored channel. |
| **Views** | Sum of the messages' view counts, as last read from Telegram. |
| **Views per post: mean and median** | Two readings of the same thing. The **mean of all posts** takes the month's posts together, so channels posting a lot weigh more. The **median of active channels** counts each channel once, through its own mean. When the two part, a few large or busy channels carry the mean. |
| **Views per post: own posts and forwards** | The median channel's views per post, its own posts apart from the posts it forwards. Forwards usually get far fewer. |
| **Reactions** | Reactions to the month's messages. For the whole network the chart stacks the eight most used emoji; split by label, it counts every reaction. |
| **Reactions per 1,000 views** | How often a view turns into a reaction, on own posts only (forwards left out). **All own posts** takes them together; the **median of active channels** counts each channel once. An album is one post: Telegram puts its reactions on one message and views on all of them. Empty before January 2022, when Telegram had no reactions. |

**Read the latest months with care.** Posts keep gaining views for months, so the latest months of the views charts read low. Reactions come faster than views, so the latest months of the reaction rate read high.

## Split by label

*Split by* redraws every chart with one line per label of a partition label group:

- the **five labels with the most active channels** over the whole span, each with its own line;
- the **remaining labels together**, as *Other (n)*;
- the channels holding **no label** of the group.

A label is read **at the date of each post**, so a channel that changed label counts under each in turn. A container group (continents above nations) is read through the labels held below it.

Totals add up over the lines: the messages, views, forwards and reactions of the labels sum to the whole network's. A mean or a median does not add up, and each is computed for the label itself.

A chart with two readings draws **one chart per reading** when split: the mean of all posts and the median of active channels, or all own posts and the median channel. A label's **median is drawn only for the months in which at least five of its channels have one**: the median of two channels says little. Its mean has no such minimum, since it is a total over a total.

## What an export counts

An export computes the figures on its own scope, as the [Audience](audience.md) sections are:

- the graph's **observed in-target channels** — so `--channel-types`, `--filter-labels` and the lost / private switches apply; dead leaves and environment channels are left out;
- their messages **inside their in-target periods** and inside `--startdate` / `--enddate`.

So an export's figures equal the home page's only when it covers the same channels and days. The totals differ in one more way: the home page's cards count every stored message of the in-target channels, while an export's totals count the same messages as its monthly series, so the two tables of an export agree with each other.

The page draws a group as the home page does, five labels and the rest, and keeps the chosen split in its address (`activity.html?split=labelgroup5`), so a split view can be linked. **The files give every label its own row**, and list every emoji, so nothing is folded away. The whole range only: the series are already month by month, so a timeline adds no per-period copy.

## Totals

The export's totals table, and the home page's cards, by label:

- **Channels** and **Subscribers** — a channel counts under the label it holds today. Subscribers are a sum of the channels' counts: a person following two channels counts twice.
- **Messages**, **Media** (pictures, videos, audio, stickers, other), **Views** — a message counts under the label of its day.
- **Replies** and **Commenters** — the comments stored under those messages, and the distinct accounts writing them, without bots and bulk posters. An account commenting under several labels counts in each, so this column does not add up.
- **Forwards** and **Mentions** — *inside* names another channel of the scope, *self* the channel itself, *outside* a stored channel that is not in the scope.

---

← [Outbound links](outbound-links.md) · [Audience](audience.md) →
