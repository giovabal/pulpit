"""Tests for backoffice: access control, API utils, serializers, and all viewsets."""

from __future__ import annotations

import datetime
import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from events.models import Event, EventType
from webapp.models import Channel, LabelGroup, Message, SearchTerm
from webapp.test_helpers import attribute, label_group, make_channel, make_label

# ---------------------------------------------------------------------------
# backoffice/api/utils.py — _normalize
# ---------------------------------------------------------------------------


class NormalizeTests(TestCase):
    def test_empty_string_returns_empty(self):
        from backoffice.api.utils import _normalize

        self.assertEqual(_normalize(""), "")

    def test_lowercases(self):
        from backoffice.api.utils import _normalize

        self.assertEqual(_normalize("UPPER"), "upper")

    def test_strips_accents(self):
        from backoffice.api.utils import _normalize

        self.assertEqual(_normalize("Hélix"), "helix")
        self.assertEqual(_normalize("ñoño"), "nono")
        self.assertEqual(_normalize("çà"), "ca")

    def test_mixed_accent_and_case(self):
        from backoffice.api.utils import _normalize

        self.assertEqual(_normalize("Ça Va"), "ca va")

    def test_plain_ascii_unchanged(self):
        from backoffice.api.utils import _normalize

        self.assertEqual(_normalize("hello world"), "hello world")


# ---------------------------------------------------------------------------
# backoffice/api/permissions.py — BackofficePermission
# ---------------------------------------------------------------------------


class BackofficePermissionTests(TestCase):
    def _make_request(self, is_staff=False, is_authenticated=True):
        from unittest.mock import MagicMock

        req = MagicMock()
        req.user = MagicMock()
        req.user.is_staff = is_staff
        req.user.is_authenticated = is_authenticated
        return req

    @override_settings(WEB_ACCESS="ALL")
    def test_web_access_all_always_permits(self):
        from backoffice.api.permissions import BackofficePermission

        perm = BackofficePermission()
        self.assertTrue(perm.has_permission(self._make_request(is_staff=False), None))
        self.assertTrue(perm.has_permission(self._make_request(is_authenticated=False), None))

    @override_settings(WEB_ACCESS="OPEN")
    def test_web_access_open_requires_staff(self):
        from backoffice.api.permissions import BackofficePermission

        perm = BackofficePermission()
        self.assertTrue(perm.has_permission(self._make_request(is_staff=True), None))
        self.assertFalse(perm.has_permission(self._make_request(is_staff=False), None))

    @override_settings(WEB_ACCESS="PROTECTED")
    def test_web_access_protected_requires_staff(self):
        from backoffice.api.permissions import BackofficePermission

        perm = BackofficePermission()
        self.assertTrue(perm.has_permission(self._make_request(is_staff=True), None))
        self.assertFalse(perm.has_permission(self._make_request(is_staff=False), None))


# ---------------------------------------------------------------------------
# backoffice/api/authentication.py — the CSRF check of every write
# ---------------------------------------------------------------------------


@override_settings(WEB_ACCESS="ALL")
class ApiCsrfTests(TestCase):
    """Nobody signs in under WEB_ACCESS=ALL, and DRF's own session authentication checks the CSRF token of
    signed-in users only: without the check here, any page open in the same browser could write to the API."""

    def setUp(self):
        from django.test import Client

        self.browser = Client(enforce_csrf_checks=True)

    def test_a_write_without_token_is_refused(self):
        for url, body in (
            ("/manage/api/search-terms/", {"word": "x"}),
            ("/manage/api/label-groups/", {"name": "g", "is_partition": "true"}),
            ("/manage/api/users/", {"email": "a@example.com", "password": "harbour-lantern-42"}),
            ("/manage/api/maintenance/tmp/clear/", None),
        ):
            # What a form on another site sends: no token, and the browser's Origin header.
            resp = self.browser.post(url, body, HTTP_ORIGIN="https://elsewhere.example")
            self.assertEqual(resp.status_code, 403, url)
            self.assertIn("CSRF", resp.json()["detail"])
        self.assertFalse(SearchTerm.objects.exists())
        self.assertFalse(LabelGroup.objects.filter(name="g").exists())
        self.assertFalse(User.objects.exists())

    def test_a_token_does_not_help_a_request_from_another_site(self):
        self.browser.get(reverse("backoffice:search-terms"))
        token = self.browser.cookies["csrftoken"].value
        resp = self.browser.post(
            "/manage/api/search-terms/",
            json.dumps({"word": "x"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="https://elsewhere.example",
        )
        self.assertEqual(resp.status_code, 403)

    def test_every_manage_page_hands_out_the_token_its_script_sends_back(self):
        # No page renders a {% csrf_token %} under ALL (there is no logout form): the context processor
        # asks for the cookie, or crud.js would send an empty X-CSRFToken and every save would fail.
        for name in ("channels", "labels", "tags", "search-terms", "events", "users", "maintenance"):
            browser = type(self.browser)(enforce_csrf_checks=True)
            page = browser.get(reverse(f"backoffice:{name}"))
            self.assertEqual(page.status_code, 200, name)
            self.assertIn("csrftoken", browser.cookies, name)
        token = browser.cookies["csrftoken"].value
        resp = browser.post(
            "/manage/api/search-terms/",
            json.dumps({"word": "x"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 201)

    def test_the_pages_with_the_tag_editor_hand_it_out_too(self):
        # post_tags.js writes to the same API from the message lists.
        page = self.browser.get(reverse("home"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("csrftoken", self.browser.cookies)

    def test_reading_needs_no_token(self):
        self.assertEqual(self.browser.get("/manage/api/search-terms/").status_code, 200)


# ---------------------------------------------------------------------------
# backoffice/views.py — StaffRequiredMixin
# ---------------------------------------------------------------------------


class StaffRequiredMixinTests(TestCase):
    @override_settings(WEB_ACCESS="ALL")
    def test_all_mode_anonymous_user_can_access_channels(self):
        resp = self.client.get(reverse("backoffice:channels"))
        self.assertEqual(resp.status_code, 200)

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_anonymous_user_redirected(self):
        resp = self.client.get(reverse("backoffice:channels"))
        self.assertIn(resp.status_code, (302, 403))

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_staff_user_can_access(self):
        staff = User.objects.create_user("staff", password="x", is_staff=True)
        self.client.force_login(staff)
        resp = self.client.get(reverse("backoffice:channels"))
        self.assertEqual(resp.status_code, 200)

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_non_staff_authenticated_user_gets_403(self):
        # WebAccessMiddleware returns 403 (not a redirect) for authenticated non-staff on /manage/.
        regular = User.objects.create_user("regular", password="x", is_staff=False)
        self.client.force_login(regular)
        resp = self.client.get(reverse("backoffice:channels"))
        self.assertEqual(resp.status_code, 403)


class BackofficePageTests(TestCase):
    """All page views return 200 under WEB_ACCESS=ALL (the default)."""

    def _check(self, url_name, kwargs=None):
        resp = self.client.get(reverse(f"backoffice:{url_name}", kwargs=kwargs))
        self.assertEqual(resp.status_code, 200, msg=f"{url_name} returned {resp.status_code}")

    def test_channels_page(self):
        self._check("channels")

    def test_channel_update_page(self):
        label = make_label("Org", color="#ff0000")
        ch = make_channel(telegram_id=1, title="T", label=label)
        self._check("channel-update", kwargs={"pk": ch.pk})

    def test_labels_page(self):
        self._check("labels")

    def test_search_terms_page(self):
        self._check("search-terms")

    def test_events_page(self):
        self._check("events")

    def test_users_page(self):
        self._check("users")

    def test_emoji_packs_page(self):
        self._check("custom-emoji-packs")

    def test_domains_page(self):
        self._check("domains")

    def test_the_version_check_is_asked_with_the_installed_version_in_its_address(self):
        # The check's answer names the installed version and the browser keeps it for an hour: an answer kept
        # from before an upgrade must not be read after it, so each version asks at an address of its own.
        for version in ("0.24", "0.25dev"):
            with override_settings(APP_VERSION=version):
                page = self.client.get(reverse("backoffice:maintenance"))
                self.assertContains(page, f'data-version-check-url="/version/check/?v={version}"')
                self.assertContains(page, f'<span id="bo-update-current">{version}</span>')

    def test_calibration_page(self):
        self._check("calibration")
        resp = self.client.get("/manage/calibration/")
        self.assertContains(resp, "Parameters that can be calibrated")
        self.assertContains(resp, "backoffice/js/calibration.js")
        # Every page of the section links to it.
        self.assertContains(self.client.get(reverse("backoffice:channels")), 'href="/manage/calibration/"')

    def test_calibration_page_carries_the_resource_graphs_when_they_are_on(self):
        with override_settings(RESOURCE_MONITOR=True):
            page = self.client.get("/manage/calibration/").content.decode()
        self.assertIn('id="bo-calib-resources"', page)
        self.assertIn("/operations/resources/calibrate/", page)
        self.assertIn("runner/js/resources.js", page)
        self.assertIn("runner/css/resources.css", page)
        with override_settings(RESOURCE_MONITOR=False):
            page = self.client.get("/manage/calibration/").content.decode()
        for part in ("bo-calib-resources", "runner/js/resources.js", "runner/css/resources.css"):
            self.assertNotIn(part, page)
        self.assertIn("backoffice/js/calibration.js", page)


# ---------------------------------------------------------------------------
# Helpers shared by API tests
# ---------------------------------------------------------------------------


def _api(path):
    """Return the full URL for a backoffice API path."""
    return f"/manage/api/{path}"


class _ApiTestCase(TestCase):
    """Base with JSON helpers."""

    def jget(self, url, **kwargs):
        return self.client.get(url, **kwargs)

    def jpost(self, url, data):
        return self.client.post(url, json.dumps(data), content_type="application/json")

    def jpatch(self, url, data):
        return self.client.patch(url, json.dumps(data), content_type="application/json")

    def jdelete(self, url):
        return self.client.delete(url)


# ---------------------------------------------------------------------------
# backoffice/api — LabelViewSet
# ---------------------------------------------------------------------------


class LabelViewSetTests(_ApiTestCase):
    def setUp(self):
        from webapp.models import Label

        self.Label = Label
        self.group = label_group()  # primary 'Organization' partition group
        self.label = make_label("Alpha", color="#ff0000", is_in_target=True, group=self.group)

    def test_list_returns_labels(self):
        resp = self.jget(_api("labels/"))
        names = [o["name"] for o in resp.json()["results"]]
        self.assertIn("Alpha", names)

    def test_list_includes_channel_count(self):
        make_channel(telegram_id=1, title="T", label=self.label)
        resp = self.jget(_api("labels/"))
        label = next(o for o in resp.json()["results"] if o["name"] == "Alpha")
        self.assertEqual(label["channel_count"], 1)

    def test_create_label(self):
        resp = self.jpost(
            _api("labels/"),
            {"name": "Beta", "color": "#00ff00", "is_in_target": False, "group_id": self.group.pk},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(self.Label.objects.filter(name="Beta").exists())

    def test_update_label(self):
        resp = self.jpatch(_api(f"labels/{self.label.pk}/"), {"is_in_target": False})
        self.assertEqual(resp.status_code, 200)
        self.label.refresh_from_db()
        self.assertFalse(self.label.is_in_target)

    def test_delete_label(self):
        resp = self.jdelete(_api(f"labels/{self.label.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(self.Label.objects.filter(pk=self.label.pk).exists())


# ---------------------------------------------------------------------------
# backoffice/api — LabelGroupViewSet
# ---------------------------------------------------------------------------


class LabelGroupViewSetTests(_ApiTestCase):
    def setUp(self):
        self.group = label_group()  # primary 'Organization' partition group

    def test_list_returns_groups(self):
        resp = self.jget(_api("label-groups/"))
        names = [g["name"] for g in resp.json()["results"]]
        self.assertIn("Organization", names)

    def test_list_includes_label_count(self):
        make_label("Alpha", group=self.group)
        make_label("Beta", group=self.group)
        resp = self.jget(_api("label-groups/"))
        grp = next(g for g in resp.json()["results"] if g["name"] == "Organization")
        self.assertEqual(grp["label_count"], 2)

    def test_create_group(self):
        resp = self.jpost(
            _api("label-groups/"),
            {"name": "Topic", "color": "#00ff00", "is_partition": False, "is_primary": False},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(LabelGroup.objects.filter(name="Topic").exists())

    def test_update_group(self):
        resp = self.jpatch(_api(f"label-groups/{self.group.pk}/"), {"description": "edited"})
        self.assertEqual(resp.status_code, 200)
        self.group.refresh_from_db()
        self.assertEqual(self.group.description, "edited")

    def test_switch_to_partition_with_overlap_rejected(self):
        # Switching a group to a partition is refused while a channel holds overlapping
        # periods in it; the error names the conflict so it can be fixed.
        grp = LabelGroup.objects.create(name="Topic", is_partition=False, color="#123456")
        a = make_label("A", group=grp)
        b = make_label("B", group=grp)
        ch = make_channel(telegram_id=900, title="Chan")
        attribute(ch, a, start=datetime.date(2020, 1, 1), end=datetime.date(2021, 1, 1))
        attribute(ch, b, start=datetime.date(2020, 6, 1), end=None)  # overlaps A
        resp = self.jpatch(_api(f"label-groups/{grp.pk}/"), {"is_partition": True})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Chan", json.dumps(resp.json()))
        grp.refresh_from_db()
        self.assertFalse(grp.is_partition)  # rejected, not persisted

    def test_setting_primary_demotes_others(self):
        # Promoting another group to primary must demote the existing primary group.
        other = LabelGroup.objects.create(name="Topic", is_partition=False, is_primary=False)
        resp = self.jpatch(_api(f"label-groups/{other.pk}/"), {"is_primary": True})
        self.assertEqual(resp.status_code, 200)
        other.refresh_from_db()
        self.group.refresh_from_db()
        self.assertTrue(other.is_primary)
        self.assertFalse(self.group.is_primary)

    def test_delete_group(self):
        other = LabelGroup.objects.create(name="Topic", is_partition=False, is_primary=False)
        resp = self.jdelete(_api(f"label-groups/{other.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(LabelGroup.objects.filter(pk=other.pk).exists())


# ---------------------------------------------------------------------------
# backoffice/api — LabelParentViewSet (container groups)
# ---------------------------------------------------------------------------


class LabelParentViewSetTests(_ApiTestCase):
    def setUp(self):
        from webapp.models import LabelParent

        self.LabelParent = LabelParent
        self.continents = LabelGroup.objects.create(name="Continents", is_container=True)
        self.europe = make_label("Europe", group=self.continents, is_in_target=False)
        self.asia = make_label("Asia", group=self.continents, is_in_target=False)
        self.nations = LabelGroup.objects.create(name="Nation")
        self.france = make_label("France", group=self.nations, is_in_target=False)

    def _assign(self, parent, label):
        return self.jpost(_api("label-parents/"), {"parent_id": parent.pk, "label_id": label.pk})

    def test_assign_child(self):
        resp = self._assign(self.europe, self.france)
        self.assertEqual(resp.status_code, 201)
        link = self.LabelParent.objects.get()
        self.assertEqual(link.parent, self.europe)
        self.assertEqual(link.parent_group, self.continents)

    def test_reassign_moves_within_container(self):
        # POST upserts on (label, container group): dropping France on Asia moves it.
        self._assign(self.europe, self.france)
        resp = self._assign(self.asia, self.france)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.LabelParent.objects.count(), 1)
        self.assertEqual(self.LabelParent.objects.get().parent, self.asia)

    def test_non_container_parent_rejected(self):
        resp = self._assign(self.france, self.europe)  # Nation is not a container
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.LabelParent.objects.count(), 0)

    def test_same_group_child_rejected(self):
        resp = self._assign(self.europe, self.asia)
        self.assertEqual(resp.status_code, 400)

    def test_list_filtered_by_container_group(self):
        # A label may sit under one parent per container group; ?group= scopes the listing.
        self._assign(self.europe, self.france)
        unions = LabelGroup.objects.create(name="Unions", is_container=True)
        eu = make_label("EU", group=unions, is_in_target=False)
        self._assign(eu, self.france)
        resp = self.jget(_api(f"label-parents/?group={self.continents.pk}"))
        rows = resp.json()["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["parent_name"], "Europe")
        self.assertEqual(rows[0]["label_name"], "France")
        self.assertEqual(self.LabelParent.objects.count(), 2)

    def test_move_cannot_cross_container_groups(self):
        self._assign(self.europe, self.france)
        link = self.LabelParent.objects.get()
        unions = LabelGroup.objects.create(name="Unions", is_container=True)
        eu = make_label("EU", group=unions, is_in_target=False)
        resp = self.jpatch(_api(f"label-parents/{link.pk}/"), {"parent_id": eu.pk})
        self.assertEqual(resp.status_code, 400)

    def test_unassign(self):
        self._assign(self.europe, self.france)
        link = self.LabelParent.objects.get()
        resp = self.jdelete(_api(f"label-parents/{link.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(self.LabelParent.objects.count(), 0)

    def test_unset_container_with_children_rejected(self):
        self._assign(self.europe, self.france)
        resp = self.jpatch(_api(f"label-groups/{self.continents.pk}/"), {"is_container": False})
        self.assertEqual(resp.status_code, 400)
        self.continents.refresh_from_db()
        self.assertTrue(self.continents.is_container)

    def test_unset_container_without_children_ok(self):
        resp = self.jpatch(_api(f"label-groups/{self.continents.pk}/"), {"is_container": False})
        self.assertEqual(resp.status_code, 200)
        self.continents.refresh_from_db()
        self.assertFalse(self.continents.is_container)

    def test_channel_label_on_container_label_rejected(self):
        # Container labels only contain other labels — a channel-label period on one is a 400.
        ch = make_channel(telegram_id=1, title="Chan")
        resp = self.jpost(_api("channel-labels/"), {"channel_id": ch.pk, "label_id": self.europe.pk})
        self.assertEqual(resp.status_code, 400)

    def test_bulk_assign_container_label_rejected(self):
        ch = make_channel(telegram_id=1, title="Chan")
        resp = self.jpost(_api("channels/bulk-assign/"), {"ids": [ch.pk], "label_id": self.europe.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(ch.channel_labels.count(), 0)

    def test_become_container_with_channel_links_rejected(self):
        # Nation has a channel attributed to France — it cannot become a container.
        make_channel(telegram_id=1, title="Chan", label=self.france)
        resp = self.jpatch(_api(f"label-groups/{self.nations.pk}/"), {"is_container": True})
        self.assertEqual(resp.status_code, 400)
        self.nations.refresh_from_db()
        self.assertFalse(self.nations.is_container)


# ---------------------------------------------------------------------------
# backoffice/api — ChannelViewSet
# ---------------------------------------------------------------------------


class ChannelViewSetTests(_ApiTestCase):
    def setUp(self):
        self.label = make_label("OrgA", color="#ff0000", is_in_target=True)
        self.label2 = make_label("OrgB", color="#0000ff")
        self.ch = make_channel(telegram_id=1, title="Alpha Channel", username="alpha", label=self.label)
        self.ch_lost = make_channel(telegram_id=2, title="Lost", is_lost=True)
        self.ch_private = make_channel(telegram_id=3, title="Private", is_private=True)

    def test_list_returns_channels(self):
        resp = self.jget(_api("channels/"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(self.ch.pk, ids)

    def test_retrieve_single_channel(self):
        resp = self.jget(_api(f"channels/{self.ch.pk}/"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["title"], "Alpha Channel")

    def test_create_label_assigns_current_label(self):
        ch = make_channel(telegram_id=50, title="Fresh")
        resp = self.jpost(_api("channel-labels/"), {"channel_id": ch.pk, "label_id": self.label2.pk})
        self.assertEqual(resp.status_code, 201)
        ch.refresh_from_db()
        self.assertEqual(ch.current_label, self.label2)

    def test_delete_label_clears_current_label(self):
        cl = self.ch.channel_labels.first()
        resp = self.jdelete(_api(f"channel-labels/{cl.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.ch.refresh_from_db()
        self.assertIsNone(self.ch.current_label)

    def test_create_overlapping_label_rejected(self):
        # self.ch already has an open-ended period under self.label (a partition group); a
        # second open period in the same partition group overlaps.
        resp = self.jpost(_api("channel-labels/"), {"channel_id": self.ch.pk, "label_id": self.label2.pk})
        self.assertEqual(resp.status_code, 400)

    def test_search_filter_by_title(self):
        resp = self.jget(_api("channels/?search=Alpha"))
        titles = [c["title"] for c in resp.json()["results"]]
        self.assertIn("Alpha Channel", titles)
        self.assertNotIn("Lost", titles)

    def test_status_filter_in_target(self):
        resp = self.jget(_api("channels/?status=in_target"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(self.ch.pk, ids)
        self.assertNotIn(self.ch_lost.pk, ids)

    def test_a_channel_labelled_in_target_is_not_shown_as_environment(self):
        # Both were reached by the environment crawl; the second was labelled in target afterwards.
        reached = make_channel(telegram_id=20, title="Reached", environment_depth=1)
        adopted = make_channel(telegram_id=21, title="Adopted", environment_depth=1, label=self.label)
        outside = make_label("Outside the study", is_in_target=False)
        boring = make_channel(telegram_id=22, title="Boring", environment_depth=2, label=outside)
        rows = {c["id"]: c for c in self.jget(_api("channels/")).json()["results"]}
        self.assertEqual(
            (
                rows[reached.pk]["environment_depth"],
                rows[adopted.pk]["environment_depth"],
                rows[boring.pk]["environment_depth"],
            ),
            (1, None, 2),
        )
        self.assertIsNone(self.jget(_api(f"channels/{adopted.pk}/")).json()["environment_depth"])
        listed = {c["id"] for c in self.jget(_api("channels/?status=environment")).json()["results"]}
        self.assertEqual(listed, {reached.pk, boring.pk})
        self.assertIn(adopted.pk, {c["id"] for c in self.jget(_api("channels/?status=in_target")).json()["results"]})
        # The stamp is the crawler's: it cannot be written through the API.
        self.jpatch(_api(f"channels/{reached.pk}/"), {"environment_depth": 5})
        reached.refresh_from_db()
        self.assertEqual(reached.environment_depth, 1)

    def test_status_filter_lost(self):
        resp = self.jget(_api("channels/?status=lost"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(self.ch_lost.pk, ids)
        self.assertNotIn(self.ch.pk, ids)

    def test_status_filter_private(self):
        resp = self.jget(_api("channels/?status=private"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(self.ch_private.pk, ids)

    def test_status_filter_user_and_bot(self):
        person = make_channel(telegram_id=97, username="SomeContact", is_user_account=True)
        bot = make_channel(telegram_id=98, username="SomeBot", is_user_account=True, is_bot=True)
        users = [c["id"] for c in self.jget(_api("channels/?status=user")).json()["results"]]
        bots = self.jget(_api("channels/?status=bot")).json()["results"]
        self.assertEqual(users, [person.pk])
        self.assertEqual([c["id"] for c in bots], [bot.pk])
        self.assertEqual(bots[0]["channel_type"], "bot")

    def test_status_filter_unassigned(self):
        unassigned = make_channel(telegram_id=99, title="Unassigned")
        resp = self.jget(_api("channels/?status=unassigned"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(unassigned.pk, ids)
        self.assertNotIn(self.ch.pk, ids)

    def test_label_filter(self):
        resp = self.jget(_api(f"channels/?label={self.label.pk}"))
        ids = [c["id"] for c in resp.json()["results"]]
        self.assertIn(self.ch.pk, ids)

    def test_bulk_assign_label(self):
        ch2 = make_channel(telegram_id=20, title="C2")
        resp = self.jpost(_api("channels/bulk-assign/"), {"ids": [self.ch.pk, ch2.pk], "label_id": self.label2.pk})
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        ch2.refresh_from_db()
        self.assertEqual(self.ch.current_label, self.label2)
        self.assertEqual(ch2.current_label, self.label2)

    def test_bulk_assign_no_ids_returns_400(self):
        resp = self.jpost(_api("channels/bulk-assign/"), {"ids": []})
        self.assertEqual(resp.status_code, 400)

    def test_replace_labels_periods_only(self):
        # Backward-compatible: a request carrying only `periods` still replaces the labelling.
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {"periods": [{"label_id": self.label2.pk, "start": None, "end": None}]},
        )
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.current_label, self.label2)

    def test_replace_labels_saves_flags_and_periods(self):
        # The channel editor's single save endpoint applies flags + labels together.
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {
                "is_private": True,
                "to_inspect": True,
                "periods": [{"label_id": self.label2.pk, "start": None, "end": None}],
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertTrue(self.ch.is_private)
        self.assertTrue(self.ch.to_inspect)
        self.assertEqual(self.ch.current_label, self.label2)

    def test_replace_labels_saves_the_scope_note(self):
        # The editor sends the reason with the labels; a save that leaves it out keeps it.
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {"scope_note": "  Listed in the club directory.  ", "periods": []},
        )
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.scope_note, "Listed in the club directory.")
        self.jpost(_api(f"channels/{self.ch.pk}/replace-labels/"), {"periods": []})
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.scope_note, "Listed in the club directory.")
        self.assertEqual(self.jget(_api(f"channels/{self.ch.pk}/")).json()["scope_note"], self.ch.scope_note)

    def test_replace_labels_rolls_back_the_scope_note_on_period_error(self):
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {"scope_note": "Never saved.", "periods": [{"label_id": 999999, "start": None, "end": None}]},
        )
        self.assertEqual(resp.status_code, 400)
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.scope_note, "")

    def test_needs_review_is_saved_and_filtered(self):
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {"needs_review": True, "periods": [{"label_id": self.label.pk, "start": None, "end": None}]},
        )
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertTrue(self.ch.needs_review)
        other = make_channel(telegram_id=21, title="Not flagged")
        ids = [c["id"] for c in self.jget(_api("channels/?review=1")).json()["results"]]
        self.assertEqual(ids, [self.ch.pk])
        self.assertIn(other.pk, [c["id"] for c in self.jget(_api("channels/?review=0")).json()["results"]])
        # It combines with the other filters: a flagged channel holding the label, and only it.
        ids = [c["id"] for c in self.jget(_api(f"channels/?review=1&label={self.label.pk}")).json()["results"]]
        self.assertEqual(ids, [self.ch.pk])
        self.assertEqual(self.jget(_api(f"channels/?review=1&label={self.label2.pk}")).json()["results"], [])
        self.jpatch(_api(f"channels/{self.ch.pk}/"), {"needs_review": False})
        self.ch.refresh_from_db()
        self.assertFalse(self.ch.needs_review)

    def test_a_scope_note_changed_meanwhile_is_never_overwritten(self):
        url = _api(f"channels/{self.ch.pk}/replace-labels/")
        self.ch.scope_note = "Theirs."
        self.ch.save()
        periods = [{"label_id": self.label.pk, "start": None, "end": None}]
        # Both changed it: refused, nothing saved.
        resp = self.jpost(url, {"scope_note": "Mine.", "scope_note_was": "", "needs_review": True, "periods": periods})
        self.assertEqual(resp.status_code, 409)
        self.ch.refresh_from_db()
        self.assertEqual((self.ch.scope_note, self.ch.needs_review), ("Theirs.", False))
        # This editor left it as loaded: their note stays, the rest is saved, and the stored note comes back.
        resp = self.jpost(url, {"scope_note": "", "scope_note_was": "", "needs_review": True, "periods": periods})
        self.assertEqual((resp.status_code, resp.json()["scope_note"]), (200, "Theirs."))
        self.ch.refresh_from_db()
        self.assertEqual((self.ch.scope_note, self.ch.needs_review), ("Theirs.", True))
        # Nobody else changed it: saved.
        resp = self.jpost(url, {"scope_note": "Mine.", "scope_note_was": "Theirs.", "periods": periods})
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.scope_note, "Mine.")

    def test_a_toggle_never_writes_back_a_stale_note(self):
        from backoffice.api.serializers import ChannelSerializer

        stale = Channel.objects.get(pk=self.ch.pk)  # the row as a list page read it
        Channel.objects.filter(pk=self.ch.pk).update(scope_note="Saved by the editor meanwhile.")
        serializer = ChannelSerializer(stale, data={"to_inspect": True}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        self.ch.refresh_from_db()
        self.assertEqual((self.ch.to_inspect, self.ch.scope_note), (True, "Saved by the editor meanwhile."))

    def test_patch_guards_a_note_when_told_what_it_loaded(self):
        url = _api(f"channels/{self.ch.pk}/")
        Channel.objects.filter(pk=self.ch.pk).update(scope_note="Theirs.")
        resp = self.jpatch(url, {"scope_note": "Mine.", "scope_note_was": ""})
        self.assertEqual(resp.status_code, 409)
        self.assertIn("Someone else changed", resp.json()["detail"])
        self.assertEqual(self.jpatch(url, {"scope_note": "Mine.", "scope_note_was": "Theirs."}).status_code, 200)

    def test_line_endings_never_make_a_false_conflict(self):
        from backoffice.api.views import _scope_note_conflict

        sent = {"scope_note": "one\ntwo"}
        self.assertEqual(_scope_note_conflict("one\r\ntwo", "one\ntwo", sent), "")
        self.assertEqual(sent, {"scope_note": "one\ntwo"})

    def test_patch_scope_note(self):
        resp = self.jpatch(_api(f"channels/{self.ch.pk}/"), {"scope_note": "Out of scope since its rename."})
        self.assertEqual(resp.status_code, 200)
        self.ch.refresh_from_db()
        self.assertEqual(self.ch.scope_note, "Out of scope since its rename.")

    def test_replace_labels_rolls_back_flags_on_period_error(self):
        # A bad period must roll back the flag changes too (one transaction): the channel is
        # left exactly as it was, never with its flags committed while the labelling failed.
        resp = self.jpost(
            _api(f"channels/{self.ch.pk}/replace-labels/"),
            {
                "is_private": True,
                "periods": [{"label_id": 999999, "start": None, "end": None}],
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.ch.refresh_from_db()
        self.assertFalse(self.ch.is_private)
        # The original labelling survived the rollback.
        self.assertEqual(self.ch.current_label, self.label)


# ---------------------------------------------------------------------------
# backoffice/api — ChannelVacancyViewSet
# ---------------------------------------------------------------------------


class ChannelVacancyViewSetTests(_ApiTestCase):
    """Any channel can be a vacancy, with or without a closure date: left empty, it is the day after the
    channel's last stored message."""

    def setUp(self):
        self.ch = make_channel(telegram_id=1, title="Closed")
        self.empty = make_channel(telegram_id=2, title="Nothing stored")
        self.person = make_channel(telegram_id=3, title="A person", is_user_account=True)
        Message.objects.create(
            telegram_id=1, channel=self.ch, date=datetime.datetime(2024, 3, 5, 10, tzinfo=datetime.timezone.utc)
        )

    def test_a_vacancy_without_a_date_closes_after_its_last_message(self):
        resp = self.jpost(_api("vacancies/"), {"channel_id": self.ch.pk, "closure_date": None})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIsNone(resp.json()["closure_date"])
        self.assertEqual(resp.json()["effective_closure_date"], "2024-03-06")
        self.assertEqual(resp.json()["closure_source"], "last_message")
        self.jpost(_api("vacancies/"), {"channel_id": self.empty.pk})
        rows = {r["channel_id"]: r for r in self.jget(_api("vacancies/")).json()["results"]}
        # The list reads the same closure through its annotation.
        self.assertEqual(rows[self.ch.pk]["effective_closure_date"], "2024-03-06")
        self.assertEqual(
            (rows[self.empty.pk]["effective_closure_date"], rows[self.empty.pk]["closure_source"]), (None, "")
        )

    def test_a_recorded_date_is_used_as_is(self):
        resp = self.jpost(_api("vacancies/"), {"channel_id": self.ch.pk, "closure_date": "2024-01-01"})
        self.assertEqual(resp.json()["effective_closure_date"], "2024-01-01")
        self.assertEqual(resp.json()["closure_source"], "recorded")

    def test_a_user_account_cannot_be_a_vacancy(self):
        resp = self.jpost(_api("vacancies/"), {"channel_id": self.person.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("channel_id", resp.json())

    def test_the_channel_picker_lists_every_channel_but_user_accounts(self):
        lost = make_channel(telegram_id=4, title="Lost", is_lost=True)
        listed = {c["id"] for c in self.jget(_api("channels/?status=channels")).json()["results"]}
        self.assertEqual(listed, {self.ch.pk, self.empty.pk, lost.pk})


# ---------------------------------------------------------------------------
# backoffice/api — SearchTermViewSet
# ---------------------------------------------------------------------------


class SearchTermViewSetTests(_ApiTestCase):
    def test_list_returns_search_terms(self):
        SearchTerm.objects.create(word="ukraine")
        resp = self.jget(_api("search-terms/"))
        words = [s["word"] for s in resp.json()["results"]]
        self.assertIn("ukraine", words)

    def test_create_lowercases_word(self):
        resp = self.jpost(_api("search-terms/"), {"word": "TELEGRAM"})
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(SearchTerm.objects.filter(word="telegram").exists())
        # A genuinely new term reports created=True so the client inserts a row + bumps the count.
        self.assertTrue(resp.json()["created"])

    def test_create_trims_whitespace(self):
        resp = self.jpost(_api("search-terms/"), {"word": "  test  "})
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(SearchTerm.objects.filter(word="test").exists())

    def test_create_deduplicates(self):
        SearchTerm.objects.create(word="news")
        resp = self.jpost(_api("search-terms/"), {"word": "NEWS"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(SearchTerm.objects.filter(word="news").count(), 1)
        # An existing term reports created=False so the client skips the phantom-row insert.
        self.assertFalse(resp.json()["created"])

    def test_delete_search_term(self):
        st = SearchTerm.objects.create(word="delete-me")
        resp = self.jdelete(_api(f"search-terms/{st.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(SearchTerm.objects.filter(pk=st.pk).exists())


# ---------------------------------------------------------------------------
# backoffice/api — EventTypeViewSet
# ---------------------------------------------------------------------------


class EventTypeViewSetTests(_ApiTestCase):
    def test_list_returns_event_types(self):
        EventType.objects.create(name="Protest", color="#ff0000")
        resp = self.jget(_api("event-types/"))
        names = [e["name"] for e in resp.json()["results"]]
        self.assertIn("Protest", names)

    def test_create_event_type(self):
        resp = self.jpost(_api("event-types/"), {"name": "Election", "color": "#0000ff"})
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(EventType.objects.filter(name="Election").exists())

    def test_event_count_annotation(self):
        et = EventType.objects.create(name="TypeA", color="#000000")
        Event.objects.create(date="2026-01-01", subject="E1", action=et)
        resp = self.jget(_api("event-types/"))
        entry = next(e for e in resp.json()["results"] if e["name"] == "TypeA")
        self.assertEqual(entry["event_count"], 1)

    def test_delete_event_type(self):
        et = EventType.objects.create(name="Temp", color="#aaaaaa")
        resp = self.jdelete(_api(f"event-types/{et.pk}/"))
        self.assertEqual(resp.status_code, 204)


# ---------------------------------------------------------------------------
# backoffice/api — EventViewSet
# ---------------------------------------------------------------------------


class EventViewSetTests(_ApiTestCase):
    def setUp(self):
        self.et1 = EventType.objects.create(name="TypeA", color="#ff0000")
        self.et2 = EventType.objects.create(name="TypeB", color="#00ff00")
        self.e1 = Event.objects.create(date="2024-06-01", subject="E1", action=self.et1)
        self.e2 = Event.objects.create(date="2025-03-15", subject="E2", action=self.et2)
        self.e3 = Event.objects.create(date="2024-11-20", subject="E3", action=self.et1)

    def test_list_returns_all_events(self):
        resp = self.jget(_api("events/"))
        self.assertEqual(resp.json()["count"], 3)

    def test_filter_by_type(self):
        resp = self.jget(_api(f"events/?type={self.et1.pk}"))
        subjects = [e["subject"] for e in resp.json()["results"]]
        self.assertIn("E1", subjects)
        self.assertNotIn("E2", subjects)

    def test_filter_by_year(self):
        resp = self.jget(_api("events/?year=2024"))
        subjects = [e["subject"] for e in resp.json()["results"]]
        self.assertIn("E1", subjects)
        self.assertIn("E3", subjects)
        self.assertNotIn("E2", subjects)

    def test_create_event(self):
        resp = self.jpost(_api("events/"), {"date": "2026-01-01", "subject": "New", "action_id": self.et1.pk})
        self.assertEqual(resp.status_code, 201)

    def test_response_includes_action_name_and_color(self):
        resp = self.jget(_api(f"events/{self.e1.pk}/"))
        data = resp.json()
        self.assertEqual(data["action_name"], "TypeA")
        self.assertEqual(data["action_color"], "#ff0000")


# ---------------------------------------------------------------------------
# backoffice/api — UserViewSet
# ---------------------------------------------------------------------------


class UserViewSetTests(_ApiTestCase):
    def test_list_returns_users(self):
        User.objects.create_user("alice@example.com", email="alice@example.com", password="x")
        resp = self.jget(_api("users/"))
        usernames = [u["username"] for u in resp.json()["results"]]
        self.assertIn("alice@example.com", usernames)

    def test_create_sets_username_from_email(self):
        resp = self.jpost(_api("users/"), {"email": "bob@example.com", "password": "harbour-lantern-42"})
        self.assertEqual(resp.status_code, 201)
        user = User.objects.get(email="bob@example.com")
        self.assertEqual(user.username, "bob@example.com")

    def test_create_hashes_password(self):
        self.jpost(_api("users/"), {"email": "carol@example.com", "password": "harbour-lantern-42"})
        user = User.objects.get(email="carol@example.com")
        self.assertNotEqual(user.password, "harbour-lantern-42")
        self.assertTrue(user.check_password("harbour-lantern-42"))

    def test_create_requires_password(self):
        resp = self.jpost(_api("users/"), {"email": "nopass@example.com"})
        self.assertEqual(resp.status_code, 400)

    def test_update_syncs_username_from_email(self):
        user = User.objects.create_user("old@example.com", email="old@example.com", password="x")
        resp = self.jpatch(_api(f"users/{user.pk}/"), {"email": "new@example.com"})
        self.assertEqual(resp.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.username, "new@example.com")
        self.assertEqual(user.email, "new@example.com")

    def test_update_password_rehashes(self):
        user = User.objects.create_user("u@example.com", email="u@example.com", password="old")
        self.jpatch(_api(f"users/{user.pk}/"), {"email": "u@example.com", "password": "harbour-lantern-42"})
        user.refresh_from_db()
        self.assertTrue(user.check_password("harbour-lantern-42"))
        self.assertFalse(user.check_password("old"))

    def test_delete_user(self):
        user = User.objects.create_user("del@example.com", email="del@example.com", password="x")
        resp = self.jdelete(_api(f"users/{user.pk}/"))
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(User.objects.filter(pk=user.pk).exists())

    def test_a_weak_password_is_refused_on_create(self):
        # set_password alone takes anything: the rules of AUTH_PASSWORD_VALIDATORS are applied first.
        for weak in ("1", "password", "12345678", "weak@example.com"):
            resp = self.jpost(_api("users/"), {"email": "weak@example.com", "password": weak, "is_staff": True})
            self.assertEqual(resp.status_code, 400, weak)
            self.assertIn("password", resp.json())
        self.assertFalse(User.objects.filter(email="weak@example.com").exists())

    def test_a_weak_password_is_refused_on_update(self):
        user = User.objects.create_user("u2@example.com", email="u2@example.com", password="harbour-lantern-42")
        resp = self.jpatch(_api(f"users/{user.pk}/"), {"password": "1"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("too short", " ".join(resp.json()["password"]))
        user.refresh_from_db()
        self.assertTrue(user.check_password("harbour-lantern-42"))

    def test_is_staff_flag_respected(self):
        resp = self.jpost(
            _api("users/"), {"email": "staff@example.com", "password": "harbour-lantern-42", "is_staff": True}
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(User.objects.get(email="staff@example.com").is_staff)


# ---------------------------------------------------------------------------
# backoffice/api/maintenance — tmp/ scan and clear (logic tested in runner.tests.TmpDirTests)
# ---------------------------------------------------------------------------


class MaintenanceTmpApiTests(_ApiTestCase):
    @override_settings(WEB_ACCESS="ALL")
    def test_info_returns_the_scan(self):
        scan = {"path": "tmp", "exists": True, "total_bytes": 5, "groups": [], "blockers": [], "clearable": True}
        with mock.patch("runner.tmp_dir.scan", return_value=scan):
            resp = self.jget(_api("maintenance/tmp/"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), scan)

    @override_settings(WEB_ACCESS="ALL")
    def test_clear_returns_409_while_in_use(self):
        from runner.tmp_dir import TmpInUseError

        blockers = ["Crawl Channels is running in the Operations panel."]
        with mock.patch("runner.tmp_dir.clear", side_effect=TmpInUseError(blockers)):
            resp = self.jpost(_api("maintenance/tmp/clear/"), {})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["blockers"], blockers)

    @override_settings(WEB_ACCESS="ALL")
    def test_clear_reports_what_it_freed(self):
        from runner.tmp_dir import ClearReport

        report = ClearReport(removed_entries=3, freed_bytes=1024, cache_cleared=True)
        with mock.patch("runner.tmp_dir.clear", return_value=report):
            body = self.jpost(_api("maintenance/tmp/clear/"), {}).json()
        self.assertEqual((body["removed_entries"], body["freed_bytes"], body["cache_cleared"]), (3, 1024, True))
        self.assertEqual((body["skipped"], body["errors"]), ([], []))


class MaintenanceOptimizeApiTests(_ApiTestCase):
    """Endpoint powering the "Optimize database" panel."""

    def _first_step(self) -> str:
        from django.db import connection

        from backoffice.api.maintenance import _STRATEGIES

        return _STRATEGIES[connection.vendor][0]["name"]

    @override_settings(WEB_ACCESS="ALL")
    def test_a_step_that_completes_is_ok(self):
        with mock.patch("backoffice.api.maintenance._run", return_value=None):
            body = self.jpost(_api("maintenance/optimize/"), {"strategies": [self._first_step()]}).json()
        self.assertEqual(body["steps"][0]["status"], "ok")

    @override_settings(WEB_ACCESS="ALL")
    def test_a_step_that_cannot_complete_reports_why(self):
        reason = "WAL checkpoint could not complete: the database is busy."
        with mock.patch("backoffice.api.maintenance._run", return_value=reason):
            body = self.jpost(_api("maintenance/optimize/"), {"strategies": [self._first_step()]}).json()
        self.assertEqual((body["steps"][0]["status"], body["steps"][0]["error"]), ("error", reason))

    @override_settings(WEB_ACCESS="ALL")
    def test_a_database_error_is_reported_by_its_kind_not_its_text(self):
        from django.db import OperationalError

        failure = OperationalError("near VACUUM: /srv/private/db.sqlite3 is locked")
        with mock.patch("backoffice.api.maintenance._run", side_effect=failure):
            body = self.jpost(_api("maintenance/optimize/"), {"strategies": [self._first_step()]}).json()
        step = body["steps"][0]
        self.assertEqual(step["status"], "error")
        self.assertEqual(step["error"], "OperationalError; the details are in the server log.")


# ---------------------------------------------------------------------------
# backoffice/api/maintenance — purge_preview and purge_run
# ---------------------------------------------------------------------------


class MaintenancePurgeApiTests(_ApiTestCase):
    """Endpoints powering the "Purge out-of-target messages" panel."""

    def setUp(self):
        in_target = make_label("In", is_in_target=True)
        out = make_label("Out", is_in_target=False)
        self.kept = make_channel(telegram_id=1, title="kept", label=in_target)
        self.purgeable = make_channel(telegram_id=2, title="purge", label=out)
        Message.objects.create(telegram_id=10, channel=self.kept)
        Message.objects.create(telegram_id=20, channel=self.purgeable)
        Message.objects.create(telegram_id=21, channel=self.purgeable)

    @override_settings(WEB_ACCESS="ALL")
    def test_preview_returns_counts(self):
        resp = self.jget(_api("maintenance/purge-preview/"))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["supported"])
        self.assertEqual(body["marked_in_target_channels"], 1)
        self.assertEqual(body["messages"], 2)  # the two purgeable messages
        self.assertEqual(body["media_files"], 0)
        # Database untouched by preview.
        self.assertEqual(Message.objects.count(), 3)

    @override_settings(WEB_ACCESS="ALL")
    def test_preview_reports_unsupported_when_no_in_target(self):
        # Flip every label out of target → no channel has an in-target attribution period.
        from webapp.models import Label

        Label.objects.filter(is_in_target=True).update(is_in_target=False)
        resp = self.jget(_api("maintenance/purge-preview/"))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["supported"])
        self.assertEqual(body["messages"], 0)
        self.assertIn("No channels are marked in-target", body["detail"])

    @override_settings(WEB_ACCESS="ALL")
    def test_run_deletes_and_returns_counts(self):
        resp = self.jpost(_api("maintenance/purge/"), {})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["deleted_messages"], 2)
        self.assertEqual(body["candidate_media_files"], 0)
        self.assertEqual(body["skipped_files"], 0)
        self.assertEqual(body["recent_file_grace_seconds"], 3600)
        self.assertEqual(Message.objects.count(), 1)  # only the in-target message remains

    def _purgeable_picture(self, media_root):
        """Attach an on-disk picture (written just now) to one of the purgeable messages."""
        from django.core.files.base import ContentFile

        from webapp.models import MessagePicture

        with override_settings(MEDIA_ROOT=media_root):
            pic = MessagePicture.objects.create(message=Message.objects.get(telegram_id=20), telegram_id=999)
            pic.picture.save("purgeable.jpg", ContentFile(b"abc"), save=True)
            return pic.picture.path

    @override_settings(WEB_ACCESS="ALL")
    def test_run_removes_a_settled_media_file(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as media_root:
            path = self._purgeable_picture(media_root)
            settled = mock.patch(
                "webapp.management.commands.purge_out_of_target_messages.recently_modified", return_value=False
            )
            with override_settings(MEDIA_ROOT=media_root), settled:
                body = self.jpost(_api("maintenance/purge/"), {}).json()
            self.assertEqual(body["candidate_media_files"], 1)
            self.assertEqual(body["removed_files"], 1)
            self.assertEqual(body["skipped_files"], 0)
            self.assertFalse(os.path.exists(path))

    @override_settings(WEB_ACCESS="ALL")
    def test_run_reports_a_recently_written_media_file_as_skipped(self):
        """A file written within the grace period may be mid-download: its message goes, the file
        stays, and the run reports it as skipped — not removed, not failed."""
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as media_root:
            path = self._purgeable_picture(media_root)
            with override_settings(MEDIA_ROOT=media_root):
                body = self.jpost(_api("maintenance/purge/"), {}).json()
            self.assertEqual(body["deleted_messages"], 2)
            self.assertEqual(body["candidate_media_files"], 1)
            self.assertEqual(body["removed_files"], 0)
            self.assertEqual(body["failed_files"], 0)
            self.assertEqual(body["skipped_files"], 1)
            self.assertTrue(os.path.exists(path))

    @override_settings(WEB_ACCESS="ALL")
    def test_run_refuses_when_no_in_target(self):
        from webapp.models import Label

        Label.objects.filter(is_in_target=True).update(is_in_target=False)
        Channel.objects.update(to_inspect=False)
        resp = self.jpost(_api("maintenance/purge/"), {})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("No channels are marked in-target", resp.json()["detail"])
        self.assertEqual(Message.objects.count(), 3)  # nothing deleted


class MaintenanceOrphanMediaApiTests(_ApiTestCase):
    """Endpoints powering the "Purge orphan media files" panel."""

    @staticmethod
    def _settled_files():
        """Treat every file as older than the cleanup's recent-file grace period."""
        return mock.patch("webapp.management.commands.purge_orphan_media.recently_modified", return_value=False)

    @override_settings(WEB_ACCESS="ALL")
    def test_preview_reports_unsupported_when_scan_roots_missing(self):
        import tempfile

        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                resp = self.jget(_api("maintenance/orphan-media-preview/"))
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertFalse(body["supported"])
                self.assertEqual(body["files"], 0)
                self.assertIn("nothing to scan", body["detail"])

    @override_settings(WEB_ACCESS="ALL")
    def test_preview_reports_orphan_counts(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as media_root:
            (Path(media_root) / "channels" / "x").mkdir(parents=True)
            orphan = Path(media_root) / "channels" / "x" / "orphan.jpg"
            orphan.write_bytes(b"abc")
            # Written just now: lift the recent-file grace period that would otherwise skip it.
            with override_settings(MEDIA_ROOT=media_root), self._settled_files():
                resp = self.jget(_api("maintenance/orphan-media-preview/"))
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertTrue(body["supported"])
                self.assertEqual(body["files"], 1)
                self.assertEqual(body["bytes"], 3)
                self.assertEqual(body["skipped_recent"], 0)
                self.assertEqual(body["recent_file_grace_seconds"], 3600)

    @override_settings(WEB_ACCESS="ALL")
    def test_fresh_orphan_is_skipped_and_reported(self):
        """A file written within the grace period may still be gaining its row (mid-download):
        preview and run both leave it out of the candidates and report it as skipped."""
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as media_root:
            (Path(media_root) / "channels" / "x").mkdir(parents=True)
            fresh = Path(media_root) / "channels" / "x" / "fresh.jpg"
            fresh.write_bytes(b"abc")
            with override_settings(MEDIA_ROOT=media_root):
                preview = self.jget(_api("maintenance/orphan-media-preview/")).json()
                run = self.jpost(_api("maintenance/orphan-media/"), {}).json()
            self.assertEqual(preview["files"], 0)
            self.assertEqual(preview["bytes"], 0)
            self.assertEqual(preview["skipped_recent"], 1)
            self.assertEqual(run["candidate_files"], 0)
            self.assertEqual(run["removed_files"], 0)
            self.assertEqual(run["failed_files"], 0)
            self.assertEqual(run["skipped_recent"], 1)
            self.assertEqual(run["skipped_referenced"], 0)
            self.assertTrue(fresh.exists())

    @override_settings(WEB_ACCESS="ALL")
    def test_run_reports_file_referenced_since_the_scan(self):
        """A row saved after the referenced-paths snapshot keeps its file, reported as skipped_referenced."""
        import tempfile
        from pathlib import Path

        from webapp.management.commands import purge_orphan_media as orphan_mod
        from webapp.models import MessagePicture

        channel = make_channel(telegram_id=1, title="c")
        real_snapshot = orphan_mod.collect_referenced_paths

        def snapshot_then_crawler_saves():
            referenced = real_snapshot()
            msg = Message.objects.create(telegram_id=1, channel=channel)
            MessagePicture.objects.create(message=msg, telegram_id=555, picture="photos/555.jpg")
            return referenced

        with tempfile.TemporaryDirectory() as media_root:
            (Path(media_root) / "photos").mkdir()
            late = Path(media_root) / "photos" / "555.jpg"
            late.write_bytes(b"downloaded during the scan")
            snapshot = mock.patch.object(
                orphan_mod, "collect_referenced_paths", side_effect=snapshot_then_crawler_saves
            )
            with override_settings(MEDIA_ROOT=media_root), self._settled_files(), snapshot:
                body = self.jpost(_api("maintenance/orphan-media/"), {}).json()
            self.assertEqual(body["candidate_files"], 1)
            self.assertEqual(body["removed_files"], 0)
            self.assertEqual(body["skipped_referenced"], 1)
            self.assertEqual(body["skipped_recent"], 0)
            self.assertTrue(late.exists())

    @override_settings(WEB_ACCESS="ALL")
    def test_run_deletes_orphans(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as media_root:
            (Path(media_root) / "channels" / "x").mkdir(parents=True)
            orphan = Path(media_root) / "channels" / "x" / "orphan.jpg"
            orphan.write_bytes(b"abc")
            with override_settings(MEDIA_ROOT=media_root), self._settled_files():
                resp = self.jpost(_api("maintenance/orphan-media/"), {})
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertEqual(body["removed_files"], 1)
                self.assertEqual(body["removed_bytes"], 3)
                self.assertEqual(body["skipped_recent"], 0)
                self.assertEqual(body["skipped_referenced"], 0)
            self.assertFalse(orphan.exists())


class MaintenanceCheckUpdatesApiTests(_ApiTestCase):
    """Endpoint powering the "Software updates" panel's explicit Check-for-updates button."""

    @override_settings(WEB_ACCESS="ALL", APP_VERSION="0.24", REPOSITORY_URL="https://github.com/giovabal/pulpit")
    def test_reports_update_available(self):
        with mock.patch("webapp.version_check._fetch_latest_version", return_value="0.25"):
            resp = self.jpost(_api("maintenance/check-updates/"), {})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["current"], "0.24")
        self.assertEqual(body["latest"], "0.25")
        self.assertTrue(body["update_available"])
        self.assertEqual(body["repository_url"], "https://github.com/giovabal/pulpit")

    @override_settings(WEB_ACCESS="ALL", APP_VERSION="0.24", REPOSITORY_URL="https://github.com/giovabal/pulpit")
    def test_reports_up_to_date(self):
        with mock.patch("webapp.version_check._fetch_latest_version", return_value="0.24"):
            resp = self.jpost(_api("maintenance/check-updates/"), {})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["update_available"])

    @override_settings(WEB_ACCESS="ALL", APP_VERSION="0.24")
    def test_fails_open_when_fetch_fails(self):
        with mock.patch("webapp.version_check._fetch_latest_version", return_value=None):
            resp = self.jpost(_api("maintenance/check-updates/"), {})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsNone(body["latest"])
        self.assertFalse(body["update_available"])


# ---------------------------------------------------------------------------
# backoffice/api — MessageTagViewSet / MessageTaggingViewSet
# ---------------------------------------------------------------------------


@override_settings(WEB_ACCESS="ALL")
class MessageTagApiTests(_ApiTestCase):
    TAGS = "/manage/api/message-tags/"
    TAGGINGS = "/manage/api/message-taggings/"

    def setUp(self):
        self.channel = make_channel(telegram_id=1, title="c")
        self.m1 = Message.objects.create(telegram_id=1, channel=self.channel)
        self.m2 = Message.objects.create(telegram_id=2, channel=self.channel)

    def _tag(self, message, **body):
        return self.jpost(self.TAGGINGS, {"message": message.pk, **body})

    def test_tagging_by_a_new_name_creates_the_tag_with_a_palette_colour(self):
        from webapp.models import MessageTag
        from webapp.models.tag_models import TAG_PALETTE

        staff = User.objects.create_user("s@x.co", password="x", is_staff=True)
        self.client.force_login(staff)
        resp = self._tag(self.m1, tag_name="  Key   event ", note="why")
        self.assertEqual(resp.status_code, 201, resp.content)
        data = resp.json()
        self.assertEqual(data["tag"]["name"], "Key event")
        self.assertEqual(data["tag"]["color"], TAG_PALETTE[0])
        self.assertEqual(data["note"], "why")
        self.assertEqual(data["tagged_by"], "s@x.co")
        self.assertEqual(MessageTag.objects.count(), 1)

    def test_existing_name_is_reused_case_insensitively(self):
        from webapp.models import MessageTag

        self._tag(self.m1, tag_name="Война")
        resp = self._tag(self.m2, tag_name="ВОЙНА")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(MessageTag.objects.count(), 1)
        self.assertEqual(resp.json()["tagged_by"], "")  # anonymous under WEB_ACCESS=ALL

    def test_tagging_by_id(self):
        from webapp.models import MessageTag

        tag = MessageTag.objects.create(name="x")
        resp = self._tag(self.m1, tag_id=tag.pk)
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["tag"]["id"], tag.pk)

    def test_same_tag_twice_on_a_message_is_rejected(self):
        self._tag(self.m1, tag_name="dup")
        resp = self._tag(self.m1, tag_name="DUP")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already carries", resp.json()["tag"][0])

    def test_blank_name_is_rejected(self):
        resp = self._tag(self.m1, tag_name="   ")
        self.assertEqual(resp.status_code, 400)

    def test_update_changes_only_the_note(self):
        created = self._tag(self.m1, tag_name="a").json()
        resp = self.jpatch(f"{self.TAGGINGS}{created['id']}/", {"note": "later", "message": self.m2.pk})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["note"], "later")
        self.assertEqual(resp.json()["message"], self.m1.pk)

    def test_list_filters_by_message_and_delete_removes(self):
        created = self._tag(self.m1, tag_name="a").json()
        self._tag(self.m2, tag_name="b")
        rows = self.jget(f"{self.TAGGINGS}?message={self.m1.pk}").json()["results"]
        self.assertEqual([r["tag"]["name"] for r in rows], ["a"])
        self.assertEqual(self.jget(f"{self.TAGGINGS}?message=abc").status_code, 400)
        self.assertEqual(self.jdelete(f"{self.TAGGINGS}{created['id']}/").status_code, 204)
        self.assertEqual(self.jget(f"{self.TAGGINGS}?message={self.m1.pk}").json()["results"], [])

    def test_tag_list_counts_messages_and_rename_clash_is_rejected(self):
        self._tag(self.m1, tag_name="a")
        self._tag(self.m2, tag_name="a")
        b = self._tag(self.m2, tag_name="b").json()["tag"]
        rows = {r["name"]: r["message_count"] for r in self.jget(self.TAGS).json()["results"]}
        self.assertEqual(rows, {"a": 2, "b": 1})
        resp = self.jpatch(f"{self.TAGS}{b['id']}/", {"name": "A"})
        self.assertEqual(resp.status_code, 400)
        resp = self.jpatch(f"{self.TAGS}{b['id']}/", {"name": "B", "color": "#123456"})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["color"], "#123456")

    def test_next_color_skips_used_colours(self):
        from webapp.models.tag_models import TAG_PALETTE

        self._tag(self.m1, tag_name="a")
        self.assertEqual(self.jget(f"{self.TAGS}next-color/").json(), {"color": TAG_PALETTE[1]})

    def test_merge_moves_messages_and_deletes_the_source(self):
        from webapp.models import MessageTag

        a = self._tag(self.m1, tag_name="a").json()["tag"]
        b = self._tag(self.m2, tag_name="b").json()["tag"]
        resp = self.jpost(f"{self.TAGS}{a['id']}/merge/", {"into": b["id"]})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["moved"], 1)
        self.assertEqual(resp.json()["tag"]["message_count"], 2)
        self.assertFalse(MessageTag.objects.filter(pk=a["id"]).exists())

    def test_merge_rejects_self_and_bad_targets(self):
        a = self._tag(self.m1, tag_name="a").json()["tag"]
        for into in (a["id"], 99999, "x", True, None):
            resp = self.jpost(f"{self.TAGS}{a['id']}/merge/", {"into": into})
            self.assertEqual(resp.status_code, 400, into)

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_mode_non_staff_cannot_tag(self):
        self.client.force_login(User.objects.create_user("r@x.co", password="x"))
        self.assertEqual(self._tag(self.m1, tag_name="a").status_code, 403)


@override_settings(WEB_ACCESS="ALL")
class MessageTagSharesApiTests(_ApiTestCase):
    """Tagging through the API reaches the original and every share of the post."""

    TAGGINGS = "/manage/api/message-taggings/"

    def setUp(self):
        self.origin = make_channel(telegram_id=100, title="origin")
        sharer = make_channel(telegram_id=200, title="sharer")
        self.original = Message.objects.create(telegram_id=5, channel=self.origin)
        self.share = Message.objects.create(
            telegram_id=1, channel=sharer, forwarded_from=self.origin, fwd_from_channel_post=5
        )
        self.other = Message.objects.create(telegram_id=2, channel=sharer)

    def test_tagging_a_share_reports_the_whole_post(self):
        resp = self.jpost(self.TAGGINGS, {"message": self.share.pk, "tag_name": "watch"})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["member_count"], 2)
        self.assertEqual(resp.json()["message"], self.share.pk)

    def test_the_same_post_cannot_take_a_tag_twice(self):
        self.jpost(self.TAGGINGS, {"message": self.original.pk, "tag_name": "watch"})
        resp = self.jpost(self.TAGGINGS, {"message": self.share.pk, "tag_name": "WATCH"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already carries", resp.json()["tag"][0])

    def test_listing_a_share_shows_tags_put_on_its_original_even_before_a_sync(self):
        self.jpost(self.TAGGINGS, {"message": self.original.pk, "tag_name": "watch"})
        late = Message.objects.create(
            telegram_id=3, channel=self.other.channel, forwarded_from=self.origin, fwd_from_channel_post=5
        )
        for message in (self.share, late):
            rows = self.jget(f"{self.TAGGINGS}?message={message.pk}").json()["results"]
            self.assertEqual([r["tag"]["name"] for r in rows], ["watch"])
        self.assertEqual(self.jget(f"{self.TAGGINGS}?message={self.other.pk}").json()["results"], [])
        self.assertEqual(self.jget(f"{self.TAGGINGS}?message=999999").json()["results"], [])

    def test_for_messages_returns_each_messages_chips(self):
        self.jpost(self.TAGGINGS, {"message": self.share.pk, "tag_name": "watch", "note": "n"})
        ids = f"{self.original.pk},{self.share.pk},{self.other.pk}"
        data = self.jget(f"{self.TAGGINGS}for-messages/?ids={ids}").json()
        self.assertEqual([t["tag"]["name"] for t in data[str(self.original.pk)]], ["watch"])
        self.assertEqual(data[str(self.share.pk)][0]["note"], "n")
        self.assertEqual(data[str(self.share.pk)][0]["member_count"], 2)
        self.assertEqual(data[str(self.other.pk)], [])
        self.assertEqual(self.jget(f"{self.TAGGINGS}for-messages/?ids=1,x").status_code, 400)

    def test_deleting_from_a_share_untags_the_original(self):
        created = self.jpost(self.TAGGINGS, {"message": self.share.pk, "tag_name": "watch"}).json()
        self.assertEqual(self.jdelete(f"{self.TAGGINGS}{created['id']}/").status_code, 204)
        self.assertEqual(self.jget(f"{self.TAGGINGS}?message={self.original.pk}").json()["results"], [])


@override_settings(WEB_ACCESS="ALL")
class MessageTagTreeApiTests(_ApiTestCase):
    """Nested tags through the API: paths on the fly, refining, moves, merges, deletes."""

    TAGS = "/manage/api/message-tags/"
    TAGGINGS = "/manage/api/message-taggings/"

    def setUp(self):
        from webapp.models import MessageTag

        self.channel = make_channel(telegram_id=1, title="c")
        self.m1 = Message.objects.create(telegram_id=1, channel=self.channel)
        self.m2 = Message.objects.create(telegram_id=2, channel=self.channel)
        self.gestures = MessageTag.objects.create(name="Hand gestures", color="#123456")
        self.salute = MessageTag.objects.create(name="Nazi salute", parent=self.gestures, color="#123456")

    def _tag(self, message, **body):
        return self.jpost(self.TAGGINGS, {"message": message.pk, **body})

    def test_tagging_by_path_creates_the_sub_tag_with_its_parents_colour(self):
        resp = self._tag(self.m1, tag_name="hand gestures / Kühnen salute")
        self.assertEqual(resp.status_code, 201, resp.content)
        tag = resp.json()["tag"]
        self.assertEqual(
            (tag["path"], tag["parent"], tag["color"]), ("Hand gestures › Kühnen salute", self.gestures.pk, "#123456")
        )
        resp = self._tag(self.m2, tag_name="Symbols/Runes")
        self.assertEqual(resp.json()["tag"]["path"], "Symbols › Runes")

    def test_a_bare_name_reuses_a_nested_tag(self):
        resp = self._tag(self.m1, tag_name="nazi salute")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["tag"]["id"], self.salute.pk)

    def test_an_ambiguous_name_or_a_slash_in_a_name_is_refused(self):
        from webapp.models import MessageTag

        MessageTag.objects.create(name="Other", parent=self.gestures)
        flags = MessageTag.objects.create(name="Flags")
        MessageTag.objects.create(name="Other", parent=flags)
        resp = self._tag(self.m1, tag_name="other")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("full path", resp.json()["tag_name"][0])
        self.assertEqual(self.jpost(self.TAGS, {"name": "a/b"}).status_code, 400)

    def test_refining_keeps_the_tagging_and_names_what_it_replaced(self):
        first = self._tag(self.m1, tag_id=self.gestures.pk).json()
        resp = self._tag(self.m1, tag_id=self.salute.pk)
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["id"], first["id"])
        self.assertEqual(resp.json()["replaced"], ["Hand gestures"])
        rows = self.jget(f"{self.TAGGINGS}?message={self.m1.pk}").json()["results"]
        self.assertEqual([r["tag"]["path"] for r in rows], ["Hand gestures › Nazi salute"])

    def test_an_implied_tag_is_refused(self):
        self._tag(self.m1, tag_id=self.salute.pk)
        resp = self._tag(self.m1, tag_name="Hand gestures")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("implies", resp.json()["tag"][0])

    def test_list_is_depth_first_with_paths_and_branch_counts(self):
        from webapp.models import MessageTag

        MessageTag.objects.create(name="Alpha")
        self._tag(self.m1, tag_id=self.gestures.pk)
        self._tag(self.m2, tag_id=self.salute.pk)
        rows = self.jget(self.TAGS).json()["results"]
        self.assertEqual(
            [(r["path"], r["depth"], r["own_count"], r["message_count"]) for r in rows],
            [("Alpha", 0, 0, 0), ("Hand gestures", 0, 1, 2), ("Hand gestures › Nazi salute", 1, 1, 1)],
        )
        detail = self.jget(f"{self.TAGS}{self.salute.pk}/").json()
        self.assertEqual(
            (detail["path"], detail["depth"], detail["message_count"]), ("Hand gestures › Nazi salute", 1, 1)
        )

    def test_create_move_and_refuse_bad_moves(self):
        resp = self.jpost(self.TAGS, {"name": "OK sign", "parent": self.gestures.pk})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["color"], "#123456")
        ok = resp.json()["id"]
        resp = self.jpatch(f"{self.TAGS}{ok}/", {"parent": None})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual((resp.json()["path"], resp.json()["depth"]), ("OK sign", 0))
        resp = self.jpatch(f"{self.TAGS}{self.gestures.pk}/", {"parent": self.salute.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("parent", resp.json())
        resp = self.jpatch(f"{self.TAGS}{self.salute.pk}/", {"parent": None, "name": "hand GESTURES"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("top-level", resp.json()["name"][0])

    def test_delete_and_merge_respect_the_tree(self):
        resp = self.jdelete(f"{self.TAGS}{self.gestures.pk}/")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("sub-tags", resp.json()["detail"])
        resp = self.jpost(f"{self.TAGS}{self.gestures.pk}/merge/", {"into": self.salute.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("own sub-tags", resp.json()["into"])
        self.assertEqual(self.jdelete(f"{self.TAGS}{self.salute.pk}/").status_code, 204)
        self.assertEqual(self.jdelete(f"{self.TAGS}{self.gestures.pk}/").status_code, 204)

    def test_for_messages_chips_carry_the_path(self):
        self._tag(self.m1, tag_id=self.salute.pk)
        data = self.jget(f"{self.TAGGINGS}for-messages/?ids={self.m1.pk}").json()
        self.assertEqual(data[str(self.m1.pk)][0]["tag"]["path"], "Hand gestures › Nazi salute")


class MessageTagsPageTests(TestCase):
    @override_settings(WEB_ACCESS="ALL")
    def test_tags_page_renders(self):
        resp = self.client.get(reverse("backoffice:tags"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "backoffice/js/tags.js")


# ---------------------------------------------------------------------------
# backoffice/api — CustomEmojiPackViewSet
# ---------------------------------------------------------------------------


class CustomEmojiPackViewSetTests(_ApiTestCase):
    def setUp(self):
        from webapp.models import CustomEmoji, CustomEmojiPack, Message, MessageCustomEmoji

        self.pack = CustomEmojiPack.objects.create(telegram_id=900, title="Fire pack", short_name="firepack")
        self.quiet = CustomEmojiPack.objects.create(telegram_id=901, title="Quiet pack", is_in_target=True)
        fire = CustomEmoji.objects.create(
            telegram_id=77, alt="🔥", mime_type="image/webp", pack=self.pack, file="stickers/emoji/77.webp"
        )
        channel = make_channel(telegram_id=1, title="A", label=make_label("Org"))
        for tid in (1, 2):
            message = Message.objects.create(channel=channel, telegram_id=tid, message="🔥")
            MessageCustomEmoji.objects.create(message=message, emoji=fire, offset=0, length=2)

    def test_list_counts_uses_and_draws_a_preview(self):
        results = self.jget(_api("emoji-packs/")).json()["results"]
        self.assertEqual([r["title"] for r in results], ["Fire pack", "Quiet pack"])
        fire = results[0]
        self.assertEqual((fire["uses"], fire["channels"], fire["emoji_used"]), (2, 1, 1))
        self.assertFalse(fire["is_in_target"])
        self.assertIn("stickers/emoji/77.webp", fire["preview_html"])
        self.assertEqual(fire["telegram_url"], "https://t.me/addemoji/firepack")

    def test_list_names_the_groups_using_a_pack_as_their_own(self):
        group = make_channel(telegram_id=55, title="Org chat", emoji_pack=self.pack)
        fire = self.jget(_api("emoji-packs/")).json()["results"][0]
        self.assertEqual(
            fire["group_channels"], [{"id": group.pk, "title": "Org chat", "url": group.get_absolute_url()}]
        )

    def test_filters(self):
        def titles(query):
            return [r["title"] for r in self.jget(_api(f"emoji-packs/?{query}")).json()["results"]]

        self.assertEqual(titles("target=in"), ["Quiet pack"])
        self.assertEqual(titles("target=out"), ["Fire pack"])
        self.assertEqual(titles("q=fireP"), ["Fire pack"])

    def test_only_the_classification_is_editable(self):
        resp = self.jpatch(
            _api(f"emoji-packs/{self.pack.pk}/"), {"is_in_target": True, "note": "Org X", "title": "Hacked"}
        )
        self.assertEqual(resp.status_code, 200)
        self.pack.refresh_from_db()
        self.assertEqual((self.pack.is_in_target, self.pack.note, self.pack.title), (True, "Org X", "Fire pack"))
        self.assertEqual(resp.json()["uses"], 2)

    def test_an_update_saves_only_the_fields_it_sends(self):
        from backoffice.api.serializers import CustomEmojiPackSerializer
        from webapp.models import CustomEmojiPack

        stale = CustomEmojiPack.objects.get(pk=self.pack.pk)  # loaded before the toggle's PATCH lands
        self.jpatch(_api(f"emoji-packs/{self.pack.pk}/"), {"is_in_target": True})
        serializer = CustomEmojiPackSerializer(stale, data={"note": "Org X"}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()

        self.pack.refresh_from_db()
        self.assertEqual((self.pack.is_in_target, self.pack.note), (True, "Org X"))

    def test_packs_cannot_be_created_or_deleted(self):
        self.assertEqual(self.jpost(_api("emoji-packs/"), {"telegram_id": 5}).status_code, 405)
        self.assertEqual(self.jdelete(_api(f"emoji-packs/{self.pack.pk}/")).status_code, 405)


class DomainViewSetTests(_ApiTestCase):
    """Manage → Domains: categories (CRUD), sites (PATCH of category and note), the index rebuild."""

    def setUp(self):
        from webapp.models import Domain, DomainCategory, Message

        self.Domain, self.DomainCategory = Domain, DomainCategory
        channel = make_channel(telegram_id=1, title="A", label=make_label("Org"))
        Message.objects.create(channel=channel, telegram_id=1, message="https://www.newsite.org/a https://gab.com/b")

    def test_starter_categories_are_listed_with_their_sites(self):
        rows = {r["name"]: r for r in self.jget(_api("domain-categories/")).json()}
        self.assertEqual(rows["Alternative platform"]["role"], "alternative")
        self.assertGreater(rows["Shortener"]["domain_count"], 5)

    def test_reindex_then_file_an_uncategorised_site(self):
        counts = self.jpost(_api("domains/reindex/"), {}).json()
        self.assertEqual((counts["messages"], counts["new"]), (1, 1))
        uncategorised = self.jget(_api("domains/?category=none&seen=1")).json()["results"]
        self.assertEqual([r["name"] for r in uncategorised], ["newsite.org"])
        site = uncategorised[0]
        shop = self.DomainCategory.objects.get(name="Shop / merch")
        self.assertEqual(self.jpatch(_api(f"domains/{site['id']}/"), {"category": shop.pk}).status_code, 200)
        self.assertEqual(self.jpatch(_api(f"domains/{site['id']}/"), {"note": "the club's shop"}).status_code, 200)
        row = self.Domain.objects.get(name="newsite.org")
        self.assertEqual((row.category_id, row.note, row.posts), (shop.pk, "the club's shop", 1))

    def test_counts_are_read_only_and_sites_are_not_created_by_hand(self):
        site = self.Domain.objects.get(name="gab.com")
        self.jpatch(_api(f"domains/{site.pk}/"), {"posts": 99, "name": "other.com"})
        site.refresh_from_db()
        self.assertEqual((site.posts, site.name), (0, "gab.com"))
        self.assertEqual(self.jpost(_api("domains/"), {"name": "x.org"}).status_code, 403)

    def test_deleting_a_category_uncategorises_its_sites(self):
        category = self.jpost(_api("domain-categories/"), {"name": "Party sites", "color": "#123456"}).json()
        site = self.Domain.objects.get(name="gab.com")
        self.jpatch(_api(f"domains/{site.pk}/"), {"category": category["id"]})
        self.assertEqual(self.jdelete(_api(f"domain-categories/{category['id']}/")).status_code, 204)
        site.refresh_from_db()
        self.assertIsNone(site.category)


# ---------------------------------------------------------------------------
# backoffice/api/calibration — catalogue, launch, log, kept runs (checks tested in network.tests_calibration)
# ---------------------------------------------------------------------------


class CalibrationApiTests(_ApiTestCase):
    IDLE = {"status": "idle", "start_time": None, "end_time": None, "args": [], "exit_code": None, "pid": None}
    RUNNING = {**IDLE, "status": "running", "start_time": "2026-12-01T10:00:00+00:00", "pid": 4321}

    def setUp(self):
        from django.utils import timezone

        from network import calibration
        from webapp.models import Calibration, CalibrationRun

        self.CalibrationRun = CalibrationRun
        self.Calibration = Calibration
        self.defaults = dict(calibration.DEFAULTS)
        self.payload = {
            "version": 1,
            "graph": {"nodes": 40, "ties": 220, "mutual_share": 0.3, "dead_leaves": 0},
            "seconds": 12.5,
            "checks": {
                "fits": {
                    "rows": [
                        {
                            "label": "Leiden",
                            "verdict": "holds",
                            "rows": [
                                {"fits": 100, "multiple": 1.0, "ari": 0.97, "ari_settled": 1.0, "found_best": 0.5}
                            ],
                        }
                    ]
                }
            },
            "parameters": [
                {"key": "leiden_runs", "name": "Leiden: seeded fits", "value": 100, "verdict": "holds", "detail": "ok"},
                {
                    "key": "swaps",
                    "name": "Swap attempts per tie",
                    "value": 10,
                    "verdict": "raise",
                    "suggested": 20,
                    "detail": "low",
                },
            ],
            "tests": [],
            "skipped": {},
        }
        self.run_row = CalibrationRun.objects.create(
            started=timezone.now(),
            finished=timezone.now(),
            status=CalibrationRun.DONE,
            effort="quick",
            checks=["fits"],
            options={"like_export": None},
            payload=self.payload,
        )

    def _status(self, state):
        return mock.patch("runner.tasks.get_status", return_value=state)

    @override_settings(WEB_ACCESS="ALL")
    def test_info_lists_the_parameters_and_the_latest_result(self):
        from network import calibration

        with self._status(self.IDLE):
            body = self.jget(_api("calibration/")).json()
        self.assertEqual([p["key"] for p in body["parameters"]], [p.key for p in calibration.PARAMETERS])
        self.assertTrue(all(p["function"] and p["depends"] and p["value"] for p in body["parameters"]))
        self.assertEqual([c["key"] for c in body["checks"]], list(calibration.ALL_CHECKS))
        self.assertEqual([e["key"] for e in body["efforts"]], ["quick", "standard", "thorough"])
        self.assertGreaterEqual(body["max_jobs"], body["default_jobs"])
        self.assertEqual(body["task"]["status"], "idle")
        latest = body["latest"]
        self.assertEqual(
            (latest["id"], latest["status"], latest["network"][:11]), (self.run_row.pk, "done", "40 channels")
        )
        self.assertEqual(latest["summary"], {"holds": 1, "off": 1, "unclear": 0})
        self.assertEqual([t["key"] for t in latest["tables"]], ["fits"])
        self.assertEqual(latest["tables"][0]["verdicts"], ["holds"])
        self.assertEqual([r["id"] for r in body["runs"]], [self.run_row.pk])
        self.assertNotIn("tables", body["runs"][0])

    @override_settings(WEB_ACCESS="ALL")
    def test_info_lists_the_exports_whose_options_can_be_taken(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)), self._status(self.IDLE):
            for name, created in (("older", "2026-01-01"), ("newer", "2026-02-01"), ("staging.tmp", "2026-03-01")):
                export = Path(folder) / "exports" / name
                export.mkdir(parents=True)
                summary = {"created_at": created, "nodes": 5, "edges": 9}
                summary["options"] = {
                    "edge_weight_strategy": "TOTAL",
                    "measures": "PAGERANK",
                    "draw_dead_leaves": False,
                }
                (export / "summary.json").write_text(json.dumps(summary))
            exports = self.jget(_api("calibration/")).json()["exports"]
        self.assertEqual([e["name"] for e in exports], ["newer", "older"])
        self.assertEqual(exports[0]["options"], {"edge_weight_strategy": "TOTAL"})  # the graph-shaping ones, set

    @override_settings(WEB_ACCESS="ALL")
    def test_run_launches_the_command(self):
        with mock.patch("runner.tasks.launch") as launch, self._status(self.RUNNING):
            resp = self.jpost(
                _api("calibration/run/"),
                {
                    "checks": ["fits", "rewiring"],
                    "effort": "quick",
                    "jobs": 1,
                    "weight_classes": "8, 3",
                    "like_export": "",
                },
            )
        self.assertEqual(resp.status_code, 200)
        launch.assert_called_once_with(
            "calibrate",
            [
                "--checks",
                "rewiring,fits",
                "--effort",
                "quick",
                "--jobs",
                "1",
                "--timeline-step",
                "none",
                "--timeline-window",
                "0",
                "--weight-classes",
                "3,8",
            ],
        )
        self.assertEqual(resp.json()["task"]["status"], "running")

    @override_settings(WEB_ACCESS="ALL")
    def test_run_asks_for_the_block_models_only_when_told(self):
        for body, asked in (({"block_models": True}, True), ({"block_models": False}, False), ({}, False)):
            with self.subTest(body=body), mock.patch("runner.tasks.launch") as launch, self._status(self.RUNNING):
                resp = self.jpost(_api("calibration/run/"), {"checks": ["fits"], "like_export": "", **body})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual("--block-models" in launch.call_args.args[1], asked)

    @override_settings(WEB_ACCESS="ALL")
    def test_run_refuses_what_the_command_does_not_name(self):
        bad = [
            {"checks": []},
            {"checks": ["fits", "--settings=evil"]},
            {"checks": "fits"},
            {"checks": ["fits"], "effort": "--pythonpath"},
            {"checks": ["fits"], "jobs": 0},
            {"checks": ["fits"], "jobs": "many"},
            {"checks": ["fits"], "like_export": "../../etc"},
            {"checks": ["fits"], "like_export": "missing"},
            {"checks": ["fits"], "optimisers": ["leiden", "--settings"]},
            {"checks": ["fits"], "weight_classes": "3,-x"},
            {"checks": ["fits"], "weight_classes": "0"},
        ]
        with mock.patch("runner.tasks.launch") as launch:
            for body in bad:
                with self.subTest(body=body):
                    self.assertEqual(self.jpost(_api("calibration/run/"), body).status_code, 400)
        launch.assert_not_called()

    @override_settings(WEB_ACCESS="ALL")
    def test_run_returns_409_while_one_runs(self):
        with mock.patch("runner.tasks.launch", side_effect=RuntimeError("running")):
            resp = self.jpost(_api("calibration/run/"), {"checks": ["fits"]})
        self.assertEqual(resp.status_code, 409)

    @override_settings(WEB_ACCESS="ALL")
    def test_status_returns_the_new_log_lines(self):
        lines = [{"text": "Create graph", "cls": ""}]
        with self._status(self.RUNNING), mock.patch("runner.tasks.get_log_lines", return_value=(lines, 42)) as read:
            body = self.jget(_api("calibration/status/?offset=7&since=then")).json()
        read.assert_called_once_with("calibrate", 7, since="then")
        self.assertEqual((body["status"], body["lines"], body["next_offset"]), ("running", lines, 42))
        self.assertEqual(self.jget(_api("calibration/status/?offset=x")).status_code, 400)

    @override_settings(WEB_ACCESS="ALL")
    def test_abort_stops_the_task(self):
        with mock.patch("runner.tasks.abort", return_value=True) as abort:
            self.assertEqual(self.jpost(_api("calibration/abort/"), {}).json(), {"sent": True})
        abort.assert_called_once_with("calibrate")

    @override_settings(WEB_ACCESS="ALL")
    def test_a_kept_run_is_shown_and_deleted(self):
        with self._status(self.IDLE):
            body = self.jget(_api(f"calibration/runs/{self.run_row.pk}/")).json()
            self.assertEqual(body["parameters"], self.payload["parameters"])
            self.assertEqual(self.jget(_api("calibration/runs/99999/")).status_code, 404)
            self.assertEqual(self.jdelete(_api(f"calibration/runs/{self.run_row.pk}/")).status_code, 204)
        self.assertFalse(self.CalibrationRun.objects.exists())

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_kept_by_another_version_shows_its_conclusions_only(self):
        self.CalibrationRun.objects.filter(pk=self.run_row.pk).update(payload={**self.payload, "version": 0})
        with self._status(self.IDLE):
            body = self.jget(_api(f"calibration/runs/{self.run_row.pk}/")).json()
        self.assertEqual((body["tables"], body["outdated"]), ([], True))
        self.assertEqual(len(body["parameters"]), 2)

    @override_settings(WEB_ACCESS="ALL")
    def test_the_running_run_is_not_deleted(self):
        self.CalibrationRun.objects.filter(pk=self.run_row.pk).update(status=self.CalibrationRun.RUNNING)
        with self._status(self.RUNNING):
            self.assertEqual(self.jdelete(_api(f"calibration/runs/{self.run_row.pk}/")).status_code, 409)
        self.assertTrue(self.CalibrationRun.objects.exists())

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_left_running_by_a_killed_process_reads_as_interrupted(self):
        from django.utils import timezone

        stale = timezone.now() - datetime.timedelta(hours=2)
        self.CalibrationRun.objects.filter(pk=self.run_row.pk).update(
            status=self.CalibrationRun.RUNNING, _updated=stale
        )
        with self._status(self.IDLE):
            self.assertEqual(self.jget(_api("calibration/")).json()["latest"]["status"], "interrupted")
        with self._status(self.RUNNING):  # the task is alive: it is the one running
            self.assertEqual(self.jget(_api("calibration/")).json()["latest"]["status"], "running")

    @override_settings(WEB_ACCESS="OPEN")
    def test_staff_only_when_access_is_restricted(self):
        # The access middleware sends an anonymous visitor to the login page before any view runs.
        with mock.patch("runner.tasks.launch") as launch:
            self.assertIn(self.jget(_api("calibration/")).status_code, (302, 401, 403))
            self.assertIn(self.jpost(_api("calibration/run/"), {"checks": ["fits"]}).status_code, (302, 401, 403))
            self.assertEqual(self.client.get("/manage/calibration/").status_code, 302)
        launch.assert_not_called()

    # ── Saved calibrations ──────────────────────────────────────────────────

    @override_settings(WEB_ACCESS="ALL")
    def test_info_carries_what_a_calibration_is_saved_from(self):
        self.Calibration.objects.create(name="Spring", description="d", values={"swaps": 20}, run=self.run_row)
        with self._status(self.IDLE):
            body = self.jget(_api("calibration/")).json()
        self.assertEqual(body["defaults"], self.defaults)
        self.assertEqual(body["latest"]["proposed"], {**self.defaults, "swaps": 20})  # the suggested value
        self.assertEqual([p["default"] for p in body["parameters"]], list(self.defaults.values()))
        self.assertTrue(all(p["minimum"] == 1 and p["maximum"] >= 50 for p in body["parameters"]))
        (saved,) = body["saved"]
        self.assertEqual((saved["name"], saved["description"], saved["run"]), ("Spring", "d", self.run_row.pk))
        self.assertEqual(saved["values"], {**self.defaults, "swaps": 20})
        self.assertEqual(saved["summary"], "Swap attempts per tie 20 (Pulpit's: 10)")

    @override_settings(WEB_ACCESS="ALL")
    def test_a_calibration_is_saved_with_a_name_and_a_description(self):
        resp = self.jpost(
            _api("calibration/saved/"),
            {
                "name": "  Spring   corpus ",
                "description": " Checked in May. ",
                "values": {"reciprocal_swaps": "100"},
                "run": self.run_row.pk,
            },
        )
        self.assertEqual(resp.status_code, 201)
        row = self.Calibration.objects.get()
        self.assertEqual((row.name, row.description, row.run_id), ("Spring corpus", "Checked in May.", self.run_row.pk))
        self.assertEqual(row.values, {**self.defaults, "reciprocal_swaps": 100})  # every parameter, as numbers
        self.assertEqual(resp.json()["summary"], "Swap attempts per tie, reciprocity kept 100 (Pulpit's: 50)")
        self.assertEqual([c["name"] for c in self.jget(_api("calibration/saved/")).json()], ["Spring corpus"])

    @override_settings(WEB_ACCESS="ALL")
    def test_a_calibration_that_cannot_be_used_is_refused(self):
        self.Calibration.objects.create(name="Taken", values={})
        for body, message in (
            ({"values": {}}, "needs a name"),
            ({"name": "   "}, "needs a name"),
            ({"name": "-x"}, "cannot begin with a dash"),
            ({"name": "a" * 81}, "too long"),
            ({"name": "Taken"}, "already saved"),
            ({"name": "New", "values": {"swaps": 0}}, "between 1 and 10000"),
            ({"name": "New", "values": {"other": 3}}, "Unknown parameter"),
            ({"name": "New", "values": "10"}, "given per parameter"),
            ({"name": "New", "run": 99999}, "does not exist"),
            ({"name": "New", "description": 3}, "description is a text"),
        ):
            with self.subTest(body=body):
                resp = self.jpost(_api("calibration/saved/"), body)
                self.assertEqual(resp.status_code, 400)
                self.assertIn(message, resp.json()["detail"])
        self.assertEqual(self.Calibration.objects.count(), 1)

    @override_settings(WEB_ACCESS="ALL")
    def test_a_saved_calibration_is_changed_and_deleted(self):
        row = self.Calibration.objects.create(name="Spring", description="d", values={"swaps": 20})
        other = self.Calibration.objects.create(name="Autumn", values={})
        url = _api(f"calibration/saved/{row.pk}/")
        # Only what is sent changes.
        self.assertEqual(self.jpatch(url, {"description": "new"}).status_code, 200)
        row.refresh_from_db()
        self.assertEqual((row.name, row.description, row.values["swaps"]), ("Spring", "new", 20))
        self.assertEqual(self.jpatch(url, {"name": "Spring", "values": {"swaps": 30}}).status_code, 200)  # its own name
        row.refresh_from_db()
        self.assertEqual(row.values, {**self.defaults, "swaps": 30})
        self.assertEqual(self.jpatch(url, {"name": "Autumn"}).status_code, 400)
        self.assertEqual(self.jpatch(url, {"values": {"swaps": -1}}).status_code, 400)
        self.assertEqual(self.jpatch(_api("calibration/saved/99999/"), {"name": "x"}).status_code, 404)
        self.assertEqual(self.jdelete(url).status_code, 204)
        self.assertEqual(list(self.Calibration.objects.values_list("pk", flat=True)), [other.pk])

    @override_settings(WEB_ACCESS="ALL")
    def test_deleting_a_run_keeps_the_calibration_saved_from_it(self):
        row = self.Calibration.objects.create(name="Spring", values={"swaps": 20}, run=self.run_row)
        with self._status(self.IDLE):
            self.assertEqual(self.jdelete(_api(f"calibration/runs/{self.run_row.pk}/")).status_code, 204)
        row.refresh_from_db()
        self.assertIsNone(row.run)

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_checks_a_saved_calibrations_values(self):
        self.Calibration.objects.create(name="Spring corpus", values={"swaps": 20})
        with mock.patch("runner.tasks.launch") as launch, self._status(self.RUNNING):
            resp = self.jpost(_api("calibration/run/"), {"checks": ["rewiring"], "calibration": "Spring corpus"})
            self.assertEqual(resp.status_code, 200)
            launch.assert_called_once_with(
                "calibrate",
                [
                    "--checks",
                    "rewiring",
                    "--effort",
                    "standard",
                    "--timeline-step",
                    "none",
                    "--timeline-window",
                    "0",
                    "--calibration",
                    "Spring corpus",
                ],
            )
            for unknown in ("Autumn", "--settings=x", ["Spring corpus"]):
                resp = self.jpost(_api("calibration/run/"), {"checks": ["rewiring"], "calibration": unknown})
                self.assertEqual(resp.status_code, 400)
        launch.assert_called_once()

    @override_settings(WEB_ACCESS="ALL")
    def test_values_kept_by_another_version_fall_back_to_pulpits_own(self):
        self.Calibration.objects.create(name="Old", values={"renamed_parameter": 3})
        self.assertEqual(self.jget(_api("calibration/saved/")).json()[0]["values"], self.defaults)

    # ── Timeline ────────────────────────────────────────────────────────────

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_takes_the_timeline_options_of_an_analysis(self):
        with mock.patch("runner.tasks.launch") as launch, self._status(self.RUNNING):
            body = {"checks": ["fits"], "timeline_step": "quarter", "timeline_window": 12}
            self.assertEqual(self.jpost(_api("calibration/run/"), body).status_code, 200)
            args = launch.call_args.args[1]
            self.assertEqual(
                args[args.index("--timeline-step") : args.index("--timeline-step") + 4][1::2], ["quarter", "12"]
            )
            self.assertEqual(args[args.index("--timeline-window") + 1], "12")
            # No window: each period on its own. Said as a window of 0, never left out: the command would
            # take the window of the export the run is modelled on, or the panel's default.
            for body in (
                {"checks": ["fits"], "timeline_step": "year", "timeline_window": 0},
                {"checks": ["fits"], "timeline_step": "year"},
                {"checks": ["fits"]},
            ):
                self.jpost(_api("calibration/run/"), body)
                args = launch.call_args.args[1]
                self.assertEqual(args[args.index("--timeline-window") + 1], "0", body)
            for bad in (
                {"timeline_step": "week"},
                {"timeline_step": "none", "timeline_window": 12},  # a window needs a step
                {"timeline_step": "year", "timeline_window": 18},  # not a whole number of years
                {"timeline_step": "year", "timeline_window": "many"},
            ):
                with self.subTest(bad=bad):
                    self.assertEqual(self.jpost(_api("calibration/run/"), {"checks": ["fits"], **bad}).status_code, 400)
        self.assertEqual(launch.call_count, 4)  # the four that could run: a refused one launches nothing

    @override_settings(WEB_ACCESS="ALL")
    def test_a_calibration_is_saved_for_a_timeline(self):
        body = {"name": "Yearly", "values": {}, "timeline_step": "year", "timeline_window": 24}
        resp = self.jpost(_api("calibration/saved/"), body)
        self.assertEqual(resp.status_code, 201)
        saved = resp.json()
        self.assertEqual((saved["timeline_step"], saved["timeline_window"]), ("year", 24))
        self.assertEqual(saved["timeline"], "timeline by year, windows of 24 months")
        row = self.Calibration.objects.get()
        self.assertTrue(row.fits_timeline("year", 24))
        self.assertFalse(row.fits_timeline("year", None))
        self.assertFalse(row.fits_timeline("none", None))
        # Changed: the window alone, then back to no timeline.
        url = _api(f"calibration/saved/{row.pk}/")
        self.assertEqual(self.jpatch(url, {"timeline_window": None}).json()["timeline"], "timeline by year")
        self.assertEqual(self.jpatch(url, {"timeline_step": "none"}).json()["timeline"], "no timeline")
        self.assertEqual(self.jpatch(url, {"timeline_step": "none", "timeline_window": 12}).status_code, 400)
        self.assertEqual(self.jpatch(url, {"timeline_step": "month", "timeline_window": 1}).status_code, 400)
        # Without the two, a calibration is for the whole range alone.
        plain = self.jpost(_api("calibration/saved/"), {"name": "Plain", "values": {}}).json()
        self.assertEqual(
            (plain["timeline_step"], plain["timeline_window"], plain["timeline"]), ("none", None, "no timeline")
        )

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_on_a_timeline_shows_its_networks(self):
        period = {
            "key": "2024",
            "label": "2024",
            "graph": {"nodes": 30, "ties": 120, "mutual_share": 0.2, "dead_leaves": 0},
            "version": 1,
            "checks": self.payload["checks"],
            "parameters": [
                {
                    "key": "leiden_runs",
                    "name": "Leiden: seeded fits",
                    "value": 100,
                    "verdict": "raise",
                    "suggested": 200,
                    "detail": "low",
                }
            ],
            "tests": [],
            "skipped": {},
        }
        small = {"key": "2023", "label": "2023", "graph": None, "skipped_reason": "Too small to check."}
        payload = {
            **self.payload,
            "timeline": {"step": "year", "window": None},
            "periods": [small, period],
            "range_parameters": self.payload["parameters"],
        }
        self.CalibrationRun.objects.filter(pk=self.run_row.pk).update(
            payload=payload, options={"timeline_step": "year", "timeline_window": None}
        )
        with self._status(self.IDLE):
            run = self.jget(_api(f"calibration/runs/{self.run_row.pk}/")).json()
            self.assertEqual((run["timeline_step"], run["timeline"]), ("year", "timeline by year"))
            self.assertEqual([(p["key"], p["checked"]) for p in run["periods"]], [("2023", False), ("2024", True)])
            networks = run["networks"]
            self.assertEqual([row[0] for row in networks["rows"]], ["Whole range", "2023", "2024"])
            self.assertEqual(networks["rows"][1][-1], "Too small to check.")
            self.assertIn("Too low → 200", networks["rows"][2])
            self.assertEqual(networks["verdicts"], ["raise", None, "raise"])
            # One period's own tables.
            view = self.jget(_api(f"calibration/runs/{self.run_row.pk}/?period=2024")).json()
            self.assertEqual((view["label"], view["network"][:11]), ("2024", "30 channels"))
            self.assertEqual([t["key"] for t in view["tables"]], ["fits"])
            self.assertEqual(view["parameters"][0]["suggested"], 200)
            skipped = self.jget(_api(f"calibration/runs/{self.run_row.pk}/?period=2023")).json()
            self.assertEqual((skipped["skipped_reason"], skipped["tables"]), ("Too small to check.", []))
            self.assertEqual(self.jget(_api(f"calibration/runs/{self.run_row.pk}/?period=1999")).status_code, 404)
            # A run without a timeline has no networks to choose among.
            self.CalibrationRun.objects.filter(pk=self.run_row.pk).update(payload=self.payload, options={})
            plain = self.jget(_api(f"calibration/runs/{self.run_row.pk}/")).json()
            self.assertEqual((plain["networks"], plain["periods"], plain["timeline"]), (None, [], "no timeline"))

    # ── The network of the Structural Analysis form ─────────────────────────

    @override_settings(WEB_ACCESS="ALL")
    def test_a_run_takes_a_network_set_option_by_option(self):
        network = {
            "edge_weight_strategy": "TOTAL",
            "include_mentions": True,
            "include_self_references": False,
            "draw_dead_leaves": True,
            "startdate": "2024-01-01",
            "channel_types": "channel,group",
            "filter_labels": "3,5",
            "near_copy_edges": True,
            "near_copy_threshold": 0.9,
            "image_copy_distance": 4,
            "environment_depth": 0,
            "community_backbone_alpha": 0.05,
            "robustness_alpha": 0.1,
            "robustness_null_model": "reciprocal",
            "robustness_null": 30,
            "timeline_step": "month",  # the run's own timeline is the one that counts
        }
        with mock.patch("runner.tasks.launch") as launch, self._status(self.RUNNING):
            resp = self.jpost(
                _api("calibration/run/"), {"checks": ["fits"], "network": network, "timeline_step": "year"}
            )
        self.assertEqual(resp.status_code, 200)
        args = launch.call_args.args[1]
        self.assertEqual(args[:6], ["--checks", "fits", "--effort", "standard", "--timeline-step", "year"])
        self.assertEqual(args.count("--timeline-step"), 1)
        for flag in ("--mentions", "--no-self-references", "--draw-dead-leaves", "--near-copy-edges"):
            self.assertIn(flag, args)
        pairs = dict(zip(args[6::1], args[7::1], strict=False))
        self.assertEqual(
            [pairs[flag] for flag in ("--edge-weight-strategy", "--startdate", "--channel-types", "--filter-labels")],
            ["TOTAL", "2024-01-01", "CHANNEL,GROUP", "3,5"],
        )
        self.assertEqual(
            [pairs[flag] for flag in ("--near-copy-threshold", "--image-copy-distance", "--environment-depth")],
            ["0.9", "4", "0"],
        )
        self.assertEqual(
            [pairs[flag] for flag in ("--community-backbone-alpha", "--robustness-null-model", "--robustness-null")],
            ["0.05", "reciprocal", "30"],
        )
        self.assertNotIn("--like-export", args)

    @override_settings(WEB_ACCESS="ALL")
    def test_a_network_option_the_command_does_not_name_is_refused(self):
        bad = [
            "--settings=x",
            ["include_mentions"],
            {"settings": "x"},
            {"include_mentions": "yes"},
            {"startdate": "--pythonpath=/tmp"},
            {"startdate": "01/01/2024"},
            {"channel_types": "CHANNEL,--x"},
            {"filter_labels": "3,-x"},
            {"filter_labels": "0"},
            {"edge_weight_strategy": "--settings"},
            {"edge_weight_strategy": ["TOTAL"]},
            {"robustness_null_model": "other"},
            {"robustness_null_model": {"configuration": 1}},
            {"channel_types": ["CHANNEL", "--x"]},
            {"startdate": 20240101},
            {"near_copy_threshold": "0.9"},
            {"near_copy_threshold": 2},
            {"image_copy_distance": 1.5},
            {"environment_depth": True},
            {"community_backbone_alpha": 1},
        ]
        with mock.patch("runner.tasks.launch") as launch:
            for network in bad:
                with self.subTest(network=network):
                    resp = self.jpost(_api("calibration/run/"), {"checks": ["fits"], "network": network})
                    self.assertEqual(resp.status_code, 400)
            # …and a network is an export's or one set option by option, not both.
            import tempfile
            from pathlib import Path

            with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
                export = Path(folder) / "exports" / "study"
                export.mkdir(parents=True)
                (export / "summary.json").write_text(json.dumps({"options": {}}))
                body = {"checks": ["fits"], "network": {"include_mentions": True}, "like_export": "study"}
                self.assertEqual(self.jpost(_api("calibration/run/"), body).status_code, 400)
        launch.assert_not_called()
