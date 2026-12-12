---
paths:
  - "webapp/commenters.py"
  - "webapp/models/commenter_models.py"
  - "backoffice/templates/backoffice/commenters.html"
---

# Commenter accounts

**`webapp/commenters.py`** — Commenter accounts = user accounts (`MessageReply.sender_id > 0`; negative = a channel/group posting as itself, never a commenter). Automatic flags over every stored reply (`automatic_flags`): Telegram bot (`MessageReply.sender_is_bot`, Telegram's `User.bot`, written by `fetch_channel_replies`; `None` = not captured) and bulk poster (≥ `BULK_THREAD_COMMENTS` = 100 replies under one post). `CommenterReview` (`commenter_models.py`, one row per reviewed `sender_id`, `excluded` None/True/False + `note`, deleted when back to automatic with no note; `set_review` writes only the fields sent) overrides them. Every audience figure goes through `audience_replies` (home page *unique commenters*); `commenter_rows` backs Manage → Commenters (`CommenterViewSet`, list + PATCH `decision`/`note`, invalidates the home cache).
