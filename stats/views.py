import re
from collections import Counter
from typing import Any, ClassVar

from django.db import models
from django.db.models import Avg, Count, Max, Min, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views import View

from stats import series
from stats.queries import channel_month_spine, global_month_spine, reindex_to_spine
from stats.split import LabelSplit
from webapp.models import Channel, LabelGroup, Message, MessageReaction
from webapp.utils.emoji import emoji_present

import pandas as pd

_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")


def _scoped_in_target_channels(request: HttpRequest):
    """In-target channels, restricted to the home page's ``?filter=`` label when present.

    The label is e.g. Continents → Europe or Nation → Germany (``ChannelQuerySet.in_label``).
    Unknown / absent values fall back to the full in-target set, matching
    ``Label.from_filter_param``.
    """
    from webapp.models import Label

    qs = Channel.objects.in_target()
    voice = Label.from_filter_param(request.GET.get("filter"))
    if voice is not None:
        qs = qs.in_label(voice)
    return qs


class PanelView(View):
    """One panel of the home page (``stats.series.PANELS``, found by ``url_name``) over the in-target messages of
    the page's scope: month by month for the whole scope, or, with ``?split=<label group id>``
    (``LabelGroup.from_split_param``), as ``charts`` holding one line per label (:class:`stats.split.LabelSplit`),
    one chart per reading of the panel."""

    url_name: ClassVar[str] = ""

    def plain_payload(self, panel: series.Panel, facts: series.Facts, spine: list[str]) -> dict[str, Any]:
        """The panel's lines over the whole scope: ``values``, named and joined by ``extra_lines`` when the
        panel has more than one reading; the parts of a whole as stacked ``series``."""
        flags = {"percent": True} if panel.percent else {}
        if not spine:
            return {"labels": [], "values": [], "y_label": panel.y_label}
        if panel.stacked:
            stack = [{"label": one.label, "values": one.whole(facts, spine)} for one in panel.series]
            return {"labels": spine, "series": stack, "y_label": panel.y_label, **flags}
        first, *others = panel.series
        payload = {"labels": spine, "values": first.whole(facts, spine), "y_label": panel.y_label, **flags}
        if others:
            payload["values_label"] = first.label
            payload["extra_lines"] = [{"label": other.label, "values": other.whole(facts, spine)} for other in others]
        return payload

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> JsonResponse:
        panel = series.PANELS_BY_URL[self.url_name]
        facts = series.Facts(series.Scope(_scoped_in_target_channels(request).values("pk")))
        spine = panel.months(global_month_spine())
        group = LabelGroup.from_split_param(request.GET.get("split"))
        if group is None:
            return JsonResponse(self.plain_payload(panel, facts, spine))
        y_label = panel.split_y_label or panel.y_label
        if not spine:
            return JsonResponse({"labels": [], "values": [], "y_label": y_label})
        charts = series.split_charts(panel, facts, LabelSplit(facts.by_day, group, spine))
        payload = {"labels": spine, "y_label": y_label, "split": group.name, "charts": charts}
        return JsonResponse({**payload, "percent": True} if panel.percent else payload)


_PanelView = PanelView


class MessagesHistoryDataView(_PanelView):
    url_name = "messages-history-data"


class ActiveChannelsHistoryDataView(_PanelView):
    url_name = "active-channels-history-data"


class ForwardsHistoryDataView(_PanelView):
    url_name = "forwards-history-data"


class ViewsHistoryDataView(_PanelView):
    url_name = "views-history-data"


class AvgInvolvementHistoryDataView(_PanelView):
    """Views per post, read two ways: the mean over all the month's posts, where channels posting a lot weigh
    more, and the median across the month's active channels of each one's own mean, where each counts once.
    Split by label, each reading has its own chart."""

    url_name = "avg-involvement-history-data"


class OwnForwardedViewsHistoryDataView(_PanelView):
    url_name = "own-forwarded-views-history-data"


class ReactionRateHistoryDataView(_PanelView):
    url_name = "reaction-rate-history-data"


class ProvisionalMonthsDataView(View):
    """The months of the page's scope whose posts' counts were read too early (``stats.series.provisional_months``),
    which the home page marks on the charts of those counts, and the dates of a refresh that settles them
    (``stats.series.refresh_dates``), which the Operations page advises."""

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> JsonResponse:
        facts = series.Facts(series.Scope(_scoped_in_target_channels(request).values("pk")))
        months = series.provisional_months(facts, global_month_spine())
        return JsonResponse(
            {
                "months": months,
                "days": series.SETTLED_AFTER_DAYS,
                "share": series.PROVISIONAL_SHARE,
                **series.refresh_dates(months, timezone.localdate()),
            }
        )


class ReactionsHistoryDataView(_PanelView):
    """Reactions: stacked by the most used emoji over the whole scope; every reaction, by label, when split."""

    url_name = "reactions-history-data"

    def plain_payload(self, panel: series.Panel, facts: series.Facts, spine: list[str]) -> dict[str, Any]:
        if not spine:
            return {"labels": [], "series": [], "y_label": panel.y_label}
        return {"labels": spine, "series": series.emoji_series(facts.scope, spine), "y_label": panel.y_label}


class _TwoLines:
    """Two lines on one axis: ``values`` under ``values_label``, plus one ``extra_lines`` entry."""

    y_label: ClassVar[str]
    values_label: ClassVar[str]
    extra_label: ClassVar[str]
    #: First month (``YYYY-MM``) the figure can exist for; earlier months are left off the chart.
    first_month: ClassVar[str] = ""

    def get_lines(
        self, messages: models.QuerySet[Message], spine: list[str]
    ) -> tuple[list[float | None], list[float | None]]:
        """Both lines over *spine*, from *messages* carrying their local ``month``."""
        raise NotImplementedError

    def two_lines_response(self, messages: models.QuerySet[Message], spine: list[str]) -> JsonResponse:
        spine = [month for month in spine if month >= self.first_month]
        if not spine:
            return JsonResponse({"labels": [], "values": [], "y_label": self.y_label})
        values, extra = self.get_lines(messages, spine)
        return JsonResponse(
            {
                "labels": spine,
                "values": values,
                "y_label": self.y_label,
                "values_label": self.values_label,
                "extra_lines": [{"label": self.extra_label, "values": extra}],
            }
        )


class _OwnForwardedViews(_TwoLines):
    """Views per post of own posts and of forwards: the median across channels of each one's mean of the kind,
    so for a single channel its own mean.

    A forward is any message with a forward header (``forward_header_q``). Messages count as in the
    mean-and-median chart, so the lines compare with it.
    """

    y_label = "views per post"
    values_label = "own posts"
    extra_label = "forwards"

    def get_lines(
        self, messages: models.QuerySet[Message], spine: list[str]
    ) -> tuple[list[float | None], list[float | None]]:
        from network.near_copies import forward_header_q

        return (
            series.channel_mean_medians(messages.filter(~forward_header_q()), spine),
            series.channel_mean_medians(messages.filter(forward_header_q()), spine),
        )


class _ReactionRate(_TwoLines):
    """Reactions per 1,000 views of own posts: of all of them together, and of the typical channel or post.

    An album is one post (``series.own_posts``). Forwards are left out, and posts with no view count cannot
    have a rate.
    """

    first_month = series.REACTIONS_FIRST_MONTH
    y_label = "reactions per 1,000 views"
    values_label = "all own posts"

    @staticmethod
    def typical_unit(post: tuple) -> Any:
        """What the median line counts once: the channel, or the post, of a ``(month, channel, post)`` key."""
        raise NotImplementedError

    def get_lines(
        self, messages: models.QuerySet[Message], spine: list[str]
    ) -> tuple[list[float | None], list[float | None]]:
        return series.reaction_rates(messages, spine, self.typical_unit)


class _ChannelTimeSeriesBase(View):
    """Per-channel monthly aggregation pipeline.

    Mirrors ``_GlobalTimeSeriesBase``: subclasses only declare ``annotate_field``,
    ``y_label``, and ``get_annotation()`` (plus optional ``extra_filters`` and
    ``post_process_value`` / ``get_queryset`` hooks for the two outliers).
    """

    annotate_field: ClassVar[str]
    y_label: ClassVar[str]
    extra_filters: ClassVar[dict[str, Any]] = {}

    def _msg_qs(self, channel: Channel, **filters):
        """Base Message queryset for a channel, restricted to its in-target periods and excluding lost."""
        from network.utils import channel_period_date_q

        qs = Message.objects.alive().filter(channel=channel, **filters)
        if channel.in_target_periods.exists():
            qs = qs.filter(channel_period_date_q(channel))
        return qs

    def get_annotation(self) -> Count | Sum | Avg:
        raise NotImplementedError

    def get_queryset(self, channel: Channel):
        """Queryset that feeds the monthly aggregation. Override for views that
        scope to in-target channels rather than the subject channel itself
        (e.g. ``ChannelForwardsReceivedHistoryView``)."""
        return self._msg_qs(channel, date__isnull=False, **self.extra_filters)

    def post_process_value(self, value: Any) -> Any:
        """Post-process each monthly value before serialising. Default: identity."""
        return value

    def extra_payload(self, channel: Channel, spine: list[str]) -> dict[str, Any]:
        """Further keys of the response (more series on the same axis)."""
        return {}

    def get_spine(self, channel: Channel) -> list[str]:
        """Month spine the data are reindexed to. Default: the channel's own posting
        span. Views whose data come from *other* channels' messages must override
        this — ``reindex_to_spine`` drops any bucket outside the spine."""
        return channel_month_spine(channel)

    def _get_monthly_data(self, channel: Channel) -> list[dict]:
        qs = (
            self.get_queryset(channel)
            .annotate(month=TruncMonth("date"))
            .values("month")
            .annotate(**{self.annotate_field: self.get_annotation()})
            .order_by("month")
        )
        return [
            {
                "month": e["month"].strftime("%Y-%m"),
                self.annotate_field: self.post_process_value(e[self.annotate_field]),
            }
            for e in qs
        ]

    def get(self, request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> JsonResponse:
        channel = get_object_or_404(Channel, pk=pk)
        spine = self.get_spine(channel)
        if not spine:
            return JsonResponse({"labels": [], "values": [], "y_label": self.y_label})
        rows = self._get_monthly_data(channel)
        df = pd.DataFrame(rows)
        df = (
            reindex_to_spine(df, spine)
            if not df.empty
            else pd.DataFrame({"month": spine, self.annotate_field: [0] * len(spine)})
        )
        return JsonResponse(
            {
                "labels": list(df["month"]),
                "values": list(df[self.annotate_field]),
                "y_label": self.y_label,
                **self.extra_payload(channel, spine),
            }
        )


class ChannelMessagesHistoryView(_ChannelTimeSeriesBase):
    annotate_field = "total_messages"
    y_label = "messages"

    def get_annotation(self) -> Count:
        return Count("id")


class ChannelViewsHistoryView(_ChannelTimeSeriesBase):
    annotate_field = "total_views"
    y_label = "views"
    extra_filters = {"views__isnull": False}

    def get_annotation(self) -> Sum:
        return Sum("views")


class ChannelForwardsHistoryView(_ChannelTimeSeriesBase):
    annotate_field = "total_forwards"
    y_label = "forwards sent"
    extra_filters = {"forwarded_from__isnull": False}

    def get_annotation(self) -> Count:
        return Count("id")


class ChannelForwardsReceivedHistoryView(_ChannelTimeSeriesBase):
    """Forwards received by this channel from in-target channels — needs a different
    base queryset (other channels' messages forwarding from us), so it overrides
    ``get_queryset`` instead of declaring ``extra_filters``."""

    annotate_field = "total_forwards_received"
    y_label = "forwards received"

    def get_queryset(self, channel: Channel):
        from network.utils import channel_cutoff_q

        in_target_pks = Channel.objects.in_target().values("pk")
        return (
            Message.objects.alive()
            .filter(channel__in=in_target_pks, forwarded_from=channel, date__isnull=False)
            .filter(channel_cutoff_q())
        )

    def get_spine(self, channel: Channel) -> list[str]:
        """Span the union of the channel's own months and the forwards' months.

        The data here are *other* channels' forwards, which can occur after the
        subject's last own post (post-closure amplification — exactly what the
        vacancy analysis studies) or when the subject has no alive posts at all;
        the default own-months spine would silently drop those buckets.
        """
        own = channel_month_spine(channel)
        agg = self.get_queryset(channel).aggregate(earliest=Min("date"), latest=Max("date"))
        if not agg["earliest"]:
            return own
        fwd_first = timezone.localtime(agg["earliest"]).strftime("%Y-%m")
        fwd_last = timezone.localtime(agg["latest"]).strftime("%Y-%m")
        start = min(own[0], fwd_first) if own else fwd_first
        end = max(own[-1], fwd_last) if own else fwd_last
        return pd.period_range(start=start, end=end, freq="M").strftime("%Y-%m").tolist()

    def get_annotation(self) -> Count:
        return Count("id")


class ChannelAvgInvolvementHistoryView(_ChannelTimeSeriesBase):
    annotate_field = "avg_involvement"
    y_label = "avg views"

    def get_annotation(self) -> Avg:
        return Avg("views", default=0)

    def post_process_value(self, value: Any) -> int:
        return round(value)

    def extra_payload(self, channel: Channel, spine: list[str]) -> dict[str, Any]:
        views = (
            self.get_queryset(channel)
            .filter(views__isnull=False)
            .annotate(month=TruncMonth("date"))
            .values_list("month", "views")
            .order_by()
        )
        return {
            "values_label": "mean of all posts",
            "extra_lines": [{"label": "median post", "values": series.medians_by_month(views, spine)}],
        }


class _ChannelTwoLinesBase(_TwoLines, _ChannelTimeSeriesBase):
    def get(self, request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> JsonResponse:
        channel = get_object_or_404(Channel, pk=pk)
        messages = self.get_queryset(channel).annotate(month=TruncMonth("date"))
        return self.two_lines_response(messages, self.get_spine(channel))


class ChannelOwnForwardedViewsHistoryView(_OwnForwardedViews, _ChannelTwoLinesBase):
    pass


class ChannelReactionRateHistoryView(_ReactionRate, _ChannelTwoLinesBase):
    extra_label = "median own post"

    @staticmethod
    def typical_unit(post: tuple) -> Any:
        return post


class ChannelCrossRefsView(_ChannelTimeSeriesBase):
    def get(self, request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> JsonResponse:
        channel = get_object_or_404(Channel, pk=pk)
        in_target_pks = Channel.objects.in_target().values("pk")

        from network.utils import channel_cutoff_q

        fwd_out = Counter(
            self._msg_qs(channel, forwarded_from__isnull=False)
            .exclude(forwarded_from=channel)
            .values_list("forwarded_from", flat=True)
        )
        ref_out = Counter(
            cpk
            for cpk in self._msg_qs(channel).values_list("references", flat=True)
            if cpk is not None and cpk != channel.pk
        )
        mentioned = fwd_out + ref_out

        fwd_in = Counter(
            Message.objects.alive()
            .filter(channel__in=in_target_pks, forwarded_from=channel)
            .filter(channel_cutoff_q())
            # Like the other three legs: the subject must not list itself.
            .exclude(channel=channel)
            .values_list("channel", flat=True)
        )
        ref_in = Counter(
            Message.objects.alive()
            .filter(channel__in=in_target_pks, references=channel)
            .filter(channel_cutoff_q())
            .exclude(channel=channel)
            .values_list("channel", flat=True)
        )
        mentioning = fwd_in + ref_in

        all_pks = [cpk for cpk in set(mentioned) | set(mentioning) if cpk is not None]
        channel_map = {
            c.pk: {"title": c.title or str(c.telegram_id), "url": c.get_absolute_url(), "telegram_url": c.telegram_url}
            for c in Channel.objects.filter(pk__in=all_pks)
        }

        def serialize(counter: Counter) -> list[dict]:
            return [
                {
                    "title": channel_map.get(cpk, {}).get("title", str(cpk)),
                    "url": channel_map.get(cpk, {}).get("url", ""),
                    "telegram_url": channel_map.get(cpk, {}).get("telegram_url", ""),
                    "count": count,
                }
                for cpk, count in counter.most_common()
                if cpk is not None
            ]

        return JsonResponse({"mentioned": serialize(mentioned), "mentioning": serialize(mentioning)})


class ChannelReactionsHistoryView(View):
    def get(self, request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> JsonResponse:
        channel = get_object_or_404(Channel, pk=pk)
        spine = channel_month_spine(channel)
        if not spine:
            return JsonResponse({"labels": [], "series": [], "y_label": "reactions"})

        from network.utils import channel_period_date_q

        period_q = channel_period_date_q(channel, "message__date") if channel.in_target_periods.exists() else None
        top_emojis_qs = MessageReaction.objects.filter(
            message__channel=channel, message__date__isnull=False, message__is_lost=False
        )
        if period_q is not None:
            top_emojis_qs = top_emojis_qs.filter(period_q)
        top_emojis_qs = top_emojis_qs.values("emoji").annotate(total=Sum("count")).order_by("-total")[:8]
        top_emojis = [r["emoji"] for r in top_emojis_qs]
        if not top_emojis:
            return JsonResponse({"labels": spine, "series": [], "y_label": "reactions"})

        monthly_qs = MessageReaction.objects.filter(
            message__channel=channel,
            message__date__isnull=False,
            message__is_lost=False,
            emoji__in=top_emojis,
        )
        if period_q is not None:
            monthly_qs = monthly_qs.filter(period_q)
        monthly = (
            monthly_qs.annotate(month=TruncMonth("message__date"))
            .values("month", "emoji")
            .annotate(total=Sum("count"))
            .order_by("month", "emoji")
        )
        rows = [{"month": r["month"].strftime("%Y-%m"), "emoji": r["emoji"], "total": r["total"]} for r in monthly]
        df = pd.DataFrame(rows)
        if not df.empty:
            pivot = df.pivot_table(index="month", columns="emoji", values="total", aggfunc="sum", fill_value=0)
            pivot = pivot.reindex(spine, fill_value=0)
            pivot = pivot.reindex(columns=top_emojis, fill_value=0)
        else:
            pivot = pd.DataFrame(0, index=spine, columns=top_emojis)
            pivot.index.name = "month"

        series = [
            {"emoji": emoji_present(emoji), "values": [int(v) for v in pivot[emoji].tolist()]} for emoji in top_emojis
        ]
        return JsonResponse({"labels": spine, "series": series, "y_label": "reactions"})


class ChannelContactInfoView(View):
    """The web sites a channel links to (``network.links``: one count per message and site, hidden links,
    buttons and previews included, t.me left out) and the e-mail addresses in its texts."""

    def get(self, request: HttpRequest, pk: int, *args: Any, **kwargs: Any) -> JsonResponse:
        from network.links import link_candidates_q, message_sites

        channel = get_object_or_404(Channel, pk=pk)
        msg_qs = Message.objects.alive().filter(channel=channel)
        if channel.in_target_periods.exists():
            from network.utils import channel_period_date_q

            msg_qs = msg_qs.filter(channel_period_date_q(channel))
        domain_counter: Counter = Counter()
        email_counter: Counter = Counter()
        for text, webpage_url, link_urls in msg_qs.filter(link_candidates_q() | Q(message__contains="@")).values_list(
            "message", "webpage_url", "link_urls"
        ):
            domain_counter.update(message_sites(text, webpage_url, link_urls))
            for email in _EMAIL_RE.findall(text or ""):
                email_counter[email.lower()] += 1
        return JsonResponse(
            {
                "domains": [{"domain": d, "count": c} for d, c in domain_counter.most_common()],
                "emails": [{"email": e, "count": c} for e, c in email_counter.most_common()],
            }
        )
