"""Tests for the local weather station brain (offgrid.field_weather)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import field_weather
from offgrid.field_sources import OFFICIAL_HOSTS


def _write_devices(root: Path, *, temp=12.0, humidity=55.0, wind=4.0, rain=0.0, pressure=1012.0) -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "policy": "auto",
        "devices": [
            {
                "name": "station",
                "adapter": "simulator",
                "values": {
                    "temp": temp,
                    "humidity": humidity,
                    "wind": wind,
                    "rain": rain,
                    "pressure": pressure,
                },
                "points": {
                    "temp": {"kind": "sensor", "unit": "C"},
                    "humidity": {"kind": "sensor", "unit": "%"},
                    "wind": {"kind": "sensor", "unit": "mph"},
                    "rain": {"kind": "sensor", "unit": "mm"},
                    "pressure": {"kind": "sensor", "unit": "hPa"},
                },
            }
        ],
    }
    (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid weather")
    field_weather.add_arguments(parser)
    args = parser.parse_args(list(argv)[1:])
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = field_weather.handle_cli(args)
    return code, out.getvalue(), err.getvalue()


class WeatherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _setup(self, **kwargs):
        params = dict(
            device="station",
            temperature_point="temp",
            humidity_point="humidity",
            wind_point="wind",
            rain_point="rain",
            pressure_point="pressure",
            notes="camp above a dry wash",
        )
        params.update(kwargs)
        if not params.get("device"):
            for key in (
                "temperature_point",
                "humidity_point",
                "wind_point",
                "rain_point",
                "pressure_point",
            ):
                params.setdefault(key, "")
                params[key] = kwargs.get(key, "")
        return field_weather.configure(self.root, **params)

    def _cues_by_id(self):
        return {item["id"]: item for item in field_weather.cues(self.root)}

    def test_configure_validation_and_status(self) -> None:
        with self.assertRaises(field_weather.WeatherError):
            field_weather.configure(self.root)
        with self.assertRaises(field_weather.WeatherError):
            field_weather.configure(self.root, device="station")
        with self.assertRaises(field_weather.WeatherError):
            field_weather.configure(self.root, temperature_point="temp")
        with self.assertRaises(field_weather.WeatherError):
            self._setup(wind_warn_mph=-3)
        config = self._setup()
        self.assertEqual(config["device"], "station")
        self.assertIsNone(config["wind_warn_mph"])
        data = field_weather.status(self.root)
        self.assertTrue(data["configured"])
        self.assertIn("simulator", data["hardware_note"])
        text = field_weather.format_status(data)
        self.assertIn("Frost defaults", text)
        self.assertIn("no limit set", text)
        # Manual-only notes are allowed when there are no points.
        other = field_weather.configure(self.root, notes="gate wash on the east side")
        self.assertEqual(other["notes"], "gate wash on the east side")

    def test_manual_record_and_history(self) -> None:
        self._setup()
        with self.assertRaises(field_weather.WeatherError):
            field_weather.record(self.root)
        with self.assertRaises(field_weather.WeatherError):
            field_weather.record(self.root, humidity_pct=150)
        row = field_weather.record(self.root, temp_c=12, humidity_pct=50, pressure_hpa=1010)
        self.assertEqual(row["source"], "manual")
        field_weather.record(self.root, temp_c=10, pressure_hpa=1004)
        rows = field_weather.history(self.root, 10)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["temp_c"], 10.0)
        with self.assertRaises(field_weather.WeatherError):
            field_weather.history(self.root, 0)

    def test_frost_warning_and_freeze_danger_have_full_safety_path(self) -> None:
        self._setup(device="", temperature_point="", notes="arroyo behind camp")
        field_weather.record(self.root, temp_c=4.0)
        warning = self._cues_by_id()["frost-warning"]
        self.assertEqual(warning["level"], "warning")
        field_weather.record(self.root, temp_c=0.0)
        danger = self._cues_by_id()["freeze-danger"]
        self.assertEqual(danger["level"], "critical")
        for cue in (warning, danger):
            for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
                self.assertTrue(str(cue[key]).strip(), key)
            self.assertTrue(cue["sources"])
            if cue["id"] == "frost-warning":
                self.assertIn("conservative default", cue["why"].lower())
            for source in cue["sources"]:
                host = source["url"].split("/")[2]
                self.assertTrue(any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS))

    def test_wind_uses_only_user_limit(self) -> None:
        self._setup(device="", notes="yard", wind_warn_mph=None)
        field_weather.record(self.root, wind_mph=45.0)
        self.assertNotIn("wind-limit", self._cues_by_id())
        self._setup(device="", notes="yard", wind_warn_mph=30.0)
        field_weather.record(self.root, wind_mph=29.0)
        self.assertNotIn("wind-limit", self._cues_by_id())
        field_weather.record(self.root, wind_mph=30.0)
        cue = self._cues_by_id()["wind-limit"]
        self.assertEqual(cue["level"], "warning")
        self.assertIn("no default wind danger line", cue["why"])
        self.assertTrue(cue["sources"])
        self.assertTrue(cue["safe_procedure"].strip())
        self.assertTrue(cue["stop_and_get_help"].strip())

    def test_forecast_is_a_local_trend_estimate(self) -> None:
        self._setup()
        with self.assertRaises(field_weather.WeatherError):
            field_weather.forecast(self.root, window=1)
        empty = field_weather.forecast(self.root)
        self.assertEqual(empty["kind"], "local_trend_estimate")
        self.assertIn("Not enough readings", empty["summary"])
        field_weather.record(self.root, temp_c=10, humidity_pct=40, pressure_hpa=1015)
        field_weather.record(self.root, temp_c=7, humidity_pct=60, pressure_hpa=1008)
        trend = field_weather.forecast(self.root)
        self.assertEqual(trend["temperature_trend"], "falling")
        self.assertEqual(trend["humidity_trend"], "rising")
        self.assertEqual(trend["pressure_trend"], "falling")
        self.assertTrue(trend["rain_expected"])
        self.assertIn("not an official forecast", trend["confidence_note"])
        self.assertIn("local trend", trend["summary"].lower())

    def test_arroyo_watch_after_rain_with_arroyo_note(self) -> None:
        self._setup(device="", temperature_point="", notes="Arroyo runs behind the camp")
        field_weather.record(self.root, temp_c=20, rain_mm=0)
        self.assertNotIn("arroyo-wash-watch", self._cues_by_id())
        field_weather.record(self.root, temp_c=18, rain_mm=4.0)
        cues = self._cues_by_id()
        self.assertIn("rain-recorded", cues)
        watch = cues["arroyo-wash-watch"]
        self.assertEqual(watch["level"], "critical")
        self.assertIn("58 seconds", watch["why"])
        self.assertIn("do not go into the water", watch["stop_and_get_help"].lower())
        ids = {source["id"] for source in watch["sources"]}
        self.assertEqual(ids, {"nws-arroyo", "nws-flood"})

    def test_arroyo_watch_needs_rain_or_rain_trend(self) -> None:
        self._setup(device="", temperature_point="", notes="dry wash east of the tents")
        field_weather.record(self.root, temp_c=22, pressure_hpa=1015, humidity_pct=30)
        field_weather.record(self.root, temp_c=24, pressure_hpa=1015, humidity_pct=30)
        self.assertNotIn("arroyo-wash-watch", self._cues_by_id())

    def test_simulator_sample_and_unknown_points(self) -> None:
        _write_devices(self.root, temp=3.0, humidity=80.0, wind=12.0, rain=0.0, pressure=1002.0)
        self._setup(wind_warn_mph=10.0)
        row = field_weather.sample(self.root)
        self.assertEqual(row["source"], "sensor")
        self.assertEqual(row["temp_c"], 3.0)
        self.assertIsNone(row["rain_mm"] if row["rain_mm"] is None else None)
        cues = self._cues_by_id()
        self.assertIn("frost-warning", cues)
        self.assertIn("wind-limit", cues)
        status = field_weather.status(self.root)
        self.assertEqual(status["samples"], 1)
        self.assertEqual(status["latest"]["temp_c"], 3.0)

    def test_sample_requires_device_and_answering_point(self) -> None:
        field_weather.configure(self.root, notes="no device")
        with self.assertRaises(field_weather.WeatherError):
            field_weather.sample(self.root)
        _write_devices(self.root)
        self._setup()
        (self.root / ".offgrid" / "devices.json").write_text(
            json.dumps({"policy": "auto", "devices": []}), encoding="utf-8"
        )
        with self.assertRaises(field_weather.WeatherError):
            field_weather.sample(self.root)

    def test_all_cues_use_official_sources(self) -> None:
        self._setup(wind_warn_mph=10.0)
        field_weather.record(
            self.root,
            temp_c=0.0,
            wind_mph=15.0,
            rain_mm=3.0,
            humidity_pct=90.0,
            pressure_hpa=1000.0,
        )
        items = field_weather.cues(self.root)
        self.assertGreaterEqual(len(items), 4)
        for cue in items:
            for key in ("why", "recognize", "safe_procedure", "stop_and_get_help"):
                self.assertTrue(str(cue[key]).strip())
            self.assertTrue(cue["sources"])
            for source in cue["sources"]:
                host = source["url"].split("/")[2]
                self.assertTrue(any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS))
        self.assertEqual({row["id"] for row in field_weather.sources()}, set(field_weather.SOURCE_IDS))

    def test_cli_flow(self) -> None:
        code, out, _ = _run(
            [
                "weather",
                "setup",
                "--workspace",
                str(self.root),
                "--note",
                "wash behind camp",
                "--wind-warn-mph",
                "25",
                "--json",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["wind_warn_mph"], 25.0)
        code, out, _ = _run(
            ["weather", "record", "--workspace", str(self.root), "--temp-c", "1", "--json"]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["weather", "alerts", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertTrue(any(cue["id"] == "freeze-danger" for cue in data["cues"]))
        code, out, _ = _run(
            ["weather", "record", "--workspace", str(self.root), "--temp-c", "20", "--rain-mm", "2"]
        )
        self.assertEqual(code, 0, out)
        code, out, _ = _run(["weather", "alerts", "--workspace", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("Arroyo or wash watch", out)
        code, out, _ = _run(["weather", "status", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["samples"], 2)
        code, out, _ = _run(["weather", "sources", "--workspace", str(self.root), "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["sources"])
        code, out, _ = _run(["weather", "sample", "--workspace", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("no weather device", out.lower())

    def test_no_network_imports_in_module(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "offgrid" / "field_weather.py").read_text(
            encoding="utf-8"
        )
        for forbidden in ("import socket", "import urllib", "import http", "import requests", "urlopen"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
