"""Start-up of a calibration worker process.

``network.calibration`` spreads its units of work over several processes. A worker is a fresh interpreter (the
``spawn`` start method, the same on every platform): it has to set Django up before it imports anything that
imports the models, and ``network.calibration`` does. This module imports nothing of the kind, so the process
pool can name its two functions: :func:`start`, run once per worker with the graphs the units read, and
:func:`run`, which hands one unit to :func:`network.calibration.run_unit`.
"""

from typing import Any


def start(shared: dict[str, Any], parent: int | None = None) -> None:
    """Set Django up and give the worker what every unit reads (``network.calibration.share``). The worker
    ends when the calibration that started it (``parent``, its process id) is gone."""
    from network import workers  # imports nothing of Django

    workers.end_with(parent)
    import django

    django.setup()
    from network import calibration

    calibration.share(shared)


def run(numbered: tuple[int, tuple[Any, ...]]) -> tuple[int, Any]:
    """Run one numbered unit of work (:func:`network.calibration.run_unit`) and return it with its number: the
    units come back as they end, not in the order they were handed out."""
    from network import calibration

    number, unit = numbered
    return number, calibration.run_unit(unit)
