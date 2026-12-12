"""Tests for webapp: color utilities, managers, models, views, paginator."""

from __future__ import annotations

import datetime
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import FieldFetchBlocked, ValidationError
from django.core.paginator import InvalidPage
from django.db import IntegrityError, models, transaction
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from network.graph_builder import channel_network_data
from webapp import version_check
from webapp.managers import ChannelManager, ChannelQuerySet
from webapp.models import Channel, ChannelLabel, ChannelVacancy, Label, LabelGroup, LabelParent, Message, Project
from webapp.paginator import DiggPage, DiggPaginator, SoftPaginator
from webapp.test_helpers import attribute, make_channel, make_label
from webapp.utils.colors import (
    DEFAULT_FALLBACK_COLOR,
    expand_colors,
    hex_to_rgb,
    is_color_dark,
    parse_color,
    rgb_avg,
    rgb_to_hex,
)
from webapp.views import ChannelListView, HomeView

# ─── hex_to_rgb ────────────────────────────────────────────────────────────────


class HexToRgbTests(TestCase):
    def test_six_char_with_hash(self) -> None:
        self.assertEqual(hex_to_rgb("#ff0000"), (255, 0, 0))

    def test_six_char_without_hash(self) -> None:
        self.assertEqual(hex_to_rgb("ff0000"), (255, 0, 0))

    def test_three_char_with_hash(self) -> None:
        self.assertEqual(hex_to_rgb("#f00"), (255, 0, 0))

    def test_three_char_without_hash(self) -> None:
        self.assertEqual(hex_to_rgb("f00"), (255, 0, 0))

    def test_white(self) -> None:
        self.assertEqual(hex_to_rgb("#ffffff"), (255, 255, 255))

    def test_black(self) -> None:
        self.assertEqual(hex_to_rgb("#000000"), (0, 0, 0))

    def test_mixed_case(self) -> None:
        self.assertEqual(hex_to_rgb("#FF0000"), (255, 0, 0))

    def test_three_char_expands_each_nibble(self) -> None:
        # #abc → CSS shorthand expansion → #aabbcc → (0xAA, 0xBB, 0xCC)
        r, g, b = hex_to_rgb("#abc")
        self.assertEqual(r, 0xAA)
        self.assertEqual(g, 0xBB)
        self.assertEqual(b, 0xCC)

    def test_specific_channel_values(self) -> None:
        r, g, b = hex_to_rgb("#1a2b3c")
        self.assertEqual(r, 0x1A)
        self.assertEqual(g, 0x2B)
        self.assertEqual(b, 0x3C)

    def test_invalid_length_four_chars_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            hex_to_rgb("ff00")

    def test_invalid_length_empty_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            hex_to_rgb("")

    def test_invalid_length_two_chars_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            hex_to_rgb("ff")


# ─── rgb_to_hex ────────────────────────────────────────────────────────────────


class RgbToHexTests(TestCase):
    def test_red(self) -> None:
        self.assertEqual(rgb_to_hex((255, 0, 0)), "#ff0000")

    def test_black(self) -> None:
        self.assertEqual(rgb_to_hex((0, 0, 0)), "#000000")

    def test_white(self) -> None:
        self.assertEqual(rgb_to_hex((255, 255, 255)), "#ffffff")

    def test_list_input_accepted(self) -> None:
        self.assertEqual(rgb_to_hex([128, 64, 32]), "#804020")

    def test_zero_padding(self) -> None:
        self.assertEqual(rgb_to_hex((0, 15, 255)), "#000fff")

    def test_string_raises_type_error(self) -> None:
        with self.assertRaises(TypeError):
            rgb_to_hex("#ff0000")

    def test_roundtrip_with_hex_to_rgb(self) -> None:
        original = "#4a90e2"
        self.assertEqual(rgb_to_hex(hex_to_rgb(original)), original)


# ─── is_color_dark ─────────────────────────────────────────────────────────────


class IsColorDarkTests(TestCase):
    def test_black_is_dark(self) -> None:
        self.assertTrue(is_color_dark("#000000"))

    def test_white_is_not_dark(self) -> None:
        self.assertFalse(is_color_dark("#ffffff"))

    def test_pure_red_is_dark(self) -> None:
        # 0.2126 * 255 ≈ 54 < 128
        self.assertTrue(is_color_dark("#ff0000"))

    def test_pure_green_is_not_dark(self) -> None:
        # 0.7152 * 255 ≈ 182 > 128
        self.assertFalse(is_color_dark("#00ff00"))

    def test_pure_blue_is_dark(self) -> None:
        # 0.0722 * 255 ≈ 18 < 128
        self.assertTrue(is_color_dark("#0000ff"))

    def test_dark_grey_is_dark(self) -> None:
        self.assertTrue(is_color_dark("#404040"))

    def test_light_grey_is_not_dark(self) -> None:
        self.assertFalse(is_color_dark("#c0c0c0"))


# ─── rgb_avg ───────────────────────────────────────────────────────────────────


class RgbAvgTests(TestCase):
    def test_average_of_two_distinct_colors(self) -> None:
        self.assertEqual(rgb_avg((100, 200, 50), (200, 100, 150)), (150, 150, 100))

    def test_same_color_returns_same(self) -> None:
        color = (120, 80, 200)
        self.assertEqual(rgb_avg(color, color), color)

    def test_black_and_even_white(self) -> None:
        result = rgb_avg((0, 0, 0), (254, 254, 254))
        self.assertEqual(result, (127, 127, 127))

    def test_returns_three_element_tuple(self) -> None:
        result = rgb_avg((10, 20, 30), (40, 50, 60))
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 3)


# ─── parse_color ───────────────────────────────────────────────────────────────


class ParseColorTests(TestCase):
    """parse_color() must handle every supported color representation."""

    # Hex strings
    def test_hex_with_hash(self) -> None:
        self.assertEqual(parse_color("#ff0000"), (255, 0, 0))

    def test_hex_without_hash(self) -> None:
        self.assertEqual(parse_color("ff0000"), (255, 0, 0))

    def test_three_char_hex(self) -> None:
        self.assertEqual(parse_color("#f00"), (255, 0, 0))

    def test_0x_prefix_stripped(self) -> None:
        self.assertEqual(parse_color("0xff0000"), (255, 0, 0))

    def test_eight_char_hex_strips_last_two(self) -> None:
        self.assertEqual(parse_color("ff000080"), (255, 0, 0))

    def test_eight_char_hex_with_hash_strips_alpha(self) -> None:
        self.assertEqual(parse_color("#ff000080"), (255, 0, 0))

    def test_four_char_hex_strips_last_one(self) -> None:
        self.assertEqual(parse_color("f00f"), (255, 0, 0))

    # RGB strings
    def test_rgb_string_255_range(self) -> None:
        self.assertEqual(parse_color("rgb(255, 0, 128)"), (255, 0, 128))

    def test_rgb_string_01_range(self) -> None:
        self.assertEqual(parse_color("rgb(1.0, 0.0, 0.5)"), (255, 0, 127))

    def test_rgba_string_parsed(self) -> None:
        self.assertEqual(parse_color("rgba(100, 150, 200)"), (100, 150, 200))

    def test_rgb_string_empty_parens_returns_fallback(self) -> None:
        self.assertEqual(parse_color("rgb()"), DEFAULT_FALLBACK_COLOR)

    # Comma-separated strings
    def test_comma_separated_255_range(self) -> None:
        self.assertEqual(parse_color("255,0,128"), (255, 0, 128))

    def test_comma_separated_01_range(self) -> None:
        self.assertEqual(parse_color("1.0,0.0,0.5"), (255, 0, 127))

    def test_comma_separated_too_short_returns_fallback(self) -> None:
        self.assertEqual(parse_color("255,0"), DEFAULT_FALLBACK_COLOR)

    def test_comma_separated_with_spaces(self) -> None:
        self.assertEqual(parse_color("255, 0, 128"), (255, 0, 128))

    # Space-separated strings
    def test_space_separated_255_range(self) -> None:
        self.assertEqual(parse_color("255 0 128"), (255, 0, 128))

    # Tuple / list
    def test_tuple_255_range(self) -> None:
        self.assertEqual(parse_color((255, 0, 128)), (255, 0, 128))

    def test_list_255_range(self) -> None:
        self.assertEqual(parse_color([128, 64, 32]), (128, 64, 32))

    def test_tuple_01_range(self) -> None:
        self.assertEqual(parse_color((1.0, 0.0, 0.5)), (255, 0, 127))

    # Dict
    def test_dict_r_g_b_keys(self) -> None:
        self.assertEqual(parse_color({"r": 255, "g": 0, "b": 128}), (255, 0, 128))

    def test_dict_red_green_blue_keys(self) -> None:
        self.assertEqual(parse_color({"red": 100, "green": 150, "blue": 200}), (100, 150, 200))

    # Objects with attributes
    def test_object_with_hex_attribute(self) -> None:
        class FakeColor:
            hex = "#ff0000"

        self.assertEqual(parse_color(FakeColor()), (255, 0, 0))

    def test_object_with_hex_code_attribute(self) -> None:
        class FakeColor:
            hex_code = "#00ff00"

        self.assertEqual(parse_color(FakeColor()), (0, 255, 0))

    def test_object_with_rgb_attribute(self) -> None:
        class FakeColor:
            rgb = (128, 64, 32)

        self.assertEqual(parse_color(FakeColor()), (128, 64, 32))

    def test_object_with_rgba_attribute(self) -> None:
        class FakeColor:
            rgba = (10, 20, 30, 255)

        result = parse_color(FakeColor())
        self.assertEqual(result[:3], (10, 20, 30))

    # Fallback
    def test_invalid_string_returns_fallback(self) -> None:
        self.assertEqual(parse_color("notacolor"), DEFAULT_FALLBACK_COLOR)

    def test_none_returns_fallback(self) -> None:
        self.assertEqual(parse_color(None), DEFAULT_FALLBACK_COLOR)

    def test_integer_returns_fallback(self) -> None:
        self.assertEqual(parse_color(42), DEFAULT_FALLBACK_COLOR)

    def test_two_char_string_returns_fallback(self) -> None:
        self.assertEqual(parse_color("ab"), DEFAULT_FALLBACK_COLOR)


# ─── expand_colors ─────────────────────────────────────────────────────────────


class ExpandColorsTests(TestCase):
    def test_exact_count_returns_same_list(self) -> None:
        colors = [(255, 0, 0), (0, 255, 0)]
        self.assertEqual(expand_colors(colors, 2), list(colors))

    def test_expand_single_color_by_repetition(self) -> None:
        self.assertEqual(expand_colors([(255, 0, 0)], 3), [(255, 0, 0)] * 3)

    def test_truncate_when_more_than_needed(self) -> None:
        colors = [(1, 1, 1), (2, 2, 2), (3, 3, 3)]
        self.assertEqual(expand_colors(colors, 2), [(1, 1, 1), (2, 2, 2)])

    def test_empty_input_returns_empty(self) -> None:
        self.assertEqual(expand_colors([], 5), [])

    def test_partial_repeat_preserves_order(self) -> None:
        colors = [(1, 1, 1), (2, 2, 2), (3, 3, 3)]
        self.assertEqual(expand_colors(colors, 5), [(1, 1, 1), (2, 2, 2), (3, 3, 3), (1, 1, 1), (2, 2, 2)])

    def test_zero_count_returns_empty(self) -> None:
        self.assertEqual(expand_colors([(1, 2, 3)], 0), [])


# ─── ChannelManager ────────────────────────────────────────────────────────────


class ChannelManagerTests(TestCase):
    def setUp(self) -> None:
        self.in_target_org = make_label(name="In target", is_in_target=True)
        self.boring_org = make_label(name="Boring", is_in_target=False)
        self.ch_in_target = make_channel(telegram_id=1, title="Channel A", label=self.in_target_org)
        self.ch_boring = make_channel(telegram_id=2, title="Channel B", label=self.boring_org)
        self.ch_orphan = make_channel(telegram_id=3, title="Channel C")

    def test_in_target_includes_in_target_org_channel(self) -> None:
        self.assertIn(self.ch_in_target, Channel.objects.in_target())

    def test_a_channel_labelled_in_target_is_no_environment_channel(self) -> None:
        # The crawler's stamp stays; what the channel is follows its labels: in target always wins.
        reached = make_channel(telegram_id=10, title="Reached", environment_depth=1)
        further = make_channel(telegram_id=11, title="Further", environment_depth=2)
        boring = make_channel(telegram_id=12, title="Boring", environment_depth=1, label=self.boring_org)
        adopted = make_channel(telegram_id=13, title="Adopted", environment_depth=1, label=self.in_target_org)
        once = make_channel(
            telegram_id=14,
            title="Once",
            environment_depth=1,
            label=self.in_target_org,
            attribution_end=datetime.date(2020, 12, 31),  # a period long over still makes it a monitored channel
        )
        self.assertEqual(set(Channel.objects.environment()), {reached, further, boring})
        self.assertEqual(set(Channel.objects.environment(1)), {reached, boring})
        levels = {c.title: c.environment_level for c in (reached, further, boring, adopted, once, self.ch_orphan)}
        self.assertEqual(
            levels, {"Reached": 1, "Further": 2, "Boring": 1, "Adopted": None, "Once": None, "Channel C": None}
        )
        self.assertEqual((adopted.environment_depth, once.environment_depth), (1, 1))  # the stamp is kept
        # The same from the label periods already loaded, without another query.
        loaded = {c.title: c for c in Channel.objects.prefetch_related("channel_labels__label")}
        with self.assertNumQueries(0):
            self.assertEqual(
                (
                    loaded["Adopted"].environment_level,
                    loaded["Boring"].environment_level,
                    loaded["Reached"].environment_level,
                ),
                (None, 1, 1),
            )
        # Labelled out of target again, it is the environment channel it was.
        adopted.channel_labels.all().delete()
        self.assertEqual(Channel.objects.get(pk=adopted.pk).environment_level, 1)
        self.assertIn(adopted, Channel.objects.environment())

    def test_in_target_excludes_boring_org_channel(self) -> None:
        self.assertNotIn(self.ch_boring, Channel.objects.in_target())

    def test_in_target_excludes_channel_with_no_org(self) -> None:
        self.assertNotIn(self.ch_orphan, Channel.objects.in_target())

    def test_objects_is_channel_manager(self) -> None:
        self.assertIsInstance(Channel.objects, ChannelManager)

    def test_in_target_returns_channel_queryset(self) -> None:
        self.assertIsInstance(Channel.objects.in_target(), ChannelQuerySet)

    def test_in_target_queryset_is_chainable(self) -> None:
        qs = Channel.objects.in_target().filter(title="Channel A")
        self.assertEqual(list(qs), [self.ch_in_target])

    def test_in_target_count(self) -> None:
        self.assertEqual(Channel.objects.in_target().count(), 1)


# ─── MessageManager ────────────────────────────────────────────────────────────


class MessageManagerTests(TestCase):
    def setUp(self) -> None:
        org = make_label(name="In target", is_in_target=True)
        self.ch = make_channel(telegram_id=1, title="Ch", label=org)
        self.alive_msg = Message.objects.create(telegram_id=10, channel=self.ch, is_lost=False)
        self.lost_msg = Message.objects.create(telegram_id=11, channel=self.ch, is_lost=True)

    def test_alive_excludes_lost(self) -> None:
        alive_pks = list(Message.objects.alive().values_list("pk", flat=True))
        self.assertIn(self.alive_msg.pk, alive_pks)
        self.assertNotIn(self.lost_msg.pk, alive_pks)

    def test_default_queryset_includes_lost(self) -> None:
        all_pks = list(Message.objects.values_list("pk", flat=True))
        self.assertIn(self.alive_msg.pk, all_pks)
        self.assertIn(self.lost_msg.pk, all_pks)

    def test_alive_is_chainable(self) -> None:
        qs = Message.objects.alive().filter(channel=self.ch)
        self.assertEqual(qs.count(), 1)


# ─── Channel model ─────────────────────────────────────────────────────────────


class ChannelStrTests(TestCase):
    def test_str_returns_title(self) -> None:
        self.assertEqual(str(Channel(telegram_id=1, title="My Channel")), "My Channel")

    def test_str_fallback_to_telegram_id_when_empty_title(self) -> None:
        self.assertEqual(str(Channel(telegram_id=42, title="")), "42")


class ChannelTelegramUrlTests(TestCase):
    def test_url_uses_username(self) -> None:
        self.assertEqual(Channel(telegram_id=1, username="mychannel").telegram_url, "https://t.me/mychannel")

    def test_url_falls_back_to_telegram_id(self) -> None:
        self.assertEqual(Channel(telegram_id=999, username="").telegram_url, "https://t.me/999")


class ChannelGetAbsoluteUrlTests(TestCase):
    def test_returns_detail_url(self) -> None:
        ch = make_channel(telegram_id=1, title="Ch")
        self.assertEqual(ch.get_absolute_url(), reverse("channel-detail", kwargs={"pk": ch.pk}))


class ChannelSaveTests(TestCase):
    def test_none_username_converted_to_empty_string(self) -> None:
        ch = Channel(telegram_id=99, title="X", username=None)
        ch.save()
        self.assertEqual(ch.username, "")

    def test_existing_username_preserved(self) -> None:
        ch = make_channel(telegram_id=100, username="handle")
        self.assertEqual(ch.username, "handle")


class ChannelActivityPeriodTests(TestCase):
    def setUp(self) -> None:
        self.ch = make_channel(telegram_id=1)

    def test_no_date_no_messages_returns_unknown(self) -> None:
        self.assertEqual(self.ch.activity_period, "Unknown")

    def test_channel_date_alone_used_when_no_messages(self) -> None:
        self.ch.date = datetime.datetime(2020, 3, 1, tzinfo=datetime.timezone.utc)
        self.ch.save()
        result = self.ch.activity_period
        self.assertIn("Mar 2020", result)

    def test_messages_determine_start(self) -> None:
        Message.objects.create(
            telegram_id=1, channel=self.ch, date=datetime.datetime(2023, 1, 1, tzinfo=datetime.timezone.utc)
        )
        Message.objects.create(
            telegram_id=2, channel=self.ch, date=datetime.datetime(2023, 6, 1, tzinfo=datetime.timezone.utc)
        )
        self.assertIn("Jan 2023", self.ch.activity_period)

    def test_channel_date_earlier_than_messages_used_as_start(self) -> None:
        self.ch.date = datetime.datetime(2020, 3, 1, tzinfo=datetime.timezone.utc)
        self.ch.save()
        Message.objects.create(
            telegram_id=1, channel=self.ch, date=datetime.datetime(2023, 6, 1, tzinfo=datetime.timezone.utc)
        )
        self.assertIn("Mar 2020", self.ch.activity_period)

    def test_null_dated_messages_are_ignored(self) -> None:
        Message.objects.create(telegram_id=1, channel=self.ch, date=None)
        self.assertEqual(self.ch.activity_period, "Unknown")

    def test_recent_end_date_shows_open_ended_format(self) -> None:
        now = datetime.datetime.now(datetime.timezone.utc)
        Message.objects.create(telegram_id=1, channel=self.ch, date=now - datetime.timedelta(days=1))
        self.assertTrue(self.ch.activity_period.endswith("- "))

    def test_old_end_date_shows_closed_range(self) -> None:
        old = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
        Message.objects.create(telegram_id=1, channel=self.ch, date=old)
        self.assertIn("Jan 2020 - Jan 2020", self.ch.activity_period)

    def test_uses_minimal_db_queries(self) -> None:
        Message.objects.create(
            telegram_id=1, channel=self.ch, date=datetime.datetime(2023, 1, 1, tzinfo=datetime.timezone.utc)
        )
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            _ = self.ch.activity_period
        # One query to read in-target periods, one to aggregate the message-date bounds.
        self.assertEqual(len(ctx.captured_queries), 2)


class ChannelNetworkDataTests(TestCase):
    def test_with_label_sets_node_label(self) -> None:
        org = make_label(name="Test Org", color="#ff0000")
        ch = make_channel(telegram_id=1, title="Chan", label=org)
        data = channel_network_data(ch)
        self.assertEqual(data["label"], "Chan")

    def test_communities_is_empty_dict_initially(self) -> None:
        ch = make_channel(telegram_id=1, title="Chan")
        data = channel_network_data(ch)
        self.assertEqual(data["communities"], {})

    def test_required_keys_present(self) -> None:
        ch = make_channel(telegram_id=1, title="Chan")
        data = channel_network_data(ch)
        for key in ("pk", "id", "label", "communities", "color", "url", "activity_period", "fans"):
            self.assertIn(key, data, msg=f"Missing key: {key}")

    def test_defaults_dict_merged(self) -> None:
        ch = make_channel(telegram_id=1, title="Chan")
        data = channel_network_data(ch, {"extra": "value"})
        self.assertEqual(data["extra"], "value")

    def test_defaults_override_computed_fields(self) -> None:
        ch = make_channel(telegram_id=1, title="Original")
        data = channel_network_data(ch, {"label": "Override"})
        self.assertEqual(data["label"], "Override")


# ─── Message model ─────────────────────────────────────────────────────────────


class MessageSaveTests(TestCase):
    def setUp(self) -> None:
        self.ch = make_channel(telegram_id=1, title="Ch")

    def test_none_message_converted_to_empty_string(self) -> None:
        msg = Message(telegram_id=1, channel=self.ch, message=None)
        msg.save()
        self.assertEqual(msg.message, "")

    def test_none_webpage_url_converted_to_empty_string(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch)
        self.assertEqual(msg.webpage_url, "")

    def test_none_webpage_type_converted_to_empty_string(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch)
        self.assertEqual(msg.webpage_type, "")

    def test_pinned_true_sets_has_been_pinned(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch, pinned=True)
        self.assertTrue(msg.has_been_pinned)

    def test_pinned_false_leaves_has_been_pinned_false(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch, pinned=False)
        self.assertFalse(msg.has_been_pinned)

    def test_has_been_pinned_persisted_to_db(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch, pinned=True)
        msg.refresh_from_db()
        self.assertTrue(msg.has_been_pinned)

    def test_existing_text_preserved(self) -> None:
        msg = Message.objects.create(telegram_id=1, channel=self.ch, message="Hello")
        self.assertEqual(msg.message, "Hello")

    def test_single_insert_when_not_pinned(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        msg = Message(telegram_id=1, channel=self.ch, pinned=False)
        with CaptureQueriesContext(connection) as ctx:
            msg.save()
        inserts = [q for q in ctx.captured_queries if q["sql"].upper().startswith("INSERT")]
        self.assertEqual(len(inserts), 1)

    def test_single_insert_even_when_pinned(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        msg = Message(telegram_id=1, channel=self.ch, pinned=True)
        with CaptureQueriesContext(connection) as ctx:
            msg.save()
        inserts = [q for q in ctx.captured_queries if q["sql"].upper().startswith("INSERT")]
        self.assertEqual(len(inserts), 1)


class RepairReferenceUsersAndEnvironmentStampsMigrationTests(TestCase):
    """Data migration 0065: re-type users stored as channels, clear stamps on never-crawled dark channels."""

    @staticmethod
    def _run() -> None:
        import importlib

        from django.apps import apps

        importlib.import_module("webapp.migrations.0065_repair_reference_users_and_environment_stamps").repair(
            apps, None
        )

    def test_user_rows_from_references_become_user_accounts(self) -> None:
        user = Channel.objects.create(telegram_id=1, username="somebot", access_hash=11)
        stub = Channel.objects.create(telegram_id=2, username="stub")  # no access hash: not a resolver row
        titled = Channel.objects.create(telegram_id=3, title="Chan", access_hash=13)
        crawled = Channel.objects.create(telegram_id=4, access_hash=14)
        Message.objects.create(telegram_id=1, channel=crawled)
        labelled = Channel.objects.create(telegram_id=5, access_hash=15)
        attribute(labelled, make_label("Org", is_in_target=True))
        self._run()
        user.refresh_from_db()
        self.assertTrue(user.is_user_account)
        self.assertFalse(user.broadcast)
        for channel in (stub, titled, crawled, labelled):
            channel.refresh_from_db()
            self.assertFalse(channel.is_user_account, channel.telegram_id)

    def test_environment_stamp_cleared_only_on_never_crawled_dark_channels(self) -> None:
        lost = Channel.objects.create(telegram_id=1, title="Lost", is_lost=True, environment_depth=1)
        private = Channel.objects.create(telegram_id=2, title="Private", is_private=True, environment_depth=2)
        lost_after_crawl = Channel.objects.create(telegram_id=3, title="Gone", is_lost=True, environment_depth=1)
        Message.objects.create(telegram_id=1, channel=lost_after_crawl)
        live = Channel.objects.create(telegram_id=4, title="Live", environment_depth=1)
        self._run()
        depths = dict(Channel.objects.values_list("telegram_id", "environment_depth"))
        self.assertEqual(depths, {lost.telegram_id: None, private.telegram_id: None, 3: 1, live.telegram_id: 1})


class ChannelIsBotMigrationTests(TestCase):
    """Data migration 0068: user accounts whose handle ends in "bot" are bots."""

    def test_backfill_flags_bot_handles_of_user_accounts_only(self) -> None:
        import importlib

        from django.apps import apps

        bot = Channel.objects.create(telegram_id=1, username="Florida_Bot", is_user_account=True)
        person = Channel.objects.create(telegram_id=2, username="FloridaContact", is_user_account=True)
        nameless = Channel.objects.create(telegram_id=3, is_user_account=True)
        channel = Channel.objects.create(telegram_id=4, username="newsbot", title="News bot")
        importlib.import_module("webapp.migrations.0068_channel_is_bot").backfill(apps, None)
        flags = dict(Channel.objects.values_list("telegram_id", "is_bot"))
        self.assertEqual(
            flags, {bot.telegram_id: True, person.telegram_id: False, nameless.telegram_id: False, 4: False}
        )
        self.assertEqual(Channel.objects.get(pk=channel.pk).channel_type_key, "CHANNEL")


class MessageGetTelegramReferencesTests(TestCase):
    def test_extracts_username(self) -> None:
        msg = Message(message="Check t.me/somechannel for info")
        self.assertIn("somechannel", msg.get_telegram_references())

    def test_no_links_returns_empty(self) -> None:
        self.assertEqual(Message(message="No links here").get_telegram_references(), [])

    def test_extracts_multiple_links(self) -> None:
        refs = Message(message="t.me/chan1 and t.me/chan2").get_telegram_references()
        self.assertIn("chan1", refs)
        self.assertIn("chan2", refs)
        self.assertEqual(len(refs), 2)

    def test_hyphen_terminates_username(self) -> None:
        # Telegram usernames are [A-Za-z0-9_]: a hyphen is prose punctuation, not part
        # of the handle. Capturing it would produce a permanently-unresolvable
        # reference and lose the citation edge.
        self.assertEqual(Message(message="t.me/some-channel").get_telegram_references(), ["some"])

    def test_trailing_punctuation_not_captured(self) -> None:
        self.assertEqual(Message(message="Seguici su t.me/canale.").get_telegram_references(), ["canale"])

    def test_handles_underscored_username(self) -> None:
        self.assertIn("my_channel", Message(message="t.me/my_channel").get_telegram_references())

    def test_empty_message_returns_empty(self) -> None:
        self.assertEqual(Message(message="").get_telegram_references(), [])

    def test_duplicate_links_each_included(self) -> None:
        refs = Message(message="t.me/chan t.me/chan").get_telegram_references()
        self.assertEqual(refs.count("chan"), 2)

    def test_agrees_with_the_crawler_parser(self) -> None:
        # Same parser as crawler.reference_resolver: preview, host variants and
        # reserved paths resolve the way the crawler resolves them.
        text = "t.me/s/chan1 https://Telegram.me/Chan2 t.me/share/url?u=x t.me/joinchat/abc"
        self.assertEqual(Message(message=text).get_telegram_references(), ["chan1", "chan2"])


class MessageTelegramUrlTests(TestCase):
    def test_url_combines_channel_url_and_message_id(self) -> None:
        ch = make_channel(telegram_id=1, username="mychan")
        msg = Message.objects.create(telegram_id=42, channel=ch)
        self.assertEqual(msg.telegram_url, "https://t.me/mychan/42")


# ─── TelegramBaseModel.from_telegram_object ────────────────────────────────────


class FromTelegramObjectTests(TestCase):
    """Tests for the shared factory classmethod using Channel as the concrete model."""

    class _Fake:
        id = 999
        title = "Fake Channel"
        username = "fakechan"
        date = None
        broadcast = True
        verified = False
        megagroup = False
        gigagroup = False
        restricted = False
        signatures = False
        min = False
        scam = False
        has_link = False
        has_geo = False
        slowmode_enabled = False
        fake = False
        access_hash = None

    def test_creates_new_object(self) -> None:
        obj = Channel.from_telegram_object(self._Fake())
        self.assertIsNotNone(obj.pk)
        self.assertEqual(obj.telegram_id, 999)

    def test_second_call_returns_same_object(self) -> None:
        obj1 = Channel.from_telegram_object(self._Fake())
        obj2 = Channel.from_telegram_object(self._Fake(), force_update=False)
        self.assertEqual(obj1.pk, obj2.pk)
        self.assertEqual(Channel.objects.filter(telegram_id=999).count(), 1)

    def test_force_update_refreshes_properties(self) -> None:
        Channel.from_telegram_object(self._Fake())

        class Updated(self._Fake):
            title = "Updated Title"

        obj = Channel.from_telegram_object(Updated(), force_update=True)
        self.assertEqual(obj.title, "Updated Title")

    def test_no_force_update_leaves_existing_properties(self) -> None:
        Channel.from_telegram_object(self._Fake())

        class Altered(self._Fake):
            title = "Should Not Appear"

        Channel.from_telegram_object(Altered(), force_update=False)
        self.assertEqual(Channel.objects.get(telegram_id=999).title, "Fake Channel")

    def test_defaults_applied_on_creation(self) -> None:
        class OtherFake(self._Fake):
            id = 888

        obj = Channel.from_telegram_object(OtherFake(), defaults={"to_inspect": True})
        self.assertTrue(obj.to_inspect)


# ─── Label model ───────────────────────────────────────────────────────────────


class LabelModelTests(TestCase):
    def test_str_includes_group_and_name(self) -> None:
        # Label.__str__ surfaces the name prefixed by its group ("<group>: <name>").
        self.assertEqual(str(make_label(name="Test")), "Organization: Test")

    def test_key_is_slugified(self) -> None:
        self.assertEqual(Label(name="My Cool Org").key, "my-cool-org")

    def test_key_only_alphanumeric_and_hyphens(self) -> None:
        self.assertRegex(Label(name="Org, Inc.").key, r"^[a-z0-9-]+$")

    def test_is_color_dark_for_black(self) -> None:
        self.assertTrue(Label(color="#000000").is_color_dark)

    def test_is_color_dark_for_white(self) -> None:
        self.assertFalse(Label(color="#ffffff").is_color_dark)


class LabelGroupPartitionTests(TestCase):
    """A group can only become a partition once its per-channel periods stop overlapping."""

    def _overlapping_group(self) -> LabelGroup:
        grp = LabelGroup.objects.create(name="Topics", is_partition=False, color="#123456")
        a = make_label(name="A", group=grp)
        b = make_label(name="B", group=grp)
        ch = make_channel(telegram_id=1, title="Chan")
        attribute(ch, a, start=datetime.date(2020, 1, 1), end=datetime.date(2021, 1, 1))
        attribute(ch, b, start=datetime.date(2020, 6, 1), end=None)  # overlaps A
        return grp

    def test_partition_conflicts_lists_overlaps(self) -> None:
        self.assertEqual(len(self._overlapping_group().partition_conflicts()), 1)

    def test_switch_to_partition_with_overlap_raises(self) -> None:
        grp = self._overlapping_group()
        grp.is_partition = True
        with self.assertRaises(ValidationError) as cm:
            grp.full_clean()
        msg = cm.exception.message_dict["is_partition"][0]
        self.assertIn("Chan", msg)
        self.assertIn("must be resolved", msg)

    def test_non_partition_group_tolerates_overlap(self) -> None:
        self._overlapping_group().full_clean()  # is_partition=False → no partition check

    def test_switch_to_partition_without_overlap_ok(self) -> None:
        grp = LabelGroup.objects.create(name="Topics", is_partition=False, color="#123456")
        a = make_label(name="A", group=grp)
        b = make_label(name="B", group=grp)
        ch = make_channel(telegram_id=1, title="Chan")
        attribute(ch, a, start=datetime.date(2020, 1, 1), end=datetime.date(2020, 6, 1))
        attribute(ch, b, start=datetime.date(2020, 6, 2), end=None)  # adjacent, no overlap
        grp.is_partition = True
        grp.full_clean()  # must not raise
        self.assertEqual(grp.partition_conflicts(), [])


class LabelParentModelTests(TestCase):
    """Container groups: label→parent assignments and their invariants."""

    def setUp(self) -> None:
        self.continents = LabelGroup.objects.create(name="Continents", is_container=True)
        self.europe = make_label(name="Europe", group=self.continents, is_in_target=False)
        self.asia = make_label(name="Asia", group=self.continents, is_in_target=False)
        self.nations = LabelGroup.objects.create(name="Nation")
        self.france = make_label(name="France", group=self.nations, is_in_target=False)

    def test_save_syncs_parent_group(self) -> None:
        link = LabelParent.objects.create(label=self.france, parent=self.europe)
        self.assertEqual(link.parent_group, self.continents)

    def test_one_parent_per_container_group(self) -> None:
        LabelParent.objects.create(label=self.france, parent=self.europe)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabelParent.objects.create(label=self.france, parent=self.asia)

    def test_second_container_group_allows_second_parent(self) -> None:
        unions = LabelGroup.objects.create(name="Unions", is_container=True)
        eu = make_label(name="EU", group=unions, is_in_target=False)
        LabelParent.objects.create(label=self.france, parent=self.europe)
        LabelParent.objects.create(label=self.france, parent=eu)  # must not raise
        self.assertEqual(self.france.parent_links.count(), 2)

    def test_non_container_parent_rejected(self) -> None:
        link = LabelParent(label=self.europe, parent=self.france)  # Nation is not a container
        with self.assertRaises(ValidationError):
            link.full_clean()

    def test_same_group_child_rejected(self) -> None:
        link = LabelParent(label=self.asia, parent=self.europe)
        with self.assertRaises(ValidationError):
            link.full_clean()

    def test_unset_container_with_children_rejected(self) -> None:
        LabelParent.objects.create(label=self.france, parent=self.europe)
        self.continents.is_container = False
        with self.assertRaises(ValidationError) as cm:
            self.continents.full_clean()
        self.assertIn("is_container", cm.exception.message_dict)

    def test_unset_container_without_children_ok(self) -> None:
        self.continents.is_container = False
        self.continents.full_clean()  # must not raise

    def test_channel_label_on_container_label_rejected(self) -> None:
        # Container labels only contain other labels — never channels.
        ch = make_channel(telegram_id=1, title="Chan")
        link = ChannelLabel(channel=ch, label=self.europe)
        with self.assertRaises(ValidationError) as cm:
            link.full_clean()
        self.assertIn("label", cm.exception.message_dict)

    def test_become_container_with_channel_links_rejected(self) -> None:
        # The Nation group has a channel attributed to France — it cannot become a container.
        make_channel(telegram_id=1, title="Chan", label=self.france)
        self.nations.is_container = True
        with self.assertRaises(ValidationError) as cm:
            self.nations.full_clean()
        self.assertIn("is_container", cm.exception.message_dict)

    def test_from_filter_param_resolves_any_label(self) -> None:
        self.assertEqual(Label.from_filter_param(str(self.europe.pk)), self.europe)
        self.assertEqual(Label.from_filter_param(str(self.france.pk)), self.france)
        self.assertIsNone(Label.from_filter_param("999999"))
        self.assertIsNone(Label.from_filter_param("abc"))
        self.assertIsNone(Label.from_filter_param(""))
        self.assertIsNone(Label.from_filter_param(None))

    def test_parse_filter_labels_validates_container_membership(self) -> None:
        self.assertEqual(Label.parse_filter_labels(f"{self.europe.pk}, {self.asia.pk}"), [self.europe.pk, self.asia.pk])
        self.assertEqual(Label.parse_filter_labels(""), [])
        self.assertEqual(Label.parse_filter_labels(None), [])
        with self.assertRaises(ValueError):
            Label.parse_filter_labels("abc")
        with self.assertRaises(ValueError):
            Label.parse_filter_labels(str(self.france.pk))  # not a container-group label


class InContainerLabelQuerysetTests(TestCase):
    """Channel.objects.in_container_label(voice): child-label holders only.

    Container labels are never channel-linked, so a stray direct attribution
    (created before the group became a container) must not count.
    """

    def setUp(self) -> None:
        self.continents = LabelGroup.objects.create(name="Continents", is_container=True)
        self.europe = make_label(name="Europe", group=self.continents, is_in_target=False)
        org_a = make_label(name="OrgA")  # primary group, in-target
        org_b = make_label(name="OrgB")
        org_c = make_label(name="OrgC")
        LabelParent.objects.create(label=org_a, parent=self.europe)
        self.child_holder = make_channel(telegram_id=1, title="Child", label=org_a)
        self.outsider = make_channel(telegram_id=2, title="Outside", label=org_b)
        self.direct_holder = make_channel(telegram_id=3, title="Direct", label=org_c)
        attribute(self.direct_holder, self.europe)  # .create() bypasses clean() — simulates a pre-container row

    def test_includes_only_child_label_holders(self) -> None:
        scoped = Channel.objects.in_target().in_container_label(self.europe)
        self.assertCountEqual(list(scoped), [self.child_holder])

    def test_in_label_takes_a_container_label_or_the_holders(self) -> None:
        self.assertCountEqual(list(Channel.objects.in_target().in_label(self.europe)), [self.child_holder])
        org_b = self.outsider.channel_labels.get().label
        self.assertCountEqual(list(Channel.objects.in_target().in_label(org_b)), [self.outsider])


class VstaticTagTests(TestCase):
    """{% vstatic %}: static URL + mtime version, so browsers never run stale assets."""

    def test_appends_mtime_version(self) -> None:
        from django.templatetags.static import static

        from webapp.templatetags.vstatic import vstatic

        url = vstatic("webapp/js/http.js")
        self.assertRegex(url, rf"^{static('webapp/js/http.js')}\?v=\d+$")

    def test_missing_file_falls_back_to_plain_url(self) -> None:
        from django.templatetags.static import static

        from webapp.templatetags.vstatic import vstatic

        self.assertEqual(vstatic("nope/missing.js"), static("nope/missing.js"))


# ─── HomeView ──────────────────────────────────────────────────────────────────


class HomeViewTests(TestCase):
    def test_get_returns_200(self) -> None:
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_filter_voice_scopes_message_list(self) -> None:
        continents = LabelGroup.objects.create(name="Continents", is_container=True)
        europe = make_label(name="Europe", group=continents, is_in_target=False)
        org_a = make_label(name="OrgA")
        org_b = make_label(name="OrgB")
        LabelParent.objects.create(label=org_a, parent=europe)
        eu_channel = make_channel(telegram_id=1, title="EU chan", label=org_a)
        other_channel = make_channel(telegram_id=2, title="Other chan", label=org_b)
        Message.objects.create(telegram_id=1, channel=eu_channel, date="2024-01-10T00:00:00Z")
        Message.objects.create(telegram_id=2, channel=other_channel, date="2024-01-11T00:00:00Z")

        resp = self.client.get(reverse("home"), {"filter": europe.pk})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["filter_voice"], europe)
        channels = {m.channel for m in resp.context["object_list"]}
        self.assertEqual(channels, {eu_channel})

    def test_filter_by_an_ordinary_label(self) -> None:
        nation = LabelGroup.objects.create(name="Nation", is_partition=True)
        germany = make_label(name="Germany", group=nation, is_in_target=False)
        org = make_label(name="OrgA")
        german = make_channel(telegram_id=1, title="DE chan", label=org)
        attribute(german, germany)
        other = make_channel(telegram_id=2, title="Other chan", label=org)
        for n, channel in enumerate((german, other)):
            Message.objects.create(telegram_id=n, channel=channel, date="2024-01-10T00:00:00Z")
        resp = self.client.get(reverse("home"), {"filter": germany.pk})
        self.assertEqual({m.channel for m in resp.context["object_list"]}, {german})
        self.assertContains(resp, "labelled")

    def test_scope_menu_offers_labels_of_in_target_channels_and_containers_first(self) -> None:
        nation = LabelGroup.objects.create(name="Nation", is_partition=True)
        continents = LabelGroup.objects.create(name="Continents", is_container=True, is_partition=True)
        europe = make_label(name="Europe", group=continents, is_in_target=False)
        germany, france = (make_label(name=n, group=nation, is_in_target=False) for n in ("Germany", "France"))
        channel = make_channel(telegram_id=1, title="DE chan", label=make_label(name="OrgA"))
        attribute(channel, germany)
        outside = make_channel(telegram_id=2, title="Not in target")
        attribute(outside, france)
        offered = {
            g.name: [x.name for x in labels] for g, labels in self.client.get(reverse("home")).context["scope_groups"]
        }
        self.assertEqual(list(offered)[0], "Continents")
        self.assertEqual(offered["Continents"], [europe.name])
        self.assertEqual(offered["Nation"], ["Germany"])

    def test_split_is_offered_kept_in_links_and_passed_to_the_charts(self) -> None:
        nation = LabelGroup.objects.create(name="Nation", is_partition=True)
        free = LabelGroup.objects.create(name="Topic", is_partition=False)
        LabelGroup.objects.create(name="Empty", is_partition=True)
        for group in (nation, free):
            make_label(name=f"{group.name} label", group=group, is_in_target=False)
        resp = self.client.get(reverse("home"), {"split": nation.pk})
        self.assertIn(nation, resp.context["split_groups"])
        self.assertNotIn(free, resp.context["split_groups"])  # a channel may hold several of its labels
        self.assertNotIn("Empty", [g.name for g in resp.context["split_groups"]])
        self.assertEqual(resp.context["split_group"], nation)
        for panel in resp.context["panels"]:
            self.assertTrue(panel["url"].endswith(f"?split={nation.pk}"), panel["url"])
        self.assertIn(f"&split={nation.pk}", resp.context["original_query"])
        self.assertIsNone(self.client.get(reverse("home"), {"split": free.pk}).context["split_group"])
        self.assertIsNone(self.client.get(reverse("home"), {"split": "x"}).context["split_group"])

    def test_unknown_filter_param_is_ignored(self) -> None:
        resp = self.client.get(reverse("home"), {"filter": "999999"})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.context["filter_voice"])


# ─── Project title in page chrome ───────────────────────────────────────────────


class ProjectTitleInChromeTests(TestCase):
    """The Manage › Project title surfaces in the page <title> and the About modal."""

    def test_title_and_modal_show_project_title(self) -> None:
        p = Project.load()
        p.title = "Operation Nightfall"
        p.save()
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("<title>Operation Nightfall</title>", html)
        self.assertIn(">Operation Nightfall</h5>", html)  # the About-modal title line

    def test_blank_title_falls_back_to_pulpit(self) -> None:
        p = Project.load()
        p.title = ""
        p.save()
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn("<title>Pulpit</title>", html)
        self.assertNotIn(">Pulpit</p>", html)  # modal line is guarded out when blank


class LogoutFormCsrfTests(TestCase):
    """The logout form must stay wired to the submit-time CSRF refresh.

    It is the one plain-HTML POST in the live UI: with no X-CSRFToken header to
    fall back to, Django validates the token frozen into the page at render time,
    so a tab left open across a cookie change would 403 on the way out.
    ``hardenCsrfForm`` rewrites the field from the cookie as the form submits —
    this asserts the id it is looked up by still matches the form's own, which a
    rename on one side alone would silently break.
    """

    FORM_ID = "logout-form"

    def setUp(self) -> None:
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user(username="a@b.co", password="pw")
        self.client.force_login(user)

    @override_settings(WEB_ACCESS="OPEN")
    def test_logout_form_is_wired_to_the_csrf_refresh(self) -> None:
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'id="{self.FORM_ID}"')
        self.assertContains(response, f'hardenCsrfForm(document.getElementById("{self.FORM_ID}"))')

    @override_settings(WEB_ACCESS="OPEN")
    def test_logout_form_still_renders_a_csrf_field(self) -> None:
        # The refresh rewrites this input; without it there would be nothing to rewrite.
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'name="csrfmiddlewaretoken"')


# ─── ChannelDetailView ─────────────────────────────────────────────────────────


class ChannelDetailViewTests(TestCase):
    def setUp(self) -> None:
        self.ch = make_channel(telegram_id=1, title="Test Channel")
        for i in range(3):
            Message.objects.create(
                telegram_id=i,
                channel=self.ch,
                date=datetime.datetime(2023, 1, i + 1, tzinfo=datetime.timezone.utc),
            )

    def test_get_returns_200(self) -> None:
        self.assertEqual(self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk})).status_code, 200)

    def test_nonexistent_channel_returns_404(self) -> None:
        self.assertEqual(self.client.get(reverse("channel-detail", kwargs={"pk": 99999})).status_code, 404)

    def test_the_environment_badge_is_not_shown_once_the_channel_is_labelled_in_target(self) -> None:
        reached = make_channel(telegram_id=50, title="Reached", environment_depth=1)
        adopted = make_channel(
            telegram_id=51, title="Adopted", environment_depth=1, label=make_label("Monitored", is_in_target=True)
        )
        page = self.client.get(reverse("channel-detail", kwargs={"pk": reached.pk})).content.decode()
        self.assertIn("Environment · 1", page)
        page = self.client.get(reverse("channel-detail", kwargs={"pk": adopted.pk})).content.decode()
        self.assertNotIn("Environment ·", page)

    def test_selected_channel_in_context(self) -> None:
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        self.assertEqual(response.context["selected_channel"], self.ch)

    def test_messages_ordered_by_date(self) -> None:
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        dates = [m.date for m in response.context["object_list"] if m.date]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_only_messages_for_selected_channel(self) -> None:
        other = make_channel(telegram_id=2, title="Other")
        Message.objects.create(telegram_id=99, channel=other)
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        channel_ids = {m.channel_id for m in response.context["object_list"]}
        self.assertEqual(channel_ids, {self.ch.pk})

    def test_uses_digg_paginator(self) -> None:
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        self.assertIsInstance(response.context["paginator"], DiggPaginator)

    def test_lost_excluded_by_default(self) -> None:
        Message.objects.create(telegram_id=42, channel=self.ch, is_lost=True)
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        tids = {m.telegram_id for m in response.context["object_list"]}
        self.assertNotIn(42, tids)

    def test_lost_only_returns_lost(self) -> None:
        Message.objects.create(telegram_id=42, channel=self.ch, is_lost=True)
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}) + "?lost=only")
        tids = {m.telegram_id for m in response.context["object_list"]}
        self.assertEqual(tids, {42})

    def test_lost_include_returns_everything(self) -> None:
        Message.objects.create(telegram_id=42, channel=self.ch, is_lost=True)
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}) + "?lost=include")
        tids = {m.telegram_id for m in response.context["object_list"]}
        self.assertEqual(tids, {0, 1, 2, 42})

    def test_unmonitored_channel_with_messages_renders_message_list(self) -> None:
        # self.ch has no label, so it is not monitored; it still has 3 messages.
        # The message section used to be hidden for any not-in-target channel.
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        self.assertContains(response, "Not monitored")
        self.assertContains(response, "ch-msg-tabs")

    def test_unmonitored_channel_without_messages_hides_message_list(self) -> None:
        empty = make_channel(telegram_id=555, title="Silent")
        response = self.client.get(reverse("channel-detail", kwargs={"pk": empty.pk}))
        self.assertContains(response, "Not monitored")
        self.assertNotContains(response, "ch-msg-tabs")

    def test_unmonitored_channel_with_only_forwards_received_renders_message_list(self) -> None:
        # A dead-leaf channel we never crawled (no own messages) but which in-target
        # channels forward from: its "Forwards received" tab has content, so the
        # section must render even though total_messages is 0.
        org = make_label(name="In target", is_in_target=True)
        amplifier = make_channel(telegram_id=556, label=org, title="Amplifier")
        leaf = make_channel(telegram_id=557, title="Dead leaf")
        Message.objects.create(
            telegram_id=1,
            channel=amplifier,
            forwarded_from=leaf,
            date=datetime.datetime(2023, 5, 1, tzinfo=datetime.timezone.utc),
        )
        response = self.client.get(reverse("channel-detail", kwargs={"pk": leaf.pk}))
        self.assertContains(response, "Not monitored")
        self.assertContains(response, "ch-msg-tabs")

    def test_header_lists_held_and_inherited_affiliations(self) -> None:
        continents = LabelGroup.objects.create(name="Continents", is_container=True)
        europe = make_label(name="Europe", group=continents, is_in_target=False)
        nations = LabelGroup.objects.create(name="Nation")
        italy = make_label(name="Italy", group=nations, is_in_target=True)
        LabelParent.objects.create(label=italy, parent=europe)
        attribute(self.ch, italy)

        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.ch.pk}))
        self.assertContains(response, "Nation:</span>Italy")
        # Europe is never linked to the channel — it is inherited through Italy.
        self.assertContains(response, "Continents:</span>Europe")


# ─── VacanciesView ─────────────────────────────────────────────────────────────


class VacanciesViewTests(TestCase):
    """The vacancies list "Orphaned amplifiers" figure uses the same canonical
    definition as the per-channel vacancy-analysis card: DISTINCT in-target channels
    that forwarded from the vacancy *within the before-window*, counted period-aware
    over *alive* messages (shared ``orphaned_amplifier_pks`` helper). Regression both
    for the old subquery that returned one arbitrary amplifier's message count and for
    the later all-time count that ignored the window / lost / period filters."""

    def setUp(self) -> None:
        self.org = make_label(name="Org", is_in_target=True)
        self.vacancy_ch = make_channel(telegram_id=1, label=self.org, title="Vacancy")
        self.amp1 = make_channel(telegram_id=2, label=self.org, title="Amp1")
        self.amp2 = make_channel(telegram_id=3, label=self.org, title="Amp2")
        self.outsider = make_channel(telegram_id=4, title="Outsider")  # not in-target
        self.amp_pre = make_channel(telegram_id=5, label=self.org, title="AmpPreWindow")
        self.amp_lost = make_channel(telegram_id=6, label=self.org, title="AmpLost")
        # Closure 2024-01-01 → default 12-month before-window is [2023-01-01, 2024-01-01).
        in_window = datetime.datetime(2023, 6, 15, tzinfo=datetime.timezone.utc)
        # amp1 forwards from the vacancy 3 times, amp2 once → 2 distinct amplifiers.
        for tid in (1, 2, 3):
            Message.objects.create(telegram_id=tid, channel=self.amp1, forwarded_from=self.vacancy_ch, date=in_window)
        Message.objects.create(telegram_id=1, channel=self.amp2, forwarded_from=self.vacancy_ch, date=in_window)
        # A non-in-target forwarder must not be counted.
        Message.objects.create(telegram_id=1, channel=self.outsider, forwarded_from=self.vacancy_ch, date=in_window)
        # A forward before the before-window must not be counted (matches the card).
        Message.objects.create(
            telegram_id=1,
            channel=self.amp_pre,
            forwarded_from=self.vacancy_ch,
            date=datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc),
        )
        # A lost forward inside the window must not be counted (alive-only).
        Message.objects.create(
            telegram_id=1, channel=self.amp_lost, forwarded_from=self.vacancy_ch, date=in_window, is_lost=True
        )
        ChannelVacancy.objects.create(channel=self.vacancy_ch, closure_date=datetime.date(2024, 1, 1))

    def test_orphaned_amplifier_count_is_distinct_in_target_channels(self) -> None:
        response = self.client.get(reverse("channel-vacancies"))
        self.assertEqual(response.status_code, 200)
        rows = response.context["vacancies"]
        self.assertEqual(len(rows), 1)
        # 2 distinct amplifiers (amp1, amp2): not amp1's 3 messages, not the total
        # forwards, and the non-in-target outsider, the pre-window forwarder, and the
        # lost forwarder are all excluded — matching the vacancy-analysis card.
        self.assertEqual(rows[0]["orphaned_amplifier_count"], 2)

    def test_vacancy_self_forward_does_not_make_it_its_own_orphan(self) -> None:
        # The (in-target, not lost) vacancy re-posting itself inside the window is not
        # amplification — it must not count as one of its own orphaned amplifiers.
        Message.objects.create(
            telegram_id=1,
            channel=self.vacancy_ch,
            forwarded_from=self.vacancy_ch,
            date=datetime.datetime(2023, 6, 20, tzinfo=datetime.timezone.utc),
        )
        response = self.client.get(reverse("channel-vacancies"))
        self.assertEqual(response.context["vacancies"][0]["orphaned_amplifier_count"], 2)


# ─── SoftPaginator ─────────────────────────────────────────────────────────────


class SoftPaginatorTests(TestCase):
    @staticmethod
    def _make(count: int = 100, per_page: int = 10) -> SoftPaginator:
        return SoftPaginator(range(count), per_page)

    def test_valid_page_returns_page(self) -> None:
        p = self._make()
        self.assertEqual(p.page(1).number, 1)

    def test_softlimit_redirects_out_of_range_to_last_page(self) -> None:
        p = self._make()
        self.assertEqual(p.page(9999, softlimit=True).number, p.num_pages)

    def test_without_softlimit_raises_invalid_page(self) -> None:
        with self.assertRaises(InvalidPage):
            self._make().page(9999, softlimit=False)

    def test_non_numeric_string_raises_invalid_page(self) -> None:
        with self.assertRaises(InvalidPage):
            self._make().page("not_a_number")

    def test_negative_page_raises_invalid_page(self) -> None:
        with self.assertRaises(InvalidPage):
            self._make().page(-1)


# ─── DiggPaginator / DiggPage ──────────────────────────────────────────────────


class DiggPaginatorTests(TestCase):
    @staticmethod
    def _make(count: int = 100, per_page: int = 10) -> DiggPaginator:
        return DiggPaginator(range(count), per_page)

    def test_page_returns_digg_page_instance(self) -> None:
        self.assertIsInstance(self._make().page(1), DiggPage)

    def test_out_of_range_soft_redirects_to_last(self) -> None:
        p = self._make()
        self.assertEqual(p.page(9999).number, p.num_pages)

    def test_elided_page_range_includes_page_one(self) -> None:
        self.assertIn(1, list(self._make().page(1).elided_page_range()))

    def test_elided_page_range_includes_current_page(self) -> None:
        self.assertIn(5, list(self._make().page(5).elided_page_range()))

    def test_correct_objects_on_last_partial_page(self) -> None:
        p = DiggPaginator(range(25), 10)
        self.assertEqual(len(p.page(3).object_list), 5)


# ---------------------------------------------------------------------------
# Album / grouped_id behaviour
# ---------------------------------------------------------------------------


class MessageAlbumTests(TestCase):
    """Tests for Telegram media-group (album) collapsing.

    Telegram emits each photo/video of an album as a separate Message with the
    same ``grouped_id``. The view layer hides every album member except the
    head, and the head exposes ``album_pictures`` etc. that span every sibling.
    """

    def setUp(self) -> None:
        from webapp.models import MessagePicture

        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=10, label=self.org)
        # Album of three messages sharing grouped_id=999
        self.head = Message.objects.create(telegram_id=100, channel=self.channel, grouped_id=999, message="caption")
        self.tail1 = Message.objects.create(telegram_id=101, channel=self.channel, grouped_id=999)
        self.tail2 = Message.objects.create(telegram_id=102, channel=self.channel, grouped_id=999)
        # Standalone message — no grouped_id
        self.standalone = Message.objects.create(telegram_id=200, channel=self.channel, grouped_id=None)
        # Attach one picture to each message so the album-wide gallery is testable
        for msg in (self.head, self.tail1, self.tail2, self.standalone):
            MessagePicture.objects.create(message=msg, telegram_id=msg.telegram_id, picture="x.jpg")

    def test_is_album_flag(self) -> None:
        self.assertTrue(self.head.is_album)
        self.assertTrue(self.tail1.is_album)
        self.assertFalse(self.standalone.is_album)

    def test_album_size(self) -> None:
        self.assertEqual(self.head.album_size, 3)
        self.assertEqual(self.tail1.album_size, 3)
        self.assertEqual(self.standalone.album_size, 1)

    def test_album_pictures_combines_siblings_for_head(self) -> None:
        pics = self.head.album_pictures
        # Head sees pictures from all three album members in telegram_id order
        self.assertEqual([p.message_id for p in pics], [self.head.id, self.tail1.id, self.tail2.id])

    def test_album_pictures_for_standalone_returns_only_self(self) -> None:
        self.assertEqual([p.message_id for p in self.standalone.album_pictures], [self.standalone.id])

    def test_exclude_album_tails_keeps_head_and_standalone_only(self) -> None:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        # lost=include keeps everything; default lost=exclude is the same here
        # since none of the messages are lost.
        params = QueryDict("lost=include")
        visible_ids = set(_apply_message_options(qs, params).values_list("id", flat=True))
        self.assertEqual(visible_ids, {self.head.id, self.standalone.id})

    def test_attach_album_data_avoids_n_plus_one(self) -> None:
        """Bulk-loading album media should issue 6 queries regardless of page size."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        # A page-of-three (one album head + standalone): media access without
        # the bulk loader fires per-property queries; with it, those queries
        # are replaced by 6 batched fetches in attach_album_data itself.
        page = list(
            Message.objects.filter(channel=self.channel, grouped_id__isnull=False)
            .exclude(telegram_id__in=[self.tail1.telegram_id, self.tail2.telegram_id])
            .union(Message.objects.filter(pk=self.standalone.pk))
            .order_by("telegram_id")
        )
        self.assertEqual({m.pk for m in page}, {self.head.pk, self.standalone.pk})

        with CaptureQueriesContext(connection) as ctx:
            Message.attach_album_data(page)
            attach_queries = len(ctx.captured_queries)
            for msg in page:
                _ = msg.album_pictures
                _ = msg.album_videos
                _ = msg.album_audios
                _ = msg.album_stickers
                _ = msg.album_other_media
                _ = msg.album_size

        # attach_album_data does 1 sibling-Messages query + 5 media-model
        # queries (one per media type) = 6. Subsequent property access on
        # album messages reads the cache (0 queries); on non-album messages
        # it hits the prefetched related set (0 queries here because we
        # never prefetched, but Django still doesn't issue a count for
        # album_size since the message isn't an album).
        self.assertEqual(attach_queries, 6)
        # The standalone (non-album) message will issue one query per
        # media-set property since we didn't prefetch_related; the album
        # head's six property accesses are all cache hits.
        property_access_queries = len(ctx.captured_queries) - attach_queries
        self.assertLessEqual(property_access_queries, 5)  # at most one per media type for the standalone

    def test_attach_album_data_is_idempotent_when_no_albums(self) -> None:
        """No-op fast path when the page has zero album messages."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            Message.attach_album_data([self.standalone])
        self.assertEqual(len(ctx.captured_queries), 0)
        self.assertFalse(hasattr(self.standalone, "_album_cache"))


class AlbumMosaicTests(TestCase):
    """An album's pictures and videos are the tiles of one mosaic, in the order of its messages."""

    def setUp(self) -> None:
        import tempfile

        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.channel = make_channel(telegram_id=12, title="c", label=make_label("Org"))

    def _message(self, telegram_id: int, media_type: str, grouped_id: int | None = 7, stored: bool = True) -> Message:
        from django.core.files.base import ContentFile

        from webapp.models import MessagePicture, MessageVideo

        msg = Message.objects.create(
            telegram_id=telegram_id, channel=self.channel, grouped_id=grouped_id, media_type=media_type
        )
        if stored and media_type == "photo":
            MessagePicture.objects.create(message=msg, telegram_id=900 + telegram_id).picture.save(
                f"p{telegram_id}.jpg", ContentFile(b"jpeg-bytes"), save=True
            )
        elif stored and media_type == "video":
            MessageVideo.objects.create(message=msg, telegram_id=900 + telegram_id).video.save(
                f"v{telegram_id}.mp4", ContentFile(b"mp4-bytes"), save=True
            )
        return msg

    def _page(self) -> str:
        return self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk})).content.decode()

    def test_tiles_follow_the_messages_whatever_their_kind(self) -> None:
        head = self._message(10, "photo")
        video = self._message(11, "video")
        self._message(12, "photo", stored=False)
        self._message(13, "video", stored=False)
        last = self._message(14, "photo")
        tiles = head.album_mosaic
        self.assertEqual(
            [tile["kind"] for tile in tiles], ["picture", "video", "missing_picture", "missing_video", "picture"]
        )
        self.assertEqual([tile["media"] and tile["media"].message_id for tile in tiles][:2], [head.id, video.id])
        self.assertEqual(tiles[-1]["media"].message_id, last.id)
        # The page's bulk loader gives the same tiles as the per-message queries.
        loaded = Message.objects.get(pk=head.pk)
        Message.attach_album_data([loaded])
        self.assertEqual(
            [(t["kind"], t["media"] and t["media"].pk) for t in loaded.album_mosaic],
            [(t["kind"], t["media"] and t["media"].pk) for t in tiles],
        )

    def test_no_mosaic_without_two_tiles_or_a_stored_file(self) -> None:
        alone = self._message(20, "photo", grouped_id=None)
        self.assertEqual(alone.album_mosaic, [])
        # An album whose other message carries no picture or video: one tile.
        single = self._message(30, "photo", grouped_id=8)
        self._message(31, "document", grouped_id=8)
        self.assertEqual(single.album_mosaic, [])
        # No file stored at all.
        unstored = self._message(40, "photo", grouped_id=9, stored=False)
        self._message(41, "video", grouped_id=9, stored=False)
        self.assertEqual(unstored.album_mosaic, [])

    def test_page_draws_the_album_as_one_mosaic(self) -> None:
        from webapp.models import MessagePicture, MessageVideo

        head = self._message(10, "photo")
        self._message(11, "video")
        self._message(12, "photo", stored=False)
        html = self._page()
        self.assertEqual(html.count('<div class="post-album" data-album>'), 1)
        self.assertEqual(html.count("post-album-tile"), 3)
        picture_url = MessagePicture.objects.get(message=head).picture.url
        video_url = MessageVideo.objects.get().video.url
        self.assertIn(
            f'<a href="{picture_url}" class="post-album-tile post-image-link" data-lightbox="post-{head.pk}">', html
        )
        # The video is a link of the same group, which the viewer plays; the tile itself has no controls.
        self.assertIn(
            f'<a href="{video_url}" class="post-album-tile post-image-link" data-lightbox="post-{head.pk}"'
            ' data-lightbox-type="video"',
            html,
        )
        self.assertNotIn("controls", html.split('<div class="post-album" data-album>')[1].split("post-body")[0])
        self.assertIn('title="Image not downloaded"', html)
        self.assertIn("webapp/js/post_album.js", html)

    def test_album_with_no_stored_file_is_one_placeholder_per_kind(self) -> None:
        for telegram_id in (10, 11, 12):
            self._message(telegram_id, "photo", stored=False)
        self._message(13, "video", stored=False)
        html = self._page()
        self.assertNotIn('<div class="post-album"', html)
        self.assertEqual(html.count("3 images not downloaded"), 1)
        self.assertEqual(html.count("Video not downloaded"), 1)

    def test_single_picture_is_drawn_without_a_mosaic(self) -> None:
        self._message(10, "photo", grouped_id=None)
        html = self._page()
        self.assertNotIn('<div class="post-album"', html)
        self.assertIn('class="post-image"', html)


class PinnedMessageFilterTests(TestCase):
    """``?pinned=1`` keeps only messages that are or have been pinned."""

    def setUp(self) -> None:
        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=11, label=self.org)
        self.pinned = Message.objects.create(telegram_id=1, channel=self.channel, pinned=True)
        self.was_pinned = Message.objects.create(
            telegram_id=2, channel=self.channel, pinned=False, has_been_pinned=True
        )
        self.plain = Message.objects.create(telegram_id=3, channel=self.channel)

    def _visible(self, query: str) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        return set(_apply_message_options(qs, QueryDict(query)).values_list("id", flat=True))

    def test_pinned_only_keeps_current_and_past_pins(self) -> None:
        self.assertEqual(self._visible("pinned=1"), {self.pinned.id, self.was_pinned.id})

    def test_no_param_keeps_everything(self) -> None:
        self.assertEqual(self._visible(""), {self.pinned.id, self.was_pinned.id, self.plain.id})

    def test_pinned_marks_options_active_and_survives_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict("pinned=1"))
        self.assertTrue(ctx["pinned"])
        self.assertTrue(ctx["options_active"])
        # original_query feeds the pagination links — the filter must persist.
        self.assertIn("pinned=1", ctx["original_query"])
        self.assertFalse(_message_options_context(QueryDict(""))["options_active"])


class ReplyMessageFilterTests(TestCase):
    """``?replies=include|exclude|only`` filters on the message's reply header."""

    def setUp(self) -> None:
        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=11, label=self.org)
        self.post = Message.objects.create(telegram_id=1, channel=self.channel)
        self.reply = Message.objects.create(telegram_id=2, channel=self.channel, reply_to_msg_id=1)

    def _visible(self, query: str) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        return set(_apply_message_options(qs, QueryDict(query)).values_list("id", flat=True))

    def test_replies_included_by_default(self) -> None:
        self.assertEqual(self._visible(""), {self.post.id, self.reply.id})
        self.assertEqual(self._visible("replies=bogus"), {self.post.id, self.reply.id})

    def test_exclude_and_only(self) -> None:
        self.assertEqual(self._visible("replies=exclude"), {self.post.id})
        self.assertEqual(self._visible("replies=only"), {self.reply.id})

    def test_replies_marks_options_active_and_survives_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict("replies=exclude"))
        self.assertEqual(ctx["replies"], "exclude")
        self.assertTrue(ctx["options_active"])
        self.assertIn("replies=exclude", ctx["original_query"])
        default = _message_options_context(QueryDict(""))
        self.assertEqual(default["replies"], "include")
        self.assertNotIn("replies", default["original_query"])

    def test_search_page_renders_and_filters(self) -> None:
        response = self.client.get(reverse("message-search") + "?replies=only")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([m.id for m in response.context["object_list"]], [self.reply.id])
        self.assertContains(response, 'name="replies" value="only"')


class ForwardMessageFilterTests(TestCase):
    """``?forwards=include|exclude|only`` filters on the forward header, whatever its source."""

    def setUp(self) -> None:
        org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=11, label=org)
        source = make_channel(telegram_id=12)
        when = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
        make = lambda tid, **kw: Message.objects.create(telegram_id=tid, channel=self.channel, **kw)  # noqa: E731
        self.own = make(1)
        self.shares = {
            make(2, forwarded_from=source, fwd_from_channel_post=5).id,  # a stored channel
            make(3, forwarded_from_private=999, fwd_from_channel_post=6).id,  # a private one
            make(4, fwd_from_from_name="Someone", fwd_from_date=when).id,  # a hidden user
        }

    def _visible(self, query: str) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        return set(_apply_message_options(qs, QueryDict(query)).values_list("id", flat=True))

    def test_included_by_default(self) -> None:
        everything = {self.own.id, *self.shares}
        self.assertEqual(self._visible(""), everything)
        self.assertEqual(self._visible("forwards=bogus"), everything)

    def test_exclude_and_only(self) -> None:
        self.assertEqual(self._visible("forwards=exclude"), {self.own.id})
        self.assertEqual(self._visible("forwards=only"), self.shares)

    def test_former_forwards_only_link_still_works(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        self.assertEqual(self._visible("forwards_only=1"), self.shares)
        ctx = _message_options_context(QueryDict("forwards_only=1"))
        self.assertEqual(ctx["forwards"], "only")
        self.assertIn("forwards=only", ctx["original_query"])

    def test_marks_options_active_and_survives_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict("forwards=exclude"))
        self.assertTrue(ctx["options_active"])
        self.assertIn("forwards=exclude", ctx["original_query"])
        default = _message_options_context(QueryDict(""))
        self.assertEqual(default["forwards"], "include")
        self.assertNotIn("forwards", default["original_query"])

    def test_search_page_renders_and_filters(self) -> None:
        response = self.client.get(reverse("message-search") + "?forwards=exclude")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([m.id for m in response.context["object_list"]], [self.own.id])
        self.assertContains(response, 'name="forwards" value="only"')

    def test_channel_page_offers_it_except_on_the_received_tab(self) -> None:
        url = reverse("channel-detail", kwargs={"pk": self.channel.pk})
        response = self.client.get(url + "?forwards=only")
        self.assertEqual({m.id for m in response.context["object_list"]}, self.shares)
        self.assertTrue(response.context["options_active"])
        self.assertContains(response, 'name="forwards" value="exclude"')
        received = self.client.get(url + "?tab=received")
        self.assertNotContains(received, 'name="forwards"')
        self.assertContains(received, 'name="self_ref"')


class EngagementMessageFilterTests(TestCase):
    """``?comments=`` and ``?reactions=`` (any / with / without) filter on Telegram's comment count and
    the reaction total, an album judged as one post."""

    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=11, label=make_label(name="Org", is_in_target=True))
        make = lambda tid, **kw: Message.objects.create(telegram_id=tid, channel=self.channel, **kw)  # noqa: E731
        self.plain = make(1)  # comments off: replies None
        self.no_comment = make(2, replies=0)
        self.commented = make(3, replies=4)
        self.reacted = make(4, replies=0, total_reactions=7)
        self.both = make(5, replies=2, total_reactions=1)
        # An album: Telegram puts its comments and reactions on the first message.
        self.album_head = make(10, grouped_id=99, replies=3, total_reactions=5)
        self.album_tail = make(11, grouped_id=99, replies=0, total_reactions=0)

    def _visible(self, query: str) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        return set(_apply_message_options(qs, QueryDict(query)).values_list("id", flat=True))

    def test_both_by_default(self) -> None:
        everything = {m.id for m in (self.plain, self.no_comment, self.commented, self.reacted, self.both)}
        everything.add(self.album_head.id)
        self.assertEqual(self._visible(""), everything)
        self.assertEqual(self._visible("comments=bogus&reactions=bogus"), everything)

    def test_comments(self) -> None:
        self.assertEqual(self._visible("comments=with"), {self.commented.id, self.both.id, self.album_head.id})
        self.assertEqual(self._visible("comments=without"), {self.plain.id, self.no_comment.id, self.reacted.id})

    def test_reactions(self) -> None:
        self.assertEqual(self._visible("reactions=with"), {self.reacted.id, self.both.id, self.album_head.id})
        self.assertEqual(self._visible("reactions=without"), {self.plain.id, self.no_comment.id, self.commented.id})

    def test_combined(self) -> None:
        self.assertEqual(self._visible("comments=with&reactions=without"), {self.commented.id})
        self.assertEqual(self._visible("comments=without&reactions=with"), {self.reacted.id})

    def test_an_album_is_judged_as_one_post(self) -> None:
        # Without comments must not show the album through its comment-less second message.
        self.assertNotIn(self.album_tail.id, self._visible("comments=without"))
        self.assertNotIn(self.album_tail.id, self._visible("reactions=without"))
        # ... and with the head lost, the album still counts as commented.
        Message.objects.filter(pk=self.album_head.pk).update(is_lost=True)
        self.assertIn(self.album_tail.id, self._visible("comments=with"))

    def test_options_active_and_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict("comments=with&reactions=without"))
        self.assertEqual((ctx["comments"], ctx["reactions"]), ("with", "without"))
        self.assertTrue(ctx["options_active"])
        self.assertIn("comments=with", ctx["original_query"])
        self.assertIn("reactions=without", ctx["original_query"])
        default = _message_options_context(QueryDict(""))
        self.assertEqual((default["comments"], default["reactions"]), ("any", "any"))
        self.assertFalse(default["options_active"])
        self.assertNotIn("comments", default["original_query"])

    def test_pages_render_and_filter(self) -> None:
        response = self.client.get(reverse("message-search") + "?comments=with&reactions=with")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({m.id for m in response.context["object_list"]}, {self.both.id, self.album_head.id})
        self.assertContains(response, 'name="comments" value="with"')
        response = self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk}) + "?comments=without")
        self.assertEqual(response.status_code, 200)


class ReplyTargetLinkTests(TestCase):
    """A reply links to its original — in Pulpit when crawled, always on Telegram."""

    def setUp(self) -> None:
        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=11, label=self.org, username="chan")
        self.post = Message.objects.create(telegram_id=1, channel=self.channel)
        self.reply = Message.objects.create(telegram_id=2, channel=self.channel, reply_to_msg_id=1)
        self.orphan = Message.objects.create(telegram_id=3, channel=self.channel, reply_to_msg_id=99)
        # Same telegram_id in another channel: must not be taken for the target.
        other = make_channel(telegram_id=12, label=self.org)
        Message.objects.create(telegram_id=99, channel=other)

    def test_attach_reply_targets_batches_the_lookup(self) -> None:
        page = list(Message.objects.filter(channel=self.channel).order_by("telegram_id"))
        with self.assertNumQueries(1):
            Message.attach_reply_targets(page)
        with self.assertNumQueries(0):
            targets = {m.telegram_id: m.reply_target for m in page}
        self.assertIsNone(targets[1])
        self.assertEqual(targets[2].pk, self.post.pk)
        self.assertIsNone(targets[3])

    def test_reply_target_without_cache_queries_once(self) -> None:
        reply = Message.objects.get(pk=self.reply.pk)
        self.assertEqual(reply.reply_target.pk, self.post.pk)
        self.assertEqual(reply.reply_to_telegram_url, "https://t.me/chan/1")
        self.assertEqual(self.post.reply_to_telegram_url, "")

    def test_post_card_links_to_original(self) -> None:
        response = self.client.get(reverse("message-search") + "?replies=only")
        jump = reverse("message-jump", kwargs={"channel_pk": self.channel.pk, "telegram_id": 1})
        self.assertContains(response, f'href="{jump}"')
        self.assertContains(response, 'href="https://t.me/chan/1"')
        # The uncrawled target gets the Telegram link only.
        self.assertContains(response, 'href="https://t.me/chan/99"')
        self.assertNotContains(
            response, reverse("message-jump", kwargs={"channel_pk": self.channel.pk, "telegram_id": 99})
        )
        self.assertContains(response, "(not crawled)")


class CrossChatReplyTests(TestCase):
    """``reply_to_peer_id`` points a reply at a message in another chat."""

    def setUp(self) -> None:
        from webapp.models.telegram_models import CHANNEL_PEER_MARK

        self.mark = CHANNEL_PEER_MARK
        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=11, label=self.org, username="chan")
        self.other = make_channel(telegram_id=12, label=self.org, username="other", title="Other channel")
        Message.objects.create(telegram_id=5, channel=self.channel)  # same id, wrong chat
        self.original = Message.objects.create(telegram_id=5, channel=self.other)
        peer = -(self.mark + 12)
        self.stored = Message.objects.create(
            telegram_id=1, channel=self.channel, reply_to_msg_id=5, reply_to_peer_id=peer
        )
        self.unknown = Message.objects.create(
            telegram_id=2, channel=self.channel, reply_to_msg_id=8, reply_to_peer_id=-(self.mark + 4242)
        )
        self.user_chat = Message.objects.create(
            telegram_id=3, channel=self.channel, reply_to_msg_id=9, reply_to_peer_id=777
        )

    def test_channel_id_from_peer_id(self) -> None:
        from webapp.models.telegram_models import channel_id_from_peer_id

        self.assertEqual(channel_id_from_peer_id(-(self.mark + 1234567890)), 1234567890)
        self.assertIsNone(channel_id_from_peer_id(777))  # user
        self.assertIsNone(channel_id_from_peer_id(-4567))  # basic group
        self.assertIsNone(channel_id_from_peer_id(None))

    def test_attach_reply_targets_resolves_the_other_chat(self) -> None:
        page = list(Message.objects.filter(channel=self.channel, reply_to_msg_id__isnull=False).order_by("telegram_id"))
        with self.assertNumQueries(2):
            Message.attach_reply_targets(page)
        with self.assertNumQueries(0):
            resolved = {m.telegram_id: (m.reply_chat, m.reply_target, m.reply_to_telegram_url) for m in page}
        self.assertEqual(resolved[1][0].pk, self.other.pk)
        self.assertEqual(resolved[1][1].pk, self.original.pk)
        self.assertEqual(resolved[1][2], "https://t.me/other/5")
        # A channel Pulpit never stored: private-link form, no target.
        self.assertEqual(resolved[2][:2], (None, None))
        self.assertEqual(resolved[2][2], "https://t.me/c/4242/8")
        # A user chat: nothing to link.
        self.assertEqual(resolved[3], (None, None, ""))

    def test_uncached_properties_agree(self) -> None:
        reply = Message.objects.get(pk=self.stored.pk)
        self.assertEqual(reply.reply_target.pk, self.original.pk)
        self.assertTrue(reply.reply_to_channel_peer)
        self.assertFalse(Message.objects.get(pk=self.user_chat.pk).reply_to_channel_peer)

    def test_post_card_names_the_other_chat(self) -> None:
        response = self.client.get(reverse("message-search") + "?replies=only")
        jump = reverse("message-jump", kwargs={"channel_pk": self.other.pk, "telegram_id": 5})
        self.assertContains(response, f'href="{jump}"')
        self.assertContains(response, f'in <a href="{self.other.get_absolute_url()}">Other channel</a>')
        self.assertContains(response, 'href="https://t.me/other/5"')
        self.assertContains(response, "in another channel")
        self.assertContains(response, 'href="https://t.me/c/4242/8"')
        self.assertContains(response, "in another chat")
        self.assertNotContains(response, "https://t.me/chan/9")


class ChannelListViewTests(TestCase):
    def test_label_filter_excludes_container_group_labels(self) -> None:
        # Even when the primary group is a container, its labels can never be held
        # by channels — offering them as filter options would always match nothing.
        continents = LabelGroup.objects.create(name="Continents", is_container=True, is_primary=True)
        make_label(name="Europe", group=continents, is_in_target=True)
        response = self.client.get(reverse("channel-list"))
        self.assertEqual([label.name for label in response.context["labels"]], [])

    def test_renders_type_filter_and_row_types(self) -> None:
        org = make_label(name="Org", is_in_target=True)
        make_channel(telegram_id=1, label=org, title="Broadcast")
        # A megagroup is outside DEFAULT_CHANNEL_TYPES, so it renders in the
        # "Excluded from analysis" section — with its data-type all the same.
        make_channel(telegram_id=2, label=org, title="Super", megagroup=True)
        response = self.client.get(reverse("channel-list"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('class="channel-type-box"', content)
        self.assertIn('data-type="CHANNEL"', content)
        self.assertIn('data-type="GROUP"', content)


class ChannelTypeKeyTests(TestCase):
    """``channel_type_key`` buckets exactly like ``channel_type_filter``."""

    def test_buckets(self) -> None:
        cases = [
            (Channel(telegram_id=1), "CHANNEL"),  # broadcast default
            (Channel(telegram_id=2, broadcast=False), "CHANNEL"),  # unknown counts as CHANNEL
            (Channel(telegram_id=3, megagroup=True), "GROUP"),
            (Channel(telegram_id=4, gigagroup=True), "GROUP"),
            (Channel(telegram_id=5, is_user_account=True), "USER"),
        ]
        for channel, expected in cases:
            self.assertEqual(channel.channel_type_key, expected)

    def test_agrees_with_channel_type_filter(self) -> None:
        from webapp.utils.channel_types import channel_type_filter

        make_channel(telegram_id=1)
        make_channel(telegram_id=2, broadcast=False)
        make_channel(telegram_id=3, megagroup=True)
        make_channel(telegram_id=4, gigagroup=True)
        make_channel(telegram_id=5, is_user_account=True)
        for key in ("CHANNEL", "GROUP", "USER"):
            by_filter = set(Channel.objects.filter(channel_type_filter([key])).values_list("pk", flat=True))
            by_property = {c.pk for c in Channel.objects.all() if c.channel_type_key == key}
            self.assertEqual(by_filter, by_property, key)


class AlbumMissingMediaTests(TestCase):
    """The gallery must show a placeholder per sibling whose media never
    downloaded — otherwise an album of 1 photo + 2 undownloaded videos
    visually renders as just the photo, dropping two items silently."""

    def setUp(self) -> None:
        from webapp.models import MessagePicture, MessageVideo

        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=20, label=self.org)
        # Album of 3 siblings: 1 photo (downloaded) + 2 videos (NOT downloaded).
        self.head = Message.objects.create(telegram_id=300, channel=self.channel, grouped_id=777, media_type="photo")
        self.video1 = Message.objects.create(telegram_id=301, channel=self.channel, grouped_id=777, media_type="video")
        self.video2 = Message.objects.create(telegram_id=302, channel=self.channel, grouped_id=777, media_type="video")
        MessagePicture.objects.create(message=self.head, telegram_id=300, picture="head.jpg")
        # Empty-file video row (e.g. crawled but file went missing) counts as missing too.
        MessageVideo.objects.create(message=self.video1, telegram_id=301, video="")

    def test_missing_videos_for_undownloaded_siblings(self) -> None:
        # Head sees its 1 picture (present) and 0 video files (both siblings missing).
        self.assertEqual(len(self.head.album_pictures), 1)
        self.assertEqual(len(self.head.album_videos), 1)  # video1 row exists with empty file
        self.assertEqual(self.head.album_missing_pictures, [])
        self.assertEqual(len(self.head.album_missing_videos), 2)  # video1 (empty file) + video2 (no row)

    def test_no_placeholders_when_everything_downloaded(self) -> None:
        from webapp.models import MessageVideo

        # Fill the empty file on video1 and add the missing row for video2.
        v1 = MessageVideo.objects.get(message=self.video1)
        v1.video = "v1.mp4"
        v1.save()
        MessageVideo.objects.create(message=self.video2, telegram_id=302, video="v2.mp4")
        self.assertEqual(self.head.album_missing_pictures, [])
        self.assertEqual(self.head.album_missing_videos, [])

    def test_missing_picture_on_standalone_post(self) -> None:
        """The placeholder logic also covers non-album messages."""
        lone = Message.objects.create(telegram_id=400, channel=self.channel, grouped_id=None, media_type="photo")
        # No MessagePicture row at all ⇒ one placeholder expected.
        self.assertEqual(len(lone.album_missing_pictures), 1)
        self.assertEqual(lone.album_missing_videos, [])

    def test_attach_album_data_caches_sibling_type_counts(self) -> None:
        """The bulk loader must populate `_album_sibling_type_counts` so the
        per-type placeholder properties don't re-query the database."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        Message.attach_album_data([self.head])
        with CaptureQueriesContext(connection) as ctx:
            _ = self.head.album_missing_pictures
            _ = self.head.album_missing_videos
            _ = self.head.album_missing_audios
            _ = self.head.album_missing_stickers
            _ = self.head.album_missing_other_media
        self.assertEqual(len(ctx.captured_queries), 0)


# ─── purge_out_of_target_messages ──────────────────────────────────────────────


class PurgeKeepsChannelsUnderReviewTests(TestCase):
    def test_a_channel_flagged_for_review_keeps_its_messages(self) -> None:
        from webapp.management.commands.purge_out_of_target_messages import find_purgeable_messages

        flagged = make_channel(telegram_id=7001, title="Open question", needs_review=True)
        unflagged = make_channel(telegram_id=7002, title="Out")
        kept = Message.objects.create(
            telegram_id=1, channel=flagged, date=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
        )
        gone = Message.objects.create(
            telegram_id=1, channel=unflagged, date=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
        )
        purgeable = set(find_purgeable_messages().values_list("pk", flat=True))
        self.assertNotIn(kept.pk, purgeable)
        self.assertIn(gone.pk, purgeable)


class PurgeOutOfTargetTests(TestCase):
    """``purge_out_of_target_messages`` deletes the right rows and the right files."""

    def setUp(self) -> None:
        import tempfile

        from django.core.files.base import ContentFile
        from django.test import override_settings

        from webapp.models import MessagePicture

        # Sandbox MEDIA_ROOT to a temp dir — without this, ``self.pic.picture.save``
        # below lands in the real media tree (e.g. ``media/channels/5/message/200.jpg``)
        # and leaves a 15-byte ``fake-jpeg-bytes`` file behind on every test run.
        # Each subsequent run collides on the path and Django generates a suffix,
        # producing accumulating orphans like ``200_XxXxXxX.jpg``.
        self._media_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._media_tmp.cleanup)
        self._media_override = override_settings(MEDIA_ROOT=self._media_tmp.name)
        self._media_override.enable()
        self.addCleanup(self._media_override.disable)

        # An in-target organisation; channels under it survive the purge.
        self.in_target_org = make_label(name="Org-A", is_in_target=True)
        # Plain in-target channel — survives.
        self.healthy = make_channel(telegram_id=1, title="healthy", label=self.in_target_org)
        # Marked in-target but currently lost — MUST survive (Bug 1).
        self.lost = make_channel(telegram_id=2, title="lost-chan", label=self.in_target_org, is_lost=True)
        # Marked in-target but currently private — MUST survive (Bug 1).
        self.private = make_channel(telegram_id=3, title="private-chan", label=self.in_target_org, is_private=True)
        # Marked in-target but a gigagroup (excluded by DEFAULT_CHANNEL_TYPES=CHANNEL) — MUST survive (Bug 1).
        self.giga = make_channel(telegram_id=4, title="giga-chan", label=self.in_target_org, gigagroup=True)
        # Out-of-target organisation; channels under it get purged unless they're forward sources.
        self.out_org = make_label(name="Org-B", is_in_target=False)
        self.purgeable = make_channel(telegram_id=5, title="purge-me", label=self.out_org)
        # Forward source — out-of-target but referenced by an in-target message (Bug 2 fix).
        self.fwd_source = make_channel(telegram_id=6, title="fwd-source", label=self.out_org)
        # Mention target — out-of-target, linked only via the references M2M.
        self.mention_target = make_channel(telegram_id=7, title="mention-target", label=self.out_org)

        # Messages: each surviving channel gets one, plus the purgeable + fwd_source ones.
        Message.objects.create(telegram_id=100, channel=self.healthy)
        Message.objects.create(telegram_id=101, channel=self.lost)
        Message.objects.create(telegram_id=102, channel=self.private)
        Message.objects.create(telegram_id=103, channel=self.giga)
        self.purge_msg = Message.objects.create(telegram_id=200, channel=self.purgeable)
        self.fwd_msg = Message.objects.create(telegram_id=201, channel=self.fwd_source)
        self.mention_msg = Message.objects.create(telegram_id=202, channel=self.mention_target)

        # The healthy in-target channel has a message that forwards-from fwd_source.
        Message.objects.create(telegram_id=104, channel=self.healthy, forwarded_from=self.fwd_source)
        # And another in-target message that *mentions* mention_target via references M2M.
        mention_in_target = Message.objects.create(telegram_id=105, channel=self.healthy)
        mention_in_target.references.add(self.mention_target)

        # Attach one picture to the purgeable message so we can assert the file
        # is unlinked from disk (and not just from the DB).
        self.pic = MessagePicture.objects.create(message=self.purge_msg, telegram_id=999)
        self.pic.picture.save("purgeable.jpg", ContentFile(b"fake-jpeg-bytes"), save=True)

    def _run_purge(self, **kwargs):
        from webapp.management.commands.purge_out_of_target_messages import purge

        # The media files here were written moments ago: skip the recent-file grace
        # period unless a test asks for it (test_recently_written_media_file_left_on_disk).
        kwargs.setdefault("grace_seconds", 0)
        return purge(**kwargs)

    def test_dry_run_changes_nothing(self) -> None:
        before = Message.objects.count()
        report = self._run_purge(dry_run=True)
        self.assertEqual(Message.objects.count(), before)
        self.assertEqual(report.candidate_messages, 2)  # purge_msg + mention_msg
        self.assertEqual(report.candidate_media_files, 1)
        self.assertEqual(report.deleted_messages, 0)

    def test_marked_in_target_kept_even_when_lost_or_private_or_wrong_type(self) -> None:
        """Bug 1 fix: lost/private/wrong-type channels still keep their messages."""
        self._run_purge()
        for ch in (self.healthy, self.lost, self.private, self.giga):
            self.assertTrue(
                Message.objects.filter(channel=ch).exists(),
                f"channel {ch.title} lost its messages despite being marked in-target",
            )

    def test_forward_source_messages_kept(self) -> None:
        """Bug 2 fix: forward-source channel survives because in-target msgs forward from it."""
        self._run_purge()
        self.assertTrue(Message.objects.filter(pk=self.fwd_msg.pk).exists())

    def test_purgeable_channel_messages_deleted(self) -> None:
        self._run_purge()
        self.assertFalse(Message.objects.filter(pk=self.purge_msg.pk).exists())

    def test_tagged_message_and_its_album_kept(self) -> None:
        """A tag declares the message worth keeping — with its album siblings, whose media the card shows."""
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        head = Message.objects.create(telegram_id=210, channel=self.purgeable, grouped_id=77)
        tail = Message.objects.create(telegram_id=211, channel=self.purgeable, grouped_id=77)
        other_album = Message.objects.create(telegram_id=212, channel=self.purgeable, grouped_id=78)
        tag = MessageTag.objects.create(name="keep")
        tag_post(self.purge_msg, tag)
        tag_post(head, tag)
        self._run_purge()
        self.assertTrue(Message.objects.filter(pk=self.purge_msg.pk).exists())
        self.assertEqual(Message.objects.filter(pk__in=[head.pk, tail.pk]).count(), 2)
        self.assertFalse(Message.objects.filter(pk=other_album.pk).exists())

    def test_share_of_a_tagged_post_kept(self) -> None:
        """Tagging the original keeps its shares, even in a channel the purge would otherwise empty."""
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        share = Message.objects.create(
            telegram_id=203, channel=self.mention_target, forwarded_from=self.purgeable, fwd_from_channel_post=200
        )
        tag_post(self.purge_msg, MessageTag.objects.create(name="keep"))
        self._run_purge()
        self.assertEqual(Message.objects.filter(pk__in=[self.purge_msg.pk, share.pk]).count(), 2)

    def test_tagged_share_of_a_still_pending_source_kept(self) -> None:
        """A share whose source lookup stayed pending across runs is linked to its tag, so it survives."""
        from webapp.management.commands.purge_out_of_target_messages import find_purgeable_messages
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        share = Message.objects.create(
            telegram_id=204, channel=self.mention_target, pending_forward_telegram_id=777, fwd_from_channel_post=5
        )
        tag_post(share, MessageTag.objects.create(name="keep"))
        self.assertFalse(find_purgeable_messages().filter(pk=share.pk).exists())
        self._run_purge()
        self.assertTrue(Message.objects.filter(pk=share.pk).exists())

    def test_environment_channel_messages_kept(self) -> None:
        """A channel reached by ``crawl_channels --environment`` keeps every message, like to_inspect."""
        env = Channel.objects.create(telegram_id=8, title="env-chan", environment_depth=2)
        env_msg = Message.objects.create(telegram_id=300, channel=env)
        # Environment-marked *and* in target with a narrow period: out-of-period messages survive too.
        env_in_target = make_channel(
            telegram_id=9,
            title="env-in-target",
            label=self.in_target_org,
            attribution_start=datetime.date(2023, 1, 1),
            attribution_end=datetime.date(2023, 12, 31),
            environment_depth=1,
        )
        old_msg = Message.objects.create(
            telegram_id=301,
            channel=env_in_target,
            date=datetime.datetime(2020, 6, 1, tzinfo=datetime.timezone.utc),
        )
        report = self._run_purge()
        self.assertTrue(Message.objects.filter(pk=env_msg.pk).exists())
        self.assertTrue(Message.objects.filter(pk=old_msg.pk).exists())
        self.assertEqual(report.deleted_messages, 2)  # purge_msg + mention_msg, unchanged

    def test_shared_media_file_kept_when_referenced_by_surviving_message(self) -> None:
        """A file shared (same Telegram file id ⇒ same path) by a purged out-of-target
        message and a kept in-target message must survive — only its purged row goes."""
        import os

        from django.core.files.base import ContentFile

        from webapp.models import MessagePicture

        # Same telegram_id ⇒ both rows resolve to the same on-disk path (photos/888.jpg).
        kept_msg = Message.objects.create(telegram_id=300, channel=self.healthy)
        kept_pic = MessagePicture.objects.create(message=kept_msg, telegram_id=888)
        kept_pic.picture.save("shared.jpg", ContentFile(b"shared-bytes"), save=True)
        shared_path = kept_pic.picture.path
        purged_pic = MessagePicture.objects.create(message=self.purge_msg, telegram_id=888)
        purged_pic.picture.save("shared.jpg", ContentFile(b"shared-bytes"), save=True)
        self.assertEqual(kept_pic.picture.name, purged_pic.picture.name)  # same shared path

        self._run_purge()

        self.assertFalse(MessagePicture.objects.filter(pk=purged_pic.pk).exists())  # purged row gone
        self.assertTrue(MessagePicture.objects.filter(pk=kept_pic.pk).exists())  # kept row stays
        self.assertTrue(os.path.exists(shared_path), "shared media file was deleted out from under a surviving message")

    def test_purge_stays_under_the_sqlite_variable_limit(self) -> None:
        """More candidates than SQLite binds per statement: preview and run work in chunks, and a
        file shared across chunks is reference-counted over the whole purge, not per chunk."""
        import sqlite3
        from pathlib import Path

        from django.conf import settings
        from django.db import connection

        from webapp.management.commands import purge_out_of_target_messages as purge_mod
        from webapp.models import MessagePicture

        if connection.vendor != "sqlite":
            self.skipTest("SQLite bound-variable limit")
        Message.objects.bulk_create([Message(telegram_id=1000 + i, channel=self.purgeable) for i in range(150)])
        purged = list(Message.objects.filter(channel=self.purgeable, telegram_id__gte=1000).order_by("pk"))
        photos = Path(settings.MEDIA_ROOT) / "photos"
        photos.mkdir(exist_ok=True)
        (photos / "777.jpg").write_bytes(b"purged rows only")
        (photos / "778.jpg").write_bytes(b"shared with a kept row")
        # Both files are referenced from the first and the last purged message — different chunks.
        for msg in (purged[0], purged[-1]):
            MessagePicture.objects.create(message=msg, telegram_id=777, picture="photos/777.jpg")
            MessagePicture.objects.create(message=msg, telegram_id=778, picture="photos/778.jpg")
        kept = Message.objects.create(telegram_id=400, channel=self.healthy)
        MessagePicture.objects.create(message=kept, telegram_id=778, picture="photos/778.jpg")

        connection.ensure_connection()
        raw = connection.connection
        old_limit = raw.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 100)
        try:
            with mock.patch.object(purge_mod, "_CHUNK_SIZE", 40):
                preview = self._run_purge(dry_run=True)
                report = self._run_purge()
        finally:
            raw.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, old_limit)

        self.assertEqual(preview.candidate_messages, 152)  # 150 + purge_msg + mention_msg
        self.assertEqual(preview.candidate_media_files, 2)  # purgeable.jpg + 777.jpg
        self.assertEqual(report.deleted_messages, 152)
        self.assertEqual(report.removed_files, 2)
        self.assertFalse((photos / "777.jpg").exists())
        self.assertTrue((photos / "778.jpg").exists())
        self.assertTrue(MessagePicture.objects.filter(message=kept).exists())

    def test_file_linked_to_a_new_row_during_the_purge_survives(self) -> None:
        """A crawl reusing the file for a new message (``_existing_sibling_file``) after the
        candidates were collected keeps it: each file is re-checked against the DB before unlinking."""
        import os

        from webapp.management.commands import purge_out_of_target_messages as purge_mod
        from webapp.models import MessagePicture

        path = self.pic.picture.path
        real_collect = purge_mod.collect_media_files

        def collect_then_crawler_links(*args, **kwargs):
            files = real_collect(*args, **kwargs)
            fresh = Message.objects.create(telegram_id=401, channel=self.healthy)
            MessagePicture.objects.create(message=fresh, telegram_id=999, picture=self.pic.picture.name)
            return files

        with mock.patch.object(purge_mod, "collect_media_files", side_effect=collect_then_crawler_links):
            report = self._run_purge()
        self.assertFalse(Message.objects.filter(pk=self.purge_msg.pk).exists())
        self.assertEqual(report.candidate_media_files, 1)
        self.assertEqual(report.removed_files, 0)
        self.assertEqual(report.skipped_files, 1)
        self.assertTrue(os.path.exists(path), "a file a new row references was unlinked")

    def test_recently_written_media_file_left_on_disk(self) -> None:
        """A file touched within the grace period may be mid-download by a crawl: its row goes, the file stays."""
        import os

        report = self._run_purge(grace_seconds=3600)
        self.assertFalse(Message.objects.filter(pk=self.purge_msg.pk).exists())
        self.assertEqual(report.removed_files, 0)
        self.assertEqual(report.skipped_files, 1)
        self.assertTrue(os.path.exists(self.pic.picture.path))

    def test_mention_only_target_messages_deleted(self) -> None:
        """Channels reached only via t.me/ mentions don't shield their messages from the purge.

        The Channel row itself stays (it's used as a dead-leaf node in structural analysis);
        only its crawled messages go.
        """
        self._run_purge()
        self.assertFalse(Message.objects.filter(pk=self.mention_msg.pk).exists())
        # The Channel itself survives — it's still referenceable for analysis.
        self.assertTrue(Channel.objects.filter(pk=self.mention_target.pk).exists())

    def test_media_file_removed_from_disk(self) -> None:
        """Bug 3 fix: the actual .jpg file gets unlinked, not just the DB row."""
        import os

        # ``self.pic.picture`` was saved in setUp using whatever MEDIA_ROOT was
        # active then; the path is absolute so we can re-check it here.
        path = self.pic.picture.path
        self.assertTrue(os.path.exists(path), "test setup did not create the file")
        try:
            report = self._run_purge()
            self.assertEqual(report.removed_files, 1)
            self.assertFalse(os.path.exists(path))
        finally:
            # Belt-and-braces: if the purge failed mid-test, clean up the orphan.
            if os.path.exists(path):
                os.unlink(path)

    def test_refuses_when_no_in_target_channels(self) -> None:
        """Refuse to delete every message when no channel is marked in-target."""
        from django.core.management.base import CommandError

        self.in_target_org.is_in_target = False
        self.in_target_org.save()
        Channel.objects.update(to_inspect=False)
        with self.assertRaises(CommandError):
            self._run_purge()
        # Nothing was touched.
        self.assertGreater(Message.objects.count(), 0)

    def test_to_inspect_protects_channel(self) -> None:
        """A channel under a non-in-target org but with to_inspect=True keeps its crawled messages."""
        ch = make_channel(telegram_id=999, title="inspect-protected", label=self.out_org, to_inspect=True)
        msg = Message.objects.create(telegram_id=900, channel=ch)
        self._run_purge()
        self.assertTrue(Message.objects.filter(pk=msg.pk).exists())


# ─── purge_orphan_media ────────────────────────────────────────────────────────


class PurgeOrphanMediaTests(TestCase):
    """``purge_orphan_media`` removes only un-referenced files under media/channels."""

    def _make_layout(self, media_root: str):
        """Plant one referenced file + one orphan + one out-of-scope file."""
        import os
        from pathlib import Path

        from django.core.files.base import ContentFile

        from webapp.models import MessagePicture

        self.org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=1, label=self.org, username="ch")
        msg = Message.objects.create(telegram_id=1, channel=self.channel)
        pic = MessagePicture.objects.create(message=msg, telegram_id=1)
        pic.picture.save("kept.jpg", ContentFile(b"referenced bytes"), save=True)
        self.referenced_path = Path(pic.picture.path)

        # Orphan inside channels/ (target of cleanup).
        channels_dir = Path(media_root) / "channels"
        orphan_dir = channels_dir / "ch" / "message"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        self.orphan_path = orphan_dir / "orphan.jpg"
        self.orphan_path.write_bytes(b"orphan bytes")

        # Empty-on-cleanup directory: an isolated subdir under channels/ that will be empty
        # once we delete its only file.
        empty_parent = channels_dir / "abandoned" / "message"
        empty_parent.mkdir(parents=True, exist_ok=True)
        self.empty_parent_orphan = empty_parent / "lone.jpg"
        self.empty_parent_orphan.write_bytes(b"lone")
        self.empty_parent = empty_parent

        # Out-of-scope file: lives directly under MEDIA_ROOT (not under channels/),
        # so the cleanup must not touch it.
        outside = Path(media_root) / "exports"
        outside.mkdir(parents=True, exist_ok=True)
        self.outside_path = outside / "user-managed.txt"
        self.outside_path.write_bytes(b"do not touch")

        # Symlink pointing at the referenced file: the cleanup must skip symlinks.
        if hasattr(os, "symlink"):
            self.symlink_path = channels_dir / "ch" / "message" / "link.jpg"
            try:
                self.symlink_path.symlink_to(self.referenced_path)
            except OSError:
                self.symlink_path = None
        else:
            self.symlink_path = None

    def test_dry_run_reports_orphans_without_deleting(self) -> None:
        import tempfile

        from django.test import override_settings

        from webapp.management.commands.purge_orphan_media import purge_orphans

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._make_layout(media_root)
            report = purge_orphans(dry_run=True, grace_seconds=0)
            self.assertEqual(report.candidate_files, 2)  # orphan + empty_parent_orphan
            self.assertGreater(report.candidate_bytes, 0)
            self.assertEqual(report.removed_files, 0)
            self.assertTrue(self.orphan_path.exists())  # not actually deleted
            self.assertTrue(self.referenced_path.exists())

    def test_run_deletes_orphans_only(self) -> None:
        import tempfile

        from django.test import override_settings

        from webapp.management.commands.purge_orphan_media import purge_orphans

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._make_layout(media_root)
            report = purge_orphans(dry_run=False, grace_seconds=0)
            self.assertEqual(report.removed_files, 2)
            self.assertGreater(report.removed_bytes, 0)
            # Orphans gone, referenced file preserved.
            self.assertFalse(self.orphan_path.exists())
            self.assertFalse(self.empty_parent_orphan.exists())
            self.assertTrue(self.referenced_path.exists())
            # Out-of-scope path is untouched.
            self.assertTrue(self.outside_path.exists())
            # Empty subdirectory was tidied up.
            self.assertFalse(self.empty_parent.exists())

    def test_symlinks_are_skipped(self) -> None:
        import tempfile

        from django.test import override_settings

        from webapp.management.commands.purge_orphan_media import purge_orphans

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._make_layout(media_root)
            if self.symlink_path is None:
                self.skipTest("symlinks unavailable on this platform")
            self.assertTrue(self.symlink_path.is_symlink())
            purge_orphans(dry_run=False, grace_seconds=0)
            # The symlink survives (we never unlink the link itself).
            self.assertTrue(self.symlink_path.is_symlink())

    def test_file_referenced_after_the_snapshot_is_kept(self) -> None:
        """A crawl linking a row to a file after the referenced-paths snapshot keeps it: each
        candidate is re-checked against the DB right before it is unlinked."""
        import tempfile
        from pathlib import Path

        from django.test import override_settings

        from webapp.management.commands import purge_orphan_media as orphan_mod
        from webapp.models import MessagePicture

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._make_layout(media_root)
            photos = Path(media_root) / "photos"
            late = photos / "555.jpg"
            late.write_bytes(b"downloaded during the walk")
            real_snapshot = orphan_mod.collect_referenced_paths

            def snapshot_then_crawler_links():
                referenced = real_snapshot()
                msg = Message.objects.create(telegram_id=2, channel=self.channel)
                MessagePicture.objects.create(message=msg, telegram_id=555, picture="photos/555.jpg")
                return referenced

            with mock.patch.object(orphan_mod, "collect_referenced_paths", side_effect=snapshot_then_crawler_links):
                report = orphan_mod.purge_orphans(dry_run=False, grace_seconds=0)
            self.assertTrue(late.exists(), "a file a row now references was unlinked")
            self.assertEqual(report.candidate_files, 3)  # the two orphans + the late file
            self.assertEqual(report.skipped_referenced, 1)
            self.assertEqual(report.removed_files, 2)
            self.assertFalse(self.orphan_path.exists())

    def test_recently_modified_orphan_is_skipped(self) -> None:
        """A file touched within the grace period may still be gaining its row (mid-download)."""
        import tempfile
        import time

        from django.test import override_settings

        from webapp.management.commands import purge_orphan_media as orphan_mod

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._make_layout(media_root)
            report = orphan_mod.purge_orphans(dry_run=False)
            self.assertEqual(report.candidate_files, 0)
            self.assertEqual(report.skipped_recent, 2)
            self.assertTrue(self.orphan_path.exists())
            # Once the grace period has elapsed the same files go.
            with mock.patch.object(orphan_mod, "time") as clock:
                clock.time.return_value = time.time() + orphan_mod.RECENT_FILE_GRACE_SECONDS + 60
                report = orphan_mod.purge_orphans(dry_run=False)
            self.assertEqual(report.removed_files, 2)
            self.assertFalse(self.orphan_path.exists())

    def test_missing_channels_root_returns_empty_report(self) -> None:
        import tempfile

        from django.test import override_settings

        from webapp.management.commands.purge_orphan_media import purge_orphans

        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            # MEDIA_ROOT exists but channels/ does not — the cleanup is a no-op.
            report = purge_orphans(dry_run=True)
            self.assertEqual(report.candidate_files, 0)
            self.assertEqual(report.candidate_bytes, 0)


class ScoreMessagesTests(TestCase):
    """Pure scoring core: deterministic, no DB writes, partial renormalisation."""

    def test_empty_input_returns_empty_dict(self) -> None:
        from webapp.scoring import score_messages

        self.assertEqual(score_messages([]), {})

    def test_below_min_sample_yields_null_scores(self) -> None:
        from webapp.scoring import score_messages

        rows = [(i, 100 + i, 5, 2) for i in range(5)]
        scored = score_messages(rows, min_sample=10)
        self.assertEqual(len(scored), 5)
        for pk, (zv, zf, zr, interest) in scored.items():
            self.assertIsNone(zv, msg=f"pk={pk}")
            self.assertIsNone(zf)
            self.assertIsNone(zr)
            self.assertIsNone(interest)

    def test_z_scores_have_zero_mean_unit_std(self) -> None:
        from webapp.scoring import score_messages

        rows = [(i, 10 * i + 50, 5, 3) for i in range(50)]
        scored = score_messages(rows, min_sample=10)
        zv_values = [t[0] for t in scored.values() if t[0] is not None]
        self.assertEqual(len(zv_values), 50)
        self.assertAlmostEqual(sum(zv_values) / len(zv_values), 0.0, places=6)
        variance = sum(z * z for z in zv_values) / len(zv_values)
        self.assertAlmostEqual(variance, 1.0, places=6)

    def test_partial_renormalisation_when_one_facet_is_constant(self) -> None:
        from webapp.scoring import score_messages

        # forwards is constant => stddev=0 => that facet is skipped; interest
        # composite still produced from views + reactions on rescaled weights.
        rows = [(i, 100 + i, 5, 10 + i) for i in range(40)]
        scored = score_messages(rows, min_sample=10)
        for _pk, (zv, zf, zr, interest) in scored.items():
            self.assertIsNotNone(zv)
            self.assertIsNone(zf, msg="constant facet should be dropped")
            self.assertIsNotNone(zr)
            self.assertIsNotNone(interest)

    def test_recompute_channel_matches_pure_score(self) -> None:
        """recompute_channel must produce the same interest_score as the pure
        score_messages call it now delegates to — guards the refactor."""
        from webapp.scoring import recompute_channel, score_messages

        org = make_label(name="In target", is_in_target=True)
        ch = make_channel(telegram_id=2001, title="ScoringCh", label=org)
        base = datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
        for i in range(40):
            Message.objects.create(
                telegram_id=10_000 + i,
                channel=ch,
                date=base + datetime.timedelta(days=i),
                views=100 + i,
                forwards=5 + (i % 4),
                total_reactions=2 + (i % 3),
            )
        rows = list(
            Message.objects.alive().filter(channel_id=ch.pk).values_list("pk", "views", "forwards", "total_reactions")
        )
        expected = score_messages(rows)
        n = recompute_channel(ch.pk)
        self.assertEqual(n, 40)
        for msg in Message.objects.filter(channel_id=ch.pk):
            _zv, _zf, _zr, expected_score = expected[msg.pk]
            if expected_score is None:
                self.assertIsNone(msg.interest_score)
            else:
                self.assertAlmostEqual(msg.interest_score, expected_score, places=6)

    def test_baseline_rows_set_the_statistics_for_every_row(self) -> None:
        from webapp.scoring import score_messages

        baseline = [(i, 100 + i, 5 + i % 3, 2 + i % 4) for i in range(20)]
        outside = [(100, 500, 9, 9)]  # not in the baseline, still scored against it
        scored = score_messages(baseline + outside, min_sample=10, baseline_rows=baseline)
        self.assertEqual(scored, {**score_messages(baseline, min_sample=10), 100: scored[100]})
        mean_views = sum(r[1] for r in baseline) / len(baseline)
        self.assertGreater(scored[100][0], 0)
        self.assertAlmostEqual(
            scored[100][0],
            (500 - mean_views) / (sum((r[1] - mean_views) ** 2 for r in baseline) / len(baseline)) ** 0.5,
        )

    def test_recompute_channel_recency_window_rescores_every_message(self) -> None:
        # --recency-days limits only the baseline: older messages are rescored against the
        # recent baseline instead of keeping stale scores from an earlier, all-time run.
        from django.utils import timezone

        from webapp.scoring import recompute_channel, score_messages

        org = make_label(name="In target", is_in_target=True)
        ch = make_channel(telegram_id=2002, title="RecencyCh", label=org)
        now = timezone.now()
        for i in range(40):
            Message.objects.create(
                telegram_id=11_000 + i,
                channel=ch,
                date=now - datetime.timedelta(days=700 + i),
                views=1_000 + 10 * i,
                forwards=50 + (i % 5),
                total_reactions=20 + (i % 3),
                interest_score=99.0,  # stale score from an earlier run
            )
        for i in range(40):
            Message.objects.create(
                telegram_id=12_000 + i,
                channel=ch,
                date=now - datetime.timedelta(days=i),
                views=100 + i,
                forwards=5 + (i % 4),
                total_reactions=2 + (i % 3),
            )
        alive = Message.objects.alive().filter(channel_id=ch.pk)
        cols = ("pk", "views", "forwards", "total_reactions")
        recent = list(alive.filter(date__gte=now - datetime.timedelta(days=90)).values_list(*cols))
        expected = score_messages(list(alive.values_list(*cols)), min_sample=10, baseline_rows=recent)

        n = recompute_channel(ch.pk, min_sample=10, recency_days=90)

        self.assertEqual(n, 80)
        for msg in Message.objects.filter(channel_id=ch.pk):
            self.assertIsNotNone(msg.interest_scored_at, msg=msg.telegram_id)
            self.assertAlmostEqual(msg.interest_score, expected[msg.pk][3], places=6)
        old_scores = Message.objects.filter(channel_id=ch.pk, telegram_id__lt=12_000).values_list(
            "interest_score", flat=True
        )
        self.assertTrue(all(score != 99.0 and score > 0 for score in old_scores))

    def test_recompute_channel_recency_window_below_floor_clears_every_score(self) -> None:
        from django.utils import timezone

        from webapp.scoring import recompute_channel

        org = make_label(name="In target", is_in_target=True)
        ch = make_channel(telegram_id=2003, title="ThinWindowCh", label=org)
        now = timezone.now()
        for i in range(40):
            Message.objects.create(
                telegram_id=13_000 + i,
                channel=ch,
                date=now - datetime.timedelta(days=700 + i),
                views=100 + i,
                forwards=5 + (i % 4),
                total_reactions=2 + (i % 3),
                interest_score=1.5,
            )
        n = recompute_channel(ch.pk, min_sample=10, recency_days=90)
        self.assertEqual(n, 40)
        self.assertFalse(Message.objects.filter(channel_id=ch.pk, interest_score__isnull=False).exists())


class ScoreMessagesForWindowTests(TestCase):
    """The export-facing wrapper groups by channel and keys by (channel, telegram_id)."""

    def test_keys_are_channel_telegram_pairs(self) -> None:
        from webapp.scoring import score_messages_for_window

        org = make_label(name="In target", is_in_target=True)
        ch1 = make_channel(telegram_id=3001, title="A", label=org)
        ch2 = make_channel(telegram_id=3002, title="B", label=org)
        base = datetime.datetime(2024, 6, 1, tzinfo=datetime.UTC)
        for i in range(40):
            Message.objects.create(
                telegram_id=20_000 + i,
                channel=ch1,
                date=base + datetime.timedelta(days=i),
                views=50 + i,
                forwards=2,
                total_reactions=1,
            )
        for i in range(40):
            Message.objects.create(
                telegram_id=30_000 + i,
                channel=ch2,
                date=base + datetime.timedelta(days=i),
                views=200 + 2 * i,
                forwards=10,
                total_reactions=5,
            )

        score_map = score_messages_for_window(Message.objects.alive())
        keys = list(score_map.keys())
        # Every key is a (channel_pk, telegram_id) pair; both channels represented.
        self.assertTrue(all(isinstance(k, tuple) and len(k) == 2 for k in keys))
        self.assertTrue(any(k[0] == ch1.pk for k in keys))
        self.assertTrue(any(k[0] == ch2.pk for k in keys))

    def test_window_filter_restricts_to_subset(self) -> None:
        """Filtering the queryset before calling restricts both the baseline AND
        which messages get scored — narrow windows produce smaller maps."""
        from webapp.scoring import score_messages_for_window

        org = make_label(name="In target", is_in_target=True)
        ch = make_channel(telegram_id=3003, title="C", label=org)
        base = datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
        for i in range(40):
            Message.objects.create(
                telegram_id=40_000 + i,
                channel=ch,
                date=base + datetime.timedelta(days=i),
                views=50 + i,
                forwards=2,
                total_reactions=1,
            )

        cutoff = base + datetime.timedelta(days=20)
        narrow = score_messages_for_window(Message.objects.alive().filter(date__lt=cutoff), min_sample=10)
        full = score_messages_for_window(Message.objects.alive(), min_sample=10)
        self.assertLess(len(narrow), len(full))


class ChannelLabelModelTests(TestCase):
    """Overlap validation within a partition group (make_label uses the primary one)."""

    def setUp(self) -> None:
        self.org = make_label(name="O", is_in_target=True)
        self.ch = make_channel(telegram_id=1)

    def test_overlap_rejected(self) -> None:
        attribute(self.ch, self.org, datetime.date(2024, 1, 1), datetime.date(2024, 6, 30))
        # end=X and a sibling start=X overlap (inclusive bounds).
        dup = ChannelLabel(channel=self.ch, label=self.org, start=datetime.date(2024, 6, 30), end=None)
        with self.assertRaises(ValidationError):
            dup.clean()

    def test_open_periods_overlap_rejected(self) -> None:
        attribute(self.ch, self.org, None, None)
        dup = ChannelLabel(channel=self.ch, label=self.org, start=datetime.date(2030, 1, 1), end=None)
        with self.assertRaises(ValidationError):
            dup.clean()

    def test_adjacent_periods_allowed(self) -> None:
        attribute(self.ch, self.org, datetime.date(2024, 1, 1), datetime.date(2024, 6, 30))
        nxt = ChannelLabel(channel=self.ch, label=self.org, start=datetime.date(2024, 7, 1), end=None)
        nxt.clean()  # adjacent (start = end + 1 day) does not overlap

    def test_end_before_start_rejected(self) -> None:
        bad = ChannelLabel(
            channel=self.ch, label=self.org, start=datetime.date(2024, 6, 1), end=datetime.date(2024, 1, 1)
        )
        with self.assertRaises(ValidationError):
            bad.clean()


class ContainerPrimaryLabelTests(TestCase):
    """A container primary group (Continents) still gives every channel its current label: the parent of the
    label it holds below (Nation Italy → Europe), with no query per channel once its labels are prefetched."""

    def test_current_label_through_the_label_held_below(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from webapp.models import LabelParent
        from webapp.test_helpers import label_group

        LabelGroup.objects.update(is_primary=False)
        continents = label_group("Continents", is_primary=True)
        continents.is_container = True
        continents.save()
        nations = label_group("Nations", is_primary=False)
        italy, europe = make_label("Italy", group=nations), make_label("Europe", group=continents)
        LabelParent.objects.create(label=italy, parent=europe)
        for telegram_id in (1, 2, 3):
            attribute(make_channel(telegram_id=telegram_id), italy)
        channels = list(Channel.objects.prefetch_related("channel_labels__label__group"))
        _ = channels[0].current_label  # the label structure is read once
        with CaptureQueriesContext(connection) as queries:
            labels = [channel.current_label for channel in channels]
        self.assertEqual(labels, [europe] * 3)
        self.assertEqual(len(queries.captured_queries), 0)


class CurrentLabelTests(TestCase):
    def setUp(self) -> None:
        self.org_a = make_label(name="A", is_in_target=True)
        self.org_b = make_label(name="B", is_in_target=True)

    def test_active_today_wins_over_past(self) -> None:
        ch = make_channel(telegram_id=1)
        attribute(ch, self.org_a, datetime.date(2020, 1, 1), datetime.date(2021, 1, 1))
        attribute(ch, self.org_b, datetime.date(2024, 1, 1), None)
        self.assertEqual(ch.current_label, self.org_b)

    def test_most_recent_past_when_none_active(self) -> None:
        ch = make_channel(telegram_id=2)
        attribute(ch, self.org_a, datetime.date(2018, 1, 1), datetime.date(2019, 1, 1))
        attribute(ch, self.org_b, datetime.date(2020, 1, 1), datetime.date(2021, 1, 1))
        self.assertEqual(ch.current_label, self.org_b)

    def test_none_when_unattributed(self) -> None:
        self.assertIsNone(make_channel(telegram_id=3).current_label)

    def test_no_primary_group_yields_none(self) -> None:
        # With the primary flag cleared on every group, no label represents the channel.
        LabelGroup.objects.update(is_primary=False)
        ch = make_channel(telegram_id=4)
        attribute(ch, self.org_a)
        self.assertIsNone(Channel.objects.get(pk=ch.pk).current_label)

    def test_access_is_query_free_when_prefetched(self) -> None:
        """Regression: ``current_label`` used to run a primary-group query on *every*
        access, so a template reading it a few times per row cost hundreds of queries
        per page. With ``channel_labels__label__group`` prefetched it must cost none."""
        for i in range(3):
            attribute(make_channel(telegram_id=10 + i), self.org_a)
        qs = Channel.objects.prefetch_related("channel_labels__label__group")
        # The label structure (primary group, containers, parent links) is read once and cached.
        from webapp.models.label_models import label_structure

        label_structure()
        # Four queries: the channels, then one per prefetch level (periods, labels,
        # groups). Constant — it must not grow with the number of accesses or channels.
        with self.assertNumQueries(4):
            for channel in qs:
                for _ in range(5):
                    self.assertEqual(channel.current_label, self.org_a)
                    self.assertEqual(channel.current_labels, [self.org_a])


class CurrentAffiliationsTests(TestCase):
    """``current_affiliations`` adds the container labels a channel inherits.

    Container labels are never linked to channels directly, so a channel labelled
    Nation "Italy" only reveals its Continents "Europe" affiliation through the
    label→parent links.
    """

    def setUp(self) -> None:
        self.continents = LabelGroup.objects.create(name="Continents", is_container=True)
        self.europe = make_label(name="Europe", group=self.continents, is_in_target=False)
        self.nations = LabelGroup.objects.create(name="Nation")
        self.italy = make_label(name="Italy", group=self.nations, is_in_target=True)
        self.spain = make_label(name="Spain", group=self.nations, is_in_target=True)
        LabelParent.objects.create(label=self.italy, parent=self.europe)
        LabelParent.objects.create(label=self.spain, parent=self.europe)

    def test_container_parent_of_a_held_label_is_included(self) -> None:
        ch = make_channel(telegram_id=1, label=self.italy)
        # Neither group is primary, so they order by group name: Continents, then Nation.
        self.assertEqual(ch.current_affiliations, [self.europe, self.italy])

    def test_primary_group_still_comes_first(self) -> None:
        org = make_label(name="OrgA", is_in_target=True)  # the primary "Organization" group
        ch = make_channel(telegram_id=2, label=org)
        attribute(ch, self.italy)
        self.assertEqual(ch.current_affiliations, [org, self.europe, self.italy])

    def test_two_children_of_one_container_yield_a_single_entry(self) -> None:
        # The Nation group is not a partition, so a channel may hold both at once;
        # Europe must still appear once.
        ch = make_channel(telegram_id=3, label=self.italy)
        attribute(ch, self.spain)
        self.assertEqual(ch.current_affiliations.count(self.europe), 1)

    def test_matches_current_labels_when_nothing_is_parented(self) -> None:
        LabelParent.objects.all().delete()
        ch = make_channel(telegram_id=4, label=self.italy)
        self.assertEqual(ch.current_affiliations, ch.current_labels)

    def test_unlabelled_channel_has_no_affiliations(self) -> None:
        self.assertEqual(make_channel(telegram_id=5).current_affiliations, [])


class FetchModeGuardTests(TestCase):
    """The list views must pre-fetch everything their templates read.

    ``FETCH_RAISE`` (Django 6.1) turns any *unfetched* forward-FK access into
    ``FieldFetchBlocked``, so dropping a ``select_related()`` / ``prefetch_related()``
    fails here instead of silently becoming one query per row in production — the
    failure mode that made the channel list issue 1,782 queries (see
    :class:`CurrentLabelTests`). It governs forward FKs and deferred fields only;
    reverse and many-to-many manager access always queries and cannot be blocked.
    """

    def setUp(self) -> None:
        org = make_label(name="Org", is_in_target=True)
        self.channel = make_channel(telegram_id=1, title="C1", label=org)
        source = make_channel(telegram_id=2, title="C2", label=org)
        Message.objects.create(telegram_id=1, channel=self.channel, date="2024-01-10T00:00:00Z", forwarded_from=source)

    def _read_card_fields(self, queryset) -> None:
        """Touch exactly what the post card renders for each message."""
        for message in queryset:
            self.assertIsNotNone(message.channel.title)
            self.assertIsNotNone(message.channel.current_label)
            if message.forwarded_from_id:
                self.assertIsNotNone(message.forwarded_from.title)

    def test_home_message_list_is_fully_fetched(self) -> None:
        from django.contrib.auth.models import AnonymousUser

        view = HomeView()
        view.request = RequestFactory().get("/")
        view.request.user = AnonymousUser()
        self._read_card_fields(view.get_queryset().fetch_mode(models.FETCH_RAISE))

    def test_channel_list_label_resolution_is_fully_fetched(self) -> None:
        for channel in ChannelListView().get_queryset().fetch_mode(models.FETCH_RAISE):
            self.assertEqual(channel.current_labels, [channel.current_label])

    def test_guard_catches_a_dropped_select_related(self) -> None:
        # Negative control: the same reads on an unprepared queryset must fail, proving
        # the guard above would actually catch a regression rather than pass vacuously.
        with self.assertRaises(FieldFetchBlocked):
            self._read_card_fields(Message.objects.all().fetch_mode(models.FETCH_RAISE))


class MessageSortOrderingTests(TestCase):
    """Every message-list sort must be deterministic, so pagination can't drop or repeat rows.

    ``_SORT_ORDER_BY`` terminates each tuple with ``-pk``/``pk`` for exactly this reason;
    ``QuerySet.totally_ordered`` (Django 6.1) turns that convention into an enforced check.
    """

    def test_every_sort_is_totally_ordered(self) -> None:
        from webapp.views import _SORT_ORDER_BY

        for name, order_by in _SORT_ORDER_BY.items():
            with self.subTest(sort=name):
                self.assertTrue(Message.objects.order_by(*order_by).totally_ordered)

    def test_unordered_queryset_is_not_totally_ordered(self) -> None:
        self.assertFalse(Message.objects.all().totally_ordered)


class InTargetPeriodQuerysetTests(TestCase):
    def test_past_in_target_period_qualifies(self) -> None:
        org = make_label(name="O", is_in_target=True)
        ch = make_channel(
            telegram_id=1,
            label=org,
            attribution_start=datetime.date(2020, 1, 1),
            attribution_end=datetime.date(2020, 6, 1),
        )
        self.assertIn(ch, Channel.objects.in_target())

    def test_out_of_target_org_excluded(self) -> None:
        org = make_label(name="O", is_in_target=False)
        ch = make_channel(telegram_id=2, label=org)
        self.assertNotIn(ch, Channel.objects.in_target())

    def test_unattributed_excluded(self) -> None:
        self.assertNotIn(make_channel(telegram_id=3), Channel.objects.in_target())


class PurgeOutOfPeriodTests(TestCase):
    def _purgeable_ids(self) -> set[int]:
        from webapp.management.commands.purge_out_of_target_messages import find_purgeable_messages

        return set(find_purgeable_messages().values_list("telegram_id", flat=True))

    def _msg(self, channel, tid, year, month) -> None:
        Message.objects.create(
            telegram_id=tid,
            channel=channel,
            date=datetime.datetime(year, month, 1, tzinfo=datetime.timezone.utc),
        )

    def test_out_of_period_pruned_for_kept_channel(self) -> None:
        org = make_label(name="O", is_in_target=True)
        ch = make_channel(
            telegram_id=1,
            label=org,
            attribution_start=datetime.date(2024, 1, 1),
            attribution_end=datetime.date(2024, 3, 31),
        )
        self._msg(ch, 1, 2024, 2)  # in period
        self._msg(ch, 2, 2024, 6)  # out of period
        purgeable = self._purgeable_ids()
        self.assertIn(2, purgeable)
        self.assertNotIn(1, purgeable)

    def test_to_inspect_keeps_all(self) -> None:
        ch = make_channel(telegram_id=5, to_inspect=True)
        self._msg(ch, 50, 2024, 6)
        self.assertNotIn(50, self._purgeable_ids())


# ─── version_check: explicit (cache-bypassing) upstream check ────────────────────


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    APP_VERSION="0.24",
    REPOSITORY_URL="https://github.com/giovabal/pulpit",
)
class VersionCheckForceRefreshTests(TestCase):
    """The Maintenance "Check for updates" button forces a fresh, cache-bypassing read.

    Tests run under DummyCache by default (cache.set is a no-op), so these override
    to a real LocMemCache to exercise the cache read/write paths.
    """

    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)

    def test_default_read_serves_cache_without_fetching(self) -> None:
        cache.set(version_check.VERSION_CACHE_KEY, {"latest": "0.99"}, 3600)
        with mock.patch.object(version_check, "_fetch_latest_version") as fetch:
            self.assertEqual(version_check.get_latest_version(), "0.99")
        fetch.assert_not_called()

    def test_force_refresh_ignores_cache_and_refetches(self) -> None:
        cache.set(version_check.VERSION_CACHE_KEY, {"latest": "0.99"}, 3600)
        with mock.patch.object(version_check, "_fetch_latest_version", return_value="0.25") as fetch:
            self.assertEqual(version_check.get_latest_version(force_refresh=True), "0.25")
        fetch.assert_called_once()

    def test_force_refresh_writes_result_back_to_cache(self) -> None:
        with mock.patch.object(version_check, "_fetch_latest_version", return_value="0.25"):
            version_check.get_latest_version(force_refresh=True)
        # A subsequent ordinary read is served from the refreshed cache — no second fetch.
        with mock.patch.object(version_check, "_fetch_latest_version") as fetch:
            self.assertEqual(version_check.get_latest_version(), "0.25")
        fetch.assert_not_called()

    def test_version_status_force_refresh_flags_available_update(self) -> None:
        with mock.patch.object(version_check, "_fetch_latest_version", return_value="0.25"):
            status = version_check.version_status(force_refresh=True)
        self.assertEqual(status["current"], "0.24")
        self.assertEqual(status["latest"], "0.25")
        self.assertTrue(status["update_available"])

    def test_version_status_force_refresh_fails_open_on_fetch_error(self) -> None:
        with mock.patch.object(version_check, "_fetch_latest_version", return_value=None):
            status = version_check.version_status(force_refresh=True)
        self.assertIsNone(status["latest"])
        self.assertFalse(status["update_available"])


# ─── Message tags ──────────────────────────────────────────────────────────────


class MessageTagModelTests(TestCase):
    def test_name_is_trimmed_and_key_casefolded(self) -> None:
        from webapp.models import MessageTag

        tag = MessageTag.objects.create(name="  Key   Event ")
        self.assertEqual(tag.name, "Key Event")
        self.assertEqual(tag.key, "key event")

    def test_key_is_unique_across_case_beyond_ascii(self) -> None:
        # SQLite's LOWER/iexact fold only ASCII — the stored casefolded key catches Cyrillic too.
        from webapp.models import MessageTag

        MessageTag.objects.create(name="Война")
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageTag.objects.create(name="война")

    def test_new_tags_take_the_first_unused_palette_colour(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import TAG_PALETTE

        first = MessageTag.objects.create(name="a")
        second = MessageTag.objects.create(name="b")
        self.assertEqual([first.color, second.color], list(TAG_PALETTE[:2]))
        # A colour freed by recolouring is handed out again before later ones.
        first.color = "#000000"
        first.save()
        self.assertEqual(MessageTag.objects.create(name="c").color, TAG_PALETTE[0])

    def test_palette_cycles_once_every_colour_is_taken(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import TAG_PALETTE

        for i in range(len(TAG_PALETTE)):
            MessageTag.objects.create(name=f"t{i}")
        self.assertEqual(MessageTag.objects.create(name="extra").color, TAG_PALETTE[0])

    def test_merge_moves_taggings_and_fills_empty_notes(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        ch = make_channel(telegram_id=1, title="c")
        m1 = Message.objects.create(telegram_id=1, channel=ch)
        m2 = Message.objects.create(telegram_id=2, channel=ch)
        source = MessageTag.objects.create(name="ukraine")
        target = MessageTag.objects.create(name="Ukraine war")
        tag_post(m1, source, note="moved")
        tag_post(m2, source, note="from source")
        tag_post(m2, target)
        self.assertEqual(source.merge_into(target), 1)
        self.assertFalse(MessageTag.objects.filter(pk=source.pk).exists())
        from webapp.models import MessageTagging

        notes = dict(MessageTagging.objects.filter(tag=target).values_list("message_id", "note"))
        self.assertEqual(notes, {m1.pk: "moved", m2.pk: "from source"})

    def test_merge_into_itself_is_refused(self) -> None:
        from webapp.models import MessageTag

        tag = MessageTag.objects.create(name="x")
        with self.assertRaises(ValueError):
            tag.merge_into(tag)


@override_settings(WEB_ACCESS="ALL")
class MessageTagFilterTests(TestCase):
    """``_apply_message_options``: dropdown tags (any of), ``tag:`` tokens (each required), access."""

    def setUp(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        self.channel = make_channel(telegram_id=1, title="c", label=make_label("Org"))
        self.m_a = Message.objects.create(telegram_id=1, channel=self.channel, message="drones over the city")
        self.m_b = Message.objects.create(telegram_id=2, channel=self.channel, message="drones at sea")
        self.m_ab = Message.objects.create(telegram_id=3, channel=self.channel, message="nothing")
        self.m_none = Message.objects.create(telegram_id=4, channel=self.channel, message="drones")
        self.a = MessageTag.objects.create(name="Air")
        self.b = MessageTag.objects.create(name="Key event")
        for msg, tag in ((self.m_a, self.a), (self.m_b, self.b), (self.m_ab, self.a), (self.m_ab, self.b)):
            tag_post(msg, tag)

    def _visible(self, query: str, user=None) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel=self.channel)
        return set(_apply_message_options(qs, QueryDict(query), user).values_list("id", flat=True))

    def test_split_tag_tokens(self) -> None:
        from webapp.views import _split_tag_tokens

        self.assertEqual(_split_tag_tokens('drones tag:Air  tag:"key event" sea'), ("drones sea", ["Air", "key event"]))
        self.assertEqual(_split_tag_tokens("no tokens  here"), ("no tokens  here", []))
        # Only a whole-word token counts: "hashtag:x" is text.
        self.assertEqual(_split_tag_tokens("hashtag:x"), ("hashtag:x", []))

    def test_dropdown_tags_match_any_of(self) -> None:
        self.assertEqual(self._visible(f"tag={self.a.pk}"), {self.m_a.pk, self.m_ab.pk})
        self.assertEqual(self._visible(f"tag={self.a.pk}&tag={self.b.pk}"), {self.m_a.pk, self.m_b.pk, self.m_ab.pk})

    def test_any_tag_keeps_every_tagged_message(self) -> None:
        self.assertEqual(self._visible("tag=any"), {self.m_a.pk, self.m_b.pk, self.m_ab.pk})

    def test_tag_tokens_each_narrow_and_leave_the_rest_as_text(self) -> None:
        self.assertEqual(self._visible("q=tag:air"), {self.m_a.pk, self.m_ab.pk})
        self.assertEqual(self._visible('q=tag:air+tag:"KEY EVENT"'), {self.m_ab.pk})
        self.assertEqual(self._visible("q=drones+tag:air"), {self.m_a.pk})

    def test_unknown_tag_token_matches_nothing(self) -> None:
        self.assertEqual(self._visible("q=tag:nope"), set())

    @override_settings(WEB_ACCESS="OPEN")
    def test_anonymous_visitors_cannot_filter_by_tag(self) -> None:
        from django.contrib.auth.models import AnonymousUser

        anon = AnonymousUser()
        everything = {self.m_a.pk, self.m_b.pk, self.m_ab.pk, self.m_none.pk}
        self.assertEqual(self._visible(f"tag={self.a.pk}", anon), everything)
        # "tag:air" stays plain text, so it can't be used to probe which tags exist.
        self.assertEqual(self._visible("q=tag:air", anon), set())

    def test_options_context_marks_tags_and_keeps_them_in_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict(f"tag=any&tag={self.b.pk}"))
        self.assertTrue(ctx["options_active"])
        self.assertTrue(ctx["any_tag"])
        self.assertEqual(ctx["selected_tags"], [self.b])
        self.assertIn("tag=any", ctx["original_query"])
        self.assertIn(f"tag={self.b.pk}", ctx["original_query"])
        counts = {tag.name: tag.message_count for tag in ctx["all_tags"]}
        self.assertEqual(counts, {"Air": 2, "Key event": 2})


class MessageTagTreeTests(TestCase):
    """Nested tags: paths, branches, refining a post's tag, moves and merges keeping one tag per lineage."""

    def setUp(self) -> None:
        from webapp.models import MessageTag

        self.channel = make_channel(telegram_id=1, title="c", label=make_label("Org"))
        self.gestures = MessageTag.objects.create(name="Hand gestures")
        self.salute = MessageTag.objects.create(name="Nazi salute", parent=self.gestures)
        self.ok = MessageTag.objects.create(name="OK sign", parent=self.gestures)
        self.flags = MessageTag.objects.create(name="Flags")
        self.other_flag = MessageTag.objects.create(name="Other", parent=self.flags)
        self.other_gesture = MessageTag.objects.create(name="Other", parent=self.gestures)

    def _msg(self, telegram_id: int, text: str = "") -> Message:
        return Message.objects.create(telegram_id=telegram_id, channel=self.channel, message=text)

    def _tags_on(self, message: Message) -> set[str]:
        from webapp.models import MessageTagging
        from webapp.models.tag_models import message_origin

        tid, post = message_origin(message)
        return {t.tag.path for t in MessageTagging.objects.filter(origin_channel_tid=tid, origin_post_tid=post)}

    def test_split_path_and_name_rules(self) -> None:
        from webapp.models.tag_models import split_tag_path, tag_name_error

        self.assertEqual(split_tag_path(" Hand  gestures / Nazi salute "), ["Hand gestures", "Nazi salute"])
        self.assertEqual(split_tag_path("Hand gestures › OK sign/"), ["Hand gestures", "OK sign"])
        self.assertIn("“/”", tag_name_error("a/b"))
        self.assertIn("“/”", tag_name_error("a › b"))
        self.assertEqual(tag_name_error("Nazi salute"), "")

    def test_names_are_unique_among_siblings_only(self) -> None:
        from webapp.models import MessageTag

        self.assertEqual(self.other_gesture.path, "Hand gestures › Other")
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageTag.objects.create(name="OTHER", parent=self.flags)
        with self.assertRaises(IntegrityError), transaction.atomic():
            MessageTag.objects.create(name="flags")
        MessageTag.objects.create(name="Other")  # a top-level "Other" is fine

    def test_tree_paths_branches_and_depth_first_order(self) -> None:
        from webapp.models.tag_models import TagTree

        tree = TagTree.load()
        self.assertEqual(tree.path(self.salute.pk), "Hand gestures › Nazi salute")
        self.assertEqual(tree.ancestry(self.salute.pk), "Hand gestures › ")
        self.assertEqual(tree.ancestry(self.gestures.pk), "")
        self.assertEqual(
            tree.branch([self.gestures.pk]), {self.gestures.pk, self.salute.pk, self.ok.pk, self.other_gesture.pk}
        )
        self.assertEqual(tree.branch([self.salute.pk, 99999]), {self.salute.pk})
        order = [(tag.name, tag.depth) for tag in tree.depth_first()]
        self.assertEqual(
            order,
            [("Flags", 0), ("Other", 1), ("Hand gestures", 0), ("Nazi salute", 1), ("OK sign", 1), ("Other", 1)],
        )

    def test_match_prefers_a_path_from_the_top_then_any_path_ending_with_it(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import TagTree

        tree = TagTree.load()
        self.assertEqual(tree.match("nazi SALUTE"), [self.salute])
        self.assertEqual(tree.match("hand gestures/other"), [self.other_gesture])
        self.assertEqual(tree.match("other"), [self.other_flag, self.other_gesture])
        self.assertEqual(tree.match("nope"), [])
        top_other = MessageTag.objects.create(name="Other")
        self.assertEqual(TagTree.load().match("Other"), [top_other])

    def test_plan_tag_path(self) -> None:
        from webapp.models.tag_models import TagTree, plan_tag_path

        tree = TagTree.load()
        self.assertEqual(plan_tag_path("Nazi salute", tree).tag, self.salute)
        plan = plan_tag_path("Hand gestures / Kühnen salute", tree)
        self.assertEqual((plan.tag, plan.anchor, plan.create), (None, self.gestures, ["Kühnen salute"]))
        created = plan.realise()
        self.assertEqual((created.parent, created.color), (self.gestures, self.gestures.color))
        plan = plan_tag_path("Symbols/Runes", tree)
        self.assertEqual((plan.anchor, plan.create), (None, ["Symbols", "Runes"]))
        self.assertEqual(plan.realise().path, "Symbols › Runes")
        with self.assertRaisesRegex(ValueError, "could be"):
            plan_tag_path("Other", tree)
        with self.assertRaisesRegex(ValueError, "could be"):
            plan_tag_path("Other/Deeper", tree)

    def test_a_sub_tag_refines_the_broader_tag_on_the_post(self) -> None:
        from django.contrib.auth.models import User

        from webapp.models.tag_models import tag_post

        msg = self._msg(1)
        first = tag_post(msg, self.gestures, note="arm raised")
        self.assertEqual(first.replaced, [])
        refiner = User.objects.create_user("r@x.co")
        refined = tag_post(msg, self.salute, note="clear", tagged_by=refiner)
        self.assertEqual(refined.pk, first.pk)
        self.assertEqual(refined.replaced, [self.gestures])
        refined.refresh_from_db()
        self.assertEqual((refined.tag, refined.note, refined.tagged_by), (self.salute, "arm raised; clear", refiner))
        self.assertEqual(set(refined.members.values_list("message_id", flat=True)), {msg.pk})
        self.assertEqual(self._tags_on(msg), {"Hand gestures › Nazi salute"})

    def test_a_tag_implied_by_a_sub_tag_on_the_post_is_refused_and_siblings_combine(self) -> None:
        from webapp.models.tag_models import ImpliedTagError, tag_post

        msg = self._msg(1)
        tag_post(msg, self.salute)
        with self.assertRaises(ImpliedTagError):
            tag_post(msg, self.gestures)
        tag_post(msg, self.ok)
        self.assertEqual(self._tags_on(msg), {"Hand gestures › Nazi salute", "Hand gestures › OK sign"})

    def test_moving_a_tag_folds_the_now_implied_broader_tagging(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        gesture = MessageTag.objects.create(name="Gesture")
        roman = MessageTag.objects.create(name="Roman")
        msg = self._msg(1)
        tag_post(msg, gesture, note="broad")
        tag_post(msg, roman, note="narrow")
        roman.parent = gesture
        roman.save()
        self.assertEqual(self._tags_on(msg), {"Gesture › Roman"})
        self.assertEqual(roman.taggings.get().note, "narrow; broad")

    def test_a_tag_cannot_move_into_its_own_branch(self) -> None:
        self.gestures.parent = self.salute
        with self.assertRaises(ValidationError):
            self.gestures.full_clean()
        with self.assertRaises(ValueError):
            self.gestures.save()

    def test_clean_reports_a_sibling_clash(self) -> None:
        from webapp.models import MessageTag

        clash = MessageTag(name="other", parent=self.flags)
        with self.assertRaises(ValidationError) as ctx:
            clash.full_clean()
        self.assertIn("already has a sub-tag", str(ctx.exception))

    def test_a_tag_with_sub_tags_is_protected_from_deletion(self) -> None:
        from django.db.models import ProtectedError

        with self.assertRaises(ProtectedError):
            self.flags.delete()

    def test_merge_moves_sub_tags_and_merges_same_name_ones(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        signs = MessageTag.objects.create(name="Signs")
        signs_other = MessageTag.objects.create(name="Other", parent=signs)
        horns = MessageTag.objects.create(name="Horns", parent=signs)
        m1, m2 = self._msg(1), self._msg(2)
        tag_post(m1, signs_other, note="from signs")
        tag_post(m2, horns)
        self.assertEqual(signs.merge_into(self.gestures), 2)
        self.assertFalse(MessageTag.objects.filter(pk__in=[signs.pk, signs_other.pk]).exists())
        horns.refresh_from_db()
        self.assertEqual(horns.path, "Hand gestures › Horns")
        self.assertEqual(self._tags_on(m1), {"Hand gestures › Other"})
        self.assertEqual(self._tags_on(m2), {"Hand gestures › Horns"})

    def test_merge_into_an_own_sub_tag_is_refused_but_into_the_parent_works(self) -> None:
        from webapp.models.tag_models import tag_post

        with self.assertRaisesRegex(ValueError, "own sub-tags"):
            self.gestures.merge_into(self.salute)
        msg = self._msg(1)
        tag_post(msg, self.salute)
        self.assertEqual(self.salute.merge_into(self.gestures), 0)  # the branch already held msg
        self.assertEqual(self._tags_on(msg), {"Hand gestures"})

    def test_merge_folds_a_post_left_with_a_tag_and_its_ancestor(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        loose = MessageTag.objects.create(name="Gesture")
        msg = self._msg(1)
        tag_post(msg, loose)
        tag_post(msg, self.salute)
        loose.merge_into(self.gestures)
        self.assertEqual(self._tags_on(msg), {"Hand gestures › Nazi salute"})

    def test_counts_roll_up_the_branch(self) -> None:
        from webapp.models.tag_models import tag_post, tags_in_tree_order

        m1, m2, m3 = self._msg(1), self._msg(2), self._msg(3)
        tag_post(m1, self.gestures)
        tag_post(m2, self.salute)
        tag_post(m3, self.salute)
        tag_post(m3, self.ok)
        counts = {t.tree_path: (t.own_count, t.message_count) for t in tags_in_tree_order()}
        self.assertEqual(counts["Hand gestures"], (1, 3))
        self.assertEqual(counts["Hand gestures › Nazi salute"], (2, 2))
        self.assertEqual(counts["Flags"], (0, 0))

    @override_settings(WEB_ACCESS="ALL")
    def test_filters_take_the_branch_unless_exact(self) -> None:
        from django.http import QueryDict

        from webapp.models.tag_models import tag_post
        from webapp.views import _apply_message_options, _message_options_context

        broad, salute, ok = self._msg(1, "a"), self._msg(2, "b"), self._msg(3, "c")
        tag_post(broad, self.gestures)
        tag_post(salute, self.salute)
        tag_post(ok, self.ok)

        def visible(query: str) -> set[int]:
            qs = Message.objects.filter(channel=self.channel)
            return set(_apply_message_options(qs, QueryDict(query)).values_list("id", flat=True))

        self.assertEqual(visible(f"tag={self.gestures.pk}"), {broad.pk, salute.pk, ok.pk})
        self.assertEqual(visible(f"tag={self.gestures.pk}&tag_exact=1"), {broad.pk})
        self.assertEqual(visible(f"tag={self.salute.pk}"), {salute.pk})
        self.assertEqual(visible("q=tag:%22nazi+salute%22"), {salute.pk})
        self.assertEqual(visible("q=tag:%22hand+gestures/ok+sign%22"), {ok.pk})
        self.assertEqual(visible("q=tag:%22hand+gestures%22"), {broad.pk, salute.pk, ok.pk})
        ctx = _message_options_context(QueryDict(f"tag={self.gestures.pk}&tag_exact=1"))
        self.assertTrue(ctx["tag_exact"] and ctx["has_sub_tags"])
        self.assertIn("tag_exact=1", ctx["original_query"])
        self.assertEqual([t.depth for t in ctx["all_tags"]][:2], [0, 1])

    @override_settings(WEB_ACCESS="ALL")
    def test_chips_name_the_ancestors(self) -> None:
        from webapp.models.tag_models import tag_post

        tag_post(self._msg(1, "salute post"), self.salute)
        html = self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk})).content.decode()
        self.assertIn('<span class="post-tag-path">Hand gestures › </span>Nazi salute', html)


class MessageTagPageTests(TestCase):
    def setUp(self) -> None:
        from webapp.models import MessageTag
        from webapp.models.tag_models import tag_post

        self.channel = make_channel(telegram_id=1, title="in", label=make_label("Org"))
        self.msg = Message.objects.create(telegram_id=1, channel=self.channel, message="tagged post")
        self.tag = MessageTag.objects.create(name="Watch")
        tag_post(self.msg, self.tag, note="check later")

    @override_settings(WEB_ACCESS="ALL")
    def test_tag_search_reaches_messages_outside_the_target(self) -> None:
        from webapp.models.tag_models import tag_post

        inspected = make_channel(telegram_id=2, title="inspected", to_inspect=True)
        outside = Message.objects.create(telegram_id=9, channel=inspected, message="from an inspected channel")
        tag_post(outside, self.tag)
        resp = self.client.get(reverse("message-search") + f"?tag={self.tag.pk}")
        self.assertContains(resp, "from an inspected channel")
        self.assertContains(resp, "tagged post")
        # Without a tag filter the search keeps its in-target scope.
        self.assertNotContains(self.client.get(reverse("message-search")), "from an inspected channel")

    @override_settings(WEB_ACCESS="ALL")
    def test_chips_and_editor_render_when_access_is_all(self) -> None:
        html = self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk})).content.decode()
        self.assertIn(f'href="{reverse("message-search")}?tag={self.tag.pk}"', html)
        self.assertIn("check later", html)
        self.assertIn("post-tags-btn", html)
        self.assertIn("webapp/js/post_tags.js", html)

    @override_settings(WEB_ACCESS="ALL")
    def test_tag_chips_cost_no_query_per_message(self) -> None:
        # The chips read tagging.tag and tagging.tagged_by; FETCH_RAISE does not reach
        # rows loaded by a custom Prefetch, so guard the select_related by query count.
        from django.contrib.auth.models import User
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from webapp.models import MessageTag
        from webapp.models.label_models import label_structure
        from webapp.models.tag_models import tag_post

        url = reverse("message-search") + "?tag=any"
        label_structure()  # read once and cached: neither request below pays for it

        def queries() -> int:
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(url)
            return len(ctx.captured_queries)

        baseline = queries()
        user = User.objects.create_user("u@x.co")
        for i in range(2, 6):
            msg = Message.objects.create(telegram_id=i, channel=self.channel, message=f"post {i}")
            tag = MessageTag.objects.create(name=f"tag {i}")
            tag_post(msg, tag, tagged_by=user)
        self.assertEqual(queries(), baseline)

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_hides_tags_from_anonymous_visitors(self) -> None:
        html = self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk})).content.decode()
        self.assertIn("tagged post", html)
        self.assertNotIn("check later", html)
        self.assertNotIn('class="post-tag', html)
        self.assertNotIn("post-tags-btn", html)

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_logged_in_non_staff_sees_tags_but_cannot_edit(self) -> None:
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("reader@x.co", password="x"))
        html = self.client.get(reverse("channel-detail", kwargs={"pk": self.channel.pk})).content.decode()
        self.assertIn("check later", html)
        self.assertNotIn("post-tags-btn", html)
        self.assertNotIn("webapp/js/post_tags.js", html)


class MessageTagPropagationTests(TestCase):
    """A tag goes on the post: the original and every share of it, whichever one is tagged."""

    def setUp(self) -> None:
        from webapp.models import MessageTag

        org = make_label("Org")
        self.a = make_channel(telegram_id=100, title="origin", label=org)
        self.b = make_channel(telegram_id=200, title="sharer B", label=org)
        self.c = make_channel(telegram_id=300, title="sharer C", label=org)
        self.original = Message.objects.create(telegram_id=5, channel=self.a, message="the post")
        self.share_b = Message.objects.create(
            telegram_id=1, channel=self.b, forwarded_from=self.a, fwd_from_channel_post=5
        )
        self.share_c = Message.objects.create(
            telegram_id=1, channel=self.c, forwarded_from=self.a, fwd_from_channel_post=5
        )
        self.other_post = Message.objects.create(
            telegram_id=2, channel=self.b, forwarded_from=self.a, fwd_from_channel_post=6
        )
        self.tag = MessageTag.objects.create(name="watch")

    def _members(self, tagging) -> set[int]:
        return set(tagging.members.values_list("message_id", flat=True))

    def test_message_origin(self) -> None:
        from webapp.models.tag_models import message_origin

        self.assertEqual(message_origin(self.original), (100, 5))
        self.assertEqual(message_origin(self.share_b), (100, 5))
        private = Message(channel=self.b, telegram_id=9, forwarded_from_private=999, fwd_from_channel_post=7)
        self.assertEqual(message_origin(private), (999, 7))
        no_post = Message(channel=self.b, telegram_id=10, forwarded_from=self.a)
        self.assertEqual(message_origin(no_post), (200, 10))

    def test_tagging_the_original_tags_every_share(self) -> None:
        from webapp.models.tag_models import tag_post

        tagging = tag_post(self.original, self.tag)
        self.assertEqual(self._members(tagging), {self.original.pk, self.share_b.pk, self.share_c.pk})

    def test_tagging_a_share_tags_the_original_and_the_other_shares(self) -> None:
        from webapp.models.tag_models import tag_post

        tagging = tag_post(self.share_b, self.tag)
        self.assertEqual(tagging.origin, (100, 5))
        self.assertEqual(self._members(tagging), {self.original.pk, self.share_b.pk, self.share_c.pk})

    def test_shares_of_a_post_from_a_private_channel_are_linked(self) -> None:
        from webapp.models.tag_models import tag_post

        p1 = Message.objects.create(telegram_id=20, channel=self.b, forwarded_from_private=999, fwd_from_channel_post=7)
        p2 = Message.objects.create(telegram_id=20, channel=self.c, forwarded_from_private=999, fwd_from_channel_post=7)
        Message.objects.create(telegram_id=21, channel=self.c, forwarded_from_private=999, fwd_from_channel_post=8)
        self.assertEqual(self._members(tag_post(p1, self.tag)), {p1.pk, p2.pk})

    def test_shares_whose_source_is_still_pending_are_linked(self) -> None:
        """A share left awaiting source resolution across runs belongs to its post like any other."""
        from webapp.models.tag_models import tag_post

        p1 = Message.objects.create(
            telegram_id=40, channel=self.b, pending_forward_telegram_id=777, fwd_from_channel_post=5
        )
        p2 = Message.objects.create(
            telegram_id=40, channel=self.c, pending_forward_telegram_id=777, fwd_from_channel_post=5
        )
        Message.objects.create(telegram_id=41, channel=self.c, pending_forward_telegram_id=777, fwd_from_channel_post=6)
        tagging = tag_post(p1, self.tag)
        self.assertEqual(tagging.origin, (777, 5))
        self.assertEqual(self._members(tagging), {p1.pk, p2.pk})

    def test_pending_share_of_a_known_channel_joins_its_post(self) -> None:
        """The source channel can exist by now while the share's lookup is still pending."""
        from webapp.models.tag_models import sync_tag_members, tag_post

        tagging = tag_post(self.original, self.tag)
        pending = Message.objects.create(
            telegram_id=42, channel=self.c, pending_forward_telegram_id=100, fwd_from_channel_post=5
        )
        self.assertEqual(sync_tag_members(), 1)
        self.assertIn(pending.pk, self._members(tagging))

    def test_tag_post_always_links_the_tagged_message(self) -> None:
        from webapp.models.tag_models import tag_post

        with mock.patch("webapp.models.tag_models.resolve_origin_messages", return_value={}):
            tagging = tag_post(self.share_b, self.tag)
        self.assertEqual(self._members(tagging), {self.share_b.pk})

    def test_forward_without_an_origin_post_id_is_a_post_of_its_own(self) -> None:
        from webapp.models.tag_models import tag_post

        n1 = Message.objects.create(telegram_id=30, channel=self.b, forwarded_from=self.a)
        Message.objects.create(telegram_id=30, channel=self.c, forwarded_from=self.a)
        self.assertEqual(self._members(tag_post(n1, self.tag)), {n1.pk})

    def test_sync_links_shares_and_originals_stored_after_the_tagging(self) -> None:
        from webapp.models.tag_models import sync_tag_members, tag_post

        self.original.delete()
        tagging = tag_post(self.share_b, self.tag)
        later_share = Message.objects.create(
            telegram_id=3, channel=self.c, forwarded_from=self.a, fwd_from_channel_post=5
        )
        original = Message.objects.create(telegram_id=5, channel=self.a)
        self.assertEqual(sync_tag_members(), 2)
        self.assertEqual(sync_tag_members(), 0)
        self.assertEqual(self._members(tagging), {self.share_b.pk, self.share_c.pk, later_share.pk, original.pk})

    def test_removing_the_tagging_untags_the_whole_post(self) -> None:
        from webapp.models import TaggedMessage
        from webapp.models.tag_models import tag_post

        tag_post(self.share_c, self.tag).delete()
        self.assertFalse(TaggedMessage.objects.exists())

    def test_tagged_message_survives_deleting_the_message_it_was_tagged_from(self) -> None:
        from webapp.models.tag_models import tag_post

        tagging = tag_post(self.share_b, self.tag)
        self.share_b.delete()
        tagging.refresh_from_db()
        self.assertIsNone(tagging.message)
        self.assertEqual(self._members(tagging), {self.original.pk, self.share_c.pk})

    @override_settings(WEB_ACCESS="ALL")
    def test_filter_and_counts_include_shares(self) -> None:
        from django.http import QueryDict

        from webapp.models.tag_models import TagTree, tag_message_counts, tag_post
        from webapp.views import _apply_message_options

        tag_post(self.share_c, self.tag)
        qs = Message.objects.all()
        visible = set(_apply_message_options(qs, QueryDict(f"tag={self.tag.pk}")).values_list("pk", flat=True))
        self.assertEqual(visible, {self.original.pk, self.share_b.pk, self.share_c.pk})
        self.assertEqual(tag_message_counts(TagTree.load())[self.tag.pk], (3, 3))

    @override_settings(WEB_ACCESS="ALL")
    def test_chip_shows_on_a_share_of_the_tagged_post(self) -> None:
        from webapp.models.tag_models import tag_post

        tag_post(self.original, self.tag, note="seen")
        html = self.client.get(reverse("channel-detail", kwargs={"pk": self.c.pk})).content.decode()
        self.assertIn(f'href="{reverse("message-search")}?tag={self.tag.pk}"', html)
        self.assertIn("seen", html)

    def test_merge_counts_messages_gained_across_shares(self) -> None:
        from webapp.models import MessageTag, MessageTagging
        from webapp.models.tag_models import tag_post

        target = MessageTag.objects.create(name="target")
        tag_post(self.share_b, self.tag, note="kept note")
        tag_post(self.original, target)
        tag_post(self.other_post, self.tag)
        # The post already carried the target; only other_post's single message is gained.
        self.assertEqual(self.tag.merge_into(target), 1)
        self.assertEqual(MessageTagging.objects.get(tag=target, origin_post_tid=5).note, "kept note")


class PictureLightboxTests(TestCase):
    """Pictures link to their full-size file, grouped per post for the viewer's arrows."""

    def setUp(self) -> None:
        import tempfile

        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def test_album_pictures_link_to_their_files_in_one_group(self) -> None:
        from django.core.files.base import ContentFile

        from webapp.models import MessagePicture

        channel = make_channel(telegram_id=1, title="c", label=make_label("Org"))
        urls = []
        for i in range(2):
            msg = Message.objects.create(telegram_id=10 + i, channel=channel, grouped_id=5, media_type="photo")
            pic = MessagePicture.objects.create(message=msg, telegram_id=900 + i)
            pic.picture.save(f"p{i}.jpg", ContentFile(b"jpeg-bytes"), save=True)
            urls.append(pic.picture.url)
        head = Message.objects.get(telegram_id=10)
        html = self.client.get(reverse("channel-detail", kwargs={"pk": channel.pk})).content.decode()
        for url in urls:
            self.assertIn(
                f'<a href="{url}" class="post-album-tile post-image-link" data-lightbox="post-{head.pk}">', html
            )
        self.assertIn("webapp/js/post_lightbox.js", html)


class UniqueMessagesTests(TestCase):
    """``unique=1``: one message per post — the original when listed, else the earliest listed share."""

    def setUp(self) -> None:
        org = make_label("Org")
        self.a = make_channel(telegram_id=100, title="A", label=org)
        self.b = make_channel(telegram_id=200, title="B", label=org)
        self.c = make_channel(telegram_id=300, title="C", label=org)
        self.outside = make_channel(telegram_id=400, title="outside", label=make_label("Out", is_in_target=False))

        def msg(channel, tid, day, **kw):
            return Message.objects.create(
                telegram_id=tid, channel=channel, date=datetime.datetime(2026, 1, day, tzinfo=datetime.UTC), **kw
            )

        # A post of in-target A, shared by B and C: only the original survives.
        self.original = msg(self.a, 1, 1)
        self.share_b = msg(self.b, 1, 2, forwarded_from=self.a, fwd_from_channel_post=1)
        self.share_c = msg(self.c, 1, 3, forwarded_from=self.a, fwd_from_channel_post=1)
        # A post of an out-of-target channel, shared twice: the earliest share survives.
        self.outside_post = msg(self.outside, 9, 1)
        self.late_share = msg(self.b, 2, 6, forwarded_from=self.outside, fwd_from_channel_post=9)
        self.early_share = msg(self.c, 2, 4, forwarded_from=self.outside, fwd_from_channel_post=9)
        # Shares of a private channel's post: the earliest survives.
        self.private_late = msg(self.b, 3, 8, forwarded_from_private=999, fwd_from_channel_post=5)
        self.private_early = msg(self.c, 3, 7, forwarded_from_private=999, fwd_from_channel_post=5)
        # A forward without an origin post id is a post of its own; so is a plain post.
        self.no_post_id = msg(self.b, 4, 9, forwarded_from=self.outside)
        self.plain = msg(self.c, 4, 9)

    def _listed(self, query: str) -> set[int]:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel__in=Channel.objects.in_target())
        return set(_apply_message_options(qs, QueryDict(query)).values_list("pk", flat=True))

    def test_unique_keeps_one_message_per_post(self) -> None:
        self.assertEqual(
            self._listed("unique=1"),
            {
                self.original.pk,
                self.early_share.pk,
                self.private_early.pk,
                self.no_post_id.pk,
                self.plain.pk,
            },
        )

    def test_without_unique_every_share_is_listed(self) -> None:
        self.assertIn(self.share_b.pk, self._listed(""))
        self.assertIn(self.late_share.pk, self._listed(""))

    def test_unique_chooses_among_what_the_other_options_kept(self) -> None:
        # With the original filtered out by date, the earliest share left stands for the post.
        listed = self._listed("unique=1&date_from=2026-01-02")
        self.assertIn(self.share_b.pk, listed)
        self.assertNotIn(self.share_c.pk, listed)

    def test_post_copies_counts_the_folded_messages(self) -> None:
        from django.http import QueryDict

        from webapp.views import _apply_message_options

        qs = Message.objects.filter(channel__in=Channel.objects.in_target())
        copies = dict(_apply_message_options(qs, QueryDict("unique=1")).values_list("pk", "post_copies"))
        self.assertEqual(copies[self.original.pk], 3)
        self.assertEqual(copies[self.early_share.pk], 2)
        self.assertEqual(copies[self.plain.pk], 1)

    def test_unique_marks_options_active_and_survives_pagination(self) -> None:
        from django.http import QueryDict

        from webapp.views import _message_options_context

        ctx = _message_options_context(QueryDict("unique=1"))
        self.assertTrue(ctx["unique"])
        self.assertTrue(ctx["options_active"])
        self.assertIn("unique=1", ctx["original_query"])

    def test_search_page_renders_unique_list_with_copy_counts(self) -> None:
        resp = self.client.get(reverse("message-search") + "?unique=1")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["page_obj"].paginator.count, 5)
        self.assertContains(resp, "appears 3 times in this list")


class SourcePostDateTests(TestCase):
    def test_details_show_when_the_source_post_was_published(self) -> None:
        origin = make_channel(telegram_id=1, title="origin", label=make_label("Org"))
        sharer = make_channel(telegram_id=2, title="sharer", label=make_label("Org2"))
        Message.objects.create(
            telegram_id=7,
            channel=sharer,
            date=datetime.datetime(2026, 3, 2, 15, 0, tzinfo=datetime.UTC),
            forwarded_from=origin,
            fwd_from_channel_post=42,
            fwd_from_date=datetime.datetime(2026, 3, 1, 9, 30, tzinfo=datetime.UTC),
        )
        html = self.client.get(reverse("channel-detail", kwargs={"pk": sharer.pk})).content.decode()
        self.assertIn('<time datetime="2026-03-01T', html)
        self.assertIn("before this share", html)
