"""Tests for runner: task state machine, log parsing, launch/abort guards, views, and _build_args."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import skipIf
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.urls import reverse

from runner.views import UnsafeArgumentError, _build_args
from webapp.models import SearchTerm

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_meta(tmp_dir: Path, task: str, **kwargs) -> None:
    defaults = {"start_time": "2026-01-01T00:00:00+00:00", "end_time": None, "args": [], "pid": None, "exit_code": None}
    (tmp_dir / f"runner_{task}.meta.json").write_text(json.dumps({**defaults, **kwargs}))


class _TmpMixin:
    """Redirect runner._TMP_DIR to a throwaway directory for each test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._td.name)
        self._patcher = patch("runner.tasks._TMP_DIR", new=self.tmp_dir)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self._td.cleanup()


class FakePost(dict):
    """Minimal POST-data stand-in: dict with a getlist() method."""

    def getlist(self, key):
        v = self.get(key, [])
        return v if isinstance(v, list) else [v]


# ---------------------------------------------------------------------------
# runner/tasks.py — get_status
# ---------------------------------------------------------------------------


class GetStatusIdleTests(_TmpMixin, TestCase):
    def test_no_meta_file_returns_idle(self):
        from runner.tasks import get_status

        s = get_status("crawl_channels")
        self.assertEqual(s["status"], "idle")
        self.assertIsNone(s["pid"])
        self.assertIsNone(s["exit_code"])
        self.assertEqual(s["args"], [])

    def test_corrupt_meta_returns_idle(self):
        from runner.tasks import get_status

        (self.tmp_dir / "runner_crawl_channels.meta.json").write_text("NOT JSON{")
        self.assertEqual(get_status("crawl_channels")["status"], "idle")


class GetStatusTerminalTests(_TmpMixin, TestCase):
    def test_exit_zero_is_done(self):
        from runner.tasks import get_status

        _write_meta(self.tmp_dir, "structural_analysis", pid=1, exit_code=0, end_time="2026-01-01T01:00:00+00:00")
        s = get_status("structural_analysis")
        self.assertEqual(s["status"], "done")
        self.assertEqual(s["exit_code"], 0)

    def test_nonzero_exit_is_failed(self):
        from runner.tasks import get_status

        _write_meta(self.tmp_dir, "structural_analysis", pid=1, exit_code=2)
        self.assertEqual(get_status("structural_analysis")["status"], "failed")

    def test_returns_stored_args(self):
        from runner.tasks import get_status

        _write_meta(self.tmp_dir, "search_channels", exit_code=0, args=["--amount", "5"])
        self.assertEqual(get_status("search_channels")["args"], ["--amount", "5"])


class GetStatusRunningTests(_TmpMixin, TestCase):
    def test_live_pid_no_exit_code_is_running(self):
        import os

        from runner.tasks import get_status

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        self.assertEqual(get_status("crawl_channels")["status"], "running")

    def test_dead_pid_no_exit_code_is_failed(self):
        from runner.tasks import get_status

        _write_meta(self.tmp_dir, "crawl_channels", pid=99999)
        with patch("runner.tasks._is_running", return_value=False):
            self.assertEqual(get_status("crawl_channels")["status"], "failed")


# ---------------------------------------------------------------------------
# runner/tasks.py — get_log_lines
# ---------------------------------------------------------------------------


class GetLogLinesTests(_TmpMixin, TestCase):
    def _write_log(self, task: str, content: bytes) -> None:
        (self.tmp_dir / f"runner_{task}.log").write_bytes(content)

    def test_no_file_returns_empty(self):
        from runner.tasks import get_log_lines

        lines, offset = get_log_lines("crawl_channels")
        self.assertEqual(lines, [])
        self.assertEqual(offset, 0)

    @staticmethod
    def _texts(lines: list[dict]) -> list[str]:
        return [line["text"] for line in lines]

    def test_plain_lines_returned(self):
        from runner.tasks import get_log_lines

        self._write_log("structural_analysis", b"line one\nline two\nline three\n")
        lines, offset = get_log_lines("structural_analysis")
        self.assertEqual(self._texts(lines), ["line one", "line two", "line three"])
        self.assertEqual([line["cls"] for line in lines], ["", "", ""])
        self.assertGreater(offset, 0)

    def test_ansi_escapes_stripped(self):
        from runner.tasks import get_log_lines

        self._write_log("structural_analysis", b"\x1b[32mGreen text\x1b[0m\n")
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(self._texts(lines), ["Green text"])

    def test_ansi_colour_classifies_severity(self):
        from runner.tasks import get_log_lines

        # Django style markup (DJANGO_COLORS=dark + --force-color): the SGR
        # colour decides the class even when the wording matches no keyword.
        self._write_log(
            "structural_analysis",
            b"\x1b[33;1mCould not resolve entity for X\x1b[0m\n"
            b"\x1b[31;1mfatal: cannot continue\x1b[0m\n"
            b"\x1b[32;1mCrawl finished.\x1b[0m\n",
        )
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual([line["cls"] for line in lines], ["line-warning", "line-error", "line-success"])

    def test_ansi_colour_beats_keyword_fallback(self):
        from runner.tasks import get_log_lines

        # A handled, WARNING-styled line mentioning "Error" must stay yellow.
        self._write_log("structural_analysis", b"\x1b[33;1mError fetching messages for X: timeout\x1b[0m\n")
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(lines[0]["cls"], "line-warning")

    def test_keyword_fallback_for_unstyled_lines(self):
        from runner.tasks import get_log_lines

        self._write_log(
            "structural_analysis",
            b"Traceback (most recent call last):\nplain progress\ndone\nSkipping channel 1\n",
        )
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(
            [line["cls"] for line in lines],
            ["line-error", "", "line-success", "line-warning"],
        )

    def test_keyword_fallback_ignores_channel_title(self):
        from runner.tasks import get_log_lines

        # Per-channel progress lines embed the channel's own title, which is
        # free text: a channel named "COMEDY OF ERRORS | fans" must not
        # paint its whole crawl red. Only the status after the last " | "
        # counts; lines without a title are still read in full.
        self._write_log(
            "crawl_channels",
            b"[532/1896] [id=710] COMEDY OF ERRORS | fans | fetching profile pictures\n"
            b"[532/1896] [id=710] COMEDY OF ERRORS | fans | messages processed: 120728\n"
            b"[532/1896] [id=710] COMEDY OF ERRORS | fans | completed (1 new messages, 0 downloaded images)\n"
            b"[533/1896] [id=711] Skipping Club | error fetching messages\n"
            b"[534/1896] resolving forwarded channels \xe2\x80\xa6 3/31\n",
        )
        lines, _ = get_log_lines("crawl_channels")
        self.assertEqual([line["cls"] for line in lines], ["", "", "line-success", "line-error", ""])

    def test_carriage_return_keeps_last_segment(self):
        from runner.tasks import get_log_lines

        # Progress-bar style: earlier content overwritten by CR; only final segment shown.
        self._write_log("structural_analysis", b"loading\rprogress 50%\rprogress 100%\n")
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(self._texts(lines), ["progress 100%"])

    def test_carriage_return_classifies_visible_segment_only(self):
        from runner.tasks import get_log_lines

        # The styled segment was overwritten by an unstyled one: no colour.
        self._write_log("structural_analysis", b"\x1b[31;1mbad\x1b[0m\rall good now\n")
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(lines, [{"text": "all good now", "cls": ""}])

    def test_python_warning_lines_dropped(self):
        from runner.tasks import get_log_lines

        content = b"/home/user/app.py:42: DeprecationWarning: old api\n  old_function()\nnormal output\n"
        self._write_log("structural_analysis", content)
        lines, _ = get_log_lines("structural_analysis")
        self.assertEqual(self._texts(lines), ["normal output"])

    def test_offset_resumes_from_byte_position(self):
        from runner.tasks import get_log_lines

        self._write_log("structural_analysis", b"first\nsecond\n")
        _, offset = get_log_lines("structural_analysis")
        self._write_log("structural_analysis", b"first\nsecond\nthird\n")
        lines, _ = get_log_lines("structural_analysis", offset)
        self.assertEqual(self._texts(lines), ["third"])

    def test_empty_file_returns_empty_list(self):
        from runner.tasks import get_log_lines

        self._write_log("structural_analysis", b"")
        lines, offset = get_log_lines("structural_analysis")
        self.assertEqual(lines, [])


# ---------------------------------------------------------------------------
# runner/tasks.py — launch / abort guards
# ---------------------------------------------------------------------------


class LaunchGuardsTests(_TmpMixin, TestCase):
    def test_unknown_task_raises_value_error(self):
        from runner.tasks import launch

        with self.assertRaises(ValueError):
            launch("no_such_command", [])

    def test_already_running_raises_runtime_error(self):
        import os

        from runner.tasks import launch

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        with self.assertRaises(RuntimeError):
            launch("crawl_channels", [])

    def test_launch_writes_meta_with_pid(self):
        from runner.tasks import launch

        mock_proc = MagicMock()
        mock_proc.pid = 12345
        with patch("runner.tasks.subprocess.Popen", return_value=mock_proc):
            launch("search_channels", ["--amount", "5"])
        meta = json.loads((self.tmp_dir / "runner_search_channels.meta.json").read_text())
        self.assertEqual(meta["pid"], 12345)
        self.assertEqual(meta["args"], ["--amount", "5"])
        self.assertIsNone(meta["exit_code"])

    def test_launch_forces_color_without_recording_it(self):
        from runner.tasks import launch

        mock_proc = MagicMock()
        mock_proc.pid = 12345
        with patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen:
            launch("search_channels", ["--amount", "5"])
        # --force-color makes Django emit the self.style.* ANSI codes into the
        # pipe (severity classification reads them); it is an implementation
        # detail of the runner, so it must not leak into the user-visible args.
        wrapper_cmd = mock_popen.call_args.args[0]
        self.assertIn("--force-color", wrapper_cmd)
        self.assertEqual(mock_popen.call_args.kwargs["env"]["DJANGO_COLORS"], "dark")
        meta = json.loads((self.tmp_dir / "runner_search_channels.meta.json").read_text())
        self.assertNotIn("--force-color", meta["args"])

    def test_launch_points_the_command_to_a_fresh_cleanup_note(self):
        from runner.control import CLEANUP_ENV
        from runner.tasks import launch

        note = self.tmp_dir / "runner_structural_analysis.cleanup.json"
        note.write_text("{}")  # left by a run whose wrapper died too
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        with patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen:
            launch("structural_analysis", [])
        self.assertEqual(mock_popen.call_args.kwargs["env"][CLEANUP_ENV], str(note))
        self.assertFalse(note.exists())

    def test_launch_tells_the_wrapper_where_the_resource_readings_go(self):
        from runner import resources
        from runner.tasks import launch

        readings = self.tmp_dir / "runner_calibrate.resources.json"
        readings.write_text("{}")  # the previous run's: the page would draw them under the new log
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        with (
            override_settings(RESOURCE_MONITOR=True),
            patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen,
        ):
            launch("calibrate", [])
        env = mock_popen.call_args.kwargs["env"]
        self.assertEqual(env[resources.FILE_ENV], str(readings))
        self.assertEqual(Path(env[resources.MODULE_ENV]).name, "resources.py")
        self.assertFalse(readings.exists())
        # The folders whose disks' free room is read, each under the name the closing line gives it.
        places = resources.places_from(env[resources.PLACES_ENV])
        self.assertEqual(places["the temporary files"], str(self.tmp_dir))
        self.assertLessEqual({"the media", "the exports"}, set(places))

    def test_the_places_a_task_writes_in(self):
        from runner import tasks

        fake = MagicMock()
        fake.MEDIA_ROOT, fake.BASE_DIR = "/data/media", "/srv/pulpit"
        fake.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "/srv/pulpit/db.sqlite3"}}
        with patch("runner.tasks.settings", fake):
            self.assertEqual(
                tasks.written_places(),
                {
                    "the media": "/data/media",
                    "the database": "/srv/pulpit/db.sqlite3",
                    "the exports": "/srv/pulpit/exports",
                    "the temporary files": str(self.tmp_dir),
                },
            )
            # A database server keeps its data where this process cannot tell; a database in memory is nowhere.
            for database in (
                {"ENGINE": "django.db.backends.postgresql", "NAME": "pulpit"},
                {"ENGINE": "django.db.backends.sqlite3", "NAME": "file:memorydb_default?mode=memory&cache=shared"},
            ):
                fake.DATABASES = {"default": database}
                self.assertNotIn("the database", tasks.written_places())

    def test_a_monitor_switched_off_tells_the_wrapper_nothing(self):
        from runner import resources
        from runner.tasks import launch

        ours = resources.LAUNCH_ENV
        self.assertIn(resources.DISK_ENV, ours)
        stale = self.tmp_dir / "runner_crawl_channels.resources.json"
        stale.write_text("{}")  # of a run made while it was on
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        # Whatever the server's own environment holds.
        with (
            override_settings(RESOURCE_MONITOR=False),
            patch.dict("os.environ", dict.fromkeys(ours, "1")),
            patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen,
        ):
            launch("crawl_channels", [])
        self.assertFalse(set(ours) & set(mock_popen.call_args.kwargs["env"]))
        self.assertFalse(stale.exists())

    def test_the_network_is_read_for_the_tasks_that_talk_to_telegram(self):
        from runner import resources
        from runner.tasks import NETWORK_TASKS, TASK_NAMES, launch

        self.assertEqual(NETWORK_TASKS, {"crawl_channels", "search_channels"})
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        asked = {}
        # Said for every task, yes or no: a value in the server's own environment must not decide.
        with override_settings(RESOURCE_MONITOR=True), patch.dict("os.environ", {resources.NETWORK_ENV: "1"}):
            for task in TASK_NAMES:
                with patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen:
                    launch(task, [])
                asked[task] = mock_popen.call_args.kwargs["env"][resources.NETWORK_ENV]
        self.assertEqual({task for task, answer in asked.items() if answer == "1"}, set(NETWORK_TASKS))
        self.assertEqual(set(asked.values()), {"0", "1"})

    def test_the_disk_activity_is_read_for_the_tasks_that_work_the_disk(self):
        from runner import resources
        from runner.tasks import DISK_TASKS, TASK_NAMES, launch

        # A search talks to Telegram and a calibration computes: neither has a disk graph.
        self.assertEqual(set(TASK_NAMES) - DISK_TASKS, {"search_channels", "calibrate"})
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        asked = {}
        with override_settings(RESOURCE_MONITOR=True), patch.dict("os.environ", {resources.DISK_ENV: "1"}):
            for task in TASK_NAMES:
                with patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen:
                    launch(task, [])
                env = mock_popen.call_args.kwargs["env"]
                asked[task] = env[resources.DISK_ENV]
                # The room left on the disks is read whatever the task.
                self.assertIn(resources.PLACES_ENV, env)
        self.assertEqual({task for task, answer in asked.items() if answer == "1"}, set(DISK_TASKS))
        self.assertEqual(set(asked.values()), {"0", "1"})


class AbortGuardsTests(_TmpMixin, TestCase):
    def test_unknown_task_returns_false(self):
        from runner.tasks import abort

        self.assertFalse(abort("no_such_command"))

    def test_not_running_task_returns_false(self):
        from runner.tasks import abort

        _write_meta(self.tmp_dir, "structural_analysis", exit_code=0)
        self.assertFalse(abort("structural_analysis"))

    def test_running_task_sends_sigterm(self):
        import os
        import signal

        from runner.tasks import abort

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        with patch("runner.tasks.os.kill") as mock_kill:
            result = abort("crawl_channels")
        self.assertTrue(result)
        # os.kill is also called with signal 0 inside _is_running; assert SIGTERM was sent.
        mock_kill.assert_any_call(os.getpid(), signal.SIGTERM)

    def test_process_already_gone_returns_false(self):
        import os

        from runner.tasks import abort

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        with patch("runner.tasks.os.kill", side_effect=ProcessLookupError):
            self.assertFalse(abort("crawl_channels"))


# ---------------------------------------------------------------------------
# operations.html — Previous exports → load options
# ---------------------------------------------------------------------------


class LoadExportOptionsTests(TestCase):
    """*Previous exports* fills the Structural Analysis form from an export's ``summary.json``, field by field
    (``opsLoadExportOptions``). An option the summary records and the form posts, and the loader leaves out,
    silently keeps the form's own value: the run made from "the options of that export" is another analysis."""

    #: Recorded options the loader restores through code of their own, not a field of their name.
    OWN_CODE = frozenset({"measures", "community_strategies", "channel_types"})

    @staticmethod
    def _loader() -> tuple[str, str]:
        import runner

        template = (Path(runner.__file__).parent / "templates" / "runner" / "operations.html").read_text("utf-8")
        loader = template[template.index("window.opsLoadExportOptions = function") :]
        return template, loader[: loader.index("\n  };")]

    def test_every_recorded_option_the_form_posts_is_restored(self) -> None:
        import re

        from network import exporter
        from runner.views import TASK_ARG_SPECS

        template, loader = self._loader()
        with tempfile.TemporaryDirectory() as root:
            exporter.write_summary_json(root, "study", {}, 0, 0)
            recorded = set(json.loads((Path(root) / "summary.json").read_text("utf-8"))["options"])
        posted = {spec[1] for spec in TASK_ARG_SPECS["structural_analysis"] if len(spec) > 1}
        on_the_page = set(re.findall(r'name="([a-z0-9_]+)"', template))
        restored = set(re.findall(r"set(?:Check|Val|Multi|Radio)\('([a-z0-9_]+)'", loader))
        restored |= set(re.findall(r"\[name=\"([a-z0-9_]+)\"\]", loader))
        left_out = (recorded & posted & on_the_page) - restored - self.OWN_CODE
        self.assertEqual(left_out, set(), "Restore these in opsLoadExportOptions (operations.html).")
        # The ones this was written for: they were recorded, posted, and never restored.
        expected = {"coordination_2d", "coordination_3d", "coordination_window", "coordination_min_events"}
        expected |= {"coordination_backbone_alpha", "interest_structural", "interest_window_days"}
        expected |= {"interest_include_mentions", "include_lost", "include_private", "filter_labels"}
        self.assertTrue(expected <= restored, expected - restored)
        # And the loader names no field the page does not have.
        self.assertEqual(restored - on_the_page, set())

    def test_the_loader_ends_by_following_the_boxes(self) -> None:
        # A parameter that hangs on a box (data-requires-flag) is enabled or not by the box as loaded.
        _template, loader = self._loader()
        self.assertLess(loader.rindex("setCheck("), loader.index("syncLinkedInputs();"))
        self.assertLess(loader.index("syncLinkedInputs();"), loader.index("showToast('Options loaded"))


# ---------------------------------------------------------------------------
# runner/views.py — OperationsView
# ---------------------------------------------------------------------------


class OperationsViewTests(TestCase):
    def test_get_returns_200(self):
        resp = self.client.get(reverse("operations"))
        self.assertEqual(resp.status_code, 200)

    def test_the_coordination_backbone_is_offered_and_off(self):
        html = self.client.get(reverse("operations")).content.decode()
        field = html.split('name="coordination_backbone_alpha"', 1)[1].split(">", 1)[0]
        self.assertIn('value="0.0"', field)
        self.assertIn('max="0.99"', field)

    def test_the_wayback_search_can_be_ticked_only_with_the_retry_of_lost_messages(self):
        html = self.client.get(reverse("operations")).content.decode()
        box = html.split('name="search_wayback"', 1)[1].split(">", 1)[0]
        # The page greys the box out and leaves it out of the form until the box it names is ticked.
        self.assertIn('data-requires-flag="retry_lost_messages"', box)
        self.assertNotIn("checked", box)
        self.assertIn('name="retry_lost_messages"', html)
        # Ticked, both reach the command; a box that is not posted is sent as its --no- form.
        ticked = _build_args("crawl_channels", FakePost(retry_lost_messages="on", search_wayback="on"))
        self.assertIn("--search-wayback", ticked)
        self.assertIn("--retry-lost-messages", ticked)
        self.assertIn("--no-search-wayback", _build_args("crawl_channels", FakePost(retry_lost_messages="on")))

    def test_the_calibration_box_offers_pulpits_own_values_and_the_saved_ones(self):
        from webapp.models import Calibration

        Calibration.objects.create(name="Spring corpus", description="Checked in May", values={"reciprocal_swaps": 100})
        html = self.client.get(reverse("operations")).content.decode()
        box = html.split('<select name="calibration"', 1)[1].split("</select>", 1)[0]
        options = [line.strip() for line in box.splitlines() if "<option" in line]
        self.assertEqual(len(options), 2)
        self.assertIn('value=""', options[0])  # the first, chosen unless a saved form says otherwise
        self.assertIn("Pulpit's own values", options[0])
        self.assertIn("Swap attempts per tie 10", options[0])
        self.assertIn('value="Spring corpus"', options[1])
        self.assertIn("Swap attempts per tie, reciprocity kept 100", options[1])
        self.assertIn('data-timeline-step="none" data-timeline-window="" data-timeline="no timeline"', options[1])
        self.assertNotIn("selected", box)
        self.assertIn('name="confirm_calibration"', html)

    def test_every_task_offers_a_notification_when_its_run_ends(self):
        html = self.client.get(reverse("operations")).content.decode()
        for task in ("search_channels", "crawl_channels", "structural_analysis", "compare_analysis"):
            # Off, and without a name: the choice is the browser's own.
            self.assertIn(f'<input type="checkbox" id="notify-{task}">Notify me when the run ends', html)
            self.assertIn(f'id="notify-hint-{task}" role="status" hidden', html)
            # Under the card's buttons and outside the options form: never posted, so neither an argument of the
            # command nor written by Save as defaults.
            buttons, box, form = (html.index(f'id="{part}-{task}"') for part in ("abort", "notify", "form"))
            self.assertLess(buttons, box)
            self.assertLess(box, form)
        self.assertIn("runner/js/notify.js", html)

    def test_the_form_offers_to_calibrate_its_settings(self):
        html = self.client.get(reverse("operations")).content.decode()
        self.assertIn("calibrate-settings-btn", html)
        self.assertIn("Calibrate these settings", html)
        self.assertIn(reverse("operations-calibration-settings"), html)

    def test_the_calibration_box_says_which_timeline_a_calibration_is_for(self):
        from webapp.models import Calibration

        Calibration.objects.create(name="Windows", values={}, timeline_step="quarter", timeline_window=12)
        html = self.client.get(reverse("operations")).content.decode()
        self.assertIn(
            'data-timeline-step="quarter" data-timeline-window="12" data-timeline="timeline by quarter, windows of 12 months"',
            html,
        )

    @override_settings(SA_CALIBRATION="Spring corpus")
    def test_the_calibration_box_starts_on_the_one_the_defaults_name(self):
        from webapp.models import Calibration

        Calibration.objects.create(name="Spring corpus", values={})
        html = self.client.get(reverse("operations")).content.decode()
        box = html.split('<select name="calibration"', 1)[1].split("</select>", 1)[0]
        self.assertIn('value="Spring corpus"', box.split("selected")[0].rsplit("<option", 1)[1])

    def test_context_contains_all_four_tasks(self):
        resp = self.client.get(reverse("operations"))
        names = [t["name"] for t in resp.context["tasks"]]
        self.assertIn("search_channels", names)
        self.assertIn("crawl_channels", names)
        self.assertIn("structural_analysis", names)
        self.assertIn("compare_analysis", names)

    def test_cpm_chips_default_to_auto_resolution(self):
        # LEIDEN_CPM / LEIDEN_TEMPORAL have no fixed γ: the chip's resolution input starts empty (the
        # token builder then omits it → a bare token, γ = network density) and says so.
        import html
        import re

        resp = self.client.get(reverse("operations"))
        page = resp.content.decode()
        for strategy in ("LEIDEN_CPM", "LEIDEN_TEMPORAL"):
            with self.subTest(strategy=strategy):
                match = re.search(r'data-strategy="' + strategy + r'"[^>]*data-params=\'([^\']*)\'', page)
                self.assertIsNotNone(match)
                params = {p["name"]: p for p in json.loads(html.unescape(match.group(1)))}
                self.assertEqual(params["resolution"]["default"], "")
                self.assertIn("auto", params["resolution"]["placeholder"])
                self.assertIn("density", params["resolution"]["hint"])
        self.assertNotIn("around 0.05", page)

    def test_tasks_in_workflow_order(self):
        resp = self.client.get(reverse("operations"))
        names = [t["name"] for t in resp.context["tasks"]]
        self.assertLess(names.index("search_channels"), names.index("crawl_channels"))
        self.assertLess(names.index("crawl_channels"), names.index("structural_analysis"))
        self.assertLess(names.index("structural_analysis"), names.index("compare_analysis"))

    def test_context_caps_environment_level_at_the_deepest_registered(self):
        from webapp.models import Channel

        resp = self.client.get(reverse("operations"))
        self.assertEqual(resp.context["environment_deepest"], 0)
        self.assertContains(resp, 'name="environment_depth" id="environment_depth" value="0" min="0" max="0"')
        self.assertContains(resp, "No environment has been crawled yet.")
        Channel.objects.create(telegram_id=1, title="E1", environment_depth=1)
        Channel.objects.create(telegram_id=2, title="E3", environment_depth=3)
        resp = self.client.get(reverse("operations"))
        self.assertEqual(resp.context["environment_deepest"], 3)
        self.assertContains(resp, 'max="3"')
        self.assertContains(resp, "Deepest level crawled so far: 3.")

    def test_context_contains_container_groups_with_labels_only(self):
        from webapp.models import Label, LabelGroup

        continents = LabelGroup.objects.create(name="Continent", is_container=True)
        Label.objects.create(group=continents, name="Europe")
        LabelGroup.objects.create(name="Empty container", is_container=True)  # no labels → not offered
        LabelGroup.objects.create(name="Plain group")
        resp = self.client.get(reverse("operations"))
        names = [g.name for g in resp.context["container_groups"]]
        self.assertEqual(names, ["Continent"])


# ---------------------------------------------------------------------------
# runner/views.py — RunTaskView
# ---------------------------------------------------------------------------


class RunTaskViewTests(TestCase):
    def test_unknown_task_returns_404(self):
        resp = self.client.post(reverse("operations-run", args=["no_such_task"]))
        self.assertEqual(resp.status_code, 404)

    def test_already_running_returns_409(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "running"}):
            resp = self.client.post(reverse("operations-run", args=["structural_analysis"]))
        self.assertEqual(resp.status_code, 409)

    def test_launch_race_returns_409(self):
        # Another run started between the view's own check and the launch: launch refuses it.
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch", side_effect=RuntimeError("Task 'x' is already running (PID 1).")),
        ):
            resp = self.client.post(reverse("operations-run", args=["structural_analysis"]))
        self.assertEqual(resp.status_code, 409)

    def test_launch_error_returns_500_without_the_os_text(self):
        # The OS's text names the installation's paths: the page gets a message, the server log the rest.
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch", side_effect=PermissionError(13, "Permission denied", "/srv/secret/tmp")),
        ):
            resp = self.client.post(reverse("operations-run", args=["structural_analysis"]))
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("/srv/secret", resp.json()["error"])

    def test_successful_launch_returns_started(self):
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            resp = self.client.post(reverse("operations-run", args=["structural_analysis"]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "started")

    def test_save_terms_creates_search_terms(self):
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"save_terms": "1", "extra_terms": "term one\nterm two"},
            )
        words = set(SearchTerm.objects.values_list("word", flat=True))
        self.assertIn("term one", words)
        self.assertIn("term two", words)

    def test_save_terms_lowercases_and_deduplicates(self):
        SearchTerm.objects.create(word="term one")
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"save_terms": "1", "extra_terms": "TERM ONE\n  Term Two  "},
            )
        self.assertEqual(SearchTerm.objects.filter(word="term one").count(), 1)

    def test_run_accepts_search_channels_zero_amount(self):
        # amount=0 is legal — it searches only the extra/form terms (no queued SearchTerms).
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            resp = self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"amount": "0"},
            )
        self.assertEqual(resp.status_code, 200)

    def test_run_rejects_search_channels_negative_amount(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"amount": "-3"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("positive", resp.json()["error"])

    def test_run_accepts_search_channels_blank_amount(self):
        # Blank means "process all queued terms" — still legal.
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            resp = self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"amount": ""},
            )
        self.assertEqual(resp.status_code, 200)

    def test_run_rejects_option_injection_without_launching(self):
        # export_name "--pythonpath=<zip>" + dead_leaves_color "--settings=evil" would make the
        # subprocess's django.setup() import attacker code: refused as a 400, nothing launched.
        cases = [
            (
                "structural_analysis",
                {"export_name": "--pythonpath=/srv/media/others/1.zip", "dead_leaves_color": "--settings=evil"},
            ),
            ("search_channels", {"add_channels": "@fine\n--settings=evil"}),  # lines field
            ("compare_analysis", {"project_dir": "--settings=evil", "compare_target": "b"}),  # positional
            ("crawl_channels", {"filter_labels": ["--settings=evil"]}),  # forged checkbox list
        ]
        for task, data in cases:
            with (
                self.subTest(task=task),
                patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
                patch("runner.views.tasks.launch") as launch,
            ):
                resp = self.client.post(reverse("operations-run", args=[task]), data)
                self.assertEqual(resp.status_code, 400)
                self.assertIn("must not start with '-'", resp.json()["error"])
                launch.assert_not_called()

    def test_run_rejected_injection_does_not_save_terms(self):
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch"),
        ):
            resp = self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"save_terms": "1", "extra_terms": "fine term\n--settings=evil"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(SearchTerm.objects.exists())

    def test_run_accepts_negative_channel_id(self):
        # A bare negative number (a -100… channel id) is a legitimate leading-dash value.
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.tasks.launch") as launch,
        ):
            resp = self.client.post(
                reverse("operations-run", args=["search_channels"]),
                {"add_channels": "-1001234567890"},
            )
        self.assertEqual(resp.status_code, 200)
        launch.assert_called_once_with("search_channels", ["--add-channel", "-1001234567890"])

    def test_run_rejects_compare_analysis_empty_project_dir(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["compare_analysis"]),
                {"project_dir": "", "compare_target": "foo"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("project_dir", resp.json()["error"])

    def test_run_rejects_compare_analysis_empty_target(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["compare_analysis"]),
                {"project_dir": "/tmp/foo", "compare_target": ""},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Target export name", resp.json()["error"])

    def test_run_rejects_non_numeric_download_timeout(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["crawl_channels"]),
                {"download_timeout": "abc"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Download timeout", resp.json()["error"])

    def test_run_rejects_negative_download_timeout(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["crawl_channels"]),
                {"download_timeout": "-5"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Download timeout", resp.json()["error"])

    def test_run_rejects_negative_structural_environment_depth(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["structural_analysis"]),
                {"graph": "on", "environment_depth": "-1"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Environment level", resp.json()["error"])

    def test_run_rejects_more_worker_processes_than_the_machine_has_processors(self):
        with (
            patch("runner.views.tasks.get_status", return_value={"status": "idle"}),
            patch("runner.views.os.cpu_count", return_value=4),
        ):
            for wrong in ("0", "5", "two"):
                resp = self.client.post(
                    reverse("operations-run", args=["structural_analysis"]), {"graph": "on", "jobs": wrong}
                )
                self.assertEqual(resp.status_code, 400, wrong)
                self.assertIn("Worker processes: a whole number between 1 and 4", resp.json()["error"])

    def test_run_rejects_structural_public_url_without_scheme(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["structural_analysis"]),
                {"graph": "on", "seo": "on", "public_url": "example.org/report"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Public URL", resp.json()["error"])

    def test_run_rejects_structural_near_copy_threshold_above_one(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["structural_analysis"]),
                {"graph": "on", "near_copy_edges": "on", "near_copy_threshold": "1.5"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Near-copy similarity", resp.json()["error"])

    def test_run_rejects_structural_image_copy_distance_outside_64_bits(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["structural_analysis"]),
                {"graph": "on", "image_copy_edges": "on", "image_copy_distance": "65"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Image-copy distance", resp.json()["error"])

    def test_structural_image_copy_and_links_flags(self):
        args = _build_args(
            "structural_analysis", FakePost({"image_copy_edges": "on", "image_copy_distance": "4", "links": "on"})
        )
        self.assertIn("--image-copy-edges", args)
        self.assertEqual(args[args.index("--image-copy-distance") + 1], "4")
        self.assertIn("--links", args)
        self.assertIn("--no-links", _build_args("structural_analysis", FakePost()))
        # The co-linking pairs' second test is off unless its box is ticked.
        self.assertIn("--no-colinking-fixed-degrees", args)
        asked = _build_args("structural_analysis", FakePost({"links": "on", "colinking_fixed_degrees": "on"}))
        self.assertIn("--colinking-fixed-degrees", asked)

    def test_structural_audience_flag(self):
        self.assertIn("--audience", _build_args("structural_analysis", FakePost({"audience": "on"})))
        # An unchecked box must beat the on-by-default option.
        self.assertIn("--no-audience", _build_args("structural_analysis", FakePost()))

    def test_structural_backbone_single_ties_flag(self):
        args = _build_args("structural_analysis", FakePost({"backbone_single_ties": "test"}))
        self.assertEqual(args[args.index("--backbone-single-ties") + 1], "test")

    def test_structural_vacancy_lost_channels_flag(self):
        self.assertIn(
            "--vacancy-lost-channels", _build_args("structural_analysis", FakePost({"vacancy_lost_channels": "on"}))
        )
        # Off by default: an unchecked box says so.
        self.assertIn("--no-vacancy-lost-channels", _build_args("structural_analysis", FakePost()))

    def test_structural_activity_flag(self):
        self.assertIn("--activity", _build_args("structural_analysis", FakePost({"activity": "on"})))
        # An unchecked box must beat the on-by-default option.
        self.assertIn("--no-activity", _build_args("structural_analysis", FakePost()))

    def test_run_rejects_structural_environment_level_deeper_than_crawled(self):
        from webapp.models import Channel

        Channel.objects.create(telegram_id=1, title="E1", environment_depth=1)
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["structural_analysis"]),
                {"graph": "on", "environment_depth": "2"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("exceeds the deepest level crawled so far (1)", resp.json()["error"])

    def test_run_rejects_non_numeric_environment_depth(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["crawl_channels"]),
                {"environment": "on", "environment_depth": "deep"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Environment depth", resp.json()["error"])

    def test_run_rejects_zero_environment_depth(self):
        with patch("runner.views.tasks.get_status", return_value={"status": "idle"}):
            resp = self.client.post(
                reverse("operations-run", args=["crawl_channels"]),
                {"environment": "on", "environment_depth": "0"},
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Environment depth", resp.json()["error"])


# ---------------------------------------------------------------------------
# runner/views.py — WriteCliCommandView
# ---------------------------------------------------------------------------


class WriteCliCommandViewTests(TestCase):
    def test_unknown_task_returns_404(self):
        resp = self.client.post(reverse("operations-write-cli-command", args=["nope"]))
        self.assertEqual(resp.status_code, 404)

    def test_crawl_empty_form_emits_full_no_constellation(self):
        resp = self.client.post(reverse("operations-write-cli-command", args=["crawl_channels"]))
        self.assertEqual(resp.status_code, 200)
        cmd = resp.json()["command"]
        self.assertTrue(cmd.startswith("python manage.py crawl_channels"))
        self.assertIn("--no-get-channels-info", cmd)
        self.assertIn("--no-fix-holes", cmd)

    def test_structural_with_flags(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={
                "graph": "on",
                "html": "on",
                "include_mentions": "on",
                "community_strategies": ["LEIDEN"],
                "community_backbone_alpha": "0.05",
            },
        )
        self.assertEqual(resp.status_code, 200)
        cmd = resp.json()["command"]
        self.assertTrue(cmd.startswith("python manage.py structural_analysis"))
        self.assertIn("--graph-2d", cmd)
        self.assertIn("--html", cmd)
        self.assertIn("--mentions", cmd)
        self.assertIn("--community-strategies LEIDEN", cmd)
        self.assertIn("--community-backbone-alpha 0.05", cmd)

    def test_structural_accepts_sbm_weights_and_refine_params(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["SBM(mode=NESTED,weights=POISSON,refine=MCMC)", "SBM(mode=FLAT)"]},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("SBM(mode=NESTED,weights=POISSON,refine=MCMC)", resp.json()["command"])

    def test_structural_rejects_bad_sbm_weights_value(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["SBM(weights=GAMMA)"]},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Community strategies", resp.json()["error"])

    def test_structural_rejects_temporal_without_timeline(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["LEIDEN", "LEIDEN_TEMPORAL"]},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("timeline", resp.json()["error"])

    def test_structural_rejects_temporal_with_sliding_window(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={
                "community_strategies": ["LEIDEN", "LEIDEN_TEMPORAL"],
                "timeline_step": "quarter",
                "timeline_window": "12",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("disjoint periods", resp.json()["error"])

    def test_structural_accepts_temporal_with_timeline(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={
                "community_strategies": ["LEIDEN", "LEIDEN_TEMPORAL(resolution=0.05,interslice=1.0)"],
                "timeline_step": "quarter",
            },
        )
        self.assertEqual(resp.status_code, 200)
        cmd = resp.json()["command"]
        self.assertIn("LEIDEN_TEMPORAL(resolution=0.05,interslice=1.0)", cmd)
        self.assertIn("--timeline-step quarter", cmd)

    def test_structural_accepts_sbm_assortative(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["SBM_ASSORTATIVE(refine=MCMC)", "SBM_ASSORTATIVE"]},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("SBM_ASSORTATIVE(refine=MCMC)", resp.json()["command"])

    def test_command_quotes_args_with_spaces(self):
        # search_channels --extra-term may carry multi-word phrases.  The
        # preview must remain executable when pasted into a shell.
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["search_channels"]),
            data={"extra_terms": "hello world\nbearbeit"},
        )
        self.assertEqual(resp.status_code, 200)
        cmd = resp.json()["command"]
        self.assertIn("--extra-term 'hello world'", cmd)
        self.assertIn("--extra-term bearbeit", cmd)

    def test_rejects_option_injection(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"export_name": "--settings=evil"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("export_name", resp.json()["error"])

    def test_structural_validation_rejects_bad_module_role_basis(self):
        # The community basis travels inside the MODULEROLE token; a basis that names a
        # strategy not in community_strategies is rejected.
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={
                "measures": ["MODULEROLE(basis=LEIDEN)"],
                "community_strategies": ["LEIDEN_DIRECTED"],
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("MODULEROLE basis", resp.json()["error"])

    def test_structural_accepts_parameterised_strategy_and_family_basis(self):
        # A repeated parameterised strategy + a MODULEROLE basis naming the family validates fine.
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={
                "measures": ["MODULEROLE(basis=LEIDEN_CPM)"],
                "community_strategies": ["LEIDEN_CPM(resolution=0.01)", "LEIDEN_CPM(resolution=0.05)"],
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("--community-strategies", resp.json()["command"])

    def test_structural_accepts_bare_and_auto_cpm(self):
        # A bare LEIDEN_CPM (γ = network density) rides to the CLI as a bare token; ``resolution=auto``
        # is the same instance, so listing both is a duplicate.
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["LEIDEN_CPM", "LEIDEN_CPM(resolution=0.05)"]},
        )
        self.assertEqual(resp.status_code, 200)
        cmd = resp.json()["command"]
        self.assertIn("LEIDEN_CPM,LEIDEN_CPM(resolution=0.05)", cmd)
        self.assertNotIn("--leiden-cpm-resolution", cmd)
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["LEIDEN_CPM", "LEIDEN_CPM(resolution=auto)"]},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Community strategies", resp.json()["error"])

    def test_structural_validation_rejects_malformed_strategy_token(self):
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"community_strategies": ["LEIDEN(resolution=0.1)"]},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Community strategies", resp.json()["error"])


# ---------------------------------------------------------------------------
# runner/views.py — AbortTaskView
# ---------------------------------------------------------------------------


class AbortTaskViewTests(TestCase):
    def test_unknown_task_returns_404(self):
        resp = self.client.post(reverse("operations-abort", args=["no_such_task"]))
        self.assertEqual(resp.status_code, 404)

    def test_abort_not_running_returns_sent_false(self):
        with patch("runner.views.tasks.abort", return_value=False):
            resp = self.client.post(reverse("operations-abort", args=["structural_analysis"]))
        self.assertFalse(resp.json()["sent"])

    def test_abort_running_returns_sent_true(self):
        with patch("runner.views.tasks.abort", return_value=True):
            resp = self.client.post(reverse("operations-abort", args=["structural_analysis"]))
        self.assertTrue(resp.json()["sent"])


# ---------------------------------------------------------------------------
# runner/views.py — TaskStatusView
# ---------------------------------------------------------------------------


class TaskStatusViewTests(TestCase):
    def test_unknown_task_returns_404(self):
        resp = self.client.get(reverse("operations-status", args=["no_such_task"]))
        self.assertEqual(resp.status_code, 404)

    def test_response_includes_lines_and_offset(self):
        with (
            patch(
                "runner.views.tasks.get_status",
                return_value={
                    "status": "idle",
                    "start_time": None,
                    "end_time": None,
                    "args": [],
                    "exit_code": None,
                    "pid": None,
                },
            ),
            patch("runner.views.tasks.get_log_lines", return_value=([{"text": "hello", "cls": ""}], 5)),
        ):
            resp = self.client.get(reverse("operations-status", args=["structural_analysis"]))
        data = resp.json()
        self.assertEqual(data["lines"], [{"text": "hello", "cls": ""}])
        self.assertEqual(data["next_offset"], 5)
        self.assertEqual(data["status"], "idle")

    def test_offset_param_forwarded(self):
        with (
            patch(
                "runner.views.tasks.get_status",
                return_value={
                    "status": "idle",
                    "start_time": None,
                    "end_time": None,
                    "args": [],
                    "exit_code": None,
                    "pid": None,
                },
            ),
            patch("runner.views.tasks.get_log_lines", return_value=([], 20)) as mock_log,
        ):
            self.client.get(reverse("operations-status", args=["structural_analysis"]) + "?offset=20")
        mock_log.assert_called_once_with("structural_analysis", 20, since=None)


# ---------------------------------------------------------------------------
# runner/views.py — ExportsListView / ExportDetailView
# ---------------------------------------------------------------------------


class ExportsListViewTests(TestCase):
    def test_empty_exports_dir_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as td:
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-exports"))
        self.assertEqual(resp.json()["exports"], [])

    def test_export_with_summary_json_appears_in_list(self):
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td) / "exports" / "myexport"
            exp.mkdir(parents=True)
            (exp / "summary.json").write_text(
                json.dumps({"created_at": "2026-01-01T00:00:00", "nodes": 42, "edges": 100})
            )
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-exports"))
        exports = resp.json()["exports"]
        self.assertEqual(len(exports), 1)
        self.assertEqual(exports[0]["name"], "myexport")
        self.assertEqual(exports[0]["nodes"], 42)

    def test_scope_review_count_passes_through(self):
        # The Analysis page notes an export made with in-target channels still to review; an older export has none.
        with tempfile.TemporaryDirectory() as td:
            for name, summary in [
                ("flagged", {"created_at": "2026-02-01T00:00:00", "scope_review": {"in_target": 3, "in_graph": 2}}),
                ("older", {"created_at": "2026-01-01T00:00:00"}),
            ]:
                p = Path(td) / "exports" / name
                p.mkdir(parents=True)
                (p / "summary.json").write_text(json.dumps(summary))
            with override_settings(BASE_DIR=Path(td)):
                exports = {e["name"]: e for e in self.client.get(reverse("operations-exports")).json()["exports"]}
        self.assertEqual(exports["flagged"]["scope_review"], {"in_target": 3, "in_graph": 2})
        self.assertIsNone(exports["older"]["scope_review"])

    def test_export_without_summary_json_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "exports" / "nosummary").mkdir(parents=True)
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-exports"))
        self.assertEqual(resp.json()["exports"], [])

    def test_export_with_bad_json_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td) / "exports" / "bad"
            exp.mkdir(parents=True)
            (exp / "summary.json").write_text("not json")
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-exports"))
        self.assertEqual(resp.json()["exports"], [])

    def test_exports_sorted_newest_first(self):
        with tempfile.TemporaryDirectory() as td:
            for name, ts in [("alpha", "2026-01-01T00:00:00"), ("beta", "2026-06-01T00:00:00")]:
                p = Path(td) / "exports" / name
                p.mkdir(parents=True)
                (p / "summary.json").write_text(json.dumps({"created_at": ts}))
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-exports"))
        names = [e["name"] for e in resp.json()["exports"]]
        self.assertEqual(names, ["beta", "alpha"])


class ExportDetailViewTests(TestCase):
    def test_missing_export_returns_404(self):
        with tempfile.TemporaryDirectory() as td:
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-export-detail", args=["nonexistent"]))
        self.assertEqual(resp.status_code, 404)

    def test_bad_json_returns_500(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "exports" / "broken"
            p.mkdir(parents=True)
            (p / "summary.json").write_text("bad json")
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-export-detail", args=["broken"]))
        self.assertEqual(resp.status_code, 500)

    def test_a_name_with_a_trailing_newline_is_refused(self):
        # ``^...$`` lets a final newline through ``re.match``: the name is matched whole.
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "exports" / "good"
            p.mkdir(parents=True)
            (p / "summary.json").write_text("{}")
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-export-detail", args=["good\n"]))
        self.assertEqual(resp.status_code, 400)

    def test_delete_refuses_a_link_out_of_exports(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "summary.json").write_text("{}")
            (Path(td) / "exports").mkdir()
            (Path(td) / "exports" / "linked").symlink_to(outside, target_is_directory=True)
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.delete(reverse("operations-export-detail", args=["linked"]))
            self.assertEqual(resp.status_code, 400)
            self.assertTrue((Path(outside) / "summary.json").exists())

    def test_valid_export_returns_summary(self):
        payload = {"nodes": 10, "edges": 20, "measures": "PAGERANK"}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "exports" / "good"
            p.mkdir(parents=True)
            (p / "summary.json").write_text(json.dumps(payload))
            with override_settings(BASE_DIR=Path(td)):
                resp = self.client.get(reverse("operations-export-detail", args=["good"]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["nodes"], 10)

    def test_delete_from_analysis_page_passes_csrf(self):
        # The Analysis page renders no {% csrf_token %} under WEB_ACCESS=ALL, so it must set the
        # cookie itself — otherwise its Delete button's X-CSRFToken is empty and Django 403s.
        client = self.client_class(enforce_csrf_checks=True)
        page = client.get(reverse("analysis"))
        self.assertIn("csrftoken", page.cookies)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "exports" / "doomed"
            p.mkdir(parents=True)
            (p / "summary.json").write_text("{}")
            with override_settings(BASE_DIR=Path(td)):
                resp = client.delete(
                    reverse("operations-export-detail", args=["doomed"]),
                    HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
                )
            self.assertEqual(resp.status_code, 200)
            self.assertFalse(p.exists())


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: crawl_channels
# ---------------------------------------------------------------------------


class BuildArgsGetChannelsTests(TestCase):
    def test_empty_post_only_emits_explicit_bool_defaults(self):
        # Every crawl_channels toggle is a bool_explicit spec so an unchecked
        # Operations-panel checkbox emits the --no-<flag> form. An empty POST
        # therefore yields the --no- form of every toggle (and nothing else).
        self.assertEqual(
            _build_args("crawl_channels", FakePost()),
            [
                "--no-get-channels-info",
                "--no-update-type-excluded-info",
                "--no-mine-about-texts",
                "--no-fetch-recommended",
                "--no-retry-lost-and-private",
                "--no-get-new-messages",
                "--no-fetch-replies",
                "--no-refresh-messages-stats",
                "--no-fix-holes",
                "--no-fix-missing-media",
                "--no-retry-lost-messages",
                "--no-search-wayback",
                "--no-retry-references",
                "--no-force-retry-unresolved-references",
                "--no-download-images",
                "--no-download-video",
                "--no-download-audio",
                "--no-download-stickers",
                "--no-download-other-media",
                "--no-in-degrees",
                "--no-out-degrees",
                "--no-hash-images",
                "--no-index-domains",
                "--no-environment",
                "--no-environment-download-images",
                "--no-environment-download-video",
                "--no-environment-download-audio",
                "--no-environment-download-stickers",
                "--no-environment-download-other-media",
            ],
        )

    def test_each_boolean_flag_mapped(self):
        flags = {
            "get_new_messages": "--get-new-messages",
            "fix_holes": "--fix-holes",
            "fetch_recommended": "--fetch-recommended",
            "retry_references": "--retry-references",
            "force_retry_unresolved_references": "--force-retry-unresolved-references",
            "mine_about_texts": "--mine-about-texts",
            "in_degrees": "--in-degrees",
            "out_degrees": "--out-degrees",
            "fix_missing_media": "--fix-missing-media",
            "update_type_excluded_info": "--update-type-excluded-info",
            "hash_images": "--hash-images",
            "index_domains": "--index-domains",
        }
        for field, expected_flag in flags.items():
            with self.subTest(field=field):
                args = _build_args("crawl_channels", FakePost({field: "1"}))
                self.assertIn(expected_flag, args)

    def test_environment_flags_and_depth(self):
        args = _build_args(
            "crawl_channels",
            FakePost({"environment": "1", "environment_depth": "2", "environment_download_audio": "1"}),
        )
        non_no = [a for a in args if not a.startswith("--no-")]
        self.assertEqual(non_no, ["--environment", "--environment-depth", "2", "--environment-download-audio"])
        self.assertIn("--no-environment-download-images", args)

    def test_refresh_messages_stats_without_value(self):
        args = _build_args("crawl_channels", FakePost({"refresh_messages_stats": "1", "refresh_value": ""}))
        self.assertIn("--refresh-messages-stats", args)
        self.assertNotIn("200", args)

    def test_refresh_messages_stats_with_limit_value(self):
        args = _build_args("crawl_channels", FakePost({"refresh_messages_stats": "1", "refresh_limit": "200"}))
        # Every crawl_channels toggle is a bool_explicit spec, so the empty
        # checkboxes emit a constellation of --no-<flag> entries. Filter them
        # out to assert on just the refresh-related portion.
        non_no = [a for a in args if not a.startswith("--no-")]
        self.assertEqual(non_no, ["--refresh-messages-stats", "--refresh-limit", "200"])

    def test_refresh_messages_stats_with_date_value(self):
        args = _build_args("crawl_channels", FakePost({"refresh_messages_stats": "1", "refresh_from": "2024-01-01"}))
        self.assertIn("2024-01-01", args)

    def test_ids_appended(self):
        args = _build_args("crawl_channels", FakePost({"ids": "-30, 50-80"}))
        self.assertIn("--ids", args)
        self.assertIn("-30, 50-80", args)

    def test_channel_types_comma_joined(self):
        post = FakePost({"channel_type_channel": "1", "channel_type_group": "1"})
        args = _build_args("crawl_channels", post)
        idx = args.index("--channel-types")
        self.assertIn("CHANNEL", args[idx + 1])
        self.assertIn("GROUP", args[idx + 1])

    def test_filter_labels_comma_joined(self):
        # The Scope filter checkboxes (container labels) join into one --filter-labels value.
        post = FakePost({"filter_labels": ["3", "5"]})
        args = _build_args("crawl_channels", post)
        self.assertIn("--filter-labels", args)
        self.assertEqual(args[args.index("--filter-labels") + 1], "3,5")

    def test_download_timeout_value(self):
        args = _build_args("crawl_channels", FakePost({"download_timeout": "600"}))
        self.assertIn("--download-timeout", args)
        self.assertEqual(args[args.index("--download-timeout") + 1], "600")


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: search_channels
# ---------------------------------------------------------------------------


class BuildArgsSearchChannelsTests(TestCase):
    def test_empty_post_produces_no_args(self):
        self.assertEqual(_build_args("search_channels", FakePost()), [])

    def test_amount_appended(self):
        args = _build_args("search_channels", FakePost({"amount": "10"}))
        self.assertEqual(args, ["--amount", "10"])

    def test_extra_terms_normalised_and_repeated(self):
        post = FakePost({"extra_terms": "Term One\n  TERM TWO  \n"})
        args = _build_args("search_channels", post)
        self.assertIn("--extra-term", args)
        self.assertIn("term one", args)
        self.assertIn("term two", args)

    def test_blank_extra_term_lines_skipped(self):
        post = FakePost({"extra_terms": "\n\n"})
        self.assertEqual(_build_args("search_channels", post), [])

    def test_add_channels_repeated_verbatim(self):
        # Identifiers must not be lowercased or space-collapsed: the command
        # normalises them itself (and usernames are case-insensitive anyway).
        post = FakePost({"add_channels": "https://t.me/SomeChannel\n  @Name  \n12345\n\n"})
        args = _build_args("search_channels", post)
        self.assertEqual(
            args,
            [
                "--add-channel",
                "https://t.me/SomeChannel",
                "--add-channel",
                "@Name",
                "--add-channel",
                "12345",
            ],
        )

    def test_blank_add_channel_lines_skipped(self):
        post = FakePost({"add_channels": "\n  \n"})
        self.assertEqual(_build_args("search_channels", post), [])


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: structural_analysis
# ---------------------------------------------------------------------------


class CalibrationSettingsTests(TestCase):
    """*Calibrate these settings*: the network the Structural Analysis form would build, as a calibration takes it."""

    def _settings(self, form: dict):
        return self.client.post(reverse("operations-calibration-settings"), data=form)

    def test_the_forms_network_as_the_options_of_a_calibration(self):
        from webapp.models import Calibration

        Calibration.objects.create(name="Yearly", values={}, timeline_step="year")
        form = {
            "graph": "on",  # an output: no part of the network
            "measures": "PAGERANK",
            "edge_weight_strategy": "TOTAL",
            "include_mentions": "on",
            "draw_dead_leaves": "on",
            "near_copy_edges": "on",
            "near_copy_threshold": "0.9",
            "community_backbone_alpha": "0.05",
            "startdate": "2024-01-01",
            "timeline_step": "quarter",
            "timeline_window": "12",
            "robustness_strategies": ["pagerank"],
            "robustness_alpha": "0.1",
            "calibration": "Yearly",  # saved for another timeline: nothing is launched here, so nothing is asked
        }
        body = self._settings(form).json()
        network = body["network"]
        self.assertEqual(
            {key: network[key] for key in ("edge_weight_strategy", "startdate", "timeline_step", "timeline_window")},
            {
                "edge_weight_strategy": "TOTAL",
                "startdate": "2024-01-01",
                "timeline_step": "quarter",
                "timeline_window": 12,
            },
        )
        self.assertEqual(
            (network["include_mentions"], network["draw_dead_leaves"], network["near_copy_edges"]), (True, True, True)
        )
        # An unchecked box is an explicit no, as in a run.
        self.assertEqual((network["include_self_references"], network["include_lost"]), (False, False))
        self.assertEqual((network["near_copy_threshold"], network["community_backbone_alpha"]), (0.9, 0.05))
        self.assertEqual(network["robustness_alpha"], 0.1)
        # Only what shapes the network: no output, no measure.
        self.assertFalse({"graph", "measures", "html", "name"} & set(network))
        self.assertEqual(body["calibration"], "Yearly")

    def test_the_options_are_those_a_calibration_takes(self):
        from network.management.commands.calibrate import GRAPH_OPTIONS

        network = self._settings({"include_mentions": "on"}).json()["network"]
        self.assertEqual(set(network) - set(GRAPH_OPTIONS), set())

    def test_a_form_that_would_not_run_is_refused(self):
        resp = self._settings({"timeline_window": "12"})  # a window without a step
        self.assertEqual(resp.status_code, 400)
        self.assertIn("sliding window", resp.json()["error"])
        self.assertEqual(self._settings({"calibration": "Unsaved"}).status_code, 400)


class ExportCalibrationStateTests(TestCase):
    """The Analysis page's note: what an export reads against random networks, and whether its own networks
    were calibrated."""

    OPTIONS = {
        "community_strategies": "LABELGROUP3,LEIDEN_DIRECTED,SBM(mode=NESTED)",
        "network_stat_groups": "SIZE,PATHS,SIGNIFICANCE,HOMOPHILY",
        "html": True,
        "robustness": True,
        "edge_weight_strategy": "PARTIAL_REFERENCES",
        "include_mentions": True,
        "channel_types": "CHANNEL",
        "timeline_step": "year",
        "timeline_window": None,
        "draw_dead_leaves": False,
    }

    def _state(self, summary: dict):
        from runner.views import _calibration_state, _checked_networks

        return _calibration_state(summary, _checked_networks())

    def _run(self, **options):
        from django.utils import timezone

        from webapp.models import CalibrationRun

        checks = options.pop("checks", ["rewiring", "fits", "modularity", "baselines", "robustness", "flows"])
        return CalibrationRun.objects.create(
            started=timezone.now(),
            status=CalibrationRun.DONE,
            checks=checks,
            options={**self.OPTIONS, **options},
            payload={},
        )

    def test_what_an_export_reads_against_random_networks(self):
        from runner.views import _calibrated_results

        def results(summary=None, **options):
            return _calibrated_results({"options": options, **(summary or {})})

        everything = [
            "the modularity test",
            "the whole-network baselines",
            "the label flows",
            "the robustness z-scores",
        ]
        self.assertEqual(results(**self.OPTIONS), everything)
        # The three tests of the tables are computed with the tables.
        self.assertEqual(results(**{**self.OPTIONS, "html": False}), ["the robustness z-scores"])
        self.assertEqual(results(**{**self.OPTIONS, "html": False, "consensus_matrix": True}), everything)
        self.assertEqual(results(xlsx=True, network_stat_groups="ALL"), ["the label flows"])
        self.assertEqual(
            results(xlsx=True, network_stat_groups=["size", "significance"]), ["the whole-network baselines"]
        )
        # No partition label group, no label flow: the export says which it is.
        self.assertEqual(results({"homophily": []}, xlsx=True, network_stat_groups="ALL"), [])
        self.assertEqual(results({"homophily": [{"group": "Area"}]}, xlsx=True), ["the label flows"])
        self.assertEqual(results(html=True, community_strategies="LEIDEN_CPM(resolution=0.05,x=1),KCORE"), [])
        self.assertEqual(results(html=True, community_strategies="louvain"), ["the modularity test"])
        self.assertEqual(results(robustness=True, robustness_null=0), [])
        self.assertEqual(results(), [])

    def test_an_export_with_nothing_to_calibrate_has_no_state(self):
        self.assertIsNone(
            self._state({"options": {"html": True, "measures": "PAGERANK", "community_strategies": "KCORE"}})
        )
        self.assertIsNone(self._state({}))

    def test_an_export_is_calibrated_by_a_run_on_the_same_networks(self):
        self.assertEqual(self._state({"options": self.OPTIONS})["state"], "none")
        self._run(timeline_step="none")  # the whole range alone: not this export's networks
        self._run(edge_weight_strategy="TOTAL", timeline_step="year")
        self.assertEqual(self._state({"options": self.OPTIONS})["state"], "none")
        run = self._run()
        state = self._state({"options": self.OPTIONS})
        self.assertEqual((state["state"], state["run_started"]), ("checked", run.started.isoformat()))
        self.assertEqual((len(state["results"]), state["missing"]), (4, []))

    def test_a_result_is_calibrated_by_the_check_that_reads_it(self):
        # A first look at the fits says nothing of the tests; two runs between them can cover an export.
        self._run(checks=["rewiring", "fits"])
        state = self._state({"options": self.OPTIONS})
        self.assertEqual((state["state"], len(state["missing"])), ("none", 4))
        self._run(checks=["modularity", "baselines"])
        state = self._state({"options": self.OPTIONS})
        self.assertEqual((state["state"], state["missing"]), ("none", ["the label flows", "the robustness z-scores"]))
        last = self._run(checks=["flows", "robustness"])
        state = self._state({"options": self.OPTIONS})
        self.assertEqual((state["state"], state["run_started"]), ("checked", last.started.isoformat()))
        # An export with the modularity test alone needs that check alone.
        only = {**self.OPTIONS, "network_stat_groups": "", "robustness": False}
        CalibrationRun = type(last)
        CalibrationRun.objects.exclude(checks=["modularity", "baselines"]).delete()
        self.assertEqual(self._state({"options": only, "homophily": []})["state"], "checked")

    def test_options_left_at_their_default_are_matched_however_they_are_spelt(self):
        from webapp.models import CalibrationRun

        # The export wrote nulls and its own extras; the run wrote every option out.
        export = {**self.OPTIONS, "channel_types": None, "filter_labels": None, "environment_depth": None}
        export.update(near_copy_threshold=0.8, image_copy_distance=6, startdate=None, community_backbone_alpha=0.0)
        self._run(
            channel_types="channel",
            filter_labels=None,
            environment_depth=0,
            near_copy_edges=False,
            near_copy_threshold=0.5,  # off: its parameters do not tell two networks apart
            robustness_alpha=0.3,  # one check's backbone, not the network
        )
        self.assertEqual(self._state({"options": export})["state"], "checked")
        # A run that did not end, or one whose options another version wrote, calibrates nothing.
        CalibrationRun.objects.update(status=CalibrationRun.STOPPED)
        self.assertEqual(self._state({"options": export})["state"], "none")
        CalibrationRun.objects.update(status=CalibrationRun.DONE, options={"filter_labels": "not-a-number"})
        self.assertEqual(self._state({"options": export})["state"], "none")

    def test_an_export_made_with_a_saved_calibration(self):
        used = {"name": "Yearly", "timeline_step": "year", "timeline_window": None, "saved_for_this_timeline": True}
        self.assertEqual(self._state({"options": self.OPTIONS, "calibration": used})["state"], "saved")
        other = {**used, "timeline_step": "quarter", "timeline_window": 12, "saved_for_this_timeline": False}
        state = self._state({"options": self.OPTIONS, "calibration": other})
        self.assertEqual(
            (state["state"], state["name"], state["timeline"]),
            ("other_timeline", "Yearly", "timeline by quarter, windows of 12 months"),
        )

    def test_the_exports_list_carries_the_state(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            for name, options in (("plain", {"measures": "PAGERANK"}), ("tested", self.OPTIONS)):
                export = Path(folder) / "exports" / name
                export.mkdir(parents=True)
                (export / "summary.json").write_text(json.dumps({"created_at": name, "options": options}))
            listed = {
                e["name"]: e["calibration"] for e in self.client.get(reverse("operations-exports")).json()["exports"]
            }
        self.assertIsNone(listed["plain"])
        self.assertEqual(listed["tested"]["state"], "none")
        page = self.client.get(reverse("analysis")).content.decode()
        self.assertIn("Not calibrated on this network", page)
        self.assertIn("/manage/calibration/?export=", page)


class BehaviouralMatrixNeedsBehaviourTests(TestCase):
    """Followers and message count are always computed: alone they would compare sizes under the name of behaviour."""

    def test_the_form_refuses_the_matrix_without_a_measure_of_behaviour(self):
        from runner.views import _validate_post_constraints

        for measures in ([], ["PAGERANK"], ["PAGERANK", "UPTAKELAG"]):
            with self.subTest(measures=measures), self.assertRaisesRegex(ValueError, "Behavioural equivalence"):
                _validate_post_constraints(
                    "structural_analysis", FakePost({"behavioural_equivalence": "on", "measures": measures})
                )

    def test_one_measure_of_behaviour_is_enough_and_the_matrix_left_off_asks_for_none(self):
        from runner.views import _validate_post_constraints

        for measures in (["DIFFUSIONLAG"], ["PAGERANK", "AMPLIFICATION"], ["CONTENTORIGINALITY"], ["ALL"]):
            with self.subTest(measures=measures):
                _validate_post_constraints(
                    "structural_analysis", FakePost({"behavioural_equivalence": "on", "measures": measures})
                )
        _validate_post_constraints("structural_analysis", FakePost({"measures": ["PAGERANK"]}))


class BuildArgsExportNetworkTests(TestCase):
    def test_a_saved_calibration_is_named_on_the_command_line(self):
        from runner.views import _validate_post_constraints
        from webapp.models import Calibration

        Calibration.objects.create(name="Spring corpus", values={"reciprocal_swaps": 100})
        post = FakePost({"calibration": "Spring corpus"})
        _validate_post_constraints("structural_analysis", post)
        args = _build_args("structural_analysis", post)
        self.assertEqual(args[args.index("--calibration") + 1], "Spring corpus")
        # Pulpit's own values: nothing is passed.
        self.assertNotIn("--calibration", _build_args("structural_analysis", FakePost({"calibration": ""})))
        self.assertNotIn("--calibration", _build_args("structural_analysis", FakePost()))

    def test_a_calibration_saved_for_another_timeline_runs_only_once_confirmed(self):
        from runner.views import _validate_post_constraints
        from webapp.models import Calibration

        Calibration.objects.create(name="Yearly", values={}, timeline_step="year")
        Calibration.objects.create(name="Windows", values={}, timeline_step="quarter", timeline_window=12)
        fitting = [
            {"calibration": "Yearly", "timeline_step": "year"},
            {"calibration": "Yearly", "timeline_step": "year", "timeline_window": "0"},
            {"calibration": "Windows", "timeline_step": "quarter", "timeline_window": "12"},
            {"calibration": "", "timeline_step": "month"},  # Pulpit's own values are for any timeline
        ]
        for form in fitting:
            with self.subTest(form=form):
                _validate_post_constraints("structural_analysis", FakePost(form), launching=True)
        other = [
            {"calibration": "Yearly"},
            {"calibration": "Yearly", "timeline_step": "quarter"},
            {"calibration": "Yearly", "timeline_step": "year", "timeline_window": "24"},
            {"calibration": "Windows", "timeline_step": "quarter"},
        ]
        for form in other:
            with self.subTest(form=form):
                with self.assertRaisesMessage(ValueError, "confirm to run with it anyway"):
                    _validate_post_constraints("structural_analysis", FakePost(form), launching=True)
                # Confirmed, it runs; and a form that is only being saved or written out is not asked.
                _validate_post_constraints(
                    "structural_analysis", FakePost({**form, "confirm_calibration": "on"}), launching=True
                )
                _validate_post_constraints("structural_analysis", FakePost(form))
        message = "The calibration 'Yearly' was saved for timeline by year, and this analysis runs with no timeline"
        with self.assertRaisesMessage(ValueError, message):
            _validate_post_constraints("structural_analysis", FakePost({"calibration": "Yearly"}), launching=True)
        # The confirmation reaches the command line, and only when given.
        confirmed = _build_args("structural_analysis", FakePost({"calibration": "Yearly", "confirm_calibration": "on"}))
        self.assertIn("--confirm-calibration", confirmed)
        self.assertNotIn(
            "--confirm-calibration", _build_args("structural_analysis", FakePost({"calibration": "Yearly"}))
        )

    def test_a_calibration_that_is_not_saved_is_refused(self):
        from runner.views import _validate_post_constraints

        with self.assertRaisesMessage(ValueError, "There is no saved calibration named 'Autumn'"):
            _validate_post_constraints("structural_analysis", FakePost({"calibration": "Autumn"}))

    def test_filter_labels_comma_joined(self):
        # The Scope filter checkboxes (container labels) join into one --filter-labels value.
        post = FakePost({"filter_labels": ["3", "5"]})
        args = _build_args("structural_analysis", post)
        self.assertIn("--filter-labels", args)
        self.assertEqual(args[args.index("--filter-labels") + 1], "3,5")

    def test_no_filter_labels_when_none_selected(self):
        self.assertNotIn("--filter-labels", _build_args("structural_analysis", FakePost()))

    def test_export_name_appended(self):
        # Every output toggle is bool_explicit, so an empty form emits the matching
        # --no-X for each one (graph-2d, graph-3d, html, xlsx, gexf, graphml, csv,
        # seo, vertical-layout, draw-dead-leaves, community-palette-reversed,
        # self-references, consensus-matrix, structural-similarity, include-lost,
        # include-private) plus --no-robustness.  This is the desired behaviour —
        # explicit "off" beats a saved-true default.
        args = _build_args("structural_analysis", FakePost({"export_name": "baseline", "include_mentions": "on"}))
        self.assertEqual(args[:2], ["--name", "baseline"])
        # include_mentions checked ⇒ explicit --mentions, not a silent fallback.
        self.assertIn("--mentions", args)
        for negation in (
            "--no-graph-2d",
            "--no-graph-3d",
            "--no-html",
            "--no-xlsx",
            "--no-gexf",
            "--no-graphml",
            "--no-csv",
            "--no-seo",
            "--no-vertical-layout",
            "--no-draw-dead-leaves",
            "--no-community-palette-reversed",
            "--no-self-references",
            "--no-consensus-matrix",
            "--no-structural-similarity",
            "--no-dominance",
            "--no-include-lost",
            "--no-include-private",
            "--no-robustness",
        ):
            self.assertIn(negation, args)

    def test_inference_flags(self):
        # The dyadic regression and the dyadic export are bool_explicit toggles; the permutation count a value.
        args_off = _build_args("structural_analysis", FakePost())
        self.assertIn("--no-mrqap", args_off)
        self.assertIn("--no-dyadic-export", args_off)
        self.assertNotIn("--mrqap-permutations", args_off)
        args_on = _build_args(
            "structural_analysis",
            FakePost(
                {
                    "mrqap": "on",
                    "mrqap_permutations": "500",
                    "dyadic_export": "on",
                    "network_stat_groups": ["HOMOPHILY", "SIGNIFICANCE"],
                }
            ),
        )
        self.assertIn("--mrqap", args_on)
        self.assertIn("--dyadic-export", args_on)
        self.assertEqual(args_on[args_on.index("--mrqap-permutations") + 1], "500")
        self.assertEqual(args_on[args_on.index("--network-stat-groups") + 1], "HOMOPHILY,SIGNIFICANCE")

    def test_worker_processes_value_flag(self):
        # Empty = left to Pulpit: the flag is not passed and the command takes its own default.
        self.assertNotIn("--jobs", _build_args("structural_analysis", FakePost()))
        args = _build_args("structural_analysis", FakePost({"jobs": "6"}))
        self.assertEqual(args[args.index("--jobs") + 1], "6")

    def test_public_url_value_flag(self):
        self.assertNotIn("--public-url", _build_args("structural_analysis", FakePost()))
        args = _build_args("structural_analysis", FakePost({"public_url": " https://example.org/report/ "}))
        self.assertEqual(args[args.index("--public-url") + 1], "https://example.org/report/")

    def test_environment_depth_value_flag(self):
        self.assertNotIn("--environment-depth", _build_args("structural_analysis", FakePost()))
        args = _build_args("structural_analysis", FakePost({"environment_depth": "2"}))
        idx = args.index("--environment-depth")
        self.assertEqual(args[idx + 1], "2")

    def test_include_mentions_bool_explicit(self):
        # include_mentions must always transmit its state explicitly so a loaded
        # snapshot's value can't be silently overridden by settings.SA_INCLUDE_MENTIONS.
        args_on = _build_args("structural_analysis", FakePost({"include_mentions": "on"}))
        self.assertIn("--mentions", args_on)
        self.assertNotIn("--no-mentions", args_on)
        args_off = _build_args("structural_analysis", FakePost())
        self.assertIn("--no-mentions", args_off)
        self.assertNotIn("--mentions", args_off)

    def test_boolean_output_flags(self):
        for field, flag in [
            ("graph", "--graph-2d"),
            ("html", "--html"),
            ("graph_3d", "--graph-3d"),
            ("xlsx", "--xlsx"),
            ("gexf", "--gexf"),
            ("graphml", "--graphml"),
            ("seo", "--seo"),
            ("vertical_layout", "--vertical-layout"),
            ("draw_dead_leaves", "--draw-dead-leaves"),
            ("consensus_matrix", "--consensus-matrix"),
            ("timeline_step", "--timeline-step"),
        ]:
            with self.subTest(field=field):
                args = _build_args("structural_analysis", FakePost({field: "1"}))
                self.assertIn(flag, args)

    def test_measures_csv(self):
        post = FakePost({"measures": ["PAGERANK", "OUTDEGCENTRALITY"]})
        args = _build_args("structural_analysis", post)
        idx = args.index("--measures")
        self.assertIn("PAGERANK", args[idx + 1])
        self.assertIn("OUTDEGCENTRALITY", args[idx + 1])

    def test_label_groups_merge_into_community_strategies(self):
        # The dedicated "Label groups" field and the algorithmic Community strategies share one
        # --community-strategies value; the manual partitions lead (matching community.py ALL order).
        post = FakePost({"label_groups": ["LABELGROUP1"], "community_strategies": ["LEIDEN", "LEIDEN_DIRECTED"]})
        args = _build_args("structural_analysis", post)
        idx = args.index("--community-strategies")
        self.assertEqual(args[idx + 1], "LABELGROUP1,LEIDEN,LEIDEN_DIRECTED")

    def test_label_groups_only_still_emit_community_strategies(self):
        # Selecting only label groups (no algorithmic strategy) must still pass the flag.
        post = FakePost({"label_groups": ["LABELGROUP1"]})
        args = _build_args("structural_analysis", post)
        self.assertIn("--community-strategies", args)
        self.assertEqual(args[args.index("--community-strategies") + 1], "LABELGROUP1")

    def test_date_filters(self):
        post = FakePost({"startdate": "2024-01-01", "enddate": "2024-12-31"})
        args = _build_args("structural_analysis", post)
        self.assertIn("--startdate", args)
        self.assertIn("--enddate", args)

    def test_numeric_params(self):
        post = FakePost({"fa2_iterations": "1000"})
        args = _build_args("structural_analysis", post)
        self.assertIn("--fa2-iterations", args)

    def test_community_strategies_csv(self):
        post = FakePost({"community_strategies": ["LEIDEN", "LEIDEN_DIRECTED"]})
        args = _build_args("structural_analysis", post)
        idx = args.index("--community-strategies")
        self.assertIn("LEIDEN", args[idx + 1])
        self.assertIn("LEIDEN_DIRECTED", args[idx + 1])

    def test_community_strategies_parameterised_tokens_join_in_order(self):
        # The builder posts one token per chip (with its parameters); csv joins them in order,
        # and repeated LEIDEN_CPM at different resolutions both survive.
        post = FakePost(
            {
                "community_strategies": [
                    "LEIDEN_CPM(resolution=0.01)",
                    "LEIDEN_CPM(resolution=0.05)",
                    "LEIDEN_DIRECTED",
                ]
            }
        )
        args = _build_args("structural_analysis", post)
        idx = args.index("--community-strategies")
        self.assertEqual(args[idx + 1], "LEIDEN_CPM(resolution=0.01),LEIDEN_CPM(resolution=0.05),LEIDEN_DIRECTED")

    def test_timeline_step_and_window(self):
        args = _build_args("structural_analysis", FakePost({"timeline_step": "month", "timeline_window": "6"}))
        self.assertEqual(args[args.index("--timeline-step") + 1], "month")
        self.assertEqual(args[args.index("--timeline-window") + 1], "6")
        self.assertNotIn("--timeline-window", _build_args("structural_analysis", FakePost({"timeline_step": "year"})))

    def test_empty_strings_not_added(self):
        # Value-kind blanks (export_name, fa2_iterations, startdate) are dropped;
        # bool_explicit specs still emit --no-X for every unchecked toggle.
        post = FakePost({"export_name": "", "fa2_iterations": "", "startdate": "", "include_mentions": "on"})
        args = _build_args("structural_analysis", post)
        self.assertNotIn("--name", args)
        self.assertNotIn("--fa2-iterations", args)
        self.assertNotIn("--startdate", args)
        # All bool_explicit defaults emit --no-X when the box is unchecked.
        for negation in ("--no-graph-2d", "--no-html", "--no-community-palette-reversed", "--no-robustness"):
            self.assertIn(negation, args)


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: compare_analysis
# ---------------------------------------------------------------------------


class BuildArgsCompareAnalysisTests(TestCase):
    def test_project_dir_is_positional(self):
        args = _build_args("compare_analysis", FakePost({"project_dir": "/path/to/export"}))
        self.assertEqual(args[0], "/path/to/export")

    def test_target_appended(self):
        args = _build_args("compare_analysis", FakePost({"compare_target": "baseline"}))
        self.assertIn("--target", args)
        self.assertIn("baseline", args)

    def test_seo_flag(self):
        self.assertIn("--seo", _build_args("compare_analysis", FakePost({"seo": "1"})))
        self.assertIn("--no-seo", _build_args("compare_analysis", FakePost({"seo": "0"})))

    def test_empty_post_passes_nothing(self):
        # No project dir, and no --seo / --no-seo: the command keeps the target export's own choice.
        args = _build_args("compare_analysis", FakePost({"project_dir": "", "seo": ""}))
        self.assertEqual(args, [])


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: option injection through form values
# ---------------------------------------------------------------------------


class BuildArgsOptionInjectionTests(TestCase):
    # Django's ManagementUtility honours --settings / --pythonpath from any argv position before
    # the command's argparse runs, so no form value may become an argv element spelling an option.

    def test_dash_values_refused_in_every_free_text_kind(self) -> None:
        cases = [
            ("structural_analysis", {"export_name": "--pythonpath=/srv/media/others/1.zip"}),  # value
            ("structural_analysis", {"dead_leaves_color": "--settings=evil"}),  # value
            ("structural_analysis", {"measures": ["--settings=evil"]}),  # csv
            ("structural_analysis", {"layouts_2d": ["--settings=evil"]}),  # csv_unique
            ("structural_analysis", {"label_groups": ["--settings=evil"]}),  # community_strategies
            ("structural_analysis", {"robustness_strategies": ["--settings=evil"]}),  # robustness_strategies
            ("crawl_channels", {"filter_labels": ["--settings=evil"]}),  # csv (forged checkbox list)
            ("search_channels", {"extra_terms": "--settings=evil"}),  # extra_terms
            ("search_channels", {"add_channels": "@fine\n--settings=evil"}),  # lines
            ("compare_analysis", {"project_dir": "--settings=evil"}),  # positional
            ("compare_analysis", {"project_dir": "-x"}),  # short-option spelling
        ]
        for task, post in cases:
            with self.subTest(task=task, post=post), self.assertRaises(UnsafeArgumentError) as ctx:
                _build_args(task, FakePost(post))
            self.assertIn("must not start with '-'", str(ctx.exception))

    def test_negative_numbers_and_id_ranges_still_pass(self) -> None:
        args = _build_args("search_channels", FakePost({"add_channels": "-1001234567890"}))
        self.assertEqual(args, ["--add-channel", "-1001234567890"])
        args = _build_args("structural_analysis", FakePost({"robustness_seed": "-1", "near_copy_threshold": "-0.5"}))
        self.assertEqual(args[args.index("--robustness-seed") + 1], "-1")
        self.assertEqual(args[args.index("--near-copy-threshold") + 1], "-0.5")
        for ids in ("-30", "-30, 50-80", "-30,50-80"):
            with self.subTest(ids=ids):
                args = _build_args("crawl_channels", FakePost({"ids": ids}))
                self.assertEqual(args[args.index("--ids") + 1], ids)

    def test_dash_inside_a_value_is_harmless(self) -> None:
        # Only a *leading* dash makes argparse read an element as an option.
        args = _build_args("structural_analysis", FakePost({"export_name": "run-2026--settings=x"}))
        self.assertEqual(args[args.index("--name") + 1], "run-2026--settings=x")


# ---------------------------------------------------------------------------
# runner/views.py — _build_args: structural_analysis (robustness flags)
# ---------------------------------------------------------------------------


class BuildArgsStructuralRobustnessTests(TestCase):
    # In the Operations panel, the robustness master switch is implicit: at least
    # one strategy ticked ⇒ --robustness, none ticked ⇒ --no-robustness. The CLI
    # --robustness/--no-robustness pair (BooleanOptionalAction) lets the UI fully
    # override the SA_ROBUSTNESS setting (derived from bool(strategies)).

    def test_empty_post_emits_no_robustness(self) -> None:
        args = _build_args("structural_analysis", FakePost())
        self.assertIn("--no-robustness", args)
        self.assertNotIn("--robustness", args)
        for flag in (
            "--robustness-alpha",
            "--robustness-strategies",
            "--robustness-runs",
            "--robustness-null",
            "--robustness-seed",
            "--robustness-sample",
        ):
            self.assertNotIn(flag, args)

    def test_strategy_checkboxes_imply_robustness_and_emit_csv(self) -> None:
        post = FakePost({"robustness_strategies": ["pagerank", "in_strength_dyn", "pagerank_dyn"]})
        args = _build_args("structural_analysis", post)
        self.assertIn("--robustness", args)
        self.assertNotIn("--no-robustness", args)
        self.assertIn("--robustness-strategies", args)
        idx = args.index("--robustness-strategies")
        self.assertEqual(args[idx + 1], "pagerank,in_strength_dyn,pagerank_dyn")

    def test_measure_tokens_pass_through_verbatim(self) -> None:
        # Each chip already carries its parameters in the token; --measures is a plain CSV join,
        # preserving order and per-instance parameters (a measure may repeat with different params).
        post = FakePost(
            {"measures": ["PAGERANK", "DIFFUSIONLAG(window=30)", "MODULEROLE(basis=LEIDEN)", "DIFFUSIONLAG(window=60)"]}
        )
        args = _build_args("structural_analysis", post)
        idx = args.index("--measures")
        self.assertEqual(
            args[idx + 1], "PAGERANK,DIFFUSIONLAG(window=30),MODULEROLE(basis=LEIDEN),DIFFUSIONLAG(window=60)"
        )

    def test_no_strategies_omits_robustness(self) -> None:
        # Without any strategy ticked, the analysis is explicitly turned off.
        args = _build_args("structural_analysis", FakePost())
        self.assertIn("--no-robustness", args)
        self.assertNotIn("--robustness-strategies", args)

    def test_numeric_params_emit_flag_value_pairs(self) -> None:
        # Tuning fields still emit their flag/value pair regardless of whether
        # robustness is on — they are ignored by the backend when --no-robustness
        # wins, but kept in sync with the form's current values.
        post = FakePost(
            {
                "robustness_strategies": ["pagerank"],
                "robustness_alpha": "0.1",
                "robustness_runs": "50",
                "robustness_null": "10",
                "robustness_seed": "7",
                "robustness_sample": "200",
            }
        )
        args = _build_args("structural_analysis", post)
        self.assertIn("--robustness", args)
        for flag, value in (
            ("--robustness-alpha", "0.1"),
            ("--robustness-runs", "50"),
            ("--robustness-null", "10"),
            ("--robustness-seed", "7"),
            ("--robustness-sample", "200"),
        ):
            self.assertIn(flag, args)
            self.assertEqual(args[args.index(flag) + 1], value)

    def test_empty_value_field_skipped(self) -> None:
        # value-kind specs drop the flag entirely when the field is blank.
        args = _build_args(
            "structural_analysis", FakePost({"robustness_strategies": ["pagerank"], "robustness_alpha": ""})
        )
        self.assertIn("--robustness", args)
        self.assertNotIn("--robustness-alpha", args)


# ---------------------------------------------------------------------------
# SaveDefaultsView — POST /operations/save-defaults/<task>/
# ---------------------------------------------------------------------------


class _RedirectConfigPathsForRunner:
    """Test helper that redirects the config-module path constants to a temp dir."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._orig: dict = {}

    def __enter__(self):
        from webapp_engine.config import loader, paths, writer

        for attr in ("CONFIG_DIR", "CRAWL_PATH", "STRUCTURAL_PATH"):
            self._orig[attr] = getattr(paths, attr)
        paths.CONFIG_DIR = self.tmp
        paths.CRAWL_PATH = self.tmp / ".operations-crawl"
        paths.STRUCTURAL_PATH = self.tmp / ".operations-structural"
        loader.CONFIG_DIR = paths.CONFIG_DIR
        loader.CRAWL_PATH = paths.CRAWL_PATH
        loader.STRUCTURAL_PATH = paths.STRUCTURAL_PATH
        writer.CONFIG_DIR = paths.CONFIG_DIR
        return self.tmp

    def __exit__(self, *exc):
        from webapp_engine.config import loader, paths, writer

        for attr, value in self._orig.items():
            setattr(paths, attr, value)
        loader.CONFIG_DIR = paths.CONFIG_DIR
        loader.CRAWL_PATH = paths.CRAWL_PATH
        loader.STRUCTURAL_PATH = paths.STRUCTURAL_PATH
        writer.CONFIG_DIR = paths.CONFIG_DIR


def _saved_file_content(tmp: Path, stem: str) -> str:
    """Read the single timestamped sidecar that a `Save` request just created."""
    candidates = sorted(p for p in tmp.iterdir() if p.name.startswith(f"{stem}-"))
    assert candidates, f"no {stem}-* sidecar produced"
    return candidates[-1].read_text()


class DefaultsViewTests(TestCase):
    def test_unknown_task_returns_404(self) -> None:
        resp = self.client.post(reverse("operations-defaults", args=["nope"]), data={"title": "x"})
        self.assertEqual(resp.status_code, 404)

    def test_save_requires_title(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["crawl_channels"]),
                data={"get_channels_info": "on"},
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("title", resp.json()["error"])

    def test_crawl_save_writes_timestamped_file(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["crawl_channels"]),
                data={
                    "title": "My crawl",
                    "get_channels_info": "on",
                    "download_video": "on",
                    "channel_type_channel": "on",
                    "channel_type_group": "on",
                },
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertTrue(data["saved"])
            self.assertEqual(data["item"]["title"], "My crawl")
            self.assertFalse(data["item"]["is_base"])
            content = _saved_file_content(tmp, ".operations-crawl")
            self.assertIn('title = "My crawl"', content)
            self.assertIn("video = true", content)
            self.assertIn("get_channels_info = true", content)
            self.assertIn('channel_types = ["CHANNEL", "GROUP"]', content)

    def test_crawl_environment_round_trip(self) -> None:
        # Saved under [environment] and projected back onto the form by the load endpoint.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["crawl_channels"]),
                data={
                    "title": "With environment",
                    "environment": "on",
                    "environment_depth": "3",
                    "environment_download_stickers": "on",
                },
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-crawl")
            env_section = content.split("[environment]", 1)[-1].split("\n[", 1)[0]
            self.assertIn("enabled = true", env_section)
            self.assertIn("depth = 3", env_section)
            self.assertIn("stickers = true", env_section)
            self.assertIn("images = false", env_section)
            item_id = resp.json()["item"]["id"]
            loaded = self.client.get(reverse("operations-defaults-item", args=["crawl_channels", item_id]))
            self.assertEqual(loaded.status_code, 200)
            form = loaded.json()["values"]
            self.assertTrue(form["environment"])
            self.assertEqual(form["environment_depth"], 3)
            self.assertTrue(form["environment_download_stickers"])
            self.assertFalse(form["environment_download_images"])

    def test_structural_environment_depth_round_trip(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "env", "graph": "on", "environment_depth": "2"},
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn("environment_depth = 2", content.split("[scope]", 1)[-1].split("\n[", 1)[0])
            item_id = resp.json()["item"]["id"]
            loaded = self.client.get(reverse("operations-defaults-item", args=["structural_analysis", item_id]))
            self.assertEqual(loaded.json()["values"]["environment_depth"], 2)

    def test_structural_save_round_trip(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "Big run",
                    "graph": "on",
                    "html": "on",
                    "fa2_iterations": "3000",
                    "measures": ["PAGERANK", "DIFFUSIONLAG(window=60)"],
                    "timeline_step": "quarter",
                    "timeline_window": "12",
                    "robustness_strategies": ["pagerank", "random"],
                },
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn("graph = true", content)
            self.assertIn("fa2_iterations = 3000", content)
            # Measure tokens are saved verbatim, including per-instance parameters.
            self.assertIn('selected = ["PAGERANK", "DIFFUSIONLAG(window=60)"]', content)
            self.assertIn('timeline_step = "quarter"', content)
            self.assertIn("timeline_window = 12", content)
            self.assertIn('strategies = ["pagerank", "random"]', content)
            self.assertNotIn("enabled", content.split("[robustness]", 1)[-1].split("[", 1)[0])

    def test_robustness_strategies_empty_when_none_ticked(self) -> None:
        # `robustness.enabled` is not written — SA_ROBUSTNESS is derived
        # from bool(strategies) in settings.py.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "no-strats", "html": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertNotIn("enabled =", content.split("[robustness]", 1)[-1].split("[", 1)[0])
            self.assertIn("strategies = []", content)

    def test_blank_int_falls_back_to_default(self) -> None:
        # The defaults are now factory-empty no-ops (community_distribution_threshold = 0).
        # A blank form value falls back to the no-op default, not to a curated value.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "community_distribution_threshold": "", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("community_distribution_threshold = 0", _saved_file_content(tmp, ".operations-structural"))

    def test_community_backbone_alpha_round_trip(self) -> None:
        # Saved under [communities] and projected back onto the form by the load endpoint.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "community_backbone_alpha": "0.05", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn("backbone_alpha = 0.05", content.split("[communities]", 1)[-1])

    def test_coordination_backbone_alpha_round_trip(self) -> None:
        # Saved under [coordination], and handed to the command as its own flag.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "coordination_backbone_alpha": "0.05", "coordination_2d": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn("backbone_alpha = 0.05", content.split("[coordination]", 1)[-1])
        resp = self.client.post(
            reverse("operations-write-cli-command", args=["structural_analysis"]),
            data={"coordination_2d": "on", "coordination_backbone_alpha": "0.05"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("--coordination-backbone-alpha 0.05", resp.json()["command"])

    def test_calibration_round_trip(self) -> None:
        # The chosen calibration is saved by name under [computation] and projected back onto the form.
        from webapp.models import Calibration

        Calibration.objects.create(name="Spring corpus", values={})
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "calibration": "Spring corpus", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn('calibration = "Spring corpus"', content.split("[computation]", 1)[-1])
            snapshot = resp.json()["item"]["id"]
            values = self.client.get(
                reverse("operations-defaults-item", args=["structural_analysis", snapshot])
            ).json()["values"]
            self.assertEqual(values["calibration"], "Spring corpus")
            # A form naming a calibration that is not saved is not kept.
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "calibration": "Autumn", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 400)

    def test_fa2_iterations_multiplier_form_saved_as_string(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "fa2_iterations": "10x", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn('fa2_iterations = "10x"', _saved_file_content(tmp, ".operations-structural"))

    def test_fa2_iterations_integer_form_saved_as_int(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "fa2_iterations": "3000", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("fa2_iterations = 3000", _saved_file_content(tmp, ".operations-structural"))

    def test_fa2_iterations_blank_falls_back_to_default(self) -> None:
        # No-op factory default is "" (empty string) — the saved file mirrors it.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "fa2_iterations": "", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn('fa2_iterations = ""', _saved_file_content(tmp, ".operations-structural"))

    def test_community_palette_round_trip(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "t",
                    "community_palette": "vaporwave",
                    "community_palette_reversed": "on",
                    "graph": "on",
                },
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn('community_palette = "vaporwave"', content)
            self.assertIn("community_palette_reversed = true", content)

    def test_community_palette_reversed_unchecked_persists_false(self) -> None:
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "community_palette": "vaporwave", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("community_palette_reversed = false", _saved_file_content(tmp, ".operations-structural"))

    def test_save_rejects_unknown_palette(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "t", "community_palette": "NOT_A_REAL_PALETTE", "graph": "on"},
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("Unknown palette", resp.json()["error"])

    def test_save_rejects_module_role_basis_not_in_strategies(self) -> None:
        # MODULEROLE(basis=LEIDEN) is configured but community_strategies doesn't include LEIDEN —
        # the MODULEROLE measure would point at a partition that's never computed.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "bad-basis",
                    "measures": ["MODULEROLE(basis=LEIDEN)"],
                    "community_strategies": ["KCORE"],
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("MODULEROLE basis", resp.json()["error"])

    def test_save_accepts_module_role_when_basis_in_strategies(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "good-basis",
                    "measures": ["MODULEROLE(basis=LEIDEN)"],
                    "community_strategies": ["LEIDEN", "KCORE"],
                },
            )
            self.assertEqual(resp.status_code, 200)

    def test_save_rejects_module_role_basis_unknown_strategy(self) -> None:
        # MODULEROLE basis is free-form (it may name a LABELGROUP), so an unknown basis is
        # caught by settings validation: it must be one of the selected community strategies.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "bogus-basis",
                    "measures": ["MODULEROLE(basis=NOT_A_REAL_STRATEGY)"],
                    "community_strategies": ["LEIDEN"],
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("must be one of the selected community strategies", resp.json()["error"])

    def test_save_accepts_repeated_parameterised_measure(self) -> None:
        # The same measure may be saved more than once with different parameters.
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "two-lags",
                    "measures": ["DIFFUSIONLAG(window=30)", "DIFFUSIONLAG(window=60)"],
                    "community_strategies": ["LEIDEN"],
                },
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn('selected = ["DIFFUSIONLAG(window=30)", "DIFFUSIONLAG(window=60)"]', content)

    def test_save_rejects_duplicate_drop_once_measure(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={"title": "dup", "measures": ["PAGERANK", "PAGERANK"]},
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("more than once", resp.json()["error"])

    def test_save_rejects_consensus_matrix_with_few_strategies(self) -> None:
        # Consensus matrix needs ≥2 non-metadata strategies; a LABELGROUP metadata partition
        # (the ORGANIZATION successor) doesn't count, so LABELGROUP1 + LEIDEN is too thin.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "thin-consensus",
                    "consensus_matrix": "on",
                    "community_strategies": ["LABELGROUP1", "LEIDEN"],  # only 1 non-metadata
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("Consensus matrix requires", resp.json()["error"])

    def test_save_accepts_consensus_matrix_with_two_strategies(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "ok-consensus",
                    "consensus_matrix": "on",
                    "community_strategies": ["LEIDEN", "LEIDEN_DIRECTED"],
                },
            )
            self.assertEqual(resp.status_code, 200)

    def test_save_rejects_consensus_matrix_counting_kcore(self) -> None:
        # KCORE is a shell decomposition the matrix excludes, so LEIDEN + KCORE is still too thin.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "kcore-consensus",
                    "consensus_matrix": "on",
                    "community_strategies": ["LEIDEN", "KCORE"],
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("Consensus matrix requires", resp.json()["error"])

    def test_save_rejects_consensus_strategy_with_few_inputs(self) -> None:
        # The CONSENSUS strategy aggregates the other algorithmic partitions; KCORE and another
        # CONSENSUS instance don't count as inputs.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "thin-consensus-strategy",
                    "community_strategies": ["LEIDEN", "KCORE", "CONSENSUS"],
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("Consensus strategy requires", resp.json()["error"])

    def test_save_accepts_consensus_strategy_with_two_inputs(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "ok-consensus-strategy",
                    "community_strategies": ["LEIDEN", "LOUVAIN", "CONSENSUS(threshold=0.75)"],
                },
            )
            self.assertEqual(resp.status_code, 200)

    def test_save_persists_label_groups_separately(self) -> None:
        # The "Label groups" field is stored under communities.label_groups, not folded into
        # communities.strategies, so the two selectors round-trip independently. (The seed migration
        # creates a primary partition LabelGroup at pk=1, so LABELGROUP1 is a valid token.)
        with _RedirectConfigPathsForRunner() as tmp:
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "with-label-group",
                    "label_groups": ["LABELGROUP1"],
                    "community_strategies": ["LEIDEN_DIRECTED"],
                },
            )
            self.assertEqual(resp.status_code, 200)
            content = _saved_file_content(tmp, ".operations-structural")
            self.assertIn('label_groups = ["LABELGROUP1"]', content)
            self.assertIn('strategies = ["LEIDEN_DIRECTED"]', content)

    def test_save_consensus_matrix_counts_label_groups_as_metadata(self) -> None:
        # A label group selected in its own field is still a metadata partition, so it doesn't count
        # toward the ≥2 algorithmic strategies the consensus matrix needs — proving the validator
        # reads label_groups together with community_strategies.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "thin-consensus-lg",
                    "consensus_matrix": "on",
                    "label_groups": ["LABELGROUP1"],
                    "community_strategies": ["LEIDEN"],  # only 1 algorithmic strategy
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("Consensus matrix requires", resp.json()["error"])

    def test_save_accepts_module_role_basis_on_selected_label_group(self) -> None:
        # A MODULEROLE basis may name a label group selected in the "Label groups" field; the
        # basis-in-selected-strategies check must therefore see label_groups too.
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["structural_analysis"]),
                data={
                    "title": "role-on-label-group",
                    "measures": ["MODULEROLE(basis=LABELGROUP1)"],
                    "label_groups": ["LABELGROUP1"],
                },
            )
            self.assertEqual(resp.status_code, 200)

    def test_save_rejects_overlong_title(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.post(
                reverse("operations-defaults", args=["crawl_channels"]),
                data={"title": "x" * 121, "get_channels_info": "on"},
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("at most", resp.json()["error"])

    def test_save_named_advances_timestamp_on_collision(self) -> None:
        # Two saves within the same UTC second must not silently overwrite —
        # the second one's filename should advance by 1 second.
        from webapp_engine.config import save_named

        with _RedirectConfigPathsForRunner() as tmp:
            first = save_named("crawl_channels", {}, title="first")
            second = save_named("crawl_channels", {}, title="second")
            self.assertNotEqual(first["id"], second["id"])
            self.assertTrue((tmp / first["filename"]).exists())
            self.assertTrue((tmp / second["filename"]).exists())
            self.assertIn('title = "first"', (tmp / first["filename"]).read_text())
            self.assertIn('title = "second"', (tmp / second["filename"]).read_text())

    def test_list_returns_base_when_only_baseline_present(self) -> None:
        from webapp_engine.config import write_baseline

        with _RedirectConfigPathsForRunner():
            write_baseline("crawl_channels", {"downloads": {"images": True}})
            resp = self.client.get(reverse("operations-defaults", args=["crawl_channels"]))
            self.assertEqual(resp.status_code, 200)
            items = resp.json()["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], "base")
            self.assertEqual(items[0]["title"], "Pulpit defaults")

    def test_list_then_load_round_trip(self) -> None:
        with _RedirectConfigPathsForRunner():
            self.client.post(
                reverse("operations-defaults", args=["crawl_channels"]),
                data={"title": "Snap1", "download_audio": "on"},
            )
            items = self.client.get(reverse("operations-defaults", args=["crawl_channels"])).json()["items"]
            snap = next(it for it in items if it["title"] == "Snap1")
            resp = self.client.get(reverse("operations-defaults-item", args=["crawl_channels", snap["id"]]))
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["values"]["download_audio"])

    def test_load_unknown_id_returns_404(self) -> None:
        with _RedirectConfigPathsForRunner():
            resp = self.client.get(reverse("operations-defaults-item", args=["crawl_channels", "2099-01-01T00-00-00Z"]))
            self.assertEqual(resp.status_code, 404)


class PaletteColorsViewTests(TestCase):
    def test_known_palette_returns_hex_list(self) -> None:
        resp = self.client.get(reverse("operations-palette", args=["vaporwave"]))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["name"], "vaporwave")
        self.assertFalse(data["reverse"])
        self.assertTrue(data["colors"])
        for hex_value in data["colors"]:
            self.assertRegex(hex_value, r"^#[0-9a-fA-F]{6}$")

    def test_reverse_query_param_returns_reversed_colours(self) -> None:
        canonical = self.client.get(reverse("operations-palette", args=["vaporwave"])).json()["colors"]
        reversed_colors = self.client.get(reverse("operations-palette", args=["vaporwave"]) + "?reverse=1").json()[
            "colors"
        ]
        self.assertEqual(reversed_colors, list(reversed(canonical)))

    def test_unknown_palette_returns_404(self) -> None:
        resp = self.client.get(reverse("operations-palette", args=["NOT_A_REAL_PALETTE"]))
        self.assertEqual(resp.status_code, 404)


# ---------------------------------------------------------------------------
# Pause: runner/tasks.py state + requests, runner/views.py endpoints
# ---------------------------------------------------------------------------


class PauseStateTests(_TmpMixin, TestCase):
    def _running(self, task: str = "crawl_channels") -> None:
        import os

        _write_meta(self.tmp_dir, task, pid=os.getpid())

    def _touch(self, task: str, suffix: str) -> None:
        (self.tmp_dir / f"runner_{task}{suffix}").touch()

    def _pause(self, task: str = "crawl_channels") -> str:
        from runner.tasks import get_status

        return get_status(task)["pause"]

    def test_idle_task_has_no_pause(self):
        self.assertEqual(self._pause(), "none")

    def test_running_without_files_is_none(self):
        self._running()
        self.assertEqual(self._pause(), "none")

    def test_request_file_alone_is_requested(self):
        self._running()
        self._touch("crawl_channels", ".pause")
        self.assertEqual(self._pause(), "requested")

    def test_both_files_is_paused(self):
        self._running()
        self._touch("crawl_channels", ".pause")
        self._touch("crawl_channels", ".paused")
        self.assertEqual(self._pause(), "paused")

    def test_paused_file_without_request_is_resuming(self):
        self._running()
        self._touch("crawl_channels", ".paused")
        self.assertEqual(self._pause(), "resuming")

    def test_finished_run_ignores_leftover_files(self):
        _write_meta(self.tmp_dir, "crawl_channels", exit_code=143)
        self._touch("crawl_channels", ".pause")
        self._touch("crawl_channels", ".paused")
        self.assertEqual(self._pause(), "none")

    def test_non_pausable_task_ignores_files(self):
        self._running("structural_analysis")
        self._touch("structural_analysis", ".pause")
        self.assertEqual(self._pause("structural_analysis"), "none")


class PauseRequestTests(_TmpMixin, TestCase):
    def _request(self, task: str = "crawl_channels") -> Path:
        return self.tmp_dir / f"runner_{task}.pause"

    def test_request_on_running_task_creates_the_file(self):
        import os

        from runner.tasks import request_pause

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        self.assertTrue(request_pause("crawl_channels"))
        self.assertTrue(self._request().exists())

    def test_request_on_finished_task_is_refused(self):
        from runner.tasks import request_pause

        _write_meta(self.tmp_dir, "crawl_channels", exit_code=0)
        self.assertFalse(request_pause("crawl_channels"))
        self.assertFalse(self._request().exists())

    def test_request_on_non_pausable_task_is_refused(self):
        import os

        from runner.tasks import request_pause

        _write_meta(self.tmp_dir, "structural_analysis", pid=os.getpid())
        self.assertFalse(request_pause("structural_analysis"))
        self.assertFalse(self._request("structural_analysis").exists())

    def test_cancel_removes_the_request(self):
        from runner.tasks import cancel_pause

        self._request().touch()
        self.assertTrue(cancel_pause("crawl_channels"))
        self.assertFalse(self._request().exists())

    def test_cancel_without_request_returns_false(self):
        from runner.tasks import cancel_pause

        self.assertFalse(cancel_pause("crawl_channels"))

    def test_cancel_leaves_the_paused_file_to_the_command(self):
        from runner.tasks import cancel_pause

        self._request().touch()
        paused = self.tmp_dir / "runner_crawl_channels.paused"
        paused.touch()
        cancel_pause("crawl_channels")
        self.assertTrue(paused.exists())  # the command removes it once it has reconnected

    def test_reset_clears_pause_files(self):
        from runner.tasks import reset

        _write_meta(self.tmp_dir, "crawl_channels", exit_code=143)
        self._request().touch()
        (self.tmp_dir / "runner_crawl_channels.paused").touch()
        self.assertTrue(reset("crawl_channels"))
        self.assertEqual(list(self.tmp_dir.glob("runner_crawl_channels.paus*")), [])

    def test_launch_clears_stale_files_and_passes_their_paths(self):
        from runner.control import PAUSE_REQUEST_ENV, PAUSED_ENV
        from runner.tasks import launch

        self._request().touch()
        (self.tmp_dir / "runner_crawl_channels.paused").touch()
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        with patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen:
            launch("crawl_channels", [])
        self.assertEqual(list(self.tmp_dir.glob("runner_crawl_channels.paus*")), [])
        env = mock_popen.call_args.kwargs["env"]
        self.assertEqual(env[PAUSE_REQUEST_ENV], str(self._request()))
        self.assertEqual(env[PAUSED_ENV], str(self.tmp_dir / "runner_crawl_channels.paused"))

    def test_launch_of_non_pausable_task_passes_no_paths(self):
        import os

        from runner.control import PAUSE_REQUEST_ENV
        from runner.tasks import launch

        mock_proc = MagicMock()
        mock_proc.pid = 12345
        environ = {k: v for k, v in os.environ.items() if k != PAUSE_REQUEST_ENV}
        with (
            patch.dict("os.environ", environ, clear=True),
            patch("runner.tasks.subprocess.Popen", return_value=mock_proc) as mock_popen,
        ):
            launch("structural_analysis", [])
        self.assertNotIn(PAUSE_REQUEST_ENV, mock_popen.call_args.kwargs["env"])


class PauseViewTests(TestCase):
    def test_unknown_task_returns_404(self):
        for name in ("operations-pause", "operations-pause-cancel"):
            resp = self.client.post(reverse(name, args=["no_such_task"]))
            self.assertEqual(resp.status_code, 404)

    def test_non_pausable_task_returns_400(self):
        for name in ("operations-pause", "operations-pause-cancel"):
            resp = self.client.post(reverse(name, args=["structural_analysis"]))
            self.assertEqual(resp.status_code, 400)

    def test_request_returns_the_new_state(self):
        with (
            patch("runner.views.tasks.request_pause", return_value=True),
            patch("runner.views.tasks.get_status", return_value={"pause": "requested"}),
        ):
            resp = self.client.post(reverse("operations-pause", args=["crawl_channels"]))
        self.assertEqual(resp.json(), {"requested": True, "pause": "requested"})

    def test_cancel_returns_the_new_state(self):
        with (
            patch("runner.views.tasks.cancel_pause", return_value=True),
            patch("runner.views.tasks.get_status", return_value={"pause": "resuming"}),
        ):
            resp = self.client.post(reverse("operations-pause-cancel", args=["search_channels"]))
        self.assertEqual(resp.json(), {"cancelled": True, "pause": "resuming"})

    def test_panel_renders_pause_buttons_on_pausable_cards_only(self):
        resp = self.client.get(reverse("operations"))
        self.assertContains(resp, 'id="pause-crawl_channels"')
        self.assertContains(resp, 'id="pause-cancel-search_channels"')
        self.assertNotContains(resp, 'id="pause-structural_analysis"')

    def test_panel_badge_reads_paused(self):
        def fake_status(name):
            from runner.tasks import _idle_status

            if name == "crawl_channels":
                return {**_idle_status(), "status": "running", "pid": 1, "pause": "paused"}
            return _idle_status()

        with patch("runner.views.tasks.get_status", side_effect=fake_status):
            resp = self.client.get(reverse("operations"))
        self.assertContains(resp, 'class="ops-badge ops-badge--paused" id="badge-crawl_channels"')
        self.assertContains(resp, 'data-pause="paused" data-running="1"')


# ---------------------------------------------------------------------------
# runner/control.py — the command side
# ---------------------------------------------------------------------------


class _FakeConnections:
    def __init__(self, in_atomic_block: bool = False) -> None:
        self.closed = 0
        self._conn = MagicMock(in_atomic_block=in_atomic_block)

    def all(self, initialized_only: bool = False):
        return [self._conn]

    def close_all(self) -> None:
        self.closed += 1


class PauseGateTests(_TmpMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.request = self.tmp_dir / "req"
        self.paused = self.tmp_dir / "ack"
        self.events: list[str] = []
        self.out = MagicMock()

    def _gate(self, sleep=None):
        from runner.control import PauseGate

        return PauseGate(self.request, self.paused, stdout=self.out, sleep=sleep or self._resume_on_first_sleep)

    def _resume_on_first_sleep(self, _seconds):
        self.events.append(f"sleep paused_file={self.paused.exists()}")
        self.request.unlink()

    def _lines(self) -> str:
        return "\n".join(str(call.args[0]) for call in self.out.write.call_args_list)

    def test_disabled_gate_is_a_no_op(self):
        from runner.control import PauseGate

        gate = PauseGate()
        self.assertFalse(gate.enabled)
        with gate.holding(lambda: self.events.append("release"), lambda: None, label="x"):
            self.assertFalse(gate.checkpoint())
        self.assertEqual(gate._holds, [])
        self.assertEqual(self.events, [])

    def test_from_env(self):
        from runner.control import PAUSE_REQUEST_ENV, PAUSED_ENV, PauseGate

        with patch.dict("os.environ", {PAUSE_REQUEST_ENV: str(self.request), PAUSED_ENV: str(self.paused)}):
            gate = PauseGate.from_env()
        self.assertEqual((gate.request_path, gate.paused_path), (self.request, self.paused))
        with patch.dict("os.environ", {PAUSE_REQUEST_ENV: "", PAUSED_ENV: ""}):
            self.assertFalse(PauseGate.from_env().enabled)

    def test_no_request_does_nothing(self):
        gate = self._gate()
        fake = _FakeConnections()
        with patch("runner.control.connections", fake):
            self.assertFalse(gate.checkpoint())
        self.assertEqual(fake.closed, 0)

    def test_pause_releases_waits_and_restores(self):
        gate = self._gate()
        self.request.touch()
        fake = _FakeConnections()
        with (
            patch("runner.control.connections", fake),
            gate.holding(lambda: self.events.append("release A"), lambda: self.events.append("restore A"), label="A"),
            gate.holding(lambda: self.events.append("release B"), lambda: self.events.append("restore B"), label="B"),
        ):
            self.assertTrue(gate.checkpoint())
        # Released last-in first-out, the paused file written before the wait, restored in order.
        self.assertEqual(self.events, ["release B", "release A", "sleep paused_file=True", "restore A", "restore B"])
        self.assertEqual(fake.closed, 1)
        self.assertFalse(self.paused.exists())
        self.assertIn("Paused: released the database and A and B.", self._lines())
        self.assertIn("Resumed after", self._lines())

    def test_the_time_spent_paused_is_kept(self):
        import itertools

        gate = self._gate()
        fake = _FakeConnections()
        ticks = itertools.count(100.0, 30.0)  # each look at the clock is 30 seconds after the one before
        with patch("runner.control.connections", fake), patch("runner.control.time.monotonic", lambda: next(ticks)):
            self.assertEqual(gate.paused_seconds, 0.0)
            for _ in range(2):  # two pauses add up
                self.request.touch()
                self.assertTrue(gate.checkpoint())
        self.assertEqual(gate.paused_seconds, 60.0)

    def test_inside_a_transaction_waits_for_the_next_checkpoint(self):
        gate = self._gate()
        self.request.touch()
        fake = _FakeConnections(in_atomic_block=True)
        with patch("runner.control.connections", fake):
            self.assertFalse(gate.checkpoint())
        self.assertEqual(fake.closed, 0)
        self.assertFalse(self.paused.exists())
        self.assertTrue(self.request.exists())

    def test_real_atomic_block_is_detected(self):
        # TestCase wraps the test in a transaction: the real guard must refuse to close it.
        gate = self._gate()
        self.request.touch()
        SearchTerm.objects.exists()  # initialise the connection inside the test transaction
        self.assertFalse(gate.checkpoint())
        self.assertFalse(self.paused.exists())

    def test_failed_restore_stays_paused_until_the_next_resume(self):
        attempts = []

        def restore():
            attempts.append(1)
            if len(attempts) == 1:
                raise ConnectionError("network down")

        def sleep(_seconds):
            self.request.unlink()

        gate = self._gate(sleep=sleep)
        self.request.touch()
        with patch("runner.control.connections", _FakeConnections()), gate.holding(lambda: None, restore, label="T"):
            self.assertTrue(gate.checkpoint())
        self.assertEqual(len(attempts), 2)
        self.assertIn("Could not resume (network down): still paused.", self._lines())
        self.assertFalse(self.paused.exists())

    def test_abort_while_paused_removes_the_paused_file_without_restoring(self):
        def sleep(_seconds):
            raise SystemExit(143)

        gate = self._gate(sleep=sleep)
        self.request.touch()
        with (
            patch("runner.control.connections", _FakeConnections()),
            gate.holding(lambda: None, lambda: self.events.append("restore"), label="T"),
            self.assertRaises(SystemExit),
        ):
            gate.checkpoint()
        self.assertEqual(self.events, [])
        self.assertFalse(self.paused.exists())


class SigtermExitsTests(TestCase):
    def test_sigterm_raises_system_exit_and_handler_is_restored(self):
        import os
        import signal
        import time

        from runner.control import sigterm_exits

        before = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(SystemExit) as caught, sigterm_exits():
            os.kill(os.getpid(), signal.SIGTERM)
            for _ in range(100):  # the handler runs at the next bytecode boundary
                time.sleep(0.01)
        self.assertEqual(caught.exception.code, 143)
        self.assertIs(signal.getsignal(signal.SIGTERM), before)


# ---------------------------------------------------------------------------
# runner/tmp_dir.py — what writes in tmp/, and emptying it
# ---------------------------------------------------------------------------


class TmpDirTests(_TmpMixin, TestCase):
    def setUp(self):
        super().setUp()
        # exports/ under a throwaway BASE_DIR: never the real one.
        self._base = tempfile.TemporaryDirectory()
        self.exports_dir = Path(self._base.name) / "exports"
        self.exports_dir.mkdir()
        self._base_dir = override_settings(BASE_DIR=Path(self._base.name))
        self._base_dir.enable()

    def tearDown(self):
        self._base_dir.disable()
        self._base.cleanup()
        super().tearDown()

    def _old(self, path: Path) -> Path:
        """Backdate an entry past the fresh-crawl grace period."""
        import os
        import time

        old = time.time() - 3600
        os.utime(path, (old, old), follow_symlinks=False)
        return path

    def _leftover_crawl(self, name: str = "crawl_channels_dead") -> Path:
        folder = self.tmp_dir / name
        folder.mkdir()
        (folder / "half.jpg").write_bytes(b"x" * 100)
        (self.tmp_dir / f"{name}.lock").write_bytes(b"")  # its process is gone: nobody holds it
        self._old(self.tmp_dir / f"{name}.lock")
        return self._old(folder)

    def _groups(self, data: dict) -> dict:
        return {g["key"]: (g["entries"], g["bytes"]) for g in data["groups"]}

    def _export_dir(self, name: str, size: int = 10) -> Path:
        folder = self.exports_dir / name
        folder.mkdir()
        (folder / "summary.json").write_bytes(b"s" * size)
        return self._old(folder)

    def test_lock_is_seen_while_held_and_removed_after(self):
        from runner.tmp_dir import held_lock, is_locked

        lock = self.tmp_dir / "x.lock"
        self.assertFalse(is_locked(lock))
        with held_lock(lock):
            self.assertTrue(is_locked(lock))
        self.assertFalse(lock.exists())
        self.assertFalse(is_locked(lock))

    def test_crawl_download_dir_is_locked_for_the_run_and_removed_after(self):
        from runner.tmp_dir import crawl_download_dir, is_locked

        with crawl_download_dir() as path:
            folder = Path(path)
            self.assertEqual(folder.parent, self.tmp_dir)
            self.assertTrue(folder.name.startswith("crawl_channels_"))
            self.assertTrue(is_locked(Path(path + ".lock")))
        self.assertEqual(list(self.tmp_dir.iterdir()), [])

    def test_scan_groups_the_entries(self):
        from runner.tmp_dir import scan

        self._leftover_crawl()
        (self.tmp_dir / "runner_crawl_channels.log").write_bytes(b"y" * 10)
        (self.tmp_dir / "stray.txt").write_bytes(b"z" * 3)
        data = scan()
        groups = self._groups(data)
        self.assertEqual(groups["crawl"], (2, 100))  # the folder and its dead lock
        self.assertEqual(groups["tasks"], (1, 10))
        self.assertEqual(groups["other"], (1, 3))
        self.assertEqual(data["total_bytes"], 113)
        self.assertEqual(data["blockers"], [])
        self.assertTrue(data["clearable"])

    def test_empty_folder_is_not_clearable(self):
        from runner.tmp_dir import scan

        self.assertFalse(scan()["clearable"])

    def test_running_panel_task_blocks(self):
        import os

        from runner.tmp_dir import scan

        self._leftover_crawl()
        _write_meta(self.tmp_dir, "structural_analysis", pid=os.getpid())
        data = scan()
        self.assertEqual(data["blockers"], ["Structural Analysis is running in the Operations panel."])
        self.assertFalse(data["clearable"])

    def test_running_calibration_blocks(self):
        import os

        from runner.tmp_dir import scan

        self._leftover_crawl()
        _write_meta(self.tmp_dir, "calibrate", pid=os.getpid())
        self.assertEqual(scan()["blockers"], ["A calibration is running (Manage → Calibration)."])

    def test_terminal_crawl_blocks(self):
        from runner.tmp_dir import held_lock, scan

        folder = self.tmp_dir / "crawl_channels_live"
        folder.mkdir()
        self._old(folder)  # old enough that only the lock says it is in use
        with held_lock(self.tmp_dir / "crawl_channels_live.lock"):
            data = scan()
        self.assertEqual(self._groups(data)["crawl_active"][0], 2)
        self.assertEqual(
            data["blockers"],
            [f"A crawl started from a terminal is downloading into {self.tmp_dir.name}/crawl_channels_live/."],
        )
        self.assertFalse(data["clearable"])

    def test_a_just_created_crawl_folder_counts_as_in_use(self):
        from runner.tmp_dir import scan

        (self.tmp_dir / "crawl_channels_new").mkdir()  # its run may not have taken the lock yet
        self.assertEqual(self._groups(scan())["crawl_active"][0], 1)

    def test_clear_refuses_while_in_use(self):
        import os

        from runner.tmp_dir import TmpInUseError, clear

        self._leftover_crawl()
        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        with self.assertRaises(TmpInUseError) as caught:
            clear()
        self.assertEqual(caught.exception.blockers, ["Crawl Channels is running in the Operations panel."])
        self.assertTrue((self.tmp_dir / "crawl_channels_dead").exists())

    def test_clear_empties_the_folder_and_keeps_it(self):
        from runner.tmp_dir import clear

        self._leftover_crawl()
        _write_meta(self.tmp_dir, "crawl_channels", exit_code=0)
        (self.tmp_dir / "runner_crawl_channels.log").write_bytes(b"y" * 10)
        report = clear()
        self.assertEqual(list(self.tmp_dir.iterdir()), [])
        self.assertTrue(self.tmp_dir.is_dir())
        self.assertEqual(report.removed_entries, 4)
        self.assertGreaterEqual(report.freed_bytes, 110)
        self.assertEqual(report.errors, [])

    def test_clear_reports_what_it_could_not_remove_without_its_absolute_path(self):
        from runner.tmp_dir import clear

        folder = self._leftover_crawl()
        refusal = PermissionError(13, "Permission denied", str(folder / "half.jpg"))
        with patch("runner.tmp_dir._remove", side_effect=refusal):
            report = clear()
        self.assertIn(f"{self.tmp_dir.name}/crawl_channels_dead: Permission denied", report.errors)
        self.assertFalse(any(str(self.tmp_dir) in error for error in report.errors))

    def test_clear_unlinks_a_symlink_without_following_it(self):
        from runner.tmp_dir import clear

        with tempfile.TemporaryDirectory() as outside:
            kept = Path(outside) / "keep.txt"
            kept.write_text("mine")
            (self.tmp_dir / "link").symlink_to(outside, target_is_directory=True)
            clear()
            self.assertTrue(kept.exists())
        self.assertFalse((self.tmp_dir / "link").exists())

    def test_clear_empties_the_page_cache_through_the_cache_api(self):
        from django.core.cache import caches

        from runner.tmp_dir import clear, scan

        location = self.tmp_dir / "django-cache"
        file_cache = {
            "default": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache", "LOCATION": str(location)}
        }
        with override_settings(CACHES=file_cache):
            caches["default"].set("k", "v")
            self.assertEqual(self._groups(scan())["cache"][0], 1)
            report = clear()
            self.assertIsNone(caches["default"].get("k"))
        self.assertTrue(report.cache_cleared)
        self.assertTrue(location.is_dir())  # emptied, not removed: a write in flight still finds it

    def test_launches_wait_while_tmp_is_emptied(self):
        from runner import tasks

        with tasks.launches_held():
            self.assertTrue(all(lock.locked() for lock in tasks._LAUNCH_LOCKS.values()))
        self.assertFalse(any(lock.locked() for lock in tasks._LAUNCH_LOCKS.values()))

    def test_lock_held_elsewhere_is_waited_for_then_refused(self):
        import threading
        import time

        from runner.tmp_dir import LockHeldError, held_lock, is_locked

        lock = self.tmp_dir / "x.lock"
        with held_lock(lock), self.assertRaises(LockHeldError):
            with held_lock(lock, wait=0):
                pass
        # A holder letting go within the wait (Maintenance probing it) is waited for, and the
        # waiter ends up holding the file that is there, not the one its holder removed.
        released = threading.Event()

        def hold_briefly():
            with held_lock(lock):
                released.wait(0.2)

        holder = threading.Thread(target=hold_briefly)
        holder.start()
        time.sleep(0.05)
        with held_lock(lock, wait=2):
            self.assertTrue(is_locked(lock))
        holder.join()
        self.assertFalse(lock.exists())

    def test_scan_lists_what_stopped_analyses_left_in_exports(self):
        from runner.tmp_dir import scan

        self._export_dir("published", size=7)  # an export: never listed
        self._export_dir("published.old", size=5)  # its backup, left by a run killed while publishing
        self._export_dir("killed.tmp", size=3)
        (self.exports_dir / "killed.lock").write_bytes(b"")
        self._old(self.exports_dir / "killed.lock")
        self._export_dir("halfway.old", size=2)  # its export is missing: put back, not deleted
        (self.exports_dir / "notes.txt").write_text("not ours")
        data = scan()
        groups = self._groups(data)
        self.assertEqual(groups["exports"], (3, 8))  # published.old, killed.tmp, killed.lock
        self.assertEqual(groups["exports_restore"], (1, 2))
        self.assertEqual(groups["exports_active"], (0, 0))
        self.assertEqual(data["total_bytes"], 10)
        self.assertTrue(data["clearable"])

    def test_running_analysis_keeps_its_folders_without_blocking(self):
        from runner.tmp_dir import clear, export_in_progress, scan

        self._export_dir("stale.tmp")
        with export_in_progress("live"):
            self._export_dir("live.tmp")
            data = scan()
            self.assertEqual(self._groups(data)["exports_active"][0], 2)  # its staging and its lock
            self.assertEqual(data["blockers"], [])
            self.assertTrue(data["clearable"])
            report = clear()
            self.assertTrue((self.exports_dir / "live.tmp" / "summary.json").exists())
            self.assertFalse((self.exports_dir / "stale.tmp").exists())
            self.assertEqual(sorted(report.skipped), ["exports/live.lock", "exports/live.tmp"])
        self.assertFalse((self.exports_dir / "live.lock").exists())

    def test_only_a_running_analysis_is_nothing_to_delete(self):
        from runner.tmp_dir import export_in_progress, scan

        with export_in_progress("live"):
            self._export_dir("live.tmp")
            self.assertFalse(scan()["clearable"])

    def test_a_just_created_staging_folder_counts_as_in_use(self):
        from runner.tmp_dir import scan

        (self.exports_dir / "new.tmp").mkdir()
        self.assertEqual(self._groups(scan())["exports_active"][0], 1)

    def test_clear_removes_the_leftovers_and_puts_a_half_replaced_export_back(self):
        from runner.tmp_dir import clear

        self._export_dir("published")
        self._export_dir("published.old")
        self._export_dir("killed.tmp")
        (self.exports_dir / "killed.lock").write_bytes(b"")
        self._old(self.exports_dir / "killed.lock")
        self._export_dir("halfway.old")
        self._export_dir("halfway.tmp")  # the new export it was publishing: dropped, as the next run would
        (self.exports_dir / "notes.txt").write_text("not ours")
        report = clear()
        self.assertEqual(sorted(p.name for p in self.exports_dir.iterdir()), ["halfway", "notes.txt", "published"])
        self.assertTrue((self.exports_dir / "halfway" / "summary.json").exists())
        self.assertEqual(report.restored, ["halfway"])
        self.assertEqual(report.removed_entries, 4)
        self.assertEqual(report.freed_bytes, 30)
        self.assertEqual((report.skipped, report.errors), ([], []))

    def test_clear_refusal_keeps_the_exports_leftovers(self):
        import os

        from runner.tmp_dir import TmpInUseError, clear

        self._export_dir("killed.tmp")
        _write_meta(self.tmp_dir, "structural_analysis", pid=os.getpid())
        with self.assertRaises(TmpInUseError):
            clear()
        self.assertTrue((self.exports_dir / "killed.tmp").exists())

    def test_a_lock_taken_meanwhile_is_kept(self):
        from runner.tmp_dir import _remove_lock, held_lock

        lock = self.exports_dir / "live.lock"
        with held_lock(lock):
            self.assertFalse(_remove_lock(lock))
            self.assertTrue(lock.exists())
        lock.write_bytes(b"")
        self.assertTrue(_remove_lock(lock))
        self.assertFalse(lock.exists())

    def test_export_staging_goes_however_the_run_ends(self):
        from runner.tmp_dir import export_in_progress

        staging = self.exports_dir / "run.tmp"
        backup = self._export_dir("run.old")  # possibly the only published copy: never deleted here
        with export_in_progress("run"):
            staging.mkdir()
        self.assertFalse(staging.exists())
        with self.assertRaises(KeyboardInterrupt), export_in_progress("run"):
            staging.mkdir()
            raise KeyboardInterrupt
        self.assertFalse(staging.exists())
        self.assertTrue(backup.exists())
        self.assertEqual(sorted(p.name for p in self.exports_dir.iterdir()), ["run.old"])

    def test_the_cleanup_note_names_the_staging_while_the_run_lives(self):
        import os

        from runner.control import CLEANUP_ENV
        from runner.tmp_dir import export_in_progress

        note = self.tmp_dir / "runner_structural_analysis.cleanup.json"
        with patch.dict(os.environ, {CLEANUP_ENV: str(note)}), export_in_progress("run"):
            self.assertEqual(
                json.loads(note.read_text()),
                {"lock": str(self.exports_dir / "run.lock"), "remove": [str(self.exports_dir / "run.tmp")]},
            )
        self.assertFalse(note.exists())


# A stand-in for structural_analysis under the panel: holds its export's lock, stages, leaves the
# cleanup note through runner.control.removed_if_killed, then waits to be aborted.
_KILLED_CHILD = """
import fcntl, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from runner.control import removed_if_killed
exports = Path(sys.argv[2])
lock, staging = exports / "run.lock", exports / "run.tmp"
if sys.argv[3] == "hold":
    handle = open(lock, "a+b")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
staging.mkdir()
(staging / "half.json").write_text("{}")
with removed_if_killed(lock, [staging]):
    time.sleep(30)
"""


@skipIf(sys.platform == "win32", "the panel's abort is a POSIX signal")
class AbortCleanupTests(_TmpMixin, TestCase):
    """The panel's wrapper deletes what an aborted command named in its cleanup note."""

    def setUp(self):
        super().setUp()
        self.exports = self.tmp_dir / "exports"
        self.exports.mkdir()
        self.note = self.tmp_dir / "runner_structural_analysis.cleanup.json"

    def _abort(self, child_holds_lock: bool = True) -> tuple[dict, str]:
        import os
        import signal
        import subprocess
        import time

        from django.conf import settings

        from runner.control import CLEANUP_ENV
        from runner.tasks import _WRAPPER_SCRIPT

        meta = self.tmp_dir / "runner_structural_analysis.meta.json"
        meta.write_text(json.dumps({"pid": None, "exit_code": None}))
        child = [sys.executable, "-c", _KILLED_CHILD, str(settings.BASE_DIR), str(self.exports)]
        child.append("hold" if child_holds_lock else "free")
        wrapper = subprocess.Popen(
            [sys.executable, "-c", _WRAPPER_SCRIPT, str(meta), *child],
            env={**os.environ, CLEANUP_ENV: str(self.note)},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 20
        while not self.note.exists():  # the child is staging
            self.assertLess(time.monotonic(), deadline, "the child never wrote its cleanup note")
            time.sleep(0.02)
        wrapper.send_signal(signal.SIGTERM)  # what runner.tasks.abort sends
        out, _ = wrapper.communicate(timeout=20)
        return json.loads(meta.read_text()), out.decode()

    def test_abort_deletes_the_staging_and_the_dead_lock(self):
        meta, log = self._abort()
        self.assertEqual(meta["exit_code"], -15)  # killed outright, as before: no unwinding
        self.assertEqual(list(self.exports.iterdir()), [])
        self.assertFalse(self.note.exists())
        self.assertIn("Removing exports/run.tmp/", log)

    def test_a_run_that_took_the_lock_over_keeps_the_folders(self):
        from runner.tmp_dir import held_lock

        with held_lock(self.exports / "run.lock"):
            _meta, log = self._abort(child_holds_lock=False)
            self.assertTrue((self.exports / "run.tmp" / "half.json").exists())
        self.assertFalse(self.note.exists())
        self.assertNotIn("Removing", log)


# ---------------------------------------------------------------------------
# runner/resources.py — what a task costs the machine while it runs
# ---------------------------------------------------------------------------


def _reading(seconds=2.0, cpu=1.0, memory=100, machine_cpu=2.0, machine_memory=1000, **more):
    from runner.resources import Reading

    return Reading(seconds, cpu, memory, machine_cpu, machine_memory, **more)


class ResourcesHistoryTests(TestCase):
    """A run of any length in a bounded number of points, without losing a peak."""

    def test_merged_readings_keep_the_mean_use_and_the_largest_memory(self):
        from runner.resources import merged

        point = merged([_reading(1.0, cpu=4.0, memory=300), _reading(3.0, cpu=0.0, memory=900, processes=7, swap=5)])
        self.assertEqual((point.seconds, point.cpu, point.memory), (4.0, 1.0, 900))  # 4 cores for 1 s of 4
        self.assertEqual((point.processes, point.swap), (7, 5))
        # Traffic is a rate, like processor use: a burst of one second in four is a quarter of it over the four.
        burst = merged([_reading(1.0, received=8000.0, sent=400.0), _reading(3.0)])
        self.assertEqual((burst.received, burst.sent), (2000.0, 100.0))

    def test_the_points_stay_within_the_limit_whatever_the_length(self):
        from runner.resources import History

        history = History(limit=8)
        for index in range(1000):
            # One reading in a hundred is a burst: all cores, much memory.
            burst = index % 100 == 50
            history.add(_reading(2.0, cpu=8.0 if burst else 1.0, memory=5000 if burst else 100))
            self.assertLessEqual(len(history.points), 8)
        points = history.series()
        self.assertGreaterEqual(len(points), 4)
        self.assertEqual(history.stride & (history.stride - 1), 0)  # a power of two
        self.assertGreater(history.stride, 100)
        # Nothing is lost that matters: the time, the processor time spent, the peak of memory.
        self.assertAlmostEqual(sum(point.seconds for point in points), 2000.0)
        self.assertAlmostEqual(sum(point.cpu * point.seconds for point in points), 2.0 * (990 * 1.0 + 10 * 8.0))
        self.assertEqual(max(point.memory for point in points), 5000)

    def test_the_series_reaches_the_last_reading(self):
        from runner.resources import History

        history = History(limit=4)
        for _ in range(5):  # four make two points of two, the fifth waits for a sixth
            history.add(_reading(memory=100))
        self.assertEqual((len(history.points), history.stride), (2, 2))
        history.add(_reading(memory=777))
        self.assertEqual(history.series()[-1].memory, 777)
        self.assertEqual(sum(point.seconds for point in history.series()), 12.0)

    def test_figures_in_words(self):
        from runner.resources import duration, size

        self.assertEqual(
            [duration(value) for value in (0.4, 42, 60, 760, 3600, 5460, 86400, 183600)],
            ["0 s", "42 s", "1 min", "12 min 40 s", "1 h", "1 h 31 min", "1 d", "2 d 3 h"],
        )
        self.assertEqual(
            [size(value) for value in (300 * 1024, 850 * 1024**2, 6.2 * 1024**3)], ["300 KB", "850 MB", "6.2 GB"]
        )


@skipIf(__import__("runner.resources", fromlist=["psutil"]).psutil is None, "psutil is not installed")
class ResourcesMonitorTests(TestCase):
    """The monitor itself, watching this very process."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.path = Path(self._td.name) / "runner_task.resources.json"

    def _monitor(self, disk=False, disk_asked=True, **more):
        """A monitor of this process. Its disk activity is left out (as on a system that does not count it
        per process) unless a test is about it, so that the figures here do not depend on the platform;
        ``disk_asked`` false is a task whose launch does not ask for it."""
        import os

        from runner import resources

        with patch.object(resources, "DISK_ACTIVITY", disk):
            return resources.Monitor(os.getpid(), self.path, disk=disk_asked, **more)

    def test_a_reading_adds_up_the_task_and_reads_the_machine(self):
        import time

        monitor = self._monitor()
        end = time.monotonic() + 0.2
        while time.monotonic() < end:  # keep this process busy between the two looks
            sum(range(1000))
        reading = monitor.take()
        self.assertGreater(reading.cpu, 0.3)  # about one core, with room for a loaded machine
        self.assertLess(reading.cpu, 2.0)
        self.assertGreater(reading.memory, 10 * 1024**2)
        self.assertGreaterEqual(reading.processes, 1)
        self.assertGreaterEqual(reading.machine_memory, reading.memory)
        self.assertTrue(0 <= reading.machine_cpu <= monitor.sampler.cores)

    def test_the_file_the_pages_read(self):
        import time

        from runner.resources import read_file

        monitor = self._monitor(every=0.05)
        monitor.start()
        time.sleep(0.4)
        while_running = read_file(self.path)
        self.assertFalse(while_running["ended"])
        self.assertGreaterEqual(len(while_running["samples"]), 2)
        self.assertEqual(len(while_running["samples"][0]), 5)
        self.assertEqual(while_running["now"]["memory"], while_running["samples"][-1][2])
        line = monitor.finish()
        self.assertFalse(monitor.is_alive())
        ended = read_file(self.path)
        self.assertTrue(ended["ended"])
        self.assertEqual((ended["cores"], ended["memory_total"]), (monitor.sampler.cores, monitor.sampler.memory_total))
        self.assertGreaterEqual(ended["peak"]["memory"], ended["samples"][-1][2])
        times = [sample[0] for sample in ended["samples"]]
        self.assertEqual(times, sorted(times))
        self.assertTrue(line.startswith("Resources used: "))
        self.assertFalse(list(self.path.parent.glob("*.part")))

    def test_a_run_too_short_to_be_read_leaves_nothing(self):
        monitor = self._monitor(every=30)
        monitor.start()
        self.assertIsNone(monitor.finish())
        self.assertFalse(self.path.exists())

    def test_the_closing_line(self):
        from runner.resources import SWAP_NOTE_BYTES
        from runner.tasks import _classify_line

        monitor = self._monitor()
        monitor.sampler.cores, monitor.sampler.memory_total = 16, int(31.3 * 1024**3)
        monitor.readings, monitor.elapsed, monitor.started = 380, 760.0, monitor.started - 760.0
        monitor.peak_cpu, monitor.peak_memory, monitor.cpu_seconds = 11.8, int(6.2 * 1024**3), 100.0
        # The system's own count of the processor time, where there is one, includes what no reading saw.
        line = monitor.finish(cpu_seconds=5460.0)
        self.assertEqual(
            line,
            "Resources used: 12 min 40 s; processor time 1 h 31 min (7.2 of 16 cores on average, 11.8 at most); "
            "memory 6.2 GB at most, of the machine's 31.3 GB.",
        )
        # The panel colours a line by its words: this one stays plain.
        self.assertEqual(_classify_line(line, line), "")
        monitor.first_swap, monitor.peak_swap = 1024**3, 1024**3 + 2 * SWAP_NOTE_BYTES
        short = monitor.report()
        self.assertIn("The machine's swap grew by 512 MB meanwhile: it ran short of memory.", short)
        self.assertEqual(_classify_line(short, short), "line-warning")

    def test_a_task_that_mostly_waits_does_not_read_as_no_cores_at_all(self):
        from runner.resources import cores

        # A crawl waits on the network: a twentieth of a core on average is not "0.0", nor "0.1".
        self.assertEqual([cores(count) for count in (0.0, 0.004, 0.047, 0.094)], ["0.00", "0.00", "0.05", "0.09"])
        self.assertEqual(
            [cores(count) for count in (0.095, 0.14, 0.96, 4.88, 11.84)], ["0.1", "0.1", "1.0", "4.9", "11.8"]
        )
        monitor = self._monitor()
        monitor.sampler.cores, monitor.sampler.memory_total = 24, int(30.3 * 1024**3)
        monitor.readings, monitor.elapsed, monitor.started = 924, 1848.0, monitor.started - 1848.0
        # The highest reading is the command starting up, over several cores for half a second.
        monitor.peak_cpu, monitor.peak_memory = 4.88, 622 * 1024**2
        self.assertEqual(
            monitor.finish(cpu_seconds=86.4),
            "Resources used: 30 min 48 s; processor time 1 min 26 s (0.05 of 24 cores on average, 4.9 at most); "
            "memory 622 MB at most, of the machine's 30.3 GB.",
        )

    def test_sizes_are_told_in_the_unit_they_round_to(self):
        from runner.resources import size

        mb = 1024**2
        # A total summed from rates can fall a hair under a round figure: it is still that figure.
        self.assertEqual(
            [size(count) for count in (300 * 1024, mb - 600, mb - 0.0001, mb, 850 * mb)],
            ["300 KB", "1023 KB", "1 MB", "1 MB", "850 MB"],
        )
        self.assertEqual([size(count) for count in (6.2 * 1024 * mb, 2029 * 1024 * mb)], ["6.2 GB", "1.98 TB"])

    def _counters(self, **interfaces):
        from types import SimpleNamespace

        return {name: SimpleNamespace(bytes_recv=got, bytes_sent=sent) for name, (got, sent) in interfaces.items()}

    def test_the_network_is_the_machines_traffic_with_the_outside(self):
        from runner import resources

        physical = {"eth0", "wlan0"}
        seen = [
            self._counters(lo=(10**9, 10**9), eth0=(1000, 100), docker0=(50, 50), tun0=(700, 70)),
            # The tunnel's traffic left by eth0 and is counted there; wlan0 has just come up.
            self._counters(
                lo=(2 * 10**9, 2 * 10**9), eth0=(4000, 600), docker0=(90, 90), tun0=(2700, 370), wlan0=(5000, 5000)
            ),
            # eth0 was taken down and up: its counter went back. wlan0 counts from its first sight.
            self._counters(lo=(3 * 10**9, 3 * 10**9), eth0=(10, 10), wlan0=(5600, 5050)),
        ]
        with (
            patch.object(resources.psutil, "net_io_counters", side_effect=seen),
            patch.object(resources.NetworkCounter, "_is_physical", lambda self, name: name in physical),
        ):
            counter = resources.NetworkCounter()
            self.assertEqual(counter.read(), (3000, 500))
            self.assertEqual(counter.read(), (600, 50))

    def test_a_machine_with_no_physical_interface_is_read_on_all_but_the_loopback(self):
        from runner import resources

        seen = [self._counters(lo=(500, 500), eth0=(100, 10)), self._counters(lo=(900, 900), eth0=(350, 40))]
        with (
            patch.object(resources.psutil, "net_io_counters", side_effect=seen),
            patch.object(resources.NetworkCounter, "_is_physical", lambda self, name: False),  # a container
        ):
            counter = resources.NetworkCounter()
            self.assertEqual(counter.read(), (250, 30))

    def test_the_readings_with_the_network(self):
        from itertools import count

        from runner import resources
        from runner.tasks import _classify_line

        ticks = count()

        def growing(pernic=True):
            tick = next(ticks)  # 2,000,000 bytes received and 1,000 sent between two looks
            return self._counters(lo=(tick * 10**9, tick * 10**9), eth0=(tick * 2_000_000, tick * 1000))

        with (
            patch.object(resources.psutil, "net_io_counters", side_effect=growing),
            patch.object(resources.NetworkCounter, "_is_physical", lambda self, name: False),
        ):
            monitor = self._monitor(network=True)
            for _ in range(3):
                monitor.take()
            line = monitor.finish()
        readings = resources.read_file(self.path)
        self.assertEqual(readings["network"], {"received": 6_000_000, "sent": 3000})
        self.assertEqual([len(sample) for sample in readings["samples"]], [7, 7, 7])
        self.assertTrue(all(sample[5] > 0 and sample[6] > 0 for sample in readings["samples"]))
        self.assertEqual(set(readings["now"]) & {"received", "sent"}, {"received", "sent"})
        self.assertGreater(readings["peak"]["received"], readings["peak"]["sent"])
        self.assertTrue(line.endswith("; network, whole machine: 6 MB received, 3 KB sent."), line)
        self.assertEqual(_classify_line(line, line), "")

    def test_without_the_network_nothing_of_it_is_written(self):
        from runner import resources

        with patch.object(resources.psutil, "net_io_counters", side_effect=AssertionError("not asked")):
            monitor = self._monitor()
            monitor.take()
            line = monitor.finish()
        readings = resources.read_file(self.path)
        self.assertIsNone(readings["network"])
        self.assertEqual(len(readings["samples"][0]), 5)
        self.assertNotIn("received", readings["now"])
        self.assertNotIn("network", line)

    # ── the disk: what the task reads and writes ─────────────────────────────────────────────────────────

    def test_a_finished_helper_is_counted_once(self):
        from runner.resources import DiskCounter

        counter = DiskCounter((100, 1000))  # what the task's processes had read and written when watching began
        self.assertEqual(counter.since((150, 1400)), (50, 400))
        # A helper that had read 30 and written 300 has ended and waits to be collected: the system does not
        # show its count, so the sum dips. Nothing was un-read.
        self.assertEqual(counter.since((120, 1100)), (0, 0))
        # Collected: its count is in its parent's now, with the 5 and 50 it did at the very end. Only those
        # are new.
        self.assertEqual(counter.since((155, 1450)), (5, 50))

    def _disk_monitor(self, counts, **more):
        """A monitor of this process on a system that counts disk activity, where the count takes the
        values of ``counts`` one reading after the other (the first when watching begins)."""
        import os

        from runner import resources

        counts = iter(counts)
        patcher = patch.object(
            resources, "storage_counters", lambda process: next(counts) if process.pid == os.getpid() else None
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return self._monitor(disk=True, **more)

    def test_the_readings_with_the_disk(self):
        from runner import resources
        from runner.tasks import _classify_line

        mb = 1024**2
        monitor = self._disk_monitor([(2 * mb, 0), (6 * mb, 10 * mb), (6 * mb, 32 * mb)])
        monitor.take()
        monitor.take()
        line = monitor.finish()
        readings = resources.read_file(self.path)
        # Only what is read and written after watching began is the run's.
        self.assertEqual(readings["disk"], {"read": 4 * mb, "written": 32 * mb})
        # The network's two columns are there as zeros: a column means the same in every file.
        self.assertEqual([len(sample) for sample in readings["samples"]], [9, 9])
        self.assertEqual([sample[5:7] for sample in readings["samples"]], [[0, 0], [0, 0]])
        self.assertIsNone(readings["network"])
        self.assertGreater(readings["samples"][0][7], 0)
        self.assertEqual(readings["samples"][1][7], 0)
        self.assertGreater(readings["samples"][1][8], 0)
        self.assertEqual(set(readings["now"]) & {"read", "written"}, {"read", "written"})
        self.assertGreater(readings["peak"]["written"], 0)
        self.assertTrue(line.endswith("; disk: 4 MB read, 32 MB written."), line)
        self.assertEqual(_classify_line(line, line), "")

    def test_the_disk_comes_before_the_network_in_the_line_and_after_it_in_a_point(self):
        from types import SimpleNamespace

        from runner import resources

        traffic = iter([(0, 0), (5000, 100), (9000, 200)])

        def counters(pernic):
            received, sent = next(traffic)
            return {"eth0": SimpleNamespace(bytes_recv=received, bytes_sent=sent)}

        with (
            patch.object(resources.psutil, "net_io_counters", side_effect=counters),
            patch.object(resources.NetworkCounter, "_loopback", staticmethod(lambda: {"lo"})),
            patch.object(resources.NetworkCounter, "_is_physical", lambda self, name: True),
        ):
            monitor = self._disk_monitor([(0, 0), (1024**2, 0), (1024**2, 3 * 1024**2)], network=True)
            monitor.take()
            monitor.take()
            line = monitor.finish()
        point = resources.read_file(self.path)["samples"][-1]
        self.assertEqual(len(point), 9)
        self.assertGreater(point[5], 0)  # received
        self.assertGreater(point[8], 0)  # written
        self.assertRegex(line, r"; disk: 1 MB read, 3 MB written; network, whole machine: 9 KB received, 0 KB sent\.$")

    def test_the_whole_run_is_counted_once_the_command_has_ended(self):
        from runner import resources

        monitor = self._disk_monitor([(0, 0), (1000, 40_000)])
        monitor.take()
        # (Totals are summed from rates over each reading's seconds: whole bytes only once rounded.)
        self.assertEqual((round(monitor.disk_read), round(monitor.disk_written)), (1000, 40_000))
        # The wrapper's own count: 10 and 100 at the last reading; then the command ended, and the system
        # added all the command read and wrote (1,050 and 70,000) to it. What the command had done before
        # watching began (50 and 2,000) is not the run's.
        sampler = monitor.sampler
        sampler._collects, sampler._watcher_disk, sampler._disk_start = True, (10, 100), (50, 2000)
        with patch.object(resources, "storage_counters", lambda process: (10 + 1050, 100 + 70_000)):
            self.assertEqual(sampler.disk_of_the_run(), (1000, 68_000))
            monitor.finish()
        # The last seconds' writing, which no reading saw, is in the total.
        self.assertEqual((round(monitor.disk_read), round(monitor.disk_written)), (1000, 68_000))

    def test_a_system_that_does_not_count_disk_activity_shows_none(self):
        from runner import resources

        monitor = self._monitor()  # as on macOS or Windows
        monitor.take()
        line = monitor.finish()
        readings = resources.read_file(self.path)
        self.assertIsNone(readings["disk"])
        self.assertEqual(len(readings["samples"][0]), 5)
        self.assertNotIn("read", readings["now"])
        self.assertNotIn("disk", line)

    def test_a_task_whose_disk_activity_is_not_asked_for_shows_none_and_keeps_the_room_left(self):
        from runner import resources

        mb = 1024**2
        # The system counts it, and the task reads and writes: none of it is read.
        monitor = self._disk_monitor(
            [(0, 0), (6 * mb, 10 * mb)], disk_asked=False, places={"the exports": self._td.name}
        )
        self.assertFalse(monitor.disk)
        monitor.take()
        line = monitor.finish()
        readings = resources.read_file(self.path)
        self.assertIsNone(readings["disk"])
        self.assertEqual(len(readings["samples"][0]), 5)
        self.assertNotIn("read", readings["now"])
        self.assertNotIn("read", readings["peak"])
        # The room left on the disk is still read, and told.
        self.assertEqual(len(readings["space"]), 1)
        self.assertRegex(line, r"; disk: [\d.]+ (MB|GB|TB) free[^;]*\.")
        self.assertNotIn(" read", line)
        self.assertNotIn("written", line)

    # ── the disk: the room left ──────────────────────────────────────────────────────────────────────────

    def _space(self, places, devices, usage):
        """A DiskSpace over ``places`` where ``devices`` says which disk a folder is on and ``usage`` holds
        each disk's ``[total, free]`` (changed by the test between two reads)."""
        from types import SimpleNamespace

        from runner import resources

        def disk_usage(folder):
            total, free = usage[devices[str(folder)]]
            return SimpleNamespace(total=total, used=total - free, free=free)

        for patcher in (
            patch.object(resources, "existing_folder", lambda path: path if path in devices else None),
            patch.object(resources, "device_of", lambda folder: devices[folder]),
            patch.object(resources.shutil, "disk_usage", disk_usage),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        return resources.DiskSpace(places)

    def test_the_places_on_one_disk_are_one_disk(self):
        gb = 1024**3
        places = {"the media": "/media", "the database": "/db.sqlite3", "the exports": "/exports", "gone": "/nowhere"}
        usage = {1: [2000 * gb, 512 * gb], 2: [60 * gb, 30 * gb]}
        space = self._space(places, {"/media": 1, "/db.sqlite3": 2, "/exports": 2}, usage)
        self.assertEqual([volume.names for volume in space.volumes], [["the media"], ["the database", "the exports"]])
        self.assertEqual(space.told(), ["512.0 GB free for the media", "30.0 GB free for the database and the exports"])
        usage[1][1] -= 12 * gb  # a crawl's downloads
        usage[2][1] += 2 * gb  # an old export deleted meanwhile
        space.read()
        self.assertEqual(
            space.told(),
            [
                "500.0 GB free for the media (12.0 GB less than before the run)",
                "32.0 GB free for the database and the exports (2.0 GB more than before the run)",
            ],
        )
        self.assertEqual(space.volumes[0].as_dict()["before"], 512 * gb)
        self.assertEqual(space.nearly_full(), [])

    def test_a_single_disk_is_not_named(self):
        gb = 1024**3
        usage = {1: [250 * gb, 40 * gb]}
        space = self._space({"the media": "/media", "the exports": "/exports"}, {"/media": 1, "/exports": 1}, usage)
        self.assertEqual(space.told(), ["40.0 GB free"])
        usage[1][1] = int(4.2 * gb)
        space.read()
        self.assertEqual(space.nearly_full(), ["The disk is nearly full: 4.2 GB free."])
        self.assertEqual(space.volumes[0].lowest, int(4.2 * gb))

    def test_when_a_disk_is_nearly_full(self):
        from runner.resources import Volume

        gb = 1024**3
        # Less than 10 GB on a large disk; on a small one, less than a tenth of it.
        for total, free, low in ((3600, 11, False), (3600, 9, True), (20, 2.5, False), (20, 1.9, True)):
            self.assertEqual(Volume("/", total * gb, int(free * gb)).low, low, (total, free))

    def test_a_folder_not_made_yet_is_read_where_it_will_be(self):
        from runner.resources import DiskSpace, existing_folder

        folder = Path(self._td.name)
        self.assertEqual(existing_folder(str(folder / "exports" / "study")), str(folder))
        self.assertIsNone(existing_folder("exports"))  # not absolute: nowhere in particular
        # The real thing: two folders of one temporary directory are one disk.
        space = DiskSpace({"the exports": str(folder / "exports"), "the temporary files": str(folder), "x": "relative"})
        self.assertEqual([volume.names for volume in space.volumes], [["the exports", "the temporary files"]])
        self.assertGreater(space.volumes[0].total, 0)
        space.read()

    def test_the_closing_line_tells_the_room_left_and_warns_when_a_disk_is_nearly_full(self):
        from runner.tasks import _classify_line

        gb = 1024**3
        usage = {1: [250 * gb, 40 * gb]}
        self._space({"the media": "/media"}, {"/media": 1}, usage)  # patches what Monitor's own DiskSpace reads
        monitor = self._disk_monitor([(0, 0), (0, 3 * gb)], places={"the media": "/media"})
        usage[1][1] -= 3 * gb
        monitor.take()
        line = monitor.finish()
        self.assertTrue(
            line.endswith("; disk: 0 KB read, 3.0 GB written, 37.0 GB free (3.0 GB less than before the run).")
        )
        self.assertEqual(_classify_line(line, line), "")
        self.assertEqual(json.loads(self.path.read_text())["space"][0]["names"], ["the media"])
        usage[1][1] = 4 * gb
        monitor.space.read()
        short = monitor.report()
        self.assertIn(" The disk is nearly full: 4.0 GB free.", short)
        self.assertEqual(_classify_line(short, short), "line-warning")

    def test_a_file_that_is_not_readings_is_no_readings(self):
        from runner.resources import read_file

        self.assertIsNone(read_file(self.path))
        for text in ("", "not json", "[]", '{"version": 0, "samples": []}', '{"version": 1}'):
            self.path.write_text(text)
            self.assertIsNone(read_file(self.path), text)


@skipIf(sys.platform == "win32", "the wrapper is exercised through POSIX process handling here")
class WrapperResourcesTests(_TmpMixin, TestCase):
    """The wrapper watches the command it runs, and closes the log with what the run took."""

    CHILD = "import time; print('working', flush=True); t = time.time()\nwhile time.time() - t < 1.2: sum(range(1000))"

    #: The disk's part of the closing line: the task's own activity where the system counts it.
    DISK = r"(; disk: \d+ (KB|MB) read, \d+ (KB|MB) written)?"

    def _run(
        self, watched: bool, network: bool = False, places: dict | None = None, disk: bool = True
    ) -> tuple[list[str], dict]:
        import os
        import subprocess

        from runner import resources
        from runner.tasks import _WRAPPER_SCRIPT

        meta = self.tmp_dir / "runner_task.meta.json"
        meta.write_text(json.dumps({"start_time": "2026-01-01T00:00:00+00:00"}))
        ours = resources.LAUNCH_ENV
        env = {key: value for key, value in os.environ.items() if key not in ours}
        if watched:
            env[resources.MODULE_ENV] = resources.__file__
            env[resources.FILE_ENV] = str(self.tmp_dir / "runner_task.resources.json")
            env[resources.NETWORK_ENV] = "1" if network else "0"
            env[resources.DISK_ENV] = "1" if disk else "0"
            if places:
                env[resources.PLACES_ENV] = json.dumps(places)
        done = subprocess.run(
            [sys.executable, "-c", _WRAPPER_SCRIPT, str(meta), sys.executable, "-c", self.CHILD],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return (done.stdout + done.stderr).strip().splitlines(), json.loads(meta.read_text())

    @skipIf(__import__("runner.resources", fromlist=["psutil"]).psutil is None, "psutil is not installed")
    def test_the_log_ends_with_what_the_run_took(self):
        from runner.resources import read_file

        lines, meta = self._run(watched=True)
        self.assertEqual(lines[0], "working")
        self.assertRegex(
            lines[-1],
            r"^Resources used: \d+ s; processor time \d+ s \(\d\.\d\d? of \d+ cores on average, \d\.\d\d? at most\); "
            r"memory \d+ MB at most, of the machine's [\d.]+ (MB|GB)" + self.DISK + r"\.$",
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(meta["exit_code"], 0)
        readings = read_file(self.tmp_dir / "runner_task.resources.json")
        self.assertTrue(readings["ended"])
        self.assertGreaterEqual(len(readings["samples"]), 1)
        self.assertGreater(readings["cpu_seconds"], 0.5)  # a second of one core, by the system's count

    @skipIf(__import__("runner.resources", fromlist=["psutil"]).psutil is None, "psutil is not installed")
    def test_the_log_of_a_task_that_talks_to_telegram_ends_with_the_network_too(self):
        from runner.resources import read_file

        lines, _meta = self._run(watched=True, network=True)
        self.assertRegex(
            lines[-1],
            r"^Resources used: .+; memory \d+ MB at most, of the machine's [\d.]+ (MB|GB)" + self.DISK + "; "
            r"network, whole machine: \d+ (KB|MB) received, \d+ (KB|MB) sent\.$",
        )
        readings = read_file(self.tmp_dir / "runner_task.resources.json")
        self.assertEqual(set(readings["network"]), {"received", "sent"})
        self.assertEqual(len(readings["samples"][0]), 9 if readings["disk"] else 7)

    @skipIf(__import__("runner.resources", fromlist=["psutil"]).psutil is None, "psutil is not installed")
    def test_the_log_ends_with_the_room_left_on_the_disk_the_launch_names(self):
        from runner.resources import read_file

        lines, _meta = self._run(watched=True, places={"the temporary files": str(self.tmp_dir), "the exports": "x"})
        # One disk: not named. A place that is nowhere in particular is left out.
        self.assertRegex(lines[-1], r"; disk: (\d+ (KB|MB) read, \d+ (KB|MB) written, )?[\d.]+ (MB|GB|TB) free[^;]*\.$")
        (volume,) = read_file(self.tmp_dir / "runner_task.resources.json")["space"]
        self.assertEqual(volume["names"], ["the temporary files"])
        self.assertGreater(volume["total"], volume["free"])

    @skipIf(__import__("runner.resources", fromlist=["psutil"]).psutil is None, "psutil is not installed")
    def test_a_task_that_does_not_work_the_disk_ends_without_its_disk_activity(self):
        from runner.resources import read_file

        lines, _meta = self._run(watched=True, disk=False, places={"the temporary files": str(self.tmp_dir)})
        # No reading nor writing of its own; the room left on the disk is still told.
        self.assertRegex(lines[-1], r"of the machine's [\d.]+ (MB|GB); disk: [\d.]+ (MB|GB|TB) free[^;]*\.$")
        readings = read_file(self.tmp_dir / "runner_task.resources.json")
        self.assertIsNone(readings["disk"])
        self.assertEqual(len(readings["samples"][0]), 5)

    def test_a_wrapper_told_nothing_watches_nothing(self):
        lines, meta = self._run(watched=False)
        self.assertEqual(lines, ["working"])
        self.assertEqual(meta["exit_code"], 0)
        self.assertFalse((self.tmp_dir / "runner_task.resources.json").exists())


@override_settings(RESOURCE_MONITOR=True)
class TaskResourcesViewTests(_TmpMixin, TestCase):
    DOC = {"version": 1, "cores": 8, "memory_total": 1, "ended": False, "samples": [[0.5, 1.0, 2, 3.0, 4]]}

    def test_switched_off_there_are_no_readings_and_no_graphs(self):
        import os

        from runner.tasks import get_resources

        _write_meta(self.tmp_dir, "crawl_channels", pid=os.getpid())
        (self.tmp_dir / "runner_crawl_channels.resources.json").write_text(json.dumps(self.DOC))
        with override_settings(RESOURCE_MONITOR=False):
            # A file left by a run made while it was on is not served.
            self.assertIsNone(get_resources("crawl_channels"))
            body = self.client.get(reverse("operations-resources", args=["crawl_channels"])).json()
            self.assertEqual((body["status"], body["resources"]), ("running", None))
            page = self.client.get(reverse("operations")).content.decode()
        for part in ('id="resources-', "runner/js/resources.js", "runner/css/resources.css"):
            self.assertNotIn(part, page)
        self.assertIn('id="log-crawl_channels"', page)
        self.assertEqual(get_resources("crawl_channels"), self.DOC)

    def test_the_setting_is_read_from_the_environment_and_is_on_unless_said_otherwise(self):
        import os
        import subprocess

        code = "import django; django.setup(); from django.conf import settings; print(settings.RESOURCE_MONITOR)"
        answers = {}
        for value in (None, "False", "0", "True"):
            env = {**os.environ, "DJANGO_SETTINGS_MODULE": "webapp_engine.settings"}
            env.pop("RESOURCE_MONITOR", None)
            if value is not None:
                env["RESOURCE_MONITOR"] = value
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
            answers[value] = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else done.stderr[-300:]
        # The first answer is the installation's own: on, unless its .env says otherwise.
        self.assertIn(answers.pop(None), ("True", "False"))
        self.assertEqual(answers, {"False": "False", "0": "False", "True": "True"})

    def test_unknown_task_is_404(self):
        self.assertEqual(self.client.get(reverse("operations-resources", args=["no_such_task"])).status_code, 404)

    def test_no_run_no_readings(self):
        body = self.client.get(reverse("operations-resources", args=["structural_analysis"])).json()
        self.assertEqual(body, {"status": "idle", "start_time": None, "resources": None})

    def test_the_readings_of_the_run(self):
        import os

        # Every task the web interface launches, the ones outside the panel included.
        for task in ("crawl_channels", "calibrate"):
            _write_meta(self.tmp_dir, task, pid=os.getpid())
            (self.tmp_dir / f"runner_{task}.resources.json").write_text(json.dumps(self.DOC))
            body = self.client.get(reverse("operations-resources", args=[task])).json()
            self.assertEqual((body["status"], body["start_time"]), ("running", "2026-01-01T00:00:00+00:00"))
            self.assertEqual(body["resources"], self.DOC)

    def test_a_reset_forgets_them(self):
        from runner.tasks import get_resources, reset

        _write_meta(self.tmp_dir, "search_channels", exit_code=0, end_time="2026-01-01T00:01:00+00:00")
        (self.tmp_dir / "runner_search_channels.resources.json").write_text(json.dumps(self.DOC))
        self.assertEqual(get_resources("search_channels"), self.DOC)
        self.assertTrue(reset("search_channels"))
        self.assertIsNone(get_resources("search_channels"))

    def test_the_pages_carry_the_graphs_container(self):
        page = self.client.get(reverse("operations")).content.decode()
        for task in ("search_channels", "crawl_channels", "structural_analysis", "compare_analysis"):
            self.assertIn(f'id="resources-{task}" data-url="{reverse("operations-resources", args=[task])}"', page)
        self.assertIn("runner/js/resources.js", page)
        self.assertIn("runner/css/resources.css", page)
