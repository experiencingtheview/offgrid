"""Shared house armed state, web dashboard readings, history and Stage 3 web UI."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from offgrid import house_dashboard, house_state
from offgrid.control_route_policy import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from tests.test_control_followups import FollowupCase, _get, _post

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_DIR = REPO_ROOT / "offgrid" / "web" / "control"
SCOUT_DIR = REPO_ROOT / "offgrid" / "web" / "assets" / "characters" / "scout"


def _simulator_registry() -> dict:
    return {
        "devices": [
            {
                "name": "house",
                "adapter": "simulator",
                "values": {
                    "solar_power": 3200,
                    "house_load": 1.5,
                    "battery_voltage": 12.8,
                    "battery_charge": 87,
                    "tank_level": 100,
                    "water_use": 12,
                    "indoor_temperature": 70,
                    "outdoor_temperature": 45,
                    "propane_level": 60,
                },
                "points": [
                    {"name": "solar_power", "kind": "sensor", "unit": "W", "description": "Solar PV power"},
                    {"name": "house_load", "kind": "sensor", "unit": "kW", "description": "House load power"},
                    {"name": "battery_voltage", "kind": "sensor", "unit": "V", "description": "Battery voltage"},
                    {"name": "battery_charge", "kind": "sensor", "unit": "%", "description": "Battery charge"},
                    {"name": "tank_level", "kind": "sensor", "unit": "L", "description": "Water tank level"},
                    {"name": "water_use", "kind": "sensor", "unit": "gal", "description": "Water use"},
                    {"name": "indoor_temperature", "kind": "sensor", "unit": "°F", "description": "Indoor temperature"},
                    {"name": "outdoor_temperature", "kind": "sensor", "unit": "°F", "description": "Outdoor temperature"},
                    {"name": "propane_level", "kind": "sensor", "unit": "%", "description": "Propane level"},
                ],
            }
        ]
    }


class HouseStateSharedTests(FollowupCase):
    def test_house_armed_routes_share_state_and_web_markers(self) -> None:
        self.assertIn("/api/house", ALLOWED_GET_PATHS)
        self.assertIn("/api/house/dashboard", ALLOWED_GET_PATHS)
        self.assertIn("/api/house/armed", ALLOWED_POST_PATHS)

        status, data = _get(self.app, "/api/house")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertFalse(data["armed"])
        self.assertEqual(data["label"], "Disarmed")

        status, data = _post(self.app, "/api/house/armed", {"armed": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(data["armed"])
        self.assertEqual(data["label"], "Armed")
        self.assertEqual(data["changed_by"], "command_center")
        path = house_state.state_path(self.root)
        self.assertTrue(path.is_file())
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertTrue(raw["armed"])
        self.assertEqual(raw["changed_by"], "command_center")

        for bad in ({}, {"armed": "yes"}, {"armed": 1}, {"armed": True, "extra": 1}):
            with self.subTest(body=bad):
                status, data = _post(self.app, "/api/house/armed", bad)
                self.assertEqual(status, 400, (bad, data))
                self.assertFalse(data.get("ok"))
        self.assertTrue(house_state.read_state(self.root)["armed"])

        # A phone-side write is visible in the Command Center.
        house_state.set_armed(self.root, False, source="phone")
        status, data = _get(self.app, "/api/house")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["armed"])
        self.assertEqual(data["label"], "Disarmed")
        self.assertEqual(data["changed_by"], "phone")

        html = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        for marker in (
            'id="house-armed-pill"',
            'id="overview-armed-state"',
            'id="overview-arm"',
            'id="overview-disarm"',
            'id="security-armed-state"',
            'id="security-arm"',
            'id="security-disarm"',
            "data-armed-state",
            'data-house-armed="true"',
            'data-house-armed="false"',
            'id="overview-house-card"',
            'id="security-armed-box"',
        ):
            self.assertIn(marker, html)
        script = (CONTROL_DIR / "control.js").read_text(encoding="utf-8")
        for marker in (
            "const renderHouseState",
            "const loadHouseState",
            "const setHouseArmed",
            "const startHouseStatePolling",
            "window.setTimeout(tick, 15000)",
            'request("/api/house")',
            'request("/api/house/armed"',
        ):
            self.assertIn(marker, script)
        init = (CONTROL_DIR / "control-init.js").read_text(encoding="utf-8")
        for marker in (
            "data-house-armed",
            "loadHouseState()",
            "setHouseArmed(",
            "startHouseStatePolling()",
            'window.addEventListener("focus"',
            "bindSystemWeb()",
        ):
            self.assertIn(marker, init)

    def test_corrupt_or_unsafe_house_state_defaults_to_disarmed(self) -> None:
        state_file = house_state.state_path(self.root)
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("{ broken", encoding="utf-8")
        state = house_state.read_state(self.root)
        self.assertFalse(state["armed"])
        self.assertEqual(state["label"], "Disarmed")

        state_file.write_text(
            json.dumps({"version": 99, "armed": True, "changed_by": "phone"}),
            encoding="utf-8",
        )
        self.assertFalse(house_state.read_state(self.root)["armed"])

        with self.assertRaises(house_state.HouseStateError):
            house_state.set_armed(self.root, "yes", source="phone")  # type: ignore[arg-type]

        status, data = _post(self.app, "/api/house/armed", {"armed": False})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["armed"])


class HouseDashboardTests(FollowupCase):
    def test_readings_use_real_units_and_keep_temperature_and_propane_separate(self) -> None:
        readings = house_dashboard.build_readings(
            [
                {
                    "name": "house",
                    "points": [
                        {"name": "pv", "description": "Solar PV power", "value": "3.2", "unit": "kW"},
                        {"name": "load", "description": "House load", "value": "1500", "unit": "W"},
                        {"name": "v", "description": "Battery voltage", "value": "12.8", "unit": "V"},
                        {"name": "soc", "description": "Battery charge", "value": "87", "unit": "%"},
                        {"name": "tank", "description": "Water tank level", "value": "100", "unit": "L"},
                        {"name": "use", "description": "Water use", "value": "12", "unit": "gal"},
                        {"name": "ti", "description": "Indoor temperature", "value": "70", "unit": "°F"},
                        {"name": "to", "description": "Outdoor temperature", "value": "20", "unit": "°C"},
                        {"name": "prop", "description": "Propane level", "value": "60", "unit": "%"},
                        {"name": "hum", "description": "Indoor humidity", "value": "45", "unit": "%"},
                        {"name": "prop_lb", "description": "Propane tank", "value": "80", "unit": "lb"},
                    ],
                }
            ]
        )
        self.assertEqual(readings["solar_w"]["display"], "3200 W")
        self.assertEqual(readings["load_w"]["display"], "1500 W")
        self.assertEqual(readings["battery_v"]["display"], "12.8 V")
        self.assertEqual(readings["battery_soc"]["display"], "87%")
        self.assertEqual(readings["water_level"]["display"], "26.4 gal")
        self.assertEqual(readings["water_use"]["display"], "12 gal")
        self.assertEqual(readings["indoor_temp"]["display"], "70 °F")
        self.assertEqual(readings["outdoor_temp"]["display"], "20 °C")
        self.assertEqual(readings["propane"]["display"], "60%")
        self.assertEqual(readings["humidity"]["display"], "45%")
        self.assertEqual(readings["propane"]["unit"], "%")
        self.assertEqual(readings["indoor_temp"]["unit"], "°F")
        for key in readings:
            self.assertNotIn("score", key)
            self.assertNotIn("combined", key)
            self.assertNotIn("warmth", key)

        sample = house_dashboard.sample_from_readings(
            readings, "2026-01-01T00:00:00Z"
        )
        self.assertEqual(sample["indoor_temp_c"], 21.11)
        self.assertEqual(sample["outdoor_temp_c"], 20)
        self.assertEqual(sample["propane"], 60)
        self.assertEqual(sample["propane_unit"], "%")
        self.assertEqual(sample["water_level_unit"], "gal")

        empty = house_dashboard.build_readings([])
        self.assertFalse(empty["propane"]["available"])
        self.assertEqual(empty["propane"]["display"], "—")

    def test_dashboard_route_reports_honest_empty_state_and_records_history(self) -> None:
        status, data = _get(self.app, "/api/house/dashboard")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertFalse(data["connected"])
        self.assertEqual(data["history"], [])
        self.assertEqual(data["house"]["label"], "Disarmed")
        self.assertIn("Connect Home Assistant", data["message"])
        for item in data["readings"].values():
            self.assertFalse(item["available"])
            self.assertEqual(item["display"], "—")
        self.assertFalse(house_dashboard.history_path(self.root).exists())

        registry = self.root / ".offgrid" / "devices.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(json.dumps(_simulator_registry()), encoding="utf-8")

        status, data = _get(self.app, "/api/house/dashboard")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["connected"], data)
        readings = data["readings"]
        self.assertEqual(readings["solar_w"]["display"], "3200 W")
        self.assertEqual(readings["load_w"]["display"], "1500 W")
        self.assertEqual(readings["battery_v"]["display"], "12.8 V")
        self.assertEqual(readings["battery_soc"]["display"], "87%")
        self.assertEqual(readings["water_level"]["display"], "26.4 gal")
        self.assertEqual(readings["water_use"]["display"], "12 gal")
        self.assertEqual(readings["indoor_temp"]["display"], "70 °F")
        self.assertEqual(readings["outdoor_temp"]["display"], "45 °F")
        self.assertEqual(readings["propane"]["display"], "60%")
        self.assertEqual(len(data["history"]), 1)
        sample = data["history"][0]
        self.assertEqual(sample["solar_w"], 3200)
        self.assertEqual(sample["load_w"], 1500)
        self.assertEqual(sample["battery_v"], 12.8)
        self.assertEqual(sample["battery_soc"], 87)
        self.assertEqual(sample["water_level_unit"], "gal")
        self.assertEqual(sample["indoor_temp_c"], 21.11)
        self.assertNotIn("warmth", json.dumps(sample).lower().replace("propane", ""))

        history_file = house_dashboard.history_path(self.root)
        self.assertTrue(history_file.is_file())
        raw = json.loads(history_file.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual(len(raw["samples"]), 1)

        # A repeated load inside the sampling window does not duplicate samples.
        status, data = _get(self.app, "/api/house/dashboard")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["recorded"])
        self.assertEqual(len(data["history"]), 1)

        # Once the five-minute window has passed, a real sample is appended.
        base = float(self.app.clock())
        advanced = house_dashboard.collect_dashboard(
            self.root,
            getattr(self.app, "config", None),
            clock=lambda: base + house_dashboard.AUTO_SAMPLE_MIN_INTERVAL + 5,
            min_interval=house_dashboard.AUTO_SAMPLE_MIN_INTERVAL,
        )
        self.assertTrue(advanced["recorded"])
        self.assertEqual(len(advanced["history"]), 2)
        self.assertEqual(advanced["history"][1]["solar_w"], 3200)

        # Phone-side arm state is reflected in the dashboard payload.
        house_state.set_armed(self.root, True, source="phone")
        status, data = _get(self.app, "/api/house/dashboard")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["house"]["armed"])
        self.assertEqual(data["house"]["changed_by"], "phone")

    def test_configured_devices_without_readings_are_not_called_connected(self) -> None:
        registry = self.root / ".offgrid" / "devices.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        empty = _simulator_registry()
        empty["devices"][0]["values"] = {}
        registry.write_text(json.dumps(empty), encoding="utf-8")

        status, data = _get(self.app, "/api/house/dashboard")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["connected"])
        self.assertIn("configured", data["message"])
        self.assertIn("no readings", data["message"])
        self.assertFalse(data["recorded"])
        self.assertTrue(all(not item["available"] for item in data["readings"].values()))
        self.assertFalse(house_dashboard.history_path(self.root).exists())

    def test_house_poll_records_samples_on_the_five_minute_cadence(self) -> None:
        registry = self.root / ".offgrid" / "devices.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(json.dumps(_simulator_registry()), encoding="utf-8")
        base = float(self.app.clock())
        old_stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(base - 600))
        house_dashboard.append_sample(
            self.root, {"at": old_stamp, "solar_w": 100}, clock=self.app.clock
        )

        status, data = _get(self.app, "/api/house")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("armed", data)
        samples = house_dashboard.read_history(self.root)
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[-1]["solar_w"], 3200)

        # A second poll inside the window does not add a duplicate sample.
        status, data = _get(self.app, "/api/house")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(house_dashboard.read_history(self.root)), 2)

    def test_system_web_model_script_passes(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(REPO_ROOT / "tests" / "system_web.mjs")],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=REPO_ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("system_web.mjs: all checks passed", result.stdout)

    def test_history_is_bounded_corrupt_safe_and_private(self) -> None:
        path = house_dashboard.history_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(house_dashboard.read_history(self.root), [])

        now = 1_700_000_000.0
        clock = lambda: now  # noqa: E731 - fixed test clock
        house_dashboard.append_sample(
            self.root, {"at": "2023-11-13T00:00:00Z", "solar_w": 100}, clock=clock
        )
        house_dashboard.append_sample(
            self.root, {"at": "2023-11-14T00:00:00Z", "solar_w": 200}, clock=clock
        )
        house_dashboard.append_sample(
            self.root,
            {"at": "2023-11-01T00:00:00Z", "solar_w": 50},
            clock=clock,
        )
        samples = house_dashboard.read_history(self.root)
        self.assertEqual([item["solar_w"] for item in samples], [100, 200])

        # Invalid samples are ignored, and the file stays private state.
        house_dashboard.append_sample(
            self.root, {"at": "not-a-date", "solar_w": 500}, clock=clock
        )
        house_dashboard.append_sample(self.root, {"at": "2023-11-14T06:00:00Z"}, clock=clock)
        self.assertEqual(len(house_dashboard.read_history(self.root)), 2)

        many = {
            "version": 1,
            "samples": [
                {"at": "2023-11-14T00:00:00Z", "solar_w": index}
                for index in range(house_dashboard.HISTORY_MAX_SAMPLES + 25)
            ],
        }
        path.write_text(json.dumps(many), encoding="utf-8")
        bounded = house_dashboard.read_history(self.root)
        self.assertEqual(len(bounded), house_dashboard.HISTORY_MAX_SAMPLES)

        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertNotIn("secret", json.dumps(raw).lower())

    def test_empty_readings_are_unavailable(self) -> None:
        readings = house_dashboard.empty_readings()
        self.assertEqual(
            set(readings),
            {
                "solar_w",
                "load_w",
                "battery_v",
                "battery_soc",
                "water_level",
                "water_use",
                "indoor_temp",
                "outdoor_temp",
                "propane",
                "humidity",
            },
        )
        for item in readings.values():
            self.assertFalse(item["available"])
            self.assertEqual(item["display"], "—")
            self.assertEqual(item["value"], None)


class SystemWebStaticTests(unittest.TestCase):
    def test_system_web_and_dashboard_markup_is_present(self) -> None:
        html = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        for marker in (
            "<!doctype html>",
            "system-web.js",
            "control-home.js",
            'id="system-web-card"',
            'id="system-web-stage"',
            'id="system-web-spokes"',
            'id="web-hub"',
            'id="system-node-detail"',
            'id="system-full-dashboard"',
            'id="web-mode-web"',
            'id="web-mode-dashboard"',
            'id="system-web-scout"',
            'id="system-web-scout-image"',
            'id="system-web-scout-line"',
            'data-layout="radial"',
            'id="scout-guide"',
            'id="scout-guide-image"',
            'id="scout-guide-line"',
            'id="scout-onboarding-line"',
            'id="scout-lock-line"',
            'name="color-scheme" content="light dark"',
            'aria-controls="system-node-detail"',
        ):
            self.assertIn(marker, html)
        for system in ("power", "water", "warmth", "security", "learning"):
            self.assertIn(f'data-system="{system}"', html)
            self.assertIn(f'data-node-summary="{system}"', html)
        self.assertIn('data-node-summary="warmth-propane"', html)
        self.assertEqual(html.count("<script"), html.count("defer></script>"))

        # Every Scout asset referenced by the page exists in the repo.
        assets = sorted(set(re.findall(r'src="\./assets/characters/scout/([^"]+)"', html)))
        self.assertGreaterEqual(len(assets), 4)
        for name in assets:
            with self.subTest(asset=name):
                self.assertTrue((SCOUT_DIR / name).is_file(), name)
        for script in (CONTROL_DIR / "system-web.js", CONTROL_DIR / "control-home.js", CONTROL_DIR / "control.js"):
            text = script.read_text(encoding="utf-8")
            for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "console.log", "setInterval(", "http://", "https://"):
                self.assertNotIn(forbidden, text, f"{forbidden} in {script.name}")

    def test_theme_is_bright_first_with_dark_media_and_system_colors(self) -> None:
        css = (CONTROL_DIR / "control.css").read_text(encoding="utf-8")
        self.assertIn("color-scheme: light;", css)
        self.assertIn("@media (prefers-color-scheme: dark)", css)
        self.assertIn("color-scheme: dark;", css)
        self.assertLess(css.index("color-scheme: light;"), css.index("color-scheme: dark;"))
        for token in (
            "--sys-power",
            "--sys-water",
            "--sys-warmth",
            "--sys-security",
            "--sys-learning",
            ".web-node",
            ".web-hub",
            ".system-web-stage",
            '[data-layout="stack"]',
            ".dashboard-grid",
            ".chart-card",
            ".reading-tile",
            ".scout-guide",
            ".system-web-scout",
            "scout-bob",
            "prefers-reduced-motion",
        ):
            self.assertIn(token, css)
        self.assertNotIn("color-scheme: dark;\n  --bg:", css)
        self.assertNotIn("#121820", css)
        self.assertNotIn("#0d1319", css)
        # Temperature and propane are never merged in the client model.
        model = (CONTROL_DIR / "system-web.js").read_text(encoding="utf-8")
        self.assertIn("temperature and propane are always separate", model.lower())
        self.assertIn("No combined percentage", (CONTROL_DIR / "control-home.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
