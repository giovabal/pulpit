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
