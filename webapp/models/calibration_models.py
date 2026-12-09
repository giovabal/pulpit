"""Calibration (``python manage.py calibrate``, Manage → Calibration): the runs kept and the value sets saved.

A calibration run checks, on the project's own network, the values fixed in Pulpit's code
(:mod:`network.calibration`): :class:`CalibrationRun` keeps what it found. A :class:`Calibration` is a set of
values for those parameters, saved under a name: an analysis run with it (``structural_analysis
--calibration NAME``, the *Calibration* box of the Operations panel) reads them in place of Pulpit's own.
Both belong with the data they were read from, so they are kept here and travel with the database.
"""

from django.db import models

from webapp.models.base import BaseModel


class CalibrationRun(BaseModel):
    """One run of ``calibrate``: what it was asked, the network it read, and what it found.

    The row is written when the run starts and again after every check, so a run that is stopped keeps the
    checks it finished (``payload`` is :func:`network.calibration.calibrate`'s, complete or not).
    """

    RUNNING = "running"
    DONE = "done"
    STOPPED = "stopped"
    FAILED = "failed"
    STATUS_CHOICES = (
        (RUNNING, "Running"),
        (DONE, "Done"),
        (STOPPED, "Stopped"),
        (FAILED, "Failed"),
    )

    started = models.DateTimeField()
    finished = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=RUNNING)
    pulpit_version = models.CharField(max_length=40, blank=True, default="")
    effort = models.CharField(max_length=20, blank=True, default="")
    # The checks asked for, in their order.
    checks = models.JSONField(default=list)
    # The options the network was built with, as an analysis names them, and the export they were taken from.
    options = models.JSONField(default=dict)
    payload = models.JSONField(default=dict)
    error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-started", "-id"]

    def __str__(self) -> str:
        return f"Calibration {self.started:%Y-%m-%d %H:%M} ({self.status})"

    @property
    def summary(self) -> dict[str, int]:
        """How many of the parameters checked hold, and how many do not."""
        verdicts = [row.get("verdict") for row in (self.payload or {}).get("parameters", [])]
        return {
            "holds": verdicts.count("holds"),
            "off": verdicts.count("raise") + verdicts.count("limit"),
            "unclear": verdicts.count("unclear"),
        }


class Calibration(BaseModel):
    """A set of values for the parameters a calibration checks, saved under a name to run analyses with.

    ``values`` maps every parameter's key (:data:`network.calibration.PARAMETERS`) to its value, checked by
    :func:`network.calibration.clean_values` on the way in. ``run`` is the calibration run the values come
    from, when there is one: its result is what supports them. The name is what the command line and a saved
    form name it by, so it is unique and never starts with a dash.

    ``timeline_step`` and ``timeline_window`` are the timeline the values were checked for, as an analysis names
    it (``"none"``, ``"year"``, ``"quarter"``, ``"month"``; a sliding window in months or ``None``): a timeline's
    periods are smaller networks than the whole range, and values that hold on one need not hold on the others.
    An analysis with another timeline says so and goes on only when told to (:meth:`fits_timeline`).
    """

    name = models.CharField(max_length=80, unique=True)
    description = models.TextField(blank=True, default="")
    values = models.JSONField(default=dict)
    run = models.ForeignKey(CalibrationRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="saved")
    timeline_step = models.CharField(max_length=10, default="none")
    timeline_window = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def checked_values(self) -> dict[str, int]:
        """A value for every parameter, Pulpit's own where the stored ones cannot be read (kept by a version
        that named the parameters otherwise)."""
        from network import calibration  # not at import: the analysis modules import the models

        try:
            return calibration.clean_values(self.values)
        except ValueError:
            return dict(calibration.DEFAULTS)

    @property
    def summary(self) -> str:
        """What it sets, in a line: every value that is not Pulpit's own."""
        from network import calibration

        return calibration.describe(self.checked_values)

    @property
    def timeline(self) -> str:
        """The timeline it was saved for, in words."""
        from network import calibration

        return calibration.timeline_label(self.timeline_step, self.timeline_window)

    def fits_timeline(self, step: str | None, window: int | None) -> bool:
        """Whether an analysis with this timeline step and window is the one the values were checked for."""
        return (self.timeline_step or "none", self.timeline_window or None) == (step or "none", window or None)
