"""Guided first-run sensor setup tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from offgrid.guided_setup import GuidedSetup, GuidedSetupError
from offgrid.home import HomeSetupError


class ExplodingHomeSetup:
    """Fails the test if the sample-sensor path touches Home Assistant."""

    def scan(self, *args, **kwargs):
        raise AssertionError("demo path must not call Home Assistant scan")

    def preview(self, *args, **kwargs):
        raise AssertionError("demo path must not call Home Assistant preview")

    def connect(self, *args, **kwargs):
        raise AssertionError("demo path must not call Home Assistant connect")


class FakeHomeSetup:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls = []

    def _registry(self) -> Path:
        return self.root / ".offgrid" / "devices.json"

    def scan(self, url, token):
        self.calls.append(("scan", url, token))
        if token != "secret-token-value":
            raise HomeSetupError("Home Assistant did not accept the token.")
        return {
            "ok": True,
            "url": "http://192.168.1.50:8123",
            "count": 2,
            "truncated": False,
            "entities": [
                {
                    "entity_id": "sensor.kitchen_temperature",
                    "name": "Kitchen temperature",
                    "kind": "sensor",
                    "unit": "F",
                    "device_class": "temperature",
                    "writable": False,
                },
                {
                    "entity_id": "light.kitchen",
                    "name": "Kitchen light",
                    "kind": "light",
                    "unit": "",
                    "device_class": "",
                    "writable": True,
                },
            ],
        }

    def _existing_devices(self):
        path = self._registry()
        if not path.is_file():
            return []
        return list(json.loads(path.read_text(encoding="utf-8")).get("devices") or [])

    def _check_name(self, name):
        if any(item.get("name") == name for item in self._existing_devices()):
            raise HomeSetupError(
                f"a home named \"{name}\" is already connected. Choose another name."
            )

    def preview(self, url, token, name, entities, allow_control=False):
        self.calls.append(("preview", tuple(entities)))
        if list(entities) != ["sensor.kitchen_temperature"]:
            raise HomeSetupError("some selected devices are no longer available")
        self._check_name(name)
        return {
            "ok": True,
            "entities": [
                {
                    "entity_id": "sensor.kitchen_temperature",
                    "name": "Kitchen temperature",
                    "point": "kitchen_temperature",
                    "kind": "sensor",
                    "access": "read-only",
                }
            ],
        }

    def connect(self, url, token, name, entities, allow_control=False):
        self.calls.append(("connect", tuple(entities), allow_control))
        if allow_control:
            raise AssertionError("guided first sensor must stay read-only")
        self._check_name(name)
        path = self._registry()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "devices": self._existing_devices()
            + [
                {
                    "name": name,
                    "adapter": "simulator",
                    "values": {"kitchen_temperature": 71.2},
                    "points": {
                        "kitchen_temperature": {
                            "kind": "sensor",
                            "unit": "F",
                            "description": "Kitchen temperature",
                        }
                    },
                }
            ]
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        return {"ok": True, "points": 1}


class GuidedSetupBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def state_text(self) -> str:
        return (self.root / ".offgrid" / "guided-setup.json").read_text(encoding="utf-8")


class StrangerSetupSimulationTests(GuidedSetupBase):
    def test_stranger_can_pair_the_sample_sensor_in_plain_language(self):
        guided = GuidedSetup(self.root, home_setup=ExplodingHomeSetup())
        start = guided.begin()
        self.assertEqual(start["step"], "start")
        self.assertEqual(start["step_index"], 1)
        self.assertEqual(start["depth"], "guided")
        self.assertIn("Show me more", [c["label"] for c in start["controls"]])
        self.assertIn("I've got this", [c["label"] for c in start["controls"]])
        self.assertIn("Skip ahead", [c["label"] for c in start["controls"]])
        body = " ".join(start["body"]).lower()
        self.assertIn("sensor", body)
        self.assertNotIn("entity", body)
        self.assertNotIn("registry", body)
        self.assertEqual(start["detail"], "")
        self.assertTrue(start["offline_safe"])
        self.assertIn("local", start["privacy_note"].lower())
        self.assertIn("local network", start["privacy_note"].lower())
        self.assertIn("no account", start["privacy_note"].lower())

        more = guided.show_more()
        self.assertIn("devices.json", more["detail"])

        source = guided.skip_ahead()
        self.assertEqual(source["step"], "source")
        self.assertEqual(source["depth"], "guided")
        choices = {item["value"] for item in source["choices"]}
        self.assertEqual(choices, {"home_assistant", "demo"})
        source_body = " ".join(source["body"]).lower()
        self.assertIn("home assistant", source_body)
        self.assertNotIn("api", source_body)

        pair = guided.choose_source("demo")
        self.assertEqual(pair["step"], "pair")
        self.assertIn("68.5", " ".join(pair["body"]))
        self.assertEqual(pair["step_count"], 5)

        verify = guided.pair()
        self.assertEqual(verify["step"], "verify")
        self.assertEqual(verify["sensor"]["device"], "sample-sensor")

        done = guided.verify()
        self.assertEqual(done["step"], "done")
        self.assertTrue(done["completed"])
        self.assertEqual(done["reading"]["ok"], True)
        self.assertEqual(done["reading"]["value"], "68.5")
        self.assertEqual(done["reading"]["unit"], "F")
        self.assertIn("68.5", " ".join(done["body"]))
        self.assertTrue(done["controls"] == [] or all(c["action"] != "skip_ahead" for c in done["controls"]))

        registry = json.loads((self.root / ".offgrid" / "devices.json").read_text(encoding="utf-8"))
        self.assertEqual(registry["policy"], "read-only")
        names = [item["name"] for item in registry["devices"]]
        self.assertEqual(names, ["sample-sensor"])
        sample = registry["devices"][0]
        self.assertEqual(sample["adapter"], "simulator")
        self.assertEqual(sample["values"]["temperature"], 68.5)

        # A second run adds a second sample sensor instead of overwriting.
        again = guided.restart()
        self.assertEqual(again["step"], "start")
        self.assertEqual(again["depth"], "guided")
        guided.choose_source("demo")
        guided.pair()
        second = guided.verify()
        self.assertEqual(second["sensor"]["device"], "sample-sensor-2")
        registry = json.loads((self.root / ".offgrid" / "devices.json").read_text(encoding="utf-8"))
        self.assertEqual([item["name"] for item in registry["devices"]], ["sample-sensor", "sample-sensor-2"])

    def test_got_it_switches_to_quick_steps_and_keeps_going(self):
        guided = GuidedSetup(self.root, home_setup=ExplodingHomeSetup())
        guided.begin()
        quick = guided.got_it()
        self.assertEqual(quick["depth"], "quick")
        self.assertEqual(quick["step"], "source")
        self.assertEqual(quick["detail"], "")
        self.assertNotIn("got_it", [c["action"] for c in quick["controls"]])
        self.assertNotIn("Show me more", [c["label"] for c in quick["controls"]])
        body = " ".join(quick["body"]).lower()
        self.assertLessEqual(len(body), 120)

    def test_skip_ahead_is_refused_where_an_answer_is_needed(self):
        guided = GuidedSetup(self.root)
        guided.begin()
        guided.skip_ahead()
        self.assertEqual(guided.snapshot()["step"], "source")
        with self.assertRaises(GuidedSetupError):
            guided.skip_ahead()
        with self.assertRaises(GuidedSetupError):
            guided.choose_source("something-else")
        guided.choose_source("demo")
        self.assertEqual(guided.snapshot()["step"], "pair")
        with self.assertRaises(GuidedSetupError):
            guided.choose_source("home_assistant")

    def test_verify_fails_closed_when_the_sensor_does_not_answer(self):
        guided = GuidedSetup(self.root)
        guided.begin()
        guided.choose_source("demo")
        guided.pair()
        registry = self.root / ".offgrid" / "devices.json"
        registry.write_text("not json at all", encoding="utf-8")
        result = guided.verify()
        self.assertEqual(result["step"], "verify")
        self.assertFalse(result["completed"])
        self.assertEqual(result["reading"]["ok"], False)
        self.assertIn("did not answer", result["note"].lower())
        self.assertEqual(guided.snapshot()["step"], "verify")

    def test_guided_state_is_private_and_has_no_secret(self):
        guided = GuidedSetup(self.root)
        guided.begin()
        path = self.root / ".offgrid" / "guided-setup.json"
        self.assertTrue(path.is_file())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("token", json.dumps(data).lower())


class GuidedSetupHomeAssistantPathTests(GuidedSetupBase):
    def test_home_assistant_path_lists_read_only_sensors_and_verifies(self):
        fake = FakeHomeSetup(self.root)
        guided = GuidedSetup(self.root, home_setup=fake)
        guided.begin()
        guided.choose_source("home_assistant")
        step = guided.snapshot()
        self.assertEqual(step["step"], "connect")
        self.assertTrue(any(field["name"] == "url" for field in step["fields"]))
        self.assertTrue(any(field["secret"] for field in step["fields"]))
        self.assertEqual(step["step_count"], 7)

        with self.assertRaises(GuidedSetupError):
            guided.connect_home_assistant("", "secret-token-value")
        with self.assertRaises(GuidedSetupError):
            guided.connect_home_assistant("http://192.168.1.50:8123", "wrong-token")
        # A failed connect keeps the user on the connect step.
        self.assertEqual(guided.snapshot()["step"], "connect")

        picked = guided.connect_home_assistant("http://192.168.1.50:8123", "secret-token-value")
        self.assertEqual(picked["step"], "pick")
        entity_ids = [item["entity_id"] for item in picked["entities"]]
        self.assertEqual(entity_ids, ["sensor.kitchen_temperature"])
        self.assertNotIn("light.kitchen", entity_ids)
        self.assertNotIn("secret-token-value", self.state_text())

        with self.assertRaises(GuidedSetupError):
            guided.pick_sensor("light.kitchen")
        self.assertEqual(guided.snapshot()["step"], "pick")

    def test_pick_rejects_unlisted_entities(self):
        fake = FakeHomeSetup(self.root)
        guided = GuidedSetup(self.root, home_setup=fake)
        guided.begin()
        guided.choose_source("home_assistant")
        guided.connect_home_assistant("http://192.168.1.50:8123", "secret-token-value")
        with self.assertRaises(GuidedSetupError):
            guided.pick_sensor("light.kitchen")
        with self.assertRaises(GuidedSetupError):
            guided.pick_sensor("sensor.unknown")

    def test_full_home_assistant_path_pairs_and_checks_without_leaking_token(self):
        fake = FakeHomeSetup(self.root)
        guided = GuidedSetup(self.root, home_setup=fake)
        guided.begin()
        guided.choose_source("home_assistant")
        guided.connect_home_assistant("http://192.168.1.50:8123", "secret-token-value")
        waiting = guided.pick_sensor("sensor.kitchen_temperature")
        self.assertEqual(waiting["step"], "pair")
        self.assertIn("Kitchen temperature", " ".join(waiting["body"]))
        added = guided.pair()
        self.assertEqual(added["step"], "verify")
        self.assertEqual(added["sensor"]["point"], "kitchen_temperature")
        done = guided.verify()
        self.assertEqual(done["step"], "done")
        self.assertTrue(done["completed"])
        self.assertEqual(done["reading"]["value"], "71.2")
        self.assertEqual(done["reading"]["unit"], "F")
        self.assertNotIn("secret-token-value", self.state_text())
        self.assertIn(("connect", ("sensor.kitchen_temperature",), False), fake.calls)

    def test_existing_home_device_gets_a_unique_name(self):
        fake = FakeHomeSetup(self.root)
        registry = self.root / ".offgrid" / "devices.json"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(
            json.dumps(
                {
                    "devices": [
                        {
                            "name": "home",
                            "adapter": "simulator",
                            "values": {"other": 1},
                            "points": {
                                "other": {"kind": "sensor", "unit": "F"}
                            },
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        guided = GuidedSetup(self.root, home_setup=fake)
        guided.begin()
        guided.choose_source("home_assistant")
        guided.connect_home_assistant("http://192.168.1.50:8123", "secret-token-value")
        guided.pick_sensor("sensor.kitchen_temperature")
        added = guided.pair()
        self.assertEqual(added["sensor"]["device"], "home-2")
        done = guided.verify()
        self.assertEqual(done["step"], "done")
        self.assertEqual(done["reading"]["value"], "71.2")
        names = [
            item["name"]
            for item in json.loads(registry.read_text(encoding="utf-8"))["devices"]
        ]
        self.assertEqual(names, ["home", "home-2"])

    def test_connect_rejects_bad_address_in_plain_words(self):
        guided = GuidedSetup(self.root)
        guided.begin()
        guided.choose_source("home_assistant")
        with self.assertRaises(GuidedSetupError) as caught:
            guided.connect_home_assistant("not an address", "some-token")
        self.assertIn("home assistant", str(caught.exception).lower())


if __name__ == "__main__":
    unittest.main()
