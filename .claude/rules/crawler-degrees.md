---
paths:
  - "crawler/degrees.py"
---

# Stored in- and out-degrees

**`crawler/degrees.py`** — The stored `Channel.in_degree` / `out_degree` (`crawl_channels --in-degrees` / `--out-degrees`, panel *Refresh degrees*): distinct citing / cited **channels**, not messages, over alive in-period forwards and mentions (`citation_ties`, self-citations out). A citer counts whatever its state — lost, private, any channel type — because `in_degree` is the graph builder's dead-leaf gate (`DEAD_LEAF_MIN_CITING_CHANNELS`) and `build_graph` applies `--channel-types` / `--include-lost` / `--include-private` afterwards. `degree_updates` computes the batches (the command writes them with progress); `refresh_degrees()` does both silently (tests).
