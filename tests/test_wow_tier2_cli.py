"""End-to-end CLI checks for the Wow Tier 2 part 1 commands."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import cli


class WowTier2CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_user_clone_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("user-clone", "configure", "Grandpa", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("consent", out.lower())
            code, out = self.run_cli("user-clone", "configure", "Grandpa", "--consent", "--owner", "Zach", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("AI CLONE", out)
            code, out = self.run_cli(
                "user-clone", "add-recording", "Grandpa", "Garden day",
                "--text", "We planted beans in the spring. We watered the rows in the morning.",
                "--recorded-on", "2026-12-01", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            self.assertIn("rec-1", out)
            code, out = self.run_cli("user-clone", "ask", "Grandpa", "How do we plant beans?", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            answer = json.loads(out)
            self.assertTrue(answer["ai_clone"])
            self.assertTrue(answer["answered_from_recordings"])
            self.assertIn("[rec-1]", answer["answer"])
            code, out = self.run_cli("user-clone", "ask", "Grandpa", "What is the tractor oil level?", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("do not have a recording", out)
            code, out = self.run_cli("user-clone", "revoke", "Grandpa", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("user-clone", "ask", "Grandpa", "How do we plant beans?", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("revoked", out.lower())
            code, out = self.run_cli("user-clone", "recordings", "Grandpa", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("rec-1", out)
            code, out = self.run_cli("user-clone", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("consent NO", out)
            our_after = out
            code, out = self.run_cli("user-clone", "add-recording", "Grandpa", "More", "--text", "Words", "--workspace", ws)
            self.assertEqual(code, 1, out)

    def test_predict_breakdown_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("predict-breakdown", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("No equipment", out)
            code, out = self.run_cli(
                "predict-breakdown", "add-equipment", "Generator", "--kind", "generator",
                "--installed-on", "2024-01-01", "--expected-life-years", "4", "--service-interval-days", "180", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("predict-breakdown", "record", "Generator", "repair", "--at", "2026-06-01", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("predict-breakdown", "record", "Generator", "symptom", "--severity", "high", "--at", "2026-12-01", "--note", "Smoke", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("predict-breakdown", "record", "Generator", "runtime", "--runtime-hours", "900", "--at", "2026-12-01", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("predict-breakdown", "predict", "Generator", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            result = json.loads(out)
            self.assertEqual(result["prediction"]["level"], "HIGH")
            code, out = self.run_cli("predict-breakdown", "predict", "Generator", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("HIGH", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("predict-breakdown", "predict", "Missing", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("predict-breakdown", "record", "Generator", "runtime", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("predict-breakdown", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Generator", out)

    def test_drone_delivery_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli(
                "drone-delivery", "configure", "--home-pad", "Cabin", "--dest-pad", "Dock",
                "--distance-m", "800", "--aircraft", "Test Drone", "--workspace", ws,
            )
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("drone-delivery", "plan", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            blocked = json.loads(out)["plan"]
            self.assertEqual(blocked["verdict"], "BLOCKED")
            self.assertTrue(any("legal" in item for item in blocked["blockers"]))
            code, out = self.run_cli("drone-delivery", "law-check", "--source-url", "https://www.faa.gov/uas/commercial_operators", "--checked-on", "2026-12-01", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("drone-delivery", "law-check", "--source-url", "https://www.faa.gov/uas/commercial_operators", "--checked-on", "2026-12-01", "--confirmed", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Current: yes", out)
            code, out = self.run_cli("drone-delivery", "plan", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["plan"]["verdict"], "READY_STAGE_ONE_EMPTY_PAD_TO_PAD")
            code, out = self.run_cli("drone-delivery", "plan", "--payload-kg", "1.5", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["plan"]["verdict"], "BLOCKED")
            code, out = self.run_cli("drone-delivery", "record-flight", "1", "--passed", "--failed", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("drone-delivery", "record-flight", "2", "--passed", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("stage-one", out.lower())
            code, out = self.run_cli("drone-delivery", "record-flight", "1", "--passed", "--note", "Clean empty flight", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("drone-delivery", "plan", "--payload-kg", "1.5", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["plan"]["verdict"], "READY_STAGE_TWO_PACKAGE_PAD_TO_PAD")
            code, out = self.run_cli("drone-delivery", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Stage one passed: yes", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("safety-card", "show", "drone", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("faa.gov", out)

    def test_camp_pack_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("camp-pack", "plan", "Desert trip", "--people", "2", "--days", "3", "--mode", "tent", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("12.0 L", out)
            code, out = self.run_cli("camp-pack", "next", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("water", out)
            code, out = self.run_cli("camp-pack", "pack", "stove", "--workspace", ws)
            self.assertEqual(code, 1, out)
            self.assertIn("interlock", out.lower())
            items = ["water", "food", "fuel_propane", "lighter", "stove", "water_filter", "batteries", "co_alarm", "headlamp", "shelter", "sleeping_bag", "first_aid", "documents", "tools"]
            for item in items:
                code, out = self.run_cli("camp-pack", "pack", item, "--workspace", ws)
                self.assertEqual(code, 0, out)
            code, out = self.run_cli("camp-pack", "verify", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["verification"]["ready"])
            code, out = self.run_cli("camp-pack", "verify", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("READY TO LEAVE", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("camp-pack", "pack", "water", "--workspace", ws)
            self.assertEqual(code, 1, out)
            code, out = self.run_cli("camp-pack", "status", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("14/14 packed", out)

    def test_rig_spotter_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = str(Path(temp).resolve())
            code, out = self.run_cli("rig-spotter", "configure", "--vehicle", "rv", "--height-ft", "11", "--width-ft", "8.5", "--length-ft", "30", "--workspace", ws)
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("rig-spotter", "plan", "straight_back", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("SPOTTER_GUIDED", out)
            self.assertIn("Autonomous driving: no", out)
            self.assertIn("STOP AND GET HELP", out)
            code, out = self.run_cli("rig-spotter", "plan", "parking", "--no-spotter", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            alone = json.loads(out)["plan"]
            self.assertEqual(alone["verdict"], "GET_OUT_AND_LOOK_OR_WAIT_FOR_SPOTTER")
            self.assertFalse(alone["autonomous_driving"])
            code, out = self.run_cli("rig-spotter", "clearance", "12", "--json", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out)["verdict"], "GO")
            code, out = self.run_cli("rig-spotter", "clearance", "10.5", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("STOP_WILL_HIT", out)
            self.assertIn("do not enter", out.lower())
            code, out = self.run_cli("rig-spotter", "history", "--workspace", ws)
            self.assertEqual(code, 0, out)
            self.assertIn("Spotter plans: 2", out)
            code, out = self.run_cli("rig-spotter", "plan", "teleport", "--workspace", ws)
            self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
