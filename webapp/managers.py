from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Exists, OuterRef, Q

from webapp.utils.channel_types import channel_type_filter


class ChannelQuerySet(models.QuerySet["Channel"]):
    def in_target(self) -> ChannelQuerySet:
        """Channels holding at least one in-target label (any period)."""
        from webapp.models import ChannelLabel

        has_in_target = ChannelLabel.objects.filter(channel=OuterRef("pk"), label__is_in_target=True)
        return (
            self.filter(Exists(has_in_target))
            .filter(channel_type_filter(settings.DEFAULT_CHANNEL_TYPES))
            .exclude(is_private=True)
            .exclude(is_lost=True)
        )

    def environment(self, depth: int | None = None) -> ChannelQuerySet:
        """The channels of the environment: reached by ``crawl_channels --environment`` (within ``depth``
        citation hops, any distance when it is ``None``) and holding no in-target label over any period.

        ``Channel.environment_depth`` is the distance the crawler stamped, and it is never cleared. A channel
        that is labelled in target afterwards is a monitored channel, whatever its stamp — in target always
        wins — so it is no environment channel here, for the graph as for the pages
        (:attr:`Channel.environment_level` says the same of one channel).
        """
        from webapp.models import ChannelLabel

        in_target = ChannelLabel.objects.filter(channel=OuterRef("pk"), label__is_in_target=True)
        stamped = self.filter(environment_depth__isnull=False)
        if depth is not None:
            stamped = stamped.filter(environment_depth__lte=depth)
        return stamped.filter(~Exists(in_target))

    def in_container_label(self, voice) -> ChannelQuerySet:
        """Channels holding any child label of ``voice`` (a container-group label).

        Container labels are purely structural — never linked to channels
        directly — so the scope is exactly the channels of the labels assigned
        under the voice (one hop — child links are not followed transitively).
        "Any period" semantics, matching :meth:`in_target`: a channel counts as
        e.g. "Europe" if any of its label periods carries a Europe-assigned label.
        """
        from webapp.models import ChannelLabel

        holds_child = ChannelLabel.objects.filter(channel=OuterRef("pk"), label__parent_links__parent=voice)
        return self.filter(Exists(holds_child))

    def in_label(self, label) -> ChannelQuerySet:
        """Channels in the scope *label* names: the holders of its child labels for a container-group
        label (:meth:`in_container_label`), its own holders otherwise. "Any period" semantics too."""
        from webapp.models import ChannelLabel

        if label.group.is_container:
            return self.in_container_label(label)
        return self.filter(Exists(ChannelLabel.objects.filter(channel=OuterRef("pk"), label=label)))

    def holding_handle(self, handle: str) -> ChannelQuerySet:
        """Rows answering to *handle*, ignoring case: as their ``username`` or among their ``extra_usernames``.

        A channel holding several handles has no username at all — Telegram lists them all in ``usernames``
        instead — so the username alone misses it. The JSON list is matched on its text, quotes included.
        """
        return self.filter(Q(username__iexact=handle) | Q(extra_usernames__icontains=f'"{handle}"'))

    def with_a_handle(self) -> ChannelQuerySet:
        """Rows holding a username or extra usernames (``Channel.handles_of`` reads them)."""
        return self.exclude(username="", extra_usernames__isnull=True)


class ChannelManager(models.Manager["Channel"]):
    def get_queryset(self) -> ChannelQuerySet:
        return ChannelQuerySet(self.model, using=self._db)

    def in_target(self) -> ChannelQuerySet:
        return self.get_queryset().in_target()

    def environment(self, depth: int | None = None) -> ChannelQuerySet:
        return self.get_queryset().environment(depth)

    def holding_handle(self, handle: str) -> ChannelQuerySet:
        return self.get_queryset().holding_handle(handle)

    def with_a_handle(self) -> ChannelQuerySet:
        return self.get_queryset().with_a_handle()


class MessageQuerySet(models.QuerySet["Message"]):
    def alive(self) -> MessageQuerySet:
        """Exclude messages that no longer exist on Telegram."""
        return self.filter(is_lost=False)


class MessageManager(models.Manager["Message"]):
    def get_queryset(self) -> MessageQuerySet:
        return MessageQuerySet(self.model, using=self._db)

    def alive(self) -> MessageQuerySet:
        return self.get_queryset().alive()
