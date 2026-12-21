"""Tests for the livestock and pet guardian (offgrid.field_livestock)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_livestock, field_log
from offgrid.field_livestock import LivestockError, LivestockGuardian


OFFICIAL_HOSTS = (
    "cdc.gov",
    "weather.gov",
    "ready.gov",
    "osha.gov",
    "epa.gov",
    "usda.gov",
)


def _official(url: str) -> bool:
    return any(f"//{host}" in url or f"//www.{host}" in url or f".{host}" in url for host in OFFICIAL_HOSTS)


def _complete_alert(alert: dict) -> None:
    for key in (
        "id",
        "level",
        "title",
        "pasture",
        "why",
        "recognize",
        "safe_procedure",
        "stop_and_get_help",
        "sources",
    ):
        if key not in alert:
            raise AssertionError(f"missing {key}")
    for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "title"):
        if not str(alert[key]).strip():
            raise AssertionError(f"empty {key}")
    if not alert["sources"]:
        raise AssertionError("missing sources")
    for source in alert["sources"]:
        if not _official(source.get("url", "")):
            raise AssertionError(f"source is not official: {source}")


class LivestockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.guardian = LivestockGuardian(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_setup_validation_and_update(self) -> None:
        with self.assertRaises(LivestockError):
            self.guardian.setup_pasture("")
        with self.assertRaises(LivestockError):
            self.guardian.setup_pasture("north", trough_low_pct=120)
        with self.assertRaises(LivestockError):
            self.guardian.setup_pasture("north", heat_watch_c=True)
        record = self.guardian.setup_pasture("North Pasture", notes="goats")
        self.assertEqual(record["name"], "north-pasture")
        self.assertIsNone(record["trough_low_pct"])
        self.assertIsNone(record["heat_watch_c"])
        updated = self.guardian.setup_pasture(
            "north-pasture", trough_low_pct=20, heat_watch_c=32.0
        )
        self.assertEqual(updated["trough_low_pct"], 20.0)
        self.assertEqual(updated["heat_watch_c"], 32.0)
        self.assertEqual(updated["notes"], "goats")
        # A new instance reads the saved state back.
        self.assertEqual(
            len(LivestockGuardian(self.root).list_pastures()), 1
        )

    def test_unknown_pasture_is_plain(self) -> None:
        with self.assertRaises(LivestockError) as ctx:
            self.guardian.set_fence("missing", "closed")
        self.assertIn("no pasture named 'missing'", str(ctx.exception))

    def test_fence_breach_is_critical_and_logged(self) -> None:
        self.guardian.setup_pasture("north")
        result = self.guardian.check()
        self.assertEqual(result["level"], "none")
        self.guardian.set_fence("north", "breach", note="gate down")
        result = self.guardian.check()
        self.assertEqual(result["level"], "critical")
        self.assertEqual([a["id"] for a in result["alerts"]], ["fence-breach"])
        alert = result["alerts"][0]
        _complete_alert(alert)
        self.assertIn("road", alert["why"])
        self.assertIn("emergency", alert["stop_and_get_help"].lower())
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Fence breach at north", titles)
        # Closed again clears the alert.
        self.guardian.set_fence("north", "closed")
        self.assertEqual(self.guardian.check()["level"], "none")

    def test_trough_has_no_default_low_threshold(self) -> None:
        self.guardian.setup_pasture("north")
        self.guardian.set_trough("north", 12)
        result = self.guardian.check()
        self.assertEqual(result["level"], "notice")
        self.assertEqual([a["id"] for a in result["alerts"]], ["trough-level"])
        _complete_alert(result["alerts"][0])
        self.assertIn("no low level is set", result["alerts"][0]["title"].lower())
        # Setting the owner's low level now makes a low reading a warning.
        self.guardian.setup_pasture("north", trough_low_pct=20)
        result = self.guardian.check()
        self.assertEqual(result["level"], "warning")
        self.assertEqual([a["id"] for a in result["alerts"]], ["trough-low"])
        _complete_alert(result["alerts"][0])
        # At the threshold still warns; above it clears.
        self.guardian.set_trough("north", 20)
        self.assertEqual(self.guardian.check()["level"], "warning")
        self.guardian.set_trough("north", 35)
        self.assertEqual(self.guardian.check()["level"], "none")

    def test_trough_validation(self) -> None:
        self.guardian.setup_pasture("north")
        with self.assertRaises(LivestockError):
            self.guardian.set_trough("north", 101)
        with self.assertRaises(LivestockError):
            self.guardian.set_trough("north", None)

    def test_movement_change_warns_and_normal_clears(self) -> None:
        self.guardian.setup_pasture("north")
        self.guardian.set_movement("north", "normal")
        self.assertEqual(self.guardian.check()["level"], "none")
        for level in ("low", "high", "none"):
            with self.subTest(level=level):
                self.guardian.set_movement("north", level)
                result = self.guardian.check()
                self.assertEqual(result["level"], "warning")
                alert = result["alerts"][0]
                _complete_alert(alert)
                self.assertEqual(alert["id"], "movement-change")
        with self.assertRaises(LivestockError):
            self.guardian.set_movement("north", "sleepy")

    def test_heat_signs_raise_alert_whatever_the_temperature(self) -> None:
        self.guardian.setup_pasture("north")
        self.guardian.log_heat_sign("north", animal="doe 4", panting=True)
        result = self.guardian.check()
        self.assertEqual(result["level"], "warning")
        alert = result["alerts"][0]
        self.assertEqual(alert["id"], "heat-stress")
        _complete_alert(alert)
        self.assertIn("veterinarian", alert["stop_and_get_help"].lower())
        # Weakness or collapse is critical even with no temperature reading.
        self.guardian.log_heat_sign("north", animal="doe 4", weakness=True)
        result = self.guardian.check()
        self.assertEqual(result["level"], "critical")
        _complete_alert(result["alerts"][0])
        self.guardian.log_heat_sign("north", animal="doe 4", collapse=True)
        result = self.guardian.check()
        self.assertEqual(result["level"], "critical")
        self.assertIn("collapse", result["alerts"][0]["signs"])

    def test_hot_weather_watch_needs_owner_temperature(self) -> None:
        self.guardian.setup_pasture("north")
        # A high reading alone does not trigger a watch when no limit is set.
        self.guardian.log_heat_sign("north", temp_c=42.0)
        self.assertEqual(self.guardian.check()["level"], "none")
        self.guardian.setup_pasture("north", heat_watch_c=35.0)
        result = self.guardian.check()
        self.assertEqual(result["level"], "warning")
        ids = [a["id"] for a in result["alerts"]]
        self.assertIn("hot-weather-watch", ids)
        for alert in result["alerts"]:
            _complete_alert(alert)
        # Below the owner's limit is clear.
        self.guardian.log_heat_sign("north", temp_c=30.0)
        self.assertEqual(self.guardian.check()["level"], "none")

    def test_heat_validation(self) -> None:
        self.guardian.setup_pasture("north")
        with self.assertRaises(LivestockError):
            self.guardian.log_heat_sign("north", temp_c="hot")
        with self.assertRaises(LivestockError):
            self.guardian.log_heat_sign("north", temp_c=100)

    def test_coyote_patterns_are_a_note_summary_not_a_forecast(self) -> None:
        self.guardian.setup_pasture("north")
        self.guardian.setup_pasture("south")
        self.guardian.log_coyote("north", time="02:15", note="pair near coop")
        self.guardian.log_coyote("north", time="23:40", note="howling")
        self.guardian.log_coyote("south", time="07:10", note="crossing track")
        self.guardian.log_coyote("south", time="14:00", note="by water")
        self.guardian.log_coyote("south", time="18:30", note="dusk")
        with self.assertRaises(LivestockError):
            self.guardian.log_coyote("north", time="25:00")
        data = self.guardian.coyote_patterns()
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["by_band"]["night"], 2)
        self.assertEqual(data["by_band"]["dawn"], 1)
        self.assertEqual(data["by_band"]["day"], 1)
        self.assertEqual(data["by_band"]["dusk"], 1)
        self.assertEqual(data["by_pasture"], {"north": 2, "south": 3})
        self.assertIn("not a forecast", data["summary"].lower())
        self.assertIn("not a forecast", data["note"].lower())
        advice = data["advice"]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
            self.assertTrue(str(advice[key]).strip())
        self.assertTrue(advice["sources"])
        for source in data["sources"]:
            self.assertTrue(_official(source["url"]))

    def test_empty_check_and_status(self) -> None:
        result = self.guardian.check()
        self.assertEqual(result["level"], "none")
        self.assertIn("No pastures", result["message"])
        status = self.guardian.status()
        self.assertFalse(status["configured"])
        self.assertEqual(status["count"], 0)

    def test_sources_are_official_and_complete(self) -> None:
        rows = self.guardian.sources()
        ids = {row["id"] for row in rows}
        self.assertEqual(
            ids, {"cdc-heat-pets", "nws-heat", "ready-animals", "ready-plan"}
        )
        for row in rows:
            self.assertTrue(_official(row["url"]), row["url"])
            self.assertTrue(row["publisher"].strip())
            self.assertTrue(row["title"].strip())
            self.assertTrue(row["supports"].strip())

    def test_source_file_has_no_network_imports(self) -> None:
        source = (
            Path(__file__).resolve().parents[1]
            / "offgrid"
            / "field_livestock.py"
        ).read_text(encoding="utf-8")
        for needle in ("import socket", "import urllib", "import requests", "http.client"):
            self.assertNotIn(needle, source)


class LivestockCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _args(self, **kwargs):
        parser = argparse.ArgumentParser()
        field_livestock.add_arguments(parser)
        action = kwargs.pop("action", None)
        name = kwargs.pop("name", None)
        argv = []
        if action:
            argv.append(str(action))
        if name:
            argv.append(str(name))
        argv.extend(["--workspace", str(self.root)])
        if kwargs.pop("json", False):
            argv.append("--json")
        for key, value in kwargs.items():
            flag = "--status" if key == "fence_status" else "--" + key.replace("_", "-")
            if value is True:
                argv.append(flag)
            elif value is not None:
                argv.extend([flag, str(value)])
        return parser.parse_args(argv)

    def _run(self, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = field_livestock.handle_cli(self._args(**kwargs))
        return code, out.getvalue(), err.getvalue()

    def test_cli_flow_and_exit_codes(self) -> None:
        code, out, _ = self._run(action="setup", name="north", trough_low_pct=20, heat_watch_c=35)
        self.assertEqual(code, 0, out)
        self.assertIn("north", out)
        code, out, _ = self._run(action="check", json=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["level"], "none")
        code, out, _ = self._run(action="fence", name="north", fence_status="breach", json=True)
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertEqual(data["level"], "critical")
        self.assertEqual(data["alerts"][0]["id"], "fence-breach")
        code, out, _ = self._run(action="fence", name="north", fence_status="closed")
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(action="trough", name="north", level_pct=10, json=True)
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["alerts"][0]["id"], "trough-low")
        code, out, _ = self._run(action="heat", name="north", animal="doe", panting=True, json=True)
        self.assertEqual(code, 1, out)
        self.assertIn("heat-stress", json.dumps(json.loads(out)["alerts"]))
        code, out, _ = self._run(action="movement", name="north", movement="low", json=True)
        self.assertEqual(code, 1, out)
        code, out, _ = self._run(action="coyote", name="north", time="02:30", note="pair")
        self.assertEqual(code, 0, out)
        code, out, _ = self._run(action="patterns", json=True)
        self.assertEqual(code, 0, out)
        patterns = json.loads(out)
        self.assertEqual(patterns["total"], 1)
        self.assertEqual(patterns["by_band"]["night"], 1)
        self.assertIn("not a forecast", patterns["note"].lower())
        code, out, _ = self._run(action="status", json=True)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["configured"])
        code, out, _ = self._run(action="sources")
        self.assertEqual(code, 0, out)
        self.assertIn("weather.gov", out)
        self.assertIn("ready.gov", out)

    def test_cli_requires_name_and_values(self) -> None:
        code, out, _ = self._run(action="setup")
        self.assertEqual(code, 2)
        self.assertIn("pasture", out.lower())
        code, out, _ = self._run(action="fence", name="north")
        self.assertEqual(code, 2)
        self.assertIn("--status", out)
        code, out, _ = self._run(action="trough", name="north")
        self.assertEqual(code, 2)
        code, out, _ = self._run(action="movement", name="north")
        self.assertEqual(code, 2)
        # A missing pasture name is a plain error, never a traceback.
        code, out, _ = self._run(action="fence", name="ghost", fence_status="breach")
        self.assertEqual(code, 2)
        self.assertIn("no pasture named", out)

    def test_cli_heat_entry_without_signs_is_fine(self) -> None:
        self._run(action="setup", name="north")
        code, out, _ = self._run(action="heat", name="north", json=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["level"], "none")

    def test_parser_help(self) -> None:
        parser = argparse.ArgumentParser()
        field_livestock.add_arguments(parser)
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                parser.parse_args(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
