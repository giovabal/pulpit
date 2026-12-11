"""Shared by the validation scripts: make the project importable and Django ready."""

import os
import sys
from pathlib import Path


def project() -> None:
    """Put the repository root on the path and set Django up, so that a script run as
    ``python validation/<script>.py`` imports the analysis code as ``manage.py`` does."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp_engine.settings")
    import django

    django.setup()
