"""Tests of who is served what: stored media files, the WEB_ACCESS=ALL guard, the login throttle."""

from __future__ import annotations

import tempfile
from pathlib import Path

from django.contrib.auth import authenticate, get_user_model
from django.core.cache import cache
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from webapp import login_throttle
from webapp.models import MessageAudio, MessageOtherMedia, MessagePicture, MessageSticker, MessageVideo, ProfilePicture
from webapp.models.base import (
    AUDIO_EXTENSIONS,
    NEUTRAL_EXTENSION,
    PICTURE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    stored_extension,
)
from webapp.models.emoji_models import CustomEmoji
from webapp.test_helpers import make_channel
from webapp.views import serve_media
from webapp_engine.middleware import is_this_computer

# ─── The extension a file from Telegram is stored under ────────────────────────


class StoredExtensionTests(SimpleTestCase):
    """A document is named by whoever posted it, and a web server picks the content type from the extension."""

    def test_a_kind_with_known_formats_keeps_only_those(self) -> None:
        self.assertEqual(stored_extension("clip.MP4", VIDEO_EXTENSIONS), "mp4")
        self.assertEqual(stored_extension("voice.oga", AUDIO_EXTENSIONS), "oga")
        self.assertEqual(stored_extension("photo.jpg", PICTURE_EXTENSIONS), "jpg")
        for hostile in ("clip.html", "clip.svg", "clip.mp4.html", "clip.php", "clip.exe", "clip"):
            self.assertEqual(stored_extension(hostile, VIDEO_EXTENSIONS), NEUTRAL_EXTENSION, hostile)

    def test_a_file_of_any_kind_loses_only_what_a_server_would_run_or_show_as_a_page(self) -> None:
        for kept in ("pdf", "epub", "docx", "zip", "txt", "csv", "tif", "json", "apk"):
            self.assertEqual(stored_extension(f"report.{kept}"), kept)
        for active in ("html", "HTM", "xhtml", "svg", "xml", "xsl", "js", "mjs", "css", "php", "shtml", "mht"):
            self.assertEqual(stored_extension(f"report.{active}"), NEUTRAL_EXTENSION, active)

    def test_an_extension_that_is_not_one_is_replaced(self) -> None:
        for name in ("report", "report.", "song.mp3_extra-words", "a.b c", "x." + "a" * 11, "x.é"):
            self.assertEqual(stored_extension(name), NEUTRAL_EXTENSION, name)

    def test_every_media_path_goes_through_it(self) -> None:
        # The profile picture needs a channel row: ProfilePictureExtensionTests.
        cases = (
            (MessagePicture(telegram_id=7), "x.html", "photos/7.bin"),
            (MessagePicture(telegram_id=7), "x.jpg", "photos/7.jpg"),
            (MessageVideo(telegram_id=7), "x.html", "videos/7.bin"),
            (MessageVideo(telegram_id=7), "x.mov", "videos/7.mov"),
            (MessageAudio(telegram_id=7), "x.svg", "audios/7.bin"),
            (MessageAudio(telegram_id=7), "x.mp3", "audios/7.mp3"),
            (MessageSticker(telegram_id=7), "x.xml", "stickers/7.bin"),
            (MessageSticker(telegram_id=7), "x.tgs", "stickers/7.tgs"),
            (MessageOtherMedia(telegram_id=7), "x.html", "others/7.bin"),
            (MessageOtherMedia(telegram_id=7), "x.pdf", "others/7.pdf"),
            # A custom emoji of an unknown MIME type falls back on the file's name.
            (CustomEmoji(telegram_id=7, mime_type="text/html"), "x.html", "stickers/emoji/7.bin"),
        )
        for row, filename, expected in cases:
            self.assertEqual(Path(row.get_media_path(filename)).as_posix(), expected)


class ProfilePictureExtensionTests(TestCase):
    def test_a_profile_picture_is_a_still_or_a_video(self) -> None:
        channel = make_channel(telegram_id=5, title="c")
        picture = ProfilePicture(telegram_id=9, channel=channel)
        self.assertTrue(picture.get_media_path("a.jpg").endswith("5_9.jpg"))
        self.assertTrue(picture.get_media_path("a.mp4").endswith("5_9.mp4"))
        self.assertTrue(picture.get_media_path("a.svg").endswith("5_9.bin"))


# ─── Serving the stored files ──────────────────────────────────────────────────


class ServeMediaTests(SimpleTestCase):
    """What is not a picture, a video, a sound or a PDF is sent as a download, whatever its extension."""

    FILES = {
        "page.html": b"<script>alert(1)</script>",
        "drawing.svg": b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>",
        "feed.xml": b"<a/>",
        "notes.txt": b"x",
        "blob.bin": b"x",
        "paper.pdf": b"%PDF-1.4",
        "photo.png": b"\x89PNG",
        "clip.mp4": b"x",
        "song.mp3": b"x",
    }

    def setUp(self) -> None:
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        folder = Path(self.root.name, "others")
        folder.mkdir()
        for name, body in self.FILES.items():
            (folder / name).write_bytes(body)

    def _get(self, name: str):
        with override_settings(MEDIA_ROOT=self.root.name):
            return serve_media(RequestFactory().get(f"/media/others/{name}"), f"others/{name}")

    def test_what_a_browser_would_open_as_a_page_is_downloaded(self) -> None:
        for name in ("page.html", "drawing.svg", "feed.xml", "notes.txt", "blob.bin"):
            response = self._get(name)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Disposition"], f'attachment; filename="{name}"', name)
            response.close()

    def test_pictures_videos_sounds_and_pdfs_open_in_place(self) -> None:
        for name in ("paper.pdf", "photo.png", "clip.mp4", "song.mp3"):
            response = self._get(name)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response["Content-Disposition"].startswith("inline"), name)
            response.close()


# ─── WEB_ACCESS=ALL answers this computer only ─────────────────────────────────


class ThisComputerTests(SimpleTestCase):
    def test_loopback_addresses_are_this_computer(self) -> None:
        factory = RequestFactory()
        for address in ("127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(is_this_computer(factory.get("/", REMOTE_ADDR=address)), address)

    def test_anything_else_is_not(self) -> None:
        factory = RequestFactory()
        for address in ("192.168.1.20", "10.0.0.5", "203.0.113.9", "::ffff:10.0.0.5", "2001:db8::1", "", "unix"):
            self.assertFalse(is_this_computer(factory.get("/", REMOTE_ADDR=address)), address)

    def test_a_request_through_a_proxy_is_not(self) -> None:
        # The last hop is this machine, the browser is not: a reverse proxy or a tunnel says so.
        factory = RequestFactory()
        for header in ("HTTP_X_FORWARDED_FOR", "HTTP_FORWARDED", "HTTP_X_REAL_IP"):
            request = factory.get("/", REMOTE_ADDR="127.0.0.1", **{header: "203.0.113.9"})
            self.assertFalse(is_this_computer(request), header)


class WebAccessAllTests(TestCase):
    """Under ALL everyone who reaches the port is an administrator, so only this computer is answered."""

    @override_settings(WEB_ACCESS="ALL")
    def test_another_machine_is_refused_everywhere(self) -> None:
        for path in ("/", "/manage/channels/", "/operations/", "/admin/", "/manage/api/channels/", "/login/"):
            response = self.client.get(path, REMOTE_ADDR="192.168.1.20")
            self.assertEqual(response.status_code, 403, path)
            self.assertIn(b"WEB_ACCESS", response.content)

    @override_settings(WEB_ACCESS="ALL")
    def test_this_computer_is_served(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/manage/channels/").status_code, 200)

    @override_settings(WEB_ACCESS="PROTECTED")
    def test_the_modes_with_accounts_answer_other_machines(self) -> None:
        response = self.client.get("/", REMOTE_ADDR="192.168.1.20")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    @override_settings(WEB_ACCESS="OPEN")
    def test_open_serves_the_public_pages_to_other_machines(self) -> None:
        self.assertEqual(self.client.get("/", REMOTE_ADDR="192.168.1.20").status_code, 200)


# ─── The login throttle ────────────────────────────────────────────────────────

_LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "login-throttle"}}
_PASSWORD = "harbour-lantern-42"


@override_settings(WEB_ACCESS="PROTECTED", CACHES=_LOCMEM)
class LoginThrottleTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = get_user_model().objects.create_user("ada@example.org", "ada@example.org", _PASSWORD)
        self.url = reverse("login")

    def _try(self, password: str, client: Client | None = None, username: str = "ada@example.org", **extra):
        return (client or self.client).post(self.url, {"username": username, "password": password}, **extra)

    def _fail(self, times: int, **extra) -> list[int]:
        return [self._try("wrong", **extra).status_code for _ in range(times)]

    def test_wrong_passwords_end_in_a_pause(self) -> None:
        self.assertEqual(self._fail(login_throttle.LOGIN_MAX_FAILURES), [200] * login_throttle.LOGIN_MAX_FAILURES)
        blocked = self._try(_PASSWORD)
        self.assertEqual(blocked.status_code, 429)
        self.assertContains(blocked, login_throttle.BLOCKED_MESSAGE, status_code=429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_every_login_form_is_covered_not_only_this_page(self) -> None:
        # The admin's login calls authenticate() too: the backend refuses before the password is looked at.
        self._fail(login_throttle.LOGIN_MAX_FAILURES)
        request = RequestFactory().post("/admin/login/")
        self.assertIsNone(authenticate(request, username="ada@example.org", password=_PASSWORD))
        elsewhere = RequestFactory().post("/admin/login/", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(authenticate(elsewhere, username="ada@example.org", password=_PASSWORD), self.user)

    def test_the_account_is_spelled_as_django_matches_it(self) -> None:
        self._fail(login_throttle.LOGIN_MAX_FAILURES)
        self.assertEqual(self._try("wrong", username=" ADA@example.org ").status_code, 429)

    def test_failing_elsewhere_does_not_lock_the_owner_out(self) -> None:
        self._fail(login_throttle.LOGIN_MAX_FAILURES, REMOTE_ADDR="203.0.113.9")
        self.assertEqual(self._try(_PASSWORD).status_code, 302)

    def test_another_account_is_not_paused(self) -> None:
        get_user_model().objects.create_user("bob@example.org", "bob@example.org", _PASSWORD)
        self._fail(login_throttle.LOGIN_MAX_FAILURES)
        self.assertEqual(self._try(_PASSWORD, username="bob@example.org").status_code, 302)

    def test_the_right_password_clears_the_count(self) -> None:
        self._fail(login_throttle.LOGIN_MAX_FAILURES - 1)
        self.assertEqual(self._try(_PASSWORD).status_code, 302)
        fresh = Client()
        self.assertEqual(
            [self._try("wrong", client=fresh).status_code for _ in range(login_throttle.LOGIN_MAX_FAILURES - 1)],
            [200] * (login_throttle.LOGIN_MAX_FAILURES - 1),
        )
        self.assertEqual(self._try(_PASSWORD, client=fresh).status_code, 302)

    def test_trying_during_the_pause_does_not_extend_it(self) -> None:
        self._fail(login_throttle.LOGIN_MAX_FAILURES + 4)
        request = RequestFactory().post(self.url)
        self.assertEqual(login_throttle.failures(request, "ada@example.org"), login_throttle.LOGIN_MAX_FAILURES)

    def test_a_forced_login_is_tied_to_a_backend_that_knows_the_user(self) -> None:
        # The throttle has no get_user: were a session tied to it, the user would be logged out at once.
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/").status_code, 200)
