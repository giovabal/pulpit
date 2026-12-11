"""What a task costs the machine while it runs: processor, memory, disk and network, read by the task's wrapper.

Every task the web interface launches runs under a small wrapper process (``runner.tasks._WRAPPER_SCRIPT``).
The wrapper loads this module **by file path** — it is not a Django process — and watches the command it
started: every :data:`READ_EVERY` seconds a :class:`Sampler` reads the command and every process under it
(a calibration's workers, a download helper), adds them up, and reads the whole machine beside them. The
readings go to ``tmp/runner_<task>.resources.json``, which the pages draw as graphs under the log
(``runner/static/runner/js/resources.js``), and when the command ends the wrapper prints
:meth:`Monitor.finish`'s one line as the last line of the log.

Nothing here imports Django or the project: the wrapper must start whatever the state of the code it launches.
Without ``psutil`` there is no monitor, no graph and no line, and the task runs as before.

For the tasks that talk to Telegram the launch also asks for the **network** (:data:`NETWORK_ENV`): what the
machine receives and sends, as one more graph and in the closing line. The system counts traffic per interface,
not per process, so these are the whole machine's figures (:class:`NetworkCounter`).

The **disk** is read twice over. What the task itself reads from and writes to storage, all its processes
together, is one more graph and two figures of the closing line, where the system counts it per process
(:data:`DISK_ACTIVITY`, :class:`DiskCounter`) and for the tasks the launch asks it for (:data:`DISK_ENV`: a
search or a calibration hardly touches the disk). And the room left on the disks the task writes to — the
launch names the folders (:data:`PLACES_ENV`) — is told in the closing line of every task, with a sentence
more when a disk is nearly full (:class:`DiskSpace`).

A run of any length is kept in at most :data:`MAX_POINTS` points (:class:`History`): past that, neighbouring
points are merged two by two and each later point covers twice as many readings. A merged point keeps the
*mean* processor use of what it covers and the *largest* memory, so a peak never disappears from the graph.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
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
#: Below this many cores a figure is written with two decimals (from 0.095 on, one decimal reads 0.1).
SMALL_CORES = 0.095
#: The environment variables through which ``runner.tasks.launch`` tells the wrapper where this module is and
#: where the readings go. Without them (a wrapper started by hand, a test) nothing is watched.
MODULE_ENV = "PULPIT_RESOURCES_MODULE"
FILE_ENV = "PULPIT_RESOURCES_FILE"
#: Set to ``1`` by the launch of a task whose network use is worth reading (``runner.tasks.NETWORK_TASKS``).
NETWORK_ENV = "PULPIT_RESOURCES_NETWORK"
#: Set to ``1`` by the launch of a task whose own reading and writing of the disk is worth reading
#: (``runner.tasks.DISK_TASKS``); the room left on the disks is read for every task.
DISK_ENV = "PULPIT_RESOURCES_DISK"
#: Set by the launch to the folders a task writes in, as JSON ``{name: path}`` (``runner.tasks.written_places``):
#: the disks whose free room is read. A name is written as it reads in a sentence ("the media").
PLACES_ENV = "PULPIT_RESOURCES_PLACES"
#: Every variable the launch sets for the wrapper, and withdraws when the monitor is switched off.
LAUNCH_ENV = (MODULE_ENV, FILE_ENV, NETWORK_ENV, DISK_ENV, PLACES_ENV)
#: Whether the system counts, per process, the bytes that go to and come from storage. Linux does
#: (``/proc/<pid>/io``). Windows counts every read and write of a process, a socket's and a pipe's too, and
#: macOS counts nothing per process: there the task's disk activity is not read.
DISK_ACTIVITY = sys.platform.startswith("linux")
#: A disk is nearly full with less than this many bytes free, or less than this share of a smaller disk.
LOW_SPACE_BYTES = 10 * 1024**3
LOW_SPACE_SHARE = 0.1
#: The free room of a disk is said to have changed over a run from this many bytes on.
SPACE_CHANGE_BYTES = 1024**2
#: Layout version of the file, for the page.
VERSION = 1


class Reading(NamedTuple):
    """One look at the task and at the machine. Processor figures are cores in use over the ``seconds`` since
    the reading before (1.0 = one core kept busy); memory figures are bytes at the moment of the reading;
    ``received`` and ``sent`` are the machine's network traffic over those seconds, ``read`` and ``written``
    what the task took from and gave to storage, all four in bytes a second (zero when not read)."""

    seconds: float
    cpu: float
    memory: int
    machine_cpu: float
    machine_memory: int
    processes: int = 0
    swap: int = 0
    received: float = 0.0
    sent: float = 0.0
    read: float = 0.0
    written: float = 0.0


def merged(readings: list[Reading]) -> Reading:
    """Several consecutive readings as one: the time they cover, the mean processor use, network traffic and
    disk activity over it (each reading weighing its own seconds) and the largest memory."""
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
        read=mean("read"),
        written=mean("written"),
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


def storage_counters(process: Any) -> tuple[int, int] | None:
    """Bytes a process has read from and written to storage since it started, or ``None`` where that cannot
    be read: a system that does not count it, a process that has ended or waits to be collected."""
    if not DISK_ACTIVITY:
        return None
    try:
        counters = process.io_counters()
    except Exception:  # gone, not ours to read, or a kernel built without the count
        return None
    return int(counters.read_bytes), int(counters.write_bytes)


class DiskCounter:
    """What a task reads from and writes to storage between two reads, all its processes together.

    Linux keeps the count per process and, when a process ends and its parent collects it, adds what it read
    and wrote to the parent's count. So the sum over the task's processes keeps a finished helper's share, and
    adding up each process's own progress would count that share twice: the sum is what is followed. It dips
    while a finished process waits to be collected (its count cannot be read then) and comes back with the
    parent's, so only what goes past the highest sum seen so far is new.

    The count is of storage, not of files: data the system already holds in memory is not read again, written
    data counts when the task hands it over (before it reaches the disk), and a folder kept in memory counts
    nothing.
    """

    def __init__(self, start: tuple[int, int]) -> None:
        self._most = start

    def since(self, total: tuple[int, int]) -> tuple[int, int]:
        """Bytes read and written since the call before, given the sum over the task's processes now."""
        read = max(0, total[0] - self._most[0])
        written = max(0, total[1] - self._most[1])
        self._most = (max(total[0], self._most[0]), max(total[1], self._most[1]))
        return read, written


def existing_folder(path: str) -> str | None:
    """The path itself or, where it has not been made yet (an export folder before the first export), the
    nearest folder above it that exists; ``None`` for a path that is not absolute."""
    current = Path(path)
    if not current.is_absolute():
        return None
    while not current.exists():
        if current.parent == current:
            return None
        current = current.parent
    return str(current)


def device_of(folder: str) -> int:
    """The disk a folder is on, as the system numbers it."""
    return os.stat(folder).st_dev


def listed(names: list[str]) -> str:
    """``the media``, ``the media and the database``, ``the media, the exports and the database``."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


class Volume:
    """One disk a task writes to: the places on it, its size, and its free room when watching began
    (``before``), at the last reading (``free``) and at its lowest."""

    def __init__(self, path: str, total: int, free: int) -> None:
        self.names: list[str] = []
        self.path = path
        self.total = total
        self.before = self.free = self.lowest = free

    @property
    def low(self) -> bool:
        return self.free < min(LOW_SPACE_BYTES, self.total * LOW_SPACE_SHARE)

    @property
    def change(self) -> int:
        """Bytes of free room gained (positive) or lost over the run, whoever wrote or deleted them."""
        return self.free - self.before

    def as_dict(self) -> dict[str, Any]:
        return {
            "names": self.names,
            "total": self.total,
            "free": self.free,
            "before": self.before,
            "lowest": self.lowest,
            "low": self.low,
        }


class DiskSpace:
    """The room left on the disks a task writes to. ``places`` names the folders (``{"the media": "/…"}``);
    those on one disk make one :class:`Volume`, in the order given. It is the disk's room, whoever fills it:
    the system has no count of it per process."""

    def __init__(self, places: dict[str, str] | None = None) -> None:
        self.volumes: list[Volume] = []
        by_device: dict[int, Volume] = {}
        for name, path in (places or {}).items():
            folder = existing_folder(path)
            if folder is None:
                continue
            try:
                device = device_of(folder)
                usage = shutil.disk_usage(folder)
            except OSError:
                continue
            if device not in by_device:
                by_device[device] = Volume(folder, int(usage.total), int(usage.free))
                self.volumes.append(by_device[device])
            by_device[device].names.append(name)

    def read(self) -> None:
        """Read the free room of every disk again; one that cannot be read keeps its last figure."""
        for volume in self.volumes:
            with contextlib.suppress(OSError):
                volume.free = int(shutil.disk_usage(volume.path).free)
                volume.lowest = min(volume.lowest, volume.free)

    def told(self) -> list[str]:
        """Each disk in words: ``1.98 TB free (3.1 GB less than before the run)``, and with several disks
        ``512 GB free for the media``."""
        several = len(self.volumes) > 1
        words = []
        for volume in self.volumes:
            text = f"{size(volume.free)} free"
            if several:
                text += f" for {listed(volume.names)}"
            if abs(volume.change) >= SPACE_CHANGE_BYTES:
                text += f" ({size(abs(volume.change))} {'less' if volume.change < 0 else 'more'} than before the run)"
            words.append(text)
        return words

    def nearly_full(self) -> list[str]:
        """A sentence for each disk that is nearly full."""
        several = len(self.volumes) > 1
        return [
            f"The disk{' of ' + listed(volume.names) if several else ''} is nearly full: {size(volume.free)} free."
            for volume in self.volumes
            if volume.low
        ]


class Sampler:
    """Reads a process and everything it started, and the machine around it (its network too, when asked).
    ``disk`` false leaves the task's own disk activity unread."""

    def __init__(self, pid: int, network: bool = False, disk: bool = True) -> None:
        self.root = psutil.Process(pid)
        self.network = NetworkCounter() if network else None
        self._reads_disk = disk
        self.cores = psutil.cpu_count() or 1
        self.memory_total = int(psutil.virtual_memory().total)
        # What each process had spent when watching began: only what is spent from here on is the run's.
        found = self._processes()
        self._spent: dict[tuple[int, float], float] = {key: spent for key, spent, _, _ in found}
        self._at = time.monotonic()
        # The task's disk activity, where the system counts it and when it is asked for: from what its
        # processes had read and written when watching began.
        self._disk_start = self._storage(found)
        self.disk = DiskCounter(self._disk_start) if self._disk_start is not None else None
        # The process this runs in, the wrapper: once the command has ended, the system adds the command's
        # count to its own. Kept as of the last reading, to tell the two apart then (disk_of_the_run).
        self._watcher = psutil.Process()
        self._collects = self.disk is not None and self._is_child()
        self._watcher_disk = storage_counters(self._watcher) if self._collects else None
        # Kept here and not left to psutil.cpu_percent, which measures per calling thread: its first answer
        # in the monitor's thread would be zero.
        self._machine = machine_times()

    def _is_child(self) -> bool:
        try:
            return self.root.ppid() == os.getpid()
        except psutil.Error:
            return False

    def _processes(self) -> list[tuple[tuple[int, float], float, int, tuple[int, int] | None]]:
        """The task's processes alive now, a parent before its children: ``((pid, start), processor seconds
        spent, resident bytes, storage bytes (read, written) or None)``. The start time is part of the key
        because the system gives a pid again."""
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
            storage = storage_counters(process) if self._reads_disk else None
            found.append((key, times.user + times.system, resident, storage))
        return found

    @staticmethod
    def _storage(found: list[tuple[Any, float, int, tuple[int, int] | None]]) -> tuple[int, int] | None:
        """The sum of the processes' storage counts; ``None`` when none could be read."""
        counts = [storage for _, _, _, storage in found if storage is not None]
        if not counts:
            return None
        return sum(count[0] for count in counts), sum(count[1] for count in counts)

    def note_watcher(self) -> None:
        """Take the watcher's own storage count again: called after the monitor has written its file, so that
        the file is not taken for the task's writing."""
        if self._collects:
            self._watcher_disk = storage_counters(self._watcher) or self._watcher_disk

    def disk_of_the_run(self) -> tuple[int, int] | None:
        """What the command and its processes read and wrote in all, once the command has ended and this
        process has collected it: the system has then added the command's whole count to this process's,
        the seconds after the last reading included. ``None`` where that is not how the run was started."""
        now = storage_counters(self._watcher) if self._collects else None
        if now is None or self._watcher_disk is None or self._disk_start is None:
            return None
        return (
            max(0, now[0] - self._watcher_disk[0] - self._disk_start[0]),
            max(0, now[1] - self._watcher_disk[1] - self._disk_start[1]),
        )

    def read(self) -> Reading:
        now = time.monotonic()
        seconds = max(now - self._at, 1e-6)
        self._at = now
        memory, spent, alive = 0, 0.0, {}
        found = self._processes()
        for key, total, resident, _ in found:
            # A process first seen now started since the last reading: all it has spent counts.
            spent += max(0.0, total - self._spent.get(key, 0.0))
            memory += resident
            alive[key] = total
        self._spent = alive
        storage = self._storage(found) if self.disk else None
        read, written = self.disk.since(storage) if storage is not None else (0, 0)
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
            read=read / seconds,
            written=written / seconds,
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
    """Bytes as ``300 KB``, ``850 MB``, ``6.2 GB`` or ``1.98 TB`` (1 GB = 1024 MB, as the system's own tools
    count)."""
    megabytes = count / 1024**2
    if round(count / 1024) < 1024:  # by what is written: a total a hair under 1 MB is "1 MB", not "1024 KB"
        return f"{count / 1024:.0f} KB"
    if megabytes < 1000:
        return f"{megabytes:.0f} MB"
    gigabytes = megabytes / 1024
    return f"{gigabytes:.1f} GB" if gigabytes < 1000 else f"{gigabytes / 1024:.2f} TB"


def cores(count: float) -> str:
    """Cores in use, one decimal: ``0.9``, ``7.2`` — two under a tenth of a core, ``0.05``: a task that
    mostly waits (a crawl) would otherwise read as ``0.0`` or ``0.1`` whatever it took."""
    return f"{count:.2f}" if count < SMALL_CORES else f"{count:.1f}"


class Monitor(threading.Thread):
    """Watches a task from its wrapper: a reading every ``every`` seconds, the file rewritten after each, and
    the closing line when the task has ended. A failed reading is skipped: a monitor never takes its task
    down. ``network`` adds the machine's traffic to the readings, the file and the line; ``disk`` false leaves
    the task's own disk activity out of them; ``places`` names the folders whose disks' free room is read
    (``{name: path}``)."""

    def __init__(
        self,
        pid: int,
        path: Path,
        every: float = READ_EVERY,
        limit: int = MAX_POINTS,
        network: bool = False,
        disk: bool = True,
        places: dict[str, str] | None = None,
    ) -> None:
        super().__init__(name="pulpit-resources", daemon=True)
        self.path = Path(path)
        self.every = every
        self.network = network
        self.sampler = Sampler(pid, network=network, disk=disk)
        #: Whether the task's own disk activity is read: asked for, and counted per process by the system.
        self.disk = self.sampler.disk is not None
        self.space = DiskSpace(places)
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
        self.disk_read = 0.0
        self.disk_written = 0.0
        self.peak_read = 0.0
        self.peak_written = 0.0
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
                self.sampler.note_watcher()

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
        self.disk_read += reading.read * reading.seconds
        self.disk_written += reading.written * reading.seconds
        self.peak_read = max(self.peak_read, reading.read)
        self.peak_written = max(self.peak_written, reading.written)
        self.space.read()
        return reading

    # ── what the pages read ──────────────────────────────────────────────────────────────────────────────

    def as_dict(self) -> dict[str, Any]:
        """The file: the machine's size, the last reading, the peaks, and the run as points
        ``[seconds since the start, task cores, task bytes, machine cores, machine bytes]`` — with the network,
        two more: ``bytes a second received, sent``, and ``network`` holds the run's totals; with the task's
        disk activity, two more after those (zeros stand for a network that is not read, so that a column
        means the same in every file): ``bytes a second read, written``, and ``disk`` holds the totals.
        ``space`` lists the disks the task writes to (:meth:`Volume.as_dict`)."""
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
            if self.network or self.disk:
                sample += [round(point.received), round(point.sent)]
            if self.disk:
                sample += [round(point.read), round(point.written)]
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
        if self.disk:
            if now:
                now.update(read=round(last.read), written=round(last.written))
            peak.update(read=round(self.peak_read), written=round(self.peak_written))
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
            # What the task itself read from and wrote to storage, in bytes; None where that is not counted
            # or not asked for.
            "disk": {"read": round(self.disk_read), "written": round(self.disk_written)} if self.disk else None,
            # The disks the task writes to, and the room on each.
            "space": [volume.as_dict() for volume in self.space.volumes],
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
        # The same for the disk: the command's whole count, which the system has now added to the wrapper's.
        whole = self.sampler.disk_of_the_run() if self.disk else None
        if whole:
            self.disk_read = max(self.disk_read, whole[0])
            self.disk_written = max(self.disk_written, whole[1])
        self.space.read()
        if not self.readings:
            return None
        self.write()
        return self.report()

    def report(self) -> str:
        """``Resources used: 12 min 40 s; processor time 1 h 31 min (7.2 of 16 cores on average, 11.8 at most);
        memory 6.2 GB at most, of the machine's 31.3 GB.`` — with the disk, ``…; disk: 210 MB read, 3.2 GB
        written, 1.98 TB free (3.1 GB less than before the run)`` (the first two the task's own, the room the
        disk's; each disk named when the task writes to several), and with the network ``…; network, whole
        machine: 1.2 GB received, 40 MB sent.`` Worded so that the panel's keyword colouring
        (``runner.tasks._classify_line``) leaves it plain; in yellow, with one more sentence each, when the
        machine's swap grew during the run and when a disk is nearly full."""
        elapsed = max(self.elapsed, 1e-6)
        line = (
            f"Resources used: {duration(self.elapsed)}; "
            f"processor time {duration(self.cpu_seconds)} "
            f"({cores(self.cpu_seconds / elapsed)} of {self.sampler.cores} cores on average, "
            f"{cores(self.peak_cpu)} at most); "
            f"memory {size(self.peak_memory)} at most, of the machine's {size(self.sampler.memory_total)}"
        )
        disk = [f"{size(self.disk_read)} read, {size(self.disk_written)} written"] if self.disk else []
        disk += self.space.told()
        if disk:
            line += f"; disk: {', '.join(disk)}"
        if self.network:
            line += f"; network, whole machine: {size(self.received)} received, {size(self.sent)} sent"
        line += "."
        notes = []
        if self.swap_growth >= SWAP_NOTE_BYTES:
            notes.append(f"The machine's swap grew by {size(self.swap_growth)} meanwhile: it ran short of memory.")
        notes += self.space.nearly_full()
        if notes:
            return f"\x1b[33m{line} {' '.join(notes)}\x1b[0m"
        return line


def places_from(text: str | None) -> dict[str, str]:
    """The folders a launch names (:data:`PLACES_ENV`, JSON ``{name: path}``); none for anything else."""
    try:
        places = json.loads(text) if text else {}
    except ValueError:
        return {}
    if not isinstance(places, dict):
        return {}
    return {str(name): path for name, path in places.items() if isinstance(path, str)}


def watch(
    pid: int,
    path: str | os.PathLike[str],
    network: bool = False,
    places: dict[str, str] | None = None,
    disk: bool = True,
) -> Monitor | None:
    """Start watching the process ``pid`` and everything it starts, writing to ``path`` — the machine's
    network too with ``network``, the task's own disk activity unless ``disk`` is false, and the free room of
    the disks holding ``places``; ``None`` without ``psutil``."""
    if psutil is None:
        return None
    monitor = Monitor(pid, Path(path), network=network, disk=disk, places=places)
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
