"""What Telegram only ever shows as it is now, kept as it was seen at each crawl.

Telegram keeps no history of a channel's title, handle, description, restrictions or settings, of
the channels it lists as similar, of a post's earlier text, or of when a channel or a post went
away. Each table here holds one of those as a run of observations: a row is a value and the first
and last time the crawler saw it, so a value that does not change costs one row however often it
is checked, and a change is dated between the ``last_seen`` of one row and the ``first_seen`` of
the next. The rows are written by ``crawler.history``; nothing here is read by the graph pipeline.

``WaybackLookup`` is of another kind: not what Telegram showed, but where a public archive keeps a
copy of what Telegram no longer shows (``crawler.wayback``).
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


class MessageFirstCounts(models.Model):
    """A post's views, shares and reactions as first read, kept when a refresh replaces them.

    ``Message`` holds the counts of the last reading alone. With the first beside it, the post has been
    read at two ages, which is what tells how long its counts keep growing. Only a post first read while
    its counts could still grow has a row (``crawler.history.FIRST_COUNTS_MAX_AGE``), and the row is
    never rewritten: ``read_at`` is the reading before the first refresh this version saw.
    """

    message = models.OneToOneField(
        "webapp.Message", on_delete=models.CASCADE, primary_key=True, related_name="first_counts"
    )
    read_at = models.DateTimeField()
    views = models.PositiveBigIntegerField(null=True, blank=True)
    forwards = models.PositiveBigIntegerField(null=True, blank=True)
    reactions = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name_plural = "message first counts"

    def __str__(self) -> str:
        return f"Counts of message {self.message_id} read {self.read_at:%Y-%m-%d}"


class WaybackLookup(models.Model):
    """What the Wayback Machine answered for the address of a lost post, or of a lost channel.

    One row per address asked: a post's (``t.me/<handle>/<id>``), or, with no ``message``, a
    channel's page (``t.me/<handle>``) or its preview (``t.me/s/<handle>``). ``captured_at`` and
    ``capture_url`` are those of the capture kept, the one the archive took while Telegram still
    served the post or the channel as far as the crawls can tell; both are empty when it holds
    none, and the row then only dates the question (``searched_at``), so that it is not asked at
    every run. A capture is known by its address and its date: nothing of its content is read.
    """

    POST = "post"
    PAGE = "page"
    PREVIEW = "preview"
    KIND_CHOICES: ClassVar[list[tuple[str, str]]] = [
        (POST, "Post"),
        (PAGE, "Channel page"),
        (PREVIEW, "Channel preview"),
    ]

    channel = models.ForeignKey("webapp.Channel", on_delete=models.CASCADE, related_name="wayback_lookups")
    message = models.ForeignKey(
        "webapp.Message", on_delete=models.CASCADE, null=True, blank=True, related_name="wayback_lookups"
    )
    kind = models.CharField(max_length=8, choices=KIND_CHOICES)
    address = models.CharField(max_length=300)
    searched_at = models.DateTimeField()
    captured_at = models.DateTimeField(null=True, blank=True)
    capture_url = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["channel_id", "kind", "id"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["message"], condition=models.Q(message__isnull=False), name="webapp_wayback_message_unique"
            ),
            models.UniqueConstraint(
                fields=["channel", "kind"],
                condition=models.Q(message__isnull=True),
                name="webapp_wayback_channel_kind_unique",
            ),
        ]

    def __str__(self) -> str:
        found = f"captured {self.captured_at:%Y-%m-%d}" if self.captured_at else "no capture"
        return f"{self.address}: {found}"
