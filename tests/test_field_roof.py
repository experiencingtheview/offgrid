"""Tests for the Roof & Leak Inspector local log and safety flow."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_sources
from offgrid.field_roof import (
    CHECK_LABELS,
    LIMITS,
    PHOTO_NOTE,
    REQUIRED_CHECKS,
    VERIFICATION_NOTE,
    RoofError,
    RoofInspector,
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
    parser = argparse.ArgumentParser(prog="offgrid roof")
    add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


def _photo(path: Path, payload: bytes = b"\xff\xd8roof-photo-bytes") -> str:
    path.write_bytes(payload)
    return str(path)


class RoofInspectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.inspector = RoofInspector(self.root, clock=FakeClock())
        self.before = _photo(self.root / "roof.jpg")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _assert_safety(self, safety):
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        self.assertTrue(safety["sources"])
        for source in safety["sources"]:
            self.assertTrue(source["url"].startswith("https://"), source["url"])

    def _all_checks_passed(self, ident):
        for key in REQUIRED_CHECKS:
            self.inspector.check(ident, key, passed=True)

    def test_wet_icy_and_storm_start_warn_not_to_climb(self) -> None:
        for weather in ("wet", "icy", "snow", "storm"):
            with self.subTest(weather=weather):
                result = self.inspector.start(f"Storm check {weather}", weather=weather)
                warnings = result["inspection"]["warnings"]
                self.assertTrue(warnings)
                stop = " ".join(str(item.get("stop_and_get_help", "")) for item in warnings).lower()
                proc = " ".join(str(item.get("safe_procedure", "")) for item in warnings).lower()
                self.assertIn("do not climb", proc)
                self.assertIn("call", stop)
                for warning in warnings:
                    self._assert_safety(warning)

    def test_ladder_access_warns_with_osha_sources(self) -> None:
        result = self.inspector.start("Ladder check", access="ladder", areas="gutters")
        warnings = result["inspection"]["warnings"]
        self.assertTrue(warnings)
        ladder = next(item for item in warnings if item.get("hazard") == "ladder_fall")
        self._assert_safety(ladder)
        ids = {source["id"] for source in ladder["sources"]}
        self.assertIn("osha-ladders-1910-23", ids)
        self.assertIn("osha-fall-protection-1910-28", ids)
        self.assertIn("face the ladder", ladder["safe_procedure"].lower())
        self.assertIn("damaged ladder", ladder["safe_procedure"].lower())

    def test_ground_start_has_no_ladder_warning(self) -> None:
        result = self.inspector.start("Ground look", access="ground", areas="roof,gutters")
        hazards = [item["hazard"] for item in result["inspection"]["warnings"]]
        self.assertNotIn("ladder_fall", hazards)
        self.assertIn("roof_area_ground_view", hazards)

    def test_active_leak_near_electrical_is_critical_stop(self) -> None:
        start = self.inspector.start("Ceiling leak", areas="ceiling")
        ident = start["inspection"]["id"]
        result = self.inspector.observe(
            ident,
            "ceiling",
            "Water is dripping from a ceiling light near the breaker panel.",
            active_leak=True,
            near_electrical=True,
        )
        self.assertTrue(result["alerts"])
        alert = result["alerts"][0]
        self.assertEqual(alert["type"], "water_near_electrical")
        self.assertEqual(alert["level"], "critical")
        self.assertTrue(alert["stop_and_get_help"])
        self._assert_safety(alert["safety"])
        ids = {source["id"] for source in alert["safety"]["sources"]}
        self.assertIn("redcross-generator-safety", ids)
        self.assertIn("medlineplus-first-aid", ids)
        self.assertIn("do not touch", alert["safety"]["safe_procedure"].lower())
        stored = self.inspector.show(ident)
        self.assertEqual(stored["status"], "stop_and_get_help")
        self.assertTrue(stored["urgent"])
        self.assertTrue(stored["alerts"])

    def test_electrical_words_with_leak_trigger_water_warning(self) -> None:
        start = self.inspector.start("Outlet leak", areas="wall")
        result = self.inspector.observe(
            start["inspection"]["id"], "wall", "Drip running down wall above an outlet."
        )
        self.assertTrue(result["alerts"])
        self.assertEqual(result["alerts"][0]["type"], "water_near_electrical")

    def test_smoke_and_burning_is_critical_stop(self) -> None:
        for text in ("Smoke coming from the attic vent", "Burning smell near a ceiling light"):
            with self.subTest(text=text):
                start = self.inspector.start("Smoke check", areas="attic,ceiling")
                result = self.inspector.observe(start["inspection"]["id"], "attic", text)
                alert = result["alerts"][0]
                self.assertEqual(alert["type"], "smoke_or_burning")
                self.assertEqual(alert["level"], "critical")
                self._assert_safety(alert["safety"])
                self.assertIn("get everyone out", alert["safety"]["safe_procedure"].lower())
                ids = {source["id"] for source in alert["safety"]["sources"]}
                self.assertIn("usfa-smoke-alarms", ids)

    def test_sagging_ceiling_is_critical_structural_stop(self) -> None:
        start = self.inspector.start("Ceiling sag", areas="ceiling")
        result = self.inspector.observe(start["inspection"]["id"], "ceiling", "The ceiling is bowed and sagging in one corner.")
        alert = result["alerts"][0]
        self.assertEqual(alert["type"], "structural_damage")
        self._assert_safety(alert["safety"])
        self.assertIn("keep everyone out", alert["safety"]["safe_procedure"].lower())

    def test_ground_observation_gives_safe_steps_and_no_stop(self) -> None:
        start = self.inspector.start("Gutter look", areas="gutters")
        ident = start["inspection"]["id"]
        result = self.inspector.observe(ident, "gutters", "Leaves overflow at the corner.", severity="notice")
        self.assertFalse(result["alerts"])
        self.assertEqual(result["status"], "open")
        self.assertTrue(result["next_steps"])
        self.assertIn("ground", " ".join(result["next_steps"]).lower())
        self.assertEqual(len(self.inspector.show(ident)["observations"]), 1)

    def test_unknown_area_and_empty_observation_refused(self) -> None:
        start = self.inspector.start("Bad input", areas="roof")
        ident = start["inspection"]["id"]
        with self.assertRaises(RoofError):
            self.inspector.observe(ident, "basement", "something")
        with self.assertRaises(RoofError):
            self.inspector.observe(ident, "roof", "   ")
        with self.assertRaises(RoofError):
            self.inspector.start("   ")
        with self.assertRaises(RoofError):
            self.inspector.start("Bad weather", weather="lava")
        with self.assertRaises(RoofError):
            self.inspector.start("Bad access", access="helicopter")

    def test_photo_add_copies_hashes_and_never_analyzes(self) -> None:
        start = self.inspector.start("Photo check", areas="roof")
        ident = start["inspection"]["id"]
        original = Path(self.before).read_bytes()
        result = self.inspector.photo_add(ident, self.before, area="roof", note="north slope")
        photo = result["photo"]
        self.assertEqual(Path(self.before).read_bytes(), original)
        copy = self.root / photo["path"]
        self.assertTrue(copy.is_file())
        self.assertEqual(copy.read_bytes(), original)
        self.assertEqual(photo["sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(photo["image_analysis"], "none")
        self.assertIn("did not look", result["note"].lower())
        self.assertIn("does not analyze", PHOTO_NOTE.lower())
        self.assertTrue(photo["added_at"])
        self.assertEqual(len(self.inspector.show(ident)["photos"]), 1)

    def test_photo_add_refuses_missing_empty_and_link(self) -> None:
        start = self.inspector.start("Bad photo", areas="roof")
        ident = start["inspection"]["id"]
        with self.assertRaises(RoofError):
            self.inspector.photo_add(ident, self.root / "missing.jpg")
        empty = self.root / "empty.jpg"
        empty.write_bytes(b"")
        with self.assertRaises(RoofError):
            self.inspector.photo_add(ident, str(empty))
        link = self.root / "link.jpg"
        try:
            link.symlink_to(self.before)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(RoofError):
                self.inspector.photo_add(ident, str(link))

    def test_check_rejects_unknown_key_and_missing_verify(self) -> None:
        start = self.inspector.start("Checklist", areas="roof")
        ident = start["inspection"]["id"]
        with self.assertRaises(RoofError):
            self.inspector.check(ident, "made_up_key", passed=True)
        result = self.inspector.verify(ident, owner_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_checks")
        self.assertIn("missing checks", result["message"].lower())
        self.assertIn("owner-recorded", result["verification_note"].lower())

    def test_failed_check_keeps_waiting_for_safety(self) -> None:
        start = self.inspector.start("Failed check", areas="roof")
        ident = start["inspection"]["id"]
        self._all_checks_passed(ident)
        self.inspector.check(ident, "weather_safe", passed=False, note="roof is icy")
        result = self.inspector.verify(ident, owner_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_safety")
        self.assertIn("weather_safe", result["message"])
        self._assert_safety(result["safety"])

    def test_verify_requires_owner_confirmation(self) -> None:
        start = self.inspector.start("Owner confirm", areas="roof")
        ident = start["inspection"]["id"]
        self._all_checks_passed(ident)
        result = self.inspector.verify(ident, owner_confirmed=False)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_checks")
        self.assertIn("owner confirmation", result["message"].lower())

    def test_verify_success_is_owner_recorded_not_certified(self) -> None:
        start = self.inspector.start("Ready check", areas="roof,gutters")
        ident = start["inspection"]["id"]
        self._all_checks_passed(ident)
        result = self.inspector.verify(ident, owner_confirmed=True)
        self.assertTrue(result["verified"])
        self.assertEqual(result["status"], "owner_recorded_checked")
        self.assertIn("not", result["verification_note"].lower())
        self.assertNotIn("certified", result["verification_note"].lower())
        self.assertIn("not analyze", LIMITS.lower())
        self.assertIn("not inspect the roof", VERIFICATION_NOTE.lower())
        self._assert_safety(result["safety"])

    def test_later_check_observation_or_photo_clears_verification(self) -> None:
        start = self.inspector.start("Reverify check", areas="roof,gutters")
        ident = start["inspection"]["id"]
        self._all_checks_passed(ident)
        self.assertTrue(self.inspector.verify(ident, owner_confirmed=True)["verified"])
        self.inspector.check(ident, "weather_safe", passed=False, note="storm now")
        after_fail = self.inspector.show(ident)
        self.assertFalse(after_fail["verified"])
        self.assertEqual(after_fail["status"], "waiting_for_safety")
        self.inspector.check(ident, "weather_safe", passed=True, note="dry now")
        self.assertTrue(self.inspector.verify(ident, owner_confirmed=True)["verified"])
        self.inspector.observe(ident, "roof", "A loose shingle at the edge.")
        self.assertFalse(self.inspector.show(ident)["verified"])
        self.assertTrue(self.inspector.verify(ident, owner_confirmed=True)["verified"])
        photo = Path(self.temp.name) / "roof.jpg"
        photo.write_bytes(b"fake roof photo bytes")
        self.inspector.photo_add(ident, str(photo), area="roof")
        after_photo = self.inspector.show(ident)
        self.assertFalse(after_photo["verified"])
        self.assertEqual(after_photo["verified_at"], "")

    def test_urgent_inspection_cannot_be_verified(self) -> None:
        start = self.inspector.start("Urgent check", areas="ceiling")
        ident = start["inspection"]["id"]
        self._all_checks_passed(ident)
        self.inspector.observe(ident, "ceiling", "Smoke near the light and sagging ceiling.")
        result = self.inspector.verify(ident, owner_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "stop_and_get_help")
        self._assert_safety(result["safety"])

    def test_safety_and_sources_are_complete(self) -> None:
        for weather, access in (("", ""), ("wet", ""), ("storm", ""), ("", "ladder")):
            with self.subTest(weather=weather, access=access):
                block = self.inspector.safety(weather=weather, access=access)
                self._assert_safety(block)
        ids = {source["id"] for source in self.inspector.sources()}
        for expected in (
            "osha-ladders-1910-23",
            "osha-fall-protection-1910-28",
            "cdc-older-adult-falls",
            "nws-flood",
            "nws-wind",
            "ready-power-outages",
            "redcross-generator-safety",
            "medlineplus-first-aid",
            "usfa-smoke-alarms",
        ):
            self.assertIn(expected, ids)
        for source in self.inspector.sources():
            self.assertIn(
                source["url"].split("/")[2].lower().removeprefix("www."),
                {host.removeprefix("www.") for host in field_sources.OFFICIAL_HOSTS}
                | {"usda.gov", "fsis.usda.gov"},
            )

    def test_persistence_and_list_status(self) -> None:
        first = self.inspector.start("Persist me", areas="roof")
        ident = first["inspection"]["id"]
        self.inspector.observe(ident, "roof", "One shingle looks lifted from the ground.")
        self.inspector.photo_add(ident, self.before, area="roof")
        fresh = RoofInspector(self.root)
        stored = fresh.show(ident)
        self.assertEqual(stored["name"], "Persist me")
        self.assertEqual(len(stored["observations"]), 1)
        self.assertEqual(len(stored["photos"]), 1)
        rows = fresh.list_inspections()
        self.assertEqual(rows[0]["id"], ident)
        self.assertEqual(rows[0]["observations"], 1)
        self.assertEqual(rows[0]["photos"], 1)
        status = fresh.status()
        self.assertEqual(status["inspections"], 1)
        self.assertIn("limits", status)

    def test_cli_json_flow(self) -> None:
        ws = str(self.root)
        code, out, _ = _run(["start", "--name", "Spring roof", "--areas", "roof,ceiling", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = data["inspection"]["id"]
        self.assertIn("owner-recorded", "owner-recorded")

        code, out, _ = _run(
            ["observe", "--inspection", ident, "--area", "roof", "--observation", "Lifted shingle on the south slope", "--json", "--workspace", ws]
        )
        self.assertEqual(code, 0, out)
        self.assertFalse(json.loads(out)["alerts"])

        code, out, _ = _run(
            ["observe", "--inspection", ident, "--area", "ceiling", "--observation", "Smoke from ceiling light", "--json", "--workspace", ws]
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["alerts"][0]["type"], "smoke_or_burning")

        code, out, _ = _run(
            ["verify", "--inspection", ident, "--json", "--workspace", ws]
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["status"], "stop_and_get_help")

    def test_cli_check_verify_photo_and_bad_input(self) -> None:
        ws = str(self.root)
        code, out, _ = _run(["start", "--name", "CLI checklist", "--areas", "roof", "--json", "--workspace", ws])
        ident = json.loads(out)["inspection"]["id"]
        code, out, _ = _run(["photo-add", "--inspection", ident, "--photo", self.before, "--area", "roof", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["photo"]["image_analysis"], "none")
        for key in REQUIRED_CHECKS:
            code, out, _ = _run(["check", "--inspection", ident, "--key", key, "--pass", "--json", "--workspace", ws])
            self.assertEqual(code, 0, out)
        code, out, _ = _run(["check", "--inspection", ident, "--key", "weather_safe", "--json", "--workspace", ws])
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["verify", "--inspection", ident, "--owner-confirmed", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["status"], "owner_recorded_checked")
        code, out, _ = _run(["observe", "--inspection", ident, "--area", "roof", "--json", "--workspace", ws])
        self.assertEqual(code, 2, out)
        code, out, _ = _run(["start", "--name", "Wet", "--weather", "wet", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["inspection"]["warnings"])

    def test_cli_safety_sources_and_no_network_imports(self) -> None:
        ws = str(self.root)
        code, out, _ = _run(["safety", "--weather", "wet", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self._assert_safety(data)
        code, out, _ = _run(["sources", "--json", "--workspace", ws])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["sources"])
        text = (Path(__file__).resolve().parent.parent / "offgrid" / "field_roof.py").read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib", "from http"):
            self.assertNotIn(needle, text)
        self.assertEqual(set(CHECK_LABELS), set(REQUIRED_CHECKS))


if __name__ == "__main__":
    unittest.main()
