---
paths:
  - "crawler/commenting_channels.py"
  - "crawler/management/commands/store_commenting_channels.py"
---

# Channels commenting as themselves

**`crawler/commenting_channels.py`** — Channels commenting as themselves (a reply's marked `sender_id`, not the post's own channel nor its `linked_chat_id`) get a `Channel` row (no marker: they are ordinary rows). At fetch time `fetch_channel_replies` passes each `Channel` / `ChannelForbidden` sender entity to `store_reply_sender(sender, commented_on)` (forbidden → `is_private`; once per id per run, no extra API call). The backfill `recover_commenting_channels` (command `store_commenting_channels [--dry-run]`) makes a placeholder per `unknown_commenting_channels()` id from the reply name + the Telethon session's `entities` cache (`cached_entities`: access hash, last handle), then `ChannelCrawler.resolve_channel_or_classify` → live (refreshed, `set_more_channel_details`) / private / lost (a `user_account` verdict is an id-space collision → lost); a placeholder left without a verdict (flood wait) is deleted so the next run retries it; ids a user-account row holds are skipped. Crawl- and graph-neutral: not in the crawl scope, and a comment is not a citation.
