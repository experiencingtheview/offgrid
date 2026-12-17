"""Local camera motion capture: pure logic, bounded fake capture, ledger records."""

from __future__ import annotations

import glob
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from offgrid.camera import (
    CAMERA_NOTE,
    CameraError,
    MotionDetector,
    camera_available,
    check_camera,
    frame_difference,
    record_command,
    run_capture,
    snapshot_command,
    tool_status,
    watch_camera,
)
from offgrid.config import Config
from offgrid.evidence import EvidenceLedger, ledger_db_path
from offgrid.notices import NoticeBoard, notices_path

WIDTH = 16
HEIGHT = 16
SIZE = WIDTH * HEIGHT
HALF = SIZE // 2
ZERO_FRAME = bytes(SIZE)
FRAME_A = bytes([0] * HALF + [255] * HALF)
FRAME_B = bytes([255] * HALF + [0] * HALF)

FAKE_TOOL = "/fake/bin/ffmpeg"


def fake_which(name):
    return FAKE_TOOL if name == "ffmpeg" else None


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += float(seconds)


class FakeCamera:
    """Stand-in for ffmpeg: serves synthetic gray frames and writes fake clips."""

    def __init__(
        self,
        frames,
        *,
        clip_bytes=b"fake-mp4-clip-bytes",
        record_rc=0,
        record_stderr=b"",
        write_clip=True,
        fail_frames=None,
        raise_on_snapshot=None,
    ):
        self.frames = list(frames)
        self.clip_bytes = clip_bytes
        self.record_rc = record_rc
        self.record_stderr = record_stderr
        self.write_clip = write_clip
        self.fail_frames = set(fail_frames or ())
        self.raise_on_snapshot = dict(raise_on_snapshot or {})
        self.snapshot_calls = 0
        self.record_calls = 0
        self.record_args = []
        self.output_paths = []

    def __call__(self, argv, timeout):
        if argv[-1] == "-":
            index = self.snapshot_calls
            self.snapshot_calls += 1
            if index in self.raise_on_snapshot:
                raise OSError(self.raise_on_snapshot[index])
            if index in self.fail_frames:
                return subprocess.CompletedProcess(
                    argv, 1, stdout=b"", stderr=b"no such device"
                )
            frame = self.frames[min(index, len(self.frames) - 1)]
            return subprocess.CompletedProcess(argv, 0, stdout=frame, stderr=b"")
        self.record_calls += 1
        self.record_args.append(list(argv))
        output = Path(argv[-1])
        self.output_paths.append(output)
        if self.record_rc != 0:
            return subprocess.CompletedProcess(
                argv, self.record_rc, stdout=b"", stderr=self.record_stderr
            )
        if self.write_clip:
            output.write_bytes(self.clip_bytes)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")


def make_config(root: Path) -> Config:
    config = Config()
    config.workspace = str(root)
    return config


def camera_temp_dirs():
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "offgrid-camera-*")))


def watch_kwargs(clock, runner, **extra):
    values = {
        "width": WIDTH,
        "height": HEIGHT,
        "interval": 1.0,
        "seconds": 30.0,
        "max_events": 1,
        "threshold": 0.02,
        "pixel_delta": 18,
        "min_frames": 2,
        "cooldown": 10.0,
        "record_seconds": 2.0,
        "platform_name": "linux",
        "which": fake_which,
        "runner": runner,
        "clock": clock,
        "sleep": clock.sleep,
    }
    values.update(extra)
    return values


class MotionMathTests(unittest.TestCase):
    def test_frame_difference_counts_pixels_at_or_above_delta(self):
        previous = bytes([0, 0, 0, 0])
        current = bytes([0, 17, 18, 255])
        self.assertAlmostEqual(frame_difference(previous, current, 18), 0.5)
        self.assertEqual(frame_difference(previous, previous), 0.0)
        self.assertEqual(frame_difference(previous, bytes([255] * 4), 18), 1.0)
        self.assertEqual(
            frame_difference(previous, bytes([255, 254, 255, 0]), 255), 0.5
        )
        self.assertEqual(frame_difference(previous, current, 17), 0.75)
        self.assertAlmostEqual(
            frame_difference(bytearray(previous), memoryview(current), 18), 0.5
        )

    def test_frame_difference_rejects_bad_frames_and_delta(self):
        with self.assertRaises(CameraError):
            frame_difference(b"", b"")
        with self.assertRaises(CameraError):
            frame_difference(b"ab", b"abc")
        with self.assertRaises(CameraError):
            frame_difference("abcd", b"abcd")
        with self.assertRaises(CameraError):
            frame_difference(b"abcd", "abcd")
        for bad in (0, 256, -1, True, 1.5, "18", None, float("nan")):
            with self.assertRaises(CameraError):
                frame_difference(b"abcd", b"abcd", bad)


class MotionDetectorTests(unittest.TestCase):
    def test_constructor_validates_every_parameter(self):
        bad_values = [
            {"width": 15},
            {"width": 4097},
            {"width": True},
            {"height": 0},
            {"height": "480"},
            {"threshold": 0},
            {"threshold": -0.1},
            {"threshold": 1.5},
            {"threshold": float("nan")},
            {"threshold": True},
            {"pixel_delta": 0},
            {"pixel_delta": 256},
            {"pixel_delta": 1.5},
            {"min_frames": 0},
            {"min_frames": True},
            {"cooldown": -1},
            {"cooldown": float("inf")},
            {"cooldown": "10"},
        ]
        for extra in bad_values:
            kwargs = {"width": WIDTH, "height": HEIGHT}
            kwargs.update(extra)
            with self.subTest(extra=extra):
                with self.assertRaises(CameraError):
                    MotionDetector(**kwargs)
        detector = MotionDetector(
            WIDTH, HEIGHT, threshold=1, pixel_delta=1, min_frames=1, cooldown=0
        )
        self.assertEqual(detector.threshold, 1.0)
        self.assertEqual(detector.state()["frames"], 0)

    def test_update_rejects_short_long_or_non_byte_frames(self):
        detector = MotionDetector(WIDTH, HEIGHT)
        for bad in (b"", bytes(SIZE - 1), bytes(SIZE + 1), "x" * SIZE, None, 5):
            with self.subTest(length=getattr(bad, "__len__", lambda: None)()):
                with self.assertRaises(CameraError):
                    detector.update(bad)
        self.assertIsNone(detector.update(bytearray(SIZE)))
        self.assertEqual(detector.frames, 1)

    def test_needs_min_frames_consecutive_changes_before_trigger(self):
        clock = FakeClock(500.0)
        detector = MotionDetector(
            WIDTH, HEIGHT, threshold=0.02, min_frames=2, clock=clock
        )
        self.assertIsNone(detector.update(ZERO_FRAME))  # baseline
        self.assertIsNone(detector.update(FRAME_A))  # changed 0.5, run 1
        self.assertIsNone(detector.update(FRAME_A))  # identical, run resets
        self.assertIsNone(detector.update(FRAME_B))  # changed 1.0, run 1
        event = detector.update(ZERO_FRAME)  # changed 0.5, run 2 -> trigger
        self.assertIsNotNone(event)
        self.assertTrue(event["changed"])
        self.assertAlmostEqual(event["changed_fraction"], 0.5)
        self.assertEqual(event["threshold"], 0.02)
        self.assertEqual(event["frames"], 5)
        self.assertEqual(event["at"], 500.0)
        self.assertEqual(detector.triggers, 1)
        self.assertEqual(detector.state()["triggers"], 1)

    def test_identical_frames_never_trigger(self):
        detector = MotionDetector(WIDTH, HEIGHT, min_frames=1)
        for _ in range(5):
            self.assertIsNone(detector.update(ZERO_FRAME))
        self.assertEqual(detector.triggers, 0)

    def test_threshold_is_inclusive(self):
        quarter = bytes([255] * (SIZE // 4) + [0] * (SIZE - SIZE // 4))
        detector = MotionDetector(
            WIDTH, HEIGHT, threshold=0.25, min_frames=2, clock=FakeClock(42.0)
        )
        self.assertIsNone(detector.update(ZERO_FRAME))
        self.assertIsNone(detector.update(quarter))
        event = detector.update(ZERO_FRAME)
        self.assertIsNotNone(event)
        self.assertAlmostEqual(event["changed_fraction"], 0.25)
        self.assertEqual(event["threshold"], 0.25)
        self.assertEqual(event["at"], 42.0)

    def test_cooldown_suppresses_repeats_until_enough_time_passes(self):
        detector = MotionDetector(
            WIDTH, HEIGHT,
            threshold=0.5, min_frames=1, cooldown=10.0, clock=FakeClock(0.0),
        )
        self.assertIsNone(detector.update(ZERO_FRAME))
        first = detector.update(FRAME_A, now=10.0)
        self.assertIsNotNone(first)
        self.assertEqual(first["at"], 10.0)
        self.assertIsNone(detector.update(FRAME_B, now=12.0))
        self.assertIsNone(detector.update(FRAME_A, now=19.9))
        second = detector.update(FRAME_B, now=20.0)
        self.assertIsNotNone(second)
        self.assertEqual(second["at"], 20.0)
        self.assertEqual(detector.triggers, 2)

    def test_reset_forgets_previous_frame_and_counts(self):
        clock = FakeClock(1.0)
        detector = MotionDetector(
            WIDTH, HEIGHT, threshold=0.5, min_frames=1, cooldown=0, clock=clock
        )
        detector.update(ZERO_FRAME)
        self.assertIsNotNone(detector.update(FRAME_A))
        detector.reset()
        state = detector.state()
        self.assertEqual(state["frames"], 0)
        self.assertEqual(state["triggers"], 0)
        self.assertEqual(state["consecutive"], 0)
        self.assertIsNone(state["last_trigger"])
        self.assertIsNone(detector.update(FRAME_B))  # becomes the new baseline

    def test_bad_clock_values_raise_when_triggering(self):
        for bad in (float("nan"), True, "10"):
            detector = MotionDetector(WIDTH, HEIGHT, threshold=0.5, min_frames=1)
            detector.update(ZERO_FRAME)
            with self.subTest(bad=bad):
                with self.assertRaises(CameraError):
                    detector.update(FRAME_A, now=bad)
        broken = MotionDetector(
            WIDTH, HEIGHT, threshold=0.5, min_frames=1, clock=lambda: float("inf")
        )
        broken.update(ZERO_FRAME)
        with self.assertRaises(CameraError):
            broken.update(FRAME_A)


class CommandTests(unittest.TestCase):
    def test_snapshot_command_is_an_argv_list_per_platform(self):
        linux = snapshot_command("/usr/bin/ffmpeg", "0", 320, 240, "linux")
        self.assertIsInstance(linux, list)
        self.assertTrue(all(isinstance(part, str) for part in linux))
        self.assertEqual(linux[0], "/usr/bin/ffmpeg")
        self.assertIn("v4l2", linux)
        self.assertIn("/dev/video0", linux)
        self.assertIn("320x240", linux)
        self.assertEqual(
            linux[-7:],
            ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        )
        self.assertEqual(linux[linux.index("-i") + 1], "/dev/video0")

        mac = snapshot_command("/usr/bin/ffmpeg", "", 640, 480, "darwin")
        self.assertIn("avfoundation", mac)
        self.assertEqual(mac[mac.index("-i") + 1], "0:none")
        mac_two = snapshot_command("/usr/bin/ffmpeg", "2", 640, 480, "darwin")
        self.assertEqual(mac_two[mac_two.index("-i") + 1], "2:none")

        windows = snapshot_command("/usr/bin/ffmpeg", "", 640, 480, "win32")
        self.assertIn("dshow", windows)
        self.assertEqual(windows[windows.index("-i") + 1], "video=Integrated Camera")
        named = snapshot_command("/usr/bin/ffmpeg", "USB Camera", 640, 480, "win32")
        self.assertEqual(named[named.index("-i") + 1], "video=USB Camera")
        prefixed = snapshot_command("/usr/bin/ffmpeg", "video=Other", 640, 480, "win32")
        self.assertEqual(prefixed[prefixed.index("-i") + 1], "video=Other")

    def test_record_command_writes_one_short_silent_local_clip(self):
        output = "/tmp/offgrid-out.mp4"
        argv = record_command(
            "/usr/bin/ffmpeg", "/dev/video0", 320, 240, 5, output, "linux"
        )
        self.assertIsInstance(argv, list)
        self.assertTrue(all(isinstance(part, str) for part in argv))
        self.assertEqual(argv[0], "/usr/bin/ffmpeg")
        self.assertEqual(argv[-1], output)
        self.assertIn("v4l2", argv)
        self.assertIn("-an", argv)
        self.assertIn("-y", argv)
        self.assertLess(argv.index("-y"), argv.index("-i"))
        self.assertEqual(argv[argv.index("-t") + 1], "5")
        self.assertEqual(argv[argv.index("-loglevel") + 1], "error")
        half = record_command(
            "/usr/bin/ffmpeg", "/dev/video0", 320, 240, 2.5, output, "linux"
        )
        self.assertEqual(half[half.index("-t") + 1], "2.5")

    def test_command_builders_reject_unsafe_or_bad_values(self):
        for device in ("cam\nname", "cam\rname", "cam\x00name", "a" * 201, "-evil", 5):
            with self.subTest(device=device):
                with self.assertRaises(CameraError):
                    snapshot_command("/usr/bin/ffmpeg", device, 320, 240, "linux")
        for extra in (
            {"platform_name": "plan9"},
            {"tool": ""},
            {"tool": "bad\ntool"},
            {"width": 15},
            {"height": 4097},
            {"width": True},
        ):
            kwargs = {"tool": "/usr/bin/ffmpeg", "device": "", "width": 320, "height": 240,
                      "platform_name": "linux"}
            kwargs.update(extra)
            with self.subTest(extra=extra):
                with self.assertRaises(CameraError):
                    snapshot_command(**kwargs)
        base = {"tool": "/usr/bin/ffmpeg", "device": "", "width": 320, "height": 240,
                "platform_name": "linux", "seconds": 5, "output": "/tmp/out.mp4"}
        for extra in (
            {"seconds": 0},
            {"seconds": -1},
            {"seconds": 3601},
            {"seconds": float("nan")},
            {"seconds": True},
            {"seconds": "5"},
            {"output": ""},
            {"output": "bad\nname.mp4"},
            {"output": "bad\x00name.mp4"},
            {"output": "x" * 4097},
            {"output": None},
            {"device": "bad\ndevice"},
        ):
            kwargs = dict(base)
            kwargs.update(extra)
            with self.subTest(extra=extra):
                with self.assertRaises(CameraError):
                    record_command(**kwargs)

    def test_run_capture_normalises_runner_results_without_a_shell(self):
        seen = {}

        def tuple_runner(argv, timeout):
            seen["argv"] = argv
            seen["timeout"] = timeout
            return 0, b"frame-bytes", b""

        self.assertEqual(
            run_capture(["/bin/tool", "-x"], 2, runner=tuple_runner),
            (0, b"frame-bytes", b""),
        )
        self.assertIsInstance(seen["argv"], list)
        self.assertEqual(seen["timeout"], 2.0)

        def object_runner(argv, timeout):
            return subprocess.CompletedProcess(argv, 3, stdout=b"out", stderr=b"err")

        self.assertEqual(
            run_capture(["/bin/tool"], 2, runner=object_runner), (3, b"out", b"err")
        )
        self.assertEqual(
            run_capture(["/bin/tool"], 2, runner=lambda argv, timeout: (0, "text", "e")),
            (0, b"text", b"e"),
        )
        with self.assertRaises(CameraError):
            run_capture(["/bin/tool"], 2, runner=lambda argv, timeout: (None, b"", b""))
        with self.assertRaises(CameraError):
            run_capture(["/bin/tool"], 2, runner=lambda argv, timeout: ("0", b"", b""))
        for bad_argv in ([], ["/bin/tool", "bad\narg"], [""], [5]):
            with self.assertRaises(CameraError):
                run_capture(bad_argv, 2, runner=lambda argv, timeout: (0, b"", b""))
        with self.assertRaises(CameraError):
            run_capture(["/bin/tool"], 0, runner=lambda argv, timeout: (0, b"", b""))


class ToolStatusTests(unittest.TestCase):
    def test_tool_status_reports_tool_platform_and_honest_fix(self):
        ready = tool_status("linux", which=fake_which)
        self.assertTrue(ready["supported"])
        self.assertTrue(ready["available"])
        self.assertEqual(ready["tool"], FAKE_TOOL)
        self.assertEqual(ready["suggested_device"], "/dev/video0")
        self.assertEqual(ready["fix"], "")
        self.assertIn("nothing is recorded", ready["note"].lower())

        missing = tool_status("linux", which=lambda name: None)
        self.assertFalse(missing["available"])
        self.assertEqual(missing["tool"], "")
        self.assertIn("No ffmpeg", missing["note"])
        self.assertIn("Install ffmpeg", missing["fix"])

        self.assertEqual(tool_status("darwin", which=fake_which)["suggested_device"], "0:none")
        self.assertEqual(
            tool_status("win32", which=fake_which)["suggested_device"],
            "video=Integrated Camera",
        )
        unsupported = tool_status("plan9", which=fake_which)
        self.assertFalse(unsupported["supported"])
        self.assertEqual(unsupported["suggested_device"], "")
        self.assertIn("not supported", unsupported["note"])

    def test_check_camera_and_available_are_read_only(self):
        checked = check_camera(None, "linux", which=fake_which)
        self.assertTrue(checked["ready"])
        self.assertEqual(checked["privacy_note"], CAMERA_NOTE)
        steps = " ".join(checked["next_steps"])
        self.assertIn("Default local camera device: /dev/video0", steps)
        self.assertIn("offgrid home camera watch", steps)
        self.assertIn("no person, animal or object recognition", steps)

        missing = check_camera(None, "linux", which=lambda name: None)
        self.assertFalse(missing["ready"])
        self.assertIn("Install ffmpeg", " ".join(missing["next_steps"]))
        self.assertIn("Nothing was captured", " ".join(missing["next_steps"]))

        unsupported = check_camera(None, "plan9", which=fake_which)
        self.assertFalse(unsupported["ready"])
        self.assertIn("Linux, macOS or Windows", " ".join(unsupported["next_steps"]))

        self.assertTrue(camera_available("linux", which=fake_which))
        self.assertFalse(camera_available("linux", which=lambda name: None))
        self.assertFalse(camera_available("plan9", which=fake_which))


class WatchCameraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = make_config(self.root)
        self.t0 = time.time()

    def test_no_motion_creates_no_ledger_or_notice_and_respects_seconds(self):
        before = camera_temp_dirs()
        fake = FakeCamera([ZERO_FRAME] * 5)
        clock = FakeClock(self.t0)
        summary = watch_camera(
            self.config,
            **watch_kwargs(
                clock, fake, seconds=2.0, interval=1.0, max_events=5
            ),
        )
        self.assertEqual(summary["stopped_reason"], "time_limit")
        self.assertEqual(summary["frames"], 2)
        self.assertEqual(summary["events"], 0)
        self.assertEqual(summary["incidents"], [])
        self.assertEqual(summary["notices"], 0)
        self.assertEqual(summary["failures"], 0)
        self.assertEqual(summary["errors"], [])
        self.assertFalse(summary["ledger_created"])
        self.assertEqual(summary["note"], CAMERA_NOTE)
        self.assertEqual(fake.snapshot_calls, 2)
        self.assertEqual(fake.record_calls, 0)
        self.assertFalse(ledger_db_path(self.root / ".offgrid" / "evidence").exists())
        self.assertFalse(notices_path(self.root, self.config).exists())
        self.assertFalse((self.root / ".offgrid").exists())
        self.assertEqual(camera_temp_dirs(), before)

    def test_motion_records_incident_clip_metadata_and_local_notice(self):
        before = camera_temp_dirs()
        fake = FakeCamera([ZERO_FRAME, FRAME_A, FRAME_B], clip_bytes=b"fake-mp4-bytes")
        clock = FakeClock(self.t0)
        expected_at = self.t0 + 2.0
        summary = watch_camera(
            self.config,
            **watch_kwargs(clock, fake, record_seconds=2.0),
        )
        self.assertEqual(summary["stopped_reason"], "max_events")
        self.assertEqual(summary["frames"], 3)
        self.assertEqual(summary["events"], 1)
        self.assertEqual(summary["failures"], 0)
        self.assertEqual(summary["notices"], 1)
        self.assertTrue(summary["ledger_created"])
        self.assertEqual(summary["errors"], [])
        self.assertEqual(summary["device"], "/dev/video0")
        self.assertEqual(summary["platform"], "linux")
        self.assertEqual(summary["tool"], FAKE_TOOL)
        self.assertEqual(len(summary["incidents"]), 1)
        self.assertEqual(summary["incidents"][0]["id"], 1)
        self.assertAlmostEqual(summary["incidents"][0]["at"], expected_at)
        self.assertEqual(summary["incidents"][0]["changed_fraction"], 1.0)
        self.assertTrue(summary["incidents"][0]["clip"])
        self.assertEqual(fake.snapshot_calls, 3)
        self.assertEqual(fake.record_calls, 1)
        record_argv = fake.record_args[0]
        self.assertEqual(record_argv[0], FAKE_TOOL)
        self.assertIn("-an", record_argv)
        self.assertEqual(record_argv[-1], str(fake.output_paths[0]))
        self.assertFalse(fake.output_paths[0].exists())
        self.assertFalse(fake.output_paths[0].parent.exists())
        self.assertEqual(camera_temp_dirs(), before)

        ledger = EvidenceLedger(self.root / ".offgrid" / "evidence")
        try:
            incidents = ledger.list_incidents()
            self.assertEqual(len(incidents), 1)
            detail = incidents[0]
            self.assertEqual(detail["id"], 1)
            self.assertEqual(detail["source"], "camera")
            self.assertEqual(detail["kind"], "motion")
            self.assertEqual(detail["severity"], "warning")
            self.assertEqual(
                detail["text"], "Camera motion detected (frame change only; no recognition)."
            )
            self.assertFalse(detail["share_opt_in"])
            self.assertFalse(detail["pinned"])
            self.assertAlmostEqual(detail["created"], expected_at)
            self.assertEqual(len(detail["clips"]), 1)
            clip = detail["clips"][0]
            self.assertTrue(clip["kept"])
            self.assertEqual(Path(clip["path"]).read_bytes(), b"fake-mp4-bytes")
            metadata = detail["metadata"]
            self.assertEqual(metadata["device"], "/dev/video0")
            self.assertEqual(metadata["width"], WIDTH)
            self.assertEqual(metadata["height"], HEIGHT)
            self.assertEqual(metadata["threshold"], 0.02)
            self.assertEqual(metadata["pixel_delta"], 18)
            self.assertEqual(metadata["changed_fraction"], 1.0)
            self.assertEqual(metadata["recorded_seconds"], 2.0)
            self.assertEqual(metadata["recognition"], "none")
            self.assertTrue(metadata["automatic"])
            self.assertEqual(metadata["note"], CAMERA_NOTE)
        finally:
            ledger.close()

        notices = NoticeBoard(notices_path(self.root, self.config)).list()
        self.assertEqual(len(notices), 1)
        notice = notices[0]
        self.assertEqual(notice["kind"], "camera")
        self.assertEqual(notice["key"], "camera:motion:1")
        self.assertEqual(notice["title"], "Camera motion recorded")
        self.assertEqual(notice["source"], "camera")
        self.assertIn("#1", notice["detail"])
        self.assertIn("not recognition", notice["detail"])

    def test_injected_ledger_is_used_and_not_closed(self):
        before = camera_temp_dirs()
        ledger_dir = self.root / "custom-ledger"
        ledger = EvidenceLedger(ledger_dir)
        self.addCleanup(ledger.close)
        fake = FakeCamera([ZERO_FRAME, FRAME_A, FRAME_B])
        clock = FakeClock(self.t0)
        summary = watch_camera(
            self.config,
            **watch_kwargs(
                clock,
                fake,
                record_seconds=0,
                ledger=ledger,
                evidence_dir=self.root / "unused-ledger",
            ),
        )
        self.assertEqual(summary["stopped_reason"], "max_events")
        self.assertEqual(summary["events"], 1)
        self.assertEqual(summary["incidents"][0]["clip"], False)
        self.assertAlmostEqual(summary["incidents"][0]["at"], self.t0 + 2.0)
        self.assertFalse(summary["ledger_created"])
        self.assertEqual(summary["errors"], [])
        self.assertEqual(fake.record_calls, 0)
        self.assertFalse(ledger_db_path(self.root / "unused-ledger").exists())
        self.assertEqual(camera_temp_dirs(), before)
        incidents = ledger.list_incidents()
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["clips"], [])
        self.assertNotIn("Clip recording failed", incidents[0]["text"])
        self.assertEqual(ledger.status()["incidents"], 1)

    def test_record_failure_still_records_incident_without_claiming_a_clip(self):
        fake = FakeCamera(
            [ZERO_FRAME, FRAME_A, FRAME_B],
            record_rc=1,
            record_stderr=b"unknown encoder",
        )
        clock = FakeClock(self.t0 + 3.0)
        summary = watch_camera(
            self.config, **watch_kwargs(clock, fake, record_seconds=2.0)
        )
        self.assertEqual(summary["events"], 1)
        self.assertEqual(summary["failures"], 0)
        self.assertEqual(summary["incidents"][0]["clip"], False)
        self.assertEqual(summary["notices"], 1)
        errors = " ".join(summary["errors"])
        self.assertIn("motion clip was not recorded (ffmpeg exit 1): unknown encoder", errors)
        self.assertIn("the incident is still recorded without a clip", errors)
        self.assertFalse(fake.output_paths[0].exists())
        self.assertFalse(fake.output_paths[0].parent.exists())
        ledger = EvidenceLedger(self.root / ".offgrid" / "evidence")
        try:
            detail = ledger.list_incidents()[0]
            self.assertEqual(detail["clips"], [])
            self.assertIn("Clip recording failed; no clip was attached.", detail["text"])
            self.assertEqual(detail["metadata"]["recorded_seconds"], 0.0)
        finally:
            ledger.close()

    def test_missing_or_empty_clip_file_is_reported_honestly(self):
        fake = FakeCamera([ZERO_FRAME, FRAME_A, FRAME_B], write_clip=False)
        clock = FakeClock(self.t0 + 4.0)
        summary = watch_camera(
            self.config, **watch_kwargs(clock, fake, record_seconds=2.0)
        )
        self.assertEqual(summary["events"], 1)
        self.assertEqual(summary["incidents"][0]["clip"], False)
        self.assertIn(
            "ffmpeg produced no clip file", " ".join(summary["errors"])
        )
        ledger = EvidenceLedger(self.root / ".offgrid" / "evidence")
        try:
            self.assertEqual(ledger.list_incidents()[0]["clips"], [])
        finally:
            ledger.close()

    def test_capture_failures_stop_after_limit_with_plain_message(self):
        fake = FakeCamera([ZERO_FRAME], fail_frames={0, 1, 2})
        clock = FakeClock(self.t0 + 5.0)
        summary = watch_camera(
            self.config,
            **watch_kwargs(clock, fake, max_failures=2, seconds=30.0),
        )
        self.assertEqual(summary["stopped_reason"], "capture_failures")
        self.assertEqual(summary["failures"], 2)
        self.assertEqual(summary["frames"], 0)
        self.assertEqual(summary["events"], 0)
        self.assertEqual(fake.snapshot_calls, 2)
        self.assertIn("camera capture failed (ffmpeg exit 1): no such device", summary["errors"][0])
        self.assertIn("stopped after 2 consecutive capture failures", summary["errors"][-1])
        self.assertFalse(ledger_db_path(self.root / ".offgrid" / "evidence").exists())
        self.assertFalse(notices_path(self.root, self.config).exists())

    def test_capture_exception_counts_as_failure_and_stops(self):
        fake = FakeCamera([ZERO_FRAME], raise_on_snapshot={0: "camera device is busy"})
        clock = FakeClock(self.t0 + 6.0)
        summary = watch_camera(
            self.config, **watch_kwargs(clock, fake, max_failures=1)
        )
        self.assertEqual(summary["stopped_reason"], "capture_failures")
        self.assertEqual(summary["failures"], 1)
        self.assertIn("OSError: camera device is busy", summary["errors"][0])
        self.assertIn("stopped after 1 consecutive capture failures", summary["errors"][-1])

    def test_one_failure_then_good_frames_resets_consecutive_failures(self):
        fake = FakeCamera([ZERO_FRAME] * 3, fail_frames={0})
        clock = FakeClock(self.t0 + 7.0)
        summary = watch_camera(
            self.config,
            **watch_kwargs(clock, fake, max_failures=2, seconds=2.0, max_events=5),
        )
        self.assertEqual(summary["stopped_reason"], "time_limit")
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["frames"], 1)
        self.assertEqual(fake.snapshot_calls, 2)

    def test_stop_event_stops_before_any_capture(self):
        event = threading.Event()
        event.set()
        fake = FakeCamera([ZERO_FRAME])
        clock = FakeClock(self.t0 + 8.0)
        summary = watch_camera(
            self.config, **watch_kwargs(clock, fake, stop_event=event)
        )
        self.assertEqual(summary["stopped_reason"], "stop_requested")
        self.assertEqual(summary["frames"], 0)
        self.assertEqual(fake.snapshot_calls, 0)
        self.assertFalse((self.root / ".offgrid").exists())

    def test_stop_event_set_during_capture_stops_cleanly(self):
        event = threading.Event()
        base = FakeCamera([ZERO_FRAME] * 3)

        def runner(argv, timeout):
            result = base(argv, timeout)
            event.set()
            return result

        clock = FakeClock(self.t0 + 9.0)
        summary = watch_camera(
            self.config,
            **watch_kwargs(clock, runner, stop_event=event),
        )
        self.assertEqual(summary["stopped_reason"], "stop_requested")
        self.assertEqual(summary["frames"], 1)
        self.assertEqual(base.snapshot_calls, 1)
        self.assertFalse((self.root / ".offgrid").exists())

    def test_bad_parameters_raise_before_touching_files(self):
        clock = FakeClock(self.t0 + 10.0)
        fake = FakeCamera([ZERO_FRAME])
        bad_cases = [
            {"width": 15},
            {"height": 4097},
            {"width": True},
            {"interval": 0.1},
            {"interval": 3601},
            {"seconds": 0.5},
            {"seconds": 90000},
            {"max_events": 0},
            {"max_events": 1001},
            {"record_seconds": -0.1},
            {"record_seconds": 120.1},
            {"max_failures": 0},
            {"threshold": 0},
            {"threshold": 1.5},
            {"pixel_delta": 0},
            {"min_frames": 0},
            {"cooldown": -1},
            {"device": "cam\nname"},
            {"device": "x" * 201},
            {"platform_name": "plan9"},
        ]
        for extra in bad_cases:
            kwargs = watch_kwargs(clock, fake)
            kwargs.update(extra)
            with self.subTest(extra=extra):
                with self.assertRaises(CameraError):
                    watch_camera(self.config, **kwargs)
        self.assertEqual(list(self.root.rglob("*")), [])
        self.assertEqual(fake.snapshot_calls, 0)

    def test_missing_ffmpeg_raises_plain_error_and_writes_nothing(self):
        fake = FakeCamera([ZERO_FRAME])
        clock = FakeClock(self.t0 + 11.0)
        kwargs = watch_kwargs(clock, fake)
        kwargs["which"] = lambda name: None
        with self.assertRaises(CameraError) as caught:
            watch_camera(self.config, **kwargs)
        message = str(caught.exception)
        self.assertIn("ffmpeg was not found", message)
        self.assertIn("Install ffmpeg", message)
        self.assertIn("nothing was saved", message)
        self.assertEqual(fake.snapshot_calls, 0)
        self.assertEqual(list(self.root.rglob("*")), [])

    def test_which_failure_is_a_plain_camera_error(self):
        def broken_which(name):
            raise RuntimeError("PATH lookup broke")

        with self.assertRaises(CameraError) as caught:
            watch_camera(
                self.config,
                **watch_kwargs(FakeClock(self.t0 + 12.0), FakeCamera([ZERO_FRAME]), which=broken_which),
            )
        self.assertIn("could not check for ffmpeg", str(caught.exception))
        self.assertIn("RuntimeError", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
