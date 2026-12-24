import mimetypes
import os
import re
from typing import Any, ClassVar, Self

from django.core.files import File
from django.core.files.storage import FileSystemStorage
from django.db import models

from webapp.utils import is_color_dark

from colorfield.fields import ColorField

# The extension a file from Telegram is stored under. A document is named by whoever posted it, and a web
# server picks the content type from the extension: a "video" named x.html would be served as a page of
# this site, running its script next to /operations/ and /admin/. So a kind with known formats keeps only
# those (pictures, videos, audios, stickers), and a file of any kind (MessageOtherMedia) keeps its
# extension unless a server would serve it as a page, a style sheet or a script; anything else is stored
# as NEUTRAL_EXTENSION, which every server sends as a download. The MIME type Telegram declared is kept in
# the row's own `mime_type`, so nothing is lost.
NEUTRAL_EXTENSION = "bin"
PICTURE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "gif", "webp"})
VIDEO_EXTENSIONS = frozenset({"mp4", "m4v", "mov", "webm", "mkv", "avi", "3gp", "mpg", "mpeg", "ogv", "wmv", "flv"})
AUDIO_EXTENSIONS = frozenset(
    {"mp3", "m4a", "m4b", "aac", "oga", "ogg", "opus", "flac", "wav", "wma", "amr", "aif", "aiff", "mid", "midi"}
)
STICKER_EXTENSIONS = frozenset({"webp", "tgs", "webm", "png", "jpg", "jpeg", "gif"})
# Extensions a browser opens as a document that can run script (HTML, and every XML dialect), loads as
# code, or a web server runs: the common ones are named, since the server's table is not ours, and the
# type `mimetypes` guesses catches the others it knows (`_is_active_type`).
ACTIVE_EXTENSIONS = frozenset(
    {
        *("html", "htm", "shtml", "xhtml", "xht", "mht", "mhtml", "hta", "htc"),
        *("svg", "svgz", "xml", "xsl", "xslt", "xsd", "rss", "atom", "rdf", "mml", "mathml", "xul", "xbl"),
        *("xaml", "kml", "gpx", "smi", "smil", "xspf", "opf", "wsdl"),
        *("js", "mjs", "cjs", "css", "swf", "wasm"),
        *("php", "phtml", "phar", "jsp", "jspx", "asp", "aspx", "cgi"),
    }
)
_ACTIVE_TYPES = frozenset(
    {"text/html", "text/xml", "application/xml", "text/css", "text/javascript", "application/javascript"}
)
_EXTENSION_RE = re.compile(r"[a-z0-9]{1,10}")


def _is_active_type(extension: str) -> bool:
    content_type = (mimetypes.guess_type(f"x.{extension}")[0] or "").lower()
    return content_type in _ACTIVE_TYPES or content_type.endswith(("+xml", "javascript", "ecmascript"))


def stored_extension(filename: str, allowed: frozenset[str] | None = None) -> str:
    """The extension to store a downloaded file under: its own when harmless, else ``NEUTRAL_EXTENSION``.

    ``allowed`` is the closed list of a media kind; without it the file may be of any type, and only the
    extensions a web server would serve as active content are replaced.
    """
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not _EXTENSION_RE.fullmatch(extension):
        return NEUTRAL_EXTENSION
    if allowed is not None:
        return extension if extension in allowed else NEUTRAL_EXTENSION
    if extension in ACTIVE_EXTENSIONS or _is_active_type(extension):
        return NEUTRAL_EXTENSION
    return extension


class OverwriteStorage(FileSystemStorage):
    """Save to the requested name, overwriting any existing file.

    Default FileSystemStorage adds a random 7-char suffix when the target file
    exists. Media here is keyed deterministically on (channel, message.telegram_id)
    via ``get_media_path``, so a "conflict" always means we're re-downloading the
    same logical media — the suffix would orphan the previous payload and the DB
    would silently drift to point at the suffixed name. Overwrite instead so the
    DB and disk stay in sync.
    """

    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        if self.exists(name):
            self.delete(name)
        return name


class BaseModel(models.Model):
    _created = models.DateTimeField(auto_now_add=True)
    _updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    @property
    def updated(self) -> Any:
        return self._updated


class BaseColorModel(BaseModel):
    color = ColorField(default="#FF0000")

    class Meta:
        abstract = True

    @property
    def is_color_dark(self) -> bool:
        return is_color_dark(self.color)


class TelegramBaseModel(BaseModel):
    TELEGRAM_OBJECT_PROPERTIES: ClassVar[tuple[str, ...]] = ()
    telegram_id = models.BigIntegerField()

    class Meta:
        abstract = True

    @classmethod
    def _args_for_from_telegram_object(
        cls, telegram_object: Any, defaults: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        # ``defaults`` is forwarded so subclasses that need a composite
        # identity (e.g. message-bound media where the same Telegram photo can
        # legitimately appear under multiple Message rows after a forward) can
        # mix the FK into the lookup. The base identity is the Telegram object
        # id alone.
        return {"telegram_id": telegram_object.id if telegram_object else None}

    @classmethod
    def from_telegram_object(
        cls, telegram_object: Any, force_update: bool = True, defaults: dict[str, Any] | None = None
    ) -> Self:
        obj, created = cls.objects.get_or_create(
            **cls._args_for_from_telegram_object(telegram_object, defaults=defaults), defaults=defaults or {}
        )
        if (created or force_update) and cls.TELEGRAM_OBJECT_PROPERTIES:
            for field in cls.TELEGRAM_OBJECT_PROPERTIES:
                if hasattr(obj, field) and hasattr(telegram_object, field):
                    setattr(obj, field, getattr(telegram_object, field))
            obj.save()
        return obj


def _telegram_picture_upload_to_function(instance: Any, filename: str) -> str:
    return instance.get_media_path(filename)


class TelegramBasePictureModel(TelegramBaseModel):
    TELEGRAM_OBJECT_PROPERTIES: ClassVar[tuple[str, ...]] = ("date",)
    picture = models.ImageField(
        upload_to=_telegram_picture_upload_to_function, storage=OverwriteStorage(), max_length=255
    )
    date = models.DateTimeField(null=True)

    class Meta:
        abstract = True

    def get_media_path(self, filename: str) -> str:
        raise NotImplementedError("define `self.get_media_path()`")

    @classmethod
    def from_telegram_object(
        cls, telegram_object: Any, force_update: bool = False, defaults: dict[str, Any] | None = None
    ) -> Self:
        defaults = defaults or {}
        obj = super().from_telegram_object(telegram_object, force_update=force_update, defaults=defaults)
        filename = defaults.get("picture", None)
        if filename:
            with open(filename, "rb") as f:
                obj.picture.save(os.path.basename(filename), File(f), save=True)
        return obj
