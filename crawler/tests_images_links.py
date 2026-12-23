"""Image fingerprints (crawler.image_hash, hash_media, purge_orphan_media) and link capture (Message.link_urls)."""

import datetime
import io
import os
import shutil
import tempfile
import types
from typing import Any
from unittest.mock import MagicMock

from django.core.management import call_command
from django.test import TestCase, override_settings

from crawler.channel_crawler import ChannelCrawler, _link_urls
from crawler.image_hash import fingerprint, hamming, hash_stored_pictures
from webapp.management.commands.purge_orphan_media import purge_orphan_fingerprints
from webapp.models import Domain, ImageFingerprint, Message, MessagePicture
from webapp.test_helpers import make_channel, make_label

import numpy as np
from PIL import Image
from telethon.tl.types import (
    InlineButtonTypeCallback,
    InlineButtonTypeUrl,
    KeyboardInlineButton,
    KeyboardInlineButtonRow,
    MessageEntityBold,
    MessageEntityTextUrl,
    MessageEntityUrl,
    ReplyInlineMarkup,
)


def _texture(seed: int, size: int = 256) -> Image.Image:
    """A smooth random grayscale texture (blurred noise): real structure at low frequencies, like a photo."""
    rng = np.random.default_rng(seed)
    noise = rng.random((16, 16)) * 255
    return Image.fromarray(noise.astype(np.uint8), "L").resize((size, size), Image.Resampling.BICUBIC).convert("RGB")


class FingerprintTests(TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def _save(self, image: Image.Image, name: str, **kwargs: Any) -> str:
        path = os.path.join(self.dir, name)
        image.save(path, **kwargs)
        return path

    def test_reencoding_and_resizing_stay_within_the_default_distance(self) -> None:
        original = _texture(1)
        base = fingerprint(self._save(original, "a.png"))
        recoded = fingerprint(self._save(original, "b.jpg", quality=40))
        smaller = fingerprint(self._save(original.resize((128, 128)), "c.jpg", quality=80))
        self.assertEqual(base[2:], (256, 256))
        self.assertEqual(fingerprint(self._save(original, "a2.png"))[0], base[0])
        self.assertLessEqual(hamming(base[0], recoded[0]), 6)
        self.assertLessEqual(hamming(base[0], smaller[0]), 6)

    def test_a_different_image_is_far(self) -> None:
        a = fingerprint(self._save(_texture(1), "a.png"))
        b = fingerprint(self._save(_texture(2), "b.png"))
        self.assertGreater(hamming(a[0], b[0]), 20)

    def test_a_stored_hash_of_bands_is_told_by_where_its_bits_lie(self) -> None:
        from crawler.image_hash import has_structure

        for seed in (1, 2, 3):
            phash = fingerprint(self._save(_texture(seed), f"t{seed}.png"))[0]
            self.assertEqual((phash & 0xFFFFFFFFFFFFFFFF).bit_count(), 31)  # no frequency at the median
            self.assertTrue(has_structure(phash))
        first_row = 0b01010101 << 56  # bands down the image: the frequencies of the first row alone
        first_column = sum(1 << (63 - 8 * row) for row in (1, 3, 4))  # bands across it: the first column alone
        self.assertFalse(has_structure(first_row))
        self.assertFalse(has_structure(first_column))
        self.assertFalse(has_structure(0))
        self.assertTrue(has_structure(first_row | first_column))  # a bit off each: both axes
        self.assertTrue(has_structure(1 << 20))
        self.assertTrue(has_structure(-(1 << 63) | 1 << 20))  # as stored: a signed 64-bit integer

    def test_an_image_of_bands_has_no_fingerprint(self) -> None:
        # An image that varies along one axis only has most of its low frequencies at zero, tied at the median: it
        # set a few bits where a picture sets 31, and two unrelated flags lay within the default distance.
        def bands(colours: list[str], *, vertical: bool = False) -> Image.Image:
            image = Image.new("RGB", (600, 400))
            for index, colour in enumerate(colours):
                if vertical:
                    box = (index * 600 // len(colours), 0, (index + 1) * 600 // len(colours), 400)
                else:
                    box = (0, index * 400 // len(colours), 600, (index + 1) * 400 // len(colours))
                image.paste(colour, box)
            return image

        self.assertIsNone(fingerprint(self._save(bands(["#ffffff", "#0000ff", "#ff0000"]), "h3.png")))
        self.assertIsNone(fingerprint(self._save(bands(["#000000", "#ff0000", "#ffd700"]), "h3.jpg")))
        self.assertIsNone(fingerprint(self._save(bands(["#009246", "#ffffff", "#ce2b37"], vertical=True), "v3.png")))
        self.assertIsNone(fingerprint(self._save(bands(["#0057b7", "#ffd700"]), "h2.jpg")))

    def test_bands_saved_as_jpeg_have_no_fingerprint_at_any_size(self) -> None:
        # A JPEG leaves a little noise where the frequencies of bands are zero: they no longer tie at the median,
        # and a rule reading the ties hashed one such image in fifteen, on bits of noise.
        colours = ["#ffffff", "#0000a0", "#c80000", "#ff8c00", "#00823c", "#fad200", "#000000", "#78b4ff"]
        number = 0
        for width, height in ((300, 200), (640, 427), (724, 543), (724, 407), (1000, 667), (1400, 933)):
            for quality in (75, 90):
                for first in range(len(colours)):
                    image = Image.new("RGB", (width, height))
                    for index in range(3):
                        colour = colours[(first + 3 * index) % len(colours)]
                        image.paste(colour, (0, index * height // 3, width, (index + 1) * height // 3))
                    number += 1
                    with self.subTest(width=width, height=height, quality=quality, first=first):
                        self.assertIsNone(fingerprint(self._save(image, f"band{number}.jpg", quality=quality)))

    def test_a_mirror_symmetric_picture_keeps_its_fingerprint(self) -> None:
        # Half its frequencies are exactly zero and tie at the median, without its being an image of bands.
        from crawler.image_hash import has_structure

        half = _texture(4).crop((0, 0, 128, 256))
        image = Image.new("RGB", (256, 256))
        image.paste(half, (0, 0))
        image.paste(half.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (128, 0))
        found = fingerprint(self._save(image, "symmetric.png"))
        self.assertIsNotNone(found)
        self.assertTrue(has_structure(found[0]))
        self.assertLess((found[0] & 0xFFFFFFFFFFFFFFFF).bit_count(), 31)  # the ties the earlier rule refused

    def test_uniform_and_unreadable_images_have_no_fingerprint(self) -> None:
        self.assertIsNone(fingerprint(self._save(Image.new("RGB", (64, 64), "#ff0000"), "flat.png")))
        broken = os.path.join(self.dir, "broken.jpg")
        with open(broken, "wb") as fh:
            fh.write(b"not an image")
        self.assertIsNone(fingerprint(broken))


class HashStoredPicturesTests(TestCase):
    def setUp(self) -> None:
        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)
        os.makedirs(os.path.join(self.media_root, "photos"))
        channel = make_channel(telegram_id=1, label=make_label("Org"))
        for tid in (1, 2):
            _texture(tid).save(os.path.join(self.media_root, "photos", f"{tid}.jpg"))
            message = Message.objects.create(telegram_id=tid, channel=channel)
            MessagePicture.objects.create(message=message, telegram_id=tid, picture=f"photos/{tid}.jpg")
        # A forward of photo 1: same file, hashed once.
        forward = Message.objects.create(telegram_id=3, channel=channel)
        MessagePicture.objects.create(message=forward, telegram_id=1, picture="photos/1.jpg")

    def test_incremental_hashing(self) -> None:
        self.assertEqual(hash_stored_pictures(limit=1), {"hashed": 1, "skipped": 0, "dropped": 0, "unchanged": 1})
        self.assertEqual(hash_stored_pictures(), {"hashed": 1, "skipped": 0, "dropped": 0, "unchanged": 1})
        self.assertEqual(hash_stored_pictures(), {"hashed": 0, "skipped": 0, "dropped": 0, "unchanged": 2})
        self.assertEqual(hash_stored_pictures(rehash=True)["hashed"], 2)
        self.assertEqual(ImageFingerprint.objects.count(), 2)

    def test_hashing_again_drops_the_fingerprint_of_a_file_that_gets_none(self) -> None:
        # An image of bands saved as JPEG was hashed until 0.32, on bits of noise: its row cannot be told from a
        # picture's, so it goes when the file is read again. A file that cannot be read keeps its row.
        hash_stored_pictures()
        media = os.path.join(self.media_root, "photos")
        bands = Image.new("RGB", (724, 543), "#ffffff")
        bands.paste("#0000a0", (0, 181, 724, 362))
        bands.paste("#c80000", (0, 362, 724, 543))
        bands.save(os.path.join(media, "1.jpg"), quality=90)
        os.remove(os.path.join(media, "2.jpg"))
        self.assertEqual(hash_stored_pictures()["dropped"], 0)  # not read again: the rows are up to date
        counts = hash_stored_pictures(rehash=True)
        self.assertEqual((counts["hashed"], counts["skipped"], counts["dropped"]), (0, 2, 1))
        self.assertEqual(list(ImageFingerprint.objects.values_list("telegram_id", flat=True)), [2])

    def test_hash_media_command_and_crawl_option(self) -> None:
        out = io.StringIO()
        call_command("hash_media", stdout=out)
        self.assertIn("2 file(s) fingerprinted", out.getvalue())
        out = io.StringIO()
        call_command("crawl_channels", "--hash-images", "--index-domains", stdout=out, stderr=io.StringIO())
        self.assertIn("Images: 0 fingerprinted", out.getvalue())
        self.assertIn("Domains:", out.getvalue())

    def test_orphan_fingerprints_are_purged(self) -> None:
        hash_stored_pictures()
        MessagePicture.objects.filter(telegram_id=2).delete()
        self.assertEqual(purge_orphan_fingerprints(), 1)
        self.assertEqual(list(ImageFingerprint.objects.values_list("telegram_id", flat=True)), [1])


def _tg(text: str, entities: list | None = None, markup: Any = None) -> Any:
    return types.SimpleNamespace(message=text, entities=entities or [], reply_markup=markup)


class LinkUrlCaptureTests(TestCase):
    def test_entities_and_buttons(self) -> None:
        text = "🔥 Read shopw2r.com and the post"
        offset = len("🔥 Read ".encode("utf-16-le")) // 2  # the emoji is two UTF-16 code units
        message = _tg(
            text,
            [
                MessageEntityBold(offset=0, length=2),
                MessageEntityUrl(offset=offset, length=len("shopw2r.com")),
                MessageEntityTextUrl(offset=offset + 16, length=4, url="https://gab.com/hidden"),
                MessageEntityTextUrl(offset=0, length=2, url="https://gab.com/hidden"),
            ],
            ReplyInlineMarkup(
                rows=[
                    KeyboardInlineButtonRow(
                        buttons=[
                            KeyboardInlineButton(
                                text="Donate", type=InlineButtonTypeUrl(url="https://givesendgo.com/x")
                            ),
                            KeyboardInlineButton(text="Vote", type=InlineButtonTypeCallback(data=b"1")),
                            # An older-layer button carrying its URL itself.
                            types.SimpleNamespace(text="Shop", url="https://shopw2r.com/"),
                        ]
                    )
                ]
            ),
        )
        self.assertEqual(
            _link_urls(message),
            ["shopw2r.com", "https://gab.com/hidden", "https://givesendgo.com/x", "https://shopw2r.com/"],
        )
        self.assertEqual(_link_urls(types.SimpleNamespace()), [])


class LinkUrlsCrawlTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))
        self.api_client = MagicMock()
        self.api_client.wait_time = 0
        self.crawler = ChannelCrawler(self.api_client, MagicMock(), MagicMock())

    def _tg_message(self, text: str) -> Any:
        return types.SimpleNamespace(
            id=6,
            peer_id=types.SimpleNamespace(channel_id=1),
            date=datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC),
            message=text,
            entities=[MessageEntityTextUrl(offset=0, length=4, url="https://odysee.com/@x")],
            reply_markup=None,
            fwd_from=None,
            media=None,
            pinned=False,
            edit_date=None,
            views=5,
            forwards=0,
            replies=None,
            reply_to=None,
            factcheck=None,
            reactions=None,
        )

    def test_get_message_stores_the_links(self) -> None:
        self.crawler.reference_resolver.resolve_message_references.return_value = []
        self.crawler.get_message(self.channel, self._tg_message("Watch"))
        self.assertEqual(Message.objects.get().link_urls, ["https://odysee.com/@x"])

    def _refresh(self, stored_text: str, telegram_text: str) -> Message:
        Message.objects.create(
            channel=self.channel,
            telegram_id=6,
            date=datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC),
            message=stored_text,
        )
        self.api_client.client.iter_messages.return_value = iter([self._tg_message(telegram_text)])
        self.crawler.refresh_message_stats(self.channel, MagicMock())
        return Message.objects.get()

    def test_refresh_backfills_while_the_text_is_unchanged(self) -> None:
        self.assertEqual(self._refresh("Watch", "Watch").link_urls, ["https://odysee.com/@x"])

    def test_refresh_never_takes_links_from_a_replaced_text(self) -> None:
        self.assertIsNone(self._refresh("Watch", "This channel can't be displayed").link_urls)


class ContactInfoViewTests(TestCase):
    def test_sites_once_per_message_and_emails(self) -> None:
        channel = make_channel(telegram_id=1, label=make_label("Org"))
        Message.objects.create(
            telegram_id=1,
            channel=channel,
            message="https://www.gab.com/a https://gab.com/b write@club.org",
            link_urls=["https://givesendgo.com/x"],
        )
        Message.objects.create(
            telegram_id=2, channel=channel, message="https://t.me/x", webpage_url="https://gab.com/c"
        )
        data = self.client.get(f"/stats/data/channel/{channel.pk}/contact_info/").json()
        self.assertEqual({d["domain"]: d["count"] for d in data["domains"]}, {"gab.com": 2, "givesendgo.com": 1})
        self.assertEqual(data["emails"], [{"email": "write@club.org", "count": 1}])
        self.assertFalse(Domain.objects.filter(posts__gt=0).exists())
