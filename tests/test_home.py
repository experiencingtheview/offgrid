"""Guided Home Assistant setup: discovery, private tokens and safe defaults."""

from __future__ import annotations

import json
import os
import secrets
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.devices import DeviceManager
from offgrid.home import HomeSetup, HomeSetupError
from offgrid.http_servers import OffGridHTTPServer


def _config(root: Path) -> Config:
    return Config(
        workspace=str(root),
        devices_file=".offgrid/devices.json",
        devices_audit=".offgrid/devices-audit.jsonl",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        verbose=0,
        color=False,
    )


def _states() -> list[dict]:
    return [
        {
            "entity_id": "light.porch",
            "state": "off",
            "attributes": {"friendly_name": "Porch light"},
        },
        {
            "entity_id": "switch.pump",
            "state": "on",
            "attributes": {"friendly_name": "Pump"},
        },
        {
            "entity_id": "fan.ceiling",
            "state": "off",
            "attributes": {"friendly_name": "Ceiling fan"},
        },
        {
            "entity_id": "sensor.energy",
            "state": "12.5",
            "attributes": {"friendly_name": "Energy", "unit_of_measurement": "kWh"},
        },
        {
            "entity_id": "sensor.freezer_temperature",
            "state": "0",
            "attributes": {
                "friendly_name": "Freezer temperature",
                "unit_of_measurement": "°F",
                "device_class": "temperature",
            },
        },
        {
            "entity_id": "binary_sensor.leak",
            "state": "off",
            "attributes": {
                "friendly_name": "Leak sensor",
                "device_class": "moisture",
            },
        },
        {
            "entity_id": "binary_sensor.door",
            "state": "off",
            "attributes": {"friendly_name": "Back door"},
        },
        {
            "entity_id": "number.target",
            "state": "20",
            "attributes": {"friendly_name": "Target", "min": 5, "max": 30},
        },
        {
            "entity_id": "sensor.missing",
            "state": "unavailable",
            "attributes": {"friendly_name": "Missing sensor"},
        },
        # These must not be in the guided flow.
        {
            "entity_id": "lock.front",
            "state": "locked",
            "attributes": {"friendly_name": "Front lock"},
        },
        {
            "entity_id": "cover.garage",
            "state": "closed",
            "attributes": {"friendly_name": "Garage"},
        },
        {
            "entity_id": "climate.office",
            "state": "heat",
            "attributes": {"friendly_name": "Office climate"},
        },
    ]


class _FakeHome:
    def __init__(self, token: str, states: list[dict]) -> None:
        self.token = token
        self.states = {item["entity_id"]: item for item in states}
        self.services: list[tuple[str, dict]] = []
        self.automations: dict[str, dict] = {}
        self.automation_status = 200
        self.offline = False
        self.requests: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 - BaseHTTPRequestHandler API
                return

            def _authorized(self) -> bool:
                return self.headers.get("Authorization") == "Bearer " + self.server.fake.token

            def _json(self, code: int, payload) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
                self.server.fake.requests.append("GET " + self.path)
                if self.server.fake.offline:
                    # Drop the connection without a response: this is the
                    # network-level failure a powered-off home produces.
                    self.close_connection = True
                    return
                if not self._authorized():
                    self._json(401, {"message": "unauthorized"})
                    return
                if self.path.startswith("/api/config/automation/config/"):
                    automation_id = self.path.rsplit("/", 1)[-1]
                    item = self.server.fake.automations.get(automation_id)
                    if item is None:
                        self._json(404, {"message": "not found"})
                    else:
                        self._json(200, item)
                    return
                if self.path == "/api/states":
                    self._json(200, list(self.server.fake.states.values()))
                    return
                if self.path.startswith("/api/states/"):
                    entity = self.path.split("/api/states/", 1)[1]
                    item = self.server.fake.states.get(entity)
                    if item is None:
                        self._json(404, {"message": "not found"})
                    else:
                        self._json(200, item)
                    return
                self._json(404, {"message": "not found"})

            def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
                self.server.fake.requests.append("POST " + self.path)
                if not self._authorized():
                    self._json(401, {"message": "unauthorized"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path.startswith("/api/config/automation/config/"):
                    if self.server.fake.automation_status >= 400:
                        self._json(
                            self.server.fake.automation_status,
                            {"message": "automation write refused"},
                        )
                        return
                    automation_id = self.path.rsplit("/", 1)[-1]
                    self.server.fake.automations[automation_id] = body
                    self._json(200, {"result": "ok"})
                    return
                self.server.fake.services.append((self.path, body))
                entity = body.get("entity_id")
                item = self.server.fake.states.get(entity)
                if item is None:
                    self._json(404, {"message": "not found"})
                    return
                service = self.path.rsplit("/", 1)[-1]
                if service in ("turn_on", "open_cover", "unlock", "open_valve"):
                    item["state"] = "on"
                elif service in ("turn_off", "close_cover", "lock", "close_valve"):
                    item["state"] = "off"
                elif service == "set_value":
                    item["state"] = str(body.get("value"))
                self._json(200, {})

            def do_DELETE(self):  # noqa: N802 - BaseHTTPRequestHandler API
                self.server.fake.requests.append("DELETE " + self.path)
                if self.server.fake.offline:
                    self.close_connection = True
                    return
                if not self._authorized():
                    self._json(401, {"message": "unauthorized"})
                    return
                if self.path.startswith("/api/config/automation/config/"):
                    automation_id = self.path.rsplit("/", 1)[-1]
                    if automation_id not in self.server.fake.automations:
                        self._json(404, {"message": "not found"})
                        return
                    del self.server.fake.automations[automation_id]
                    self._json(200, {"result": "ok"})
                    return
                self._json(404, {"message": "not found"})
        self.server = OffGridHTTPServer(("127.0.0.1", 0), Handler)
        self.server.fake = self
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class HomeSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = _config(self.root)
        self.token = secrets.token_urlsafe(24)
        self.home = _FakeHome(self.token, _states())
        self.setup = HomeSetup(self.config, self.root)

    def tearDown(self) -> None:
        self.home.close()
        self.temp.cleanup()

    def test_scan_finds_safe_entities_and_leaves_dangerous_ones_out(self) -> None:
        result = self.setup.scan(self.home.url, self.token)
        ids = {item["entity_id"] for item in result["entities"]}
        self.assertIn("light.porch", ids)
        self.assertIn("switch.pump", ids)
        self.assertIn("sensor.energy", ids)
        self.assertIn("number.target", ids)
        self.assertNotIn("lock.front", ids)
        self.assertNotIn("cover.garage", ids)
        self.assertNotIn("climate.office", ids)
        self.assertNotIn(self.token, json.dumps(result))

        options = {item["entity_id"]: item for item in result["entities"]}
        self.assertTrue(options["number.target"]["writable"])
        self.assertTrue(options["number.target"]["selected"])
        self.assertFalse(options["sensor.missing"]["selected"])
        self.assertEqual(options["sensor.energy"]["kind"], "gauge")
        self.assertEqual(options["light.porch"]["kind"], "light")

    def test_connection_without_scheme_is_normalised(self) -> None:
        address = self.home.url.split("://", 1)[1]
        result = self.setup.scan(address, self.token)
        self.assertEqual(result["url"], self.home.url)

    def test_read_only_connection_writes_private_token_and_registry(self) -> None:
        result = self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch", "sensor.energy"],
        )
        self.assertEqual(result["policy"], "read-only")

        registry_path = self.root / ".offgrid" / "devices.json"
        token_path = self.root / ".offgrid" / "home-assistant-cabin.token"
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        self.assertEqual(registry["policy"], "read-only")
        self.assertEqual(
            registry["devices"][0]["token_file"],
            ".offgrid/home-assistant-cabin.token",
        )
        self.assertFalse(registry["devices"][0]["points"]["porch"]["writable"])
        self.assertNotIn(self.token, registry_path.read_text(encoding="utf-8"))
        self.assertEqual(token_path.read_text(encoding="utf-8"), self.token)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(token_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(registry_path.stat().st_mode), 0o600)

        manager = DeviceManager(self.root, self.config)
        reading = manager.read("cabin", "porch")[0]
        self.assertFalse(reading.value)
        self.assertIn("cabin", manager.names())
        refused = manager.set("cabin", "porch", "on")
        self.assertFalse(refused.ok)
        self.assertIn("read-only", refused.detail)

    def test_control_is_opt_in_and_uses_the_private_token(self) -> None:
        result = self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch", "switch.pump"],
            allow_control=True,
        )
        self.assertEqual(result["policy"], "auto")
        manager = DeviceManager(self.root, self.config)
        written = manager.set("cabin", "porch", "on")
        self.assertTrue(written.ok)
        self.assertTrue(manager.read("cabin", "porch")[0].value)
        self.assertTrue(any("light/turn_on" in path for path, _body in self.home.services))
        self.assertTrue(manager.read("cabin", "porch")[0].ok)

    def test_guided_default_stays_read_only_even_when_the_registry_allows_writes(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        (directory / "devices.json").write_text(
            json.dumps({"policy": "auto", "devices": []}), encoding="utf-8"
        )
        self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        manager = DeviceManager(self.root, self.config)
        self.assertTrue(manager.read("cabin", "porch")[0].ok)
        refused = manager.set("cabin", "porch", "on")
        self.assertFalse(refused.ok)
        self.assertIn("read-only", refused.detail)

    def test_control_stays_read_only_when_only_sensors_are_selected(self) -> None:
        result = self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.energy"],
            allow_control=True,
        )
        self.assertEqual(result["policy"], "read-only")

    def test_two_homes_receive_separate_token_files(self) -> None:
        self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        self.setup.connect(self.home.url, self.token, "shop", ["switch.pump"])
        registry = json.loads(
            (self.root / ".offgrid" / "devices.json").read_text(encoding="utf-8")
        )
        token_files = [item["token_file"] for item in registry["devices"]]
        self.assertEqual(
            token_files,
            [
                ".offgrid/home-assistant-cabin.token",
                ".offgrid/home-assistant-shop.token",
            ],
        )
        self.assertTrue(all((self.root / item).is_file() for item in token_files))

    def test_existing_devices_are_merged_and_duplicate_names_are_refused(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        (directory / "devices.json").write_text(
            json.dumps(
                {
                    "policy": "ask",
                    "devices": [
                        {
                            "name": "sim",
                            "adapter": "simulator",
                            "values": {"light": False},
                            "points": {"light": {"kind": "light", "writable": True}},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        result = self.setup.connect(
            self.home.url, self.token, "cabin", ["light.porch"]
        )
        self.assertTrue(result["policy_preserved"])
        registry = json.loads((directory / "devices.json").read_text(encoding="utf-8"))
        self.assertEqual([item["name"] for item in registry["devices"]], ["sim", "cabin"])
        self.assertEqual(registry["policy"], "ask")

        with self.assertRaises(HomeSetupError) as caught:
            self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        self.assertIn("already connected", str(caught.exception))

    def test_preview_lists_exact_changes_without_writing(self) -> None:
        result = self.setup.preview(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch", "sensor.energy"],
            allow_control=True,
        )
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["devices_before"], 0)
        self.assertEqual(result["devices_after"], 1)
        entities = {item["entity_id"]: item for item in result["entities"]}
        self.assertEqual(entities["light.porch"]["access"], "control")
        self.assertEqual(entities["sensor.energy"]["access"], "read-only")
        self.assertEqual(result["policy"], "auto")
        self.assertIn(".offgrid/devices.json", result["writes"])
        self.assertIn(".offgrid/home-assistant-cabin.token", result["writes"])
        self.assertIn(".offgrid/home-guided-undo.json", result["writes"])
        self.assertNotIn(self.token, json.dumps(result))
        self.assertFalse((self.root / ".offgrid" / "devices.json").exists())
        self.assertFalse((self.root / ".offgrid" / "home-assistant-cabin.token").exists())
        self.assertFalse((self.root / ".offgrid" / "home-guided-undo.json").exists())

    def test_undo_restores_previous_registry_and_removes_only_its_token(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir()
        registry_path = directory / "devices.json"
        before = json.dumps(
            {
                "policy": "ask",
                "devices": [
                    {
                        "name": "sim",
                        "adapter": "simulator",
                        "values": {"light": False},
                        "points": {"light": {"kind": "light", "writable": True}},
                    }
                ],
            },
            indent=4,
        ) + "\n"
        registry_path.write_text(before, encoding="utf-8")

        result = self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        self.assertTrue(result["undo"]["available"])
        token_path = directory / "home-assistant-cabin.token"
        self.assertTrue(token_path.is_file())

        undone = self.setup.undo()
        self.assertEqual(undone["device"], "cabin")
        self.assertFalse(token_path.exists())
        self.assertFalse((directory / "home-guided-undo.json").exists())
        self.assertEqual(registry_path.read_text(encoding="utf-8"), before)
        restored = json.loads(registry_path.read_text(encoding="utf-8"))
        self.assertEqual([item["name"] for item in restored["devices"]], ["sim"])
        self.assertFalse(undone["status"]["undo"]["available"])
        with self.assertRaises(HomeSetupError):
            self.setup.undo()

    def test_undo_without_a_previous_registry_removes_the_guided_files(self) -> None:
        self.setup.connect(self.home.url, self.token, "cabin", ["sensor.energy"])
        undone = self.setup.undo()
        self.assertFalse((self.root / ".offgrid" / "devices.json").exists())
        self.assertFalse((self.root / ".offgrid" / "home-assistant-cabin.token").exists())
        self.assertFalse((self.root / ".offgrid" / "home-guided-undo.json").exists())
        self.assertFalse(undone["status"]["connected"])

    def test_failed_connect_restores_the_previous_registry_and_token(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir()
        registry_path = directory / "devices.json"
        before = json.dumps(
            {
                "policy": "ask",
                "devices": [
                    {
                        "name": "sim",
                        "adapter": "simulator",
                        "values": {"light": False},
                        "points": {"light": {"kind": "light", "writable": True}},
                    }
                ],
            },
            indent=2,
        ) + "\n"
        registry_path.write_text(before, encoding="utf-8")
        original_write = self.setup._write_json

        def fail_marker(path, payload):
            if path.name == "home-guided-undo.json":
                raise HomeSetupError("the disk is full")
            return original_write(path, payload)

        with mock.patch.object(self.setup, "_write_json", side_effect=fail_marker):
            with self.assertRaises(HomeSetupError):
                self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])

        self.assertEqual(registry_path.read_text(encoding="utf-8"), before)
        self.assertFalse((directory / "home-assistant-cabin.token").exists())
        self.assertFalse((directory / "home-guided-undo.json").exists())

    def test_undo_refuses_after_the_registry_is_edited(self) -> None:
        self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        directory = self.root / ".offgrid"
        token_path = directory / "home-assistant-cabin.token"
        registry_path = directory / "devices.json"
        payload = json.loads(registry_path.read_text(encoding="utf-8"))
        payload["policy"] = "ask"
        registry_path.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaises(HomeSetupError) as caught:
            self.setup.undo()
        self.assertIn("registry changed", str(caught.exception))
        self.assertTrue(token_path.is_file())
        self.assertFalse(self.setup.status()["undo"]["available"])

    def test_undo_refuses_after_the_token_is_changed(self) -> None:
        self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        token_path = self.root / ".offgrid" / "home-assistant-cabin.token"
        token_path.write_text("replacement-token", encoding="utf-8")

        with self.assertRaises(HomeSetupError) as caught:
            self.setup.undo()
        self.assertIn("token file changed", str(caught.exception))
        self.assertTrue(token_path.is_file())
        self.assertFalse(self.setup.status()["undo"]["available"])

    def test_only_the_latest_guided_connection_is_undoable(self) -> None:
        self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        self.setup.connect(self.home.url, self.token, "shop", ["switch.pump"])
        status = self.setup.status()
        self.assertTrue(status["undo"]["available"])
        self.assertEqual(status["undo"]["device"], "shop")

        undone = self.setup.undo()
        registry = json.loads(
            (self.root / ".offgrid" / "devices.json").read_text(encoding="utf-8")
        )
        self.assertEqual([item["name"] for item in registry["devices"]], ["cabin"])
        self.assertFalse((self.root / ".offgrid" / "home-assistant-shop.token").exists())
        self.assertTrue((self.root / ".offgrid" / "home-assistant-cabin.token").is_file())
        self.assertTrue(undone["status"]["connected"])
        self.assertFalse(undone["status"]["undo"]["available"])

    def test_bad_token_is_explained_without_echoing_it(self) -> None:
        secret = self.token + "-not-the-token"
        with self.assertRaises(HomeSetupError) as caught:
            self.setup.scan(self.home.url, secret)
        message = str(caught.exception)
        self.assertIn("rejected", message)
        self.assertNotIn(secret, message)

    def test_invalid_existing_registry_is_not_overwritten(self) -> None:
        path = self.root / ".offgrid" / "devices.json"
        path.parent.mkdir(parents=True)
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(HomeSetupError) as caught:
            self.setup.connect(self.home.url, self.token, "cabin", ["light.porch"])
        self.assertIn("not changed", str(caught.exception))
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_status_reports_connection_without_the_token(self) -> None:
        self.setup.connect(
            self.home.url, self.token, "cabin", ["light.porch"]
        )
        status = self.setup.status()
        self.assertTrue(status["connected"])
        self.assertTrue(status["token_present"])
        self.assertEqual(status["devices"][0]["name"], "cabin")
        self.assertNotIn(self.token, json.dumps(status))
        self.assertEqual(status["defaults"]["url"], "http://homeassistant.local:8123")

    def test_recipes_are_unavailable_before_home_assistant_is_connected(self) -> None:
        status = self.setup.status()
        recipes = {item["id"]: item for item in status["recipes"]}
        self.assertEqual(
            set(recipes),
            {"freezer-too-warm", "porch-light-at-sunset", "leak-sensor-wet"},
        )
        self.assertTrue(all(not item["available"] for item in recipes.values()))
        self.assertTrue(
            all(item["automation_state"] == "unverified" for item in recipes.values())
        )
        self.assertTrue(
            all(item["last_checked"] is None for item in recipes.values())
        )
        self.assertIn("Connect", recipes["freezer-too-warm"]["reason"])
        self.assertEqual(recipes["freezer-too-warm"]["preview"], "")
        self.assertNotIn(self.token, json.dumps(status))

    def test_recipes_preview_and_enable_only_the_fixed_automations(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature", "light.porch", "binary_sensor.leak"],
            allow_control=True,
        )
        status = self.setup.status()
        recipes = {item["id"]: item for item in status["recipes"]}
        freezer = recipes["freezer-too-warm"]
        porch = recipes["porch-light-at-sunset"]
        leak = recipes["leak-sensor-wet"]
        self.assertTrue(freezer["available"])
        self.assertIn("Freezer temperature", freezer["preview"])
        self.assertIn("8°F", freezer["preview"])
        self.assertIn("10 minutes", freezer["preview"])
        self.assertTrue(porch["available"])
        self.assertIn("Porch light", porch["preview"])
        self.assertIn("sunset", porch["preview"])
        self.assertTrue(leak["available"])
        self.assertIn("Leak sensor", leak["preview"])
        self.assertIn("wet", leak["preview"])
        for recipe in (freezer, porch, leak):
            self.assertEqual(recipe["home"], "cabin")
            self.assertIn('In "cabin"', recipe["preview"])
        self.assertFalse(freezer["enabled"])

        result = self.setup.enable_recipe("freezer-too-warm")
        self.assertTrue(result["ok"])
        self.assertFalse(result["already_enabled"])
        automation = self.home.automations["offgrid_freezer_too_warm"]
        self.assertEqual(automation["alias"], "OffGrid: Freezer too warm")
        self.assertEqual(automation["trigger"][0]["platform"], "numeric_state")
        self.assertEqual(automation["trigger"][0]["above"], 8.0)
        self.assertEqual(automation["trigger"][0]["for"], {"minutes": 10})
        self.assertEqual(
            automation["action"][0]["service"], "persistent_notification.create"
        )
        self.assertEqual(
            automation["action"][0]["data"]["notification_id"],
            "offgrid_freezer_too_warm",
        )
        enabled = {item["id"]: item for item in result["status"]["recipes"]}
        self.assertTrue(enabled["freezer-too-warm"]["enabled"])

        again = self.setup.enable_recipe("freezer-too-warm")
        self.assertTrue(again["already_enabled"])
        self.assertEqual(len(self.home.automations), 1)

        self.setup.enable_recipe("porch-light-at-sunset")
        porch_automation = self.home.automations["offgrid_porch_light_at_sunset"]
        self.assertEqual(
            porch_automation["trigger"], [{"platform": "sun", "event": "sunset"}]
        )
        self.assertEqual(porch_automation["action"][0]["service"], "light.turn_on")
        self.assertEqual(
            porch_automation["action"][0]["target"]["entity_id"], "light.porch"
        )

        leak_result = self.setup.enable_recipe("leak-sensor-wet")
        leak_automation = self.home.automations["offgrid_leak_sensor_wet"]
        self.assertEqual(leak_automation["trigger"][0]["to"], "on")
        self.assertEqual(
            leak_automation["action"][0]["service"],
            "persistent_notification.create",
        )
        final = {item["id"]: item for item in leak_result["status"]["recipes"]}
        self.assertTrue(all(item["enabled"] for item in final.values()))

        state_path = self.root / ".offgrid" / "home-recipes.json"
        state_text = state_path.read_text(encoding="utf-8")
        self.assertNotIn(self.token, state_text)
        self.assertNotIn(self.token, json.dumps(leak_result))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(state_path.stat().st_mode), 0o600)

    def test_recipes_require_an_explicit_home_and_entity_in_a_multi_home_setup(
        self,
    ) -> None:
        other = _FakeHome(self.token, _states())
        try:
            entities = [
                "sensor.freezer_temperature",
                "light.porch",
                "binary_sensor.leak",
            ]
            self.setup.connect(
                self.home.url, self.token, "cabin", entities, allow_control=True
            )
            self.setup.connect(
                other.url, self.token, "shop", entities, allow_control=True
            )

            recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
            for recipe in recipes.values():
                self.assertTrue(recipe["available"])
                self.assertTrue(recipe["selection_required"])
                self.assertEqual(recipe["home"], "")
                self.assertEqual(recipe["entity"], "")
                self.assertIn("Multiple matching entities", recipe["reason"])
                self.assertEqual(len(recipe["candidates"]), 2)
                self.assertEqual(
                    {item["home"] for item in recipe["candidates"]},
                    {"cabin", "shop"},
                )
                for candidate in recipe["candidates"]:
                    self.assertEqual(candidate["entity_id"], candidate["entity"])

            with self.assertRaises(HomeSetupError) as caught:
                self.setup.enable_recipe("porch-light-at-sunset", "shop")
            self.assertIn("Choose a home and", str(caught.exception))
            self.assertEqual(self.home.automations, {})
            self.assertEqual(other.automations, {})

            with self.assertRaises(HomeSetupError) as caught:
                self.setup.enable_recipe(
                    "porch-light-at-sunset", "cabin", "light.other"
                )
            self.assertIn("no longer available", str(caught.exception))
            self.assertEqual(self.home.automations, {})
            self.assertEqual(other.automations, {})

            result = self.setup.enable_recipe(
                "porch-light-at-sunset", "shop", "light.porch"
            )
            self.assertTrue(result["ok"])
            self.assertIn('"shop"', result["message"])
            self.assertEqual(self.home.automations, {})
            self.assertIn(
                "offgrid_porch_light_at_sunset", other.automations
            )
            self.assertEqual(
                other.automations["offgrid_porch_light_at_sunset"]["action"][0][
                    "target"
                ]["entity_id"],
                "light.porch",
            )

            porch = {
                item["id"]: item for item in self.setup.status()["recipes"]
            }["porch-light-at-sunset"]
            self.assertFalse(porch["selection_required"])
            self.assertTrue(porch["enabled"])
            self.assertEqual(porch["home"], "shop")
            self.assertEqual(porch["entity"], "light.porch")
            self.assertEqual(len(porch["candidates"]), 2)
            self.assertIn('In "shop"', porch["preview"])
        finally:
            other.close()

    def test_duplicate_friendly_names_are_resolved_by_exact_entity_id(self) -> None:
        states = _states() + [
            {
                "entity_id": "light.porch_2",
                "state": "off",
                "attributes": {"friendly_name": "Porch light"},
            },
            {
                "entity_id": "light.porch_3",
                "state": "off",
                "attributes": {"friendly_name": "Porch light"},
            },
        ]
        other = _FakeHome(self.token, states)
        try:
            self.setup.connect(
                other.url,
                self.token,
                "cabin",
                ["light.porch", "light.porch_2", "light.porch_3"],
                allow_control=True,
            )

            porch = {
                item["id"]: item for item in self.setup.status()["recipes"]
            }["porch-light-at-sunset"]
            self.assertTrue(porch["available"])
            self.assertTrue(porch["selection_required"])
            self.assertEqual(porch["home"], "")
            self.assertEqual(porch["entity"], "")
            self.assertEqual(len(porch["candidates"]), 3)
            self.assertEqual(
                {item["entity_name"] for item in porch["candidates"]},
                {"Porch light"},
            )
            self.assertEqual(
                {item["entity_id"] for item in porch["candidates"]},
                {"light.porch", "light.porch_2", "light.porch_3"},
            )

            with self.assertRaises(HomeSetupError):
                self.setup.enable_recipe("porch-light-at-sunset", "cabin")
            self.assertEqual(other.automations, {})

            result = self.setup.enable_recipe(
                "porch-light-at-sunset", "cabin", "light.porch_2"
            )
            self.assertTrue(result["ok"])
            automation = other.automations["offgrid_porch_light_at_sunset"]
            self.assertEqual(
                automation["action"][0]["target"]["entity_id"],
                "light.porch_2",
            )

            porch = {
                item["id"]: item for item in self.setup.status()["recipes"]
            }["porch-light-at-sunset"]
            self.assertTrue(porch["enabled"])
            self.assertEqual(porch["entity"], "light.porch_2")
            self.assertEqual(porch["entity_id"], "light.porch_2")
            self.assertEqual(len(porch["candidates"]), 3)
        finally:
            other.close()

    def test_recipe_enabled_state_does_not_follow_a_repointed_home(self) -> None:
        other = _FakeHome(self.token, _states())
        try:
            self.setup.connect(
                self.home.url,
                self.token,
                "cabin",
                ["sensor.freezer_temperature"],
            )
            enabled = self.setup.enable_recipe("freezer-too-warm")
            self.assertFalse(enabled["already_enabled"])
            status = {item["id"]: item for item in self.setup.status()["recipes"]}
            self.assertTrue(status["freezer-too-warm"]["enabled"])

            registry_path = self.root / ".offgrid" / "devices.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["devices"][0]["url"] = other.url
            registry_path.write_text(json.dumps(registry), encoding="utf-8")

            status = {item["id"]: item for item in self.setup.status()["recipes"]}
            self.assertFalse(status["freezer-too-warm"]["enabled"])
            state_path = self.root / ".offgrid" / "home-recipes.json"
            kept = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(
                kept["recipes"]["freezer-too-warm"]["url"], self.home.url
            )

            result = self.setup.enable_recipe("freezer-too-warm")
            self.assertFalse(result["already_enabled"])
            self.assertIn("offgrid_freezer_too_warm", other.automations)

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["recipes"]["freezer-too-warm"]["url"], other.url)
        finally:
            other.close()

    def test_deleted_automation_is_reconciled_when_home_loads(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )

        del self.home.automations["offgrid_freezer_too_warm"]
        status = {item["id"]: item for item in self.setup.status()["recipes"]}
        freezer = status["freezer-too-warm"]
        self.assertTrue(freezer["available"])
        self.assertFalse(freezer["enabled"])
        self.assertNotIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )
        self.assertIn(
            "GET /api/config/automation/config/offgrid_freezer_too_warm",
            self.home.requests,
        )

        result = self.setup.enable_recipe("freezer-too-warm", "cabin")
        self.assertFalse(result["already_enabled"])
        self.assertIn("offgrid_freezer_too_warm", self.home.automations)

    def test_recipe_remove_deletes_owned_automation_and_clears_state(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        automation_id = "offgrid_freezer_too_warm"
        automation = self.home.automations[automation_id]
        self.assertIn("OffGrid recipe: freezer-too-warm", automation["description"])

        result = self.setup.remove_recipe(
            "freezer-too-warm", "cabin", "sensor.freezer_temperature"
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["removed"])
        self.assertFalse(result["already_removed"])
        self.assertNotIn(automation_id, self.home.automations)
        self.assertIn(
            "DELETE /api/config/automation/config/offgrid_freezer_too_warm",
            self.home.requests,
        )
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertNotIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )
        status = {item["id"]: item for item in self.setup.status()["recipes"]}
        self.assertEqual(status["freezer-too-warm"]["automation_state"], "missing")
        self.assertFalse(status["freezer-too-warm"]["enabled"])

    def test_enable_does_not_recheck_the_automation_it_just_created(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        original = self.setup._check_recipe_automation
        checked: list[str] = []

        def track(manager, device, automation_id):
            checked.append(automation_id)
            return original(manager, device, automation_id)

        with mock.patch.object(
            self.setup, "_check_recipe_automation", side_effect=track
        ):
            result = self.setup.enable_recipe("freezer-too-warm", "cabin")
        self.assertNotIn("offgrid_freezer_too_warm", checked)
        freezer = {
            item["id"]: item for item in result["status"]["recipes"]
        }["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "active")
        self.assertTrue(freezer["enabled"])

    def test_recipe_enable_refuses_to_overwrite_a_foreign_automation(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        automation_id = "offgrid_freezer_too_warm"
        foreign = {
            "id": automation_id,
            "alias": "Garage freezer automation",
            "description": "Managed by another integration.",
            "trigger": [],
            "action": [],
        }
        self.home.automations[automation_id] = foreign

        with self.assertRaises(HomeSetupError) as caught:
            self.setup.enable_recipe("freezer-too-warm")
        self.assertIn("ownership conflict", str(caught.exception))
        self.assertIn("will not overwrite", str(caught.exception))
        self.assertEqual(self.home.automations[automation_id], foreign)
        self.assertFalse(
            any(
                request.startswith("POST /api/config/automation/config/")
                for request in self.home.requests
            )
        )
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())

    def test_recipe_remove_refuses_a_foreign_replacement_and_keeps_state(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        automation_id = "offgrid_freezer_too_warm"
        replacement = {
            "id": automation_id,
            "alias": "OffGrid: Freezer too warm",
            "description": "OffGrid recipe: porch-light-at-sunset",
            "trigger": [],
            "action": [],
        }
        self.home.automations[automation_id] = replacement

        with self.assertRaises(HomeSetupError) as caught:
            self.setup.remove_recipe("freezer-too-warm")
        self.assertIn("ownership conflict", str(caught.exception))
        self.assertIn("will not delete", str(caught.exception))
        self.assertEqual(self.home.automations[automation_id], replacement)
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )
        self.assertFalse(
            any(
                request.startswith("DELETE /api/config/automation/config/")
                for request in self.home.requests
            )
        )

    def test_recipe_remove_clears_state_when_automation_is_already_gone(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        automation_id = "offgrid_freezer_too_warm"
        del self.home.automations[automation_id]

        result = self.setup.remove_recipe("freezer-too-warm")
        self.assertTrue(result["ok"])
        self.assertFalse(result["removed"])
        self.assertTrue(result["already_removed"])
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertNotIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )
        self.assertFalse(
            any(
                request.startswith("DELETE /api/config/automation/config/")
                for request in self.home.requests
            )
        )

    def test_recipe_remove_accepts_legacy_offgrid_alias(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        automation_id = "offgrid_freezer_too_warm"
        self.home.automations[automation_id]["description"] = "Old OffGrid recipe"
        self.setup.disable_recipe("freezer-too-warm")

        self.assertNotIn(automation_id, self.home.automations)
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertNotIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )

    def test_recipe_remove_leaves_state_when_home_assistant_is_unreachable(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.setup.enable_recipe("freezer-too-warm", "cabin")
        automation_id = "offgrid_freezer_too_warm"
        state_path = self.root / ".offgrid" / "home-recipes.json"
        before = json.loads(state_path.read_text(encoding="utf-8"))

        self.home.offline = True
        try:
            with self.assertRaises(HomeSetupError) as caught:
                self.setup.remove_recipe("freezer-too-warm")
        finally:
            self.home.offline = False
        self.assertIn("could not remove", str(caught.exception))
        self.assertIn(automation_id, self.home.automations)
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), before)
        self.assertFalse(
            any(
                request.startswith("DELETE /api/config/automation/config/")
                for request in self.home.requests
            )
        )

    def test_recipe_automation_states_track_active_missing_and_unreachable(
        self,
    ) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        clock = {"now": 1000.0}
        self.setup._clock = lambda: clock["now"]

        initial = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }
        self.assertTrue(
            all(item["automation_state"] == "missing" for item in initial.values())
        )
        self.assertTrue(
            all(item["last_checked"] == 1000 for item in initial.values())
        )

        enabled = self.setup.enable_recipe("freezer-too-warm", "cabin")
        enabled_recipes = {
            item["id"]: item for item in enabled["status"]["recipes"]
        }
        self.assertEqual(
            enabled_recipes["freezer-too-warm"]["automation_state"], "active"
        )
        self.assertTrue(
            all(
                item["automation_state"] == "missing"
                for identifier, item in enabled_recipes.items()
                if identifier != "freezer-too-warm"
            )
        )

        clock["now"] += 10
        recipes = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }
        freezer = recipes["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "active")
        self.assertEqual(freezer["last_checked"], 1010)
        self.assertTrue(freezer["enabled"])

        del self.home.automations["offgrid_freezer_too_warm"]
        clock["now"] += 10
        recipes = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }
        freezer = recipes["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "missing")
        self.assertEqual(freezer["last_checked"], 1020)
        self.assertFalse(freezer["enabled"])
        state_path = self.root / ".offgrid" / "home-recipes.json"
        self.assertNotIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )

        self.setup.enable_recipe("freezer-too-warm", "cabin")
        clock["now"] += 10
        freezer = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "active")
        self.assertEqual(freezer["last_checked"], 1030)

        self.home.offline = True
        clock["now"] += 10
        before_offline = len(self.home.requests)
        recipes = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }
        self.assertEqual(
            len(self.home.requests), before_offline + 1,
            "an offline home should be checked once, not once per recipe",
        )
        freezer = recipes["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "unverified")
        self.assertEqual(freezer["last_checked"], 1040)
        self.assertTrue(freezer["enabled"])
        self.assertTrue(
            all(
                item["automation_state"] == "unverified"
                for item in recipes.values()
            )
        )
        self.assertTrue(
            all(item["last_checked"] == 1040 for item in recipes.values())
        )
        self.assertIn(
            "freezer-too-warm",
            json.loads(state_path.read_text(encoding="utf-8"))["recipes"],
        )

        self.home.offline = False
        clock["now"] += 10
        freezer = {
            item["id"]: item for item in self.setup.status()["recipes"]
        }["freezer-too-warm"]
        self.assertEqual(freezer["automation_state"], "active")
        self.assertEqual(freezer["last_checked"], 1050)

    def test_recipe_can_use_an_existing_token_environment_variable(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        (directory / "devices.json").write_text(
            json.dumps(
                {
                    "policy": "auto",
                    "devices": [
                        {
                            "name": "cabin",
                            "adapter": "homeassistant",
                            "url": self.home.url,
                            "token_env": "OFFGRID_TEST_HA_TOKEN",
                            "points": {
                                "freezer": {
                                    "kind": "sensor",
                                    "entity": "sensor.freezer_temperature",
                                    "unit": "°F",
                                    "description": "Freezer temperature",
                                }
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with mock.patch.dict(
            os.environ, {"OFFGRID_TEST_HA_TOKEN": self.token}, clear=False
        ):
            recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
            self.assertTrue(recipes["freezer-too-warm"]["available"])
            result = self.setup.enable_recipe("freezer-too-warm")
        self.assertTrue(result["ok"])
        self.assertIn("offgrid_freezer_too_warm", self.home.automations)
        self.assertNotIn(self.token, json.dumps(result))

    def test_recipe_rejects_control_characters_in_a_private_token(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        bad_token = "secret\r\nX-Evil: injected"
        (directory / "home-assistant-cabin.token").write_text(bad_token, encoding="utf-8")
        (directory / "devices.json").write_text(
            json.dumps(
                {
                    "policy": "read-only",
                    "devices": [
                        {
                            "name": "cabin",
                            "adapter": "homeassistant",
                            "url": self.home.url,
                            "token_file": ".offgrid/home-assistant-cabin.token",
                            "points": {
                                "freezer": {
                                    "kind": "sensor",
                                    "entity": "sensor.freezer_temperature",
                                    "unit": "°F",
                                    "description": "Freezer temperature",
                                }
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
        self.assertTrue(recipes["freezer-too-warm"]["available"])
        with self.assertRaises(HomeSetupError) as caught:
            self.setup.enable_recipe("freezer-too-warm")
        self.assertNotIn("secret", str(caught.exception))
        self.assertNotIn("X-Evil", str(caught.exception))
        self.assertEqual(self.home.automations, {})
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())

    def test_status_does_not_treat_an_outside_token_as_private(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            outside_token = Path(outside) / "outside.token"
            outside_token.write_text("do-not-leak", encoding="utf-8")
            directory = self.root / ".offgrid"
            directory.mkdir(parents=True)
            (directory / "devices.json").write_text(
                json.dumps(
                    {
                        "policy": "read-only",
                        "devices": [
                            {
                                "name": "cabin",
                                "adapter": "homeassistant",
                                "url": self.home.url,
                                "token_file": str(outside_token),
                                "points": {
                                    "freezer": {
                                        "kind": "sensor",
                                        "entity": "sensor.freezer_temperature",
                                        "unit": "°F",
                                    }
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            status = self.setup.status()
            self.assertEqual(len(status["devices"]), 1)
            self.assertFalse(status["devices"][0]["has_private_token"])
            self.assertNotIn("do-not-leak", json.dumps(status))

    def test_connect_refuses_a_symlinked_offgrid_directory_outside_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            outside_dir = Path(outside)
            try:
                (self.root / ".offgrid").symlink_to(
                    outside_dir, target_is_directory=True
                )
            except (OSError, NotImplementedError):
                self.skipTest("directory symlinks are unavailable")

            with self.assertRaises(HomeSetupError) as caught:
                self.setup.connect(
                    self.home.url,
                    self.token,
                    "cabin",
                    ["sensor.freezer_temperature"],
                )
            self.assertNotIn(self.token, str(caught.exception))
            self.assertFalse((outside_dir / "home-assistant-cabin.token").exists())
            self.assertFalse((outside_dir / "devices.json").exists())

    def test_recipe_rejects_a_token_file_outside_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as outside:
            outside_token = Path(outside) / "secret.token"
            outside_token.write_text("do-not-leak", encoding="utf-8")
            directory = self.root / ".offgrid"
            directory.mkdir(parents=True)
            (directory / "devices.json").write_text(
                json.dumps(
                    {
                        "policy": "read-only",
                        "devices": [
                            {
                                "name": "cabin",
                                "adapter": "homeassistant",
                                "url": self.home.url,
                                "token_file": str(outside_token),
                                "points": {
                                    "freezer": {
                                        "kind": "sensor",
                                        "entity": "sensor.freezer_temperature",
                                        "unit": "°F",
                                    }
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(HomeSetupError) as caught:
                self.setup.enable_recipe("freezer-too-warm")
            self.assertNotIn("do-not-leak", str(caught.exception))
            self.assertEqual(self.home.automations, {})

    def test_recipes_reject_entities_outside_the_expected_home_assistant_domain(self) -> None:
        directory = self.root / ".offgrid"
        directory.mkdir(parents=True)
        (directory / "devices.json").write_text(
            json.dumps(
                {
                    "policy": "auto",
                    "devices": [
                        {
                            "name": "cabin",
                            "adapter": "homeassistant",
                            "url": self.home.url,
                            "token_file": ".offgrid/home-assistant-cabin.token",
                            "points": {
                                "freezer": {
                                    "kind": "sensor",
                                    "entity": "light.freezer",
                                    "unit": "°F",
                                    "description": "Freezer light",
                                },
                                "porch": {
                                    "kind": "light",
                                    "entity": "switch.porch",
                                    "writable": True,
                                    "description": "Porch switch",
                                },
                                "leak": {
                                    "kind": "binary_sensor",
                                    "entity": "sensor.leak",
                                    "device_class": "moisture",
                                    "description": "Leak temperature",
                                },
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
        self.assertTrue(all(not item["available"] for item in recipes.values()))
        self.assertIn("Connect a freezer", recipes["freezer-too-warm"]["reason"])
        self.assertIn("Connect a porch light", recipes["porch-light-at-sunset"]["reason"])
        self.assertIn("Connect a moisture", recipes["leak-sensor-wet"]["reason"])
        for identifier in ("freezer-too-warm", "porch-light-at-sunset", "leak-sensor-wet"):
            with self.assertRaises(HomeSetupError):
                self.setup.enable_recipe(identifier)
        self.assertEqual(self.home.automations, {})
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())

    def test_porch_recipe_explains_read_only_control(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch", "sensor.freezer_temperature", "binary_sensor.leak"],
        )
        recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
        porch = recipes["porch-light-at-sunset"]
        self.assertFalse(porch["available"])
        self.assertIn("read-only", porch["reason"])
        self.assertTrue(recipes["freezer-too-warm"]["available"])
        self.assertTrue(recipes["leak-sensor-wet"]["available"])
        with self.assertRaises(HomeSetupError) as caught:
            self.setup.enable_recipe("porch-light-at-sunset")
        self.assertIn("read-only", str(caught.exception))
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())

    def test_porch_recipe_requires_auto_not_ask(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch", "sensor.freezer_temperature", "binary_sensor.leak"],
            allow_control=True,
        )
        registry_path = self.root / ".offgrid" / "devices.json"
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        registry["policy"] = "ask"
        registry_path.write_text(json.dumps(registry), encoding="utf-8")

        recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
        porch = recipes["porch-light-at-sunset"]
        self.assertFalse(porch["available"])
        self.assertIn("ask", porch["reason"])
        self.assertIn("auto", porch["reason"])
        self.assertTrue(recipes["freezer-too-warm"]["available"])
        self.assertTrue(recipes["leak-sensor-wet"]["available"])
        with self.assertRaises(HomeSetupError) as caught:
            self.setup.enable_recipe("porch-light-at-sunset")
        self.assertIn("ask", str(caught.exception))
        self.assertIn("auto", str(caught.exception))
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())
        self.assertEqual(self.home.automations, {})

    def test_existing_porch_automation_is_flagged_after_policy_tightens(self) -> None:
        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["light.porch"],
            allow_control=True,
        )
        self.setup.enable_recipe("porch-light-at-sunset", "cabin")
        self.assertIn("offgrid_porch_light_at_sunset", self.home.automations)

        registry_path = self.root / ".offgrid" / "devices.json"
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        registry["policy"] = "ask"
        registry_path.write_text(json.dumps(registry), encoding="utf-8")

        recipes = {item["id"]: item for item in self.setup.status()["recipes"]}
        porch = recipes["porch-light-at-sunset"]
        self.assertFalse(porch["available"])
        self.assertFalse(porch["enabled"])
        self.assertIn("may still be active", porch["reason"])
        self.assertIn("offgrid_porch_light_at_sunset", self.home.automations)

    def test_recipe_errors_are_bounded_and_do_not_save_failed_state(self) -> None:
        with self.assertRaises(HomeSetupError) as unknown:
            self.setup.enable_recipe("not-a-recipe")
        self.assertIn("unknown recipe", str(unknown.exception))

        with self.assertRaises(HomeSetupError) as missing:
            self.setup.enable_recipe("freezer-too-warm")
        self.assertIn("Connect a freezer", str(missing.exception))

        self.setup.connect(
            self.home.url,
            self.token,
            "cabin",
            ["sensor.freezer_temperature"],
        )
        self.home.automation_status = 403
        with self.assertRaises(HomeSetupError) as refused:
            self.setup.enable_recipe("freezer-too-warm")
        self.assertIn("administrator", str(refused.exception))
        self.assertNotIn(self.token, str(refused.exception))
        self.assertFalse((self.root / ".offgrid" / "home-recipes.json").exists())


if __name__ == "__main__":
    unittest.main()
