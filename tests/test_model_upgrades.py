"""Tests for safe model upgrades (offered, self-tested, rollback, auto-revert)."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from offgrid import cli
from offgrid import model_upgrade as up
from offgrid.hardware import Capability


def cap(ram=5.62, disk=24.0, android=True, machine="aarch64"):
    return Capability(
        os_name="linux",
        machine=machine,
        cpu_count=8,
        ram_gb=ram,
        disk_free_gb=disk,
        android=android,
        tier="minimal" if android else "capable",
    )


PASS_MEASUREMENTS = {
    "loaded": True,
    "load_seconds": 13.7,
    "tokens_per_sec": 4.0,
    "ram_peak_gb": 2.39,
    "ram_total_gb": 5.62,
    "temperature_c": 33.2,
    "tasks_passed": 2,
    "tasks_total": 2,
}


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _activate_old(self, key="0.5b"):
        state = up.load_state(self.root)
        state["active"] = key
        up.save_state(self.root, state)

    def test_offer_on_phone_is_the_tested_2b_and_never_forced(self):
        offered = up.offer(self.root, cap())
        self.assertTrue(offered["available"])
        self.assertFalse(offered["forced"])
        self.assertEqual(offered["model_key"], "2b")
        self.assertIsNone(offered["active"])
        self.assertTrue(any("Offered upgrade" in line for line in offered["plain"]))
        self.assertTrue(any("Nothing is downloaded until you stage it" in line for line in offered["plain"]))

    def test_offer_skips_to_next_rung_above_active(self):
        self._activate_old("0.5b")
        offered = up.offer(self.root, cap())
        self.assertEqual(offered["model_key"], "2b")
        self.assertEqual(offered["kept_model"], "0.5b")

    def test_no_offer_when_nothing_better_fits(self):
        self._activate_old("2b")
        offered = up.offer(self.root, cap())
        self.assertFalse(offered["available"])
        self.assertFalse(offered["forced"])
        self.assertIn("current model stays", offered["reason"])
        self.assertEqual(len(offered["plain"]), 2)

    def test_offer_never_offers_a_candidate_model(self):
        offered = up.offer(self.root, cap(ram=64.0, disk=200.0, android=False, machine="x64"))
        self.assertEqual(offered["model_key"], "80b")
        self.assertTrue(offered["available"])

    def test_stage_installs_alongside_and_keeps_the_old_default(self):
        self._activate_old("0.5b")
        staged = up.stage(self.root, "2b", cap())
        self.assertEqual(staged["staged"], "2b")
        self.assertEqual(staged["active"], "0.5b")
        text = " ".join(staged["plain"])
        self.assertIn("no model file was downloaded", text)
        self.assertNotIn("Installed ", text)
        state = up.load_state(self.root)
        self.assertEqual(state["active"], "0.5b")
        self.assertIn("0.5b", state["installed"])
        self.assertIn("2b", state["installed"])
        self.assertEqual(state["pending"]["model_key"], "2b")
        self.assertIsNone(state["pending"]["self_test"])

    def test_stage_refuses_a_model_that_does_not_run_properly(self):
        with self.assertRaises(up.UpgradeError) as caught:
            up.stage(self.root, "7b", cap())
        self.assertIn("does not run properly", str(caught.exception))
        self.assertFalse(up.state_path(self.root).exists())

    def test_stage_refuses_a_candidate_model(self):
        with self.assertRaises(up.UpgradeError):
            up.stage(self.root, "glimmer", cap(ram=32.0, disk=200.0, android=False, machine="x64"))

    def test_self_test_passes_with_measured_phone_numbers(self):
        result = up.evaluate_self_test(PASS_MEASUREMENTS, phone=True)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["failed"], [])
        self.assertEqual(
            [check["name"] for check in result["checks"]],
            ["load", "speed", "ram", "temperature", "tasks"],
        )

    def test_self_test_failures_are_all_named(self):
        result = up.evaluate_self_test(
            {
                "loaded": False,
                "tokens_per_sec": 0.4,
                "ram_peak_gb": 5.5,
                "ram_total_gb": 5.62,
                "temperature_c": 45.0,
                "tasks_passed": 1,
                "tasks_total": 2,
            }
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["failed"], ["load", "speed", "ram", "temperature", "tasks"]
        )

    def test_self_test_needs_real_tasks_and_real_numbers(self):
        result = up.evaluate_self_test({})
        self.assertFalse(result["passed"])
        self.assertIn("tasks", result["failed"])
        self.assertIn("speed", result["failed"])
        self.assertIn("ram", result["failed"])
        self.assertIn("temperature", result["failed"])

    def test_failed_self_test_keeps_the_old_default_and_blocks_the_candidate(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        bad = dict(PASS_MEASUREMENTS, temperature_c=44.0)
        result = up.record_self_test(self.root, bad, phone=True)
        self.assertFalse(result["passed"])
        self.assertTrue(result["reverted"])
        state = up.load_state(self.root)
        self.assertEqual(state["active"], "0.5b")
        self.assertIn("2b", state["blocked"])
        with self.assertRaises(up.UpgradeError):
            up.promote(self.root)
        # The failed 2B is not offered again, but the smaller phone fallback
        # (1.5B) still runs properly on this phone and may be offered.
        fallback = up.offer(self.root, cap())
        self.assertTrue(fallback["available"])
        self.assertEqual(fallback["model_key"], "1.5b")

    def test_promote_requires_a_passed_self_test(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        with self.assertRaises(up.UpgradeError):
            up.promote(self.root)
        result = up.record_self_test(self.root, PASS_MEASUREMENTS, phone=True)
        self.assertTrue(result["passed"])
        self.assertEqual(up.load_state(self.root)["active"], "0.5b")
        promoted = up.promote(self.root)
        self.assertEqual(promoted["active"], "2b")
        self.assertEqual(promoted["rollback_target"], "0.5b")
        state = up.load_state(self.root)
        self.assertEqual(state["active"], "2b")
        self.assertEqual(state["rollback_target"], "0.5b")
        self.assertTrue(state["installed"]["0.5b"]["kept_for_rollback"])
        self.assertIsNone(state["pending"])

    def test_one_tap_rollback_returns_to_the_old_model_and_keeps_it_installed(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        up.record_self_test(self.root, PASS_MEASUREMENTS, phone=True)
        up.promote(self.root)
        rolled = up.rollback(self.root)
        self.assertEqual(rolled["active"], "0.5b")
        self.assertEqual(rolled["rolled_back_from"], "2b")
        state = up.load_state(self.root)
        self.assertEqual(state["active"], "0.5b")
        self.assertIsNone(state["rollback_target"])
        self.assertIn("2b", state["installed"])

    def test_rollback_without_an_upgrade_is_refused(self):
        with self.assertRaises(up.UpgradeError):
            up.rollback(self.root)

    def test_error_messages_name_the_real_cli_command(self):
        up.stage(self.root, "2b", cap())
        up.record_self_test(self.root, dict(PASS_MEASUREMENTS, tokens_per_sec=0.1), phone=True)
        with self.assertRaises(up.UpgradeError) as caught:
            up.stage(self.root, "2b", cap())
        self.assertIn("offgrid upgrade retry 2b", str(caught.exception))
        self.assertNotIn("models upgrade", str(caught.exception))

    def test_misbehavior_reverts_immediately_for_crash_and_thermal(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        up.record_self_test(self.root, PASS_MEASUREMENTS, phone=True)
        up.promote(self.root)
        result = up.report_misbehavior(self.root, "server crashed", kind="crash")
        self.assertTrue(result["reverted"])
        self.assertEqual(result["active"], "0.5b")
        state = up.load_state(self.root)
        self.assertEqual(state["active"], "0.5b")
        self.assertIn("2b", state["blocked"])
        self.assertNotIn("rollback_target", state["blocked"])

    def test_repeated_errors_revert_at_the_threshold(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        up.record_self_test(self.root, PASS_MEASUREMENTS, phone=True)
        up.promote(self.root)
        first = up.report_misbehavior(self.root, "wrong answer", kind="error", threshold=2)
        self.assertFalse(first["reverted"])
        self.assertEqual(first["failure_streak"], 1)
        second = up.report_misbehavior(self.root, "wrong answer", kind="error", threshold=2)
        self.assertTrue(second["reverted"])
        self.assertEqual(second["active"], "0.5b")

    def test_misbehavior_without_an_active_upgrade_does_nothing(self):
        self._activate_old("0.5b")
        result = up.report_misbehavior(self.root, "odd answer")
        self.assertFalse(result["reverted"])
        self.assertEqual(result["active"], "0.5b")

    def test_retry_clears_a_block(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        up.record_self_test(self.root, dict(PASS_MEASUREMENTS, tokens_per_sec=0.2), phone=True)
        self.assertIn("2b", up.load_state(self.root)["blocked"])
        up.retry(self.root, "2b")
        self.assertNotIn("2b", up.load_state(self.root)["blocked"])
        self.assertEqual(up.offer(self.root, cap())["model_key"], "2b")

    def test_status_is_plain_and_private(self):
        self._activate_old("0.5b")
        up.stage(self.root, "2b", cap())
        payload = up.status(self.root)
        text = " ".join(payload["plain"])
        self.assertIn("never forced", text)
        self.assertEqual(payload["pending"]["model_key"], "2b")
        mode = os.stat(up.state_path(self.root)).st_mode & 0o777
        if os.name != "nt":
            self.assertEqual(mode, 0o600)

    def test_state_file_is_readable_json_under_dot_offgrid(self):
        self._activate_old("0.5b")
        path = up.state_path(self.root)
        self.assertEqual(path, self.root / ".offgrid" / "model-upgrades.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["active"], "0.5b")


class UpgradeCliTests(unittest.TestCase):
    def test_upgrade_status_json_uses_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = up.load_state(root)
            state["active"] = "0.5b"
            up.save_state(root, state)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    ["upgrade", "status", "--json", "--workspace", str(root)]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["active"], "0.5b")

    def test_models_pick_is_an_available_action(self):
        parser_action = cli.build_parser()
        args = parser_action.parse_args(["models", "pick"])
        self.assertEqual(args.action, "pick")

    def test_tiers_and_upgrade_parsers_exist(self):
        parser = cli.build_parser()
        args = parser.parse_args(["tiers", "route", "plan a refactor"])
        self.assertEqual(args.action, "route")
        self.assertEqual(args.text, ["plan a refactor"])
        args = parser.parse_args(["upgrade", "stage", "2b"])
        self.assertEqual(args.action, "stage")
        self.assertEqual(args.model, ["2b"])


if __name__ == "__main__":
    unittest.main()
