#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp_engine.settings")
    # Before anything loads numpy: the mathematical libraries run on one thread in every Pulpit process. On
    # their own they open a thread per processor, which costs processor time for nothing on networks of this
    # size, and an analysis spreads its work over worker processes instead (network.workers).
    from network.workers import one_thread_each

    one_thread_each()
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
