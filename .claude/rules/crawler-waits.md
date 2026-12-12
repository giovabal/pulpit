---
paths:
  - "crawler/waits.py"
  - "crawler/tests_waits.py"
---

# Where a crawl's time goes

**`crawler/waits.py`** — Where a crawl's time goes: the line `crawl_channels` and `search_channels` end their log with, however the run ends (`handle`'s `finally`: `Where the time went: … pacing the requests to Telegram (N waits), … waiting for Telegram's answers, … in flood waits (N) | no flood wait[, … paused], … in Pulpit's own work.`, `report(paused=PauseGate.paused_seconds)`, `None` for a run that never talked to Telegram; worded to stay plain under `_classify_line`). One process-wide `tally` (`start()` resets it). **Pacing** = `TelegramAPIClient.wait`'s sleep, inside `waits.pacing()`. **Telegram's answers** = time inside Telethon minus the flood waits it slept: every sync Telethon call runs the event loop until answered, so `watching(loop)` times `loop.run_until_complete` through an instance attribute (removed on exit; a loop that takes none reads zero) — `_connect_telegram` passes its loop, `search_channels` `client.loop`. **Flood waits**: Telethon sleeps out those ≤ `TELEGRAM_FLOOD_SLEEP_THRESHOLD` itself and says so only at INFO on `telethon.client.users` (`_fmt_flood`, seconds = second argument), so `watching` sets that logger to INFO and a filter (`_FloodSleeps`) counts the records and drops what the logger hid before; the longer ones raise, and every `sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)` (only with `TELEGRAM_IGNORE_FLOODWAIT=False`) sits in `with waits.flood_wait():` — the sleep stays the module's own name, which tests patch. Own work = the rest. `crawler/tests_waits.py` drives Telethon's real `_call` with a stand-in sender: a Telethon upgrade that words the sleep differently fails there. Nothing here may stop a crawl.
