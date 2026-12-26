"""Tests for the heat and cold survival coach (offgrid.field_survival)."""

from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from pathlib import Path

from offgrid import field_sources, field_survival


def _run(args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_survival.handle_cli(args)
    return code, out.getvalue()


class SurvivalTests(unittest.TestCase):
    def _assert_complete(self, alert):
        for key in ("id", "level", "title", "why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(alert.get(key), key)
        self.assertTrue(alert["sources"], alert["id"])
        for source in alert["sources"]:
            self.assertTrue(source["url"].startswith("https://"), source)
            host = source["url"].split("/")[2].lower()
            self.assertTrue(
                any(host == h or host.endswith("." + h) for h in field_sources.OFFICIAL_HOSTS),
                host,
            )

    def test_heat_index_matches_nws_example(self):
        self.assertAlmostEqual(field_survival.heat_index_f(96, 65), 121.0, delta=1.5)

    def test_heat_risk_bands(self):
        notice = field_survival.assess(temp_f=82, humidity_pct=40)
        self.assertEqual(notice["level"], "notice")
        self.assertEqual(notice["alerts"][0]["title"], "Very warm")
        warning = field_survival.assess(temp_f=96, humidity_pct=65)
        self.assertEqual(warning["level"], "critical")
        self.assertEqual(warning["alerts"][0]["id"], "heat-band")
        hot = field_survival.assess(temp_f=90, humidity_pct=70)
        self.assertIn(hot["level"], ("warning", "critical"))
        very_hot = field_survival.assess(temp_f=105, humidity_pct=40)
        self.assertIn(very_hot["level"], ("warning", "critical"))
        self.assertEqual(very_hot["heat"]["band"], "105-130 F")
        extreme = field_survival.assess(temp_f=135, humidity_pct=40)
        self.assertEqual(extreme["level"], "critical")
        self.assertEqual(extreme["heat"]["band"], "130 F or higher")
        levels = {result["level"] for result in (notice, hot, very_hot, extreme)}
        self.assertTrue(levels.issubset({"notice", "warning", "critical"}))

    def test_heat_index_unknown_without_humidity(self):
        result = field_survival.assess(temp_f=100)
        self.assertFalse(result["heat"]["applicable"])
        self.assertIsNone(result["heat"]["value_f"])
        self.assertIn("unknown", result["heat"]["note"].lower())
        self.assertFalse(any(alert["id"] == "heat-band" for alert in result["alerts"]))

    def test_wind_chill_matches_nws_example_and_30_minute_band(self):
        self.assertAlmostEqual(field_survival.wind_chill_f(0, 15), -19.0, delta=1.0)
        result = field_survival.assess(temp_f=0, wind_mph=15)
        alert = result["alerts"][0]
        self.assertEqual(alert["id"], "cold-band")
        self.assertEqual(alert["level"], "warning")
        self.assertIn("30 minutes", alert["title"])
        self.assertTrue(result["cold"]["applicable"])

    def test_wind_chill_critical_ten_minute_band(self):
        result = field_survival.assess(temp_f=-25, wind_mph=20)
        alert = result["alerts"][0]
        self.assertEqual(alert["id"], "cold-band")
        self.assertEqual(alert["level"], "critical")
        self.assertIn("10 minutes", alert["title"])
        very_cold = field_survival.assess(temp_f=-40, wind_mph=25)
        self.assertEqual(very_cold["alerts"][0]["level"], "critical")
        self.assertIn("5 minutes", very_cold["alerts"][0]["title"])

    def test_freeze_notice_without_wind_and_no_invented_index(self):
        result = field_survival.assess(temp_f=25)
        self.assertFalse(result["cold"]["applicable"])
        self.assertIn("unknown", result["cold"]["note"].lower())
        self.assertEqual(result["level"], "notice")
        self.assertTrue(any(alert["id"] == "cold-band" for alert in result["alerts"]))

    def test_no_alerts_mild_weather(self):
        result = field_survival.assess(temp_f=70)
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["alerts"], [])

    def test_hypothermia_body_temperature(self):
        result = field_survival.assess(temp_f=40, body_temp_c=34.0)
        alert = next(a for a in result["alerts"] if a["id"] == "hypothermia")
        self.assertEqual(alert["level"], "critical")
        self.assertIn("95 F", alert["why"])
        self.assertIn("emergency", alert["stop_and_get_help"].lower())
        self._assert_complete(alert)

    def test_indoor_fuel_heater_is_critical_co(self):
        result = field_survival.assess(temp_f=45, indoor_fuel_heater=True)
        alert = next(a for a in result["alerts"] if a["id"] == "co")
        self.assertEqual(alert["level"], "critical")
        self.assertIn("invisible", alert["why"].lower())
        self._assert_complete(alert)

    def test_wet_cold_notice_and_complete_alerts(self):
        result = field_survival.assess(temp_f=35, wet=True, indoor_fuel_heater=True, body_temp_c=34.0)
        ids = {alert["id"] for alert in result["alerts"]}
        self.assertIn("wet-cold", ids)
        self.assertIn("hypothermia", ids)
        self.assertIn("co", ids)
        for alert in result["alerts"]:
            self._assert_complete(alert)
            self.assertTrue(alert["safe_procedure"])
        self.assertTrue(result["sources"])
        self.assertIn("not medical advice", result["note"].lower())

    def test_heat_only_and_cold_only_filters(self):
        code, out = _run(
            SimpleNamespace(
                action="heat", temp_f=0, temp_c=None, humidity=None, wind_mph=15,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=True,
            )
        )
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["alerts"], [])
        self.assertEqual(data["level"], "none")
        code, out = _run(
            SimpleNamespace(
                action="cold", temp_f=0, temp_c=None, humidity=None, wind_mph=15,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=True,
            )
        )
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertTrue(data["alerts"])

    def test_cli_flow_exit_codes(self):
        code, out = _run(
            SimpleNamespace(
                action="assess", temp_f=96, temp_c=None, humidity=65, wind_mph=None,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=True,
            )
        )
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["level"], "critical")
        code, out = _run(
            SimpleNamespace(
                action="assess", temp_f=70, temp_c=None, humidity=50, wind_mph=None,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=False,
            )
        )
        self.assertEqual(code, 0)
        self.assertIn("No heat or cold warning", out)
        code, out = _run(
            SimpleNamespace(
                action="assess", temp_f=None, temp_c=None, humidity=None, wind_mph=None,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=True,
            )
        )
        self.assertEqual(code, 2)
        code, out = _run(
            SimpleNamespace(
                action="sources", temp_f=None, temp_c=None, humidity=None, wind_mph=None,
                body_temp_c=None, indoor_fuel_heater=False, wet=False, json=True,
            )
        )
        self.assertEqual(code, 0)
        self.assertIn("NWS", out)

    def test_parser_and_no_network_imports(self):
        parser = argparse.ArgumentParser()
        field_survival.add_arguments(parser)
        args = parser.parse_args(["assess", "--temp-f", "96", "--humidity", "65", "--json"])
        self.assertEqual(args.action, "assess")
        self.assertTrue(args.json)
        source = Path(field_survival.__file__).read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib"):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
