from typing import Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import Count, Prefetch, QuerySet
from django.http import HttpRequest
from django.utils.html import format_html

from webapp.cache import drop_home_summary_on_commit

from .models import (
    Channel,
    ChannelLabel,
    ChannelState,
    ChannelSubscriberCount,
    CustomEmoji,
    CustomEmojiPack,
    Label,
    LabelGroup,
    Message,
    MessageFirstCounts,
    MessagePicture,
    MessageTag,
    MessageTagging,
    MessageVersion,
    Poll,
    PollAnswer,
    ProfilePicture,
    Project,
    SearchTerm,
    SimilarChannelList,
    WaybackLookup,
)


class ChannelLabelInlineFormSet(forms.BaseInlineFormSet):
    def add_fields(self, form: forms.Form, index: int | None) -> None:
        super().add_fields(form, index)
        # This formset checks overlap on the submitted timeline as a whole (clean()
        # below); flag each instance so ChannelLabel.clean() skips its per-row
        # DB-sibling check, which sees pre-save state and would reject valid
        # combined edits.
        form.instance._overlap_checked_by_formset = True

    def clean(self) -> None:
        super().clean()
        # Overlap is constrained only *within a partition group* — there a channel holds at
        # most one of the group's labels at a time. Collect the submitted periods per
        # partition group and check pairwise; non-partition groups are left unconstrained.
        per_group: dict[int, list[tuple]] = {}
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or form.cleaned_data.get("DELETE"):
                continue
            cd = form.cleaned_data
            label = cd.get("label")
            if not label:
                continue
            start, end = cd.get("start"), cd.get("end")
            if start and end and start > end:
                raise ValidationError("A period's end date must not be before its start date.")
            if not label.group.is_partition:
                continue
            periods = per_group.setdefault(label.group_id, [])
            for prev_start, prev_end in periods:
                if ChannelLabel._overlaps(start, end, prev_start, prev_end):
                    raise ValidationError("Label periods within a partition group must not overlap.")
            periods.append((start, end))


class ChannelLabelInline(admin.TabularInline):
    model = ChannelLabel
    formset = ChannelLabelInlineFormSet
    extra = 0

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Container-group labels only contain other labels — never channels — so
        # keep them out of the dropdown (ChannelLabel.clean rejects them anyway).
        if db_field.name == "label":
            kwargs["queryset"] = Label.objects.exclude(group__is_container=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class _CountedOnTheHomePage(admin.ModelAdmin):
    """An admin whose rows the home page's cards count: a change here drops their cached figures (webapp.cache)."""

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        super().save_model(request, obj, form, change)
        drop_home_summary_on_commit()

    def delete_model(self, request: HttpRequest, obj: Any) -> None:
        super().delete_model(request, obj)
        drop_home_summary_on_commit()

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet) -> None:
        super().delete_queryset(request, queryset)
        drop_home_summary_on_commit()


@admin.register(Channel)
class ChannelAdmin(_CountedOnTheHomePage):
    date_hierarchy = "date"
    inlines = [ChannelLabelInline]
    list_display = (
        "__str__",
        "thumb",
        "in_degree",
        "out_degree",
        "participants_count",
        "messages_count",
        "date",
        "telegram_url",
        "current_org",
    )
    list_filter = (
        "channel_labels__label__is_in_target",
        "needs_review",
        "broadcast",
        "channel_labels__label",
        "environment_depth",
    )
    search_fields = ["username", "title", "about"]
    raw_id_fields = ["emoji_pack"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Channel]:
        return (
            super()
            .get_queryset(request)
            .annotate(_messages_count=Count("message_set", distinct=True))
            .prefetch_related(
                "channel_labels__label",
                Prefetch("profilepicture_set", queryset=ProfilePicture.objects.order_by("-date")),
            )
        )

    @admin.display(description="Org (now)")
    def current_org(self, obj: Channel) -> str:
        org = obj.current_label
        return org.name if org else "—"

    @admin.display(description="Msg")
    def messages_count(self, obj: Channel) -> int:
        return obj._messages_count  # type: ignore[attr-defined]

    @admin.display(description="Link")
    def telegram_url(self, obj: Channel) -> str:
        return format_html(
            "<a href='{}' target='_blank'>{}</a>",
            obj.telegram_url,
            obj.username,
        )

    @admin.display(description="Img")
    def thumb(self, obj: Channel) -> str:
        pic = next(iter(obj.profilepicture_set.all()), None)
        # display_url returns the static thumbnail for video avatars (or empty
        # when none was captured) so the admin list never renders an mp4 file
        # inside an <img> tag.
        src = pic.display_url if pic else ""
        if not src:
            return ""
        return format_html("<img width='60' src='{}'>", src)


@admin.register(Message)
class MessageAdmin(_CountedOnTheHomePage):
    date_hierarchy = "date"
    list_display = ("__str__", "thumb", "date", "telegram_url", "short_text", "forwards", "views", "is_lost")
    list_filter = ("is_lost",)
    search_fields = ["message"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Message]:
        return (
            super()
            .get_queryset(request)
            .select_related("channel")
            .prefetch_related(Prefetch("messagepicture_set", queryset=MessagePicture.objects.order_by("-date")))
        )

    @admin.display(description="Text")
    def short_text(self, obj: Message) -> str:
        return obj.message[:100] if obj.message else ""

    @admin.display(description="Link")
    def telegram_url(self, obj: Message) -> str:
        # Message.telegram_url is already a full https:// URL — prefixing another
        # scheme would produce the unreachable href "https://https://t.me/…".
        return format_html(
            "<a href='{}' target='_blank'>{}</a>",
            obj.telegram_url,
            obj.telegram_url,
        )

    @admin.display(description="Img")
    def thumb(self, obj: Message) -> str:
        pic = next(iter(obj.messagepicture_set.all()), None)
        src = pic.picture.url if (pic and pic.picture) else ""
        if not src:
            return ""
        return format_html("<img width='60' src='{}'>", src)


@admin.register(SearchTerm)
class SearchTermAdmin(admin.ModelAdmin):
    list_display = ("word", "last_check")
    fieldsets = ((None, {"fields": ("word",)}),)


class LabelInline(admin.TabularInline):
    model = Label
    extra = 0


@admin.register(LabelGroup)
class LabelGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "color", "is_partition", "is_primary", "is_container", "label_count")
    # is_partition / is_container are edited on the change form so LabelGroup.clean() can
    # validate the switch against existing overlapping periods / child assignments
    # (list_editable would bypass it).
    list_editable = ["color"]
    inlines = [LabelInline]

    def get_queryset(self, request: HttpRequest) -> QuerySet[LabelGroup]:
        return super().get_queryset(request).annotate(_label_count=Count("labels"))

    @admin.display(description="Labels")
    def label_count(self, obj: LabelGroup) -> int:
        return obj._label_count  # type: ignore[attr-defined]


@admin.register(Label)
class LabelAdmin(admin.ModelAdmin):
    list_display = ("name", "group", "color", "is_in_target")
    list_editable = ["color", "is_in_target"]
    list_filter = ("group", "is_in_target")
    search_fields = ("name",)


class MessageTaggingInline(admin.TabularInline):
    # Tag posts from the post cards: a tagging needs its post's Telegram origin and
    # member links (webapp.models.tag_models.tag_post), which a bare admin row lacks.
    model = MessageTagging
    extra = 0
    fields = ("message", "origin_channel_tid", "origin_post_tid", "note", "tagged_by")
    readonly_fields = ("message", "origin_channel_tid", "origin_post_tid", "tagged_by")

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        return False


@admin.register(MessageTag)
class MessageTagAdmin(admin.ModelAdmin):
    # Manage → Tags is the tree editor; here a tag's parent is a plain field
    # (MessageTag.clean refuses a parent inside the tag's own branch).
    list_display = ("name", "path", "color", "message_count")
    list_editable = ["color"]
    list_select_related = ("parent__parent",)
    search_fields = ("name",)
    fields = ("name", "parent", "color", "description")
    inlines = [MessageTaggingInline]

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        return super().get_queryset(request).annotate(_message_count=Count("taggings__members__message", distinct=True))

    @admin.display(description="Messages (not counting sub-tags)", ordering="_message_count")
    def message_count(self, obj: MessageTag) -> int:
        return obj._message_count  # type: ignore[attr-defined]


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("title",)

    # Singleton: never offer "add another" once the row exists, and never allow
    # deletion — the row is the project's identity, edited from the Manage panel.
    def has_add_permission(self, request: HttpRequest) -> bool:
        return not Project.objects.exists()

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        return False


class PollAnswerInline(admin.TabularInline):
    model = PollAnswer
    extra = 0
    readonly_fields = ("option", "text", "voters", "correct")


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin):
    list_display = ("__str__", "question", "quiz", "closed", "total_voters", "close_date")
    list_filter = ("quiz", "closed")
    search_fields = ("question",)
    inlines = [PollAnswerInline]
    raw_id_fields = ("message",)


@admin.register(CustomEmojiPack)
class CustomEmojiPackAdmin(admin.ModelAdmin):
    # Filled by the crawler (crawler.custom_emoji); nothing here is meant to be typed in.
    list_display = (
        "display_title",
        "short_name",
        "telegram_id",
        "emoji_count",
        "is_in_target",
        "is_unavailable",
        "fetched_at",
    )
    list_editable = ("is_in_target",)
    list_filter = ("is_in_target", "is_unavailable")
    search_fields = ("title", "short_name")
    readonly_fields = ("telegram_id", "access_hash", "fetched_at")


@admin.register(CustomEmoji)
class CustomEmojiAdmin(admin.ModelAdmin):
    list_display = ("telegram_id", "alt", "pack", "mime_type", "is_free", "text_color", "is_unavailable", "fetched_at")
    list_filter = ("mime_type", "is_unavailable", "is_free")
    search_fields = ("alt", "pack__title", "pack__short_name")
    list_select_related = ("pack",)
    raw_id_fields = ("pack",)
    readonly_fields = ("telegram_id", "fetched_at")


class _CrawlHistoryAdmin(admin.ModelAdmin):
    """The crawl history (webapp.models.history_models) is written by the crawler: read-only here."""

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object | None = None) -> bool:
        return False


@admin.register(ChannelState)
class ChannelStateAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "first_seen"
    list_display = ("channel", "status", "title", "username", "restricted", "first_seen", "last_seen")
    list_filter = ("status", "restricted", "noforwards", "verified", "scam", "fake")
    search_fields = ("title", "username", "channel__title", "channel__username")
    list_select_related = ("channel",)


@admin.register(ChannelSubscriberCount)
class ChannelSubscriberCountAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "first_seen"
    list_display = ("channel", "count", "first_seen", "last_seen")
    search_fields = ("channel__title", "channel__username")
    list_select_related = ("channel",)


@admin.register(SimilarChannelList)
class SimilarChannelListAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "first_seen"
    list_display = ("channel", "listed", "total", "first_seen", "last_seen")
    search_fields = ("channel__title", "channel__username")
    list_select_related = ("channel",)

    @admin.display(description="Listed")
    def listed(self, obj: SimilarChannelList) -> int:
        return len(obj.similar_ids)


@admin.register(MessageVersion)
class MessageVersionAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "seen_at"
    list_display = ("message", "seen_at", "edit_date", "short_text")
    search_fields = ("text",)
    list_select_related = ("message",)

    @admin.display(description="Text")
    def short_text(self, obj: MessageVersion) -> str:
        return obj.text[:100]


@admin.register(MessageFirstCounts)
class MessageFirstCountsAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "read_at"
    list_display = ("message", "read_at", "views", "forwards", "reactions")
    list_select_related = ("message", "message__channel")


@admin.register(WaybackLookup)
class WaybackLookupAdmin(_CrawlHistoryAdmin):
    date_hierarchy = "searched_at"
    list_display = ("address", "kind", "channel", "captured_at", "searched_at")
    list_filter = ("kind", ("captured_at", admin.EmptyFieldListFilter))
    search_fields = ("address", "channel__title", "channel__username")
    list_select_related = ("channel",)
    raw_id_fields = ("channel", "message")
