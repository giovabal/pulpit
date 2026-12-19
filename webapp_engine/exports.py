"""The export a URL names: a folder of ``exports/``, looked up among the folders it lists.

A name from a request is never joined onto a path: it is compared with the names ``exports/`` holds, so no
name can reach outside it. Only a name of word characters and hyphens names an export, which keeps out an
analysis's working copy (``<name>.tmp``), the backup of the export it replaces (``<name>.old``) and hidden
entries.
"""

import re
from pathlib import Path

from django.conf import settings

EXPORT_NAME_RE = re.compile(r"[\w\-]+")


def exports_root() -> Path:
    """``exports/``; read at call time so tests overriding ``BASE_DIR`` apply."""
    return Path(settings.BASE_DIR) / "exports"


def export_folder(name: str) -> Path | None:
    """The folder of the export called ``name``, or None when ``exports/`` holds no such folder."""
    if not EXPORT_NAME_RE.fullmatch(name):
        return None
    try:
        return next((entry for entry in exports_root().iterdir() if entry.name == name and entry.is_dir()), None)
    except OSError:
        return None
