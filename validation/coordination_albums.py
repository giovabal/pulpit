#!/usr/bin/env python3
"""What reading an album as one origin changes in the coordination layer, on the project's own corpus.

Backs docs/coordination-analysis.md § How ties are built: the album rule.

Telegram stores an album as one message for each picture or video, each with a post id of its own, and a forward
of the album as as many forwards, kept together in one album of the forwarding channel. Two channels that forward
the same album of three pictures once have then forwarded three origin posts within seconds of each other: counted
message by message, that is three shared origins, the default of ``--coordination-min-events``. The coordination
layer therefore reads the origin posts a channel forwarded in one album as one origin
(``network.coordination.ALBUM_RULE``).

The script reads three things:

* how many forwards are part of an album of the forwarding channel;
* whether the album of the forwarding channel is the album of the origin channel: for the forwarded albums whose
  origin posts are all stored, whether those posts are one album there too;
* the ties of the layer at its default window and threshold, an album read as one origin and picture by picture.

    python validation/coordination_albums.py            # under a minute on 400 channels
    python validation/coordination_albums.py --albums 500

Read on a real corpus of 395 channels and 3,001,004 forwards: 22% of the forwards were part of an album; of the
first 4,000 forwarded albums, 3,696 had every origin post stored and 3,695 of those were one album at the origin,
none a set of separate posts; picture by picture the layer had 1,216 ties among 204 channels, with an album as one
origin 948 among 175 — 268 ties, 22%, rested on albums alone — and the ties that stayed weighed 43% less (median 11
shared origins against 6).

The figures are those of the corpus the script is run on. It reads the database (forwards: channel ids, post ids,
album ids and dates, nothing else) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import collections
import statistics

import _setup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--albums", type=int, default=4000, help="forwarded albums checked against the origin's own")
    args = parser.parse_args()

    _setup.project()
    from network.coordination import compute_coordination
    from webapp.models import Channel, Message

    forwards = Message.objects.filter(forwarded_from__isnull=False)
    total = forwards.count()
    if not total:
        print("No forward in the database.")
        return
    in_album = forwards.filter(grouped_id__isnull=False)
    print(f"Forwards: {total:,}; part of an album of the forwarding channel: {in_album.count() / total:.0%}")

    albums: dict[tuple[int, int], list[tuple[int, int | None]]] = collections.defaultdict(list)
    rows = in_album.values_list("channel_id", "grouped_id", "forwarded_from_id", "fwd_from_channel_post")
    for channel_id, album, source, post in rows.iterator(chunk_size=20000):
        albums[(channel_id, album)].append((source, post))
    several = {key: items for key, items in albums.items() if len(items) > 1}
    one_source = sum(1 for items in several.values() if len({source for source, _ in items}) == 1)
    print(f"Forwarded albums of two forwards or more: {len(several):,}; from one origin channel: {one_source:,}")

    stored = one_album = separate = 0
    for items in list(several.values())[: args.albums]:
        sources = {source for source, _ in items}
        posts = [post for _, post in items if post is not None]
        if len(sources) != 1 or len(posts) < 2:
            continue
        at_origin = list(
            Message.objects.filter(channel_id=next(iter(sources)), telegram_id__in=posts).values_list(
                "grouped_id", flat=True
            )
        )
        if len(at_origin) != len(posts):
            continue
        stored += 1
        ids = set(at_origin)
        one_album += len(ids) == 1 and None not in ids
        separate += ids == {None}
    print(
        f"Of the first {min(args.albums, len(several)):,}, with every origin post stored: {stored:,}; "
        f"one album at the origin: {one_album:,}; separate posts there: {separate:,}"
    )

    channel_ids = list(Channel.objects.in_target().values_list("pk", flat=True))
    by_picture = {(a, b): n for a, b, n in compute_coordination(channel_ids, albums=False).edges}
    by_album = {(a, b): n for a, b, n in compute_coordination(channel_ids).edges}
    kept = [pair for pair in by_picture if pair in by_album]
    print(f"\nCoordination ties over {len(channel_ids)} in-target channels, default window and threshold")
    print(f"{'':28}{'ties':>8}{'channels':>10}")
    for name, ties in (("picture by picture", by_picture), ("an album as one origin", by_album)):
        print(f"{name:28}{len(ties):>8,}{len({channel for pair in ties for channel in pair}):>10,}")
    if by_picture:
        print(
            f"Ties that rested on albums alone: {len(by_picture) - len(kept):,} ({1 - len(kept) / len(by_picture):.0%})"
        )
    if kept:
        before, after = [by_picture[pair] for pair in kept], [by_album[pair] for pair in kept]
        print(
            f"Shared origins of the ties that stay: {1 - sum(after) / sum(before):.0%} fewer "
            f"(median {statistics.median(before):g} against {statistics.median(after):g})"
        )


if __name__ == "__main__":
    main()
