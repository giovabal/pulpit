# Your first map

One small project from start to finish: a few dozen channels, the options left as they are, and at the end a map you can click through. Everything is done in the browser.

You need two things:

- **Pulpit installed and running.** [Getting started](getting-started.md) takes you there.
- **A subject you know.** A party and the channels around it, a movement in one city, the media of a region. Knowing the subject matters more than any setting: in step 2 it is you who decides which channels belong to it.

> The pictures on this page come from an invented project, *Valmora local politics*: three organisations of an imaginary city, and its local news channels.

---

## The four steps

```
1. Find channels  →  2. Organize  →  3. Collect messages  →  4. Generate the map
```

Steps 1, 3 and 4 are each a card of the **Operations** page: you press **Run** and watch the log. Step 2 is the one where you do the thinking, and it is done in **Manage**.

<figure>
<img src="../webapp_engine/static/screenshot_22.jpg" alt="The Operations page with its four cards: Search Channels, Crawl Channels, Structural Analysis, Compare Analysis. Each has a Run button.">
<figcaption><em>The Operations page. <strong>Search Channels</strong> is step 1, <strong>Crawl Channels</strong> step 3, <strong>Structural Analysis</strong> step 4. <strong>Compare Analysis</strong> is for later, when you have two maps.</em></figcaption>
</figure>
<br>

**Keep the first project small.** Twenty to forty channels are enough to see how everything works, and the time step 3 takes grows with how much your channels have posted. You can add channels to the same project at any time.

---

## Step 1 — Find channels

**Add keywords.** Click **Manage** (top right), then **Search Terms**. Type a word or two that the channels you are after carry in their name or description — an organisation, a place, a slogan — and press Enter. Add a few.

<figure>
<img src="../webapp_engine/static/screenshot_23.jpg" alt="Manage, Search Terms: a box to type a new term, an Add button, and the list of the four terms added so far.">
<figcaption><em>Manage → Search Terms, with four keywords.</em></figcaption>
</figure>
<br>

**Search.** Click **Operations** in the top bar and press **Run** on the **Search Channels** card. The badge on the card turns to *running*, the log under it says what is happening, and the badge ends on *done*.

> **The first time Pulpit talks to Telegram**, Telegram sends a login code to your Telegram app. Go to the terminal window where Pulpit is running, type the code and press Enter. If your account has two-step verification, your password is asked for in the same place. This happens once.

**Look at what came back.** Click **Manage** → **Channels**: every channel found is listed, marked *unassigned*. Telegram's search looks at channel names and descriptions, not at what the channels post, so expect to try several keywords, and use the language the channels write in.

> **You already know the channels?** You can skip the keywords: open **Options** on the Search Channels card and paste the channels' links or @usernames into **Add channels**, one per line. See [Workflow § Adding specific channels directly](workflow.md#adding-specific-channels-directly).

---

## Step 2 — Organize

Here you tell Pulpit which of the channels belong to your study, and what each of them is. You do it with **labels**.

**Create your labels.** Click **Manage** → **Labels**. A group called *Organization* is already there. Click **Add label** on its row, give the label a name and a colour, tick **In target**, and press **Save**. Make a label for each organisation, camp or kind of channel you want to tell apart: three or four are plenty to begin with.

*In target* means *part of my study*. Only the channels that hold an in-target label are collected in step 3 and drawn in step 4.

<figure>
<img src="../webapp_engine/static/screenshot_24.jpg" alt="Manage, Labels: the Organization group with five labels. Four are ticked In target; the fifth, Unrelated, is not.">
<figcaption><em>The labels of the example. <strong>Unrelated</strong> is not in target: a channel given that label stays out of the study, and you can see that you have already looked at it.</em></figcaption>
</figure>
<br>

**Label the channels.** Go back to **Manage** → **Channels**. Tick the channels that belong together; a bar appears above the list. Choose their label next to **Assign label** and press **Apply**. Do the same for each label.

Not sure what a channel is? Its @username is under its name: look it up in your Telegram app.

<figure>
<img src="../webapp_engine/static/screenshot_25.jpg" alt="Manage, Channels: six channels ticked, and above the list a bar reading 6 selected, Assign label, with a menu of labels and an Apply button.">
<figcaption><em>Six channels ticked, about to be given a label. The channels further down already have theirs.</em></figcaption>
</figure>
<br>

A channel you leave *unassigned* is simply left out.

---

## Step 3 — Collect messages

Click **Operations** and press **Run** on the **Crawl Channels** card. Leave its options as they are.

Pulpit now downloads what your in-target channels have posted, and notes every time one of them forwards a post of another channel or mentions it. Those forwards and mentions are the lines of your map.

**This is the slow step.** Pulpit waits a second before each request, so as not to press on Telegram, and it downloads the channels' pictures as well. How long it takes follows how much your channels have posted: minutes for a handful of young channels, hours for dozens of channels with years of daily posts. You do not have to watch it:

- The log says which channel it is on, and how many there are.
- Tick **Notify me when the run ends** under the buttons and leave the page open in a tab: your browser tells you when it is over.
- **Request pause** stops the run at the next safe point, to be resumed later. A run that is interrupted keeps what it had finished, and the next one goes on from there.
- Keep the terminal window open: closing it stops Pulpit.

When the badge reads *done*, the last lines of the log say where the time went.

---

## Step 4 — Generate the map

Still in **Operations**, press **Run** on the **Structural Analysis** card. Its options, as they are, give you the interactive map and the tables. With a few dozen channels it takes less than a minute.

Each run of this step writes a new *export*: a folder holding the map, the tables and a record of the options used. You can make as many as you like and keep them side by side. An export is named after the date and time unless you give it a name: open **Options** and type one in **Export name** before pressing Run.

<figure>
<img src="../webapp_engine/static/screenshot_26.jpg" alt="The Structural Analysis card after a run: the badge reads done, and the log lists what was written and ends with the word Done.">
<figcaption><em>A finished analysis: the badge reads <strong>done</strong> and the log ends with <strong>Done.</strong></em></figcaption>
</figure>
<br>

---

## Open your map

Click **Analysis** in the top bar. Your export is listed there with the number of its channels (*nodes*) and of the ties between them (*edges*). Click its name: the page that opens is the front page of the export, with a card for each thing it holds. Press **Open** on **Structural map**.

<figure>
<img src="../webapp_engine/static/screenshot_27.jpg" alt="The front page of an export: its title, the number of channels and ties, the period covered, and a card for the Structural map with an Open button.">
<figcaption><em>The front page of an export. Each card opens a page; <strong>Method</strong> leads to the documentation of what the page shows.</em></figcaption>
</figure>
<br>

---

## Read the map

<figure>
<img src="../webapp_engine/static/screenshot_28.jpg" alt="The map of the example: three clusters of dots in three colours, each around one large dot, and a fourth small cluster in the middle with lines to all three.">
<figcaption><em>The map of the example. Each organisation gathers around its official channel; the local news channels, in the middle, are cited by all three.</em></figcaption>
</figure>
<br>

- **Each dot is a channel.** The bigger the dot, the more the other channels of your project forward and mention it.
- **Each line is a citation.** One of the two channels forwarded a post of the other, or mentioned it.
- **Channels that cite each other sit close together**, so groups show up as clusters.
- **Colours are the communities Pulpit found** by looking at the citations alone, without your labels. Where they match your labels, the groups you named do talk mostly among themselves. Where they do not, you have found something to look into.

Click a channel, or find it with **Search**, to see its figures and its neighbours. *Cited by* lists the channels that forward or mention it, *Cites* the ones it forwards or mentions, *Mutual ties* those where it goes both ways.

<figure>
<img src="../webapp_engine/static/screenshot_29.jpg" alt="The same map with one channel selected: the channels it has ties with stay lit, the others fade, and a panel on the right shows its subscribers, messages, scores and the list of channels that cite it.">
<figcaption><em>A channel selected: its neighbours stay lit, and the panel lists who cites it.</em></figcaption>
</figure>
<br>

**Options** changes what the size of the dots shows, the layout and, under *Styles*, the theme and the names displayed. Back on the front page of the export, **Channels** opens a table with one row per channel and one column per score, which you can sort.

---

## What comes next

A first map is for looking. Before you quote a number from it, read [Before you rely on the numbers](workflow.md#before-you-rely-on-the-numbers).

- **Colour the map by your own labels.** In step 4, open **Options** and move *Organization* to *Selected* under **Label groups**. The map's Options then offer a **Colour by** menu.
- **Make the project bigger.** Add keywords or channels and go through the steps again: a new crawl fetches only what is new. [Workflow](workflow.md) describes every option of every step.
- **Understand the scores.** [Network measures](network-measures.md) explains each figure of the channel table, and [Community detection](community-detection.md) how the groups are found.
- **Ask about it.** Open the export's folder in an AI assistant that reads files, and ask in plain words: every export carries a guide that tells it where the answers are and how to read them. What it reads goes to the company that runs it: see [Export formats § Asking an AI assistant](export-formats.md#agentsmd--asking-an-ai-assistant-about-an-export).
- **Share it.** An export is a folder of web pages, `exports/<name>/` inside your Pulpit folder. Copy it to a colleague or to a web server: see [Export formats § Publishing an export](export-formats.md#publishing-an-export).
- **See what else there is**: how the network changed over time, who replaced a channel that closed, which channels move in step. The [documentation index](README.md) lists every page by what you want to do.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
