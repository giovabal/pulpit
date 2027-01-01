"""Hard-coded defaults for the two `.operations-*` TOML files.

These dicts are the single source of truth. The loader merges file content on
top of them, and the writer uses them to bootstrap a fresh file when a "Save
as defaults" click happens with no existing file on disk.

When adding a new option:
    1. Add the key + default value here, under the matching section.
    2. Wire it through `webapp_engine/settings.py` (read from `_crawl` or
       `_structural` and expose under the existing Django setting name).
    3. If the Operations panel surfaces it, add an entry to
       `TASK_DEFAULT_SPECS` in `runner/views.py` so "Save as defaults"
       persists it.
"""

CRAWL_DEFAULTS: dict = {
    # Note: Telegram client tuning (session_name, connection_retries, etc.) used
    # to live in a [telegram] block here. It now lives in `.env` — these are
    # deployment infrastructure knobs, not per-run analysis options.
    "downloads": {
        "images": False,
        "video": False,
        "audio": False,
        "stickers": False,
        "other_media": False,
    },
    "scope": {
        "channel_types": ["CHANNEL"],
    },
    "channels": {
        "get_channels_info": False,
        "update_type_excluded_info": False,
        "mine_about_texts": False,
        "fetch_recommended": False,
        "retry_lost_and_private": False,
    },
    "messages": {
        "get_new_messages": False,
        "fetch_replies": False,
        "refresh_messages_stats": False,
        "fix_holes": False,
        "fix_missing_media": False,
        "retry_lost_messages": False,
        "search_wayback": False,
        "retry_references": False,
        "force_retry_unresolved_references": False,
    },
    "degrees": {
        "in_degrees": False,
        "out_degrees": False,
    },
    # Offline steps after the crawl: fingerprint the stored pictures (image copies) and rebuild the
    # outbound-link domain index (Manage → Domains).
    "index": {
        "hash_images": False,
        "domains": False,
    },
    "environment": {
        # Crawl the out-of-scope channels the in-scope ones cite (forwards + t.me/ links
        # and @handles), up to `depth` citation hops away, bounded to the in-scope
        # channels' in-target date window. Their media types are chosen separately
        # from [downloads], which only governs in-scope channels.
        "enabled": False,
        "depth": 1,
        "images": False,
        "video": False,
        "audio": False,
        "stickers": False,
        "other_media": False,
    },
}


STRUCTURAL_DEFAULTS: dict = {
    # All entries here represent a "factory empty" baseline: a bare
    # `python manage.py structural_analysis` with no flags must do nothing.
    # Tuning constants that only matter when an opt-in feature is enabled
    # (leiden resolutions, mcl inflation, vacancy windows,
    # robustness numerics, dead_leaves_color, output_dir) keep sensible
    # values — they're never consulted when no flag selects the feature
    # that needs them.
    "graph": {
        "dead_leaves_color": "#596a64",
        "community_palette": "",
        "community_palette_reversed": False,
        "output_dir": "graph",
    },
    "outputs": {
        "graph": False,
        "graph_3d": False,
        "html": False,
        "xlsx": False,
        "gexf": False,
        "graphml": False,
        "csv": False,
        "seo": False,
        # The address the export will be published at: canonical links and sitemap.xml under --seo.
        "public_url": "",
        "vertical_layout": False,
        "structural_similarity": False,
        "behavioural_equivalence": False,
        "dominance": False,
        # Dyadic regression (MRQAP) and the dyads/ export bundle for external network-modelling tools.
        "mrqap": False,
        "dyadic_export": False,
        "consensus_matrix": False,
        "draw_dead_leaves": False,
        # "none" | "year" | "quarter" | "month"; timeline_window = sliding-window length in months (0 = tumbling).
        "timeline_step": "none",
        "timeline_window": 0,
        # Interrupted time series around the recorded events (event_impact.html, data/event_impact.json).
        "event_impact": False,
        # Outbound-link layer: the sites the channels link to, by domain category (links.html, data/links.json).
        "links": False,
        # The Audience page's sections over the export's scope (audience.html, data/audience.json). On by default:
        # cheap, and skipped with a warning when no reply is in scope.
        "audience": True,
        # The home page's monthly charts and totals over the export's scope (activity.html, data/activity.json).
        # On by default: a few seconds, and skipped when no message is in scope.
        "activity": True,
    },
    "edges": {
        "weight_strategy": "",
        "include_mentions": False,
        "include_self_references": False,
        # Near-copies as edges: an original post whose text is near-identical (Jaccard resemblance
        # of word 3-shingles ≥ near_copy_threshold) to an earlier original post counts as a forward
        # of the earliest publication. Off by default; the three parameters only matter when on.
        "near_copy_edges": False,
        "near_copy_threshold": 0.8,
        "near_copy_min_tokens": 8,
        "near_copy_shingle_size": 3,
        # Image copies as edges: a picture post re-posting an earlier post's image (same Telegram photo, or
        # pHash within image_copy_distance of 64 bits) without a forward header counts as a citation of it.
        "image_copy_edges": False,
        "image_copy_distance": 6,
    },
    "scope": {
        "include_lost": False,
        "include_private": False,
        # Environment depth pre-selected in the panel's Environment dropdown: 0 = None (in-target
        # channels only), N = also the environment channels within N citation hops.
        "environment_depth": 0,
    },
    "computation": {
        "fa2_iterations": "",
        "community_distribution_threshold": 0,
        # CPM resolution is no longer stored here — since v0.25 it travels inside the per-instance
        # community-strategy token (e.g. "LEIDEN_CPM(resolution=0.05)"). Old files are upgraded by
        # loader._migrate_community_params.
        "diffusion_window": 30,
        # Dominance analysis: minimum citation events for a link to be tested / a tie to count, and
        # the number of orientation-shuffled permutations behind the hierarchy p-values.
        "dominance_min_events": 3,
        "dominance_permutations": 200,
        # MRQAP: channel relabellings per predictor behind each dyadic-regression p-value.
        "mrqap_permutations": 1000,
        # Worker processes the run's independent computations are handed to (--jobs). 0 = left to
        # Pulpit: half the processors, eight at most. It changes the time a run takes, never its results.
        "jobs": 0,
        # The backbone (--robustness-alpha, --community-backbone-alpha): what becomes of a tie one of whose ends
        # has no other tie in that direction. "keep" = always kept (Pulpit's own rule); "test" = kept only if it
        # passes the test at its other end (Serrano et al. 2009), a smaller backbone.
        "backbone_single_ties": "keep",
        # Event impact: weeks on each side of an event's week.
        "event_window_weeks": 26,
        # Outbound links: test the co-linking pairs a second time, against random channel × site graphs keeping
        # every channel's and every site's number of links exactly (minutes of processor; off by default).
        "colinking_fixed_degrees": False,
        # The saved calibration (Manage → Calibration) the form starts on, by name; "" = Pulpit's own values.
        "calibration": "",
    },
    "layouts": {
        "layouts_2d": [],
        "layouts_3d": [],
    },
    "measures": {
        # Ordered measure tokens, each carrying its own parameters where applicable, e.g.
        # ["PAGERANK", "DIFFUSIONLAG(window=60)", "MODULEROLE(basis=LEIDEN_DIRECTED)"]. A measure may
        # appear more than once with different parameters.
        "selected": [],
    },
    "communities": {
        "strategies": [],
        # LABELGROUP<id> tokens for the manual label-group partitions selected in the Operations
        # panel's own "Label groups" fieldset. Merged into --community-strategies at run time, so they
        # take part in the analysis exactly like the detected communities above.
        "label_groups": [],
        # Disparity-filter α applied to the graph before the algorithmic community detections
        # (Serrano et al. 2009). 0 = off (detection on the full graph); 0.05 is the literature
        # convention when backboning is wanted. Label-group partitions are unaffected.
        "backbone_alpha": 0.0,
    },
    "network_stats": {
        "groups": [],
    },
    "vacancy": {
        "measures": [],
        "months_before": 12,
        "months_after": 24,
        "max_candidates": 30,
        # Analyse every lost channel as a vacancy too (closed the day after its last stored message),
        # besides the recorded ones; `--vacancy-lost-channels`.
        "lost_channels": False,
    },
    "robustness": {
        # `enabled` is intentionally absent — it is derived from `bool(strategies)`
        # in settings.py. A separate file-level switch would drift from the
        # strategy list, since the Operations panel has no separate enable knob.
        # `strategies` defaults to [] so the built-in defaults represent a clean
        # "nothing configured" baseline (consistent with outputs.* / scope.* defaults).
        # The bundled .operations-structural baseline supplies an opinionated list.
        "alpha": 0.05,
        "strategies": [],
        "runs": 100,
        "null": 20,
        # Null model for the z-score/empirical-p: "configuration" (degree+strength)
        # or "reciprocal" (also reciprocity-preserving).
        "null_model": "configuration",
        "seed": 42,
        "sample": 500,
        # Comma-free list of disparity-filter α values for the backbone-sensitivity
        # sweep (empty = skip); 0 in the list means the full graph.
        "alpha_grid": [],
        # Historical ban-replay validation (needs a year timeline + recorded closures).
        "replay": False,
    },
    "interest": {
        # Per-message structural reach (C + D). The hot layer (z-scored
        # engagement) is computed at crawl time and is not configurable here.
        "structural": False,
        "window_days": 30,
        "include_mentions": False,
    },
    "coordination": {
        # Temporal co-forwarding coordination maps: channels tied when they
        # repeatedly forward the same origin message within `window_seconds`,
        # keeping pairs with at least `min_events` distinct shared origins.
        # The two map toggles mirror outputs.graph / outputs.graph_3d
        # (coordination.html and coordination3d.html respectively).
        "map_2d": False,
        "map_3d": False,
        "window_seconds": 300,
        "min_events": 3,
        # Keep, of the pairs that met the two thresholds, the ties of their
        # disparity-filter backbone at this α. 0 = off (every such pair is a tie).
        "backbone_alpha": 0.0,
    },
}
