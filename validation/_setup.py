"""Shared by the validation scripts: make the project importable and Django ready, on the frozen copy of the
project's database when there is one.

The scripts that read a project's corpus would otherwise read the database the installation works on, and
their figures would move with every crawl. ``python validation/snapshot.py make`` makes one copy of it,
:data:`SNAPSHOT_FOLDER`; from then on the scripts read that copy, and say so when they first open it.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: The frozen copy the scripts read, when it has been made: a database, the pictures of its messages (links to
#: the installation's files) and a record of what it is. Never part of the repository.
SNAPSHOT_FOLDER = Path(__file__).resolve().parent / "snapshot"
SNAPSHOT_DATABASE = "db.sqlite3"
SNAPSHOT_MEDIA = "media"
SNAPSHOT_RECORD = "snapshot.json"
#: Names another folder as the snapshot, or — set to :data:`LIVE` — the database the installation works on.
SNAPSHOT_VARIABLE = "PULPIT_VALIDATION_SNAPSHOT"
LIVE = "live"

#: Whether this process has said what it reads (a forked worker inherits it, and stays quiet).
_said = False


def snapshot_folder(environ: dict[str, str] | None = None) -> Path | None:
    """The snapshot the scripts read: the folder :data:`SNAPSHOT_VARIABLE` names, else :data:`SNAPSHOT_FOLDER`
    when a snapshot was made there. None for the installation's own database: the variable set to ``live``, or
    no snapshot. A snapshot without its record was left unfinished, and is not read."""
    environ = os.environ if environ is None else environ
    named = (environ.get(SNAPSHOT_VARIABLE) or "").strip()
    if named.lower() == LIVE:
        return None
    if named:
        folder = Path(named).expanduser().resolve()
        if not (folder / SNAPSHOT_DATABASE).is_file():
            raise SystemExit(
                f"{SNAPSHOT_VARIABLE} names {folder}, which holds no {SNAPSHOT_DATABASE}: make the snapshot there "
                f"(python validation/snapshot.py make --to {folder}), or set the variable to '{LIVE}'."
            )
    else:
        folder = SNAPSHOT_FOLDER if (SNAPSHOT_FOLDER / SNAPSHOT_DATABASE).is_file() else None
    if folder is not None and not (folder / SNAPSHOT_RECORD).is_file():
        raise SystemExit(f"{folder} holds a snapshot left unfinished: run python validation/snapshot.py make again.")
    return folder


def snapshot_record(folder: Path) -> dict:
    """What ``snapshot.py make`` wrote down about the snapshot in *folder*; empty when it left nothing readable."""
    try:
        return json.loads((folder / SNAPSHOT_RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def reading(folder: Path | None) -> str:
    """One line on what the scripts read: the snapshot and when it was made, or the installation's database."""
    if folder is None:
        return (
            "Reading the installation's own database: the figures move with every crawl "
            "(python validation/snapshot.py make freezes a copy)."
        )
    made = snapshot_record(folder).get("made_at") or "at an unrecorded time"
    return f"Reading the snapshot made {made} ({folder})."


def project(snapshot: bool = True) -> Path | None:
    """Put the repository root on the path and set Django up, so that a script run as
    ``python validation/<script>.py`` imports the analysis code as ``manage.py`` does.

    The database is the snapshot's when there is one (:func:`snapshot_folder`), and the pictures its own;
    ``snapshot=False`` keeps the installation's, as the script that makes the snapshot needs. Returns the
    snapshot's folder, None on the installation's database.
    """
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp_engine.settings")
    folder = snapshot_folder() if snapshot else None
    if folder is not None:
        # The settings read DB_NAME from the environment before configuration/.env, and the processes a script
        # starts inherit it: a worker reads the snapshot too.
        os.environ["DB_NAME"] = str(folder / SNAPSHOT_DATABASE)
    # As manage.py does, and before anything loads numpy: the mathematical libraries on one thread. A script
    # that spreads its work over processes is several times slower when each of them opens a thread a processor.
    from network.workers import one_thread_each

    one_thread_each()
    import django

    django.setup()
    from django.conf import settings
    from django.db.backends.signals import connection_created

    if folder is not None:
        database = settings.DATABASES["default"]
        # Checked before anything is read: on another engine DB_NAME would have named one of its databases.
        if "sqlite" not in database["ENGINE"] or Path(database["NAME"]) != folder / SNAPSHOT_DATABASE:
            raise SystemExit(
                f"A snapshot is a copy of a SQLite database, and this installation works on {database['ENGINE']}: "
                f"set {SNAPSHOT_VARIABLE}={LIVE} to read its own database."
            )
        # The snapshot's own pictures, when it was made with them.
        if (snapshot_record(folder).get("pictures") or {}).get("how") in ("link", "copy"):
            settings.MEDIA_ROOT = folder / SNAPSHOT_MEDIA

    def say(**_signal: object) -> None:
        global _said
        if not _said:
            _said = True
            print(reading(folder), file=sys.stderr)

    # Said when the database is first opened: a script that reads no corpus says nothing.
    connection_created.connect(say, weak=False)
    return folder


def earlier(revision: str, path: str):
    """A module of the repository as it was at ``revision`` (``git show``), for the figures that set what an
    earlier release computed beside the present code. The module is loaded under a name of its own and imports
    the rest from the code as it is now; it needs the repository's history, so a copy without it cannot run
    the scripts that call this."""
    import subprocess
    import types

    shown = subprocess.run(["git", "show", f"{revision}:{path}"], capture_output=True, text=True, cwd=ROOT)
    if shown.returncode:
        raise SystemExit(f"{path} at {revision} cannot be read from the repository's history: {shown.stderr.strip()}")
    name = f"earlier_{Path(path).stem}_{revision.strip('^~')}"
    module = types.ModuleType(name)
    module.__file__ = f"{revision}:{path}"
    sys.modules[name] = module  # a dataclass looks its module up by name
    exec(compile(shown.stdout, module.__file__, "exec"), module.__dict__)  # noqa: S102
    return module
