import random
from datetime import datetime, timedelta
from time import sleep

from django.conf import settings
from django.utils import timezone

from crawler import waits

from telethon.sync import TelegramClient


class TelegramAPIClient:
    """Thin wrapper around a Telethon client that enforces rate limiting."""

    def __init__(self, client: TelegramClient) -> None:
        self.client: TelegramClient = client
        self.wait_time: int = settings.TELEGRAM_CRAWLER_GRACE_TIME
        self.last_call: datetime = timezone.now() - timedelta(seconds=self.wait_time)

    def wait(self) -> None:
        w = self.wait_time - (timezone.now() - self.last_call).total_seconds()
        if w > 0:
            with waits.pacing():  # counted: most of a crawl's time is this (crawler.waits)
                sleep(w + random.uniform(0, 0.5))
        self.last_call = timezone.now()

    def reconnect(self) -> bool:
        """Connect again, and say whether Telegram can be asked.

        When its own tries to reconnect are spent Telethon gives the connection up: from then on every request
        fails at once (``ConnectionError``) for the rest of the run, unless someone connects again. Nothing is
        done to a client that is connected.
        """
        try:
            self.client.connect()
            return bool(self.client.is_connected())
        except Exception:  # noqa: BLE001 - whatever keeps it from connecting, it is not connected
            return False
