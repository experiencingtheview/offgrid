"""Guardian tests.  All sensor and valve behaviour uses the device simulator."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_guardian, field_log
from offgrid.devices import DeviceManager


def _write_devices(root: Path, *, temp=20.0, leak=False, valve=True, policy="auto", include=("temp", "leak", "valve")) -> None:
    directory = root / ".offgrid"
    directory.mkdir(parents=True, exist_ok=True)
    values = {}
    points = {}
    if "temp" in include:
        values["temp"] = temp
        points["temp"] = {"kind": "sensor", "unit": "C"}
    if "leak" in include:
        values["leak"] = leak
        points["leak"] = {"kind": "binary_sensor"}
    if "valve" in include:
        values["valve"] = valve
        points["valve"] = {"kind": "switch", "writable": True}
    payload = {
        "policy": policy,
        "devices": [{"name": "cabin", "adapter": "simulator", "values": values, "points": points}],
    }
    (directory / "devices.json").write_text(json.dumps(payload), encoding="utf-8")


def _manager(root: Path) -> DeviceManager:
    from types import SimpleNamespace

    return DeviceManager(
        root,
        SimpleNamespace(
            devices_file=".offgrid/devices.json",
            device_policy="",
            device_timeout=2,
            allow_dangerous_devices=False,
            devices_audit=".offgrid/devices-audit.jsonl",
        ),
    )


class GuardianTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        _write_devices(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _setup(self, **kwargs):
        params = dict(
            device="cabin",
            temperature_point="temp",
            leak_point="leak",
            valve_point="valve",
        )
        params.update(kwargs)
        return field_guardian.configure(self.root, **params)

    def test_configure_validation_and_status(self) -> None:
        with self.assertRaises(field_guardian.GuardianError):
            field_guardian.configure(self.root, device="cabin")
        with self.assertRaises(field_guardian.GuardianError):
            self._setup(freeze_warning_c=2.0, freeze_critical_c=5.0)
        config = self._setup()
        self.assertTrue(config["enabled"])
        self.assertTrue(config["auto_shutoff"])
        status = field_guardian.Guardian(self.root).status()
        self.assertTrue(status["configured"])
        self.assertIn("sensor simulator", status["hardware_note"])
        self.assertTrue(status["sources"])
        text = field_guardian.format_status(status)
        self.assertIn("Frost warning at 5.0 C", text)

    def test_not_set_up_or_off_does_nothing(self) -> None:
        result = field_guardian.Guardian(self.root).run_once()
        self.assertFalse(result["enabled"])
        self.assertIn("not set up", result["message"])
        self._setup()
        field_guardian.set_enabled(self.root, False)
        result = field_guardian.Guardian(self.root).run_once()
        self.assertFalse(result["enabled"])
        self.assertIn("turned off", result["message"])

    def test_normal_readings_are_clear(self) -> None:
        self._setup()
        result = field_guardian.Guardian(self.root).run_once()
        self.assertTrue(result["enabled"])
        self.assertEqual(result["level"], "none")
        self.assertEqual(result["valve_action"], "")
        self.assertIn("normal", result["message"])

    def test_frost_warning_and_freeze_danger_escalate(self) -> None:
        self._setup()
        _write_devices(self.root, temp=4.0)
        warning = field_guardian.Guardian(self.root).run_once()
        self.assertEqual(warning["level"], "warning")
        self.assertEqual([a["title"] for a in warning["alerts"]], ["Frost warning"])
        _write_devices(self.root, temp=-1.0)
        critical = field_guardian.Guardian(self.root).run_once()
        self.assertEqual(critical["level"], "critical")
        self.assertEqual([a["title"] for a in critical["alerts"]], ["Freeze danger"])
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Frost warning", titles)
        self.assertIn("Freeze danger", titles)

    def test_sensor_not_answering_is_unknown_and_warns(self) -> None:
        _write_devices(self.root, include=("leak", "valve"))
        self._setup()
        result = field_guardian.Guardian(self.root).run_once()
        self.assertEqual(result["level"], "warning")
        self.assertIsNone(result["temperature_c"])
        self.assertIn("Temperature sensor is not answering", result["message"])

    def test_leak_confirms_then_closes_valve_and_logs(self) -> None:
        _write_devices(self.root, leak=True)
        self._setup(confirm_readings=2)
        guardian = field_guardian.Guardian(self.root, manager=_manager(self.root))
        first = guardian.run_once()
        self.assertEqual(first["level"], "critical")
        self.assertEqual(first["leak_streak"], 1)
        self.assertEqual(first["valve_action"], "")
        self.assertEqual(first["valve_state"], "open")
        second = guardian.run_once()
        self.assertEqual(second["leak_streak"], 2)
        self.assertEqual(second["valve_action"], "closed")
        self.assertEqual(second["valve_state"], "closed")
        self.assertTrue(any(a["title"] == "Closed the water valve after a leak" for a in second["actions"]))
        # The simulator valve is now off.
        reading = guardian.manager.read("cabin", "valve")[0]
        self.assertFalse(reading.value)
        third = guardian.run_once()
        self.assertEqual(third["valve_action"], "already_closed")
        titles = [entry["title"] for entry in field_log.recent(self.root, 30)]
        self.assertIn("Water leak detected", titles)
        self.assertIn("Closed the water valve after a leak", titles)

    def test_override_always_pauses_valve_but_keeps_alerts(self) -> None:
        _write_devices(self.root, leak=True)
        self._setup(confirm_readings=1)
        field_guardian.set_override(self.root, True, minutes=30, clock=lambda: 1_800_000_000.0)
        guardian = field_guardian.Guardian(self.root, manager=_manager(self.root), clock=lambda: 1_800_000_000.0 + 60)
        result = guardian.run_once()
        self.assertEqual(result["level"], "critical")
        self.assertTrue(result["override"])
        self.assertEqual(result["valve_action"], "held_by_override")
        self.assertTrue(guardian.manager.read("cabin", "valve")[0].value)
        # After the timed override runs out, the valve can close.
        later = field_guardian.Guardian(
            self.root, manager=_manager(self.root), clock=lambda: 1_800_000_000.0 + 31 * 60
        )
        closed = later.run_once()
        self.assertFalse(closed["override"])
        self.assertEqual(closed["valve_action"], "closed")
        self.assertFalse(later.manager.read("cabin", "valve")[0].value)

    def test_override_off_resumes(self) -> None:
        self._setup()
        field_guardian.set_override(self.root, True)
        self.assertTrue(field_guardian.Guardian(self.root).status()["override"])
        field_guardian.set_override(self.root, False)
        self.assertFalse(field_guardian.Guardian(self.root).status()["override"])

    def test_auto_shutoff_off_never_moves_valve(self) -> None:
        _write_devices(self.root, leak=True)
        self._setup(confirm_readings=1, auto_shutoff=False)
        guardian = field_guardian.Guardian(self.root, manager=_manager(self.root))
        result = guardian.run_once()
        self.assertEqual(result["valve_action"], "auto_shutoff_off")
        self.assertTrue(guardian.manager.read("cabin", "valve")[0].value)
        self.assertIn("close the water valve by hand", result["message"].lower())

    def test_read_only_policy_cannot_close_and_says_so(self) -> None:
        _write_devices(self.root, leak=True, policy="read-only")
        self._setup(confirm_readings=1)
        result = field_guardian.Guardian(self.root, manager=_manager(self.root)).run_once()
        self.assertEqual(result["valve_action"], "close_failed")
        self.assertEqual(result["level"], "critical")
        self.assertIn("Close the main water valve by hand", " ".join(a["detail"] for a in result["alerts"]))
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Valve could not be closed", titles)

    def test_recovery_is_logged_when_condition_clears(self) -> None:
        _write_devices(self.root, leak=True)
        self._setup(confirm_readings=2)
        field_guardian.Guardian(self.root).run_once()
        _write_devices(self.root, leak=False)
        result = field_guardian.Guardian(self.root).run_once()
        self.assertEqual(result["level"], "none")
        titles = [entry["title"] for entry in field_log.recent(self.root, 20)]
        self.assertIn("Guardian condition improved", titles)

    def test_thresholds_include_sources(self) -> None:
        sources = " ".join(item["source"] for item in field_guardian.THRESHOLD_SOURCES)
        self.assertIn("FEMA", sources)
        self.assertIn("American Red Cross", sources)
        self.assertLess(field_guardian.DEFAULT_FREEZE_CRITICAL_C, field_guardian.DEFAULT_FREEZE_WARNING_C)
        self.assertLessEqual(field_guardian.DEFAULT_FREEZE_CRITICAL_C, 2.0)


if __name__ == "__main__":
    unittest.main()
