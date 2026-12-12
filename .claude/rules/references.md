---
paths:
  - "crawler/reference_resolver.py"
  - "crawler/mention_backfill.py"
  - "crawler/management/commands/backfill_mentions.py"
---

# Resolving mentions to channels

**`crawler/reference_resolver.py`** — Resolves mentions (`t.me/` links and `@handles`) to `Channel` records. `message_references` (text links via `extract_text_references` + link-entity URLs via `reference_from_url` + `extract_text_mentions`) is the single parser, behind `ChannelCrawler._named_references` too; `Message.get_telegram_references` and the about-text mining read t.me links only. The link side strips query/fragment, skips `s/`/`boost/` prefixes and the reserved paths in `SKIPPABLE_REFERENCES`. An @handle travels as `"@handle"` (`MENTION_PREFIX`; plain when the post also links it), in `missing_references` too, and differs from a link twice: `_resolve_one` drops people (bots kept; nothing about a person is stored) and `is_signature` drops the post's own channel and its forward source, which would otherwise make every signed original post a citing message (the PARTIAL_REFERENCES denominator). Final answers are cached per run (`_answers`). Stored rows answer to their `username` and their `extra_usernames` (`Channel.objects.holding_handle`, `Channel.handles_of`): a channel holding several handles has no username, and the resolver keeps the list (`Channel.set_extra_usernames`) of any channel it looks up — or, for one that comes with no handle at all (a `ChannelForbidden`), the handle it looked up. A handle resolving to a Telegram `User` is stored as a user-account row (`is_user_account=True`, plus `is_bot` from `User.bot` — `channel_type` "bot"), never as a CHANNEL.

**`crawler/mention_backfill.py`** — `backfill_mentions [--dry-run] [--resolve [--limit N]]`: the @handles of posts stored before the crawler read them, from their text, in-target in-period posts only (`channel_cutoff_q()` — the other millions of stored posts hold ~35k unknown handles nothing reads). `plan_backfill` (read-only) → `apply_plan` (known handles become references, unknown ones are queued as `"@handle"` in `missing_references`; no Telegram) → `look_up_handles` (`--resolve`: once per handle, most used first, settled as it goes — references, or `"!@handle"` for nothing there / a person — stopping at a flood wait). Repeatable. Run *Refresh degrees* afterwards.
