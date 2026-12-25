import logging
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from crawler import waits
from crawler.client import TelegramAPIClient
from webapp.models import Channel, Message

from telethon import errors
from telethon.tl.types import User

logger = logging.getLogger(__name__)

# First path segments of t.me links that never name a public channel: Telegram reserves them for
# invite links ("joinchat"), sticker/emoji sets, folder links, proxies, Instant View, login and
# phone-confirmation codes, language packs, themes, wallpapers, invoices, business chat links,
# contact tokens, gift codes, and t.me/c/<id>/<post> private-message links (which name a channel
# only by its bare numeric id — no username to resolve, so they have never produced a citation).
# "s" (t.me/s/<username> web preview) and "boost" (t.me/boost/<username>) are prefixes in front of
# the real handle and are stripped by ``reference_from_path``; listed here so a bare one (or one
# stored by an older parser) is never sent to get_entity. Imported by crawl_channels for the
# about-text mining as well.
SKIPPABLE_REFERENCES = frozenset(
    {
        "joinchat",
        "addlist",
        "addstickers",
        "addemoji",
        "addtheme",
        "bg",
        "boost",
        "c",
        "confirmphone",
        "contact",
        "giftcode",
        "invoice",
        "iv",
        "login",
        "m",
        "proxy",
        "s",
        "setlanguage",
        "share",
        "socks",
    }
)
# Path prefixes that stand in front of the channel's handle: t.me/s/<username> (web preview) and
# t.me/boost/<username> (boost link — the same channel as t.me/<username>?boost).
_HANDLE_PREFIXES = frozenset({"s", "boost"})

# A t.me link in any spelling: scheme, "www." and host case are optional / insensitive, and
# telegram.me is the legacy alias of t.me.
_TME_HOST = r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/"
_TME_URL_RE = re.compile(rf"^{_TME_HOST}(?P<path>.*)$", re.IGNORECASE | re.DOTALL)
# Plain-text links: \w only for the handle — Telegram usernames are [A-Za-z0-9_], so accepting "."
# or "-" would swallow trailing sentence punctuation ("t.me/canale." → "canale.") and the resolver
# would classify the mangled handle as a permanent failure. The look-behind keeps "t.me/" inside an
# unrelated host ("chat.me/…") from reading as a Telegram link.
_HANDLE = r"(?:\w|%[\da-fA-F]{2})+"
_TME_TEXT_RE = re.compile(
    rf"(?<![\w.\-]){_TME_HOST}(?P<path>(?:(?:s|boost)/)?[+$]?{_HANDLE})",
    re.IGNORECASE,
)

# An @handle in plain text, read as Telegram reads it: ASCII, a letter first, 4-32 characters, not
# inside a word, an e-mail or a "@user@server" address. A dot running into a word ("@some.brand") is
# another platform's handle. A trailing or doubled underscore makes no valid username, and get_entity
# answers those with an exact *title* match instead, so they must not reach it.
_MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_]{2,30}[A-Za-z0-9])(?![\w@]|\.\w)")
# Links, blanked before looking for handles: "youtube.com/@someone" is not a Telegram account.
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+|(?<![\w.-])(?:[a-z0-9-]+\.)+[a-z0-9-]+/\S*", re.IGNORECASE)

# Prefix of a reference that comes from an @handle rather than a t.me link ("@chan"). Both name a
# channel, but a person's @handle is mostly a contact address, so people are dropped
# (``ReferenceResolver._resolve_one``), and a post's own handle is a signature (``is_signature``).
MENTION_PREFIX = "@"

# Prefix stored in missing_references to mark a reference as permanently unresolvable.
# Prefixed entries are skipped on subsequent retries unless force_retry=True.
DEAD_PREFIX = "!"


def reference_from_path(path: str) -> str | None:
    """The lower-cased channel handle a t.me path names, or ``None`` when it names none.

    ``path`` is everything after ``t.me/``: the query string and fragment are dropped
    ("chan?boost", "chan#x"), a ``s/`` or ``boost/`` prefix is skipped, and the first
    remaining segment is the handle ("chan/123" → "chan"). Invite links (``joinchat``,
    ``+hash``), invoice slugs (``$slug``) and the reserved paths in
    ``SKIPPABLE_REFERENCES`` yield ``None``.
    """
    path = path.split("?", 1)[0].split("#", 1)[0]
    segments = [segment.strip().lower() for segment in path.split("/") if segment.strip()]
    if segments and segments[0] in _HANDLE_PREFIXES:
        segments = segments[1:]
    if not segments:
        return None
    handle = segments[0].removeprefix(MENTION_PREFIX)
    if not handle or handle.startswith(("+", "$")) or handle in SKIPPABLE_REFERENCES:
        return None
    return handle


def reference_from_url(url: str) -> str | None:
    """The channel handle a link-entity URL names, or ``None`` for a non-t.me / non-channel link."""
    match = _TME_URL_RE.match(url.strip())
    return reference_from_path(match.group("path")) if match else None


def extract_text_references(text: str) -> list[str]:
    """Channel handles named by t.me links in a message's plain text, in order (duplicates kept)."""
    refs = (reference_from_path(match.group("path")) for match in _TME_TEXT_RE.finditer(text or ""))
    return [ref for ref in refs if ref]


def extract_text_mentions(text: str | None) -> list[str]:
    """Lower-cased @handles in a message's plain text, in order (duplicates kept), links excluded."""
    handles = (match.group(1).lower() for match in _MENTION_RE.finditer(_LINK_RE.sub(" ", text or "")))
    return [handle for handle in handles if "__" not in handle]


def message_references(text: str | None, entities: Iterable[Any] | None) -> set[str]:
    """What a message names: t.me links in its text, link-entity URLs, and @handles.

    A handle named only as an @handle carries ``MENTION_PREFIX``; one also linked counts as the link.
    """
    refs = set(extract_text_references(text or ""))
    for entity in entities or ():
        url = getattr(entity, "url", None)
        if isinstance(url, str) and (ref := reference_from_url(url)):
            refs.add(ref)
    return refs | {MENTION_PREFIX + handle for handle in extract_text_mentions(text) if handle not in refs}


def is_signature(reference: str, channel_pk: int, own_pk: int | None, forwarded_from_pk: int | None) -> bool:
    """Whether an @handle only signs the post: it names the post's own channel or the one it forwards.

    Not recorded as a mention: the forward already is that citation, and a channel closing its posts with
    its own handle would turn every original post into a citing one (the PARTIAL_REFERENCES denominator).
    """
    return reference.startswith(MENTION_PREFIX) and channel_pk in (own_pk, forwarded_from_pk)


def add_references(pairs: Iterable[tuple[int, int]]) -> None:
    """Insert ``(message pk, channel pk)`` references in bulk, skipping those already stored."""
    through = Message.references.through
    rows = [through(message_id=message_pk, channel_id=channel_pk) for message_pk, channel_pk in pairs]
    if rows:
        through.objects.bulk_create(rows, ignore_conflicts=True, batch_size=1000)


#: Seconds the lookups pause after a dropped connection, so that a run does not try each reference left on it.
CONNECTION_PAUSE_SECONDS = 60


def _telegram_gave_no_answer(error: Exception) -> bool:
    """Whether *error* is Telethon giving up on a request Telegram failed at every try (its internal errors).

    Telethon raises it as a bare ``ValueError``, the class it also raises for a name nobody holds: read as
    that, an outage marked every handle looked up during it as dead.
    """
    return isinstance(error, ValueError) and str(error).startswith("Request was unsuccessful")


class ReferenceResolver:
    def __init__(self, api_client: TelegramAPIClient) -> None:
        self.api_client = api_client
        self.reference_resolution_paused_until: datetime | None = None
        # Final answers of this run, by reference: None = names no channel to record. Without it, a
        # contact handle closing every post of a channel would be looked up once per post.
        self._answers: dict[str, Channel | None] = {}
        # Telethon gave the connection up: no lookup is sent before it is made again.
        self._connection_lost = False

    def is_paused(self) -> bool:
        return bool(self.reference_resolution_paused_until and timezone.now() < self.reference_resolution_paused_until)

    def _pause(self, error: Any) -> int:
        wait_seconds = max(getattr(error, "seconds", 0), 1)
        pause_until = timezone.now() + timedelta(seconds=wait_seconds)
        if not self.reference_resolution_paused_until or pause_until > self.reference_resolution_paused_until:
            self.reference_resolution_paused_until = pause_until
        return wait_seconds

    @staticmethod
    def _user_account_channel(user: User, reference: str) -> Channel | None:
        """Store the target of a t.me/<user or bot> link as a user-account row.

        ``Channel.from_telegram_object`` would build the row from the User's fields and
        leave ``broadcast`` at its default, typing a bot or person as a CHANNEL that passes
        the default ``--channel-types CHANNEL`` filter and turns into an untitled dead-leaf
        node. Marked ``is_user_account`` (the USER bucket, like the crawler's own
        "user_account" verdicts) instead, the reference still attaches — a USER-inclusive
        analysis sees the citation, a channel-only one filters it out — and the stored
        handle short-circuits the next lookup instead of calling get_entity again. Only the
        handle and whether it is a bot are kept, no personal fields.

        User and channel ids are separate Telegram namespaces that can coincide
        numerically, so a stored non-user row already holding this id is left untouched
        and the reference dropped (``None``) rather than overwritten.
        """
        clash = Channel.objects.filter(telegram_id=user.id, is_user_account=False).first()
        if clash is not None:
            logger.warning(
                "Reference '%s' resolves to user account id=%s, which a stored channel (%s) also holds; "
                "not recording it",
                reference,
                user.id,
                clash,
            )
            return None
        channel, _ = Channel.objects.update_or_create(
            telegram_id=user.id,
            defaults={
                "username": user.username or reference,
                "is_user_account": True,
                "is_bot": user.bot is True,
                "broadcast": False,
            },
        )
        return channel

    def _resolve_one(self, reference: str, log_prefix: str = "") -> tuple[Channel | None, bool]:
        """Try to resolve a reference — a t.me handle or an ``@handle`` — to a Channel.

        Returns (channel, should_retry) where:
          - (channel, False) — resolved successfully
          - (None, True)     — temporary failure (flood wait, RPC error, paused); retry later
          - (None, False)    — permanent failure (username invalid or not found); do not retry

        An ``@handle`` naming a person is a permanent failure too: people are mentioned as contacts,
        and nothing about them is stored. Bots are kept, like those behind a t.me link.
        """
        handle = reference.removeprefix(MENTION_PREFIX)
        is_mention = handle != reference
        # Username is NOT a unique identity: Telegram handles get recycled, so the same
        # username can be held by several rows — a now-lost old channel and the live
        # channel that took over the handle. Prefer a live (non-lost) row, i.e. the
        # current owner, over a stale/lost one that merely used to hold it; fall back to
        # a lost row only when the handle has no live owner stored.
        # Case-insensitive: references are lowercased upstream, but Channel.username stores
        # Telegram's display casing ("Some_Channel"); and extra usernames too, a channel
        # holding several handles having no username. A miss falls through to a
        # (flood-wait-prone, and for dead channels permanently failing) get_entity call.
        channel = Channel.objects.holding_handle(handle).order_by("is_lost", "pk").first()
        if channel:
            if is_mention and channel.is_user_account and not channel.is_bot:
                return None, False
            return channel, False

        if reference in self._answers:
            return self._answers[reference], False

        if self.is_paused():
            return None, True
        if self._connection_lost:
            if not self.api_client.reconnect():
                self.reference_resolution_paused_until = timezone.now() + timedelta(seconds=CONNECTION_PAUSE_SECONDS)
                return None, True
            self._connection_lost = False

        try:
            self.api_client.wait()
            entity = self.api_client.client.get_entity(handle)
            if not isinstance(entity, User):
                channel = Channel.from_telegram_object(entity, force_update=True)
                channel.set_extra_usernames(entity)
                if not channel.username and not channel.extra_usernames:
                    # A channel this account may not open comes as a ChannelForbidden, with no
                    # handle at all: it still holds the one just looked up.
                    channel.username = handle
                channel.save(update_fields=["username", "extra_usernames"])
            elif is_mention and entity.bot is not True:
                channel = None
            else:
                channel = self._user_account_channel(entity, handle)
            self._answers[reference] = channel
            return channel, False
        except (ValueError, errors.rpcerrorlist.UsernameInvalidError) as error:
            if _telegram_gave_no_answer(error):
                return self._no_answer(reference, error, log_prefix)
            # Permanent: username does not exist or is invalid — no point retrying
            self._answers[reference] = None
            return None, False
        except waits.FLOOD_WAITS as error:
            wait_seconds = self._pause(error)
            logger.warning(
                "Unable to resolve %sreference '%s' due to flood wait (%ss); skipping for now",
                f"{log_prefix} " if log_prefix else "",
                reference,
                wait_seconds,
            )
            return None, True
        except (ConnectionError, TimeoutError) as error:
            return self._no_answer(reference, error, log_prefix)
        except errors.RPCError as error:
            # Transient RPC error — keep for retry
            logger.warning(
                "Unable to resolve %sreference '%s': %s",
                f"{log_prefix} " if log_prefix else "",
                reference,
                error,
            )
            return None, True

    def _no_answer(self, reference: str, error: Exception, log_prefix: str) -> tuple[None, bool]:
        """Telegram did not answer (the connection, its own errors): the reference, and the ones after it, are
        kept for retry. After a ``ConnectionError`` the next lookup first connects again, or waits once more."""
        self._connection_lost = isinstance(error, ConnectionError)
        self.reference_resolution_paused_until = timezone.now() + timedelta(seconds=CONNECTION_PAUSE_SECONDS)
        logger.warning(
            "Unable to resolve %sreference '%s', no answer from Telegram (%s); skipping for now",
            f"{log_prefix} " if log_prefix else "",
            reference,
            error,
        )
        return None, True

    def resolve_message_references(self, message: Message, telegram_message: Any) -> list[str]:
        """Resolve all references in a message. Returns list of unresolved reference strings."""
        missing: list[str] = []
        for reference in message_references(message.message, telegram_message.entities):
            channel, should_retry = self._resolve_one(reference)
            if channel:
                if not is_signature(reference, channel.pk, message.channel_id, message.forwarded_from_id):
                    message.references.add(channel)
            elif should_retry:
                missing.append(reference)

        return missing

    def get_missing_references(
        self,
        status_callback: Callable[[str], None] | None = None,
        force_retry: bool = False,
        channel_qs=None,
    ) -> None:
        qs = Message.objects.exclude(missing_references="")
        if channel_qs is not None:
            qs = qs.filter(channel__in=channel_qs)
        total = qs.count() if status_callback is not None else 0
        to_update: list[Message] = []
        to_add: list[tuple[int, int]] = []
        for index, message in enumerate(qs.iterator(chunk_size=500), start=1):
            remaining: list[str] = []
            for raw in message.missing_references.split("|"):
                if not raw:
                    continue
                is_dead = raw.startswith(DEAD_PREFIX)
                stored = raw[len(DEAD_PREFIX) :] if is_dead else raw
                # Older parsers stored link-entity paths verbatim ("chan?boost", "chan#x") and the
                # bare prefix of /s/ previews: normalise like a fresh parse. A dead verdict on a
                # spelling that normalises to a different handle was about the mangled string,
                # not the channel, so that handle is retried once.
                reference = stored if stored.startswith(MENTION_PREFIX) else reference_from_path(stored)
                if reference is None:
                    continue
                if reference != stored:
                    is_dead = False
                if is_dead and not force_retry:
                    remaining.append(raw)
                    continue
                channel, should_retry = self._resolve_one(reference)
                if channel:
                    if not is_signature(reference, channel.pk, message.channel_id, message.forwarded_from_id):
                        to_add.append((message.pk, channel.pk))  # deferred until after bulk_update
                elif should_retry:
                    remaining.append(reference)  # transient failure — keep for retry
                else:
                    remaining.append(DEAD_PREFIX + reference)  # permanent failure — mark dead
            new_value = "|".join(remaining)
            if new_value != message.missing_references:
                message.missing_references = new_value
                to_update.append(message)
            if len(to_update) >= 500:
                # bulk_update and bulk_add together: if the M2M create fails
                # after the missing_references string is shortened, the
                # message ends up with no record of the resolved references
                # and no entry in missing_references to retry.
                with transaction.atomic():
                    Message.objects.bulk_update(to_update, ["missing_references"])
                    add_references(to_add)
                to_update.clear()
                to_add.clear()
            if status_callback is not None:
                status_callback(f"{index}/{total}")
        if to_update or to_add:
            with transaction.atomic():
                if to_update:
                    Message.objects.bulk_update(to_update, ["missing_references"])
                add_references(to_add)
