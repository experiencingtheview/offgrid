"""Tests for the Emergency Shelter Builder (offgrid.field_shelter)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_shelter
from offgrid.field_shelter import (
    CHECK_KEYS,
    LIMITS,
    ShelterBuilder,
    ShelterError,
    add_arguments,
    handle_cli,
)


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        self.now += 60.0
        return self.now


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid shelter")
    add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


def _safety_complete(test, block):
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
        test.assertTrue(block.get(key), key)
    test.assertTrue(block["sources"])
    for source in block["sources"]:
        test.assertIn("https://", source["url"])
        test.assertTrue(source["publisher"])
        test.assertTrue(source["supports"])


class ShelterBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.builder = ShelterBuilder(self.root, clock=FakeClock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ready(self, shelter, *, exposure="rain"):
        for key in CHECK_KEYS:
            self.builder.check(shelter["id"], key, passed=True)
        return self.builder.verify(shelter["id"], owner_confirmed=True)

    def test_create_default_and_exposures(self) -> None:
        default = self.builder.create("Back tarp")
        self.assertEqual(default["exposure"], "rain")
        self.assertEqual(default["occupants"], 1)
        self.assertEqual(default["status"], "planned")
        self.assertFalse(default["verified"])
        for exposure in field_shelter.EXPOSURES:
            with self.subTest(exposure=exposure):
                row = self.builder.create(f"Cover {exposure}", exposure=exposure, occupants=3)
                self.assertEqual(row["exposure"], exposure)
                self.assertEqual(row["occupants"], 3)
                self.assertEqual(len(self.builder.list_shelters()), len(self.builder.list_shelters()))
        with self.assertRaises(ShelterError):
            self.builder.create("Bad", exposure="lava")
        with self.assertRaises(ShelterError):
            self.builder.create("Bad people", occupants=0)
        with self.assertRaises(ShelterError):
            self.builder.create("   ")

    def test_plan_general_warnings_and_steps_complete(self) -> None:
        shelter = self.builder.create("Rain lean-to", exposure="rain")
        plan = self.builder.plan(shelter["id"])
        self.assertTrue(plan["warnings"])
        self.assertTrue(plan["steps"])
        _safety_complete(self, plan["safety"])
        for warning in plan["warnings"]:
            _safety_complete(self, warning)
        combined = " ".join(w["why"] + " " + w["safe_procedure"] for w in plan["warnings"])
        self.assertIn("not a safe room", combined.lower())
        self.assertIn("no materials listed", " ".join(w["hazard"].lower() for w in plan["warnings"]))

    def test_wind_exposure_points_to_sturdy_building(self) -> None:
        shelter = self.builder.create("Wind lean-to", exposure="wind")
        plan = self.builder.plan(shelter["id"])
        text = " ".join(w["why"] + " " + w["safe_procedure"] for w in plan["warnings"]).lower()
        self.assertIn("not a safe room", text)
        self.assertIn("sturdy building", text)
        self.assertTrue(any("High wind or tornado" == w["hazard"] for w in plan["warnings"]))
        for warning in plan["warnings"]:
            _safety_complete(self, warning)

    def test_cold_exposure_generator_and_co_warnings(self) -> None:
        shelter = self.builder.create("Cold shelter", exposure="cold")
        plan = self.builder.plan(shelter["id"])
        text = " ".join(w["safe_procedure"] for w in plan["warnings"]).lower()
        self.assertIn("20 feet", text)
        self.assertIn("never plug a generator into a wall outlet", text)
        self.assertIn("carbon monoxide", text)
        self.assertIn("gas stove", text)
        for warning in plan["warnings"]:
            _safety_complete(self, warning)

    def test_flood_exposure_says_higher_ground_and_no_floodwater(self) -> None:
        shelter = self.builder.create("Flood shelter", exposure="flood")
        plan = self.builder.plan(shelter["id"])
        text = " ".join(w["safe_procedure"] for w in plan["warnings"]).lower()
        self.assertIn("higher ground", text)
        self.assertIn("do not walk, swim or drive through flood water", text)
        self.assertTrue(any("Flood water" == w["hazard"] for w in plan["warnings"]))
        for warning in plan["warnings"]:
            _safety_complete(self, warning)

    def test_heat_exposure_warning(self) -> None:
        shelter = self.builder.create("Sun cover", exposure="heat")
        plan = self.builder.plan(shelter["id"])
        text = " ".join(w["safe_procedure"] for w in plan["warnings"]).lower()
        self.assertIn("ventilation", text)
        self.assertIn("cooling center", text)
        for warning in plan["warnings"]:
            _safety_complete(self, warning)

    def test_material_hazards_for_sheet_metal_blocks_and_damage(self) -> None:
        shelter = self.builder.create("Scrap shelter", exposure="rain")
        metal = self.builder.add_material(
            shelter["id"], "Roof sheet", kind="sheet_metal", quantity=2
        )
        self.assertIn("Sharp sheet metal edges", " ".join(metal["hazards"]))
        blocks = self.builder.add_material(
            shelter["id"], "Cinder blocks", kind="blocks", quantity=4, condition="cracked"
        )
        self.assertTrue(any("Heavy blocks" in h for h in blocks["hazards"]))
        self.assertTrue(any("Damaged" in h for h in blocks["hazards"]))
        plan = self.builder.plan(shelter["id"])
        hazards = [w["hazard"] for w in plan["warnings"]]
        self.assertIn("Sharp sheet metal edges", hazards)
        self.assertIn("Heavy blocks and bricks", hazards)
        self.assertIn("Damaged material", hazards)
        for warning in plan["warnings"]:
            _safety_complete(self, warning)
        text = " ".join(w["safe_procedure"] for w in plan["warnings"]).lower()
        self.assertIn("never stacked overhead", text)
        self.assertIn("gloves", text)

    def test_material_validation_and_verification_reset(self) -> None:
        shelter = self.builder.create("Reset shelter", exposure="rain")
        for key in CHECK_KEYS:
            self.builder.check(shelter["id"], key, passed=True)
        verified = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertTrue(verified["verified"])
        self.builder.add_material(shelter["id"], "Tarp", kind="tarp", quantity=1)
        row = self.builder.show(shelter["id"])
        self.assertFalse(row["verified"])
        self.assertEqual(row["status"], "planned")
        with self.assertRaises(ShelterError):
            self.builder.add_material(shelter["id"], "X", kind="radioactive")
        with self.assertRaises(ShelterError):
            self.builder.add_material(shelter["id"], "X", quantity=0)
        with self.assertRaises(ShelterError):
            self.builder.add_material(shelter["id"], "X", quantity=1000)

    def test_check_unknown_key_and_missing_shelter(self) -> None:
        shelter = self.builder.create("Check shelter", exposure="rain")
        with self.assertRaises(ShelterError):
            self.builder.check(shelter["id"], "make_it_up", passed=True)
        with self.assertRaises(ShelterError):
            self.builder.check(shelter["id"], "ventilation", passed="yes")
        with self.assertRaises(ShelterError):
            self.builder.check("missing", "ventilation", passed=True)
        with self.assertRaises(ShelterError):
            self.builder.show("missing")

    def test_verify_requires_all_checks_owner_confirmation_and_no_failed_checks(self) -> None:
        shelter = self.builder.create("Verify shelter", exposure="rain")
        first = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertFalse(first["verified"])
        self.assertEqual(first["status"], "waiting_for_checks")
        self.assertEqual(len(first["missing_checks"]), len(CHECK_KEYS))

        for key in CHECK_KEYS[:-1]:
            self.builder.check(shelter["id"], key, passed=True)
        partial = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertEqual(partial["status"], "waiting_for_checks")
        self.assertEqual(partial["missing_checks"], [CHECK_KEYS[-1]])

        self.builder.check(shelter["id"], CHECK_KEYS[-1], passed=True)
        no_confirm = self.builder.verify(shelter["id"], owner_confirmed=False)
        self.assertFalse(no_confirm["verified"])
        self.assertEqual(no_confirm["status"], "waiting_for_owner_confirmation")

        self.builder.check(shelter["id"], "ventilation", passed=False, note="too sealed")
        failed = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertFalse(failed["verified"])
        self.assertEqual(failed["status"], "waiting_for_safety")
        self.assertIn("ventilation", failed["failed_checks"])

        self.builder.check(shelter["id"], "ventilation", passed=True, note="opened flap")
        ready = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertTrue(ready["verified"])
        self.assertEqual(ready["status"], "owner_recorded_ready")
        self.assertIn("owner-recorded", ready["verification_note"].lower())
        self.assertIn("cannot certify structural safety", ready["verification_note"].lower())
        self.assertIn("not a safe room", ready["verification_note"].lower())
        self.assertEqual(ready["shelter"]["verification"]["owner_confirmed"], True)
        self.assertTrue(any("Scavenged shelter is not a safe room" == w["hazard"] for w in ready["warnings"]))
        for warning in ready["warnings"]:
            _safety_complete(self, warning)

    def test_failed_check_takes_precedence_over_missing_checks(self) -> None:
        shelter = self.builder.create("Failed early", exposure="rain")
        self.builder.check(shelter["id"], "sturdy_building_route", passed=False, note="no route known")
        result = self.builder.verify(shelter["id"], owner_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_safety")
        self.assertIn("sturdy_building_route", result["failed_checks"])
        self.assertTrue(result["missing_checks"])

    def test_owner_recorded_verify_success(self) -> None:
        shelter = self.builder.create("Ready shelter", exposure="rain")
        ready = self._ready(shelter)
        self.assertTrue(ready["verified"])
        self.assertEqual(ready["shelter"]["status"], "owner_recorded_ready")
        self.assertNotIn("is certified", ready["message"].lower())

    def test_persistence_across_instances(self) -> None:
        shelter = self.builder.create("Keep shelter", exposure="cold", zone="back yard")
        self.builder.add_material(shelter["id"], "Tarp", kind="tarp", quantity=1)
        self.builder.check(shelter["id"], "no_open_flame", passed=True)
        fresh = ShelterBuilder(self.root)
        row = fresh.show(shelter["id"])
        self.assertEqual(row["name"], "Keep shelter")
        self.assertEqual(row["zone"], "back yard")
        self.assertEqual(row["exposure"], "cold")
        self.assertEqual(len(row["materials"]), 1)
        self.assertEqual(row["latest_checks"]["no_open_flame"]["passed"], True)
        self.assertEqual(fresh.list_shelters()[0]["id"], shelter["id"])

    def test_safety_and_sources(self) -> None:
        general = self.builder.safety()
        _safety_complete(self, general)
        self.assertIn("not a safe room", general["why"].lower())
        for exposure in field_shelter.EXPOSURES:
            block = self.builder.safety(exposure)
            _safety_complete(self, block)
        rows = self.builder.sources()
        self.assertTrue(rows)
        ids = {row["id"] for row in rows}
        self.assertIn("ready-tornadoes", ids)
        self.assertIn("nws-flood", ids)
        with self.assertRaises(ShelterError):
            self.builder.safety("lava")
        self.assertIn("20 feet", LIMITS)
        self.assertIn("never a tornado", LIMITS)

    def test_format_helpers(self) -> None:
        shelter = self.builder.create("Format shelter", exposure="wind")
        rendered = self.builder.format_shelter(shelter)
        self.assertIn("Format shelter", rendered)
        self.assertIn("not a safe room", rendered.lower())
        self.assertIn("Limits:", rendered)
        status = self.builder.status()
        self.assertEqual(status["total"], 1)
        self.assertIn("Format shelter", self.builder.format_status(status))


class ShelterCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        return _run([*argv, "--workspace", str(self.root), "--json"])

    def test_cli_create_material_plan_check_verify(self) -> None:
        code, out, _ = self._ws(
            "create", "Backup tarp", "--exposure", "cold", "--occupants", "2", "--zone", "yard"
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = data["id"]
        code, out, _ = self._ws(
            "material-add", "--shelter", ident, "--name", "Blue tarp", "--kind", "tarp", "--quantity", "1"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["ok"])
        code, out, _ = self._ws("plan", ident)
        self.assertEqual(code, 0, out)
        plan = json.loads(out)
        self.assertTrue(plan["warnings"])
        self.assertIn("20 feet", " ".join(w["safe_procedure"] for w in plan["warnings"]).lower())

        for key in CHECK_KEYS:
            code, out, _ = self._ws("check", ident, "--key", key, "--pass")
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("verify", ident)
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["status"], "waiting_for_owner_confirmation")
        code, out, _ = self._ws("verify", ident, "--owner-confirmed")
        self.assertEqual(code, 0, out)
        result = json.loads(out)
        self.assertTrue(result["verified"])
        self.assertEqual(result["status"], "owner_recorded_ready")
        self.assertIn("not a safe room", result["verification_note"].lower())

    def test_cli_failed_check_and_bad_input(self) -> None:
        code, out, _ = self._ws("create", "Check tarp", "--exposure", "wind")
        ident = json.loads(out)["id"]
        for key in CHECK_KEYS:
            code, out, _ = self._ws("check", ident, "--key", key, "--pass")
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("check", ident, "--key", "away_from_flood", "--fail", "--note", "low spot")
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("verify", ident, "--owner-confirmed")
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["status"], "waiting_for_safety")
        code, out, _ = self._ws("check", ident, "--key", "away_from_flood")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("create")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("show", "missing")
        self.assertEqual(code, 2, out)

    def test_cli_read_actions(self) -> None:
        code, out, _ = self._ws("create", "Read shelter", "--exposure", "rain")
        self.assertEqual(code, 0, out)
        for argv in (
            ("list",),
            ("status",),
            ("safety", "flood"),
            ("sources",),
        ):
            with self.subTest(argv=argv):
                code, out, _ = self._ws(*argv)
                self.assertEqual(code, 0, out)
                self.assertTrue(json.loads(out)["ok"])
        code, out, _ = self._ws("safety", "flood")
        self.assertIn("higher ground", out.lower())


class ShelterPolicyTests(unittest.TestCase):
    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_shelter.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)

    def test_all_cited_sources_are_official(self) -> None:
        from offgrid.field_sources import OFFICIAL_HOSTS

        for source_id in field_shelter.SOURCE_IDS:
            with self.subTest(source=source_id):
                record = field_shelter.source_records([source_id])[0]
                host = record["url"].split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS),
                    host,
                )
                self.assertTrue(record["supports"].strip())


if __name__ == "__main__":
    unittest.main()
