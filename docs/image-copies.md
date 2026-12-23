# Image copies

*Who re-posts whose pictures without forwarding them?*

A movement that organises through images — chapter posters, training photos, banners from a shared "propaganda kit" — spreads much of its content by **re-uploading** it: a channel saves the picture and posts it again as its own. Telegram records no forward header, so the citation graph never sees the borrowing. Pulpit can find these re-posts by comparing the stored pictures, and read each one as a citation of the earliest post that showed the image.

Two steps: **fingerprint** the stored pictures (once, then incrementally), and **detect** the copies at export time.

---

## 1. Fingerprints

```bash
python manage.py hash_media             # every stored picture not fingerprinted yet
python manage.py hash_media --limit 500 # at most 500 files
python manage.py hash_media --rehash    # all of them again
```

…or tick **Index → Hash stored images** on the Crawl card (`crawl_channels --hash-images`), which runs the same step after each crawl. Each stored picture file — one per Telegram photo id, so a forward shares its source's fingerprint — gets two 64-bit perceptual hashes (`webapp.models.ImageFingerprint`):

- **pHash**, a DCT hash after Zauner (2010): the image reduced to 32 × 32 grayscale, its 2-D discrete cosine transform, and the 8 × 8 lowest frequencies (the DC term left out) compared with their median. Zauner's own version smooths the image first (a 7 × 7 mean filter) and takes 64 coefficients, the 8 × 8 block that starts one row and one column further and so leaves out the lowest frequency along each axis; Pulpit's takes the first 8 × 8 block less its first term, 63 coefficients and one constant bit. Exactly 31 bits are therefore set in every fingerprint, and the distance between two is always an **even** number, from 0 to 62 (a distance of 7 acts as 6). Its hashes are not interchangeable with the pHash library's. Robust to re-encoding, resizing and mild colour or contrast changes; this is the hash the matching uses.
- **dHash**: a 9 × 8 gradient-sign hash, kept for audits.

A near-uniform image (a blank, a flat colour) gets no fingerprint — its bits are noise and it would match every other flat image — and neither does an unreadable file. Nor does an image whose frequencies tie at their median: one that varies along one axis only (horizontal or vertical bands, a two-colour split, a flag of flat stripes) has most of them at zero, would set a few bits where a picture sets 31, and two such images lay a bit or two apart without showing the same thing. This rule is Pulpit's own; the thesis does not treat the case. A picture without a fingerprint still matches by photo id. Fingerprints stored until 0.32 with fewer than 31 bits set are not read, whether or not `hash_media --rehash` has run since. Hashing takes about 10 ms per picture; *Maintenance → Orphan media* also drops the fingerprints of photos no message references any more.

## 2. Detection

`--image-copy-edges` (panel: **Edge weights → Include image copies as edges**; off by default):

- **Unit = a post.** An album (one Telegram media group) is one post, however many pictures it holds, so a re-posted five-photo album counts once. A post's date is its first message's.
- **Only posts without a forward header take part.** A forward is a citation already; a forward of a picture keeps the photo id, so it never counts twice.
- **Same image** = the same Telegram photo id (a server-side re-post; distance 0), or pHashes differing in at most `--image-copy-distance` of 64 bits (default **6**; panel *Image-copy distance ≤*). Re-encoded and resized copies sit well inside 6; distinct images differ in about 32 bits. A picture not fingerprinted yet matches by photo id only.
- **Boilerplate**: an image on at least 20 % of a channel's picture posts, and on at least two of them (its logo, a banner, a watermark template), is ignored for that channel, once it has at least 5 picture posts. An image is here one Telegram photo id, not a look: a logo uploaded anew with every post has a new id each time and is never boilerplate, and its posts match one another by fingerprint instead, as self-copies.
- **Earliest origin**: each post points to the earliest post, by date then id, that shows one of its images — in any channel in scope, its own included (a *self-copy*, which follows `--self-references` like a self-forward). Origins are searched over the channels' whole in-target history; only the copy has to fall inside the date window.

Matching is exact: every pair of distinct hashes is compared (XOR and bit count, in blocks), which takes seconds for tens of thousands of pictures.

## What it changes

Each copy is one citation event copier → origin, counted under its own type (a post that copies an image and a text of the same channel, or that also links it, counts under each on the edge, and once in the denominator and in the measures):

| Where | Effect |
| :-- | :-- |
| Edges | a new raw count `weight_image_copies` beside `weight_forwards`, `weight_mentions`, `weight_copies`; every edge-weight strategy counts it, and the copying post joins the citing-message denominator of `PARTIAL_REFERENCES` unless it already cites (a mention, a text near-copy, in any message of the post: an album's caption and its first picture are often two messages) |
| Amplification | a copy received counts as a forward received |
| Content originality | a copy made counts as a non-original message (once per post, even when its text is a near-copy too) |
| Diffusion lag, uptake lag | a cross-channel copy contributes its lag (copy date − origin date): to the copier's diffusion lag, to the origin's uptake lag |
| Dominance, MRQAP, label mixing, dyadic export | follow the raw counts; `dyads/events.csv` lists each copy with type `image_copy` |
| Audit | `data/image_copies.csv` (and per timeline period): both posts, channels, dates, lag, distance, image-cluster size, self-copy flag |

## Visual originality

`VISUALORIGINALITY` (a measure; panel chip *Visual Originality*) is the share of a channel's picture posts whose images are seen first in that channel: `1 − posts copying another channel's earlier image / picture posts`, over posts without a forward header inside the window. A self-copy stays original. Empty for a channel with no such picture post. It runs the detection itself when image-copy edges are off, with the same distance and over the same channels, so the value does not depend on that switch. Read it as a proxy for *documenting one's own activity* — photographing one's own training and events — against redistributing a shared visual stock.

## Guardrails

- **A match shows the same image appeared earlier in scope, not who made it.** The origin is the first in-scope post, not the author: a meme from outside the scope is credited to whichever monitored channel posted it first. The `cluster_size` column helps: a picture shown by many posts is more likely a common meme than a copy of one channel.
- **Backup and mirror channels.** A group that keeps a backup channel ("… (Censored)", "… Uncensored") and re-posts its pictures there produces a heavy copy edge between its own two channels. On one real corpus about half of the cross-channel copies were of this kind, often months after the original (a reading of the heaviest pairs by hand: which channels are one group's is not something the data say). Look at the heaviest copy pairs in `data/image_copies.csv` and read them as one actor's internal traffic, not as diffusion between groups.
- **Crops, mirror images and text overlays** beyond the distance are missed; a heavily cropped poster is a different image to pHash. Widening the distance catches more of them and starts to match unrelated images with similar layouts (dark backgrounds, centred logos).
- **Only stored pictures count.** Videos, GIFs and stickers are not compared; pictures the crawler did not download (the *Image download* toggle) match by photo id only — a re-upload, which gets a new id, is then invisible.
- **Coverage of the hashes.** Run `hash_media` before the export; the run's `PARAMETERS.md` lists the rules, and the copies found are counted in `summary.json` (`image_copies`).

## References

- Zauner, C. (2010) *Implementation and benchmarking of perceptual image hash functions.* Master's thesis, Upper Austria University of Applied Sciences, Hagenberg. [link](https://www.phash.org/docs/pubs/thesis_zauner.pdf) — the DCT hash is in its §3.2.1.
- Zannettou, S., Caulfield, T., Blackburn, J., De Cristofaro, E., Sirivianos, M., Stringhini, G. & Suarez-Tangil, G. (2018) "On the origins of memes by means of fringe web communities." *Proceedings of the Internet Measurement Conference 2018*, 188–202. [doi:10.1145/3278532.3278550](https://doi.org/10.1145/3278532.3278550) — pHash clustering of images across communities.

---

← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md) · [Your first map](first-map.md) · [Workflow](workflow.md)

<img src="../webapp_engine/static/pulpit_logo.svg" alt="" width="80">
