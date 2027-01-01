import asyncio
import datetime
import gc
import logging
import os
import re
import shutil
import sys
from argparse import ArgumentParser, BooleanOptionalAction
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import sleep
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection
from django.db.models import Count, Exists, Max, Min, OuterRef, Q

from crawler import history, waits, wayback
from crawler.channel_crawler import ChannelCrawler, user_account_fields
from crawler.client import TelegramAPIClient
from crawler.custom_emoji import resolve_custom_emoji
from crawler.degrees import DEGREE_BATCH_SIZE, degree_updates, ever_in_target_q, save_degrees
from crawler.hole_fixer import fix_message_holes
from crawler.media_handler import MediaHandler, detect_media_type
from crawler.reference_resolver import DEAD_PREFIX, ReferenceResolver, extract_text_references
from network.utils import channel_cutoff_q, make_date_q
from runner.control import PauseGate, sigterm_exits
from runner.tmp_dir import crawl_download_dir
from webapp.cache import invalidate_home_summary_cache
from webapp.models import (
    Channel,
    ChannelLabel,
    Label,
    Message,
    MessageAudio,
    MessageOtherMedia,
    MessagePicture,
    MessageSticker,
    MessageVideo,
)
from webapp.utils.channel_types import VALID_CHANNEL_TYPES, channel_type_filter
from webapp.utils.id_ranges import parse_id_ranges
from webapp_engine.command_logging import StyledWarningLogHandler

from telethon import errors
from telethon.sync import TelegramClient

logger = logging.getLogger(__name__)


from dataclasses import dataclass, replace  # noqa: E402


@dataclass(frozen=True)
class CrawlOptions:
    """All crawl_channels options resolved from CLI flags.

    Built once at the top of ``handle`` so the option surface is
    self-documenting in one place. Missing toggles resolve to False — a bare
    ``python manage.py crawl_channels`` does nothing; the Operations panel
    emits explicit ``--flag`` / ``--no-flag`` for every checkbox. The
    config-derived fallbacks are ``--channel-types`` → ``DEFAULT_CHANNEL_TYPES``
    (from ``[scope].channel_types`` in configuration/.operations-crawl) and
    ``--download-timeout`` → ``TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT``
    (from configuration/.env).
    """

    # Channels phase
    get_channels_info: bool
    update_type_excluded_info: bool
    mine_about_texts: bool
    fetch_recommended: bool
    retry_lost_and_private: bool

    # Messages phase
    get_new_messages: bool
    fetch_replies: bool
    do_refresh: bool
    refresh_limit: int | None
    refresh_from: datetime.date | None
    refresh_to: datetime.date | None
    fix_holes: bool
    fix_missing_media: bool
    retry_lost_messages: bool
    # With retry_lost_messages only: ask the Wayback Machine for what Telegram still does not return
    search_wayback: bool
    retry_references: bool
    force_retry: bool

    # Media downloads (apply to get_new_messages, fix_holes, and fix_missing_media)
    download_images: bool
    download_video: bool
    download_audio: bool
    download_stickers: bool
    download_other_media: bool
    # Per-file download timeout in seconds (0 = no limit)
    download_timeout: int

    # Degrees phase
    in_degrees: bool
    out_degrees: bool

    # Environment: out-of-scope channels within `environment_depth` citation hops of the
    # scope, crawled with their own media types (the download_* toggles above are scope-only)
    environment: bool
    environment_depth: int
    environment_download_images: bool
    environment_download_video: bool
    environment_download_audio: bool
    environment_download_stickers: bool
    environment_download_other_media: bool

    # Scope
    ids_str: str | None
    channel_types: list[str]
    # Container-label ids limiting the crawl to the channels holding a label
    # assigned under at least one of them (empty = no filter).
    filter_labels: list[int]

    # Offline steps, after the crawl (no Telegram client needed): perceptual fingerprints of the stored
    # pictures (crawler.image_hash) and the outbound-link domain index (network.links)
    hash_images: bool = False
    index_domains: bool = False

    @property
    def need_client(self) -> bool:
        return (
            self.get_channels_info
            or self.mine_about_texts
            or self.fetch_recommended
            or self.get_new_messages
            or self.do_refresh
            or self.fix_holes
            or self.fix_missing_media
            or self.retry_lost_messages
            or self.retry_references
            or self.fetch_replies
            or self.environment
        )


def _db_locked(exc: BaseException) -> bool:
    """True for SQLite lock-contention errors ("database is locked" / "database table is locked")."""
    return isinstance(exc, OperationalError) and "locked" in str(exc).lower()


def _recover_db_lock(stdout: Any, style: Any, *, action: str, channel: Any) -> None:
    """Report a database-lock skip in plain language and shed the DB connection.

    The lock is held by *another* process (a second management command, a DB
    browser left mid-edit, a backup tool…) — nothing is wrong with the channel
    itself, so a per-channel traceback would only bury the actionable message.
    Closing our handle discards any stale transaction state so the next
    operation reconnects fresh, with a full busy-wait window, instead of
    dragging the failure across the rest of the run.
    """
    stdout.write(
        style.WARNING(
            f"Database locked by another program while {action} for {channel}: skipped. "
            "Close other processes writing to the database (another command, a DB browser, "
            "a backup tool) — the channel will be picked up again on the next run."
        )
    )
    logger.warning("%s skipped for %s: database locked by a concurrent writer", action, channel)
    if not connection.in_atomic_block:
        connection.close()


def _iter_channels(channels_qs: Any, checkpoint: Any = None) -> Iterator[Channel]:
    """Yield the channels of ``channels_qs``, in its order, without holding a cursor open between them.

    The per-channel loops must not stream from ``queryset.iterator()``: on SQLite that is a
    live chunked cursor, and ``_recover_db_lock`` (like a pause) closes the connection mid-loop,
    so fetching the next chunk would raise "Cannot operate on a closed database" outside every
    per-channel guard and abort the whole run. The pks are read up front instead and each
    channel is loaded just before its turn (as fresh as a chunked row was); one deleted in
    the meantime is skipped. ``checkpoint`` (a ``PauseGate.checkpoint``) runs before each
    load, so a channel edited while the run was paused is read as edited.
    """
    for pk in list(channels_qs.values_list("pk", flat=True)):
        if checkpoint is not None:
            checkpoint()
        channel = Channel.objects.filter(pk=pk).first()
        if channel is not None:
            yield channel


@contextmanager
def per_channel_step(
    stdout: Any,
    style: Any,
    printer: "ProgressPrinter",
    *,
    action: str,
    channel: Any,
    ensure_newline_on_success: bool = True,
) -> Iterator[None]:
    """Wrap a per-channel Telegram operation with the standard error scaffolding.

    Catches the recurring failure modes:
      * ``FloodWaitError`` → prints a WARNING line and sleeps when
        ``settings.IGNORE_FLOODWAIT`` is false. The wrapped block is skipped.
      * "database is locked" → plain-language skip line and connection reset
        (see ``_recover_db_lock``); the lock-holder is another process, so no
        traceback is logged.
      * any other ``Exception`` → prints a WARNING line and logs the traceback.

    On success, optionally ensures the progress-printer terminates the current
    line (matching the historical ``printer.ensure_newline()`` calls).
    """
    try:
        yield
    except waits.FLOOD_WAITS as exc:
        printer.newline()
        stdout.write(style.WARNING(f"Flood wait {action} for {channel}: {exc}"))
        if not settings.IGNORE_FLOODWAIT:
            with waits.flood_wait():
                sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
    except Exception as exc:
        printer.newline()
        if _db_locked(exc):
            _recover_db_lock(stdout, style, action=action, channel=channel)
        else:
            stdout.write(style.WARNING(f"Error {action} for {channel}: {exc}"))
            logger.exception("%s failed for %s", action, channel)
    else:
        if ensure_newline_on_success:
            printer.ensure_newline()


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Chunk size for ``pk__in`` clauses over arbitrarily large id sets, kept under SQLite's
# SQLITE_MAX_VARIABLE_NUMBER (999 on older builds).
_PK_BATCH = 900
# ``--fix-missing-media``: this many downloads failing one after the other are no longer one bad file (a full
# disk, an account Telegram refuses): the files left are tried on the next run.
_FIX_MEDIA_MAX_FAILURES_IN_A_ROW = 5

# Path fragment identifying coroutines whose code lives inside the Telethon
# package — used by the unraisable-hook filter to scope what it silences.
_TELETHON_PKG_PATH = f"{os.sep}telethon{os.sep}"
# Python 3.14+ no longer hands the finalised coroutine to the hook (``object`` is None): it survives
# only as its repr in ``err_msg`` ("Exception ignored while closing generator <coroutine object
# Connection._recv_loop at 0x…>"), so the filter falls back to the qualnames of the Telethon loops
# that produce the noise.
_COROUTINE_REPR_RE = re.compile(r"<coroutine object (\S+) at 0x")
_TELETHON_LOOP_QUALNAMES = frozenset(
    {"Connection._recv_loop", "Connection._send_loop", "MTProtoSender._recv_loop", "MTProtoSender._send_loop"}
)


def _make_telethon_unraisable_filter(previous_hook: Any) -> Any:
    """Build a ``sys.unraisablehook`` that drops Telethon's reconnect noise.

    Telethon's ``Connection._recv_loop`` / ``_send_loop`` ``await`` inside their
    ``except``/``finally`` paths. When the auto-reconnect machinery supersedes a
    connection, its still-suspended loop coroutine is eventually garbage
    collected: CPython throws ``GeneratorExit`` into it, the coroutine re-enters
    an ``await`` while unwinding, and the resulting "coroutine ignored
    GeneratorExit" ``RuntimeError`` is reported through ``sys.unraisablehook``
    straight to stderr — bypassing both ``logging`` and the asyncio exception
    handler, so it lands mid-line in the crawl progress log. The coroutine was
    abandoned on purpose, so the message carries no signal.

    The returned hook swallows exactly that finalisation artefact for
    Telethon-origin coroutines and forwards every other unraisable to
    ``previous_hook`` untouched.
    """

    def _hook(unraisable: Any) -> None:
        obj = unraisable.object
        code = getattr(obj, "cr_code", None) or getattr(obj, "ag_code", None) or getattr(obj, "gi_code", None)
        if code is not None:
            from_telethon = _TELETHON_PKG_PATH in getattr(code, "co_filename", "")
        else:
            match = _COROUTINE_REPR_RE.search(unraisable.err_msg or "")
            from_telethon = match is not None and match.group(1) in _TELETHON_LOOP_QUALNAMES
        exc = unraisable.exc_value
        is_generator_exit_noise = isinstance(exc, GeneratorExit) or (
            isinstance(exc, RuntimeError) and "GeneratorExit" in str(exc)
        )
        if from_telethon and is_generator_exit_noise:
            return
        previous_hook(unraisable)

    return _hook


class ProgressPrinter:
    """Manages progress lines.

    In TTY mode lines are overwritten in place with carriage return.
    In non-TTY mode (file/pipe — the web output panel) each status change
    is emitted as a complete newline-terminated line so the log reader
    forwards it immediately.  High-frequency indented callbacks (e.g. per-
    message stats refresh) are throttled to one line every 100 calls.
    """

    def __init__(self, stdout: Any, total: int) -> None:
        self._stdout = stdout
        self._total = total
        self._current_channel: int | None = None
        self._line_length = 0
        self._is_tty = getattr(stdout, "isatty", lambda: False)()
        self._indented_calls = 0
        self._last_indented: tuple[str, str] | None = None

    def _fit(self, line: str) -> str:
        if not self._is_tty:
            return line
        cols = shutil.get_terminal_size().columns
        return line if len(line) <= cols else line[: cols - 1]

    def _write_overwrite(self, line: str) -> None:
        """TTY-only: fit the line to the terminal, pad it to the previous
        line's width with spaces (so a shorter line erases the tail of the
        longer one), then ``\\r``-overwrite without a trailing newline."""
        line = self._fit(line)
        padding = " " * max(0, self._line_length - len(line))
        self._stdout.write(f"\r{line}{padding}", ending="")
        self._stdout.flush()
        self._line_length = len(line)

    def status(self, message: str, channel_index: int) -> None:
        if self._is_tty:
            if self._current_channel != channel_index:
                if self._current_channel is not None:
                    self._stdout.write("", ending="\n")
                self._current_channel = channel_index
                self._line_length = 0
            self._write_overwrite(f"[{channel_index}/{self._total}] {message}")
        else:
            self._current_channel = channel_index
            line = f"[{channel_index}/{self._total}] {message}"
            self._stdout.write(line, ending="\n")
            self._stdout.flush()
            self._line_length = len(line)

    def indented(self, message: str, indent: str) -> None:
        if self._is_tty:
            self._write_overwrite(f"{indent}{message}")
        else:
            self._indented_calls += 1
            self._last_indented = (message, indent)
            if self._indented_calls % 100 == 0:
                line = f"{indent}{message}"
                self._stdout.write(line, ending="\n")
                self._stdout.flush()
                self._line_length = len(line)

    def newline(self) -> None:
        if not self._is_tty and self._last_indented and self._indented_calls % 100 != 0:
            message, indent = self._last_indented
            self._stdout.write(f"{indent}{message}", ending="")
            self._stdout.flush()
        self._stdout.write("", ending="\n")
        self._line_length = 0
        self._current_channel = None
        self._indented_calls = 0
        self._last_indented = None

    def ensure_newline(self) -> None:
        """Move to a new line only if a progress line is currently shown."""
        if self._line_length > 0:
            self.newline()

    def progress(self, line: str) -> None:
        """Render an arbitrary progress line.

        TTY: overwrites the current line via carriage return (so a long
        per-iteration loop stays on a single visible row).
        Non-TTY: emits a complete newline-terminated line so the web log
        reader forwards it immediately.

        Use this instead of replicating the private ``_fit`` / ``_line_length``
        bookkeeping in callers — it keeps every progress loop consistent.
        """
        if self._is_tty:
            self._write_overwrite(line)
        else:
            self._stdout.write(line, ending="\n")
            self._stdout.flush()
            self._line_length = len(line)

    def announce(self, message: str) -> None:
        """Emit a single newline-terminated banner line marking a new section.
        Resets the progress-line tracking so the next ``progress`` call starts fresh."""
        self._stdout.write(message, ending="\n")
        self._stdout.flush()
        self._line_length = 0


class TelegramConnectionLost(Exception):
    """The connection to Telegram is gone and could not be made again: every request would fail at once."""


class Command(BaseCommand):
    args = ""
    help = "crawling Telegram groups"
    # Replaced in handle() by the run's gate; a disabled one for methods called on their own (tests).
    _pause = PauseGate()
    # The run's Telegram client, while it has one.
    _api_client: TelegramAPIClient | None = None
    # The run's questions to the Wayback Machine (--search-wayback); None once the archive stops answering.
    _wayback: wayback.Wayback | None = None
    _wayback_posts: wayback.Found | None = None

    def _checkpoint(self) -> None:
        """A pause, then the connection: between two channels or two steps of a phase that asks Telegram.

        A client Telethon gave up reconnecting fails every request at once for the rest of the run. Going on
        would fill the log with one error for each channel left and end as a crawl that completed: the
        connection is made again here, or the Telegram phases stop (``TelegramConnectionLost``).
        """
        self._pause.checkpoint()
        api_client = self._api_client
        if api_client is not None and not api_client.client.is_connected() and not api_client.reconnect():
            raise TelegramConnectionLost("the connection to Telegram was lost and could not be made again")

    def add_arguments(self, parser: ArgumentParser) -> None:
        # ── Channels ──────────────────────────────────────────────────────────
        # All toggles use BooleanOptionalAction with default=None so that an
        # explicit --no-<flag> from the CLI or the Operations panel can disable
        # the operation regardless of the configuration/.operations-crawl
        # default. The settings default applies only when neither --<flag> nor
        # --no-<flag> is passed.
        parser.add_argument(
            "--get-channels-info",
            action=BooleanOptionalAction,
            default=None,
            help="Update profile pictures and full channel details for each channel in scope.",
        )
        parser.add_argument(
            "--update-type-excluded-info",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Also update metadata for in-target channels whose type is not in --channel-types. "
                "Requires --get-channels-info."
            ),
        )
        parser.add_argument(
            "--mine-about-texts",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Scan the 'about' field of all channels in the database for t.me/ links "
                "and fetch any referenced channels not yet in the database."
            ),
        )
        parser.add_argument(
            "--fetch-recommended",
            "--fetch-recommended-channels",  # backward-compat alias for the longer form
            dest="fetch_recommended",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Fetch Telegram-recommended channels for each in-target channel and add any new ones to the database."
            ),
        )
        parser.add_argument(
            "--retry-lost-and-private",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Include channels marked as lost or private in the crawl scope. "
                "Each such channel is resolved at its turn: if now accessible its flag is cleared; "
                "if still inaccessible its flag is updated and it is skipped."
            ),
        )
        # ── Messages ──────────────────────────────────────────────────────────
        parser.add_argument(
            "--get-new-messages",
            action=BooleanOptionalAction,
            default=None,
            help="Fetch new messages for each in-target channel.",
        )
        parser.add_argument(
            "--fetch-replies",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Fetch reply messages from linked discussion groups. "
                "When combined with --get-new-messages, fetches them for the posts never asked: the new ones, "
                "and the older ones inside the channel's in-target periods (one request per post); "
                "when combined with --refresh-messages-stats, fetches replies for already-stored posts."
            ),
        )
        parser.add_argument(
            "--refresh-messages-stats",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Re-fetch views, forwards, pinned status, and reactions for already-stored messages. Off by default."
            ),
        )
        parser.add_argument(
            "--refresh-limit",
            type=int,
            default=None,
            metavar="N",
            help="Limit stats refresh to the N most recent messages within the date window.",
        )
        parser.add_argument(
            "--refresh-from",
            default=None,
            metavar="YYYY-MM-DD",
            help="Only refresh messages on or after this date.",
        )
        parser.add_argument(
            "--refresh-to",
            default=None,
            metavar="YYYY-MM-DD",
            help="Only refresh messages on or before this date.",
        )
        parser.add_argument(
            "--fix-holes",
            "--fixholes",  # backward-compat alias (kebab-snake mismatch in older docs)
            dest="fix_holes",
            action=BooleanOptionalAction,
            default=None,
            help="Scan each channel's message ID sequence for gaps and fetch any missing messages.",
        )
        parser.add_argument(
            "--fix-missing-media",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Identify messages whose media file is absent from disk or was never downloaded "
                "and re-fetch it from Telegram. Honors --download-images / --download-video / "
                "--download-audio / --download-stickers / --download-other-media (and their "
                "--no- counterparts)."
            ),
        )
        parser.add_argument(
            "--download-images",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download photo files attached to messages. Applies to --get-new-messages, "
                "--fix-holes, and --fix-missing-media. Off by default."
            ),
        )
        parser.add_argument(
            "--download-video",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download video files attached to messages. Applies to --get-new-messages, "
                "--fix-holes, and --fix-missing-media. Off by default."
            ),
        )
        parser.add_argument(
            "--download-audio",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download audio files attached to messages — both voice notes and uploaded "
                "audio documents. Applies to --get-new-messages, --fix-holes, and "
                "--fix-missing-media. Off by default."
            ),
        )
        parser.add_argument(
            "--download-stickers",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download stickers attached to messages — static webp, animated TGS, and "
                "video webm stickers — and the custom emoji used in posts and reactions. "
                "Applies to --get-new-messages, --fix-holes, and --fix-missing-media. Off by default."
            ),
        )
        parser.add_argument(
            "--download-other-media",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download non-photo, non-video, non-audio, non-sticker documents (PDFs, "
                "archives, etc.). Applies to --get-new-messages, --fix-holes, and "
                "--fix-missing-media. Off by default."
            ),
        )
        parser.add_argument(
            "--download-timeout",
            type=int,
            default=None,
            help=(
                "Give up on any single media file after this many seconds and skip it; 0 waits "
                "forever. A timed-out file is not re-attempted during the same run. Applies to "
                "every media download, profile pictures included. Defaults to "
                "TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT in configuration/.env (240)."
            ),
        )
        parser.add_argument(
            "--retry-lost-messages",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Re-fetch every message marked is_lost=True. Messages that come back are unmarked and "
                "their stats refreshed; messages that Telegram still doesn't return stay lost."
            ),
        )
        parser.add_argument(
            "--search-wayback",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "With --retry-lost-messages: ask the Internet Archive's Wayback Machine for a capture of each "
                "post Telegram still does not return, and of the page and preview of each lost channel of the "
                "scope. Only the link and date of a capture are kept; nothing of its content is read. One "
                "paced question per address: it tells the archive which channels and posts are looked for."
            ),
        )
        parser.add_argument(
            "--retry-references",
            action=BooleanOptionalAction,
            default=None,
            help="Retry all pending unresolved mentions (t.me/ links and @handles) found in messages.",
        )
        parser.add_argument(
            "--force-retry-unresolved-references",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "When retrying references, also re-attempt those already marked as permanently "
                "unresolvable. Requires --retry-references."
            ),
        )
        # ── Degrees ───────────────────────────────────────────────────────────
        parser.add_argument(
            "--in-degrees",
            action=BooleanOptionalAction,
            default=None,
            help="Recompute in-degree and out-degree for all in-target channels.",
        )
        parser.add_argument(
            "--out-degrees",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Recompute citation degree for out-of-target channels cited by in-target ones, "
                "and reset it to 0 for out-of-target channels no longer cited."
            ),
        )
        # ── Media and links (offline) ─────────────────────────────────────────
        parser.add_argument(
            "--hash-images",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "After the crawl, fingerprint the stored message pictures not fingerprinted yet (perceptual "
                "hashes for image-copy detection; same as the hash_media command)."
            ),
        )
        parser.add_argument(
            "--index-domains",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "After the crawl, rebuild the outbound-link domain index of Manage → Domains from the in-target "
                "channels' messages (same as the index_domains command)."
            ),
        )
        # ── Environment ───────────────────────────────────────────────────────
        parser.add_argument(
            "--environment",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Also crawl the out-of-scope channels the in-scope ones cite (forwards, t.me/ "
                "links and @handles), up to --environment-depth citation hops away: full channel details "
                "plus every message dated inside the in-scope channels' in-target window, with "
                "message holes filled when --fix-holes is on. Reached channels are stamped with "
                "their citation distance (Manage → Channels shows it) and keep their messages "
                "across purge_out_of_target_messages. Media follows the --environment-download-* "
                "toggles, not --download-*. Off by default."
            ),
        )
        parser.add_argument(
            "--environment-depth",
            type=int,
            default=None,
            metavar="N",
            help=(
                "How many citation hops away from the in-scope channels the environment pass reaches: "
                "1 = the channels they cite, 2 = also the channels those cite, and so on. Defaults to "
                "[environment].depth in configuration/.operations-crawl (1)."
            ),
        )
        parser.add_argument(
            "--environment-download-images",
            action=BooleanOptionalAction,
            default=None,
            help="Download photo files attached to environment channels' messages. Off by default.",
        )
        parser.add_argument(
            "--environment-download-video",
            action=BooleanOptionalAction,
            default=None,
            help="Download video files attached to environment channels' messages. Off by default.",
        )
        parser.add_argument(
            "--environment-download-audio",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download audio (voice notes and audio documents) attached to environment channels' "
                "messages. Off by default."
            ),
        )
        parser.add_argument(
            "--environment-download-stickers",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download stickers attached to environment channels' messages, and the custom emoji "
                "they use. Off by default."
            ),
        )
        parser.add_argument(
            "--environment-download-other-media",
            action=BooleanOptionalAction,
            default=None,
            help=(
                "Download non-photo, non-video, non-audio, non-sticker documents attached to "
                "environment channels' messages. Off by default."
            ),
        )
        # ── Scope ─────────────────────────────────────────────────────────────
        parser.add_argument(
            "--ids",
            default=None,
            metavar="RANGES",
            help=(
                "Restrict to specific channel DB IDs. Accepts comma-separated values and ranges, "
                "e.g. '5, 10-20, 50-' (from 50 upward), '-30' (up to 30). Tokens are OR-ed."
            ),
        )
        parser.add_argument(
            "--channel-types",
            dest="channel_types",
            default=None,
            metavar="TYPES",
            help=(
                "Comma-separated list of Telegram entity types. "
                "Available: CHANNEL, GROUP, USER. Defaults to the DEFAULT_CHANNEL_TYPES setting "
                "([scope].channel_types in configuration/.operations-crawl)."
            ),
        )
        parser.add_argument(
            "--filter-labels",
            dest="filter_labels",
            default=None,
            metavar="IDS",
            help=(
                "Comma-separated ids of container-group labels (Manage → Labels; e.g. a continent). "
                "When provided, only channels holding a label assigned under at least one of them are "
                "crawled (unlabelled to-inspect channels are excluded too)."
            ),
        )

    def _refresh_channel_info_for_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        printer: ProgressPrinter,
    ) -> None:
        with per_channel_step(self.stdout, self.style, printer, action="updating info", channel=channel):
            crawler.refresh_channel_info(
                channel.telegram_id,
                status_callback=lambda message, idx=index: printer.status(message, idx),
            )

    def _resolve_telegram_entity(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        action: str,
        printer: ProgressPrinter,
    ) -> Any:
        """Resolve a channel's Telegram entity, falling back to the cached
        username when the numeric-id lookup misses (typical for channels
        that aren't in the Telethon session entity cache).

        Returns the resolved entity, or ``None`` after logging a WARNING
        line — callers should bail out on ``None``. ``action`` is the
        human-readable label that appears in the warning ("refresh",
        "retry-lost", …).
        """
        try:
            crawler.api_client.wait()
            return crawler.api_client.client.get_entity(channel.telegram_id)
        except ValueError:
            if not channel.username:
                printer.newline()
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping {action} for channel {channel.telegram_id}: "
                        "entity not in cache and no username stored"
                    )
                )
                return None
            try:
                crawler.api_client.wait()
                entity = crawler.api_client.client.get_entity(channel.username)
            except errors.rpcerrorlist.ChannelPrivateError:
                printer.newline()
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping {action} for channel {channel.telegram_id}: channel is private or inaccessible"
                    )
                )
                return None
            except waits.FLOOD_WAITS as error:
                # FloodWaitError subclasses Exception, so without this it would fall through to the
                # generic handler below: logged as a misleading traceback and, critically, skipping
                # the back-off sleep every other flood path honours.
                printer.newline()
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping {action} for channel {channel.telegram_id} due to flood wait: {error}"
                    )
                )
                if not settings.IGNORE_FLOODWAIT:
                    with waits.flood_wait():
                        sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                return None
            except Exception as error:  # noqa: BLE001 - logged for the operator
                printer.newline()
                self.stdout.write(self.style.WARNING(f"Skipping {action} for channel {channel.telegram_id}: {error}"))
                logger.exception("%s username lookup failed for channel %s", action, channel.telegram_id)
                return None
            # Telegram handles get recycled: the stored username may now belong to a
            # different channel. Acting on it would write the other channel's stats
            # onto this row and mass-mark our messages lost (same guard as
            # resolve_channel_or_classify).
            if getattr(entity, "id", None) != channel.telegram_id:
                printer.newline()
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping {action} for channel {channel.telegram_id}: "
                        f"@{channel.username} now belongs to a different entity "
                        f"(id {getattr(entity, 'id', 'unknown')})"
                    )
                )
                return None
            return entity
        except waits.FLOOD_WAITS as error:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(f"Skipping {action} for channel {channel.telegram_id} due to flood wait: {error}")
            )
            if not settings.IGNORE_FLOODWAIT:
                with waits.flood_wait():
                    sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
            return None
        except errors.rpcerrorlist.ChannelPrivateError:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(
                    f"Skipping {action} for channel {channel.telegram_id}: channel is private or inaccessible"
                )
            )
            return None
        except Exception as error:  # noqa: BLE001 - other RPC errors must not crash the whole run
            printer.newline()
            self.stdout.write(self.style.WARNING(f"Skipping {action} for channel {channel.telegram_id}: {error}"))
            logger.exception("%s entity lookup failed for channel %s", action, channel.telegram_id)
            return None

    def _bulk_update_degrees(
        self,
        channels: list[Channel],
        label_fmt: str,
        *,
        announce: bool = False,
    ) -> None:
        """Batched bulk_update of ``(in_degree, out_degree)`` with a progress line.

        ``label_fmt`` accepts a single ``{total}`` placeholder so the caller
        doesn't have to interpolate twice (once for the announce banner and
        once for the per-batch progress tick). Set ``announce=True`` to emit
        the leading banner line — used by the first batch written; the later
        ones piggy-back on the same stream and omit it.
        """
        total = len(channels)
        if not total:
            return
        label = label_fmt.format(total=total)
        printer = ProgressPrinter(self.stdout, total)
        if announce:
            printer.announce(f"\n{label}")
        for i in range(0, total, DEGREE_BATCH_SIZE):
            save_degrees(channels[i : i + DEGREE_BATCH_SIZE])
            done = min(i + DEGREE_BATCH_SIZE, total)
            printer.progress(f"{label} [{done}/{total}]")
        printer.ensure_newline()

    def _fix_holes_for_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        printer: ProgressPrinter,
    ) -> None:
        try:
            crawler.api_client.wait()
            telegram_channel = crawler.api_client.client.get_entity(channel.telegram_id)
        except waits.FLOOD_WAITS as exc:
            printer.newline()
            self.stdout.write(self.style.WARNING(f"Flood wait resolving entity for {channel}: {exc}"))
            if not settings.IGNORE_FLOODWAIT:
                with waits.flood_wait():
                    sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
            return
        except errors.rpcerrorlist.ChannelPrivateError:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(f"Skipping fix-holes for {channel}: channel is private or inaccessible")
            )
            return
        except Exception as exc:
            printer.newline()
            self.stdout.write(self.style.WARNING(f"Could not resolve entity for {channel}: {exc}"))
            logger.exception("fix-holes entity lookup failed for %s", channel)
            return
        channel_label = f"[id={channel.id}] {channel}"
        with per_channel_step(self.stdout, self.style, printer, action="fixing holes", channel=channel):
            fix_message_holes(
                channel,
                telegram_channel,
                crawler.api_client,
                crawler.get_message,
                lambda message, idx=index: printer.status(message, idx),
                channel_label,
                0,
            )

    def _fetch_replies_for_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        printer: ProgressPrinter,
        *,
        min_telegram_id: int | None = None,
        max_telegram_id: int | None = None,
        only_unfetched: bool = False,
        new_above: int | None = None,
    ) -> None:
        if not channel.linked_chat_id:
            return
        with per_channel_step(self.stdout, self.style, printer, action="fetching replies", channel=channel):
            crawler.fetch_channel_replies(
                channel,
                min_telegram_id=min_telegram_id,
                max_telegram_id=max_telegram_id,
                only_unfetched=only_unfetched,
                new_above=new_above,
                checkpoint=self._pause.checkpoint,
                status_callback=lambda message, idx=index: printer.status(message, idx),
            )

    def _resolve_pending_forwards_for_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        printer: ProgressPrinter,
    ) -> None:
        """Resolve the forward lookups ``get_message`` deferred, without ever aborting the run.

        ``get_channel`` resolves them itself on success; this catches the ones an
        interrupted channel left pending. A failure here — a lock held by another writer,
        an unexpected Telegram error — only postpones them: the rows keep
        ``pending_forward_telegram_id`` and the next ``get_channel`` retries them.
        """
        with per_channel_step(
            self.stdout,
            self.style,
            printer,
            action="resolving forwarded channels",
            channel=channel,
            ensure_newline_on_success=False,
        ):
            crawler._resolve_pending_forwards(lambda message, idx=index: printer.status(message, idx))

    def _hash_images(self) -> None:
        """Fingerprint the stored pictures not fingerprinted yet (``--hash-images``)."""
        from crawler.image_hash import hash_stored_pictures

        self.stdout.write("\nHashing stored images")
        self.stdout.flush()
        counts = hash_stored_pictures(progress=lambda line: (self.stdout.write(line), self.stdout.flush()))
        self.stdout.write(
            f"Images: {counts['hashed']} fingerprinted, {counts['skipped']} unreadable, uniform or bands, "
            f"{counts['unchanged']} already done"
        )

    def _index_domains(self) -> None:
        """Rebuild the outbound-link domain index (``--index-domains``)."""
        from network.links import index_domains

        self.stdout.write("\nIndexing link domains")
        self.stdout.flush()
        counts = index_domains(progress=lambda line: (self.stdout.write(line), self.stdout.flush()))
        self.stdout.write(
            f"Domains: {counts['domains']} sites over {counts['messages']} messages ({counts['new']} new)"
        )

    def _resolve_custom_emoji(self, crawler: ChannelCrawler) -> None:
        """Resolve the custom emoji the messages loop left pending, without ever aborting the run.

        ``get_channel`` resolves them after each channel; the fix-holes, refresh and retry-lost
        passes store messages without doing so, and an interrupted channel skips it. A failure
        only postpones them: the placeholders stay and the next call resolves them.
        """
        try:
            resolved, downloaded = crawler.resolve_custom_emoji()
        except Exception as exc:  # noqa: BLE001 - e.g. a database lock held by another program
            if _db_locked(exc):
                _recover_db_lock(self.stdout, self.style, action="resolving custom emoji", channel="this run")
            else:
                self.stdout.write(self.style.WARNING(f"Error resolving custom emoji: {exc}"))
                logger.exception("Custom emoji resolution failed")
            return
        if resolved or downloaded:
            self.stdout.write(f"Custom emoji: {resolved} resolved, {downloaded} file(s) downloaded.")

    def _retry_lost_for_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        total_channels: int,
        printer: ProgressPrinter,
    ) -> None:
        if not Message.objects.filter(channel=channel, is_lost=True).exists():
            return
        telegram_channel = self._resolve_telegram_entity(channel, crawler, "retry-lost", printer)
        if telegram_channel is None:
            return

        prefix = f"[{index}/{total_channels}] [id={channel.id}] {channel} | "
        try:
            crawler.retry_lost_messages(
                channel,
                telegram_channel,
                status_callback=lambda message, p=prefix: printer.indented(message, p),
            )
        except waits.FLOOD_WAITS as error:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(f"Skipping retry-lost for channel {channel.telegram_id} due to flood wait: {error}")
            )
            if not settings.IGNORE_FLOODWAIT:
                with waits.flood_wait():
                    sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
            return
        except errors.rpcerrorlist.ChannelPrivateError:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(
                    f"Skipping retry-lost for channel {channel.telegram_id}: channel is private or inaccessible"
                )
            )
            return
        except Exception as error:
            printer.newline()
            self.stdout.write(self.style.WARNING(f"Retry-lost failed for channel {channel.telegram_id}: {error}"))
            logger.exception("retry_lost_messages failed for %s", channel)
            return
        printer.newline()

    def _ask_wayback(
        self,
        channel: Channel,
        printer: ProgressPrinter,
        tally: wayback.Found,
        ask: Callable[[wayback.Wayback], wayback.Found],
    ) -> wayback.Found | None:
        """Run one search of the Wayback Machine for *channel* and add what it asked and found to *tally*;
        None when it did not run to its end.

        The archive refusing, or failing several questions in a row, ends its searches for the run: what
        was not asked is asked on the next one. Any other error costs this channel only. The questions
        pause with the run (``PauseGate.checkpoint`` before each) but do not look after the connection to
        Telegram, which they do not use: the next channel's turn does.
        """
        archive = self._wayback
        if archive is None:
            return None
        try:
            found = ask(archive)
            tally.add(found)
            return found
        except wayback.WaybackUnavailable as error:
            self._wayback = None
            if error.partial is not None:
                tally.add(error.partial)
            printer.ensure_newline()
            self.stdout.write(
                self.style.WARNING(
                    f"The Wayback Machine is not answering ({error}): no more questions to it in this run. "
                    "What was not asked is asked on the next one."
                )
            )
        except Exception as error:  # noqa: BLE001 - e.g. a database lock: the channel is asked again next run
            printer.ensure_newline()
            if _db_locked(error):
                _recover_db_lock(self.stdout, self.style, action="asking the Wayback Machine", channel=channel)
            else:
                self.stdout.write(
                    self.style.WARNING(f"Wayback Machine search failed for channel {channel.telegram_id}: {error}")
                )
                logger.exception("Wayback Machine search failed for %s", channel)
        return None

    def _wayback_tally(self) -> wayback.Found:
        if self._wayback_posts is None:
            self._wayback_posts = wayback.Found()
        return self._wayback_posts

    def _search_wayback_for_channel(
        self, channel: Channel, index: int, total_channels: int, printer: ProgressPrinter
    ) -> None:
        """After the retry on Telegram: ask the Wayback Machine for the posts of *channel* still lost."""
        if self._wayback is None or not channel.username:
            return
        if not Message.objects.filter(channel=channel, is_lost=True).exists():
            return
        prefix = f"[{index}/{total_channels}] [id={channel.id}] {channel} | "

        def progress(asked: int, total: int, found: int) -> None:
            printer.indented(f"asking the Wayback Machine … {asked}/{total} ({found} found)", prefix)

        found = self._ask_wayback(
            channel,
            printer,
            self._wayback_tally(),
            lambda archive: wayback.search_lost_posts(
                channel, archive, checkpoint=self._pause.checkpoint, progress=progress
            ),
        )
        if found is not None and found.asked:
            printer.newline()

    def _search_wayback_for_lost_channels(self, opts: CrawlOptions, printer: ProgressPrinter) -> None:
        """Ask the Wayback Machine for the page and the preview of each lost channel of the scope, and for
        their lost posts, which the messages loop leaves out without --retry-lost-and-private. Ends the
        run's search with its count."""
        lost = (
            self._build_crawl_qs(replace(opts, retry_lost_and_private=True)).filter(is_lost=True).exclude(username="")
        )
        if opts.ids_str:
            lost = lost.filter(parse_id_ranges(opts.ids_str))
        total = lost.count()
        pages = wayback.Found()
        if total and self._wayback is not None:
            printer.announce(f"Asking the Wayback Machine for {total} lost channel{'' if total == 1 else 's'}")
            for index, channel in enumerate(_iter_channels(lost.order_by("-id"), self._pause.checkpoint), start=1):
                if self._wayback is None:
                    break
                printer.progress(f"[{index}/{total}] [id={channel.id}] {channel}")
                self._ask_wayback(
                    channel,
                    printer,
                    pages,
                    lambda archive, ch=channel: wayback.search_lost_channel(
                        ch, archive, checkpoint=self._pause.checkpoint
                    ),
                )
                self._search_wayback_for_channel(channel, index, total, printer)
            printer.ensure_newline()
        posts = self._wayback_tally()
        if not (posts.asked or pages.asked):
            self.stdout.write("Wayback Machine: nothing new to ask.")
            return
        unanswered = posts.failed + pages.failed
        left = f"; {unanswered} question{'' if unanswered == 1 else 's'} left for the next run" if unanswered else ""
        self.stdout.write(
            f"Wayback Machine: a capture for {posts.found} of the {posts.asked} lost posts asked "
            f"and for {pages.found} of the {pages.asked} pages of lost channels asked{left}."
        )

    def _refresh_channel(
        self,
        channel: Channel,
        crawler: ChannelCrawler,
        index: int,
        total_channels: int,
        refresh_limit: int | None,
        refresh_from: datetime.date | None,
        refresh_to: datetime.date | None,
        pre_crawl_max_id: int,
        printer: ProgressPrinter,
    ) -> None:
        telegram_channel = self._resolve_telegram_entity(channel, crawler, "refresh", printer)
        if telegram_channel is None:
            return

        refresh_prefix = f"[{index}/{total_channels}] [id={channel.id}] {channel} | "
        try:
            crawler.refresh_message_stats(
                channel,
                telegram_channel,
                limit=refresh_limit,
                min_date=refresh_from,
                max_date=refresh_to,
                max_telegram_id=pre_crawl_max_id,
                status_callback=lambda message, prefix=refresh_prefix: printer.indented(message, prefix),
            )
        except waits.FLOOD_WAITS as error:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(f"Skipping refresh for channel {channel.telegram_id} due to flood wait: {error}")
            )
            if not settings.IGNORE_FLOODWAIT:
                with waits.flood_wait():
                    sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
            return
        except errors.rpcerrorlist.ChannelPrivateError:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(
                    f"Skipping refresh for channel {channel.telegram_id}: channel is private or inaccessible"
                )
            )
            return
        except errors.ServerError as error:
            printer.newline()
            self.stdout.write(
                self.style.WARNING(
                    f"Telegram server error refreshing channel {channel.telegram_id}: {error} — retrying in 30s…"
                )
            )
            sleep(30)
            try:
                crawler.refresh_message_stats(
                    channel,
                    telegram_channel,
                    limit=refresh_limit,
                    min_date=refresh_from,
                    max_date=refresh_to,
                    max_telegram_id=pre_crawl_max_id,
                    status_callback=lambda message, prefix=refresh_prefix: printer.indented(message, prefix),
                )
            except Exception as retry_error:
                printer.newline()
                self.stdout.write(self.style.WARNING(f"Retry failed for channel {channel.telegram_id}: {retry_error}"))
                logger.exception("Refresh retry failed for channel %s", channel.telegram_id)
                return
        except Exception as error:
            printer.newline()
            self.stdout.write(self.style.WARNING(f"Skipping refresh for channel {channel.telegram_id}: {error}"))
            logger.exception("Refresh failed for channel %s", channel.telegram_id)
            return
        printer.newline()

    def _fix_missing_media(
        self,
        crawl_qs: Any,
        api_client: TelegramAPIClient,
        download_temp_dir: str,
        printer: ProgressPrinter,
        opts: CrawlOptions,
    ) -> None:
        """Re-download media files that are absent from disk or were never fetched."""
        fix_handler = MediaHandler(
            api_client,
            download_temp_dir=download_temp_dir,
            download_images=opts.download_images,
            download_video=opts.download_video,
            download_audio=opts.download_audio,
            download_stickers=opts.download_stickers,
            download_other_media=opts.download_other_media,
            download_timeout=opts.download_timeout,
        )

        # Custom emoji files ride on the sticker toggle and are fetched by document id, not
        # through their messages: re-request every emoji whose file is missing or was never stored.
        if opts.download_stickers:
            _, emoji_downloaded = resolve_custom_emoji(api_client, fix_handler, check_files=True)
            if emoji_downloaded:
                self.stdout.write(f"\nCustom emoji: {emoji_downloaded} missing file(s) downloaded.")

        # Messages with each media_type but no corresponding record.
        # Each media-type bucket is only scanned when its toggle is on.
        # Album siblings with empty media_type are also enrolled: older crawls
        # only set media_type on the first sibling of a grouped post, so a
        # narrow ``media_type=X`` filter misses every other sibling that
        # actually carries media on Telegram. The per-type download_message_*
        # functions early-return for non-matching media, so over-broad candidate
        # sets are safe — they just cost one extra get_messages batch fetch.
        album_sibling = Q(grouped_id__isnull=False, media_type="")
        needs_pic: set[int] = set()
        if opts.download_images:
            needs_pic = set(
                Message.objects.filter(channel__in=crawl_qs)
                .filter(Q(media_type="photo") | album_sibling)
                .filter(messagepicture__isnull=True)
                .values_list("id", flat=True)
            )
        needs_vid: set[int] = set()
        if opts.download_video:
            needs_vid = set(
                Message.objects.filter(channel__in=crawl_qs)
                .filter(Q(media_type="video") | album_sibling)
                .filter(messagevideo__isnull=True)
                .values_list("id", flat=True)
            )
        needs_aud: set[int] = set()
        if opts.download_audio:
            needs_aud = set(
                Message.objects.filter(channel__in=crawl_qs)
                .filter(Q(media_type="audio") | album_sibling)
                .filter(messageaudio__isnull=True)
                .values_list("id", flat=True)
            )
        needs_sticker: set[int] = set()
        if opts.download_stickers:
            needs_sticker = set(
                Message.objects.filter(channel__in=crawl_qs)
                .filter(Q(media_type="sticker") | album_sibling)
                .filter(messagesticker__isnull=True)
                .values_list("id", flat=True)
            )
        needs_other: set[int] = set()
        if opts.download_other_media:
            needs_other = set(
                Message.objects.filter(channel__in=crawl_qs)
                .filter(Q(media_type="document") | album_sibling)
                .filter(messageothermedia__isnull=True)
                .values_list("id", flat=True)
            )

        # Records that exist but whose file is missing on disk. Use
        # ``values_list`` instead of iterating full ORM instances with
        # ``select_related("message")``: the join wasn't needed (only
        # ``message_id`` was read), the wrapping model + FieldFile objects
        # were allocated per row, and the loop fires a syscall per record
        # — keep the syscall, drop the rest.
        _media_checks = (
            (opts.download_images, MessagePicture, "picture", needs_pic),
            (opts.download_video, MessageVideo, "video", needs_vid),
            (opts.download_audio, MessageAudio, "audio", needs_aud),
            (opts.download_stickers, MessageSticker, "sticker", needs_sticker),
            (opts.download_other_media, MessageOtherMedia, "media_file", needs_other),
        )
        media_root = settings.MEDIA_ROOT
        for enabled, model, file_field, target in _media_checks:
            if not enabled:
                continue
            for msg_id, file_name in model.objects.filter(message__channel__in=crawl_qs).values_list(
                "message_id", file_field
            ):
                if file_name and not os.path.exists(os.path.join(media_root, file_name)):
                    target.add(msg_id)

        all_msg_pks = needs_pic | needs_vid | needs_aud | needs_sticker | needs_other
        if not all_msg_pks:
            self.stdout.write("\nNo missing media found.")
            return

        # Group by channel: channel_pk → [(message_pk, telegram_id, media_type)].
        # ``media_type`` is captured so the inner loop can tell which messages
        # were enrolled via the album-sibling Q (media_type="") and need their
        # discovered type written back; messages with an already-known type
        # are left alone. Chunk the IN clause to stay under SQLite's
        # SQLITE_MAX_VARIABLE_NUMBER (defaults to 999 on older builds), which
        # a single ``pk__in`` over the full set would otherwise blow past.
        channel_to_msgs: dict[int, list[tuple[int, int, str]]] = {}
        all_msg_pks_list = list(all_msg_pks)
        for start in range(0, len(all_msg_pks_list), _PK_BATCH):
            chunk = all_msg_pks_list[start : start + _PK_BATCH]
            for msg_pk, channel_pk, telegram_id, current_media_type in Message.objects.filter(pk__in=chunk).values_list(
                "id", "channel_id", "telegram_id", "media_type"
            ):
                channel_to_msgs.setdefault(channel_pk, []).append((msg_pk, telegram_id, current_media_type))

        n_channels = len(channel_to_msgs)
        n_messages = len(all_msg_pks)
        self.stdout.write(f"\nFixing missing media: {n_messages} message(s) across {n_channels} channel(s)")

        # Retarget the shared printer at the channels-with-missing-media subset
        # so the ``[ch_idx/total]`` prefix lines up with what's actually being
        # processed here. ``_fix_missing_media`` is the last phase that uses
        # the printer in this run, so we don't need to restore the original.
        printer._total = n_channels

        # ``saved_*`` count actual file writes (return value 1 from each
        # download_message_*); ``processed`` counts Telegram messages iterated.
        # Surfacing both makes silent-download failures visible — the old
        # single "downloaded" counter incremented per iteration even when
        # every download returned 0, which made the run *look* successful
        # while writing nothing.
        processed = 0
        skipped = 0
        saved_pic = 0
        saved_vid = 0
        saved_aud = 0
        saved_sticker = 0
        saved_other = 0
        _BATCH = 100
        # Why the pass ended before its last file, when it did: every file left would fail the same way.
        stopped = ""
        failures_in_a_row = 0
        # Pre-fetch every channel we'll iterate so the per-channel loop body
        # doesn't fire one ``Channel.objects.get(pk=…)`` query each turn.
        channels_by_pk: dict[int, Channel] = {c.pk: c for c in Channel.objects.filter(pk__in=channel_to_msgs.keys())}

        def _flush_types(updates: dict[str, list[int]]) -> None:
            """Persist queued ``media_type`` rewrites — one UPDATE per distinct
            type, chunked under SQLite's variable limit — then clear the queue.
            Covers both types discovered on fetched messages and the ``"gone"``
            tag for ids Telegram no longer has, so the album-sibling candidate
            query stops re-flagging them on the next run."""
            for type_str, pks in updates.items():
                for j in range(0, len(pks), _PK_BATCH):
                    Message.objects.filter(pk__in=pks[j : j + _PK_BATCH]).update(media_type=type_str)
            updates.clear()

        for ch_idx, (channel_pk, msg_list) in enumerate(channel_to_msgs.items(), start=1):
            if stopped:
                break
            self._pause.checkpoint()
            channel = channels_by_pk[channel_pk]
            channel_label = f"[id={channel.id}] {channel}"
            telegram_ids = [tid for _, tid, _ in msg_list]
            pk_by_tid: dict[int, int] = {tid: pk for pk, tid, _ in msg_list}
            # Pre-update set of message pks whose media_type was unknown (""):
            # those are the ones enrolled via the album-sibling Q, and the
            # only ones whose stored type we should rewrite. Messages with an
            # already-known type (e.g. "photo" missing only its file) are
            # left intact so a transient download failure doesn't flip the
            # tag to "none".
            unknown_type_pks: set[int] = {pk for pk, _, mt in msg_list if mt == ""}
            type_updates: dict[str, list[int]] = {}
            n = len(telegram_ids)
            ch_processed = 0
            ch_saved_pic = 0
            ch_saved_vid = 0
            ch_saved_aud = 0
            ch_saved_sticker = 0
            ch_saved_other = 0
            printer.status(f"{channel_label} | {n} message(s) with missing media", ch_idx)

            # This channel auto-deletes old messages (TTL) and/or hides pre-join
            # history, so every id at or below ``available_min_id`` is gone from
            # Telegram for good: ``get_messages`` returns ``None`` for each,
            # which the inner loop can only skip — one rate-limited round-trip
            # per 100-id batch that never saves a file (the "processed 0/N,
            # saved 0 so far" churn). Tag the album-sibling ones (media_type="")
            # "gone" so the candidate query drops them next run instead of
            # re-fetching forever, and persist that now (before the possible
            # ``continue``). Already-typed messages are left as-is — the same
            # conservatism as the fetched-message write-back below. If nothing
            # fetchable remains, skip the channel without resolving its entity.
            if channel.available_min_id:
                watermark = channel.available_min_id
                fetchable = [tid for tid in telegram_ids if tid > watermark]
                gone_count = n - len(fetchable)
                if gone_count:
                    gone_pks = [
                        pk_by_tid[t] for t in telegram_ids if t <= watermark and pk_by_tid[t] in unknown_type_pks
                    ]
                    _flush_types({"gone": gone_pks})
                    skipped += gone_count
                    printer.newline()
                    self.stdout.write(
                        self.style.WARNING(
                            f"  {channel_label}: {gone_count} of {n} message(s) at or below "
                            f"available_min_id={watermark} are gone from Telegram — "
                            f"{len(gone_pks)} marked, not retried."
                        )
                    )
                    telegram_ids = fetchable
                    n = len(telegram_ids)
                    if not telegram_ids:
                        continue
            try:
                api_client.wait()
                telegram_entity = api_client.client.get_entity(channel.telegram_id)
            except waits.FLOOD_WAITS as exc:
                printer.newline()
                self.stdout.write(self.style.WARNING(f"Flood wait for {channel}: {exc}"))
                skipped += n
                if not settings.IGNORE_FLOODWAIT:
                    with waits.flood_wait():
                        sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                continue
            except errors.rpcerrorlist.ChannelPrivateError:
                printer.newline()
                self.stdout.write(
                    self.style.WARNING(f"Skipping missing-media fix for {channel}: channel is private or inaccessible")
                )
                skipped += n
                continue
            except ConnectionError as exc:
                if not api_client.reconnect():
                    stopped = f"the connection to Telegram is gone ({exc})"
                    break
                printer.newline()
                self.stdout.write(self.style.WARNING(f"Connection to Telegram lost and made again: {channel} is left"))
                skipped += n
                continue
            except Exception as exc:
                printer.newline()
                self.stdout.write(self.style.WARNING(f"Could not get entity for {channel}: {exc}"))
                logger.exception("fix-missing-media entity lookup failed for %s", channel)
                skipped += n
                continue

            for i in range(0, n, _BATCH):
                batch_tids = telegram_ids[i : i + _BATCH]
                try:
                    api_client.wait()
                    tg_messages = api_client.client.get_messages(telegram_entity, ids=batch_tids)
                except waits.FLOOD_WAITS as exc:
                    printer.newline()
                    self.stdout.write(self.style.WARNING(f"Flood wait fetching messages for {channel}: {exc}"))
                    skipped += len(batch_tids)
                    if not settings.IGNORE_FLOODWAIT:
                        with waits.flood_wait():
                            sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                    continue
                except ConnectionError as exc:
                    if not api_client.reconnect():
                        stopped = f"the connection to Telegram is gone ({exc})"
                        break
                    skipped += len(batch_tids)
                    continue
                except Exception as exc:
                    printer.newline()
                    self.stdout.write(self.style.WARNING(f"Error fetching messages for {channel}: {exc}"))
                    logger.exception("fix-missing-media batch fetch failed for %s", channel)
                    skipped += len(batch_tids)
                    continue

                if not isinstance(tg_messages, list):
                    tg_messages = [tg_messages]

                for position, (tid, tg_msg) in enumerate(zip(batch_tids, tg_messages, strict=False)):
                    if tg_msg is None or not hasattr(tg_msg, "peer_id"):
                        # No usable message at this id any more — auto-deleted by
                        # the channel's TTL, or a MessageEmpty stub. Tag album-
                        # siblings "gone" so they drop out of next run's candidate
                        # query instead of re-churning forever; this is the
                        # deleted case the old code skipped without recording.
                        skipped += 1
                        gone_pk = pk_by_tid.get(tid)
                        if gone_pk in unknown_type_pks:
                            type_updates.setdefault("gone", []).append(gone_pk)
                        continue
                    msg_pk = pk_by_tid.get(tg_msg.id)
                    try:
                        if msg_pk in needs_pic:
                            ch_saved_pic += fix_handler.download_message_picture(tg_msg)
                        if msg_pk in needs_vid:
                            ch_saved_vid += fix_handler.download_message_video(tg_msg)
                        if msg_pk in needs_aud:
                            ch_saved_aud += fix_handler.download_message_audio(tg_msg)
                        if msg_pk in needs_sticker:
                            ch_saved_sticker += fix_handler.download_message_sticker(tg_msg)
                        if msg_pk in needs_other:
                            ch_saved_other += fix_handler.download_message_other_media(tg_msg)
                    except errors.FloodError as exc:
                        if settings.IGNORE_FLOODWAIT:
                            # Until the wait is over Telethon refuses every download itself, without asking
                            # Telegram: no file can be saved, in this channel or the next.
                            stopped = f"Telegram asked to wait before more downloads ({exc})"
                            break
                        # The wait is slept out: the files left in the batch go to the next run, the next
                        # batch is asked for.
                        printer.newline()
                        self.stdout.write(self.style.WARNING(f"Flood wait downloading media for {channel}: {exc}"))
                        skipped += len(batch_tids) - position
                        with waits.flood_wait():
                            sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                        break
                    except ConnectionError as exc:
                        if not api_client.reconnect():
                            stopped = f"the connection to Telegram is gone ({exc})"
                            break
                        # Made again: the files left in the batch go to the next run, the next batch is asked for.
                        skipped += len(batch_tids) - position
                        break
                    except Exception as exc:  # noqa: BLE001 - one file must not abort the run
                        printer.newline()
                        if _db_locked(exc):
                            _recover_db_lock(self.stdout, self.style, action="saving missing media", channel=channel)
                        else:
                            self.stdout.write(
                                self.style.WARNING(f"Error downloading media of message {tid} in {channel}: {exc}")
                            )
                            logger.exception("fix-missing-media download failed for %s, message %s", channel, tid)
                        skipped += 1
                        failures_in_a_row += 1
                        if failures_in_a_row >= _FIX_MEDIA_MAX_FAILURES_IN_A_ROW:
                            stopped = f"{failures_in_a_row} downloads failed one after the other, the last with: {exc}"
                            break
                        continue
                    failures_in_a_row = 0
                    processed += 1
                    ch_processed += 1
                    # Record the discovered media type so the album-sibling Q
                    # stops re-flagging this message on the next run. "none"
                    # marks captions/webpage-only/etc. that Telegram confirms
                    # carry no downloadable media.
                    if msg_pk in unknown_type_pks:
                        discovered = detect_media_type(tg_msg)
                        type_updates.setdefault(discovered, []).append(msg_pk)

                # One status line per ``_BATCH``-message batch keeps the log
                # readable: in the web UI's non-TTY mode ``printer.status`` emits
                # a fresh line every call, so updating per message would flood
                # the log with hundreds of thousands of near-identical rows.
                ch_saved = ch_saved_pic + ch_saved_vid + ch_saved_aud + ch_saved_sticker + ch_saved_other
                printer.status(
                    f"{channel_label} | processed {ch_processed}/{n}, saved {ch_saved} so far",
                    ch_idx,
                )
                if stopped:
                    break

            # Persist queued media_type rewrites — types discovered on fetched
            # messages, plus the "gone" tag for ids Telegram returned as None —
            # so the album-sibling Q stops re-flagging them next run.
            _flush_types(type_updates)

            saved_pic += ch_saved_pic
            saved_vid += ch_saved_vid
            saved_aud += ch_saved_aud
            saved_sticker += ch_saved_sticker
            saved_other += ch_saved_other
            ch_saved_total = ch_saved_pic + ch_saved_vid + ch_saved_aud + ch_saved_sticker + ch_saved_other
            if ch_saved_total < n:
                printer.newline()
                self.stdout.write(
                    f"  {channel_label}: saved {ch_saved_total}/{n} "
                    f"(pic={ch_saved_pic} vid={ch_saved_vid} aud={ch_saved_aud} "
                    f"sticker={ch_saved_sticker} other={ch_saved_other})"
                )
            printer.ensure_newline()

        total_saved = saved_pic + saved_vid + saved_aud + saved_sticker + saved_other
        if stopped:
            skipped = n_messages - processed  # the channels not reached too
            self.stdout.write(
                self.style.WARNING(
                    f"Stopped downloading missing media: {stopped}. The files left are tried on the next run."
                )
            )
        self.stdout.write(
            f"Missing media: {processed} message(s) processed, {total_saved} file(s) saved "
            f"(pic={saved_pic} vid={saved_vid} aud={saved_aud} sticker={saved_sticker} "
            f"other={saved_other}), {skipped} skipped."
        )

    def _resolve_options(self, options: dict[str, Any]) -> CrawlOptions:

        def _parse_date(raw: str | None, flag: str) -> datetime.date | None:
            if raw is None:
                return None
            if not _DATE_RE.match(raw):
                raise CommandError(f"{flag}: expected YYYY-MM-DD, got {raw!r}")
            return datetime.date.fromisoformat(raw)

        channel_types_raw = options["channel_types"]
        # No --channel-types resolves to the built-in default rather than an empty list,
        # which channel_type_filter([]) would match against nothing — an explicitly
        # requested phase (e.g. --get-new-messages) would silently select zero channels.
        # structural_analysis resolves this flag the same way.
        channel_types = (
            [s.strip().upper() for s in channel_types_raw.split(",") if s.strip()]
            if channel_types_raw is not None
            else list(settings.DEFAULT_CHANNEL_TYPES)
        )
        invalid_channel_types = [t for t in channel_types if t not in VALID_CHANNEL_TYPES]
        if invalid_channel_types:
            raise CommandError(
                f"Invalid --channel-types value(s): {invalid_channel_types!r}. Choose from {sorted(VALID_CHANNEL_TYPES)}."
            )
        try:
            filter_labels = Label.parse_filter_labels(options.get("filter_labels"))
        except ValueError as e:
            raise CommandError(str(e)) from e

        # Every toggle uses BooleanOptionalAction (default=None). A bare
        # `python manage.py crawl_channels` (no flags) must do nothing —
        # the panel-driven Operations runs are unaffected because the panel
        # emits explicit --<flag> / --no-<flag> for every checkbox. The CLI
        # therefore no longer consults settings.* for toggle fallbacks: missing
        # flags resolve to False (--channel-types is scope, not a toggle — it
        # falls back to DEFAULT_CHANNEL_TYPES above).
        def _resolve_optional_bool(option_value: bool | None, default: bool = False) -> bool:
            return option_value if option_value is not None else default

        # Like --channel-types, --download-timeout is tuning rather than a toggle,
        # so it keeps a config-derived fallback (.env's TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT).
        download_timeout = options["download_timeout"]
        if download_timeout is None:
            download_timeout = settings.TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT
        if download_timeout < 0:
            raise CommandError("--download-timeout must be zero (no limit) or a positive number of seconds.")

        # Tuning too: a bare --environment reaches [environment].depth hops (1 by default).
        environment_depth = options.get("environment_depth")
        if environment_depth is None:
            environment_depth = settings.CRAWL_ENVIRONMENT_DEPTH
        if environment_depth < 1:
            raise CommandError("--environment-depth must be a positive number of citation hops.")

        retry_lost_messages = _resolve_optional_bool(options["retry_lost_messages"])
        search_wayback = _resolve_optional_bool(options.get("search_wayback"))
        if search_wayback and not retry_lost_messages:
            raise CommandError(
                "--search-wayback needs --retry-lost-messages: the archive is asked for what Telegram does not return."
            )

        return CrawlOptions(
            get_channels_info=_resolve_optional_bool(options["get_channels_info"]),
            update_type_excluded_info=_resolve_optional_bool(options["update_type_excluded_info"]),
            mine_about_texts=_resolve_optional_bool(options["mine_about_texts"]),
            fetch_recommended=_resolve_optional_bool(options["fetch_recommended"]),
            retry_lost_and_private=_resolve_optional_bool(options["retry_lost_and_private"]),
            get_new_messages=_resolve_optional_bool(options["get_new_messages"]),
            fetch_replies=_resolve_optional_bool(options["fetch_replies"]),
            do_refresh=_resolve_optional_bool(options["refresh_messages_stats"]),
            refresh_limit=options["refresh_limit"],
            refresh_from=_parse_date(options.get("refresh_from"), "--refresh-from"),
            refresh_to=_parse_date(options.get("refresh_to"), "--refresh-to"),
            fix_holes=_resolve_optional_bool(options["fix_holes"]),
            fix_missing_media=_resolve_optional_bool(options["fix_missing_media"]),
            retry_lost_messages=retry_lost_messages,
            search_wayback=search_wayback,
            retry_references=_resolve_optional_bool(options["retry_references"]),
            force_retry=_resolve_optional_bool(options["force_retry_unresolved_references"]),
            download_images=_resolve_optional_bool(options["download_images"]),
            download_video=_resolve_optional_bool(options["download_video"]),
            download_audio=_resolve_optional_bool(options["download_audio"]),
            download_stickers=_resolve_optional_bool(options["download_stickers"]),
            download_other_media=_resolve_optional_bool(options["download_other_media"]),
            download_timeout=download_timeout,
            in_degrees=_resolve_optional_bool(options["in_degrees"]),
            out_degrees=_resolve_optional_bool(options["out_degrees"]),
            environment=_resolve_optional_bool(options.get("environment")),
            environment_depth=environment_depth,
            environment_download_images=_resolve_optional_bool(options.get("environment_download_images")),
            environment_download_video=_resolve_optional_bool(options.get("environment_download_video")),
            environment_download_audio=_resolve_optional_bool(options.get("environment_download_audio")),
            environment_download_stickers=_resolve_optional_bool(options.get("environment_download_stickers")),
            environment_download_other_media=_resolve_optional_bool(options.get("environment_download_other_media")),
            ids_str=options["ids"],
            channel_types=channel_types,
            filter_labels=filter_labels,
            hash_images=_resolve_optional_bool(options.get("hash_images")),
            index_domains=_resolve_optional_bool(options.get("index_domains")),
        )

    @staticmethod
    def _environment_window(scope_qs: Any) -> tuple[datetime.date | None, datetime.date | None]:
        """The date window the environment pass stores messages for: the span of the scope's in-target periods.

        Earliest period start to latest period end over the in-scope channels; a period
        open on either side leaves that side of the window open. ``(None, None)`` — no
        bound at all — when the scope holds no in-target period (a to_inspect-only scope).
        """
        agg = ChannelLabel.objects.filter(channel__in=scope_qs, label__is_in_target=True).aggregate(
            earliest_start=Min("start"),
            latest_end=Max("end"),
            open_start=Count("pk", filter=Q(start__isnull=True)),
            open_end=Count("pk", filter=Q(end__isnull=True)),
        )
        start = None if agg["open_start"] else agg["earliest_start"]
        end = None if agg["open_end"] else agg["latest_end"]
        return start, end

    @staticmethod
    def _environment_candidates(
        seeds: Any,
        visited: set[int],
        opts: CrawlOptions,
        window: tuple[datetime.date | None, datetime.date | None] = (None, None),
    ) -> list[Channel]:
        """Channels cited by ``seeds`` that the crawl has not reached yet, ordered by pk.

        ``seeds`` is either the in-scope channel queryset (level 1 — only citations dated
        inside in-target periods count, the graph's own edge chokepoint) or a list of
        environment channel pks (deeper levels — only citations dated inside ``window``,
        the environment window of ``_environment_window``, count: the seeds' stored
        messages may reach past it, when an earlier run had a wider window or the channel
        was once to_inspect and stored its whole history). Window bounds are inclusive
        local dates, the pipeline's ``make_date_q`` semantics; ``(None, None)`` is
        unbounded. A citation is a forward (``forwarded_from``) or a mention (``references``) in
        a non-lost message. Leaves out everything in ``visited`` (the scope plus earlier
        levels), channels ever in target or marked to_inspect (they belong to the scope
        whatever this run's filters), user accounts, and — unless --retry-lost-and-private
        — lost/private ones; --channel-types applies as it does to the scope.
        """
        forwards = Message.objects.alive().filter(forwarded_from__isnull=False)
        references = Message.references.through.objects.filter(message__is_lost=False)
        cited: set[int] = set()
        if isinstance(seeds, list):
            window_start, window_end = window
            in_window = make_date_q(window_start, window_end)
            in_window_refs = make_date_q(window_start, window_end, field="message__date")
            for i in range(0, len(seeds), _PK_BATCH):
                chunk = seeds[i : i + _PK_BATCH]
                cited.update(
                    forwards.filter(in_window, channel_id__in=chunk)
                    .values_list("forwarded_from_id", flat=True)
                    .distinct()
                )
                cited.update(
                    references.filter(in_window_refs, message__channel_id__in=chunk)
                    .values_list("channel_id", flat=True)
                    .distinct()
                )
        else:
            cited.update(
                forwards.filter(channel_cutoff_q(), channel__in=seeds)
                .values_list("forwarded_from_id", flat=True)
                .distinct()
            )
            cited.update(
                references.filter(channel_cutoff_q("message__channel", "message__date"), message__channel__in=seeds)
                .values_list("channel_id", flat=True)
                .distinct()
            )
        new_pks = sorted(cited - visited)
        found: list[Channel] = []
        for i in range(0, len(new_pks), _PK_BATCH):
            qs = (
                Channel.objects.filter(pk__in=new_pks[i : i + _PK_BATCH])
                .filter(channel_type_filter(opts.channel_types))
                .exclude(ever_in_target_q())
                .exclude(to_inspect=True)
                .exclude(is_user_account=True)
            )
            if not opts.retry_lost_and_private:
                qs = qs.exclude(is_lost=True).exclude(is_private=True)
            found.extend(qs.order_by("pk"))
        return found

    def _crawl_environment(
        self,
        scope_qs: Any,
        api_client: TelegramAPIClient,
        reference_resolver: ReferenceResolver,
        download_temp_dir: str,
        opts: CrawlOptions,
        *,
        fix_holes: bool,
    ) -> None:
        """Crawl the out-of-scope channels within ``opts.environment_depth`` citation hops of the scope.

        Level 1 is every channel the in-scope channels cite; level k+1 is every channel the
        level-k channels cite in their in-window messages — so a deeper level can only be
        discovered once the previous one has been crawled. Each channel gets its details and
        profile picture, the messages dated inside the scope's in-target window (see
        ``_environment_window``) with the environment media types, and — when --fix-holes is
        on — its message holes filled. A channel whose crawl went through and which proved a
        live channel (not lost, private or a user account) is *reached*: it is stamped with
        the smallest citation distance seen so far (``Channel.environment_depth``), which also
        keeps its messages across ``purge_out_of_target_messages``, and seeds the next level.
        A channel that failed (flood wait, error, database lock) is skipped and retried on
        the next run.
        """
        from webapp.scoring import recompute_channel

        env_media_handler = MediaHandler(
            api_client,
            download_temp_dir=download_temp_dir,
            download_images=opts.environment_download_images,
            download_video=opts.environment_download_video,
            download_audio=opts.environment_download_audio,
            download_stickers=opts.environment_download_stickers,
            download_other_media=opts.environment_download_other_media,
            download_timeout=opts.download_timeout,
        )
        crawler = ChannelCrawler(api_client, env_media_handler, reference_resolver)

        window = self._environment_window(scope_qs)
        window_label = f"{window[0].isoformat() if window[0] else '…'} → {window[1].isoformat() if window[1] else '…'}"
        depth = opts.environment_depth
        self.stdout.write(
            f"\nEnvironment: up to {depth} citation hop(s) from {scope_qs.count()} in-scope channel(s), "
            f"messages dated {window_label}"
        )
        self.stdout.flush()

        visited: set[int] = set(scope_qs.values_list("pk", flat=True))
        seeds: Any = scope_qs
        crawled = 0
        levels_reached = 0
        for level in range(1, depth + 1):
            candidates = self._environment_candidates(seeds, visited, opts, window)
            if not candidates:
                self.stdout.write(f"Environment level {level}/{depth}: no new channels.")
                break
            visited.update(channel.pk for channel in candidates)
            total = len(candidates)
            printer = ProgressPrinter(self.stdout, total)
            printer.announce(f"\nEnvironment level {level}/{depth}: {total} channel(s)")
            # The channels this level actually reached: crawled without error and still a
            # live channel. Only they are stamped, and only their messages seed the next level.
            reached: list[int] = []
            for index, channel in enumerate(candidates, start=1):
                self._checkpoint()
                crawl_ok = False
                with per_channel_step(
                    self.stdout, self.style, printer, action="crawling environment channel", channel=channel
                ):
                    crawler.get_channel(
                        channel.telegram_id,
                        fix_holes=fix_holes,
                        update_info=True,
                        message_window=window,
                        status_callback=lambda message, idx=index, pr=printer: pr.status(message, idx),
                    )
                    crawl_ok = True
                self._resolve_pending_forwards_for_channel(channel, crawler, index, printer)
                if crawl_ok and self._stamp_environment_depth(channel, level, printer):
                    reached.append(channel.pk)
                try:
                    recompute_channel(channel.pk)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not refresh interest scores for %s: %s", channel, exc)
            printer.newline()
            crawled += len(reached)
            if reached:
                levels_reached = level
            seeds = reached
        self.stdout.write(f"Environment: {crawled} channel(s) crawled across {levels_reached} level(s).")

    def _stamp_environment_depth(self, channel: Channel, level: int, printer: ProgressPrinter) -> bool:
        """Record ``level`` as ``channel``'s environment distance after a successful crawl; True if it counts.

        ``get_channel`` returns normally for a channel it finds lost, private or a user
        account (flagging it so), hence the flags are re-read from the database: such a
        channel is no environment node — the graph keeps it a dead leaf — and must not
        raise the deepest registered level either. The smallest distance seen is kept. A
        lock held by another writer skips the stamp for this channel only (returns False).
        """
        counts = False
        with per_channel_step(
            self.stdout,
            self.style,
            printer,
            action="recording the environment depth",
            channel=channel,
            ensure_newline_on_success=False,
        ):
            live = Channel.objects.filter(pk=channel.pk, is_lost=False, is_private=False, is_user_account=False)
            if live.exists():
                live.filter(Q(environment_depth__isnull=True) | Q(environment_depth__gt=level)).update(
                    environment_depth=level
                )
                counts = True
        return counts

    def _build_crawl_qs(self, opts: CrawlOptions) -> Any:
        """Channels included in this crawl: channels ever in-target, plus to_inspect candidates."""
        qs = Channel.objects.filter(ever_in_target_q() | Q(to_inspect=True)).filter(
            channel_type_filter(opts.channel_types)
        )
        if not opts.retry_lost_and_private:
            qs = qs.exclude(is_lost=True).exclude(is_private=True)
        if opts.filter_labels:
            # Container-label scope: only channels holding a label assigned under the
            # selection (same children-only semantics as structural_analysis).
            under_selection = ChannelLabel.objects.filter(
                channel=OuterRef("pk"), label__parent_links__parent_id__in=opts.filter_labels
            )
            qs = qs.filter(Exists(under_selection))
        return qs

    @contextmanager
    def _connect_telegram(self) -> Iterator[Any]:
        """Open a Telethon ``TelegramClient`` configured from settings, then close it."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        # Telethon's internal auto-reconnect spawns fresh Connection._send_loop /
        # _recv_loop tasks and abandons the old ones. When GC later collects a
        # superseded connection it surfaces as TWO independent artefacts, each
        # pure noise (the loops were replaced on purpose) yet each able to land
        # mid-line in the crawl progress log:
        #
        #   1. the abandoned *Task* is still pending → asyncio calls the loop's
        #      exception handler with "Task was destroyed but it is pending!";
        #   2. the loop *coroutine*, suspended inside an ``await`` in its
        #      except/finally path, has GeneratorExit thrown into it and
        #      re-yields while unwinding → CPython reports "coroutine ignored
        #      GeneratorExit" through ``sys.unraisablehook`` straight to stderr.
        #
        # (1) is silenced by the exception handler below; (2) bypasses both
        # logging and that handler, so it needs the unraisable-hook filter.
        # Each forwards anything it does not recognise to its default.
        def _suppress_destroyed_pending(loop_arg: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
            if "was destroyed but it is pending" in context.get("message", ""):
                return
            loop_arg.default_exception_handler(context)

        loop.set_exception_handler(_suppress_destroyed_pending)

        previous_unraisable_hook = sys.unraisablehook
        sys.unraisablehook = _make_telethon_unraisable_filter(previous_unraisable_hook)

        try:
            self.stdout.write("Connecting to Telegram…", ending="")
            self.stdout.flush()
            # Every Telethon call runs this loop until it is answered: the time spent in it is the time
            # spent waiting for Telegram (crawler.waits).
            with (
                waits.watching(loop),
                TelegramClient(
                    settings.TELEGRAM_SESSION_NAME,
                    settings.TELEGRAM_API_ID,
                    settings.TELEGRAM_API_HASH,
                    connection_retries=settings.TELEGRAM_CONNECTION_RETRIES,
                    retry_delay=settings.TELEGRAM_RETRY_DELAY,
                    flood_sleep_threshold=settings.TELEGRAM_FLOOD_SLEEP_THRESHOLD,
                ).start(phone=settings.TELEGRAM_PHONE_NUMBER) as client,
            ):
                self.stdout.write(" done")
                # A pause disconnects (closing the session file too) and reconnects on resume.
                with self._pause.holding(client.disconnect, client.connect, label="the Telegram connection"):
                    yield client
        finally:
            # Cancel any tasks still pending after disconnect — typically the
            # leftover send/recv loops from the last reconnect — and let them
            # finish unwinding before closing the loop. Without this drain,
            # those tasks would be GC'd later, sometimes mid-print, and emit
            # "Exception ignored in: <coroutine ...>" tracebacks on stderr.
            # (Loops abandoned *during* the crawl are GC'd as bare coroutines
            # before this drain runs; those are filtered by the sys.unraisablehook
            # installed in settings.)
            pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                try:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                except Exception:
                    pass
            loop.close()
            asyncio.set_event_loop(None)
            # Finalise any connection coroutines the reconnect logic abandoned
            # now, while the filter is still installed, so their GeneratorExit
            # unwinding is swallowed here rather than leaking to stderr at
            # interpreter shutdown. Then restore the prior hook.
            gc.collect()
            sys.unraisablehook = previous_unraisable_hook

    def _refresh_query_planner_stats(self) -> None:
        """Keep the SQLite query planner's statistics current after a crawl.

        Each crawl grows ``webapp_message`` (and the channel / label tables)
        substantially. With stale or missing ``sqlite_stat1`` the planner
        mis-plans the home page's album-tail ``EXISTS`` subquery into a per-row
        whole-channel scan, turning a sub-second page load into a multi-minute
        one. ``PRAGMA optimize`` paired with a bounded ``analysis_limit`` is the
        SQLite-recommended lightweight refresh — it samples only the indexes
        that have changed enough to matter, so it stays fast on a
        multi-million-row table. A no-op on other backends (PostgreSQL keeps its
        own statistics current via autovacuum / autoanalyze). Never allowed to
        fail the crawl: a stats refresh is best-effort housekeeping.
        """
        from django.db import connection

        if connection.vendor != "sqlite":
            return
        try:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA analysis_limit=400")
                cursor.execute("PRAGMA optimize")
        except Exception as exc:  # pragma: no cover - housekeeping must not break a crawl
            self.stdout.write(self.style.WARNING(f"Query-planner stats refresh skipped: {exc}"))

    def _sync_message_tags(self) -> None:
        """Catch up message tags for anything the per-message linking missed.

        A tag put on a post reaches the original and every share of it
        (``webapp.models.tag_models``). The crawler links each message to its
        post's tags as it stores it; this end-of-crawl pass is the safety net,
        for a post tagged in the web UI while the crawler was storing its shares.
        Never allowed to fail the crawl: the next run catches up.
        """
        from webapp.models.tag_models import sync_tag_members

        try:
            added = sync_tag_members()
        except Exception as exc:  # pragma: no cover - housekeeping must not break a crawl
            self.stdout.write(self.style.WARNING(f"Message-tag sync skipped: {exc}"))
            return
        if added:
            self.stdout.write(f"Message tags: linked {added} more message(s) to their post's tags.")

    def handle(self, *args: Any, **options: Any) -> None:
        # An abort from the Operations panel (SIGTERM) unwinds like Ctrl-C: the temporary download
        # directory goes, the Telegram client disconnects, an interrupted walk keeps its finished days.
        # The download directory is locked as in use while the run lives (Maintenance → tmp/ reads it).
        with sigterm_exits(), crawl_download_dir() as download_temp_dir:
            self._pause = PauseGate.from_env(stdout=self.stdout, style=self.style)
            self._download_temp_dir = download_temp_dir
            waits.start()
            try:
                self._handle(*args, **options)
            finally:
                # However the run ends: a home page opened meanwhile cached the cards of a crawl half done.
                invalidate_home_summary_cache()
                # A crawl mostly waits, and this says on what (crawler.waits).
                line = waits.report(paused=self._pause.paused_seconds)
                if line:
                    self.stdout.write(line)

    def _handle(self, *args: Any, **options: Any) -> None:

        # The home-page ecosystem summary is cached for an hour; drop it now so newly crawled
        # data shows up on the next page hit, and once more when the run ends (handle).
        invalidate_home_summary_cache()

        opts = self._resolve_options(options)
        crawl_qs = self._build_crawl_qs(opts)
        self._wayback = wayback.Wayback() if opts.search_wayback else None
        self._wayback_posts = wayback.Found()

        # Locals kept for backward-compatibility with the rest of the (still-inlined)
        # crawl pipeline. Once that is split into per-phase helpers these can go.
        get_channels_info = opts.get_channels_info
        mine_about_texts = opts.mine_about_texts
        fetch_recommended = opts.fetch_recommended
        get_new_messages = opts.get_new_messages
        fetch_replies = opts.fetch_replies
        do_refresh = opts.do_refresh
        refresh_limit = opts.refresh_limit
        refresh_from = opts.refresh_from
        refresh_to = opts.refresh_to
        fix_holes = opts.fix_holes
        fix_missing_media = opts.fix_missing_media
        retry_lost_messages = opts.retry_lost_messages
        retry_references = opts.retry_references
        force_retry = opts.force_retry
        in_degrees = opts.in_degrees
        out_degrees = opts.out_degrees
        ids_str = opts.ids_str
        channel_types = opts.channel_types

        download_temp_dir = self._download_temp_dir

        warning_handler: StyledWarningLogHandler | None = None
        telegram_lost = ""
        try:
            if opts.need_client:
                with self._connect_telegram() as client:
                    api_client = TelegramAPIClient(client)
                    self._api_client = api_client
                    media_handler = MediaHandler(
                        api_client,
                        download_temp_dir=download_temp_dir,
                        download_images=opts.download_images,
                        download_video=opts.download_video,
                        download_audio=opts.download_audio,
                        download_stickers=opts.download_stickers,
                        download_other_media=opts.download_other_media,
                        download_timeout=opts.download_timeout,
                    )
                    reference_resolver = ReferenceResolver(api_client)
                    crawler = ChannelCrawler(api_client, media_handler, reference_resolver)

                    channels = crawl_qs.order_by("-id")
                    if ids_str:
                        try:
                            channels = channels.filter(parse_id_ranges(ids_str))
                        except ValueError as exc:
                            raise CommandError(f"Invalid --ids value: {exc}") from exc
                    total_channels = channels.count()
                    printer = ProgressPrinter(self.stdout, total_channels)
                    warning_handler = StyledWarningLogHandler(self.style, printer.ensure_newline)
                    logging.getLogger().addHandler(warning_handler)

                    # ── CHANNELS LOOP ──────────────────────────────────────────
                    if get_channels_info or mine_about_texts or fetch_recommended:
                        if get_channels_info:
                            for index, channel in enumerate(_iter_channels(channels, self._checkpoint), start=1):
                                self._refresh_channel_info_for_channel(channel, crawler, index, printer)
                            printer.newline()

                        if get_channels_info and opts.update_type_excluded_info:
                            all_in_target_base = (
                                Channel.objects.filter(ever_in_target_q())
                                .exclude(is_lost=True)
                                .exclude(is_private=True)
                            )
                            excluded_by_type = all_in_target_base.exclude(channel_type_filter(channel_types)).order_by(
                                "-id"
                            )
                            if opts.filter_labels:
                                excluded_by_type = excluded_by_type.filter(
                                    Exists(
                                        ChannelLabel.objects.filter(
                                            channel=OuterRef("pk"),
                                            label__parent_links__parent_id__in=opts.filter_labels,
                                        )
                                    )
                                )
                            if ids_str:
                                excluded_by_type = excluded_by_type.filter(parse_id_ranges(ids_str))
                            n_excluded = excluded_by_type.count()
                            if n_excluded:
                                printer.announce(f"\nUpdating metadata for {n_excluded} type-excluded channel(s)")
                                for i, meta_ch in enumerate(
                                    _iter_channels(excluded_by_type, self._checkpoint), start=1
                                ):
                                    printer.progress(f"Metadata [{i}/{n_excluded}] {meta_ch}")
                                    try:
                                        ch_obj, tg_ch, status = crawler.resolve_channel_or_classify(meta_ch.telegram_id)
                                    except waits.FLOOD_WAITS as flood_err:
                                        self.stdout.write("", ending="\n")
                                        self.stdout.write(self.style.WARNING(f"Flood wait for {meta_ch}: {flood_err}"))
                                        if not settings.IGNORE_FLOODWAIT:
                                            with waits.flood_wait():
                                                sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                                        continue
                                    except Exception as resolve_err:
                                        logger.warning("Could not resolve entity for %s: %s", meta_ch, resolve_err)
                                        continue
                                    if status == "private":
                                        history.mark_unreachable(Channel.objects.filter(pk=meta_ch.pk), history.PRIVATE)
                                        continue
                                    if status == "lost":
                                        history.mark_unreachable(Channel.objects.filter(pk=meta_ch.pk), history.LOST)
                                        continue
                                    if status == "user_account":
                                        Channel.objects.filter(pk=meta_ch.pk).update(**user_account_fields(tg_ch))
                                        continue
                                    try:
                                        crawler.media_handler.download_profile_picture(tg_ch)
                                    except waits.FLOOD_WAITS as pic_err:
                                        logger.warning(
                                            "Flood wait downloading the profile picture for %s: %s", meta_ch, pic_err
                                        )
                                        if not settings.IGNORE_FLOODWAIT:
                                            with waits.flood_wait():
                                                sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                                    except Exception as pic_err:
                                        logger.warning(
                                            "Could not download the profile picture for %s: %s", meta_ch, pic_err
                                        )
                                    try:
                                        crawler.set_more_channel_details(ch_obj, tg_ch)
                                    except Exception as detail_err:
                                        logger.warning("Could not fetch full details for %s: %s", meta_ch, detail_err)
                                self.stdout.write("", ending="\n")

                        if mine_about_texts:
                            about_refs: set[str] = set()
                            # Scan every channel's about text (per the flag's help/discovery purpose),
                            # not just the crawl-scoped subset — references in GROUP/USER/out-of-scope
                            # channels' descriptions would otherwise be missed.
                            for about_text in Channel.objects.exclude(about="").values_list("about", flat=True):
                                about_refs.update(extract_text_references(about_text))
                            if about_refs:
                                known_lower = {
                                    handle
                                    for username, extra in Channel.objects.with_a_handle().values_list(
                                        "username", "extra_usernames"
                                    )
                                    for handle in Channel.handles_of(username, extra)
                                }
                                new_about_refs = sorted(about_refs - known_lower)
                                if new_about_refs:
                                    n_about = len(new_about_refs)
                                    printer.announce(f"\nFetching {n_about} channels referenced in about texts")
                                    fetched_about = 0
                                    for i, ref in enumerate(new_about_refs, start=1):
                                        self._checkpoint()
                                        printer.progress(f"About texts [{i}/{n_about}] {ref}")
                                        try:
                                            ch_ref, _ = crawler.get_basic_channel(ref)
                                            if ch_ref:
                                                fetched_about += 1
                                        except waits.FLOOD_WAITS as exc:
                                            self.stdout.write("", ending="\n")
                                            self.stdout.write(
                                                self.style.WARNING(f"Flood wait while fetching about references: {exc}")
                                            )
                                            if not settings.IGNORE_FLOODWAIT:
                                                with waits.flood_wait():
                                                    sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                                            break
                                        except ValueError:
                                            pass
                                        except Exception as exc:
                                            logger.warning("Error fetching about reference %s: %s", ref, exc)
                                    self.stdout.write("", ending="\n")
                                    self.stdout.write(f"About texts: {fetched_about}/{n_about} new channels fetched.")
                                else:
                                    self.stdout.write("\nAbout texts: all referenced channels already in DB.")

                        if fetch_recommended:
                            # GetChannelRecommendationsRequest only works on broadcast channels.
                            in_target_channels = [
                                ch for ch in channels if not (ch.is_user_account or ch.megagroup or ch.gigagroup)
                            ]
                            n_rec = len(in_target_channels)
                            printer.announce(f"\nFetching recommended channels for {n_rec} in-target channels")
                            rec_total = 0
                            rec_new = 0
                            for i, ch_rec in enumerate(in_target_channels, start=1):
                                self._checkpoint()
                                printer.progress(f"Recommended channels [{i}/{n_rec}] {ch_rec}")
                                try:
                                    found, new = crawler.get_recommended_channels(ch_rec)
                                    rec_total += found
                                    rec_new += new
                                except waits.FLOOD_WAITS as exc:
                                    self.stdout.write("", ending="\n")
                                    self.stdout.write(
                                        self.style.WARNING(f"Flood wait while fetching recommended channels: {exc}")
                                    )
                                    if not settings.IGNORE_FLOODWAIT:
                                        with waits.flood_wait():
                                            sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                                    break
                                except Exception as exc:
                                    logger.warning("Error fetching recommended channels for %s: %s", ch_rec, exc)
                            self.stdout.write("", ending="\n")
                            self.stdout.write(f"Recommended channels: {rec_total} found, {rec_new} new.")

                    # ── MESSAGES LOOP ──────────────────────────────────────────
                    if (
                        get_new_messages
                        or do_refresh
                        or fix_holes
                        or fix_missing_media
                        or retry_lost_messages
                        or retry_references
                        or fetch_replies
                    ):
                        # The per-channel loop only fires for operations that
                        # touch each channel directly. retry_references and
                        # fix_missing_media handle channel iteration themselves;
                        # without this guard, running either of them alone would
                        # silently fetch every channel before the real work
                        # started, looking like the program had hung.
                        per_channel_ops = (
                            get_new_messages or do_refresh or fix_holes or retry_lost_messages or fetch_replies
                        )
                        if per_channel_ops:
                            for index, channel in enumerate(_iter_channels(channels, self._checkpoint), start=1):
                                pre_crawl_max_id = 0

                                if get_new_messages:
                                    try:
                                        pre_crawl_max_id = crawler.get_channel(
                                            channel.telegram_id,
                                            fix_holes=fix_holes,
                                            update_info=False,
                                            status_callback=lambda message, idx=index: printer.status(message, idx),
                                        )
                                    except waits.FLOOD_WAITS as error:
                                        printer.newline()
                                        self.stdout.write(
                                            self.style.WARNING(
                                                f"Skipping channel {channel.telegram_id} due to flood wait: {error}"
                                            )
                                        )
                                        if not settings.IGNORE_FLOODWAIT:
                                            with waits.flood_wait():
                                                sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                                        continue
                                    except Exception as error:  # noqa: BLE001 — one bad channel must not abort the run
                                        printer.newline()
                                        if _db_locked(error):
                                            _recover_db_lock(
                                                self.stdout, self.style, action="crawling messages", channel=channel
                                            )
                                        else:
                                            self.stdout.write(
                                                self.style.WARNING(
                                                    f"Error crawling channel {channel.telegram_id}: {error}"
                                                )
                                            )
                                            logger.exception(
                                                "get-new-messages failed for channel %s", channel.telegram_id
                                            )
                                        continue
                                    finally:
                                        self._resolve_pending_forwards_for_channel(channel, crawler, index, printer)
                                    printer.ensure_newline()
                                    if fetch_replies:
                                        # The posts never asked, not those above the newest one stored before:
                                        # a walk also stores older posts (a label period moved earlier, a run
                                        # that was interrupted). Of the older ones, those a page reads: alive,
                                        # inside the in-target periods. A refresh in the same run asks again for
                                        # every post up to pre_crawl_max_id, so only the ones above it are left.
                                        new_min = pre_crawl_max_id + 1 if do_refresh and pre_crawl_max_id else None
                                        self._fetch_replies_for_channel(
                                            channel,
                                            crawler,
                                            index,
                                            printer,
                                            min_telegram_id=new_min,
                                            only_unfetched=True,
                                            new_above=pre_crawl_max_id or 0,
                                        )
                                elif fix_holes:
                                    self._fix_holes_for_channel(channel, crawler, index, printer)

                                if do_refresh:
                                    self._refresh_channel(
                                        channel,
                                        crawler,
                                        index,
                                        total_channels,
                                        refresh_limit,
                                        refresh_from,
                                        refresh_to,
                                        pre_crawl_max_id,
                                        printer,
                                    )
                                    # Replies for the refreshed (pre-existing) posts. With
                                    # --get-new-messages in the same run the new-message branch
                                    # above covered ids > pre_crawl_max_id, so cap at that id;
                                    # in a refresh-only run pre_crawl_max_id is still 0 and no
                                    # cap applies (passing 0 would match no parent at all).
                                    if fetch_replies and not (get_new_messages and pre_crawl_max_id == 0):
                                        self._fetch_replies_for_channel(
                                            channel,
                                            crawler,
                                            index,
                                            printer,
                                            max_telegram_id=pre_crawl_max_id or None,
                                        )

                                # Standalone reply fetch: when --fetch-replies is requested on its
                                # own (no get-new-messages/refresh pass to piggyback on), fetch
                                # replies across all of the channel's existing parent messages.
                                if fetch_replies and not (get_new_messages or do_refresh):
                                    self._fetch_replies_for_channel(channel, crawler, index, printer)

                                if retry_lost_messages:
                                    self._retry_lost_for_channel(channel, crawler, index, total_channels, printer)
                                    if opts.search_wayback:
                                        self._search_wayback_for_channel(channel, index, total_channels, printer)

                                # Refresh per-channel interest scores once the
                                # channel's messages have been updated (Suh 2010 /
                                # Cha 2010 weighted z-scores).  Channel-level
                                # recompute is O(N_messages) and trivially cheap
                                # compared to a network round-trip.
                                if get_new_messages or do_refresh or fix_holes:
                                    try:
                                        from webapp.scoring import recompute_channel

                                        recompute_channel(channel.pk)
                                    except Exception as exc:  # noqa: BLE001
                                        logger.warning("Could not refresh interest scores for %s: %s", channel, exc)

                            printer.newline()
                            self._resolve_custom_emoji(crawler)
                            if opts.search_wayback:
                                self._search_wayback_for_lost_channels(opts, printer)

                        if retry_references:
                            # Streams the messages from an open cursor: pausable before, not during.
                            self._checkpoint()
                            if force_retry:
                                n_missing = Message.objects.exclude(missing_references="").count()
                            else:
                                n_missing = Message.objects.filter(
                                    missing_references__regex=r"(^|[|])[^" + DEAD_PREFIX + r"]"
                                ).count()
                            if n_missing == 0:
                                self.stdout.write("\nNo unresolved message references to retry.")
                            else:
                                _ref_len = [0]

                                def _ref_progress(progress: str) -> None:
                                    line = printer._fit(f"Retrying unresolved message references [{progress}]")
                                    if printer._is_tty:
                                        padding = " " * max(0, _ref_len[0] - len(line))
                                        self.stdout.write(f"\r{line}{padding}", ending="")
                                        self.stdout.flush()
                                        _ref_len[0] = len(line)
                                    else:
                                        # In non-TTY mode (web log), throttle to every 100th
                                        # message + the final tick. The format is "N/M" but
                                        # an unexpected progress string shouldn't crash the
                                        # whole retry pass — fall back to emitting the line
                                        # unthrottled if either side fails to parse.
                                        done_str, _, total_str = progress.partition("/")
                                        try:
                                            should_emit = done_str == total_str or int(done_str) % 100 == 0
                                        except ValueError:
                                            should_emit = True
                                        if should_emit:
                                            self.stdout.write(line, ending="\n")
                                            self.stdout.flush()

                                self.stdout.write(f"\nRetrying {n_missing} unresolved message references", ending="")
                                self.stdout.flush()
                                try:
                                    crawler.get_missing_references(
                                        status_callback=_ref_progress, force_retry=force_retry, channel_qs=channels
                                    )
                                except Exception as error:  # noqa: BLE001 - the passes after this one still run
                                    self.stdout.write("", ending="\n")
                                    self.stdout.write(
                                        self.style.WARNING(
                                            f"Stopped retrying message references: {error}. "
                                            "The ones left are retried on the next run."
                                        )
                                    )
                                    if _db_locked(error):
                                        if not connection.in_atomic_block:
                                            connection.close()
                                    else:
                                        logger.exception("retry-references failed")
                                self.stdout.write("", ending="\n")

                        if fix_missing_media:
                            self._fix_missing_media(channels, api_client, download_temp_dir, printer, opts)

                    # ── ENVIRONMENT ────────────────────────────────────────────
                    # After the messages loop, so the citations this run just resolved seed it.
                    if opts.environment:
                        self._checkpoint()
                        self._crawl_environment(
                            channels, api_client, reference_resolver, download_temp_dir, opts, fix_holes=fix_holes
                        )

                    media_handler.clean_leftovers()
                    # A phase that keeps its own errors (the references, the missing media) ends without a word
                    # of the connection: the run says so before it calls itself complete.
                    if not api_client.client.is_connected() and not api_client.reconnect():
                        raise TelegramConnectionLost("the connection to Telegram was lost and could not be made again")
                # The TelegramClient context manager has now exited and the connection is closed.
        except TelegramConnectionLost as lost:
            telegram_lost = str(lost)
            self.stdout.write(
                self.style.ERROR(f"\nStopped asking Telegram: {lost}. What does not need Telegram is still done.")
            )
        finally:
            self._api_client = None
            if warning_handler is not None:
                logging.getLogger().removeHandler(warning_handler)

        # ── DEGREES (no Telegram client needed) ───────────────────────────────
        # Each phase below runs to its end once started: pausable between them only.
        self._pause.checkpoint()
        if in_degrees or out_degrees:
            # Network-wide, not crawl-scoped, counted in distinct channels: the rule
            # lives in crawler/degrees.py.
            self.stdout.write("\nRefreshing degrees: querying message data…")
            self.stdout.flush()
            announce = True
            for update in degree_updates(in_target=in_degrees, out_of_target=out_degrees):
                if update.channels:
                    self._bulk_update_degrees(update.channels, update.label, announce=announce)
                    announce = False

        self._sync_message_tags()

        # ── MEDIA AND LINKS (no Telegram client needed) ───────────────────────
        if opts.hash_images:
            self._pause.checkpoint()
            self._hash_images()
        if opts.index_domains:
            self._pause.checkpoint()
            self._index_domains()

        if not telegram_lost:
            self.stdout.write(self.style.SUCCESS("\nCrawl complete."))

        # Refresh planner statistics now that the crawl has grown the tables, so
        # the next home / search / channel-detail page hit plans against current
        # row counts rather than a stale (or empty) sqlite_stat1.
        self._refresh_query_planner_stats()
        if telegram_lost:
            # Not a crawl that completed: the Operations panel and a script read the exit code.
            raise CommandError(f"The crawl did not finish: {telegram_lost}. Run it again when Telegram can be reached.")
