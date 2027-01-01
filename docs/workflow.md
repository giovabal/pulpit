# Workflow

The four steps of a Pulpit research project, each with all its options: finding channels, organizing them, collecting their messages, generating the map.

> **New to Pulpit?** Start with [Your first map](first-map.md): the same four steps on a small project, with the options left as they are and a picture of each screen. Come back here when you want to know what an option does.

**The four steps:**

```
1. Find channels  →  2. Organize  →  3. Collect messages  →  4. Generate the map
```

Everything is done through the browser interface at [http://localhost:8000](http://localhost:8000). You do not need to use the terminal for normal research work.

Steps 1, 3 and 4 are run from the cards of the **Operations** page: *Search Channels*, *Crawl Channels* and *Structural Analysis*. Step 2 is done in **Manage**. The fourth card, *Compare Analysis*, is for [comparing two maps](#compare-two-networks).

Between the analyses you explore with and the one you report there is one more thing to do, which checks Pulpit's statistical settings on your own network: [Before you rely on the numbers](#before-you-rely-on-the-numbers).

**On this page**

- [Step 1 — Find channels](#step-1--find-channels)
- [Step 2 — Organize your channels](#step-2--organize-your-channels)
- [Step 3 — Collect messages](#step-3--collect-messages), with [what each crawl option does](#what-the-options-do-expand-options-to-see-them)
- [Step 4 — Generate the map](#step-4--generate-the-map)
- [Before you rely on the numbers](#before-you-rely-on-the-numbers)
- [What else you can do](#what-else-you-can-do): timeline, comparison, events, robustness and the other analyses
- [Viewing your results](#viewing-your-results)
- [Advanced: running from the command line](#advanced-running-from-the-command-line)

---

## Before you start

Make sure Pulpit is running:

```sh
python manage.py runserver
```

Then open [http://localhost:8000](http://localhost:8000) in your browser.

---

## Step 1 — Find channels

### Add keywords

Go to **Manage** (top right), then choose **Search Terms**.

Type a keyword in the box and press Enter, or click **Add** — for example, a political party name, a topic, or a country name. Add as many terms as you need to cover the scope of your research. You can add more at any time.

> **Tip:** use terms in the same language as the channels you are looking for. Telegram's search is language-sensitive.

Once your terms are saved, click **Operations** in the navigation bar. This is the control panel where you launch the data collection and the analysis.

### Search for channels

In the Operations panel, find the **Search Channels** card and click **Run**.

Pulpit searches Telegram for channels matching your keywords and saves the results. You will see a live log of what is happening. When it finishes, the status badge changes from *running* to *done*.

The first time Pulpit connects to Telegram, Telegram sends a verification code to your Telegram app. Type it in the terminal window where Pulpit is running, and press Enter.

> **Nothing found?** Try broader or different keywords. Telegram's search only matches channel names and descriptions, not message content.

### Adding specific channels directly

If you already know which channels you want, you don't have to rely on keyword search. Open **Options** on the Search Channels card and fill the **Add channels** box — one channel per line, in any of these forms:

- a `t.me` link (`https://t.me/channelname`, message links and `t.me/c/…` links work too)
- an `@username`
- a bare username
- a numeric Telegram ID

Each line is resolved on Telegram and the channel is added to the database. Channels that cannot be resolved (deleted, private, mistyped, or — for numeric IDs — never seen by your Telegram account before) are reported as **warnings** in the log; the rest of the run continues. To *only* add channels, set **Max search terms** to `0` and leave the search-term boxes empty.

### Channels found in comments

A channel sometimes comments under another channel's posts under its own name. Whenever the crawler fetches comments, each such channel it meets is added to the database. For comments stored before, run once:

```sh
python manage.py store_commenting_channels --dry-run   # list them; no Telegram call, nothing written
python manage.py store_commenting_channels             # add them, each live, private or lost as Telegram says
```

A channel deleted since is still added, under the name it commented with, as *private*: Telegram gives the same answer for a deleted channel and for one closed to your account. That way the Audience page can link it and you can label it. The new channels are not crawled unless you label them in target, and a comment is not a citation, so they appear on a map only when in-target messages cite them.

### Mentions by @handle

A post mentions another channel through a `t.me/` link or a plain `@handle`, and both count as a citation. Three things about handles differ from links:

- **A channel's own handle, or that of the channel a post forwards, is not a mention.** It signs the post. Counting it would make every signed original post a citing one.
- **People are left out.** Most handles that name a person are contact addresses, so nothing about them is stored. Bots are kept, as with links.
- **Other platforms' handles are ignored** where they can be told apart: inside a link (`youtube.com/@name`), with a dot (`@some.brand`), or with a server (`@user@server`). An Instagram or X handle written alone looks like a Telegram one, and Telegram itself links it.

A mention, by link or by handle, goes to the channel holding the name when Pulpit looks it up, even one created after the post. A group that starts over under its old handle keeps its citations, but so does an unrelated channel that took a freed handle: compare a channel's creation date with the posts citing it when that matters. An analysis limited to dates in which a channel posted nothing leaves it out, like any in-target channel silent in those dates: the years of a timeline before a channel was created hold neither the channel nor the citations its handle received then.

Posts stored before Pulpit read handles are filled in from their text. Run this once, when no crawl is running:

```sh
python manage.py backfill_mentions --dry-run    # count; nothing written
python manage.py backfill_mentions              # record the handles of stored channels, queue the rest; no Telegram call
python manage.py backfill_mentions --resolve    # also look up unknown handles, the most used first (--limit N)
```

It covers in-target channels' posts within their in-target periods. Looking up handles hits Telegram's rate limits sooner than anything else: the command stops at a long flood wait, and the next run carries on from there. Refresh the degrees afterwards (`crawl_channels --in-degrees --out-degrees`), since they count mentions. Exports made before the backfill hold fewer mentions, so don't compare them with later ones.

---

## Step 2 — Organize your channels

Your job here is to decide which channels matter for your research and label them. A channel enters the analysis only while it carries an **in-target** label.

### Labels and label groups

A **label** is a category you define — *Far right*, *Pro-government*, *State media*, *France*, or any grouping that fits your project. Labels live in **groups**; think of each group as one labelling *axis*:

- A **partition** group holds at most one label per channel at any moment — use it for mutually-exclusive axes like *Organization* or *Region*. A channel's periods within the group can't overlap.
- A **non-partition** group lets a channel carry several of its labels at once — use it for free-form tags like *Topic*.

Exactly one group is the **primary** group. It supplies the node colour on the map, the "Label" column in the exports, the actor identity in vacancy analysis, and the default community / role basis — the job the old single "Organization" used to do. On a fresh install the primary group is called *Organization*, but you can rename it or make a different axis primary.

Each label is marked **in target** or not. **Only channels that hold at least one in-target label are crawled and included in the map.** Everything else stays out of scope — though it can still show up as a *dead leaf* when an in-target channel forwards from it or mentions it.

### Create your labels

1. Go to **Manage → Labels**.
2. Click **Add group**, give it a name and colour, and tick **Partition** (and **Primary** for your main axis).
3. Add labels to the group; give each a colour and tick **In target** for the ones whose channels you want to analyse.

### Apply labels to channels

1. Go to **Manage → Channels** and open a channel (click its name or ID).
2. Add one or more labels. Each label membership can carry an optional **start** and **end** date, so a channel's grouping can change over the study period — e.g. a channel that switched hands mid-year. Leave both dates blank for an "always" membership.
3. Click **Save**.

Channels with no in-target label are left out of the analysis.

> **Tip — bulk assign.** In the Channels list, tick the checkboxes next to several channels, then choose a label next to **Assign label** in the bar that appears above the list and press **Apply**, to give them all the same label at once.

> **Why dated memberships?** Because label memberships are time-bounded, every forward is counted against whichever label the channel held *on the date of that message*. A channel that changed allegiance is split correctly across the timeline instead of being forced into a single present-day box.

**Inspect flag (optional, for discovery):** each channel has an **Inspect** checkbox that asks the crawler to fetch the channel's messages even when the channel has no in-target label. Inspected channels are *not* added to the analysis set — they remain out-of-target for measures, communities, and graph building — but their crawled messages are kept so you can discover new in-target candidates from the channels they forward and mention.

Set it from the **Inspect** column in the Channels list (inline checkbox) or from the channel edit page. Use this to try out a channel for a while before deciding whether to give it an in-target label.

---

## Step 3 — Collect messages

In the Operations panel, find the **Crawl Channels** card and click **Run**.

Pulpit downloads messages from every in-target channel, and traces every cross-channel link — when one channel forwards a message from another, or mentions another channel by name.

This step can take a while, especially on a first run. The log shows progress channel by channel. When it finishes, the status changes to *done*.

### What the options do (expand Options to see them)

The options panel is organized into four independent groups — each is its own pass over the channels in scope.

**1. Channels** — update channel metadata without touching messages.

| Option | When to use it |
| :----- | :------------- |
| **Get channels info** | On by default. Updates profile pictures, subscriber counts, about text, and other channel details, and records what changed since the last run (see [What changes on Telegram](#what-changes-on-telegram)). A linked chat seen for the first time — a channel's discussion group, or a group's broadcast channel — is added to the database and inherits the parent's current labels (same labels and periods), so it enters analysis scope right away; its timeline can then be edited like any other channel's. |
| **Mine about texts** | Scan channel descriptions for links to other Telegram channels and add any new ones to your database. |
| **Fetch recommended channels** | Ask Telegram for the channels it lists as similar to each monitored channel, add the new ones to the database and record each list as given (see [What changes on Telegram](#what-changes-on-telegram)). New channels are saved but not automatically crawled. |
| **Retry lost & private** | Re-attempt channels previously marked as inaccessible. If a channel is now reachable its flag is cleared. |

**2. Messages** — download and update message content.

| Option | When to use it |
| :----- | :------------- |
| **Get new messages** | On by default. Downloads messages published since the last crawl. Pulpit keeps, per channel, the dates it has already walked in full (`Channel.history_coverage`), and on each run also fetches — once — any required date not walked yet: required means inside the channel's in-target periods (every date for a *To inspect* channel, the environment window for an environment channel). So an in-target period added, started earlier, inserted between two others or extended, *To inspect* switched on, or a wider environment window all get their messages on the next run, walking back from the end of each missing stretch to its start; nothing needs to be flagged. An interrupted crawl keeps the dates it finished and resumes from there. |
| **Fetch replies** | Fetch reply threads from linked discussion groups for posts that have replies — the comments the [Audience](audience.md) page measures. With *Get new messages* it fetches those of every post never asked: the new ones, and the older ones inside the channel's in-target periods that an earlier run left out. A channel that enters the target with a long stored history therefore takes one request for each of its posts with replies, hours for a large channel: the run can be paused or aborted, and the next one goes on from there. A post Telegram refuses is asked once. Each reply's sender is recorded with Telegram's bot flag; combine with *Refresh message stats* to re-fetch the replies of stored posts and fill it in for replies fetched before 0.30. |
| **Refresh message stats** | Periodically re-fetch view counts, forward counts, and reactions for already-downloaded messages — and record the custom emoji and the hidden links and URL buttons of messages crawled before Pulpit kept them (see [Custom emoji](#custom-emoji), [Outbound links](outbound-links.md)). Messages that Telegram no longer returns are flipped to `is_lost=True` and stop counting toward charts, edge weights, and citation measures (they still appear in the message list when the *Lost messages* filter is set to *Include* or *Only*). A previously-lost message that Telegram returns again is automatically un-marked. The refresh also dates each disappearance and keeps the text of an edited post (see [What changes on Telegram](#what-changes-on-telegram)). Use the *Limit*, *From date*, and *To date* fields to restrict which messages are refreshed. With the option on, the panel names the months whose counts were read too early to compare and the dates that settle them (see [Activity over time § Counts read too early](activity.md#counts-read-too-early)). |
| **Fix message holes** | Scan message ID sequences for gaps and fill them in. Can run without *Get new messages*. |
| **Fix missing media** | Re-download photos, videos, audio (voice notes and audio files), stickers, custom emoji, and other media that were never saved or are missing from disk. Honors the toggles in the **Media types** sidebar — uncheck a type to skip it. A flood wait or a lost connection ends this pass, not the run, and the files left are tried on the next one. |
| **Retry lost messages** | Re-fetch every message currently marked as lost. Messages that Telegram returns are unmarked and their stats refreshed; the rest stay lost. Useful after a transient outage or to clean up stale lost-flags accumulated by older refreshes that ran with a small date window. |
| **Search lost channels and messages in Wayback Machine** | Available only with *Retry lost messages*. For each post Telegram still does not return, and for the page of each lost channel, ask the Internet Archive whether it holds a capture taken while the post or the channel was there, and keep its link and date. Off by default: it is slow where much was lost, and it tells the archive what you are looking for (see [Archived copies](#archived-copies)). |
| **Retry unresolved references** | Re-attempt mentions (t.me/ links and @handles) that could not be resolved in a previous run. |

**3. Refresh degrees** — recalculate citation counts (no Telegram connection needed).

| Option | When to use it |
| :----- | :------------- |
| **In target channels** | On by default. Recomputes in-degree and out-degree for all in-target channels: the number of in-target channels that forward or mention each one, and the number it forwards or mentions. A channel counts once however many posts cite. |
| **Out of target channels** | On by default. Recomputes citation degree (the number of in-target channels citing it) for out-of-target channels referenced by in-target ones, and resets to 0 the degrees of out-of-target channels no longer referenced (e.g. a channel whose in-target labels were removed). |

**4. Index** — offline steps after the crawl (no Telegram connection needed).

| Option | When to use it |
| :----- | :------------- |
| **Hash stored images** | Fingerprint every stored message picture not fingerprinted yet (perceptual hashes), so the structural analysis can find pictures re-posted without a forward — see [Image copies](image-copies.md). About 10 ms per picture; incremental. Same as `python manage.py hash_media`. |
| **Index link domains** | Recount the web sites the in-target channels link to, for *Manage → Domains* — see [Outbound links](outbound-links.md). Same as `python manage.py index_domains`. |

**Limiting the scope:** you can restrict the crawl to a subset of channels in two ways:

- **DB id filter** — enter specific channel IDs (e.g. `5, 10-20, 50`). Find a channel's ID in the Manage → Channels list.
- **Scope filter** — tick one or more container labels (e.g. continents). Only channels holding a label under at least one of them are crawled. Leave all unchecked to crawl all in-target channels.

**Media types:** the right-hand **Media types** fieldset controls which message attachments are downloaded. The five checkboxes apply to every operation that fetches messages from Telegram — *Get new messages*, *Fix message holes*, and *Fix missing media* — and are disabled when none of those is selected. Operations that touch media show a small sliders icon next to their label as a reminder.

- **Image download** — photo files attached to messages.
- **Video download** — video files, including GIFs/animations and round videos (which carry attribute flags on the saved row).
- **Audio download** — both voice notes and uploaded audio documents; the saved row records `is_voice` to distinguish them.
- **Sticker download** — static webp stickers, animated TGS, and video webm stickers, and the files of the custom emoji used in posts and reactions.
- **Other media download** — everything else (PDFs, archives, arbitrary documents).

**When Telegram cannot be reached.** The Telegram library reconnects by itself, for some ten minutes with the default settings. Once it gives up, every request fails at once: Pulpit then tries to connect again, between two channels and before a lookup or a download, and when that fails too it stops asking Telegram, still does what needs no connection (degrees, tags, hashes), and ends as a crawl that **failed**, saying so in its last line. Run it again when the connection is back: what was left is done then.

**Environment:** the **Environment** fieldset (CLI: `--environment`) extends the crawl beyond your monitored channels to the channels they cite ([The environment](environment.md) says what it is for). Flip the switch and Pulpit also fetches, after the normal passes, every out-of-scope channel that an in-scope channel forwards from or mentions (`t.me/` link or @handle) — their full details and profile picture, plus every message dated inside your monitored channels' in-target window (from the earliest in-target period start to the latest end; open-ended periods leave that side unbounded). The window follows the run's scope: when a later run's window is wider (an earlier period start, or a broader `--filter-labels` / source / type / `--ids` selection), the dates it adds are fetched once, and a narrower window fetches nothing again. **How deep** sets the citation distance: `1` stops at the channels your corpus cites, `2` also crawls the channels *those* cite, and so on — each level is discovered from the in-window messages of the previous one, so a deeper level costs another round of Telegram traffic. Message holes are filled for these channels too when *Fix message holes* is on. The five media checkboxes in the fieldset choose what to download for environment channels, independently of the **Media types** fieldset (all off by default — text only). Reached channels — crawled without error and confirmed live, i.e. not lost, private or a user account — are tagged with their distance (an *Environment · N* badge on the channel page, an `env N` tag and an *Environment* status filter in Manage → Channels), they keep their messages across `purge_out_of_target_messages`, and they stay out of the network map unless a Structural Analysis run sets an **Environment level** (below) — by default only in-target channels form nodes and edges, so the environment enriches what you can browse without changing the analysis. A channel whose crawl fails (flood wait, error, database locked) or that turns out lost, private or a user account is not tagged and does not seed the next level; the next run retries it. The tag records the smallest distance ever observed and is never cleared automatically; labelling an environment channel in-target simply makes it a monitored channel from then on: its badge and its `env N` tag are no longer shown and the *Environment* filter no longer lists it, and they come back if the label is taken away.

> **The first connection to Telegram:** if this is your first run, Telegram sends a verification code to your Telegram app. Type it in the terminal window where Pulpit is running, and press Enter.

### Where a crawl's time goes

A crawl takes next to no processor: it waits. When it ends, or is stopped, its log says on what, in one line (a search does the same):

```
Where the time went: 26 min 10 s pacing the requests to Telegram (1,256 waits), 2 min 30 s waiting for Telegram's answers, no flood wait, 2 min 8 s in Pulpit's own work.
```

- **Pacing the requests** is Pulpit's own wait before each request, which keeps it under Telegram's limits: `TELEGRAM_CRAWLER_GRACE_TIME` seconds, 1 by default ([Configuration](configuration.md#telegram-client-tuning)). It is usually most of the run, and the one figure a setting changes. Shortening it makes a crawl faster and flood waits more likely.
- **Waiting for Telegram's answers** is the time the requests themselves take, downloads included: Telegram's own speed and the connection's.
- **Flood waits** are the seconds Telegram orders a client to wait when it asks too much. The short ones are waited out silently, which is why they show nowhere else in the log.
- **Pulpit's own work** is what is left: the database, the files, the processor. Only this part depends on the machine, and the *Resources* graphs under the log show it ([Web interface](web-interface.md#operations-panel--operations)).

Time spent paused from the Operations panel is told apart.

### Custom emoji

A post's custom emoji — the premium, often animated emoji drawn over a span of its text — and its custom-emoji reactions are recorded as the post is stored, whatever the media toggles say: which emoji, at which position, and how many readers reacted with each. After each channel, Pulpit asks Telegram in batches what those emoji are — the plain emoji each stands for, its format and its **pack** (the custom emoji set, titled with one more lookup) — and, when **Sticker download** is on, downloads each emoji's file once, however many posts use it (`media/stickers/emoji/`). An emoji file is shared by every channel using it, so any pass with sticker downloads on — the main one or the environment one — fetches the files still missing. That is what the post cards draw and what the [Emoji packs](web-interface.md#emoji-packs--channelsemoji-packs) page counts per channel. A lookup cut short by a flood wait is resumed by the next crawl.

A boosted group can also set a custom emoji pack as its own, which all its members can use; **Get channels info** records it with the channel details (cleared when the group drops it), and the channel page, the pack's page and the CSVs show it.

Messages crawled before this was kept carry no custom emoji. **Refresh message stats** fills them in for every message whose text Telegram still serves unchanged (never from the stub Telegram puts in place of a restricted channel's post); **Fix missing media** with **Sticker download** on fetches the files of emoji recorded while downloads were off or whose files went missing.

### What changes on Telegram

Telegram shows a channel and its posts only as they are now: it keeps no record of an earlier title, handle or description, of when a restriction was applied, of what a post said before it was edited, or of when a channel or a post went away. Pulpit records these as each crawl finds them. Nothing can be recovered from before the recording began, so the history starts with the first crawl run on this version.

| What is recorded | Written by |
| :--------------- | :--------- |
| **Channel state**: whether the channel answers (alive, private or lost), its title, handles and description, Telegram's marks (verified, scam, fake), its restrictions with their reasons, content protection, linked chat, auto-delete, the message its history starts at, its pinned post and its boost level | **Get channels info**, and any step that finds a channel private or lost |
| **Subscribers**: the count at each run | **Get channels info** |
| **Similar channels**: the list Telegram gives for each broadcast channel, in its order, with how many it says there are when it shows only the first ones | **Fetch recommended channels** |
| **When a post disappeared**: the first refresh that found it missing | **Refresh message stats** |
| **Edited texts**: every text a post was seen with, once a second one appears | **Refresh message stats**, and **Get new messages** when it walks dates already stored |
| **First counts**: a post's views, shares and reactions as first read, if that was within 180 days of its publication, once a later reading replaces them | **Refresh message stats**, and **Get new messages** when it walks dates already stored |
| **Archived copies**: where the Wayback Machine keeps a capture of a lost post, or of a lost channel's page | **Search lost channels and messages in Wayback Machine**, with **Retry lost messages** |

A value that does not change is stored once, with the first and the last run that saw it. A change is therefore dated between two runs: the last that saw the old value and the first that saw the new one. The more often you crawl, the narrower the interval. For a missing post the earlier bound is its last refresh, or the day it was stored if it was never refreshed. For an edit Telegram also gives its own edit date, kept with the new text, but Telegram moves that date for other changes too, so it is not proof of an edit by itself.

When Telegram restricts a channel it serves a notice in place of each post's text. A notice is never recorded as an edit, it takes back nothing stored of the post (its reactions, pin, edit date and fact-check stay as they were), and one text appearing on 20 or more posts of a channel in the same pass is treated as a notice whatever its wording. A post met again on a walk over stored dates keeps its stored text when Telegram serves a notice for it.

The channel page shows all of this under **History**, and a post's earlier texts and the dates of its disappearance are in its details (see [Web interface § Channel detail](web-interface.md#channel-detail--channelid)). None of it enters the network analysis: the map, measures and exports read the stored posts as before. A refresh leaves an edited post's stored text as it was, and a walk over stored dates replaces it with the new one, as it always did; the earlier text is now kept either way.

The first counts are not shown on the pages: they are in the admin (*Message first counts*). With the counts the post has now they give two readings of the same post at two ages, which is how [Calibration](calibration.md#counts-have-settled) tells how long counts take to settle on your own channels. Only posts refreshed from this version on have them.

#### Archived copies

What Telegram no longer shows may still be read in the Internet Archive's [Wayback Machine](https://web.archive.org/), which keeps captures of public `t.me` pages. With **Search lost channels and messages in Wayback Machine** (CLI: `--search-wayback`, with `--retry-lost-messages`) a crawl asks the archive, once Telegram has been asked again, for:

- each post still lost, at its public address `t.me/<handle>/<id>`;
- each lost channel of the crawl's scope, at its page `t.me/<handle>` and at its preview `t.me/s/<handle>`, which shows its last posts.

Pulpit keeps the address and the date of one capture and shows it as a link: **Archived copy** in a lost post's details, **Archived copies** in a lost channel's History. It does not read the capture. Nothing of its text enters the database, the map or an export: the copy is for you to open, and to cite in place of an address that no longer answers.

Which capture is kept:

- **Of a post**, the one nearest to its publication, if it was taken before the refresh that found the post missing.
- **Of a channel**, the last one before the crawl that found it lost. The archive only tells the capture nearest to a date, so this takes up to three questions for each page, and when a capture taken after the loss stands in the way the channel's first capture is kept instead.

Read the dates next to the link. A capture taken after the last crawl that saw the post or the channel, and before the one that found it missing, may already show Telegram's notice in place of the content. A handle can also pass from one channel to another: a capture older than the post, or older than the date Telegram gives for the channel's creation, is not kept, and nothing else tells whose page a capture shows.

What it costs, and what it tells:

- **Time.** One question for each address, at least a second apart: a channel that lost thousands of posts takes hours. The run can be paused, and a search that is interrupted goes on with the next run. An address is asked once; one the archive held nothing of is asked again after 30 days, in case the archive lists a capture late.
- **Refusals.** The archive may turn an unattended program away. The search then ends for that run, the crawl goes on, and the log says so.
- **Disclosure.** This is the only crawl option that talks to a service other than Telegram. It tells the Internet Archive, from your network address, which channels and posts you are looking for; the questions are signed with Pulpit's name, version and repository address.
- **Reach.** A channel without a public handle has no address to ask for, and private channels are not asked. Of a lost channel, only the two pages and the posts already marked lost are asked: its other stored posts would take one question each.

---

## Step 4 — Generate the map

In the Operations panel, find the **Structural Analysis** card and click **Run**.

This step builds the network graph, runs community-detection algorithms to identify clusters of channels, and produces the output files. By default it writes the data files needed to power the interactive map.

### What you get

Before clicking Run, expand **Options** and choose which outputs you want:

| Output | What it is |
| :----- | :--------- |
| **Structural 2D map** | An interactive map of the citation network (`graph.html`) you can open in a browser — search, zoom, filter by cluster, click channels for details. This is the main output most people want. |
| **Structural 3D map** | The same map in a rotatable 3D view (`graph3d.html`). |
| **HTML tables** | Sortable tables listing every channel with its network scores, and tables summarising each cluster. |
| **Excel spreadsheets** | The same tables as `.xlsx` files you can open in Excel or Google Sheets. |
| **GEXF / GraphML** | Files for network analysis software like Gephi or Cytoscape. |

> **Tip:** **Structural 2D map** and **HTML tables** are ticked already. For a first run that is enough: the interactive map and a spreadsheet-style overview.

Whatever you tick, every export also gets a `PARAMETERS.md` at its root: a plain-text record of every option the run used (as resolved, with automatic values such as a CPM resolution replaced by the value actually used), every value fixed in Pulpit's code for the parts of the analysis that ran, and the library versions — the methods appendix for that export. See [Export formats § PARAMETERS.md](export-formats.md#parametersmd--the-parameters-of-the-run).

### Choosing how channels are grouped

The map can group and colour channels two complementary ways. Pick from either or both — every selection becomes a colour-by option you can switch between in the map without re-exporting:

- **Label groups** — your own *partition* label groups from Manage › Labels (an axis where each channel holds at most one label at a time, e.g. an "Organization" or "Region" grouping). Drag the groups you want into the Selected area to carry them into the analysis. A good starting point to see whether your manual categories line up with the actual citation patterns. Only partition groups appear here.
- **Community strategies** — algorithmic community detection from the citation patterns themselves, independent of your labels. **Leiden** or **Leiden Directed** are good defaults and often reveal groupings you did not expect.

### Other useful analysis options

| Option | What it does |
| :----- | :----------- |
| **Measures** | Which influence scores to compute for each channel. See [Network measures](network-measures.md) for what each one means. |
| **Start date / End date** | Limit the analysis to a specific time period — for example, the six months before an election. |
| **Export name** | Give this export a name (e.g. `march-2024`). If you leave it blank, the date and time are used. You can keep multiple exports and compare them. |
| **Draw dead leaves** | Include *dead leaves* — out-of-target channels that one of your monitored channels has forwarded from or mentioned (`t.me/` link or @handle). Useful for seeing what outside content your corpus amplifies. |
| **Environment level** | An integer right after the map toggles in the Outputs fieldset (CLI: `--environment-depth N`). `0` = nothing changes, in-target channels only; `1` or more = the *environment* previously crawled by Crawl Channels' Environment pass enters the analysis, as far out as that many citation hops — its channels take part in full (edges, measures, communities, coordination, dominance) and every node carries an Environment depth (0 in target) the map can colour by. [The environment](environment.md) is the guide to using it. Two pages use the environment for what it is, the surroundings of the target: [Boundary](boundary.md), written with every environment level, ranks its channels as candidates for the target, and [Event impact](event-impact.md) takes them as the comparison series of the events without a scope (they join no tested series). To see how much your results depend on where the boundary was drawn, make the analysis with and without the environment and [compare the two](network-measures.md#every-score-is-boundary-relative). An environment channel's messages count only inside the environment window — the span of all in-target periods, from the earliest start to the latest end (an open-ended period leaves that side open; no in-target period, no environment messages) — the window the crawl stores them for, so messages a channel kept from a wider earlier crawl, or from being *To inspect*, stay out. Capped at the deepest level crawled so far, which the tooltip shows. |
| **Worker processes** | How many processes the analysis spreads its work over (*Computation* fieldset; CLI: `--jobs N`). Much of an analysis is made of computations that do not need one another: the community detections and each fit of a block model, the layouts, the random networks behind the label flows and the modularity test, the attack curves of the robustness analysis, the periods of a timeline. Each worker takes some of them. More workers make a run shorter and change none of its results: everything random is still drawn in the same order. Left empty, Pulpit takes half the machine's processors, eight at most; `1` keeps everything in one process. Each worker takes memory (a few hundred MB, more for a block model): the *Resources* graphs under the log show how much ([Web interface](web-interface.md#operations-panel--operations)). |

When the export finishes, click **Analysis** in the navigation bar to browse your exports and open the map.

---

## Before you rely on the numbers

A first analysis is for looking: the map, the tables, which groupings make sense. Part of what it reports, though, is a comparison with random networks, or the best of many seeded attempts, and rests on values fixed in Pulpit's code: how many swaps make a rewired network a random one, how many fits make a partition reproducible. Those values were chosen by checking them on one real corpus. **Calibration** repeats the checks on your network. Its place is between the analyses you explore with and the one you report:

1. **Explore.** Run Structural Analysis as often as you need, until the options are the ones you mean to report: scope, dates, edge weights, timeline.
2. **Calibrate those settings.** At the foot of the Structural Analysis options, next to *Write CLI command*, press **Calibrate these settings**. It opens **Manage → Calibration** on the network the form would build, with its Timeline and Window, so that what is checked is what you analyse. Take the *quick* effort for a first look and *standard* for the result you keep. It runs in the background, from minutes to hours.
3. **Save a calibration where a value is too low.** When every parameter reads *Holds* there is nothing to do: go on with Pulpit's own values (with a timeline, a row's note names the periods on which a check could not tell). Where one reads *Too low*, save a calibration with the suggested value, under a name, and check it once.
4. **Run the final analysis** with that calibration chosen in the **Calibration** box of the form (under *Edge weights*). The export records it in `PARAMETERS.md`, for your methods section.

What rests on it:

| Result | Where you read it | What the calibration says |
| :----- | :---------------- | :------------------------ |
| Modularity z and p (Leiden, Leiden Directed, Louvain) | *Network statistics* | Whether the test reads nothing on a network with your degrees and weights and no groups |
| The *vs …* columns of the `SIGNIFICANCE` group | *Network statistics* | The same, for each whole-network baseline |
| The z, p and q of the citation flows between labels | *Network statistics*, `Label flows` sheet | The same, and whether the reference graphs are enough |
| Robustness z-scores | *Robustness* | The same, for each attack |
| Community assignments (Leiden family, Louvain) | the map, every table | Whether other seeds would have reported the same communities |

A result that compares nothing with random networks and picks no best fit — a channel measure, a count, a share, the Audience and Activity pages — needs no calibration. One mark on the Activity page does rest on a value a calibration checks: the age at which a post's views, shares and reactions have settled, before which a month is shaded as provisional ([Calibration § Counts have settled](calibration.md#counts-have-settled)).

Calibrate again when the network has changed much: new channels, another scope or period, another edge weight, another timeline. A calibration is of one network, and one saved for a timeline asks before it is used with another. The **Analysis** page marks the exports that carry one of the first four results and whose network was not calibrated, with a link that opens the Calibration page on that export's options. See [Calibration](calibration.md).

### Running an analysis again, and seeing what moved

After an upgrade, a new crawl or a change of options, the question is which results changed. Two scripts at the root of the repository answer it:

```sh
python rerun_export.py 20260101-120000 --name after-upgrade          # prints the command that makes this export again
eval "$(python rerun_export.py 20260101-120000 --name after-upgrade)"   # runs it
python compare_exports.py exports/20260101-120000 exports/after-upgrade
```

`rerun_export.py` turns the options an export recorded in `summary.json` back into the command line, some eighty options, so that the second run differs from the first only by what changed since; an option added to Pulpit after the export was made is named and left at its default. An export made before 0.34 did not record the edge weighting and the channel types when their flags were left out: `rerun_export.py` names them among the options left at today's values, and `compare_exports.py` does not count them as a difference. `compare_exports.py` reads the two exports and lists what differs: the whole-network statistics and their z-scores, the modularity tests, homophily and the label flows, the dyadic regression, the robustness figures, the dominance counts and roles, every channel measure, the partitions (as the Adjusted Rand Index between the two), the audience figures, and the same for each period of a timeline. A section with nothing to report says *the same*. It is another thing than [comparing two networks](#compare-two-networks), which puts a second network beside the first on the pages of one export.

---

## What else you can do

### The environment: the channels around yours

Your channels cite many that are not in target. Switch on **Crawl the environment** in Crawl Channels and Pulpit collects them; set an **Environment level** in Structural Analysis and an analysis uses them. They help you find the members you have not labelled yet, check how much your results depend on where you drew the boundary, and tell a change of your network from a change of the whole platform. [The environment](environment.md) says how, step by step.

### Timeline: see how the network changed over time

Pick a **Timeline** step in the Structural Analysis options — *By year*, *By quarter* or *By month* (CLI `--timeline-step year|quarter|month`). Pulpit repeats the full analysis once per period found in your data, writes one `data_<period>/` directory per period (`data_2024/`, `data_2024Q1/`, `data_2024-03/`), and adds a period navigator to the maps and every table. Up to 12 periods show as buttons; more as *All* + ◀ ▶ + a list grouped by year. Periods containing a recorded event are marked •.

On a sparse, fast-growing network a quarter or a month can hold too few ties to say much. **Window (months)** (`--timeline-window N`) turns the timeline into **sliding windows**: each period covers the trailing N months ending with its step — `--timeline-step quarter --timeline-window 12` gives a 12-month snapshot every quarter. N is a multiple of the step, larger than it; only windows that fit entirely inside the data are exported, so every snapshot spans the same N months. Consecutive windows overlap, so the analyses that need disjoint, consecutive periods are not available with a window: **Leiden temporal** (refused), the **ban replay** (skipped with a warning) and the dyadic export's **RSiena waves** (skipped, noted in `dyads/README.md`). The community-flow alluvial is still drawn, with a note that part of its continuity is built in by the overlap.

Every period runs the whole analysis, so the run time grows with the number of periods — a monthly timeline is many exports in one. For speed, leave out the SIGNIFICANCE stat group, SBM restarts and maps on fine-grained runs.

### Compare two networks

Run a second export — perhaps with a later date range or a different set of channels. Then go to the **Compare Analysis** card in the Operations panel, pick the export to write the comparison into (*this analysis*) and the export to compare it with, and click Run. Pulpit adds to the first export a comparison page — the whole-network statistics and the modularity of the two side by side, their degree distributions and measures overlaid — and brings in the other analysis' own pages, workbooks and methods record. Its data files and workbooks are copied; its pages are written again from your installation's own templates, so an export received from someone else cannot bring a script of its own into yours, and a compared folder that holds a link (a symlink) is refused. The comparison stays until the next structural analysis of that export; see [Export formats § network comparison](export-formats.md#network_compare_tablehtml--network-comparison).

### Mark events on charts — and test them

Go to **Manage → Event types** to define categories like *Election* or *Policy change*, then **Manage → Events** to add specific dates and descriptions. Pulpit draws vertical lines at those dates on all channel activity charts, making it easy to see whether the event affected a channel's behaviour. An event can be **scoped** to labels — e.g. *Nation: Germany* for a national ban — in its *Scope* field; empty means the whole network. Events can be edited in place.

**Event impact** (Outputs → *Event impact*, CLI `--event-impact`) turns the lines into tests. For each event inside the data Pulpit fits an interrupted time series to the network's weekly activity around the event — messages, forwards, active and new channels, in-scope citations, the imported share, citation concentration and the cross-label (e.g. cross-border) share — and reports the **level change** at the event's week and the **slope change** after it, with autocorrelation-robust p-values and an in-time **placebo** p-value (the same model at every other date). A scoped event is tested as a *comparative* series: the channels holding the event's labels against the other in-target channels. With an **Environment level**, an event without a scope is tested a second time against the environment's series, which tells a change of the target from one the whole platform shared. `--event-window-weeks` (default 26) sets the weeks on each side. Written to `data/event_impact.json`, `event_impact.html` (with `--html`), `event_impact.xlsx` / `.csv`. See [Event impact](event-impact.md).

### Robustness: resistance to node removal

Enable in the Structural Analysis options (or with `--robustness` on the CLI). The attack strategies are picked via `--robustness-strategies` (or the checkbox grid in the Operations panel) — defaults to `random,in_strength,out_strength,pagerank,betweenness`; `subscribers` (audience-targeted moderation, from Telegram member counts), the near-optimal **dismantling** strategies `collective_influence` / `fragmentation_dyn` (worst-case fragmentation bounds), and the dynamic (re-rank-after-removal) variants are also available. For each selected strategy Pulpit:

- optionally extracts the Serrano-Boguñá-Vespignani disparity-filter backbone (`--robustness-alpha`, default 0.05),
- records the residual-size curves `S(q)` for WCC, SCC, directed reachability, and surviving strength (the weight share of the heaviest residual component),
- compresses each curve into the Schneider et al. R-index plus a 5%-collapse threshold `f_c`,
- samples the weighted global efficiency along the removal order on a coarse grid,
- compares the residual-size curves against a null model (`--robustness-null` simulations, default 20; `--robustness-null-model configuration` or `reciprocal`) and reports per-(strategy, metric) z-scores plus add-one empirical p-values, BH-corrected across the whole strategy×metric grid into a `q` column (smallest reportable p is `2/(K+1)`: 79 simulations or more for a single p under 0.05, several hundred for a q, which is corrected over the whole grid),
- optionally sweeps the R-index across a grid of backbone thresholds (`--robustness-alpha-grid 0,0.01,0.05,0.1`) to show whether the rankings are stable or a backbone artefact,
- with a timeline of disjoint periods (`--timeline-step year`, `quarter` or `month`, without `--timeline-window`), optionally runs the **ban-replay validation** (`--robustness-replay`): for each period with recorded channel closures, removes them from the graph of the period before and compares the predicted residual against the observed structure of the period after,
- if at least one community partition is active, also produces intra/inter community edge-survival curves per partition, plus the **ban-wave scenarios**: residual sizes after removing each whole community in one step, next to the equal-count random baseline.

Results are written to `data/robustness.json` (always) and rendered as `robustness_table.html` (when `--html`) / `robustness_table.xlsx` (when `--xlsx`). See [Robustness analysis](robustness-analysis.md) for what each metric measures, when it is interpretable, and the limits of the null model.

### Dominance: dominant and dependent channels

Enable with **Dominance** in the Outputs fieldset (or `--dominance` on the CLI). For a milieu where citation is positive — one organisation's chapters, a movement family — Pulpit treats each forward as a deferral and ranks channels by **SpringRank**, with David's score (de Vries correction for sparse dyads) beside it, types them *dominant* / *dependent* / *broker* / *peripheral* from the satellites that depend on them and their own dependence on a partner, lists every connected pair with each side's content and reach dependence (Emerson's power-dependence, both ways) and a hypergeometric validation of each link (links under `--dominance-min-events` citations, default 3, are listed but not tested), and tests whether the network has a hierarchy at all — SpringRank energy, triangle transitivity and rank consistency against `--dominance-permutations` orientation-shuffled nulls (default 200). Written to `data/dominance.json` (always), `dominance.html` (with `--html`), `.xlsx` (with `--xlsx`) and two `.csv` files (with `--csv`); recomputed per year on a timeline export; adds a David's score column to the channel table and map. See [Dominance analysis](dominance.md).

### Homophily, significance and dyadic models

Three additions answer *is it more than chance?* (see [Whole-network statistics](whole-network-statistics.md#homophily) and [Dyadic models](dyadic-models.md)):

- **Homophily** (stat group `HOMOPHILY`, included in `ALL`): for every partition label group — nation, region, organisation — the assortativity of ties by label, the E-I index next to its expected value, each label's inbreeding homophily corrected for its size, which labels export content, and the label → label citation flows, all tested against random relabellings of the channels; the flows are first set against what the channels' own activity and popularity give.
- **Significance** (stat group `SIGNIFICANCE`, *not* implied by `ALL` — name it: `--network-stat-groups ALL,SIGNIFICANCE`): z and p of reciprocity, clustering, transitivity, degree CV, components, assortativity and centralisation against random graphs with the same degrees, the same degrees and reciprocated ties, and a random network of the same size. Takes minutes.
- **Dyadic regression** (**Dyadic regression** in the Outputs fieldset, `--mrqap`): does a channel cite another given a shared label, the reverse tie, and both sides' activity and audience — MRQAP with double semi-partialling, `--mrqap-permutations` (default 1000). **Dyadic export** (`--dyadic-export`) writes `dyads/` — actors, ties, timestamped citation events and yearly waves — for ERGM, relational event models and RSiena.

### Coordination: temporal co-forwarding maps

Enable with the two **Coordination map** toggles on the second row of the Outputs fieldset (or `--coordination-2d` / `--coordination-3d` on the CLI — the coordination counterparts of `--graph-2d` / `--graph-3d`). Pulpit ties together channels that repeatedly forward the **same origin message** within `--coordination-window` seconds of each other (default 300), keeping only pairs with at least `--coordination-min-events` distinct shared origins (default 3). Both numbers are conventions: `data_coordination/ties.csv` lists every tie with the in-step origins chance alone would give it, and `--coordination-backbone-alpha` (off by default) keeps only the ties of the disparity-filter backbone. The result is a second network layer with its own force-directed layouts, rendered per selected toggle as a dedicated interactive map: `coordination.html` (2D) and `coordination3d.html` (3D), backed by `data_coordination/`. Node colours and community assignments are carried over from the main citation graph so the two maps read side by side; node size defaults to the number of coordinated co-forwards. Combined with `--timeline-step year`, the layer is recomputed per year (`data_coordination_YYYY/`, layouts seeded from the full-range coordination layout) and the coordination maps gain the same in-page year switcher as the main maps, listing only the years with surviving ties. See [Coordination analysis](coordination-analysis.md) for the method, the parameter guidance, and the interpretation guardrails.

**Near-copies as edges.** Off by default. Tick **Include near-copies as edges** in the Edge weights fieldset (CLI `--near-copy-edges`) and Pulpit also reads a post whose text is near-identical to an *earlier* original post of another channel as a forward of that earliest publication — the text-reuse counterpart of the forward edge, for the copy-paste that bypasses Telegram's forward header. The criterion is Broder's shingle resemblance (Jaccard of word 3-shingles) at or above the **Near-copy similarity ≥** field (`--near-copy-threshold`, default 0.8; `--near-copy-min-tokens` and `--near-copy-shingle-size` tune the search from the CLI or the config file). Each re-post is one citation event copier → origin, counted by the edge weights, Amplification, Content originality, the Diffusion and Uptake lags and the dominance analysis; forwards are never copies, and a copy of the channel's own earlier post follows *Include self-references*. Every detected link is listed in `data/near_copies.csv` with its similarity, lag and text-cluster size — read it before interpreting a copy edge, because a match shows the same text appeared earlier elsewhere in scope, not who copied whom. See [Configuration § Near-copies as edges](configuration.md#near-copies-as-edges).

### Images and outbound links

Two modalities beyond the text and the forwards. **Image copies** (Edge weights → *Include image copies as edges*, CLI `--image-copy-edges`) read a picture post that re-uploads an earlier post's image — the same Telegram photo, or a perceptual hash within *Image-copy distance ≤* bits (`--image-copy-distance`, default 6) — as a citation of the earliest post showing it, one per post (an album counts once). Hash the stored pictures first (crawl option *Hash stored images*). The **Visual originality** measure (`VISUALORIGINALITY`) gives each channel's share of picture posts whose images are its own. See [Image copies](image-copies.md).

**Activity over time** (Outputs → *Activity over time*, on by default; CLI `--no-activity` to skip it) puts the home page's monthly charts and totals into the export, over the graph's observed in-target channels and the export's dates, for the whole network and by the labels of each partition label group (`activity.html`, `activity.xlsx`, `activity_monthly.csv`, `activity_reactions.csv`, `activity_totals.csv`, `data/activity.json`). See [Activity over time](activity.md).

**Audience** (Outputs → *Audience*, on by default; CLI `--no-audience` to skip it) puts the [Audience](audience.md) page's five sections — participation inequality, breadth, audience overlap, retention, channels as commenters — into the export, over the commenters of the graph's observed in-target channels and the export's dates — and again for each timeline period (`audience.html`, `audience.xlsx`, `audience_<section>.csv`, `data/audience.json`, `data_<period>/audience.json`). It needs replies stored by *Fetch replies* and is skipped when there are none.

**Outbound links** (Outputs → *Outbound links*, CLI `--links`) read the web links of the channels' messages — text URLs, hidden links, buttons and previews; t.me excluded — against the domain categories of *Manage → Domains* (a starter list is provided: mainstream and alternative platforms, crowdfunding, shops, …). They give per-channel link measures (linking posts, distinct sites, platform diversity, monetisation / mainstream / alternative shares), a sites table, a label × category matrix and statistically validated co-linking pairs (`links.html`, `links.xlsx`, `links_channel_sites.csv`). `--colinking-fixed-degrees` (Linked parameters → *Co-linking fixed-degree test*, off by default) tests the pairs a second time, against random links keeping every number of links exactly: slower, and it lists the pairs the first test is too strict for. See [Outbound links](outbound-links.md).

### Interesting messages

Per-channel z-scored engagement is always on once the relevant migration has been applied — Pulpit refreshes the scores automatically at the end of each crawl, and you can recompute on demand with `python manage.py compute_message_scores` (accepts `--channel-id`, `--min-sample`, `--recency-days`, `--weights`). The structural reach metrics (cross-community reach + authority-weighted reach) are opt-in via `--interest-structural` on `structural_analysis`, with companion flags `--interest-window-days N` (default 30, matches `--diffusion-window`; 0 disables) and `--interest-include-mentions` (accepted for forward compatibility, currently a no-op). The structural layer writes `data/interesting_messages.json` and is consumed on demand by the per-channel **Top messages** panel. See [Interesting messages](interesting-messages.md) for the scoring formula, the academic references, and when the metrics are interpretable.

---

## Viewing your results

Click **Analysis** in the navigation bar (`/operations/analysis/`) to see all your exports. Click an export name to open its index page, which links to the interactive map, tables, and any other files you generated.

You can also share an export by copying the whole `exports/<name>/` folder to a web server or to a colleague's machine. Viewing it needs no Pulpit, Python or database, nor an internet connection ([Technology stack § What needs an internet connection](technology-stack.md#what-needs-an-internet-connection)).

---

## Advanced: running from the command line

If you prefer to work in a terminal — for example to automate or schedule runs — every operation has a CLI equivalent.

> **Bare invocations do nothing.** `python manage.py crawl_channels` and `python manage.py structural_analysis` with no flags exit immediately without doing any work. Saved Operations-panel defaults pre-populate the *form*; they do **not** apply to the CLI. Always pass explicit flags. The easiest way to discover the right flag combination is the **Write CLI command** button next to Save / Load defaults in the panel — it generates the exact `python manage.py …` line for the current form. See [Operations defaults & configuration](operations-defaults.md).

> **Windows users:** use **PowerShell** for these examples — it supports `#` comments just like bash. In Command Prompt, replace `#` comment lines with `rem`. All `python manage.py ...` commands work identically on both platforms.

```sh
# Start the server
python manage.py runserver

# Search for channels
python manage.py search_channels
python manage.py search_channels --amount 15
python manage.py search_channels --extra-term "keyword"

# Add specific channels by identifier (repeatable; unresolvable ones are logged as warnings)
python manage.py search_channels --amount 0 --add-channel "https://t.me/channelname" --add-channel "@channelname" --add-channel 1234567890

# Add the channels found commenting as themselves under stored posts (--dry-run lists them)
python manage.py store_commenting_channels --dry-run
python manage.py store_commenting_channels

# Collect messages — the three independent groups
python manage.py crawl_channels --get-channels-info --channel-types CHANNEL          # 1. update channel metadata only
python manage.py crawl_channels --get-new-messages --channel-types CHANNEL           # 2. fetch new messages only
python manage.py crawl_channels --in-degrees --out-degrees                            # 3. refresh degrees only (no Telegram connection)

# Combine as needed (--channel-types omitted below for brevity — it falls back to the
# DEFAULT_CHANNEL_TYPES setting, i.e. [scope].channel_types in configuration/.operations-crawl)
python manage.py crawl_channels --get-channels-info --get-new-messages
python manage.py crawl_channels --get-new-messages --fix-holes
python manage.py crawl_channels --get-new-messages --retry-references
python manage.py crawl_channels --get-new-messages --fetch-replies
python manage.py crawl_channels --mine-about-texts
python manage.py crawl_channels --fetch-recommended
python manage.py crawl_channels --refresh-messages-stats
python manage.py crawl_channels --refresh-messages-stats --refresh-from 2024-01-01 --refresh-to 2024-06-30
python manage.py crawl_channels --refresh-messages-stats --refresh-limit 200
python manage.py crawl_channels --ids "5, 10-20, 50"
python manage.py crawl_channels --get-new-messages --filter-labels 36,38   # limit the crawl to channels under these container labels (ids from Manage → Labels)

# Media downloads (tri-state: --download-X enables, --no-download-X disables for the run only)
python manage.py crawl_channels --get-new-messages --no-download-video --no-download-audio --no-download-stickers --no-download-other-media  # text-only
python manage.py crawl_channels --get-new-messages --download-audio --download-stickers           # add audio + stickers to a default crawl
python manage.py crawl_channels --fix-missing-media --download-images --no-download-video         # repair photos only
python manage.py crawl_channels --get-new-messages --download-video --download-timeout 600        # allow up to 10 minutes per file (default 240s; 0 waits forever)

# Environment: also crawl the out-of-scope channels the in-scope ones cite (details + messages inside the in-target window)
python manage.py crawl_channels --get-new-messages --environment                                  # one citation hop, text only
python manage.py crawl_channels --environment --environment-depth 2 --environment-download-images  # two hops, with photos
python manage.py crawl_channels --environment --fix-holes --filter-labels 36                      # environment of one container label's channels, holes filled

# Generate the map
python manage.py structural_analysis --graph-2d --html
python manage.py structural_analysis --graph-2d --html --xlsx
python manage.py structural_analysis --graph-2d --graph-3d --html --xlsx
python manage.py structural_analysis --gexf --graphml
python manage.py structural_analysis --csv
python manage.py structural_analysis --measures PAGERANK,AMPLIFICATION
python manage.py structural_analysis --measures ALL
# Parameterised measures take keyword args in parens and may repeat with different params
# (each combination produces its own parameter-suffixed output column):
python manage.py structural_analysis --measures "DIFFUSIONLAG(window=7),DIFFUSIONLAG(window=30)"   # same measure twice
python manage.py structural_analysis --measures "MODULEROLE(basis=LEIDEN_DIRECTED)" --community-strategies LEIDEN_DIRECTED
# A basis names a strategy (its first selected instance) or one instance by its column key:
python manage.py structural_analysis --measures "MODULEROLE(basis=LEIDEN_CPM_RESOLUTION_0_05)" --community-strategies "LEIDEN_CPM(resolution=0.01),LEIDEN_CPM(resolution=0.05)"
python manage.py structural_analysis --measures DIFFUSIONLAG --diffusion-window 7   # bare token inherits the global default; 0 disables
python manage.py structural_analysis --measures "DIFFUSIONLAG,UPTAKELAG(window=7)"   # how fast a channel forwards, and how fast it is forwarded
python manage.py structural_analysis --community-strategies LEIDEN_DIRECTED
python manage.py structural_analysis --community-strategies "SBM(mode=NESTED),SBM(mode=FLAT)"   # role-based blocks; needs graph-tool
python manage.py structural_analysis --community-strategies "SBM(weights=POISSON)" --edge-weight-strategy TOTAL   # weighted SBM: blocks reflect citation intensity (POISSON=counts, EXPONENTIAL=PARTIAL_* ratios)
python manage.py structural_analysis --community-strategies "SBM(refine=MCMC)"   # posterior sampling: max-marginal blocks + per-channel SBM-confidence column (slower)
python manage.py structural_analysis --community-strategies "LEIDEN,LOUVAIN"   # classic Louvain baseline alongside Leiden, for comparison with older studies
python manage.py structural_analysis --community-strategies "LEIDEN,LEIDEN_DIRECTED,LOUVAIN,CONSENSUS(threshold=0.5)"   # consensus partition of the other strategies (needs ≥2 of them; KCORE doesn't count)
python manage.py structural_analysis --community-strategies SBM_ASSORTATIVE   # statistically supported cohesive communities (planted partition; needs graph-tool)
python manage.py structural_analysis --community-strategies "LEIDEN_CPM,LEIDEN_CPM(resolution=0.01)"   # CPM at the network density (bare) next to an explicit γ, in --edge-weight-strategy units
python manage.py structural_analysis --community-strategies "LEIDEN,LEIDEN_TEMPORAL(interslice=1.0)" --timeline-step year --graph-2d   # temporal communities with stable ids across years (not in ALL); γ = each year's density unless resolution=… is given
python manage.py structural_analysis --community-strategies ALL
python manage.py structural_analysis --community-strategies LEIDEN --community-backbone-alpha 0.05   # detect on the disparity-filter backbone; everything else stays on the full graph
python manage.py structural_analysis --startdate 2023-01-01 --enddate 2023-12-31
python manage.py structural_analysis --name my-export
python manage.py structural_analysis --graph-2d --timeline-step year
python manage.py structural_analysis --graph-2d --timeline-step year --jobs 16   # the same files, sooner: 16 worker processes (default: half the processors, eight at most)
python manage.py structural_analysis --graph-2d --html --filter-labels 36,38   # limit the whole analysis to channels under these container labels (e.g. continents; ids from Manage → Labels)
python manage.py structural_analysis --graph-2d --html --environment-depth 1   # also include the environment channels one citation hop out (needs crawl_channels --environment); 0 = off

# Robustness analysis (resistance to node removal)
python manage.py structural_analysis --robustness --html --xlsx               # default: α=0.05, N_runs=100, K_null=20, static strategies only
python manage.py structural_analysis --robustness --robustness-alpha 0        # skip disparity filter, attack the full graph
python manage.py structural_analysis --robustness --robustness-null 0         # observed R only, no null model (no z-scores)
python manage.py structural_analysis --robustness --robustness-strategies ALL          # every available strategy (including dynamic)
python manage.py structural_analysis --robustness --robustness-strategies random,pagerank,collective_influence   # custom subset with a dismantling bound
python manage.py structural_analysis --robustness --robustness-runs 200 --robustness-null 50 --robustness-seed 7
python manage.py structural_analysis --robustness --robustness-null-model reciprocal   # preserve reciprocity in the null
python manage.py structural_analysis --robustness --robustness-alpha-grid 0,0.01,0.05,0.1   # backbone-sensitivity sweep
python manage.py structural_analysis --robustness --robustness-replay --timeline-step year  # validate against recorded closures

# Dominance analysis (dominant / dependent channels: dominance.html / .xlsx / .csv)
python manage.py structural_analysis --dominance --html --xlsx                          # SpringRank ranking + roles, two-sided dependence per pair, hierarchy tests
python manage.py structural_analysis --dominance --dominance-min-events 5 --dominance-permutations 1000   # stricter floor, finer p-values

# Timeline by quarter, and 12-month sliding windows stepped by quarter
python manage.py structural_analysis --graph-2d --html --timeline-step quarter
python manage.py structural_analysis --graph-2d --html --timeline-step quarter --timeline-window 12

# Event impact (interrupted time series around the events recorded in Manage → Events)
python manage.py structural_analysis --html --xlsx --event-impact --event-window-weeks 26

# Homophily, significance and dyadic models
python manage.py structural_analysis --community-strategies LEIDEN_DIRECTED --html --xlsx --network-stat-groups ALL            # ALL includes HOMOPHILY
python manage.py structural_analysis --html --network-stat-groups ALL,SIGNIFICANCE --measures PAGERANK   # + random-graph z / p (minutes)
python manage.py structural_analysis --html --xlsx --mrqap --mrqap-permutations 2000 --dyadic-export --timeline-step year

# Coordination analysis (temporal co-forwarding maps: coordination.html / coordination3d.html)
python manage.py structural_analysis --coordination-2d --coordination-3d                # both maps; defaults: 300 s window, ≥3 shared origins per pair
python manage.py structural_analysis --coordination-2d --coordination-window 60         # 2D map only, strict: automation-scale synchrony
python manage.py structural_analysis --coordination-2d --coordination-min-events 2      # looser repetition threshold for small corpora
python manage.py structural_analysis --coordination-2d --coordination-backbone-alpha 0.05   # only the ties of the disparity-filter backbone

# Image copies as edges (fingerprint the stored pictures first; links in data/image_copies.csv)
python manage.py hash_media
python manage.py structural_analysis --image-copy-edges --measures VISUALORIGINALITY,PAGERANK --csv
python manage.py structural_analysis --image-copy-edges --image-copy-distance 0   # the same Telegram photo only

# The Audience sections ride along with every export (skipped without replies); --no-audience leaves them out.
# So do the home page's monthly charts and totals; --no-activity leaves those out
python manage.py structural_analysis --html --xlsx --csv --startdate 2024-01-01

# Outbound links (rebuild the domain index of Manage → Domains, then the link layer)
python manage.py index_domains
python manage.py structural_analysis --links --html --xlsx --csv

# Near-copies as edges (text re-posted without the forward header read as a forward of the earliest publication)
python manage.py structural_analysis --near-copy-edges --csv                              # default: Jaccard ≥ 0.8 over word 3-shingles, posts ≥ 8 tokens; links in data/near_copies.csv
python manage.py structural_analysis --near-copy-edges --near-copy-threshold 0.9          # stricter: verbatim re-posts only

# Calibration: check the values fixed in the code on your own network (also Manage → Calibration)
python manage.py calibrate --list                                   # the parameters that can be calibrated, and the checks
python manage.py calibrate --like-export my_export                  # every check, on the network that export was made from
python manage.py calibrate --checks rewiring,fits --effort quick    # a first look at two of them
python manage.py calibrate --timeline-step year                     # the whole range and every year's network, as a yearly timeline computes on them
python manage.py calibrate --calibration "Spring corpus"            # check the values of a saved calibration
python manage.py structural_analysis --calibration "Spring corpus" --community-strategies LEIDEN_DIRECTED --html   # run an analysis with them
python manage.py structural_analysis --calibration "Spring corpus" --timeline-step year --confirm-calibration --html   # …with another timeline than it was saved for

# Interesting messages — structural reach layer (hot per-channel z-scores are always on)
python manage.py compute_message_scores                                                 # recompute hot scores for every channel
python manage.py compute_message_scores --channel-id 42 --recency-days 90               # one channel, rolling baseline
python manage.py structural_analysis --interest-structural --measures PAGERANK --community-strategies LEIDEN_DIRECTED
python manage.py structural_analysis --interest-structural --interest-window-days 0     # disable the 30-day forwarder window

# Compare two exports (--target names the export the comparison is written into)
python manage.py compare_analysis /path/to/exports/<other-name> --target my-export
# Windows: use backslashes or quote the path
# python manage.py compare_analysis exports\<other-name> --target my-export
```

See `python manage.py <command> --help` for the full list of flags for any command.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
