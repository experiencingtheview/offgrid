"""Phone dashboard, arm-state sync and Scout asset tests."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from offgrid import house_state
from offgrid.control_route_policy import ALLOWED_GET_PATHS, ALLOWED_POST_PATHS
from offgrid.phone import COOKIE_NAME, PhoneGateway
from tests.test_control_followups import FollowupCase, _get, _post
from tests.test_phone import _config, request

REPO_ROOT = Path(__file__).resolve().parent.parent


def _default_points():
    return {
        "battery_level": {"kind": "gauge", "unit": "%", "value": 88},
        "water_tank": {"kind": "number", "unit": "gal", "value": 42},
        "indoor_temperature": {
            "kind": "sensor",
            "unit": "°F",
            "value": 68.5,
            "description": "Indoor temperature",
        },
        "propane_level": {"kind": "gauge", "unit": "%", "value": 54},
        "humidity": {
            "kind": "gauge",
            "unit": "%",
            "value": 47,
            "description": "Indoor humidity",
        },
        "solar_power": {
            "kind": "number",
            "unit": "W",
            "value": 320,
            "description": "Solar input",
        },
        "house_power": {
            "kind": "number",
            "unit": "W",
            "value": 275,
            "description": "House load power",
        },
        "generator": {"kind": "switch", "value": True},
        "porch_light": {"kind": "light", "writable": True, "value": False},
    }


def _write_home(
    root: Path, points=None, policy: str = "auto", device_name: str = "cabin"
) -> None:
    if points is None:
        points = _default_points()
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "policy": policy,
        "devices": [
            {
                "name": device_name,
                "adapter": "simulator",
                "values": {name: spec["value"] for name, spec in points.items()},
                "points": {
                    name: {key: value for key, value in spec.items() if key != "value"}
                    for name, spec in points.items()
                },
            }
        ],
    }
    (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")


@contextmanager
def running_phone(points=None, policy: str = "auto", device_name: str = "cabin"):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_home(root, points=points, policy=policy, device_name=device_name)
        gateway = PhoneGateway(
            root,
            _config(root),
            port=0,
            bind_host="127.0.0.1",
            address="127.0.0.1",
        )
        gateway.start()
        try:
            token = gateway.sessions.create()
            yield root, gateway, gateway.port, {"Cookie": f"{COOKIE_NAME}={token}"}
        finally:
            gateway.stop(revoke=True)


class PhoneDashboardTests(unittest.TestCase):
    def test_default_dashboard_uses_real_units_and_keeps_propane_separate(self) -> None:
        with running_phone() as (_root, _gateway, port, headers):
            status, response_headers, body = request(
                port, "/phone/api/home", headers=headers
            )
        self.assertEqual(status, 200)
        self.assertIn("no-store", response_headers["Cache-Control"])
        data = json.loads(body)
        dashboard = data["dashboard"]
        self.assertEqual(
            dashboard["default"], ["battery", "water", "indoor_temp", "armed"]
        )
        widgets = dashboard["widgets"]
        self.assertEqual(widgets["battery"]["display"], "88%")
        self.assertEqual(widgets["battery"]["unit"], "%")
        self.assertEqual(widgets["water"]["display"], "42 gal")
        self.assertEqual(widgets["water"]["unit"], "gal")
        self.assertEqual(widgets["indoor_temp"]["display"], "68.5 °F")
        self.assertEqual(widgets["indoor_temp"]["unit"], "°F")
        self.assertEqual(widgets["propane"]["display"], "54%")
        self.assertEqual(widgets["propane"]["unit"], "%")
        self.assertNotEqual(widgets["indoor_temp"]["display"], widgets["propane"]["display"])
        self.assertEqual(widgets["humidity"]["display"], "47%")
        self.assertEqual(widgets["solar"]["display"], "320 W")
        self.assertEqual(widgets["power"]["display"], "275 W")
        self.assertEqual(widgets["generator"]["display"], "On")
        self.assertEqual(widgets["generator"]["kind"], "state")
        self.assertEqual(widgets["armed"]["display"], "Disarmed")
        self.assertFalse(widgets["armed"]["value"])
        self.assertFalse(data["house"]["armed"])
        catalog_ids = [item["id"] for item in dashboard["catalog"]]
        for expected in (
            "battery",
            "water",
            "indoor_temp",
            "armed",
            "propane",
            "humidity",
            "outdoor_temp",
            "solar",
            "power",
            "generator",
        ):
            self.assertIn(expected, catalog_ids)
        self.assertNotIn(b"warmth", body.lower())
        self.assertNotIn(b"offgrid_phone", body)

    def test_metric_readings_convert_water_to_gallons_and_keep_celsius(self) -> None:
        points = {
            "battery_level": {"kind": "gauge", "unit": "%", "value": 76},
            "water_tank": {"kind": "number", "unit": "L", "value": 100},
            "indoor_temperature": {
                "kind": "sensor",
                "unit": "°C",
                "value": 21,
                "description": "Indoor temperature",
            },
            "outdoor_temperature": {
                "kind": "sensor",
                "unit": "°F",
                "value": 44,
                "description": "Outdoor temperature",
            },
            "propane_level": {"kind": "gauge", "unit": "%", "value": 30},
            "propane_tank_temperature": {
                "kind": "sensor",
                "unit": "°C",
                "value": 5,
                "description": "Propane tank temperature",
            },
        }
        with running_phone(points=points) as (_root, _gateway, port, headers):
            status, _headers, body = request(port, "/phone/api/home", headers=headers)
        self.assertEqual(status, 200)
        widgets = json.loads(body)["dashboard"]["widgets"]
        self.assertEqual(widgets["battery"]["display"], "76%")
        self.assertEqual(widgets["water"]["display"], "26.4 gal")
        self.assertEqual(widgets["indoor_temp"]["display"], "21 °C")
        self.assertEqual(widgets["indoor_temp"]["unit"], "°C")
        self.assertEqual(widgets["outdoor_temp"]["display"], "44 °F")
        self.assertEqual(widgets["outdoor_temp"]["unit"], "°F")
        self.assertEqual(widgets["propane"]["display"], "30%")
        self.assertEqual(widgets["propane"]["unit"], "%")
        self.assertNotIn("5", widgets["indoor_temp"]["display"])
        self.assertNotIn("5", widgets["propane"]["display"])
        self.assertNotIn("warmth", body.decode("utf-8").lower())

    def test_ambiguous_temperature_is_not_labeled_indoor(self) -> None:
        points = {
            "battery_level": {"kind": "gauge", "unit": "%", "value": 80},
            "temperature": {"kind": "sensor", "unit": "°F", "value": 72},
        }
        with running_phone(points=points, device_name="sensor") as (
            _root,
            _gateway,
            port,
            headers,
        ):
            status, _headers, body = request(port, "/phone/api/home", headers=headers)
        self.assertEqual(status, 200)
        widgets = json.loads(body)["dashboard"]["widgets"]
        self.assertFalse(widgets["indoor_temp"]["available"])
        self.assertEqual(widgets["indoor_temp"]["display"], "—")
        self.assertFalse(widgets["outdoor_temp"]["available"])
        self.assertEqual(widgets["outdoor_temp"]["display"], "—")

    def test_missing_readings_show_placeholder_not_fake_values(self) -> None:
        points = {
            "battery_level": {"kind": "gauge", "unit": "%", "value": 88},
            "porch_light": {"kind": "light", "writable": True, "value": False},
        }
        with running_phone(points=points) as (_root, _gateway, port, headers):
            status, _headers, body = request(port, "/phone/api/home", headers=headers)
        self.assertEqual(status, 200)
        dashboard = json.loads(body)["dashboard"]
        widgets = dashboard["widgets"]
        self.assertEqual(widgets["battery"]["display"], "88%")
        for missing in ("water", "indoor_temp", "propane", "humidity", "solar", "power"):
            with self.subTest(widget=missing):
                self.assertFalse(widgets[missing]["available"])
                self.assertEqual(widgets[missing]["display"], "—")
                self.assertIsNone(widgets[missing]["value"])
                self.assertEqual(widgets[missing]["detail"], "No reading")
        self.assertTrue(widgets["armed"]["available"])
        self.assertEqual(widgets["armed"]["display"], "Disarmed")

    def test_arm_post_requires_cookie_and_same_origin_and_validates_body(self) -> None:
        with running_phone() as (root, _gateway, port, headers):
            status, _, _ = request(port, "/phone/api/armed", "POST", {"armed": True})
            self.assertEqual(status, 401)

            status, _, _ = request(
                port,
                "/phone/api/armed",
                "POST",
                {"armed": True},
                {**headers, "Origin": "http://evil.example"},
            )
            self.assertEqual(status, 403)

            for bad in ({}, {"armed": "yes"}, {"armed": 1}, {"armed": True, "extra": 1}):
                with self.subTest(body=bad):
                    status, _, _ = request(
                        port, "/phone/api/armed", "POST", bad, headers
                    )
                    self.assertEqual(status, 400)
            self.assertFalse(house_state.state_path(root).exists())

            status, _headers, body = request(
                port, "/phone/api/armed", "POST", {"armed": True}, headers
            )
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertTrue(data["ok"])
            self.assertTrue(data["armed"])
            self.assertEqual(data["label"], "Armed")
            self.assertEqual(data["changed_by"], "phone")
            self.assertNotIn(b"offgrid_phone", body)

            raw = json.loads(house_state.state_path(root).read_text(encoding="utf-8"))
            self.assertEqual(raw["version"], 1)
            self.assertTrue(raw["armed"])
            self.assertEqual(raw["changed_by"], "phone")

            status, _headers, body = request(
                port, "/phone/api/home", headers=headers
            )
            self.assertEqual(status, 200)
            home = json.loads(body)
            self.assertTrue(home["house"]["armed"])
            self.assertEqual(home["dashboard"]["widgets"]["armed"]["display"], "Armed")
            self.assertTrue(home["dashboard"]["widgets"]["armed"]["value"])

    def test_phone_and_command_center_share_the_armed_state(self) -> None:
        with running_phone() as (root, _gateway, port, headers):
            status, _headers, _ = request(
                port, "/phone/api/armed", "POST", {"armed": True}, headers
            )
            self.assertEqual(status, 200)

            # A Command Center style write is seen by the phone on its next read.
            saved = house_state.set_armed(root, False, source="command_center")
            self.assertEqual(saved["label"], "Disarmed")
            status, _headers, body = request(port, "/phone/api/home", headers=headers)
            self.assertEqual(status, 200)
            home = json.loads(body)
            self.assertFalse(home["house"]["armed"])
            self.assertEqual(home["house"]["changed_by"], "command_center")
            self.assertEqual(home["dashboard"]["widgets"]["armed"]["display"], "Disarmed")

            # A phone write is visible in the shared store used by Command Center.
            status, _headers, body = request(
                port, "/phone/api/armed", "POST", {"armed": True}, headers
            )
            self.assertEqual(status, 200)
            shared = house_state.read_state(root)
            self.assertTrue(shared["armed"])
            self.assertEqual(shared["label"], "Armed")
            self.assertEqual(shared["changed_by"], "phone")

    def test_scout_assets_listing_and_static_serving(self) -> None:
        with running_phone() as (root, _gateway, port, headers):
            asset_dir = root / "files" / "scout-assets"
            (asset_dir / "sub").mkdir(parents=True, exist_ok=True)
            (asset_dir / "scout-happy.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"></svg>',
                encoding="utf-8",
            )
            (asset_dir / "notes.txt").write_text("not an image", encoding="utf-8")
            (asset_dir / "sub" / "evil.svg").write_text("<svg></svg>", encoding="utf-8")
            (root / "files" / "secret.svg").write_text("<svg></svg>", encoding="utf-8")

            status, _, _ = request(port, "/phone/api/scout")
            self.assertEqual(status, 401)

            status, _, body = request(port, "/phone/api/scout", headers=headers)
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertTrue(data["ok"])
            self.assertTrue(data["available"])
            self.assertEqual(
                data["assets"],
                [
                    {
                        "name": "scout-happy.svg",
                        "url": "/phone/scout/scout-happy.svg",
                        "alt": "Scout companion",
                    }
                ],
            )

            status, response_headers, body = request(
                port, "/phone/scout/scout-happy.svg"
            )
            self.assertEqual(status, 200)
            self.assertIn("image/svg+xml", response_headers["Content-Type"])
            self.assertTrue(body.startswith(b"<svg"))

            for blocked in (
                "/phone/scout/notes.txt",
                "/phone/scout/..%2Fsecret.svg",
                "/phone/scout/..%5Csecret.svg",
                "/phone/scout/sub%2Fevil.svg",
                "/phone/scout/%2E%2E%2Fsecret.svg",
                "/phone/scout/",
            ):
                with self.subTest(path=blocked):
                    status, _, _ = request(port, blocked)
                    self.assertEqual(status, 404)

            shutil.rmtree(root / "files")
            status, _, body = request(port, "/phone/api/scout", headers=headers)
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertFalse(data["available"])
            self.assertEqual(data["assets"], [])
            status, _, _ = request(port, "/phone/scout/scout-happy.svg")
            self.assertEqual(status, 404)

    def test_static_phone_page_is_bright_first_and_has_customize_dashboard(self) -> None:
        with running_phone() as (_root, _gateway, port, _headers):
            status, headers, page_bytes = request(port, "/phone/")
            self.assertEqual(status, 200)
            self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
            page = page_bytes.decode("utf-8")
            self.assertIn('<meta name="color-scheme" content="light dark">', page)
            self.assertNotIn('<meta name="color-scheme" content="dark">', page)
            self.assertIn(
                'content="#f6f3ec" media="(prefers-color-scheme: light)"', page
            )
            self.assertIn(
                'content="#101114" media="(prefers-color-scheme: dark)"', page
            )
            for marker in (
                "OffGrid Home",
                "AR field",
                'href="./field/"',
                "No account, cloud service or telemetry",
                'id="customize-toggle"',
                'id="widget-tray"',
                'id="tray-list"',
                'id="scout-card"',
                'id="dashboard"',
            ):
                self.assertIn(marker, page)

            status, _, css_bytes = request(port, "/phone/phone.css")
            self.assertEqual(status, 200)
            css = css_bytes.decode("utf-8")
            before_dark, after_dark = css.split(
                "@media (prefers-color-scheme: dark)", 1
            )
            self.assertIn("color-scheme: light dark", before_dark)
            self.assertNotIn("color-scheme: dark", before_dark)
            self.assertIn("--bg: #f6f3ec", before_dark)
            self.assertIn("--bg: #101114", after_dark)
            for selector in (
                ".tile-grid",
                ".tile-edit",
                ".tray-item",
                ".scout-card",
                ".armed-toggle",
            ):
                self.assertIn(selector, css)

            status, _, script_bytes = request(port, "/phone/phone.js")
            self.assertEqual(status, 200)
            script = script_bytes.decode("utf-8")
            for marker in (
                'const DEFAULT_WIDGETS = ["battery", "water", "indoor_temp", "armed"];',
                'const LAYOUT_KEY = "offgrid-phone-dashboard-v1";',
                "localStorage",
                "addWidget",
                "handleTileAction",
                'const ARMED_URL = "/phone/api/armed";',
                "toggleEditing",
                "widget.display",
            ):
                self.assertIn(marker, script)
            for forbidden in ("innerHTML", "http://", "https://"):
                self.assertNotIn(forbidden, script)
            self.assertNotIn("warmth", script.lower())

            html_ids = set(re.findall(r'\bid="([^"]+)"', page))
            for element_id in set(re.findall(r'getElementById\("([^"]+)"\)', script)):
                with self.subTest(element_id=element_id):
                    self.assertIn(element_id, html_ids)

            status, _, manifest_bytes = request(
                port, "/phone/manifest.webmanifest"
            )
            self.assertEqual(status, 200)
            manifest = json.loads(manifest_bytes)
            self.assertEqual(manifest["start_url"], "/phone/")
            self.assertNotEqual(manifest["theme_color"], "#101114")
            self.assertNotEqual(manifest["background_color"], "#101114")

            for name in ("index.html", "phone.css", "phone.js"):
                asset = (REPO_ROOT / "offgrid" / "web" / "phone" / name).read_text(
                    encoding="utf-8"
                )
                with self.subTest(asset=name):
                    self.assertNotIn("warmth", asset.lower())
                    self.assertNotIn("http://", asset)
                    self.assertNotIn("https://", asset)

    def test_phone_dashboard_ui_behaviour_with_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run(
            [node, str(REPO_ROOT / "tests" / "phone_dashboard.mjs")],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PHONE_DASHBOARD_OK", result.stdout)


class HouseStateTests(unittest.TestCase):
    def test_missing_corrupt_and_unsafe_state_defaults_to_disarmed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default = house_state.read_state(root)
            self.assertFalse(default["armed"])
            self.assertEqual(default["label"], "Disarmed")
            self.assertEqual(default["changed_at"], "")

            path = house_state.state_path(root)
            path.parent.mkdir(parents=True, exist_ok=True)
            for raw in (
                "{bad json",
                "[]",
                json.dumps({"version": 99, "armed": True}),
                json.dumps({"version": 1, "armed": "yes"}),
            ):
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8")
                    state = house_state.read_state(root)
                    self.assertFalse(state["armed"])
                    self.assertEqual(state["label"], "Disarmed")

            state = house_state.set_armed(
                root, True, source="phone", clock=lambda: 1_800_000_000.0
            )
            self.assertTrue(state["armed"])
            self.assertEqual(state["label"], "Armed")
            self.assertEqual(state["changed_at"], "2027-01-15T08:00:00Z")
            self.assertEqual(state["changed_by"], "phone")
            self.assertTrue(house_state.read_state(root)["armed"])
            with self.assertRaises(house_state.HouseStateError):
                house_state.set_armed(root, "yes")

    def test_state_path_that_is_a_directory_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            house_state.state_path(root).mkdir(parents=True, exist_ok=True)
            self.assertFalse(house_state.read_state(root)["armed"])
            with self.assertRaises(house_state.HouseStateError):
                house_state.set_armed(root, True, source="phone")


class CommandCenterHouseStateTests(FollowupCase):
    def test_house_armed_routes_share_state_and_views_have_controls(self) -> None:
        self.assertIn("/api/house", ALLOWED_GET_PATHS)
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

        html = (REPO_ROOT / "offgrid" / "web" / "control" / "index.html").read_text(
            encoding="utf-8"
        )
        for marker in (
            'id="house-armed-pill"',
            'id="overview-armed-state"',
            'id="overview-arm"',
            'id="overview-disarm"',
            'id="security-armed-state"',
            'id="security-arm"',
            'id="security-disarm"',
            'data-armed-state',
            'data-house-armed="true"',
            'data-house-armed="false"',
        ):
            self.assertIn(marker, html)
        script = (
            REPO_ROOT / "offgrid" / "web" / "control" / "control.js"
        ).read_text(encoding="utf-8")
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
        init = (
            REPO_ROOT / "offgrid" / "web" / "control" / "control-init.js"
        ).read_text(encoding="utf-8")
        for marker in (
            "data-house-armed",
            "loadHouseState()",
            "setHouseArmed(",
            "startHouseStatePolling()",
            'window.addEventListener("focus"',
        ):
            self.assertIn(marker, init)


if __name__ == "__main__":
    unittest.main()
