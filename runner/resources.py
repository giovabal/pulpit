"""What a task costs the machine while it runs: processor and memory, read by the task's wrapper.

Every task the web interface launches runs under a small wrapper process (``runner.tasks._WRAPPER_SCRIPT``).
The wrapper loads this module **by file path** — it is not a Django process — and watches the command it
started: every :data:`READ_EVERY` seconds a :class:`Sampler` reads the command and every process under it
(a calibration's workers, a download helper), adds them up, and reads the whole machine beside them. The
readings go to ``tmp/runner_<task>.resources.json``, which the pages draw as two graphs under the log
(``runner/static/runner/js/resources.js``), and when the command ends the wrapper prints
:meth:`Monitor.finish`'s one line as the last line of the log.

Nothing here imports Django or the project: the wrapper must start whatever the state of the code it launches.
Without ``psutil`` there is no monitor, no graph and no line, and the task runs as before.

For the tasks that talk to Telegram the launch also asks for the **network** (:data:`NETWORK_ENV`): what the
machine receives and sends, as a third graph and in the closing line. The system counts traffic per interface,
not per process, so these are the whole machine's figures (:class:`NetworkCounter`).

A run of any length is kept in at most :data:`MAX_POINTS` points (:class:`History`): past that, neighbouring
points are merged two by two and each later point covers twice as many readings. A merged point keeps the
*mean* processor use of what it covers and the *largest* memory, so a peak never disappears from the graph.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, NamedTuple

try:
    import psutil
except ImportError:  # the monitor is an extra: a task runs without it
    psutil = None

#: Seconds between two readings. One reading of a dozen processes takes a few milliseconds.
READ_EVERY = 2.0
#: The first reading comes sooner, so that a short run has one and the page something to draw.
FIRST_READ_AFTER = 0.5
#: Points a run is kept in, whatever its length (360 to 720 once it has been merged a first time).
MAX_POINTS = 720
#: Growth of the machine's swap during a run from which the closing line says the machine ran short of memory.
SWAP_NOTE_BYTES = 256 * 1024**2
#: The environment variables through which ``runner.tasks.launch`` tells the wrapper where this module is and
#: where the readings go. Without them (a wrapper started by hand, a test) nothing is watched.
MODULE_ENV = "PULPIT_RESOURCES_MODULE"
FILE_ENV = "PULPIT_RESOURCES_FILE"
#: Set to ``1`` by the launch of a task whose network use is worth reading (``runner.tasks.NETWORK_TASKS``).
NETWORK_ENV = "PULPIT_RESOURCES_NETWORK"
#: Layout version of the file, for the page.
VERSION = 1


class Reading(NamedTuple):
    """One look at the task and at the machine. Processor figures are cores in use over the ``seconds`` since
    the reading before (1.0 = one core kept busy); memory figures are bytes at the moment of the reading;
    ``received`` and ``sent`` are the machine's network traffic over those seconds, in bytes a second (zero
    when the network is not read)."""

    seconds: float
    cpu: float
    memory: int
    machine_cpu: float
    machine_memory: int
    processes: int = 0
    swap: int = 0
    received: float = 0.0
    sent: float = 0.0


def merged(readings: list[Reading]) -> Reading:
    """Several consecutive readings as one: the time they cover, the mean processor use and network traffic
    over it (each reading weighing its own seconds) and the largest memory."""
    seconds = sum(reading.seconds for reading in readings)
    weight = seconds or 1.0

    def mean(field: str) -> float:
        return sum(getattr(reading, field) * reading.seconds for reading in readings) / weight

    return Reading(
        seconds=seconds,
        cpu=mean("cpu"),
        memory=max(reading.memory for reading in readings),
        machine_cpu=mean("machine_cpu"),
        machine_memory=max(reading.machine_memory for reading in readings),
        processes=max(reading.processes for reading in readings),
        swap=max(reading.swap for reading in readings),
        received=mean("received"),
        sent=mean("sent"),
    )


class History:
    """The readings of a run in at most ``limit`` points. ``stride`` readings make a point; when the points
    reach the limit they are merged two by two and the stride doubles, so the file and the graph stay the
    same size from the first minute to the third day."""

    def __init__(self, limit: int = MAX_POINTS) -> None:
        self.limit = max(2, limit)
        self.stride = 1
        self.points: list[Reading] = []
        self._open: list[Reading] = []

    def add(self, reading: Reading) -> None:
        self._open.append(reading)
        if len(self._open) < self.stride:
            return
        self.points.append(merged(self._open))
        self._open = []
        if len(self.points) >= self.limit:
            self.points = [merged(self.points[start : start + 2]) for start in range(0, len(self.points), 2)]
            self.stride *= 2

    def series(self) -> list[Reading]:
        """The points, the one still being filled included: the graph reaches the last reading."""
        return [*self.points, merged(self._open)] if self._open else list(self.points)


def machine_times() -> tuple[float, float]:
    """The machine's processor time so far, all cores together: ``(busy, total)`` in seconds. Waiting for a
    disk is not being busy; a guest's time is already in ``user`` where the system counts it."""
    times = psutil.cpu_times()
    total = sum(times) - getattr(times, "guest", 0.0) - getattr(times, "guest_nice", 0.0)
    return total - times.idle - getattr(times, "iowait", 0.0), total


#: Names a loopback interface goes by where its address does not say so.
LOOPBACK_NAMES = frozenset({"lo", "lo0"})


class NetworkCounter:
    """What the machine receives and sends: bytes over the interfaces that reach outside it, between two reads.

    The system counts traffic per interface, never per process, so this is the whole machine's: a crawl's
    downloads and whatever else is on the line. Left out: the loopback interface (a page asking this very
    server for the log) and, on Linux, the interfaces with no device behind them — bridges, tunnels,
    containers' pairs — whose traffic is already counted once on the physical interface it leaves by. A
    machine that shows no physical interface (a container) is read on every interface but the loopback.
    """

    def __init__(self) -> None:
        self._physical: dict[str, bool] = {}
        self._last = self._counters()

    @staticmethod
    def _loopback() -> set[str]:
        names = set(LOOPBACK_NAMES)
        try:
            for name, addresses in psutil.net_if_addrs().items():
                if any(str(address.address).startswith("127.") or address.address == "::1" for address in addresses):
                    names.add(name)
        except Exception:  # some platforms cannot say: the names above will do
            pass
        return names

    def _is_physical(self, name: str) -> bool:
        if name not in self._physical:
            self._physical[name] = os.path.exists(f"/sys/class/net/{name}/device")
        return self._physical[name]

    def _counters(self) -> dict[str, tuple[int, int]]:
        """``{interface: (bytes received, bytes sent)}`` for the interfaces that count."""
        try:
            counters = psutil.net_io_counters(pernic=True) or {}
        except Exception:
            return {}
        outside = set(counters) - self._loopback()
        physical = {name for name in outside if self._is_physical(name)}
        return {name: (counters[name].bytes_recv, counters[name].bytes_sent) for name in (physical or outside)}

    def read(self) -> tuple[int, int]:
        """Bytes received and sent since the read before. An interface that has just appeared counts from
        now, and a counter that went back (an interface taken down and up) counts nothing."""
        now = self._counters()
        received = sum(max(0, count[0] - self._last.get(name, count)[0]) for name, count in now.items())
        sent = sum(max(0, count[1] - self._last.get(name, count)[1]) for name, count in now.items())
        self._last = now
        return received, sent


class Sampler:
    """Reads a process and everything it started, and the machine around it (its network too, when asked)."""

    def __init__(self, pid: int, network: bool = False) -> None:
        self.root = psutil.Process(pid)
        self.network = NetworkCounter() if network else None
        self.cores = psutil.cpu_count() or 1
        self.memory_total = int(psutil.virtual_memory().total)
        # What each process had spent when watching began: only what is spent from here on is the run's.
        self._spent: dict[tuple[int, float], float] = {key: spent for key, spent, _ in self._processes()}
        self._at = time.monotonic()
        # Kept here and not left to psutil.cpu_percent, which measures per calling thread: its first answer
        # in the monitor's thread would be zero.
        self._machine = machine_times()

    def _processes(self) -> list[tuple[tuple[int, float], float, int]]:
        """The task's processes alive now: ``((pid, start), processor seconds spent, resident bytes)``. The
        start time is part of the key because the system gives a pid again."""
        try:
            processes = [self.root, *self.root.children(recursive=True)]
        except psutil.Error:
            return []
        found = []
        for process in processes:
            try:
                with process.oneshot():
                    times = process.cpu_times()
                    resident = process.memory_info().rss
                    key = (process.pid, process.create_time())
            except psutil.Error:
                continue  # it ended between the listing and the reading
            found.append((key, times.user + times.system, resident))
        return found

    def read(self) -> Reading:
        now = time.monotonic()
        seconds = max(now - self._at, 1e-6)
        self._at = now
        memory, spent, alive = 0, 0.0, {}
        for key, total, resident in self._processes():
            # A process first seen now started since the last reading: all it has spent counts.
            spent += max(0.0, total - self._spent.get(key, 0.0))
            memory += resident
            alive[key] = total
        self._spent = alive
        machine = psutil.virtual_memory()
        busy, total = machine_times()
        was_busy, was_total = self._machine
        self._machine = (busy, total)
        share = (busy - was_busy) / (total - was_total) if total > was_total else 0.0
        try:
            swap = int(psutil.swap_memory().used)
        except Exception:  # some platforms cannot say
            swap = 0
        received, sent = self.network.read() if self.network else (0, 0)
        return Reading(
            seconds=seconds,
            cpu=spent / seconds,
            memory=memory,
            machine_cpu=min(max(share, 0.0), 1.0) * self.cores,
            machine_memory=int(machine.total - machine.available),
            processes=len(alive),
            swap=swap,
            received=received / seconds,
            sent=sent / seconds,
        )


def duration(seconds: float) -> str:
    """``42 s``, ``12 min 40 s``, ``1 h 31 min``, ``2 d 3 h``: two units at most."""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        minutes, rest = divmod(seconds, 60)
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    if seconds < 86400:
        hours, rest = divmod(seconds, 3600)
        return f"{hours} h {rest // 60} min" if rest // 60 else f"{hours} h"
    days, rest = divmod(seconds, 86400)
    return f"{days} d {rest // 3600} h" if rest // 3600 else f"{days} d"


def size(count: float) -> str:
    """Bytes as ``300 KB``, ``850 MB`` or ``6.2 GB`` (1 GB = 1024 MB, as the system's own tools count)."""
    megabytes = count / 1024**2
    if megabytes < 1:
        return f"{count / 1024:.0f} KB"
    if megabytes < 1000:
        return f"{megabytes:.0f} MB"
    return f"{megabytes / 1024:.1f} GB"


def cores(count: float) -> str:
    """Cores in use, one decimal: ``0.9``, ``7.2``."""
    return f"{count:.1f}"


class Monitor(threading.Thread):
    """Watches a task from its wrapper: a reading every ``every`` seconds, the file rewritten after each, and
    the closing line when the task has ended. A failed reading is skipped: a monitor never takes its task
    down. ``network`` adds the machine's traffic to the readings, the file and the line."""

    def __init__(
        self, pid: int, path: Path, every: float = READ_EVERY, limit: int = MAX_POINTS, network: bool = False
    ) -> None:
        super().__init__(name="pulpit-resources", daemon=True)
        self.path = Path(path)
        self.every = every
        self.network = network
        self.sampler = Sampler(pid, network=network)
        self.history = History(limit)
        self.started = time.monotonic()
        self.elapsed = 0.0
        self.last: Reading | None = None
        self.readings = 0
        self.cpu_seconds = 0.0
        self.peak_cpu = 0.0
        self.peak_memory = 0
        self.peak_machine_cpu = 0.0
        self.peak_machine_memory = 0
        self.first_swap: int | None = None
        self.peak_swap = 0
        self.received = 0.0
        self.sent = 0.0
        self.peak_received = 0.0
        self.peak_sent = 0.0
        self.ended = False
        self._halt = threading.Event()

    # ── the thread ───────────────────────────────────────────────────────────────────────────────────────

    def run(self) -> None:
        delay = min(FIRST_READ_AFTER, self.every)
        while not self._halt.wait(delay):
            delay = self.every
            with contextlib.suppress(Exception):  # nothing to tell: the next reading tries again
                self.take()
                self.write()

    def take(self) -> Reading:
        reading = self.sampler.read()
        self.elapsed = time.monotonic() - self.started
        self.history.add(reading)
        self.last = reading
        self.readings += 1
        self.cpu_seconds += reading.cpu * reading.seconds
        self.peak_cpu = max(self.peak_cpu, reading.cpu)
        self.peak_memory = max(self.peak_memory, reading.memory)
        self.peak_machine_cpu = max(self.peak_machine_cpu, reading.machine_cpu)
        self.peak_machine_memory = max(self.peak_machine_memory, reading.machine_memory)
        if self.first_swap is None:
            self.first_swap = reading.swap
        self.peak_swap = max(self.peak_swap, reading.swap)
        self.received += reading.received * reading.seconds
        self.sent += reading.sent * reading.seconds
        self.peak_received = max(self.peak_received, reading.received)
        self.peak_sent = max(self.peak_sent, reading.sent)
        return reading

    # ── what the pages read ──────────────────────────────────────────────────────────────────────────────

    def as_dict(self) -> dict[str, Any]:
        """The file: the machine's size, the last reading, the peaks, and the run as points
        ``[seconds since the start, task cores, task bytes, machine cores, machine bytes]`` — with the network,
        two more: ``bytes a second received, sent``, and ``network`` holds the run's totals."""
        samples, at = [], 0.0
        for point in self.history.series():
            at += point.seconds
            sample = [
                round(at, 1),
                round(point.cpu, 2),
                point.memory,
                round(point.machine_cpu, 2),
                point.machine_memory,
            ]
            if self.network:
                sample += [round(point.received), round(point.sent)]
            samples.append(sample)
        last = self.last
        now = last and {
            "cpu": round(last.cpu, 2),
            "memory": last.memory,
            "machine_cpu": round(last.machine_cpu, 2),
            "machine_memory": last.machine_memory,
            "processes": last.processes,
            "swap": last.swap,
        }
        peak = {
            "cpu": round(self.peak_cpu, 2),
            "memory": self.peak_memory,
            "machine_cpu": round(self.peak_machine_cpu, 2),
            "machine_memory": self.peak_machine_memory,
        }
        if self.network:
            if now:
                now.update(received=round(last.received), sent=round(last.sent))
            peak.update(received=round(self.peak_received), sent=round(self.peak_sent))
        return {
            "version": VERSION,
            "cores": self.sampler.cores,
            "memory_total": self.sampler.memory_total,
            "every": self.every * self.history.stride,
            "elapsed": round(self.elapsed, 1),
            "ended": self.ended,
            "now": now,
            "peak": peak,
            "cpu_seconds": round(self.cpu_seconds, 1),
            "swap_growth": self.swap_growth,
            # The whole machine's traffic over the run, in bytes; None when the network is not read.
            "network": {"received": round(self.received), "sent": round(self.sent)} if self.network else None,
            "samples": samples,
        }

    @property
    def swap_growth(self) -> int:
        return max(0, self.peak_swap - (self.first_swap or 0))

    def write(self) -> None:
        """Rewrite the file in one move, so that a page never reads half of it."""
        part = self.path.with_name(self.path.name + ".part")
        # Read at that very moment (Windows), or the folder is gone: the next reading writes again.
        with contextlib.suppress(OSError):
            part.write_text(json.dumps(self.as_dict(), separators=(",", ":")))
            os.replace(part, self.path)

    # ── the end of the run ───────────────────────────────────────────────────────────────────────────────

    def finish(self, cpu_seconds: float | None = None) -> str | None:
        """Stop reading, close the file and return the log's last line, or ``None`` for a run too short to
        have been read once. ``cpu_seconds`` is the system's own count of the processor time the task and
        its processes spent, where the wrapper has one: it also counts the processes that lived between two
        readings."""
        self._halt.set()
        if self.is_alive():
            self.join(timeout=10)
        self.elapsed = time.monotonic() - self.started
        self.ended = True
        if cpu_seconds:
            self.cpu_seconds = max(self.cpu_seconds, cpu_seconds)
        if not self.readings:
            return None
        self.write()
        return self.report()

    def report(self) -> str:
        """``Resources used: 12 min 40 s; processor time 1 h 31 min (7.2 of 16 cores on average, 11.8 at most);
        memory 6.2 GB at most, of the machine's 31.3 GB.`` — with the network, ``…; network, whole machine:
        1.2 GB received, 40 MB sent.`` Worded so that the panel's keyword colouring
        (``runner.tasks._classify_line``) leaves it plain; in yellow, with one more sentence, when the
        machine's swap grew during the run."""
        elapsed = max(self.elapsed, 1e-6)
        line = (
            f"Resources used: {duration(self.elapsed)}; "
            f"processor time {duration(self.cpu_seconds)} "
            f"({cores(self.cpu_seconds / elapsed)} of {self.sampler.cores} cores on average, "
            f"{cores(self.peak_cpu)} at most); "
            f"memory {size(self.peak_memory)} at most, of the machine's {size(self.sampler.memory_total)}"
        )
        if self.network:
            line += f"; network, whole machine: {size(self.received)} received, {size(self.sent)} sent"
        line += "."
        if self.swap_growth >= SWAP_NOTE_BYTES:
            line += f" The machine's swap grew by {size(self.swap_growth)} meanwhile: it ran short of memory."
            return f"\x1b[33m{line}\x1b[0m"
        return line


def watch(pid: int, path: str | os.PathLike[str], network: bool = False) -> Monitor | None:
    """Start watching the process ``pid`` and everything it starts, writing to ``path`` — the machine's
    network too with ``network``; ``None`` without ``psutil``."""
    if psutil is None:
        return None
    monitor = Monitor(pid, Path(path), network=network)
    monitor.start()
    return monitor


def read_file(path: str | os.PathLike[str]) -> dict[str, Any] | None:
    """The readings a wrapper wrote, or ``None``: no run yet, no ``psutil``, or a file from another layout."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("samples"), list):
        return None
    return data
