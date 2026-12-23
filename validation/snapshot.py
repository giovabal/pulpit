#!/usr/bin/env python3
"""Freeze the corpus the validation scripts read, and say what they read.

The scripts that read a project's corpus (README: the *Data* column) read its database. On the database the
installation works on, a figure moves with every crawl: a figure the documentation quotes cannot be checked
again, and one that moved cannot be told from one a change of the code moved. This makes one copy for them to
read, and they read it from then on (``_setup.project``):

    python validation/snapshot.py make --like-export NAME     # copy the database, link the pictures
    python validation/snapshot.py show                        # what the scripts read now
    python validation/snapshot.py show --check                # … and whether it is still what was made

``make`` writes ``validation/snapshot/`` (or ``--to DIR``, then named by ``PULPIT_VALIDATION_SNAPSHOT``):

* ``db.sqlite3``, a copy of the installation's database taken in one read, so that it is whole even while a
  crawl writes. Only a SQLite installation can be copied this way.
* ``media/``, the pictures of the messages, as links to the installation's files: they take no room while the
  installation keeps the files, and keep them when it deletes them (``--pictures copy`` copies them, on a disk
  where links cannot be made; ``--pictures none`` leaves them out, and ``image_bands.py`` then reads the
  installation's). Only ``image_bands.py`` reads them.
* ``snapshot.json``: when it was made and from which state of the code, the size and SHA-256 of the copy, its
  numbers of channels and messages and its last message, and, with ``--like-export NAME``, the options of that
  export, which the scripts that build the network take from ``exports/NAME``.

Nothing of it is part of the repository, and no credential is copied. A snapshot is replaced only on purpose
(``--replace``): the figures the documentation quotes are those of one snapshot, and are measured again, all
of them, on the next. ``show --check`` reads the copy again against its recorded SHA-256 and the export against
the recorded options.
"""

from __future__ import annotations

import argparse
import datetime
import errno
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import _setup

_BLOCK = 8 * 1024 * 1024
#: What ``make`` writes in a snapshot's folder.
OWN_FILES = frozenset(
    {
        _setup.SNAPSHOT_DATABASE,
        _setup.SNAPSHOT_DATABASE + ".part",
        _setup.SNAPSHOT_DATABASE + ".part-wal",
        _setup.SNAPSHOT_DATABASE + ".part-shm",
        _setup.SNAPSHOT_DATABASE + "-wal",
        _setup.SNAPSHOT_DATABASE + "-shm",
        _setup.SNAPSHOT_MEDIA,
        _setup.SNAPSHOT_RECORD,
    }
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(_BLOCK):
            digest.update(block)
    return digest.hexdigest()


def export_options(name: str) -> dict | None:
    """The options ``exports/<name>`` records, None when there is no such export."""
    try:
        return json.loads((_setup.ROOT / "exports" / name / "summary.json").read_text(encoding="utf-8")).get("options")
    except (OSError, ValueError):
        return None


def _revision() -> str:
    """The commit the working tree stands on, ``+`` when it holds changes; empty without git."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=_setup.ROOT
        )
        changed = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=_setup.ROOT)
    except OSError:
        return ""
    return commit.stdout.strip() + ("+" if changed.stdout.strip() else "") if commit.returncode == 0 else ""


def copy_database(source: Path, target: Path) -> None:
    """Copy the SQLite database *source* to *target* in one read: whole even while another process writes."""
    reading = sqlite3.connect(f"file:{quote(str(source))}?mode=ro", uri=True)
    writing = sqlite3.connect(target)
    try:
        reading.backup(writing)
    finally:
        writing.close()
        reading.close()


def counts(database: Path, tables: dict[str, str]) -> tuple[dict, list[str]]:
    """``({channels, messages, last_message}, the names of the stored pictures)`` of *database* (*tables*: the
    models' table names)."""
    # The copy is nobody else's: read as a file that does not change, which leaves no journal beside it.
    connection = sqlite3.connect(f"file:{quote(str(database))}?mode=ro&immutable=1", uri=True)
    try:
        channels = connection.execute(f'SELECT COUNT(*) FROM "{tables["channel"]}"').fetchone()[0]
        messages, last = connection.execute(f'SELECT COUNT(*), MAX(date) FROM "{tables["message"]}"').fetchone()
        # Forwards of a picture share one file: each file once.
        pictures = sorted(
            {name for (name,) in connection.execute(f'SELECT picture FROM "{tables["picture"]}"') if name}
        )
    finally:
        connection.close()
    return {"channels": channels, "messages": messages, "last_message": str(last)[:10] if last else None}, pictures


def place_pictures(names: list[str], media_root: Path, target: Path, how: str) -> dict:
    """Link (or copy) the pictures *names* from *media_root* under *target*; ``{"placed", "missing", "how"}``."""
    placed = missing = 0
    for name in names:
        source, there = media_root / name, target / name
        if not source.is_file():
            missing += 1
            continue
        there.parent.mkdir(parents=True, exist_ok=True)
        if there.exists():
            there.unlink()
        if how == "link":
            try:
                os.link(source, there)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                raise SystemExit(
                    f"The pictures cannot be linked from {media_root} to {target}: they are on two disks. Pass "
                    "--pictures copy to copy them, or --pictures none to leave them out."
                ) from error
        else:
            shutil.copy2(source, there)
        placed += 1
    return {"placed": placed, "missing": missing, "how": how}


def refusal(folder: Path, source: Path, media_root: Path, replace: bool) -> str | None:
    """Why no snapshot is made in *folder*, None when one may be. A folder is a snapshot by its record: nothing
    else is ever written over, the installation (*source*, its database; *media_root*) least of all."""
    is_snapshot = (folder / _setup.SNAPSHOT_RECORD).is_file()
    # In its own folder a snapshot left unfinished (no record yet) is made again; elsewhere a folder is empty or
    # a snapshot.
    unfinished = (
        folder == _setup.SNAPSHOT_FOLDER
        and folder.is_dir()
        and not is_snapshot
        and {entry.name for entry in folder.iterdir()} <= OWN_FILES
    )
    if folder in (source.parent, _setup.ROOT) or media_root.is_relative_to(folder) or folder.is_relative_to(media_root):
        return f"{folder} holds the installation itself: name another folder."
    if folder.exists() and any(folder.iterdir()) and not (is_snapshot or unfinished):
        return f"{folder} holds something else than a snapshot: name an empty folder."
    if is_snapshot and not replace:
        return (
            f"{folder} already holds a snapshot, made {_setup.snapshot_record(folder).get('made_at', '?')}.\n"
            "The figures the documentation quotes are those of one snapshot: replacing it means measuring them "
            "again. Pass --replace to do so."
        )
    return None


def make(args: argparse.Namespace) -> None:
    _setup.project(snapshot=False)
    from django.conf import settings

    from webapp.models import Channel, Message, MessagePicture

    database = settings.DATABASES["default"]
    if "sqlite" not in database["ENGINE"]:
        raise SystemExit(
            f"Only a SQLite database can be copied this way; this installation works on {database['ENGINE']}."
        )
    source = Path(database["NAME"]).resolve()
    folder = Path(args.to).expanduser().resolve() if args.to else _setup.SNAPSHOT_FOLDER
    there = folder / _setup.SNAPSHOT_DATABASE
    refused = refusal(folder, source, Path(settings.MEDIA_ROOT).resolve(), args.replace)
    if refused:
        raise SystemExit(refused)
    options = None
    if args.like_export:
        options = export_options(args.like_export)
        if options is None:
            raise SystemExit(
                f"There is no export named '{args.like_export}' (no exports/{args.like_export}/summary.json)."
            )

    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (_setup.SNAPSHOT_DATABASE + ".part")
    part.unlink(missing_ok=True)
    print(f"Copying {source} ({source.stat().st_size / 1e9:.1f} GB) …", flush=True)
    copy_database(source, part)
    tables = {
        "channel": Channel._meta.db_table,
        "message": Message._meta.db_table,
        "picture": MessagePicture._meta.db_table,
    }
    figures, pictures = counts(part, tables)
    print("Reading the copy back (SHA-256) …", flush=True)
    record = {
        "made_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "pulpit_version": getattr(settings, "APP_VERSION", ""),
        "revision": _revision(),
        "source_last_written": datetime.datetime.fromtimestamp(source.stat().st_mtime)
        .astimezone()
        .isoformat(timespec="seconds"),
        "database": {"bytes": part.stat().st_size, "sha256": sha256(part)},
        **figures,
        "pictures": {"placed": 0, "missing": 0, "how": "none"},
        "like_export": {"name": args.like_export, "options": options} if args.like_export else None,
    }
    # The copy is whole: only now does it take the place of the one before. The record goes first and comes
    # back last: a run cut short leaves a folder the scripts refuse to read and the next run makes again.
    (folder / _setup.SNAPSHOT_RECORD).unlink(missing_ok=True)
    media = folder / _setup.SNAPSHOT_MEDIA
    if media.is_symlink():
        media.unlink()
    elif media.exists():
        shutil.rmtree(media)
    for leftover in (there, *(Path(f"{base}{journal}") for base in (there, part) for journal in ("-wal", "-shm"))):
        leftover.unlink(missing_ok=True)
    part.rename(there)
    if args.pictures != "none":
        print(f"{'Linking' if args.pictures == 'link' else 'Copying'} {len(pictures)} pictures …", flush=True)
        record["pictures"] = place_pictures(pictures, Path(settings.MEDIA_ROOT), media, args.pictures)
    (folder / _setup.SNAPSHOT_RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print()
    show_record(folder, record)
    if folder != _setup.SNAPSHOT_FOLDER:
        print(f"\nThe scripts read it when {_setup.SNAPSHOT_VARIABLE}={folder} is set.")


def show_record(folder: Path, record: dict) -> None:
    database = record.get("database") or {}
    pictures = record.get("pictures") or {}
    like = record.get("like_export") or {}
    print(f"Snapshot {folder}")
    print(
        f"  made {record.get('made_at', '?')} with Pulpit {record.get('pulpit_version', '?')} ({record.get('revision') or '?'})"
    )
    print(f"  from a database last written {record.get('source_last_written', '?')}")
    print(
        f"  {record.get('channels', '?')} channels, {record.get('messages', '?')} messages, the last of "
        f"{record.get('last_message', '?')}"
    )
    print(f"  {database.get('bytes', 0) / 1e9:.1f} GB, SHA-256 {str(database.get('sha256', '?'))[:16]}…")
    print(
        f"  pictures: {pictures.get('placed', 0)} ({pictures.get('how', 'none')})"
        + (f", {pictures['missing']} no longer stored when it was made" if pictures.get("missing") else "")
    )
    if like.get("name"):
        print(f"  the options the scripts take: those of the export '{like['name']}' (--like-export {like['name']})")


def show(args: argparse.Namespace) -> None:
    folder = _setup.snapshot_folder()
    if folder is None:
        print(_setup.reading(None))
        return
    record = _setup.snapshot_record(folder)
    show_record(folder, record)
    if not args.check:
        return
    print("\nChecking …", flush=True)
    intact = sha256(folder / _setup.SNAPSHOT_DATABASE) == (record.get("database") or {}).get("sha256")
    print(
        f"  the database is {'the one that was made' if intact else 'NOT the one that was made: its SHA-256 differs'}"
    )
    like = record.get("like_export") or {}
    same = True
    if like.get("name"):
        now = export_options(like["name"])
        same = now == like.get("options")
        if now is None:
            print(f"  the export '{like['name']}' is gone: its options are in {folder / _setup.SNAPSHOT_RECORD}")
        else:
            print(
                f"  the export '{like['name']}' {'records the same options' if same else 'NO LONGER records the same options'}"
            )
    if not (intact and same):
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("make", help="copy the installation's database for the scripts to read")
    making.add_argument("--to", metavar="DIR", help="where (default: validation/snapshot)")
    making.add_argument("--like-export", metavar="NAME", help="record the options of exports/NAME with the copy")
    making.add_argument(
        "--pictures",
        choices=("link", "copy", "none"),
        default="link",
        help="the pictures of the messages (default: link)",
    )
    making.add_argument("--replace", action="store_true", help="replace the snapshot already there")
    making.set_defaults(run=make)
    showing = commands.add_parser("show", help="what the scripts read now")
    showing.add_argument("--check", action="store_true", help="read the copy again against its record")
    showing.set_defaults(run=show)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
