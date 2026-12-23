"""Shared by the validation scripts: make the project importable and Django ready."""

import os
import sys
from pathlib import Path


def project() -> None:
    """Put the repository root on the path and set Django up, so that a script run as
    ``python validation/<script>.py`` imports the analysis code as ``manage.py`` does."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp_engine.settings")
    # As manage.py does, and before anything loads numpy: the mathematical libraries on one thread. A script
    # that spreads its work over processes is several times slower when each of them opens a thread a processor.
    from network.workers import one_thread_each

    one_thread_each()
    import django

    django.setup()


def earlier(revision: str, path: str):
    """A module of the repository as it was at ``revision`` (``git show``), for the figures that set what an
    earlier release computed beside the present code. The module is loaded under a name of its own and imports
    the rest from the code as it is now; it needs the repository's history, so a copy without it cannot run
    the scripts that call this."""
    import subprocess
    import types

    root = Path(__file__).resolve().parent.parent
    shown = subprocess.run(["git", "show", f"{revision}:{path}"], capture_output=True, text=True, cwd=root)
    if shown.returncode:
        raise SystemExit(f"{path} at {revision} cannot be read from the repository's history: {shown.stderr.strip()}")
    name = f"earlier_{Path(path).stem}_{revision.strip('^~')}"
    module = types.ModuleType(name)
    module.__file__ = f"{revision}:{path}"
    sys.modules[name] = module  # a dataclass looks its module up by name
    exec(compile(shown.stdout, module.__file__, "exec"), module.__dict__)  # noqa: S102
    return module
