"""Give a configuration file its own SECRET_KEY, in place of the placeholder ``env.example`` ships with.

    python webapp_engine/config/secret_key.py configuration/.env

``setup.sh`` / ``setup.bat`` run it right after they copy ``env.example``: the placeholder is the same in
every copy of Pulpit, and a key everyone knows signs nothing. It is run as a file, so that nothing of Pulpit
is imported (the settings need the very file being written). A key that is not the placeholder is left alone.
"""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

#: The value of SECRET_KEY in configuration/env.example.
PLACEHOLDER = "xxx"

_KEY_LINE_RE = re.compile(r"^(SECRET_KEY[ \t]*=[ \t]*)(.*)$", re.MULTILINE)


def new_key() -> str:
    """A random key of letters, digits, ``-`` and ``_``: nothing a dotenv reader or a shell could misread."""
    return secrets.token_urlsafe(50)


def is_placeholder(value: str) -> bool:
    return value.strip().strip("\"'") == PLACEHOLDER


def set_secret_key(path: Path) -> bool:
    """Replace the placeholder key in the file at *path*; ``False`` when it holds a key of its own, or none."""
    text = path.read_text(encoding="utf-8")
    found = _KEY_LINE_RE.search(text)
    if found is None or not is_placeholder(found.group(2)):
        return False
    path.write_text(text[: found.start(2)] + new_key() + text[found.end(2) :], encoding="utf-8")
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    path = Path(argv[0])
    if not path.is_file():
        print(f"{path}: no such file", file=sys.stderr)
        return 1
    if set_secret_key(path):
        print(f"Generated a SECRET_KEY for this installation in {path}.")
    else:
        print(f"{path} keeps its SECRET_KEY: it is not the placeholder.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
