"""Regression tests for Wow Tier 2 part 1 review fixes."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import (
    breakdown_predictor,
    camp_pack,
    cli,
    drone_delivery,
    rig_spotter,
    user_clone,
    wow_common,
)


class UserCloneIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_slug_collision_cannot_leak_or_reuse_another_person(self):
        user_clone.configure(self.root, "Grandpa Joe", consent=True)
        user_clone.add_recording(
            self.root,
            "Grandpa Joe",
            "Garden",
            "We planted beans in the spring.",
            recorded_on="2026-12-01",
        )
        with self.assertRaises(ValueError) as caught:
            user_clone.configure(self.root, "grandpa-joe", consent=True)
        self.assertIn("different display name", str(caught.exception))
        with self.assertRaises(ValueError) as caught_ask:
            user_clone.ask(self.root, "grandpa-joe", "When do we plant beans?")
        self.assertIn("different display name", str(caught_ask.exception))
        status = user_clone.status(self.root)
        self.assertEqual(status["count"], 1)
        self.assertEqual(status["people"][0]["person"], "Grandpa Joe")
        self.assertEqual(status["people"][0]["recording_count"], 1)

        # Case and spacing aliases for the same display name are allowed and
        # keep the same profile.
        alias = user_clone.configure(self.root, "grandpa joe", consent=True)
        self.assertEqual(alias["profile"]["person"], "grandpa joe")
        answer = user_clone.ask(self.root, "GRANDPA JOE", "When do we plant beans?")
        self.assertTrue(answer["answered_from_recordings"])
        self.assertIn("[rec-1]", answer["answer"])
        self.assertEqual(user_clone.status(self.root)["count"], 1)
        self.assertEqual(
            len(user_clone.recordings(self.root, "Grandpa Joe")["recordings"]), 1
        )


class StatusMessageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_breakdown_status_reports_saved_equipment(self):
        self.assertIn("No equipment", breakdown_predictor.status(self.root)["message"])
        breakdown_predictor.add_equipment(
            self.root, "Pump", kind="pump", installed_on="2026-01-01"
        )
        status = breakdown_predictor.status(self.root)
        self.assertTrue(status["configured"])
        self.assertNotIn("No equipment", status["message"])
        self.assertIn("1 equipment item saved", status["message"])
        self.assertIn("predict", status["message"].lower())

    def test_drone_status_reports_saved_route(self):
        self.assertIn("No drone delivery route", drone_delivery.status(self.root)["message"])
        drone_delivery.configure(
            self.root, "Cabin", "Dock", distance_m=800, aircraft="Test Drone"
        )
        status = drone_delivery.status(self.root)
        self.assertTrue(status["configured"])
        self.assertNotIn("No drone delivery route", status["message"])
        self.assertIn("Cabin to Dock", status["message"])
        self.assertIn("Rules check is not current", status["message"])
        self.assertIn("stage one not passed", status["message"])

    def test_camp_status_reports_saved_pack(self):
        self.assertIn("No camp pack", camp_pack.status(self.root)["message"])
        camp_pack.plan(self.root, "Quick", people=1, days=1, mode="cabin")
        status = camp_pack.status(self.root)
        self.assertTrue(status["configured"])
        self.assertNotIn("No camp pack", status["message"])
        self.assertIn("1 camp pack saved", status["message"])
        self.assertIn("pack-1", status["message"])
        self.assertIn("IN_PROGRESS", status["message"])


class RigSpotterNoSpotterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_no_spotter_plan_has_no_spotter_positioning_or_signals(self):
        rig_spotter.configure(
            self.root, vehicle="rv", height_ft=11, width_ft=8.5, length_ft=30
        )
        result = rig_spotter.plan(self.root, "straight_back", spotter=False)
        alone = result["plan"]
        self.assertEqual(alone["verdict"], "GET_OUT_AND_LOOK_OR_WAIT_FOR_SPOTTER")
        text = " ".join(alone["steps"]).lower()
        self.assertNotIn("stand at", text)
        self.assertNotIn("signal go", text)
        self.assertNotIn("guide the driver", text)
        self.assertNotIn("spotter stays at", text)
        self.assertIn("get out and look", text)
        formatted = "\n".join(rig_spotter.format_plan(result))
        self.assertIn("Steps:", formatted)
        self.assertNotIn("Spotter steps:", formatted)


class CorruptStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_invalid_json_is_reported_and_preserved(self):
        path = self.root / ".offgrid" / "wow" / "user_clone.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b'{"people": [broken'
        path.write_bytes(original)
        with self.assertRaises(wow_common.WowError) as caught:
            user_clone.status(self.root)
        self.assertIn("not valid JSON", str(caught.exception))
        self.assertIn("left unchanged", str(caught.exception))
        with self.assertRaises(wow_common.WowError):
            user_clone.configure(self.root, "Grandpa", consent=True)
        self.assertEqual(path.read_bytes(), original)

    def test_non_object_state_is_reported_and_preserved(self):
        path = self.root / ".offgrid" / "wow" / "camp_pack.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b'["not", "an", "object"]'
        path.write_bytes(original)
        with self.assertRaises(wow_common.WowError) as caught:
            camp_pack.status(self.root)
        self.assertIn("JSON object", str(caught.exception))
        self.assertEqual(path.read_bytes(), original)

    def test_unreadable_state_is_reported_and_preserved(self):
        path = self.root / ".offgrid" / "wow" / "rig_spotter.json"
        path.mkdir(parents=True)
        with self.assertRaises(wow_common.WowError) as caught:
            rig_spotter.status(self.root)
        self.assertIn("could not read local state", str(caught.exception))
        self.assertTrue(path.is_dir())

    def test_invalid_utf8_state_is_reported_and_preserved(self):
        path = self.root / ".offgrid" / "wow" / "user_clone.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b"\xff\xfe{\"people\": []}"
        path.write_bytes(original)
        with self.assertRaises(wow_common.WowError) as caught:
            user_clone.status(self.root)
        self.assertIn("not valid UTF-8", str(caught.exception))
        self.assertIn("left unchanged", str(caught.exception))
        self.assertEqual(path.read_bytes(), original)

    def test_malformed_drone_route_is_reported_and_preserved(self):
        path = self.root / ".offgrid" / "wow" / "drone_delivery.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        for bad_site in ("bad", {"home_pad": "Cabin"}):
            with self.subTest(bad_site=bad_site):
                original = ('{"site": ' + json.dumps(bad_site) + "}").encode("utf-8")
                path.write_bytes(original)
                status = drone_delivery.status(self.root)
                self.assertFalse(status["configured"])
                self.assertIsNone(status["site"])
                self.assertIn("incomplete or invalid", status["message"])
                with self.assertRaises(drone_delivery.DroneDeliveryError):
                    drone_delivery.plan(self.root)
                self.assertEqual(path.read_bytes(), original)

        with self.subTest(bad_numeric="distance_m"):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                drone_delivery.configure(
                    root, "Cabin", "Dock", distance_m=800, aircraft="Test Drone"
                )
                route_path = root / ".offgrid" / "wow" / "drone_delivery.json"
                state = json.loads(route_path.read_text(encoding="utf-8"))
                state["site"]["distance_m"] = True
                route_path.write_text(json.dumps(state), encoding="utf-8")
                original = route_path.read_bytes()
                status = drone_delivery.status(root)
                self.assertFalse(status["configured"])
                self.assertIsNone(status["site"])
                self.assertIn("incomplete or invalid", status["message"])
                with self.assertRaises(drone_delivery.DroneDeliveryError):
                    drone_delivery.plan(root)
                self.assertEqual(route_path.read_bytes(), original)

    def test_malformed_rules_check_is_reported_and_preserved(self):
        for bad_check in ("bad", {"foo": "bar"}, {"checked_on": "not-a-date"}):
            with self.subTest(bad_check=bad_check), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                drone_delivery.configure(
                    root, "Cabin", "Dock", distance_m=800, aircraft="Test Drone"
                )
                path = root / ".offgrid" / "wow" / "drone_delivery.json"
                state = json.loads(path.read_text(encoding="utf-8"))
                state["law_check"] = bad_check
                path.write_text(json.dumps(state), encoding="utf-8")
                before = path.read_bytes()
                status = drone_delivery.status(root)
                self.assertFalse(status["law"]["current"])
                self.assertIn("incomplete or invalid", status["law"]["reason"])
                self.assertIn("Saved data was not changed", status["law"]["reason"])
                self.assertEqual(path.read_bytes(), before)
                plan = drone_delivery.plan(root)
                self.assertEqual(plan["plan"]["verdict"], "BLOCKED")
                self.assertTrue(
                    any("incomplete or invalid" in item for item in plan["plan"]["blockers"])
                )
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["law_check"], bad_check)

    def test_malformed_clone_profiles_are_skipped_in_status(self):
        user_clone.configure(self.root, "Grandpa", consent=True)
        path = self.root / ".offgrid" / "wow" / "user_clone.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["people"]["bad"] = "bad"
        state["people"]["empty"] = {}
        path.write_text(json.dumps(state), encoding="utf-8")
        before = path.read_bytes()
        status = user_clone.status(self.root)
        self.assertTrue(status["configured"])
        self.assertEqual(status["count"], 1)
        self.assertEqual(status["invalid_count"], 2)
        self.assertEqual(status["people"][0]["person"], "Grandpa")
        self.assertIn("invalid", status["message"])
        self.assertEqual(path.read_bytes(), before)


class MessageEscapingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_rendered_commands_have_no_literal_backslash_quotes(self):
        bad = chr(92) + '"'
        made = user_clone.configure(self.root, "Grandpa", consent=True)
        self.assertIn('revoke "NAME".', made["notes"][2])
        self.assertNotIn(bad, made["notes"][2])
        with self.assertRaises(user_clone.CloneError) as missing_clone:
            user_clone.ask(self.root, "Missing", "When do we plant beans?")
        self.assertIn('configure "NAME" --consent --owner "YOU"', str(missing_clone.exception))
        self.assertNotIn(bad, str(missing_clone.exception))

        breakdown_message = breakdown_predictor.status(self.root)["message"]
        self.assertIn('add-equipment "Generator"', breakdown_message)
        self.assertNotIn(bad, breakdown_message)
        with self.assertRaises(breakdown_predictor.PredictError) as missing_equipment:
            breakdown_predictor.predict(self.root, "Missing")
        self.assertIn('add-equipment "NAME"', str(missing_equipment.exception))
        self.assertNotIn(bad, str(missing_equipment.exception))

        camp_message = camp_pack.status(self.root)["message"]
        self.assertIn('plan "Trip"', camp_message)
        self.assertNotIn(bad, camp_message)

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main(
                ["user-clone", "recordings", "Grandpa", "--workspace", str(self.root)]
            )
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn('add-recording "NAME" "Title" --text "..."', output.getvalue())
        self.assertNotIn(bad, output.getvalue())


if __name__ == "__main__":
    unittest.main()
