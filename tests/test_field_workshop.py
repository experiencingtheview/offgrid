"""Tests for the workshop safety spotter (offgrid.field_workshop)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_log, field_workshop
from offgrid.field_sources import OFFICIAL_HOSTS


def _safe_view(**overrides):
    view = {
        "rotating_tool": True,
        "tool_name": "table saw",
        "eye_protection": "yes",
        "loose_clothing": False,
        "loose_hair": False,
        "jewelry": False,
        "gloves": False,
        "guard": "fitted",
        "power": "off",
        "solvent": "none",
        "heat_source": False,
        "ventilation": "yes",
    }
    view.update(overrides)
    return view


def _warning(result, warning_id):
    for item in result["warnings"]:
        if item["id"] == warning_id:
            return item
    raise AssertionError(f"missing warning {warning_id}: {[w['id'] for w in result['warnings']]}")


def _run_cli(argv):
    parser = argparse.ArgumentParser()
    field_workshop.add_arguments(parser)
    args = parser.parse_args(argv)
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_workshop.handle_cli(args)
    return code, out.getvalue()


class WorkshopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_safe_view_is_all_clear(self) -> None:
        result = field_workshop.evaluate(_safe_view())
        self.assertTrue(result["safe_to_start"])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["unknowns"], [])
        self.assertIn("vision model", result["note"])

    def test_missing_eye_protection_is_critical_and_complete(self) -> None:
        result = field_workshop.evaluate(_safe_view(eye_protection="no"))
        self.assertFalse(result["safe_to_start"])
        warning = _warning(result, "eye-protection")
        self.assertEqual(warning["level"], "critical")
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "title"):
            self.assertTrue(str(warning[key]).strip(), key)
        self.assertTrue(warning["safe_setup"])
        self.assertIn("OSHA", " ".join(s["publisher"] for s in warning["sources"]))
        self.assertTrue(any("1910.133" in s["title"] for s in warning["sources"]))
        self.assertIn("eye", warning["why"].lower())

    def test_unknown_eye_protection_is_not_all_clear(self) -> None:
        result = field_workshop.evaluate(_safe_view(eye_protection="unknown"))
        self.assertFalse(result["safe_to_start"])
        warning = _warning(result, "eye-protection")
        self.assertIn("could not be confirmed", warning["title"].lower())
        self.assertTrue(any("eye protection is unknown" in item for item in result["unknowns"]))

    def test_loose_clothing_hair_and_jewelry_warn(self) -> None:
        result = field_workshop.evaluate(
            _safe_view(loose_clothing=True, loose_hair=True, jewelry=True, gloves=True)
        )
        self.assertFalse(result["safe_to_start"])
        warning = _warning(result, "loose-clothing")
        self.assertEqual(warning["level"], "critical")
        self.assertIn("loose clothing", warning["recognize"])
        self.assertIn("untied long hair", warning["recognize"])
        self.assertIn("jewelry", warning["recognize"])
        self.assertIn("gloves", warning["recognize"])
        self.assertIn("catch", warning["why"].lower())
        self.assertIn("tie", " ".join(warning["safe_setup"]).lower())
        self.assertTrue(any("1910.212" in s["title"] for s in warning["sources"]))
        self.assertIn("shut off", warning["stop_and_get_help"].lower())

    def test_solvent_near_heat_is_critical(self) -> None:
        result = field_workshop.evaluate(_safe_view(rotating_tool=False, solvent="near-heat", heat_source=True, ventilation="yes"))
        warning = _warning(result, "solvent-near-heat")
        self.assertEqual(warning["level"], "critical")
        self.assertIn("vapor", warning["why"].lower())
        self.assertTrue(any("1910.106" in s["title"] for s in warning["sources"]))
        self.assertIn("get out", warning["stop_and_get_help"].lower())
        self.assertFalse(result["safe_to_start"])

    def test_heat_source_with_solvent_but_not_none_warns(self) -> None:
        result = field_workshop.evaluate(_safe_view(rotating_tool=False, solvent="safe", heat_source=True, ventilation="yes"))
        _warning(result, "solvent-near-heat")
        self.assertFalse(result["safe_to_start"])

    def test_solvent_needs_ventilation(self) -> None:
        result = field_workshop.evaluate(_safe_view(rotating_tool=False, solvent="near-heat", ventilation="no"))
        warning = _warning(result, "solvent-ventilation")
        self.assertEqual(warning["level"], "warning")
        self.assertIn("vent", " ".join(warning["safe_setup"]).lower())
        self.assertFalse(result["safe_to_start"])

    def test_missing_guard_is_critical_and_unknown_guard_warns(self) -> None:
        missing = field_workshop.evaluate(_safe_view(guard="missing"))
        warning = _warning(missing, "machine-guard")
        self.assertEqual(warning["level"], "critical")
        self.assertTrue(any("1910.212" in s["title"] for s in warning["sources"]))
        self.assertFalse(missing["safe_to_start"])
        unknown = field_workshop.evaluate(_safe_view(guard="unknown"))
        self.assertFalse(unknown["safe_to_start"])
        unknown_warning = _warning(unknown, "machine-guard-unknown")
        self.assertEqual(unknown_warning["level"], "warning")
        self.assertTrue(any("guard" in item for item in unknown["unknowns"]))

    def test_power_on_with_a_hazard_asks_for_lockout(self) -> None:
        result = field_workshop.evaluate(_safe_view(power="on", eye_protection="no"))
        warning = _warning(result, "power-lockout")
        self.assertEqual(warning["level"], "warning")
        self.assertIn("lock", " ".join(warning["safe_setup"]).lower())
        self.assertTrue(any("1910.147" in s["title"] for s in warning["sources"]))

    def test_non_rotating_clean_scene_is_safe(self) -> None:
        result = field_workshop.evaluate(
            {"rotating_tool": False, "solvent": "none", "eye_protection": "no"}
        )
        self.assertTrue(result["safe_to_start"])
        self.assertEqual(result["warnings"], [])

    def test_bad_view_input_raises(self) -> None:
        with self.assertRaises(field_workshop.WorkshopError):
            field_workshop.evaluate("not a mapping")
        with self.assertRaises(field_workshop.WorkshopError):
            field_workshop.evaluate(None)

    def test_camera_without_detector_is_unknown_not_all_clear(self) -> None:
        spotter = field_workshop.Spotter(self.root)
        result = spotter.check_camera("frame-001")
        self.assertFalse(result["ok"])
        self.assertTrue(result["unknown"])
        self.assertIsNone(result["safe_to_start"])
        self.assertIn("No local detector", result["message"])
        self.assertIn("not analyze camera images", result["message"])
        self.assertNotIn("SAFE TO START", field_workshop.format_result(result))

    def test_injected_local_detector_runs_and_logs(self) -> None:
        calls = []

        def detector(frame):
            calls.append(frame)
            return _safe_view(eye_protection="no")

        spotter = field_workshop.Spotter(self.root, detector=detector)
        result = spotter.check_camera("frame-002")
        self.assertEqual(calls, ["frame-002"])
        self.assertTrue(result["ok"])
        self.assertFalse(result["safe_to_start"])
        _warning(result, "eye-protection")
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Missing eye protection at a rotating tool", titles)

    def test_broken_detector_is_unknown(self) -> None:
        def detector(_frame):
            raise RuntimeError("camera unplugged")

        spotter = field_workshop.Spotter(self.root, detector=detector)
        result = spotter.check_camera("frame-003")
        self.assertFalse(result["ok"])
        self.assertTrue(result["unknown"])
        self.assertIsNone(result["safe_to_start"])
        self.assertIn("camera unplugged", result["message"])

    def test_safe_setup_and_sources_are_complete(self) -> None:
        data = field_workshop.safe_setup()
        self.assertTrue(data["steps"])
        self.assertTrue(data["stop_and_get_help"])
        self.assertTrue(data["sources"])
        result = field_workshop.evaluate(_safe_view(eye_protection="no"))
        for source in result["sources"]:
            self.assertTrue(source["url"].startswith("https://"))
            host = source["url"].split("/")[2]
            self.assertTrue(any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS), host)
            for key in ("publisher", "title", "url", "supports"):
                self.assertTrue(source[key].strip(), key)

    def test_format_result_shows_why_and_safe_path(self) -> None:
        result = field_workshop.evaluate(_safe_view(eye_protection="no"))
        text = field_workshop.format_result(result)
        self.assertIn("DO NOT START", text)
        self.assertIn("Why:", text)
        self.assertIn("Recognize:", text)
        self.assertIn("Safe setup:", text)
        self.assertIn("Safe procedure:", text)
        self.assertIn("Get help:", text)
        self.assertIn("osha.gov", text)

    def test_cli_check_missing_eye_protection_exits_one(self) -> None:
        code, out = _run_cli([
            "check", "--workspace", str(self.root), "--tool", "grinder",
            "--rotating-tool", "on", "--eye-protection", "no", "--guard", "fitted",
            "--solvent", "none", "--ventilation", "yes",
        ])
        self.assertEqual(code, 1)
        self.assertIn("Missing eye protection", out)
        self.assertIn("Why:", out)
        self.assertIn("Get help:", out)
        self.assertNotIn("Traceback", out)

    def test_cli_check_safe_view_exits_zero_and_json(self) -> None:
        code, out = _run_cli([
            "check", "--workspace", str(self.root), "--tool", "table-saw",
            "--rotating-tool", "on", "--eye-protection", "yes", "--guard", "fitted",
            "--loose-clothing", "off", "--loose-hair", "off", "--jewelry", "off",
            "--gloves", "off", "--power", "off", "--solvent", "none",
            "--heat-source", "off", "--ventilation", "yes", "--json",
        ])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["safe_to_start"])
        self.assertEqual(data["warnings"], [])

    def test_cli_setup_camera_and_sources(self) -> None:
        code, out = _run_cli(["setup", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(data["steps"])
        self.assertTrue(any("1910.133" in s["title"] for s in data["sources"]))
        code, out = _run_cli(["camera", "--frame", "cam0.jpg", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertTrue(data["unknown"])
        self.assertIsNone(data["safe_to_start"])
        code, out = _run_cli(["sources", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["sources"])
        code, out = _run_cli(["camera"])
        self.assertEqual(code, 2)
        self.assertIn("--frame", out)

    def test_module_has_no_network_imports(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "offgrid" / "field_workshop.py").read_text(encoding="utf-8")
        for needle in ("import socket", "import urllib", "import requests", "http.client", "urllib.request"):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
