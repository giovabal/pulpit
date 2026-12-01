"""What Telegram only ever shows as it is now, kept as it was seen at each crawl.

Telegram keeps no history of a channel's title, handle, description, restrictions or settings, of
the channels it lists as similar, of a post's earlier text, or of when a channel or a post went
away. Each table here holds one of those as a run of observations: a row is a value and the first
and last time the crawler saw it, so a value that does not change costs one row however often it
is checked, and a change is dated between the ``last_seen`` of one row and the ``first_seen`` of
the next. The rows are written by ``crawler.history``; nothing here is read by the graph pipeline.
"""

from typing import ClassVar

from django.db import models


class ChannelState(models.Model):
    """A channel as Telegram showed it from ``first_seen`` to ``last_seen``.

    ``status`` says whether the channel answered: a row for a private or lost channel repeats the
    other fields as they were last seen, since nothing of them can be read any more. A channel's
    first row dates the start of the recording, not of the state it describes.
    """

    ALIVE = "alive"
    PRIVATE = "private"
    LOST = "lost"
    STATUS_CHOICES: ClassVar[list[tuple[str, str]]] = [(ALIVE, "Alive"), (PRIVATE, "Private"), (LOST, "Lost")]

    channel = models.ForeignKey("webapp.Channel", on_delete=models.CASCADE, related_name="states")
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default=ALIVE)
    title = models.CharField(max_length=255, blank=True)
    username = models.CharField(max_length=255, blank=True)
    extra_usernames = models.JSONField(null=True, blank=True)
    about = models.TextField(blank=True)
    verified = models.BooleanField(default=False)
    scam = models.BooleanField(default=False)
    fake = models.BooleanField(default=False)
    restricted = models.BooleanField(default=False)
    restriction_reason = models.JSONField(null=True, blank=True)
    noforwards = models.BooleanField(default=False)
    linked_chat_id = models.BigIntegerField(null=True, blank=True)
    message_ttl = models.PositiveIntegerField(null=True, blank=True)
    available_min_id = models.PositiveBigIntegerField(null=True, blank=True)
    pinned_msg_id = models.PositiveBigIntegerField(null=True, blank=True)
    level = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["channel_id", "first_seen", "id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["channel", "first_seen"], name="webapp_chstate_chan_seen_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel_id}: {self.status} {self.first_seen:%Y-%m-%d} → {self.last_seen:%Y-%m-%d}"


class ChannelSubscriberCount(models.Model):
    """A channel's subscriber count as Telegram gave it from ``first_seen`` to ``last_seen``."""

    channel = models.ForeignKey("webapp.Channel", on_delete=models.CASCADE, related_name="subscriber_counts")
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    count = models.PositiveBigIntegerField()

    class Meta:
        ordering: ClassVar[list[str]] = ["channel_id", "first_seen", "id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["channel", "first_seen"], name="webapp_chsubs_chan_seen_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel_id}: {self.count} {self.first_seen:%Y-%m-%d} → {self.last_seen:%Y-%m-%d}"


class SimilarChannelList(models.Model):
    """The channels Telegram listed as similar to ``channel``, in its order, from ``first_seen`` to ``last_seen``.

    ``similar_ids`` holds Telegram ids, each of a stored ``Channel`` row; ``total`` is how many
    Telegram says there are, more than the list holds when the account is shown only its head.
    """

    channel = models.ForeignKey("webapp.Channel", on_delete=models.CASCADE, related_name="similar_lists")
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    total = models.PositiveIntegerField(default=0)
    similar_ids = models.JSONField(default=list)

    class Meta:
        ordering: ClassVar[list[str]] = ["channel_id", "first_seen", "id"]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["channel", "first_seen"], name="webapp_similar_chan_seen_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel_id}: {len(self.similar_ids)} similar, {self.first_seen:%Y-%m-%d}"


class MessageVersion(models.Model):
    """One text a post was seen with, for the posts seen with more than one.

    A post has no row until Telegram serves a text that differs from the last one known: its first
    row is then the text as first stored (``seen_at`` = when the message was stored), followed by
    one row per later text, each dated by the crawl that first saw it. ``edit_date`` is Telegram's
    own, which other changes than an edit also move. ``Message.message`` is not this history's
    business: the crawler writes it as it always did.
    """

    message = models.ForeignKey("webapp.Message", on_delete=models.CASCADE, related_name="versions")
    seen_at = models.DateTimeField()
    text = models.TextField(blank=True)
    link_urls = models.JSONField(null=True, blank=True)
    edit_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["seen_at", "id"]

    def __str__(self) -> str:
        return f"Version of message {self.message_id} seen {self.seen_at:%Y-%m-%d}"
