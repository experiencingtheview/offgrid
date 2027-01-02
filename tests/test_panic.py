"""Panic system tests: triggers, profiles, cancel, duress, test mode and audit."""

from __future__ import annotations

import io
import json
import re
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import panic as panic_module
from offgrid.control_center import ControlCenterApp
from offgrid.field_log import recent as field_recent
from offgrid.panic import (
    DEFAULT_PROFILE_ID,
    PanicError,
    PanicSystem,
    audit_path,
    evidence_dir,
    handle_cli,
    state_path,
)
from offgrid.phone import FIELD_ASSET_VERSION, PhoneError, PhoneGateway
from offgrid.phone_companion import CompanionError, PhoneCompanion

ROOT = Path(__file__).resolve().parents[1]
PHONE_DIR = ROOT / "offgrid" / "web" / "phone"
WEB_DIR = ROOT / "offgrid" / "web"
CONTROL_DIR = ROOT / "offgrid" / "web" / "control"

PANIC_PHRASE = "red fox panic"
DURESS_PHRASE = "quiet blue heron"
CANCEL_PASSPHRASE = "owner open sesame"
DURESS_CANCEL_PASSPHRASE = "duress let me go"


class FakeDevices:
    def __init__(self, ok: bool = True, detail: str = "Set.") -> None:
        self.ok = ok
        self.detail = detail
        self.calls: list = []

    def set(self, device, point, value, *, source="agent"):
        self.calls.append((device, point, value, source))
        return types.SimpleNamespace(ok=self.ok, detail=self.detail)


class FakeCompanion:
    def __init__(self, paired: bool = True) -> None:
        self.paired = paired
        self.alerts: list = []

    def add_alert(self, level, title, body="", *, source="companion", key="", now=None):
        alert = {
            "id": "alert-" + str(len(self.alerts) + 1),
            "level": level,
            "title": title,
            "body": body,
            "source": source,
            "key": key,
        }
        self.alerts.append(alert)
        return dict(alert)

    def link_status(self):
        return {"ok": True, "paired": self.paired, "path": "lan" if self.paired else "offline"}


class FakeLink:
    def __init__(self) -> None:
        self.queued_alerts: list = []
        self.queued_messages: list = []

    def queue_alert(self, alert, *, now=None):
        self.queued_alerts.append(dict(alert))
        return {"ok": True}

    def queue_message(self, text, *, title="Message", now=None):
        self.queued_messages.append({"title": title, "text": text})
        return {"ok": True}


class FakeConvoy:
    def __init__(self, in_convoy: bool = True, share_alerts: bool = True) -> None:
        self.in_convoy = in_convoy
        self.share_alerts = share_alerts
        self.alerts: list = []

    def status(self):
        return {
            "in_convoy": self.in_convoy,
            "share_alerts": self.share_alerts,
            "convoy": {"name": "Home rig"} if self.in_convoy else {},
        }

    def send_alert(self, text):
        self.alerts.append(text)
        return {"ok": True, "message_id": "m-" + str(len(self.alerts))}


class PanicTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.clock = [1_800_000_000.0]
        patcher = mock.patch.object(panic_module, "PBKDF2_ITERATIONS", 800)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.system = PanicSystem(self.root, clock=lambda: self.clock[0])

    def configure(self, system=None):
        target = system or self.system
        target.save_phrases(
            panic_phrase=PANIC_PHRASE,
            duress_phrase=DURESS_PHRASE,
            cancel_passphrase=CANCEL_PASSPHRASE,
            duress_cancel_passphrase=DURESS_CANCEL_PASSPHRASE,
        )
        return target

    def fresh_system(self, **kwargs):
        root = Path(self.temp.name) / ("ws-" + str(len(list(Path(self.temp.name).iterdir()))))
        root.mkdir(parents=True, exist_ok=True)
        return PanicSystem(root, clock=lambda: self.clock[0], **kwargs)

    def full_audit_events(self):
        return [item.get("event") for item in self.system.audit_entries(include_hidden=True)]


class PanicTriggerTests(PanicTestCase):
    def test_module_keeps_speech_local_and_uses_no_network_imports(self):
        source = (ROOT / "offgrid" / "panic.py").read_text(encoding="utf-8")
        for forbidden in ("import socket", "import urllib", "import requests", "http.client", "aiohttp"):
            self.assertNotIn(forbidden, source)
        self.configure()
        self.system.trigger_speech("red fox panic", tier="phone")
        result = self.system.trigger_speech("red fox panic", tier="phone")
        self.assertFalse(result.get("audio_leaves_device", True))

    def test_hub_button_runs_default_profile_with_alerts_evidence_and_audit(self):
        self.configure()
        result = self.system.trigger("hub_button")
        self.assertTrue(result["triggered"])
        self.assertEqual(result["profile"]["id"], DEFAULT_PROFILE_ID)
        self.assertEqual(
            [item["kind"] for item in result["actions"]],
            ["silent_alert", "alarm_lights", "camera_record", "call_text"],
        )
        statuses = {item["kind"]: item["status"] for item in result["actions"]}
        self.assertEqual(statuses["silent_alert"], "local_alert")
        self.assertEqual(statuses["alarm_lights"], "local_state")
        self.assertEqual(statuses["camera_record"], "metadata_saved")
        self.assertEqual(statuses["call_text"], "unavailable")
        alerts = PhoneCompanion(self.root).snapshot()["alerts"]
        self.assertTrue(any(item["title"] == "Panic alert" for item in alerts))
        evidence_files = list(evidence_dir(self.root).glob("ev-*.json"))
        self.assertEqual(len(evidence_files), 1)
        record = json.loads(evidence_files[0].read_text(encoding="utf-8"))
        self.assertEqual(record["incident_id"], result["incident"]["id"])
        snapshot = self.system.snapshot()
        self.assertEqual(snapshot["status"], "active")
        self.assertTrue(snapshot["alert_active"])
        self.assertFalse(snapshot["automatic_911"])
        self.assertIn("does not call 911", snapshot["emergency_note"])
        events = self.full_audit_events()
        self.assertIn("trigger", events)
        self.assertGreaterEqual(events.count("action"), 4)
        logged = field_recent(self.root, 50)
        self.assertTrue(any(item["source"] == "panic" for item in logged))
        serialized = json.dumps(snapshot)
        self.assertNotIn("://", serialized)
        state_text = state_path(self.root).read_text(encoding="utf-8")
        for secret in (PANIC_PHRASE, DURESS_PHRASE, CANCEL_PASSPHRASE, DURESS_CANCEL_PASSPHRASE):
            self.assertNotIn(secret, state_text)
            self.assertNotIn(secret, serialized)

    def test_speech_panic_and_quiet_duress_phrases_stay_local(self):
        self.configure()
        result = self.system.trigger_speech("Please, RED FOX PANIC now!", tier="phone")
        self.assertTrue(result["matched"])
        self.assertTrue(result["triggered"])
        self.assertEqual(result["incident"]["source"], "speech")
        self.assertEqual(result["incident"]["tier"], "phone")
        self.assertFalse(result["audio_leaves_device"])
        self.assertEqual(result["phrase"], "panic")
        audit_text = audit_path(self.root).read_text(encoding="utf-8")
        self.assertNotIn("RED FOX PANIC now", audit_text)
        self.assertNotIn("red fox panic now", audit_text)
        with self.assertRaises(PanicError) as raised:
            self.system.trigger_speech(PANIC_PHRASE, tier="phone", device_local=False)
        self.assertIn("must stay on the device", str(raised.exception))

        quiet = self.fresh_system()
        self.configure(quiet)
        started = quiet.trigger_speech("quiet blue heron", tier="phone")
        self.assertTrue(started["triggered"])
        self.assertEqual(started["phrase"], "panic")
        self.assertEqual(started["mode"], "alert")
        self.assertEqual(started["message"], "Panic alert started.")
        response_statuses = [item["status"] for item in started["actions"]]
        self.assertNotIn("skipped_duress", response_statuses)
        backend_actions = quiet._load()["incidents"][-1]["actions"]
        backend_statuses = {item["kind"]: item["status"] for item in backend_actions}
        self.assertEqual(backend_statuses["alarm_lights"], "skipped_duress")
        quiet_alerts = PhoneCompanion(quiet.root).snapshot()["alerts"]
        self.assertTrue(any(item["title"] == "Panic alert" for item in quiet_alerts))
        public_audit = quiet.snapshot()["audit"]
        self.assertNotIn("trigger", [item["event"] for item in public_audit if item.get("hidden")])
        hidden_trigger = [
            item for item in quiet.audit_entries(include_hidden=True) if item["event"] == "trigger"
        ]
        self.assertTrue(hidden_trigger[0]["hidden"])
        before = len(quiet.audit_entries(include_hidden=True))
        missed = quiet.trigger_speech("nothing to see here", tier="phone")
        self.assertFalse(missed["matched"])
        self.assertFalse(missed["triggered"])
        self.assertEqual(len(quiet.audit_entries(include_hidden=True)), before)

    def test_damaged_state_file_fails_soft_and_can_still_trigger(self):
        self.configure()
        self.system.trigger("hub_button")
        path = state_path(self.root)
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["cooldown_seconds"] = "not-a-number"
        raw["secrets"]["panic_phrase"]["iterations"] = "bad"
        raw["secrets"]["panic_phrase"]["words"] = "bad"
        raw["wizard"]["step"] = "bad"
        raw["incidents"][-1]["escalation_level"] = "bad"
        path.write_text(json.dumps(raw), encoding="utf-8")
        repaired = PanicSystem(self.root, clock=lambda: self.clock[0])
        snapshot = repaired.snapshot()
        self.assertTrue(snapshot["ok"])
        self.assertEqual(snapshot["status"], "active")
        self.assertEqual(snapshot["cooldown_seconds"], 30)
        self.assertEqual(snapshot["wizard"]["current"], 1)
        self.assertEqual(snapshot["current"]["escalation_level"], 0)
        self.assertTrue(repaired.cancel(CANCEL_PASSPHRASE)["canceled"])
        path.write_text("{not json", encoding="utf-8")
        broken = PanicSystem(self.root, clock=lambda: self.clock[0])
        empty = broken.snapshot()
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["status"], "idle")
        self.assertTrue(broken.trigger("hub_button")["triggered"])

    def test_trigger_suppression_blocks_duplicate_active_alert(self):
        self.configure()
        self.assertFalse(self.system.trigger("hub_button").get("suppressed", False))
        again = self.system.trigger("phone_widget", tier="phone")
        self.assertTrue(again["triggered"] is False)
        self.assertTrue(again["suppressed"])
        self.assertEqual(again["reason"], "already_active")
        self.assertIn("trigger_suppressed", self.full_audit_events())


class PanicCancelTests(PanicTestCase):
    def test_cancel_requires_passphrase_and_im_ok_never_cancels(self):
        self.configure()
        self.system.trigger("hub_button")
        with self.assertRaises(PanicError) as wrong:
            self.system.cancel("wrong passphrase")
        self.assertIn("did not match", str(wrong.exception))
        with self.assertRaises(PanicError) as im_ok_error:
            self.system.cancel("I'm OK")
        self.assertIn("does not cancel", str(im_ok_error.exception))
        im_ok = self.system.im_ok()
        self.assertTrue(im_ok["ok"])
        self.assertFalse(im_ok["canceled"])
        self.assertEqual(self.system.snapshot()["status"], "active")
        events = self.full_audit_events()
        self.assertIn("cancel_failed", events)
        self.assertIn("cancel_refused_im_ok", events)
        canceled = self.system.cancel(CANCEL_PASSPHRASE)
        self.assertTrue(canceled["canceled"])
        self.assertEqual(self.system.snapshot()["status"], "idle")
        self.assertIn("cancel", self.full_audit_events())
        with self.assertRaises(PanicError) as empty:
            self.system.cancel(CANCEL_PASSPHRASE)
        self.assertIn("no active panic alert", str(empty.exception))

    def test_cancel_without_configured_passphrase_explains_setup(self):
        fresh = self.fresh_system()
        fresh.trigger("hub_button")
        with self.assertRaises(PanicError) as raised:
            fresh.cancel("anything")
        self.assertIn("No cancel passphrase is set", str(raised.exception))
        self.assertEqual(fresh.snapshot()["status"], "active")

    def test_duress_cancel_looks_canceled_but_keeps_alert_active_and_escalates(self):
        self.configure()
        started = self.system.trigger("hub_button")
        incident_id = started["incident"]["id"]
        alerts_before = len(PhoneCompanion(self.root).snapshot()["alerts"])
        result = self.system.cancel(DURESS_CANCEL_PASSPHRASE)
        self.assertTrue(result["canceled"])
        self.assertEqual(result["message"], "Panic alert canceled.")
        self.assertEqual(result["status"], "idle")

        public = self.system.snapshot()
        self.assertEqual(public["status"], "canceled")
        self.assertFalse(public["alert_active"])
        self.assertEqual(public["current"]["status"], "canceled")
        self.assertEqual(public["current"]["escalation_level"], 0)
        self.assertEqual(public["current"]["mode"], "alert")
        public_events = [item["event"] for item in public["audit"]]
        self.assertNotIn("duress_cancel", public_events)
        self.assertNotIn("escalation", public_events)

        hidden = self.system.snapshot(include_hidden=True)
        self.assertEqual(hidden["status"], "active")
        self.assertTrue(hidden["alert_active"])
        self.assertTrue(hidden["true_active"])
        self.assertTrue(hidden["hidden_active"])
        self.assertEqual(hidden["current"]["id"], incident_id)
        self.assertGreaterEqual(hidden["current"]["escalation_level"], 1)
        self.assertTrue(
            any(item.get("stage") == "escalation" for item in self.system._load()["incidents"][-1]["actions"])
        )
        alerts_after = PhoneCompanion(self.root).snapshot()["alerts"]
        self.assertGreater(len(alerts_after), alerts_before)

        full = self.system.audit_entries(include_hidden=True)
        duress_entries = [item for item in full if item["event"] == "duress_cancel"]
        self.assertEqual(len(duress_entries), 1)
        self.assertTrue(duress_entries[0]["hidden"])
        self.assertTrue(all(item["hidden"] for item in full if item["event"] == "escalation"))
        self.assertIsNone(public.get("true_active"))

        again = self.system.trigger("hub_button")
        self.assertFalse(again["triggered"])
        self.assertTrue(again["suppressed"])
        with self.assertRaises(PanicError):
            self.system.cancel("I'm OK")

        real = self.system.cancel(CANCEL_PASSPHRASE)
        self.assertTrue(real["canceled"])
        final = self.system.snapshot(include_hidden=True)
        self.assertFalse(final["true_active"])
        self.assertEqual(final["true_status"], "idle")
        self.assertEqual(final["status"], "idle")

    def test_false_alarm_flow_requires_cancel_first_and_logs_reason(self):
        self.configure()
        self.system.trigger("hub_button")
        with self.assertRaises(PanicError) as active_error:
            self.system.false_alarm("someone bumped the button")
        self.assertIn("Cancel the active panic alert", str(active_error.exception))
        logged = self.system.false_alarm(
            "someone bumped the button", passphrase=CANCEL_PASSPHRASE
        )
        self.assertTrue(logged["ok"])
        self.assertEqual(logged["false_alarm"]["reason"], "someone bumped the button")
        snapshot = self.system.snapshot()
        self.assertEqual(snapshot["status"], "idle")
        self.assertEqual(snapshot["false_alarms"][0]["reason"], "someone bumped the button")
        self.assertTrue(snapshot["incidents"][0]["false_alarm"])
        self.assertIn("false_alarm", self.full_audit_events())

    def test_false_alarm_is_blocked_while_duress_cancel_is_hidden_active(self):
        self.configure()
        self.system.trigger("hub_button")
        self.system.cancel(DURESS_CANCEL_PASSPHRASE)
        with self.assertRaises(PanicError) as blocked:
            self.system.false_alarm("nope", passphrase=CANCEL_PASSPHRASE)
        self.assertNotIn("active", str(blocked.exception).lower())
        self.assertNotIn("alert is", str(blocked.exception).lower())
        self.system.cancel(CANCEL_PASSPHRASE)
        result = self.system.false_alarm("accidental press", passphrase=CANCEL_PASSPHRASE)
        self.assertTrue(result["ok"])
        self.assertFalse(self.system.snapshot(include_hidden=True)["true_active"])

    def test_trigger_is_suppressed_after_duress_cancel_without_leak(self):
        self.configure()
        self.system.trigger("hub_button")
        self.system.cancel(DURESS_CANCEL_PASSPHRASE)
        result = self.system.trigger("hub_button")
        self.assertFalse(result["triggered"])
        self.assertTrue(result["suppressed"])
        self.assertEqual(result["reason"], "cooldown")
        self.assertEqual(
            result["message"],
            "The panic trigger was ignored by the anti-spam cooldown.",
        )
        self.assertIn("cooldown_remaining", result)
        self.assertNotIn("active", result["message"].lower())

    def test_test_attempt_after_duress_cancel_is_blocked_without_leak(self):
        self.configure()
        self.system.trigger("hub_button")
        self.system.cancel(DURESS_CANCEL_PASSPHRASE)
        result = self.system.trigger("test", test=True)
        self.assertFalse(result["triggered"])
        self.assertTrue(result["suppressed"])
        self.assertTrue(result["test"])
        self.assertEqual(result["message"], "Test mode did not start.")
        self.assertNotIn("active", result["message"].lower())
        self.assertNotIn("alert", result["message"].lower())


class PanicCooldownAndTestTests(PanicTestCase):
    def test_cooldown_blocks_repeats_until_time_passes_or_long_press(self):
        self.configure()
        self.system.trigger("hub_button")
        self.system.cancel(CANCEL_PASSPHRASE)
        suppressed = self.system.trigger("hub_button")
        self.assertFalse(suppressed["triggered"])
        self.assertEqual(suppressed["reason"], "cooldown")
        self.assertGreater(suppressed["cooldown_remaining"], 0)
        self.clock[0] += 10
        still = self.system.trigger("hub_button")
        self.assertEqual(still["reason"], "cooldown")
        bypass = self.system.trigger("hub_button", long_press=True)
        self.assertTrue(bypass["triggered"])
        self.assertTrue(bypass["incident"]["long_press"])
        self.system.cancel(CANCEL_PASSPHRASE)
        self.assertEqual(self.system.trigger("hub_button")["reason"], "cooldown")
        self.clock[0] += 31
        self.assertTrue(self.system.trigger("hub_button")["triggered"])
        self.assertIn("trigger_suppressed", self.full_audit_events())

    def test_test_mode_runs_dry_and_never_sends_or_switches(self):
        self.configure()
        devices = FakeDevices()
        system = self.fresh_system(devices=devices, companion=FakeCompanion(), link=FakeLink(), convoy=FakeConvoy())
        self.configure(system)
        before_alerts = len(system._companion().alerts)
        run = system.trigger("test", test=True)
        self.assertTrue(run["triggered"])
        self.assertTrue(run["test"])
        self.assertEqual(run["incident"]["mode"], "test")
        self.assertTrue(all(item["status"] == "dry_run" for item in run["actions"]))
        self.assertEqual(len(system._companion().alerts), before_alerts)
        self.assertEqual(devices.calls, [])
        self.assertEqual(system._companion().alerts, [])
        self.assertEqual(list(evidence_dir(system.root).glob("ev-*.json")), [])
        snapshot = system.snapshot()
        self.assertEqual(snapshot["status"], "test")
        self.assertTrue(snapshot["test_active"])
        test_entries = [item for item in system.audit_entries(include_hidden=True) if item["test"]]
        self.assertTrue(test_entries)
        stopped = system.stop_test()
        self.assertTrue(stopped["stopped"])
        self.assertEqual(system.snapshot()["status"], "idle")
        self.assertIn(
            "test_stopped",
            [item["event"] for item in system.audit_entries(include_hidden=True)],
        )
        logged = system.false_alarm("test was fine")
        self.assertTrue(logged["ok"])
        self.assertTrue(logged["false_alarm"]["test"])
        triggered = system.trigger("hub_button")
        self.assertTrue(triggered["triggered"])
        self.assertEqual(system.snapshot()["status"], "active")
        blocked_test = system.trigger("test", test=True)
        self.assertTrue(blocked_test["suppressed"])
        self.assertEqual(blocked_test["reason"], "real_alert_active")

    def test_false_alarm_requires_stopping_test_mode_first(self):
        self.configure()
        system = self.fresh_system()
        self.configure(system)
        system.trigger("hub_button", test=True)
        with self.assertRaises(PanicError) as raised:
            system.false_alarm("test false alarm")
        self.assertIn("Stop the test run first", str(raised.exception))
        system.stop_test()
        self.assertTrue(system.false_alarm("test false alarm")["ok"])


class PanicProfileTests(PanicTestCase):
    def test_all_supported_actions_execute_with_injected_services(self):
        devices = FakeDevices()
        companion = FakeCompanion(paired=True)
        link = FakeLink()
        convoy = FakeConvoy()
        system = self.fresh_system(
            devices=devices, companion=companion, link=link, convoy=convoy
        )
        self.configure(system)
        saved = system.save_profile(
            "Full response",
            [
                {"kind": "silent_alert", "params": {}},
                {"kind": "alarm_lights", "params": {"device": "porch", "point": "light", "value": "on"}},
                {"kind": "camera_record", "params": {}},
                {"kind": "lock_unlock", "params": {"device": "front", "point": "lock", "value": "lock"}},
                {"kind": "valve_power", "params": {"device": "water", "point": "valve", "value": "off"}},
                {"kind": "rover_drone_look", "params": {"target": "north gate"}},
                {"kind": "call_text", "params": {"contact": "Mom"}},
            ],
            description="Built for tests",
        )
        profile_id = saved["profile"]["id"]
        system.set_default_profile(profile_id)
        system.save_contacts(
            [
                {"name": "Mom", "channel": "companion"},
                {"name": "Sam", "channel": "mesh"},
                {"name": "Alex", "channel": "call_text"},
            ]
        )
        started = system.trigger("hub_button")
        self.assertTrue(started["triggered"])
        self.assertEqual(started["incident"]["profile_id"], profile_id)
        actions = {item["kind"]: item for item in started["actions"]}
        self.assertEqual(actions["silent_alert"]["status"], "queued")
        self.assertTrue(actions["silent_alert"]["link_queued"])
        self.assertTrue(actions["silent_alert"]["mesh_queued"])
        self.assertEqual(actions["alarm_lights"]["status"], "done")
        self.assertEqual(actions["camera_record"]["status"], "metadata_saved")
        self.assertTrue(actions["camera_record"]["evidence_id"])
        self.assertEqual(actions["lock_unlock"]["status"], "done")
        self.assertEqual(actions["valve_power"]["status"], "done")
        self.assertEqual(actions["rover_drone_look"]["status"], "simulated")
        self.assertTrue(actions["rover_drone_look"]["simulation"])
        self.assertIn("FAA", actions["rover_drone_look"]["detail"])
        self.assertIn("human-confirmation gates are unchanged", actions["rover_drone_look"]["detail"])
        self.assertEqual(actions["call_text"]["status"], "queued")
        self.assertFalse(actions["call_text"]["automatic_911"])
        self.assertEqual(len(devices.calls), 3)
        self.assertTrue(all(call[3] == "panic" for call in devices.calls))
        self.assertTrue(companion.alerts)
        self.assertTrue(link.queued_alerts)
        self.assertEqual(len(link.queued_messages), 1)
        self.assertIn("Mom", link.queued_messages[0]["text"])
        self.assertTrue(convoy.alerts)
        who = system.who_alerted()
        targets = {item["target"]: item for item in who["deliveries"]}
        self.assertTrue(targets["Mom"]["reachable"])
        self.assertTrue(targets["Sam"]["reachable"])
        self.assertTrue(targets["Alex"]["reachable"])
        self.assertFalse(who["automatic_911"])
        self.assertEqual(who["actions"], [item["kind"] for item in started["actions"]])
        evidence = json.loads(next(evidence_dir(system.root).glob("ev-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(evidence["video_status"], "metadata_only")

    def test_weaponized_profiles_and_actions_are_refused(self):
        self.configure()
        with self.assertRaises(PanicError) as weapon_name:
            self.system.save_profile("shoot intruder", [{"kind": "silent_alert"}])
        self.assertIn("No weaponized response", str(weapon_name.exception))
        with self.assertRaises(PanicError):
            self.system.save_profile("Bad action", [{"kind": "gun"}])
        with self.assertRaises(PanicError):
            self.system.save_profile(
                "Bad note", [{"kind": "silent_alert", "params": {"note": "pepper spray"}}]
            )
        with self.assertRaises(PanicError):
            self.system.save_profile("Attack plan", [{"kind": "silent_alert"}])
        with self.assertRaises(PanicError):
            self.system.save_profile(
                "Bad option", [{"kind": "silent_alert", "params": {"device": "x"}}]
            )
        with self.assertRaises(PanicError):
            self.system.save_profile("Empty", [])
        with self.assertRaises(PanicError):
            self.system.save_profile("Unknown", [{"kind": "laser"}])
        snapshot = self.system.snapshot()
        self.assertIn("No weaponized response", snapshot["weapon_note"])
        self.clock[0] += 60
        self.system.trigger("hub_button")
        self.system.cancel(CANCEL_PASSPHRASE)
        with self.assertRaises(PanicError) as reason_error:
            self.system.false_alarm("attack someone")
        self.assertIn("No weaponized response", str(reason_error.exception))

    def test_profile_validation_default_switch_and_device_refusal(self):
        self.configure()
        first = self.system.save_profile("Quiet watch", [{"kind": "silent_alert"}])
        with self.assertRaises(PanicError) as duplicate:
            self.system.save_profile("Quiet watch", [{"kind": "camera_record"}])
        self.assertIn("already exists", str(duplicate.exception))
        with self.assertRaises(PanicError):
            self.system.set_default_profile("missing")
        switched = self.system.set_default_profile(first["profile"]["id"])
        self.assertEqual(switched["default_profile"], first["profile"]["id"])
        names = [item["name"] for item in self.system.snapshot()["profiles"]]
        self.assertIn("Default response", names)
        self.assertIn("Quiet watch", names)

        devices = FakeDevices(ok=False, detail="that point is read-only")
        system = self.fresh_system(devices=devices)
        self.configure(system)
        profile = system.save_profile(
            "Lock only",
            [{"kind": "lock_unlock", "params": {"device": "front", "point": "lock", "value": "unlock"}}],
        )
        system.set_default_profile(profile["profile"]["id"])
        result = system.trigger("hub_button")
        self.assertEqual(result["actions"][0]["status"], "refused")
        self.assertIn("read-only", result["actions"][0]["detail"])

    def test_who_alerted_states_channels_honestly(self):
        self.configure()
        self.system.save_contacts(
            [
                {"name": "Mom", "channel": "companion"},
                {"name": "Sam", "channel": "mesh"},
                {"name": "Alex", "channel": "call_text"},
            ]
        )
        with self.assertRaises(PanicError):
            self.system.save_contacts([{"name": "Bad", "channel": "satellite"}])
        who = self.system.who_alerted()
        lines = "\n".join(who["lines"])
        self.assertIn("Mom (companion): ready", lines)
        self.assertIn("Sam (mesh): not ready", lines)
        self.assertIn("Alex (call_text): not ready", lines)
        self.assertFalse(who["automatic_911"])
        self.assertIn("does not call 911", who["emergency_note"])
        self.assertTrue(
            any("not confirmed" in item["detail"] for item in who["deliveries"])
        )
        self.assertEqual(who["volunteer_surfacing"]["count"], 0)
        self.assertEqual(who["volunteer_lines"], [])

    def test_mesh_alert_surfaces_opt_in_volunteers_without_alerting_them(self):
        from offgrid.field_skillmap import NeighborSkillMap, SkillMapRefused

        convoy = FakeConvoy()
        system = self.fresh_system(convoy=convoy)
        self.configure(system)
        skillmap = NeighborSkillMap(system.root)
        skillmap.add_neighbor(
            "Sam",
            consent=True,
            consent_by="Sam",
            area="North",
            grid="B3",
            skills="first aid, water",
            contact_preference="knock after 09:00",
        )
        revoked = skillmap.add_neighbor("Pat", consent=True, consent_by="Pat", area="South", skills="tools")
        skillmap.revoke(revoked["neighbor"]["id"])
        with self.assertRaises(SkillMapRefused):
            skillmap.add_neighbor("No consent", area="West", skills="food")
        who = system.who_alerted()
        block = who["volunteer_surfacing"]
        self.assertEqual(block["count"], 1)
        self.assertEqual(block["shown"], 1)
        self.assertFalse(block["alerted"])
        self.assertTrue(block["mesh_ready"])
        self.assertEqual(block["volunteers"][0]["name"], "Sam")
        self.assertEqual(block["volunteers"][0]["area"], "North")
        self.assertEqual(block["volunteers"][0]["grid"], "B3")
        self.assertEqual(block["volunteers"][0]["skills"], ["first aid", "water"])
        self.assertEqual(block["volunteers"][0]["contact_preference"], "knock after 09:00")
        self.assertIn("No GPS or tracking", block["note"])
        self.assertNotIn("Pat", json.dumps(block))
        volunteer_lines = "\n".join(who["volunteer_lines"])
        self.assertIn("Sam", volunteer_lines)
        self.assertIn("not alerted automatically", volunteer_lines)
        self.assertNotIn("Pat", volunteer_lines)
        started = system.trigger("hub_button")
        silent = [item for item in started["actions"] if item["kind"] == "silent_alert"][0]
        self.assertTrue(silent["mesh_queued"])
        self.assertEqual(silent["volunteers_surfaced"], 1)
        self.assertIn("surfaced from the Neighbor Skill Map", silent["detail"])
        self.assertIn("not alerted automatically", silent["detail"])
        self.assertTrue(convoy.alerts)
        self.assertNotIn("Sam", convoy.alerts[-1])
        snapshot = system.snapshot()
        self.assertEqual(snapshot["who_alerted"]["volunteer_surfacing"]["count"], 1)
        self.assertFalse(snapshot["who_alerted"]["volunteer_surfacing"]["alerted"])
        self.assertTrue(snapshot["who_alerted"]["volunteer_surfacing"]["available"])

        offline_convoy = FakeConvoy(in_convoy=False, share_alerts=False)
        offline = self.fresh_system(convoy=offline_convoy)
        NeighborSkillMap(offline.root).add_neighbor(
            "Rae", consent=True, consent_by="Rae", area="East", skills="water"
        )
        who_offline = offline.who_alerted()
        offline_block = who_offline["volunteer_surfacing"]
        self.assertEqual(offline_block["count"], 1)
        self.assertTrue(offline_block["available"])
        self.assertFalse(offline_block["mesh_ready"])
        self.assertFalse(offline_block["alerted"])
        started_offline = offline.trigger("hub_button")
        silent_offline = [
            item for item in started_offline["actions"] if item["kind"] == "silent_alert"
        ][0]
        self.assertFalse(silent_offline["mesh_queued"])
        self.assertEqual(silent_offline["volunteers_surfaced"], 1)
        self.assertIn("not alerted automatically", silent_offline["detail"])
        self.assertFalse(offline_convoy.alerts)

        class BrokenSkillMap:
            def list_neighbors(self):
                raise RuntimeError("skill map unreadable")

        broken = self.fresh_system(convoy=FakeConvoy())
        broken._skillmap_instance = BrokenSkillMap()
        who_broken = broken.who_alerted()
        broken_block = who_broken["volunteer_surfacing"]
        self.assertFalse(broken_block["available"])
        self.assertEqual(broken_block["count"], 0)
        self.assertIn("unavailable", "\n".join(who_broken["volunteer_lines"]))


class PanicButtonAndWizardTests(PanicTestCase):
    def test_button_pairing_gestures_and_long_press(self):
        self.configure()
        paired = self.system.pair_button("zigbee", "Kitchen fob", "both")
        self.assertEqual(len(paired["pairing_steps"]), 4)
        self.assertIn("does not claim radio hardware was tested", paired["note"])
        long_only = self.system.pair_button("ble", "Bedside", "long_press")
        with self.assertRaises(PanicError):
            self.system.pair_button("wifi", "Nope")
        with self.assertRaises(PanicError):
            self.system.pair_button("zigbee", "Bad", "double")
        buttons = self.system.snapshot()["buttons"]
        self.assertEqual([item["kind"] for item in buttons], ["zigbee", "ble"])
        suppressed = self.system.button_event(long_only["button"]["id"])
        self.assertFalse(suppressed["triggered"])
        self.assertEqual(suppressed["reason"], "long_press_only")
        triggered = self.system.button_event(long_only["button"]["id"], long_press=True)
        self.assertTrue(triggered["triggered"])
        self.assertTrue(triggered["incident"]["long_press"])
        self.assertEqual(triggered["incident"]["source"], "button")
        self.system.cancel(CANCEL_PASSPHRASE)
        self.clock[0] += 40
        normal = self.system.trigger("button", button_id=paired["button"]["id"])
        self.assertTrue(normal["triggered"])
        self.system.cancel(CANCEL_PASSPHRASE)
        self.clock[0] += 40
        with self.assertRaises(PanicError):
            self.system.button_event("btn-missing")
        events = self.full_audit_events()
        self.assertIn("button_paired", events)
        with self.assertRaises(PanicError):
            self.system.pair_button("ble", "shoot button")

    def test_wizard_steps_completion_and_phrase_rules(self):
        snapshot = self.system.snapshot()
        self.assertEqual(snapshot["status"], "idle")
        self.assertEqual(snapshot["wizard"]["next_step"], 1)
        self.assertFalse(snapshot["wizard"]["required_done"])
        with self.assertRaises(PanicError) as incomplete:
            self.system.complete_wizard()
        self.assertIn("Finish these setup steps", str(incomplete.exception))
        self.assertEqual(snapshot["setup"]["cancel_passphrase_set"], False)
        with self.assertRaises(PanicError) as im_ok:
            self.system.save_phrases(cancel_passphrase="I'm OK")
        self.assertIn("I'm OK never cancels", str(im_ok.exception))
        with self.assertRaises(PanicError):
            self.system.save_phrases(cancel_passphrase="abc")
        with self.assertRaises(PanicError) as same_phrases:
            self.system.save_phrases(panic_phrase="same words here", duress_phrase="same words here")
        self.assertIn("must be different", str(same_phrases.exception))
        self.configure()
        with self.assertRaises(PanicError) as same_cancel:
            self.system.save_phrases(cancel_passphrase=DURESS_CANCEL_PASSPHRASE)
        self.assertIn("must be different", str(same_cancel.exception))
        snapshot = self.system.snapshot()
        self.assertEqual(snapshot["wizard"]["next_step"], 4)
        self.assertEqual(snapshot["setup"]["duress_cancel_passphrase_set"], True)
        self.system.save_contacts([{"name": "Mom", "channel": "call_text"}])
        snapshot = self.system.snapshot()
        self.assertEqual(snapshot["wizard"]["next_step"], 6)
        self.system.trigger("test", test=True)
        self.system.stop_test()
        finished = self.system.complete_wizard()
        self.assertTrue(finished["ok"])
        self.assertTrue(self.system.snapshot()["wizard"]["completed"])
        self.assertIn("wizard_completed", self.full_audit_events())
        stepped = self.system.wizard_step(2)
        self.assertEqual(stepped["wizard"]["current"], 2)
        with self.assertRaises(PanicError):
            self.system.wizard_step(99)
        cooldown = self.system.set_cooldown(45)
        self.assertEqual(cooldown["cooldown_seconds"], 45)
        with self.assertRaises(PanicError):
            self.system.set_cooldown(1)
        with self.assertRaises(PanicError):
            self.system.set_cooldown(99999)


class PanicCliTests(PanicTestCase):
    def test_cli_status_trigger_and_audit_show_full_state(self):
        from offgrid.field_skillmap import NeighborSkillMap

        self.configure()
        NeighborSkillMap(self.root).add_neighbor(
            "Sam", consent=True, consent_by="Sam", area="North", skills="first aid"
        )
        self.system.trigger("hub_button")
        self.system.cancel(DURESS_CANCEL_PASSPHRASE)
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(
                types.SimpleNamespace(
                    workspace=str(self.root),
                    action="status",
                    json=True,
                    internal=True,
                )
            )
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["true_status"], "active")
        self.assertTrue(payload["true_active"])
        self.assertEqual(payload["status"], "active")
        self.assertEqual(payload["who_alerted"]["volunteer_surfacing"]["count"], 1)
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(
                types.SimpleNamespace(workspace=str(self.root), action="who-alerted", json=True)
            )
        self.assertEqual(code, 0)
        who = json.loads(out.getvalue())
        self.assertIn("Sam", "\n".join(who["volunteer_lines"]))
        self.assertFalse(who["volunteer_surfacing"]["alerted"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(
                types.SimpleNamespace(workspace=str(self.root), action="audit", json=True)
            )
        self.assertEqual(code, 0)
        entries = json.loads(out.getvalue())["audit"]
        self.assertIn("duress_cancel", [item["event"] for item in entries])
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(
                types.SimpleNamespace(
                    workspace=str(self.root),
                    action="cancel",
                    passphrase=CANCEL_PASSPHRASE,
                    json=True,
                )
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "idle")
        out = io.StringIO()
        with redirect_stdout(out):
            code = handle_cli(
                types.SimpleNamespace(
                    workspace=str(self.root),
                    action="setup",
                    json=True,
                    panic_phrase=None,
                    duress_phrase=None,
                    cancel_passphrase=None,
                    duress_cancel_passphrase=None,
                )
            )
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out.getvalue())["setup"]["cancel_passphrase_set"])


class PanicIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        patcher = mock.patch.object(panic_module, "PBKDF2_ITERATIONS", 800)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_phone_companion_actions_and_snapshot_include_panic(self):
        from offgrid.field_skillmap import NeighborSkillMap

        NeighborSkillMap(self.root).add_neighbor(
            "Rae", consent=True, consent_by="Rae", area="East", skills="water"
        )
        gateway = PhoneGateway(self.root)
        gateway.companion_action(
            {
                "action": "panic_save_phrases",
                "panic_phrase": PANIC_PHRASE,
                "duress_phrase": DURESS_PHRASE,
                "cancel_passphrase": CANCEL_PASSPHRASE,
                "duress_cancel_passphrase": DURESS_CANCEL_PASSPHRASE,
            }
        )
        started = gateway.companion_action(
            {"action": "panic_trigger", "source": "phone_widget", "tier": "phone"}
        )
        self.assertTrue(started["triggered"])
        snap = PhoneCompanion(self.root).snapshot()
        self.assertEqual(snap["panic"]["status"], "active")
        self.assertTrue(snap["panic"]["alert_active"])
        self.assertFalse(snap["panic"]["automatic_911"])
        phone_volunteers = snap["panic"]["who_alerted"]["volunteer_surfacing"]
        self.assertEqual(phone_volunteers["count"], 1)
        self.assertFalse(phone_volunteers["alerted"])
        self.assertIn("Rae", "\n".join(snap["panic"]["who_alerted"]["volunteer_lines"]))
        serialized = json.dumps(snap)
        for scheme in re.findall(r"[a-zA-Z][a-zA-Z0-9+.-]*://", json.dumps(snap["panic"])):
            self.fail("unexpected URL scheme in companion panic snapshot: " + scheme)
        for secret in (PANIC_PHRASE, DURESS_PHRASE, CANCEL_PASSPHRASE, DURESS_CANCEL_PASSPHRASE):
            self.assertNotIn(secret, serialized)
        with self.assertRaises(PhoneError):
            gateway.companion_action({"action": "panic_cancel", "passphrase": "wrong"})
        with self.assertRaises(PhoneError):
            gateway.companion_action({"action": "panic_cancel", "passphrase": "I'm OK"})
        canceled = gateway.companion_action(
            {"action": "panic_cancel", "passphrase": CANCEL_PASSPHRASE}
        )
        self.assertTrue(canceled["canceled"])
        self.assertEqual(PhoneCompanion(self.root).panic_snapshot()["status"], "idle")
        self.assertEqual(
            gateway.companion_action({"action": "panic_trigger", "source": "phone_widget"}).get("suppressed"),
            True,
        )

    def test_phone_companion_fallback_volunteer_list_is_honest(self):
        companion = PhoneCompanion(self.root)
        with mock.patch.object(PhoneCompanion, "panic_backend", side_effect=RuntimeError("down")):
            snap = companion.panic_snapshot()
        self.assertFalse(snap["ok"])
        who = snap["who_alerted"]
        self.assertFalse(who["volunteer_surfacing"]["available"])
        self.assertIn("unavailable", "\n".join(who["volunteer_lines"]))

    def test_phone_companion_duress_cancel_snapshot_looks_canceled(self):
        companion = PhoneCompanion(self.root)
        companion.panic_action(
            {
                "action": "panic_save_phrases",
                "panic_phrase": PANIC_PHRASE,
                "duress_phrase": DURESS_PHRASE,
                "cancel_passphrase": CANCEL_PASSPHRASE,
                "duress_cancel_passphrase": DURESS_CANCEL_PASSPHRASE,
            }
        )
        companion.panic_action({"action": "panic_trigger", "source": "phone_widget"})
        result = companion.panic_action(
            {"action": "panic_cancel", "passphrase": DURESS_CANCEL_PASSPHRASE}
        )
        self.assertEqual(result["message"], "Panic alert canceled.")
        public = companion.snapshot()["panic"]
        self.assertEqual(public["status"], "canceled")
        self.assertFalse(public["alert_active"])
        self.assertEqual(public["current"]["status"], "canceled")
        hidden = companion.panic_backend().snapshot(include_hidden=True)
        self.assertTrue(hidden["true_active"])
        self.assertGreaterEqual(hidden["current"]["escalation_level"], 1)
        self.assertTrue(companion.panic_action({"action": "panic_im_ok"})["canceled"] is False)
        self.assertEqual(companion.snapshot()["panic"]["status"], "canceled")

    def test_control_center_panic_routes(self):
        from offgrid.field_skillmap import NeighborSkillMap

        NeighborSkillMap(self.root).add_neighbor(
            "Rae", consent=True, consent_by="Rae", area="East", skills="water"
        )
        app = ControlCenterApp(self.root, clock=lambda: 1_800_000_000.0)
        status, data = app.handle_get("/api/panic")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "idle")
        self.assertFalse(data["automatic_911"])
        self.assertEqual(data["who_alerted"]["volunteer_surfacing"]["count"], 1)
        self.assertIn("Rae", "\n".join(data["who_alerted"]["volunteer_lines"]))
        status, data = app.handle_post(
            "/api/panic",
            {
                "action": "save_phrases",
                "panic_phrase": PANIC_PHRASE,
                "duress_phrase": DURESS_PHRASE,
                "cancel_passphrase": CANCEL_PASSPHRASE,
                "duress_cancel_passphrase": DURESS_CANCEL_PASSPHRASE,
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        status, data = app.handle_post(
            "/api/panic", {"action": "trigger", "source": "hub_button", "tier": "hub"}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["triggered"])
        silent_actions = [item for item in data["actions"] if item["kind"] == "silent_alert"]
        self.assertEqual(silent_actions[0]["volunteers_surfaced"], 1)
        status, data = app.handle_get("/api/panic")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "active")
        status, data = app.handle_post("/api/panic", {"action": "cancel", "passphrase": "wrong"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])
        status, data = app.handle_post(
            "/api/panic", {"action": "cancel", "passphrase": CANCEL_PASSPHRASE}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["canceled"])
        status, data = app.handle_post("/api/panic", {"action": "explode"})
        self.assertEqual(status, 400)

    def test_studio_panic_http_routes(self):
        from offgrid.field_skillmap import NeighborSkillMap
        from offgrid.studio import StudioServer

        NeighborSkillMap(self.root).add_neighbor(
            "Rae", consent=True, consent_by="Rae", area="East", skills="water"
        )

        class Runner:
            def __init__(self, root):
                self.workspace = types.SimpleNamespace(root=root)
                self.system = PanicSystem(root, clock=lambda: 1_800_000_000.0)

            def panic_status(self):
                return self.system.snapshot()

            def panic_action(self, payload):
                return self.system.handle_action(payload)

        server = StudioServer("127.0.0.1", 0, Runner(self.root))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def call(path, method="GET", payload=None):
            data = None if payload is None else json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}{path}",
                data=data,
                method=method,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            try:
                with opener.open(req, timeout=10) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

        try:
            status, data = call("/v1/offgrid/panic")
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["status"], "idle")
            self.assertEqual(data["who_alerted"]["volunteer_surfacing"]["count"], 1)
            self.assertIn("Rae", "\n".join(data["who_alerted"]["volunteer_lines"]))
            status, data = call(
                "/v1/offgrid/panic",
                "POST",
                {
                    "action": "save_phrases",
                    "panic_phrase": PANIC_PHRASE,
                    "duress_phrase": DURESS_PHRASE,
                    "cancel_passphrase": CANCEL_PASSPHRASE,
                    "duress_cancel_passphrase": DURESS_CANCEL_PASSPHRASE,
                },
            )
            self.assertEqual(status, 200, data)
            self.assertTrue(data["ok"])
            status, data = call(
                "/v1/offgrid/panic",
                "POST",
                {"action": "trigger", "source": "hub_button", "tier": "hub"},
            )
            self.assertEqual(status, 200, data)
            self.assertTrue(data["triggered"])
            silent_actions = [item for item in data["actions"] if item["kind"] == "silent_alert"]
            self.assertEqual(silent_actions[0]["volunteers_surfaced"], 1)
            status, data = call("/v1/offgrid/panic")
            self.assertEqual(status, 200)
            self.assertEqual(data["status"], "active")
            status, data = call(
                "/v1/offgrid/panic", "POST", {"action": "cancel", "passphrase": "wrong"}
            )
            self.assertEqual(status, 400)
            self.assertIn("error", data)
            status, data = call(
                "/v1/offgrid/panic",
                "POST",
                {"action": "cancel", "passphrase": CANCEL_PASSPHRASE},
            )
            self.assertEqual(status, 200, data)
            self.assertTrue(data["canceled"])
        finally:
            server.stop()

    def test_cli_and_studio_route_registration(self):
        from offgrid import cli

        self.assertIn("panic", cli.COMMANDS)
        self.assertIn("offgrid panic", cli.HELP)
        studio = (ROOT / "offgrid" / "studio.py").read_text(encoding="utf-8")
        self.assertIn('"/v1/offgrid/panic"', studio)
        self.assertIn("def panic_status", studio)
        self.assertIn("def panic_action", studio)
        self.assertIn("PanicSystem", studio)


class PanicAssetTests(unittest.TestCase):
    def test_phone_companion_assets_expose_panic_controls(self):
        html = (PHONE_DIR / "companion.html").read_text(encoding="utf-8")
        js = (PHONE_DIR / "companion.js").read_text(encoding="utf-8")
        css = (PHONE_DIR / "companion.css").read_text(encoding="utf-8")
        sw = (PHONE_DIR / "service-worker.js").read_text(encoding="utf-8")
        for marker in (
            'id="companion-panic-title"',
            'id="companion-panic-status"',
            'id="companion-panic-trigger"',
            'id="companion-panic-cancel-form"',
            'id="companion-panic-cancel-passphrase"',
            'id="companion-panic-im-ok"',
            'id="companion-panic-test"',
            'id="companion-panic-stop-test"',
            'id="companion-panic-speech-form"',
            'id="companion-panic-speech-text"',
            'id="companion-panic-speech-note"',
            'id="companion-panic-who"',
            'id="companion-panic-volunteers"',
            'id="companion-panic-emergency"',
            'id="companion-panic-false-form"',
            'id="companion-panic-false-reason"',
            'id="companion-panic-audit"',
            "No weaponized response",
            "does not call 911",
        ):
            self.assertIn(marker, html)
        for marker in (
            "renderPanic",
            "bindPanic",
            "panicAction",
            "panic_trigger",
            "panic_cancel",
            "panic_speech",
            "panic_im_ok",
            "panic_test",
            "panic_stop_test",
            "panic_false_alarm",
            "volunteer_lines",
            "long_press",
            "device_local: true",
            "phone_widget",
        ):
            self.assertIn(marker, js)
        for text in (html, js, css):
            for forbidden in (
                "http://",
                "https://",
                "innerHTML",
                "XMLHttpRequest",
                "WebSocket",
                "sendBeacon",
                "SpeechRecognition",
                "speechSynthesis",
            ):
                self.assertNotIn(forbidden, text)
        self.assertEqual(FIELD_ASSET_VERSION, "2026-12-31.2")
        # The phone server fills the asset version and cache name from phone.py.
        self.assertIn('const ASSET_VERSION = "__OFFGRID_FIELD_ASSET_VERSION__"', sw)
        self.assertIn('const CACHE = "__OFFGRID_FIELD_CACHE_NAME__"', sw)
        self.assertNotIn("CACHE_VERSION", sw)

    def test_studio_and_control_assets_expose_panic_controls(self):
        index = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        js = (WEB_DIR / "offgrid.js").read_text(encoding="utf-8")
        min_js = (WEB_DIR / "offgrid.min.js").read_text(encoding="utf-8")
        for marker in (
            'id="offgrid-panic"',
            'id="offgrid-panic-status"',
            'id="offgrid-panic-trigger"',
            'id="offgrid-panic-long-press"',
            'id="offgrid-panic-test"',
            'id="offgrid-panic-stop-test"',
            'id="offgrid-panic-cancel-form"',
            'id="offgrid-panic-cancel-passphrase"',
            'id="offgrid-panic-im-ok"',
            'id="offgrid-panic-speech-form"',
            'id="offgrid-panic-speech-text"',
            'id="offgrid-panic-who"',
            'id="offgrid-panic-volunteers"',
            'id="offgrid-panic-emergency"',
            'id="offgrid-panic-profile"',
            'id="offgrid-panic-action-list"',
            'id="offgrid-panic-save-profile"',
            'id="offgrid-panic-wizard"',
            'id="offgrid-panic-panic-phrase"',
            'id="offgrid-panic-duress-phrase"',
            'id="offgrid-panic-set-cancel"',
            'id="offgrid-panic-set-duress-cancel"',
            'id="offgrid-panic-contact-name"',
            'id="offgrid-panic-add-contact"',
            'id="offgrid-panic-button-kind"',
            'id="offgrid-panic-pair-button"',
            'id="offgrid-panic-buttons"',
            'id="offgrid-panic-false-form"',
            'id="offgrid-panic-false-list"',
            'id="offgrid-panic-audit"',
            "No weaponized response",
            "does not call 911",
        ):
            self.assertIn(marker, index)
        self.assertIn("Recent panic audit", index)
        for marker in (
            "/v1/offgrid/panic",
            "loadPanic",
            "renderPanic",
            "panicAction",
            "loadPanic();",
            "long_press",
            "device_local: true",
            "save_profile",
            "save_phrases",
            "save_contacts",
            "pair_button",
            "button_event",
            "complete_wizard",
            "false_alarm",
            "volunteer_lines",
        ):
            self.assertIn(marker, js)
        self.assertIn("/v1/offgrid/panic", min_js)
        self.assertIn("offgrid-panic-trigger", min_js)

        control_index = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        control_js = (CONTROL_DIR / "control-companion.js").read_text(encoding="utf-8")
        for marker in (
            'id="panic-card"',
            'id="panic-status"',
            'id="panic-trigger"',
            'id="panic-test"',
            'id="panic-stop-test"',
            'id="panic-cancel-form"',
            'id="panic-cancel-passphrase"',
            'id="panic-im-ok"',
            'id="panic-who"',
            'id="panic-volunteers"',
            'id="panic-emergency"',
            'id="panic-profile"',
            'id="panic-profile-use"',
            'id="panic-refresh"',
            'id="panic-audit"',
            'id="panic-error"',
            "does not call 911",
        ):
            self.assertIn(marker, control_index)
        for marker in (
            "/api/panic",
            "renderPanic",
            "loadPanic",
            "runPanicAction",
            "bindPanic",
            "set_default_profile",
            "stop_test",
            "im_ok",
            "cancel",
            "volunteer_lines",
        ):
            self.assertIn(marker, control_js)
        self.assertNotIn("innerHTML", control_index)
        for forbidden in ("innerHTML", "http://", "https://"):
            self.assertNotIn(forbidden, control_js)


if __name__ == "__main__":
    unittest.main()
