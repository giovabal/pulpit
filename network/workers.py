"""Worker processes for a structural analysis.

An analysis is a long row of computations, and many of them do not wait for one another: a community detection
does not need the layout, the layout does not need the block model, a timeline period does not need the period
before. ``structural_analysis --jobs N`` hands such computations to N worker processes (:class:`Workers`) and
goes on; it takes each result where the run in one process would have computed it, so the log and the files
come out in the same order.

**A worker computes nothing differently.** It runs the very function the single process would run, with the
same arguments and the same seeds, so the results do not depend on the number of workers. Three things make
that true and must stay true:

* what is handed out is a whole computation that seeds itself. Where several computations draw from one
  random stream (the robustness battery), the stream stays with the analysis: everything random is drawn
  there, in order, and a worker computes only what the draws determine;
* a worker takes the values of the run's calibration (:func:`start`): they are module constants, set in the
  parent only by ``network.calibration.applied``;
* the mathematical libraries run on one thread in every process of an analysis, the single one included
  (:func:`one_thread_each`): their results depend, in the last digits, on how many threads add them up.

A worker is a fresh interpreter (the ``spawn`` start method, the same on every platform), so this module
imports nothing that imports the models: the pool names :func:`start` and :func:`call` before Django is set up
in the worker. With ``jobs`` 1 there is no pool and no process: a task is computed, in this process, when its
result is asked for.
"""

from __future__ import annotations

import collections
import contextlib
import io
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

#: The variables through which the mathematical libraries (OpenBLAS, OpenMP, MKL, numexpr, Accelerate) are
#: told how many threads to open. Read when the library is loaded, so set before anything imports numpy.
THREAD_VARIABLES = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
)
#: Seconds between two looks of a worker at whether the analysis that started it is still there.
PARENT_CHECK_SECONDS = 1.0


def one_thread_each(environment: dict[str, str] | None = None) -> dict[str, str]:
    """Tell the mathematical libraries to run on one thread (in ``environment``, this process's by default),
    unless the variable is already set: a choice made by whoever started the process stands. Returns the
    variables as they are then. Called before numpy is imported (``manage.py``); worker processes inherit the
    environment.

    Left to themselves the libraries open a thread per processor. On networks of Pulpit's size that buys
    nothing — the Kamada-Kawai layout of a few hundred channels takes longer on 24 threads than on one, and
    ten times the processor time — and several processes doing it at once stall the machine."""
    environment = os.environ if environment is None else environment
    for name in THREAD_VARIABLES:
        environment.setdefault(name, "1")
    return {name: environment[name] for name in THREAD_VARIABLES}


def hold_loaded_libraries() -> None:
    """The same for the libraries this process has already loaded, which read the variables too early: a
    command called from a script or a shell and not through ``manage.py``. Their thread pools are held to
    what the variables say (one, unless whoever started the process chose otherwise)."""
    with contextlib.suppress(Exception):  # no threadpoolctl, or a library it does not know: nothing to hold
        from threadpoolctl import threadpool_limits

        threadpool_limits(limits=int(os.environ.get("OMP_NUM_THREADS", "1") or 1))


def default_jobs() -> int:
    """Half the processors, between one and eight: an analysis should leave the machine usable."""
    return max(1, min(8, (os.cpu_count() or 2) // 2))


#: What a worker's resource tracker says when the worker was stopped where it was (a run that failed) and
#: left a library's semaphores behind. The tracker removes them: the warning would only bury the real error.
TRACKER_WARNING = "ignore:resource_tracker:UserWarning"


def _quiet_trackers() -> None:
    """Have the processes started from here on ignore :data:`TRACKER_WARNING` (they inherit the variable)."""
    filters = [part for part in os.environ.get("PYTHONWARNINGS", "").split(",") if part]
    if TRACKER_WARNING not in filters:
        os.environ["PYTHONWARNINGS"] = ",".join([*filters, TRACKER_WARNING])


class WorkerLogs(logging.Handler):
    """Keeps the WARNING+ records of one computation in a worker, to be said again by the analysis itself:
    a worker's own output would land in the middle of the log, unstyled."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[tuple[str, int, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(Exception):
            self.records.append((record.name, record.levelno, record.getMessage()))


def _leave_with_the_analysis(parent: int) -> None:
    """End this worker when the analysis that started it is gone (aborted from the Operations panel, killed):
    a worker would otherwise finish its computation, and a timeline period go on writing its files."""
    while True:
        if os.getppid() != parent:
            os._exit(1)
        time.sleep(PARENT_CHECK_SECONDS)


def _end_with_parent() -> None:
    """On Linux, have the system end this worker the moment its parent dies: sooner than the next look of
    :func:`_leave_with_the_analysis`, which stays as the way of every other system."""
    if not sys.platform.startswith("linux"):
        return
    with contextlib.suppress(Exception):
        import ctypes
        import signal

        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # 1 = PR_SET_PDEATHSIG


def start(calibration_values: dict[str, int] | None = None, parent: int | None = None) -> None:
    """Run once in each worker: set Django up, take the run's calibration, and arrange to end with the
    analysis (``parent``, its process id)."""
    if parent is not None and sys.platform != "win32":
        _end_with_parent()
        threading.Thread(target=_leave_with_the_analysis, args=(parent,), daemon=True).start()
    import django

    django.setup()
    if calibration_values:
        from network import calibration

        calibration.apply(calibration_values)


def call(function: Callable[..., Any], args: tuple, kwargs: dict[str, Any]) -> tuple[Any, list, str]:
    """Run one computation in a worker: ``(what it returned, its WARNING+ log records, what it printed)``."""
    logs = WorkerLogs()
    root = logging.getLogger()
    root.addHandler(logs)
    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            result = function(*args, **kwargs)
    finally:
        root.removeHandler(logs)
    return result, logs.records, printed.getvalue()


class Task:
    """A computation handed out. :meth:`result` waits for it and returns what it returned, or raises what it
    raised; asked twice, it answers twice the same."""

    def __init__(self, compute: Callable[[], Any]) -> None:
        self._compute: Callable[[], Any] | None = compute
        self._value: Any = None

    def result(self) -> Any:
        if self._compute is not None:
            self._value = self._compute()
            self._compute = None
        return self._value


class Workers:
    """The worker processes of one analysis.

    ``submit(function, *args)`` hands a computation out and returns its :class:`Task`. With one job nothing is
    handed out: the task computes in this process when its result is first asked for, so a run in one process
    does everything in the order it always did. ``function`` must be importable by name (a module-level
    function) and its arguments picklable; it receives a copy of them, as they are when it is handed out.

    ``submit_behind`` hands a computation out *behind* everything else: it waits here, and goes to a worker
    only when one would otherwise have nothing to do. It is for work that is long, needed late and ready
    early (the attack curves of the robustness battery): handed out with ``submit`` it would be first in the
    workers' queue, and everything the run needs sooner would wait behind it.
    """

    def __init__(self, jobs: int = 1, *, calibration_values: dict[str, int] | None = None) -> None:
        self.jobs = max(1, int(jobs))
        self._values = dict(calibration_values or {})
        self._pool: Any = None
        # What the workers have been given and have not finished, and what waits behind it (submit_behind):
        # both are touched here and in the thread that tells of a finished task.
        self._lock = threading.Lock()
        self._given = 0
        self._closed = False
        self._behind: collections.deque[tuple[Any, Callable[..., Any], tuple, dict[str, Any]]] = collections.deque()

    @property
    def spread(self) -> bool:
        """Whether computations go to other processes."""
        return self.jobs > 1

    def _executor(self) -> Any:
        if self._pool is None:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor

            _quiet_trackers()
            self._pool = ProcessPoolExecutor(
                self.jobs,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=start,
                initargs=(self._values, os.getpid()),
            )
        return self._pool

    def submit(self, function: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Task:
        if not self.spread:
            return Task(lambda: function(*args, **kwargs))
        with self._lock:
            self._given += 1
        try:
            future = self._executor().submit(call, function, args, kwargs)
        except BaseException:
            with self._lock:
                self._given -= 1
            raise
        future.add_done_callback(self._one_less)
        return Task(lambda: self._collect(future))

    def submit_behind(self, function: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Task:
        """Hand a computation out behind everything else (see the class). Its task is taken like any other."""
        if not self.spread:
            return Task(lambda: function(*args, **kwargs))
        from concurrent.futures import Future

        waiting: Future = Future()
        with self._lock:
            self._behind.append((waiting, function, args, kwargs))
        self._give_what_waits()
        return Task(lambda: self._collect(waiting))

    @staticmethod
    def _collect(future: Any) -> Any:
        """What a computation returned, after saying again what it logged and printed in its worker."""
        result, records, printed = future.result()
        for name, level, message in records:
            logging.getLogger(name).log(level, message)
        if printed:
            sys.stdout.write(printed)
        return result

    def _one_less(self, _future: Any) -> None:
        with self._lock:
            self._given -= 1
        self._give_what_waits()

    def _give_what_waits(self) -> None:
        """Give the workers what waits behind, as long as one of them would have nothing to do. Called when
        something is put behind and whenever a worker finishes (in the pool's own thread then)."""
        while True:
            with self._lock:
                if self._closed or not self._behind or self._given >= self.jobs:
                    return
                waiting, function, args, kwargs = self._behind.popleft()
                self._given += 1
            try:
                future = self._executor().submit(call, function, args, kwargs)
            except Exception as error:  # the pool is closed or broken: whoever takes the task is told
                with self._lock:
                    self._given -= 1
                waiting.set_exception(error)
                continue
            future.add_done_callback(lambda done, waiting=waiting: self._pass_on(done, waiting))

    def _pass_on(self, done: Any, waiting: Any) -> None:
        error = done.exception()
        if error is not None:
            waiting.set_exception(error)
        else:
            waiting.set_result(done.result())
        self._one_less(done)

    def close(self, *, at_once: bool = False) -> None:
        """Stop the workers. At the end of a run they are let go: each ends by itself, as a process should
        (a library cleans up after itself then, and says so loudly when it could not). ``at_once`` stops
        them where they are, for a run that failed: what they were computing is dropped."""
        with self._lock:
            self._closed = True
            dropped, self._behind = list(self._behind), collections.deque()
        for waiting, *_ in dropped:  # never given to a worker, and nobody will take them now
            waiting.cancel()
        if self._pool is None:
            return
        pool, self._pool = self._pool, None
        if at_once:
            for process in list(getattr(pool, "_processes", {}).values()):
                with contextlib.suppress(Exception):
                    process.terminate()
            pool.shutdown(wait=False, cancel_futures=True)
        else:
            pool.shutdown(wait=True, cancel_futures=True)

    def __enter__(self) -> Workers:
        return self

    def __exit__(self, exc_type: object, *exc: object) -> None:
        self.close(at_once=exc_type is not None)
