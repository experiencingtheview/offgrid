"""Tests for first-run system profile and learning preferences."""

import json
import math
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid import system_profile
from offgrid.system_profile import (
    GOAL_CHOICES,
    LIMIT_KEYS,
    PREFERENCE_KEYS,
    SystemProfileError,
    SystemProfileStore,
    detect_system,
    onboarding_questions,
)


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


MEASURED = {
    "os": "Linux",
    "arch": "x86_64",
    "cpu_count": 8,
    "cpu_model": "Example CPU",
    "ram_gb": 16.0,
    "disk_free_gb": 100.0,
    "gpus": ["nvidia:Example GPU 8GB"],
    "vram_gb": 8.0,
}

OBSERVED = {
    "os": "Linux",
    "machine": "x86_64",
    "cpu_count": 8,
    "cpu_model": "Example CPU",
    "ram_gb": 16.0,
    "disk_free_gb": 99.0,
    "accelerators": ["nvidia:Example GPU 8GB"],
    "vram_gb": 8.0,
    "android": False,
    "python": "3.12",
}


class FakeUsage:
    def __init__(self, total=500 * 1024 ** 3, free=100 * 1024 ** 3):
        self.total = total
        self.free = free


class DetectionTests(unittest.TestCase):
    def test_detect_system_uses_hardware_helpers_and_reports_all_fields(self):
        with mock.patch.object(system_profile.hardware, "observe", return_value=OBSERVED):
            with mock.patch.object(system_profile.shutil, "disk_usage", return_value=FakeUsage()):
                data = detect_system(Path("."))
        self.assertEqual(data["os"], "Linux")
        self.assertEqual(data["arch"], "x86_64")
        self.assertEqual(data["cpu_count"], 8)
        self.assertEqual(data["ram_gb"], 16.0)
        self.assertEqual(data["disk_free_gb"], 100.0)
        self.assertEqual(data["disk_total_gb"], 500.0)
        self.assertEqual(data["gpus"], ["nvidia:Example GPU 8GB"])
        self.assertEqual(data["vram_gb"], 8.0)
        self.assertIn("python", data)
        self.assertIn("workspace", data)
        json.dumps(data)

    def test_detect_system_handles_hardware_failure(self):
        with mock.patch.object(system_profile.hardware, "observe", side_effect=RuntimeError("no")):
            with mock.patch.object(system_profile.os, "cpu_count", return_value=4):
                data = detect_system(Path("."))
        self.assertEqual(data["cpu_count"], 4)
        self.assertEqual(data["ram_gb"], 0.0)
        self.assertEqual(data["gpus"], [])
        self.assertEqual(data["vram_gb"], 0.0)
        json.dumps(data)

    def test_detect_system_tolerates_bad_hardware_values(self):
        bad = dict(OBSERVED, ram_gb=float("nan"), vram_gb=-3, cpu_count="bad", accelerators=None)
        with mock.patch.object(system_profile.hardware, "observe", return_value=bad):
            with mock.patch.object(system_profile.shutil, "disk_usage", side_effect=OSError("no")):
                data = detect_system(Path("."))
        self.assertEqual(data["ram_gb"], 0.0)
        self.assertEqual(data["vram_gb"], 0.0)
        self.assertGreaterEqual(data["cpu_count"], 1)
        self.assertEqual(data["gpus"], [])


class QuestionTests(unittest.TestCase):
    def test_questions_include_limits_and_unlimited_topics(self):
        questions = onboarding_questions(MEASURED)
        ids = [item["id"] for item in questions]
        for key in LIMIT_KEYS + PREFERENCE_KEYS:
            self.assertIn(key, ids)
        for item in questions:
            self.assertIn("label", item)
            self.assertIn("help", item)
            self.assertIn("kind", item)
            self.assertIn("default", item)
        by_id = {item["id"]: item for item in questions}
        self.assertEqual(by_id["disk_limit_gb"]["max"], 100.0)
        self.assertEqual(by_id["ram_limit_gb"]["max"], 16.0)
        self.assertEqual(by_id["cpu_threads"]["max"], 8)
        self.assertEqual(by_id["vram_limit_gb"]["max"], 8.0)
        self.assertEqual(by_id["session_minutes"]["min"], 5)
        self.assertEqual(set(by_id["goals"]["choices"]), set(GOAL_CHOICES))
        self.assertEqual(by_id["order"]["choices"], ["recommended", "user"])
        self.assertEqual(by_id["topics"]["kind"], "text")
        self.assertEqual(by_id["custom_topics"]["kind"], "text")
        self.assertTrue(by_id["on_demand_model"]["default"])
        self.assertEqual(by_id["on_demand_model"]["kind"], "bool")

    def test_questions_defaults_fit_a_small_machine(self):
        small = {"cpu_count": 2, "ram_gb": 2.0, "disk_free_gb": 4.0, "vram_gb": 0.0, "gpus": []}
        by_id = {item["id"]: item for item in onboarding_questions(small)}
        self.assertLessEqual(by_id["ram_limit_gb"]["default"], 2.0)
        self.assertLessEqual(by_id["disk_limit_gb"]["default"], 4.0)
        self.assertEqual(by_id["vram_limit_gb"]["default"], 0.0)
        self.assertFalse(by_id["allow_gpu"]["default"])
        self.assertLessEqual(by_id["model_gb_max"]["default"], 4.0)
        self.assertEqual(by_id["cpu_threads"]["default"], 1)

    def test_questions_handle_unknown_hardware(self):
        questions = onboarding_questions({})
        by_id = {item["id"]: item for item in questions}
        self.assertIsNone(by_id["disk_limit_gb"]["max"])
        self.assertIsNone(by_id["ram_limit_gb"]["max"])
        self.assertGreater(by_id["disk_limit_gb"]["default"], 0)
        self.assertGreater(by_id["ram_limit_gb"]["default"], 0)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = FakeClock()
        self.store = SystemProfileStore(self.root, clock=self.clock)

    def patch_detect(self, measured=None):
        patcher = mock.patch.object(
            system_profile, "detect_system", return_value=dict(measured or MEASURED)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_run_defaults_are_incomplete_and_fit_limits(self):
        self.patch_detect()
        self.assertTrue(self.store.is_first_run())
        self.assertFalse(self.store.exists())
        profile = self.store.load()
        self.assertFalse(profile["completed"])
        self.assertEqual(profile["version"], 1)
        self.assertEqual(profile["measured"]["ram_gb"], 16.0)
        for key in LIMIT_KEYS:
            self.assertIn(key, profile["limits"])
        for key in PREFERENCE_KEYS:
            self.assertIn(key, profile["preferences"])
        self.assertTrue(profile["limits"]["on_demand_model"])
        self.assertFalse(self.store.exists())

    def test_complete_onboarding_persists_private_profile(self):
        self.patch_detect()
        profile = self.store.complete_onboarding(
            {
                "ram_limit_gb": 8,
                "disk_limit_gb": 40,
                "cpu_threads": 4,
                "vram_limit_gb": 4,
                "allow_gpu": True,
                "model_gb_max": 3,
                "on_demand_model": True,
                "goals": ["coding", "survival"],
                "topics": "First aid, Water safety\nGardening, water safety",
                "order": "user",
                "experience": "beginner",
                "session_minutes": 25,
                "style": "hands_on",
                "custom_topics": "Radio repair, My custom topic",
                "local_context": "  rural cabin  ",
            }
        )
        self.assertTrue(profile["completed"])
        self.assertEqual(profile["limits"]["ram_limit_gb"], 8.0)
        self.assertEqual(profile["limits"]["cpu_threads"], 4)
        self.assertEqual(profile["preferences"]["goals"], ["coding", "survival"])
        self.assertEqual(profile["preferences"]["topics"], ["First aid", "Water safety", "Gardening"])
        self.assertEqual(
            profile["preferences"]["custom_topics"], ["Radio repair", "My custom topic"]
        )
        self.assertEqual(profile["preferences"]["order"], "user")
        self.assertEqual(profile["preferences"]["local_context"], "rural cabin")
        self.assertTrue(self.store.exists())
        self.assertFalse(self.store.is_first_run())
        loaded = self.store.load()
        self.assertEqual(loaded["preferences"]["style"], "hands_on")
        self.assertEqual(loaded["onboarding"]["answers"]["cpu_threads"], 4)
        if os.name == "posix":
            state_dir = self.root / ".offgrid" / "command-center"
            self.assertEqual(stat.S_IMODE((state_dir / "profile.json").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(state_dir.stat().st_mode), 0o700)
        json.dumps(loaded)

    def test_answers_accept_nested_and_order_mode_alias_and_lists(self):
        self.patch_detect()
        profile = self.store.complete_onboarding(
            {
                "limits": {"ram_limit_gb": 4, "disk_limit_gb": 20, "model_gb_max": 1},
                "preferences": {
                    "goals": "Coding, Agriculture",
                    "topics": ["Any topic", "Any Topic", "Second"],
                    "order_mode": "recommended",
                    "custom_topics": ["Something new"],
                },
            }
        )
        self.assertEqual(profile["limits"]["ram_limit_gb"], 4.0)
        self.assertEqual(profile["preferences"]["topics"], ["Any topic", "Second"])
        self.assertEqual(profile["preferences"]["order"], "recommended")
        self.assertEqual(profile["preferences"]["custom_topics"], ["Something new"])

    def test_limits_cannot_exceed_measured_hardware(self):
        self.patch_detect()
        cases = [
            {"ram_limit_gb": 17},
            {"disk_limit_gb": 101},
            {"vram_limit_gb": 9},
            {"cpu_threads": 9},
            {"cpu_threads": 1.5},
            {"model_gb_max": 50, "disk_limit_gb": 40},
            {"goals": ["not-a-goal"]},
            {"order": "random"},
            {"experience": "expert"},
            {"style": "video"},
            {"session_minutes": 4},
            {"session_minutes": 181},
            {"unknown": 1},
        ]
        for answers in cases:
            with self.subTest(answers=answers):
                with self.assertRaises(SystemProfileError):
                    self.store.complete_onboarding(answers)
        self.assertFalse(self.store.exists())

    def test_invalid_numbers_and_types_are_rejected(self):
        self.patch_detect()
        for answers in (
            {"ram_limit_gb": 0},
            {"ram_limit_gb": -1},
            {"ram_limit_gb": float("nan")},
            {"ram_limit_gb": "big"},
            {"disk_limit_gb": 0},
            {"cpu_threads": 0},
            {"cpu_threads": True},
            {"model_gb_max": -2},
            {"vram_limit_gb": -1},
            {"allow_gpu": "maybe"},
            {"on_demand_model": "sometimes"},
            {"goals": {"coding": True}},
        ):
            with self.subTest(answers=answers):
                with self.assertRaises(SystemProfileError):
                    self.store.complete_onboarding(answers)

    def test_allow_gpu_requires_detected_graphics(self):
        self.patch_detect({"cpu_count": 4, "ram_gb": 8.0, "disk_free_gb": 30.0, "vram_gb": 0.0, "gpus": []})
        with self.assertRaises(SystemProfileError):
            self.store.complete_onboarding({"allow_gpu": True})
        profile = self.store.complete_onboarding({"allow_gpu": False, "vram_limit_gb": 0})
        self.assertFalse(profile["limits"]["allow_gpu"])

    def test_update_changes_profile_and_preserves_created_time(self):
        self.patch_detect()
        first = self.store.complete_onboarding({"ram_limit_gb": 8, "topics": ["water"]})
        created = first["created_at"]
        self.clock.advance(100)
        updated = self.store.update({"ram_limit_gb": 6, "topics": ["water", "shelter"], "session_minutes": 35})
        self.assertEqual(updated["created_at"], created)
        self.assertEqual(updated["updated_at"], created + 100)
        self.assertEqual(updated["limits"]["ram_limit_gb"], 6.0)
        self.assertEqual(updated["preferences"]["topics"], ["water", "shelter"])
        self.assertEqual(updated["preferences"]["session_minutes"], 35)
        self.assertEqual(updated["preferences"]["order"], "recommended")

    def test_update_requires_completed_profile_and_cannot_exceed_physical(self):
        self.patch_detect()
        with self.assertRaises(SystemProfileError):
            self.store.update({"ram_limit_gb": 2})
        self.store.complete_onboarding({"ram_limit_gb": 8})
        with self.assertRaises(SystemProfileError):
            self.store.update({"ram_limit_gb": 32})
        with self.assertRaises(SystemProfileError):
            self.store.update({"disk_limit_gb": 1000})
        self.assertEqual(self.store.limits()["ram_limit_gb"], 8.0)

    def test_model_cap_is_kept_inside_disk_limit(self):
        self.patch_detect()
        with self.assertRaises(SystemProfileError):
            self.store.complete_onboarding({"disk_limit_gb": 1, "model_gb_max": 5})
        self.store.complete_onboarding({"disk_limit_gb": 10, "model_gb_max": 3})
        profile = self.store.update({"disk_limit_gb": 1})
        self.assertLessEqual(profile["limits"]["model_gb_max"], 1.0)
        self.assertEqual(profile["limits"]["model_gb_max"], 1.0)

    def test_reset_removes_only_profile_file(self):
        self.patch_detect()
        self.store.complete_onboarding({"ram_limit_gb": 4})
        other = self.root / ".offgrid" / "command-center" / "keep.txt"
        other.write_text("keep", encoding="utf-8")
        self.assertTrue(self.store.reset())
        self.assertFalse(self.store.exists())
        self.assertTrue(other.is_file())
        self.assertFalse(self.store.reset())
        self.assertTrue(self.store.is_first_run())

    def test_helpers_return_copies(self):
        self.patch_detect()
        self.store.complete_onboarding({"ram_limit_gb": 4, "topics": ["water"]})
        limits = self.store.limits()
        limits["ram_limit_gb"] = 99
        prefs = self.store.preferences()
        prefs["topics"].append("changed")
        measured = self.store.measured()
        measured["ram_gb"] = 999
        loaded = self.store.load()
        self.assertEqual(loaded["limits"]["ram_limit_gb"], 4.0)
        self.assertEqual(loaded["preferences"]["topics"], ["water"])
        self.assertEqual(loaded["measured"]["ram_gb"], 16.0)

    def test_corrupt_profile_raises_clear_error_and_reset_recovers(self):
        self.patch_detect()
        self.store.complete_onboarding({"ram_limit_gb": 4})
        self.store.path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(SystemProfileError) as caught:
            self.store.load()
        self.assertIn("damaged", str(caught.exception))
        with self.assertRaises(SystemProfileError):
            self.store.is_first_run()
        self.assertTrue(self.store.reset())
        self.assertTrue(self.store.is_first_run())

    def test_symlink_paths_are_refused(self):
        if os.name != "posix":
            self.skipTest("symlink creation needs a POSIX host or extra privilege")
        self.patch_detect()
        target = self.root / "outside.json"
        target.write_text(json.dumps({"ok": True}), encoding="utf-8")
        state_dir = self.root / ".offgrid" / "command-center"
        state_dir.mkdir(parents=True)
        link = state_dir / "profile.json"
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("cannot create symlinks here")
        with self.assertRaises(SystemProfileError):
            self.store.load()
        with self.assertRaises(SystemProfileError):
            self.store.save(self.store._default_profile(MEASURED))
        with self.assertRaises(SystemProfileError):
            self.store.reset()
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})

    def test_state_directory_symlink_is_refused(self):
        if os.name != "posix":
            self.skipTest("symlink creation needs a POSIX host or extra privilege")
        self.patch_detect()
        outside = self.root / "outside-dir"
        outside.mkdir()
        state_parent = self.root / ".offgrid"
        state_parent.mkdir()
        try:
            (state_parent / "command-center").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("cannot create symlinks here")
        with self.assertRaises(SystemProfileError):
            self.store.load()
        with self.assertRaises(SystemProfileError):
            self.store.complete_onboarding({"ram_limit_gb": 2})
        self.assertEqual(list(outside.iterdir()), [])

    def test_check_fit_reports_all_limit_reasons(self):
        self.patch_detect()
        self.store.complete_onboarding(
            {
                "ram_limit_gb": 4,
                "disk_limit_gb": 10,
                "cpu_threads": 2,
                "vram_limit_gb": 2,
                "allow_gpu": True,
                "model_gb_max": 3,
            }
        )
        good = self.store.check_fit(3.0, 8.0, model_gb=2.5, required_vram_gb=1.5)
        self.assertEqual(good, {"ok": True, "reasons": []})
        bad = self.store.check_fit(5.0, 20.0, model_gb=4.0, required_vram_gb=4.0)
        self.assertFalse(bad["ok"])
        text = " ".join(bad["reasons"])
        self.assertIn("RAM", text)
        self.assertIn("disk", text)
        self.assertIn("graphics memory", text)
        self.assertIn("model_gb_max", text)
        disabled = self.store.update({"allow_gpu": False}).get("limits", {})
        self.assertFalse(disabled["allow_gpu"])
        gpu_off = self.store.check_fit(1.0, 1.0, required_vram_gb=1.0)
        self.assertFalse(gpu_off["ok"])
        self.assertIn("GPU use is disabled", " ".join(gpu_off["reasons"]))
        negative = self.store.check_fit(-1, 1)
        self.assertFalse(negative["ok"])
        nan = self.store.check_fit(float("nan"), 1)
        self.assertFalse(nan["ok"])

    def test_save_rejects_malformed_profile(self):
        self.patch_detect()
        with self.assertRaises(SystemProfileError):
            self.store.save("not a dict")
        profile = self.store._default_profile(MEASURED)
        profile["version"] = 99
        with self.assertRaises(SystemProfileError):
            self.store.save(profile)
        profile = self.store._default_profile(MEASURED)
        del profile["limits"]["ram_limit_gb"]
        with self.assertRaises(SystemProfileError):
            self.store.save(profile)

    def test_question_defaults_are_valid_answers(self):
        self.patch_detect()
        defaults = {item["id"]: item["default"] for item in onboarding_questions(MEASURED)}
        profile = self.store.complete_onboarding(defaults)
        self.assertTrue(profile["completed"])
        self.assertEqual(profile["preferences"]["topics"], [])
        self.assertEqual(profile["limits"]["cpu_threads"], 4)

    def test_malformed_stored_numbers_raise_clear_errors(self):
        self.patch_detect()
        self.store.complete_onboarding({"ram_limit_gb": 4})
        raw = json.loads(self.store.path.read_text(encoding="utf-8"))
        raw["created_at"] = 10 ** 400
        self.store.path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(SystemProfileError):
            self.store.load()
        raw["created_at"] = 1.0
        raw["version"] = "abc"
        self.store.path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(SystemProfileError):
            self.store.load()

    def test_profile_never_uses_non_json_values(self):
        self.patch_detect()
        profile = self.store.complete_onboarding({"ram_limit_gb": 4, "topics": ["water"]})
        encoded = json.dumps(profile)
        self.assertNotIn("Path", encoded)
        self.assertTrue(math.isfinite(profile["limits"]["ram_limit_gb"]))


if __name__ == "__main__":
    unittest.main()
