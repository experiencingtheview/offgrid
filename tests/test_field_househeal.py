"""Tests for the House That Heals Itself local recovery flow."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from offgrid import field_sources
from offgrid.field_househeal import (
    HouseHeal,
    HouseHealError,
    HouseHealRefused,
    LIMITS,
    PHOTO_NOTE,
    VERIFICATION_NOTE,
    add_arguments,
    handle_cli,
)


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        self.now += 60.0
        return self.now


def _run(argv):
    parser = argparse.ArgumentParser(prog="offgrid house-heal")
    add_arguments(parser)
    args = parser.parse_args(list(argv))
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = handle_cli(args)
    return code, out.getvalue(), err.getvalue()


def _photo(path: Path, payload: bytes) -> str:
    path.write_bytes(payload)
    return str(path)


class HouseHealDetectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.house = HouseHeal(self.root, clock=FakeClock())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_critical_hazards_stop_and_get_help_with_complete_safety(self) -> None:
        cases = [
            ("gas leak at the stove", "gas"),
            ("CO alarm going off", "co"),
            ("smoke coming from an outlet", "fire"),
        ]
        for fault, expected in cases:
            with self.subTest(fault=fault):
                incident = self.house.detect(fault, zone="kitchen", evidence="strong smell")
                self.assertEqual(incident["category"], expected)
                self.assertEqual(incident["severity"], "critical")
                self.assertEqual(incident["status"], "stop_and_get_help")
                safety = incident["safety"]
                for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(safety.get(key), key)
                self.assertTrue(safety["sources"])
                for source in safety["sources"]:
                    self.assertIn("https://", source["url"])
                titles = " ".join(step["title"].lower() for step in incident["steps"])
                self.assertIn("call", titles + " " + " ".join(s["detail"].lower() for s in incident["steps"]))
                self.assertNotIn("replace", titles)

    def test_power_loss_detected_with_safe_steps(self) -> None:
        incident = self.house.detect("power is out", zone="house")
        self.assertEqual(incident["category"], "power-loss")
        self.assertEqual(incident["status"], "detected")
        self.assertEqual(incident["severity"], "notice")
        safety = incident["safety"]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety.get(key), key)
        combined = safety["safe_procedure"].lower()
        self.assertIn("20 feet", combined)
        self.assertIn("never plug a generator into a wall outlet", combined)
        self.assertTrue(incident["steps"])
        self.assertIn("stop and get help", incident["steps"][-1]["title"].lower())

    def test_classification_edges(self) -> None:
        self.assertEqual(self.house.detect("power outage after storm")["category"], "power-loss")
        self.assertEqual(self.house.detect("breaker keeps tripping")["category"], "electrical")
        self.assertEqual(self.house.detect("pipe burst under sink")["category"], "water-leak")
        self.assertEqual(self.house.detect("frozen pipes")["category"], "freeze")
        self.assertEqual(self.house.detect("mystery noise")["category"], "other")

    def test_empty_fault_refused(self) -> None:
        with self.assertRaises(HouseHealError):
            self.house.detect("   ")

    def test_general_and_incident_safety_complete(self) -> None:
        general = self.house.safety()
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(general.get(key), key)
        incident = self.house.detect("water leak under sink")
        specific = self.house.safety(incident["id"])
        self.assertEqual(specific["incident_id"], incident["id"])
        self.assertEqual(specific["category"], "water-leak")
        by_fault = self.house.safety("carbon monoxide alarm")
        self.assertEqual(by_fault["category"], "co")
        self.assertTrue(by_fault["sources"])


class HouseHealRerouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.house = HouseHeal(self.root, clock=FakeClock())
        self.power = self.house.detect("power is out")
        self.electrical = self.house.detect("breaker keeps tripping")
        self.gas = self.house.detect("propane smell in kitchen")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_options_without_choice_do_not_change_status(self) -> None:
        result = self.house.reroute(self.power["id"])
        self.assertIsNone(result["chosen"])
        self.assertEqual(result["status"], "detected")
        options = {row["option"] for row in result["options"]}
        self.assertIn("generator", options)
        self.assertIn("battery", options)
        self.assertIn("warming-center", options)

    def test_generator_reroute_has_safe_steps(self) -> None:
        result = self.house.reroute(self.power["id"], option="generator")
        self.assertEqual(result["chosen"], "generator")
        self.assertEqual(result["status"], "reroute_planned")
        steps = " ".join(step["detail"] + " " + step["title"] for step in result["steps"]).lower()
        self.assertIn("20 feet", steps)
        self.assertIn("never plug the generator into a wall outlet", steps)
        self.assertIn("carbon monoxide", steps)
        self.assertTrue(result["safety"]["sources"])
        stored = self.house.show(self.power["id"])
        self.assertEqual(stored["reroute"]["option"], "generator")

    def test_unsafe_options_refused(self) -> None:
        for option in ("backfeed", "plug-into-wall", "gas-oven-heat", "diy-mains", "bypass-breaker"):
            with self.subTest(option=option):
                with self.assertRaises(HouseHealRefused):
                    self.house.reroute(self.power["id"], option=option)
        with self.assertRaises(HouseHealRefused):
            self.house.reroute(self.power["id"], option="teleport")

    def test_critical_hazards_refuse_reroute(self) -> None:
        with self.assertRaises(HouseHealRefused):
            self.house.reroute(self.gas["id"], option="safe-heat")
        with self.assertRaises(HouseHealRefused):
            self.house.reroute(self.gas["id"])

    def test_electrical_only_allows_stop_options(self) -> None:
        info = self.house.reroute(self.electrical["id"])
        self.assertEqual(info["status"], "stop_and_get_help")
        self.assertEqual([row["option"] for row in info["options"]], ["electrician"])
        with self.assertRaises(HouseHealRefused):
            self.house.reroute(self.electrical["id"], option="replace-breaker")
        result = self.house.reroute(self.electrical["id"], option="electrician")
        self.assertEqual(result["chosen"], "electrician")
        self.assertEqual(result["status"], "stop_and_get_help")


class HouseHealGuideTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.house = HouseHeal(self.root, clock=FakeClock())
        self.power = self.house.detect("power is out")
        self.house.reroute(self.power["id"], option="battery")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_guide_and_complete_step_persist(self) -> None:
        guide = self.house.guide(self.power["id"])
        self.assertEqual(guide["incident_id"], self.power["id"])
        self.assertTrue(guide["steps"])
        self.assertTrue(all("number" in step and "detail" in step for step in guide["steps"]))
        first = self.house.complete_step(self.power["id"], 1, note="done")
        self.assertTrue(first["steps"][0]["done"])
        self.assertFalse(first["steps"][1]["done"])
        self.assertEqual(self.house.show(self.power["id"])["completed_steps"], [1])
        fresh = HouseHeal(self.root)
        self.assertEqual(fresh.show(self.power["id"])["completed_steps"], [1])
        self.assertTrue(fresh.guide(self.power["id"])["steps"][0]["done"])

    def test_invalid_step_refused(self) -> None:
        for step in (0, 99, "x"):
            with self.subTest(step=step):
                with self.assertRaises(HouseHealError):
                    self.house.complete_step(self.power["id"], step)


class HouseHealSwapVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.house = HouseHeal(self.root, clock=FakeClock())
        self.before = _photo(self.root / "before.jpg", b"before-photo-bytes")
        self.after = _photo(self.root / "after.jpg", b"after-photo-bytes")
        self.power = self.house.detect("power is out")
        self.electrical = self.house.detect("sparking outlet")
        self.gas = self.house.detect("gas leak")
        self.leak = self.house.detect("water leak under sink")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ready(self, incident, option=None):
        category = incident["category"]
        if category not in ("gas", "co", "fire", "smoke"):
            default = {
                "power-loss": "battery",
                "water-leak": "contain",
                "electrical": "electrician",
            }.get(category, "none")
            self.house.reroute(incident["id"], option=option or default)
        guide = self.house.guide(incident["id"])
        for step in guide["steps"]:
            if not step.get("done"):
                self.house.complete_step(incident["id"], step["number"])
        return self.house.show(incident["id"])

    def test_verify_refuses_without_reroute_or_completed_steps(self) -> None:
        result = self.house.verify(self.power["id"], checks_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_steps")
        for step in self.house.guide(self.power["id"])["steps"]:
            self.house.complete_step(self.power["id"], step["number"])
        result = self.house.verify(self.power["id"], checks_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_reroute")

    def test_same_photo_contents_refused_even_with_two_paths(self) -> None:
        copy = _photo(self.root / "before-copy.jpg", b"before-photo-bytes")
        with self.assertRaises(HouseHealError):
            self.house.add_swap(self.power["id"], "Battery", self.before, copy, confirmed=True)

    def test_add_swap_copies_hashes_and_keeps_originals(self) -> None:
        swap = self.house.add_swap(
            self.power["id"], "Backup battery", self.before, self.after, note="old battery weak"
        )
        self.assertFalse(swap["photo_verified"])
        self.assertFalse(swap["confirmed"])
        self.assertIn("not confirmed", swap["note_text"].lower())
        before_bytes = Path(self.before).read_bytes()
        after_bytes = Path(self.after).read_bytes()
        self.assertEqual(Path(self.before).read_bytes(), before_bytes)
        self.assertEqual(Path(self.after).read_bytes(), after_bytes)
        before_copy = self.root / swap["before"]["path"]
        after_copy = self.root / swap["after"]["path"]
        self.assertTrue(before_copy.is_file())
        self.assertTrue(after_copy.is_file())
        self.assertEqual(before_copy.read_bytes(), before_bytes)
        self.assertEqual(after_copy.read_bytes(), after_bytes)
        import hashlib

        self.assertEqual(swap["before"]["sha256"], hashlib.sha256(before_bytes).hexdigest())
        self.assertEqual(swap["after"]["sha256"], hashlib.sha256(after_bytes).hexdigest())
        self.assertEqual(self.house.list_swaps(self.power["id"])[0]["id"], swap["id"])

    def test_swap_requires_two_real_different_files(self) -> None:
        with self.assertRaises(HouseHealError):
            self.house.add_swap(self.power["id"], "Battery", self.before, self.before)
        with self.assertRaises(HouseHealError):
            self.house.add_swap(self.power["id"], "Battery", str(self.root / "missing.jpg"), self.after)
        link = self.root / "link.jpg"
        try:
            link.symlink_to(self.before)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(HouseHealError):
                self.house.add_swap(self.power["id"], "Battery", str(link), self.after)

    def test_confirmed_swap_is_photo_verified(self) -> None:
        swap = self.house.add_swap(
            self.power["id"], "Backup battery", self.before, self.after, confirmed=True
        )
        self.assertTrue(swap["photo_verified"])
        self.assertTrue(swap["confirmed"])
        self.assertIn("does not analyze", swap["note_text"].lower())
        self.assertIn("does not analyze", PHOTO_NOTE.lower())

    def test_verify_requires_photo_verified_swap_when_one_was_added(self) -> None:
        swap = self.house.add_swap(self.power["id"], "Backup battery", self.before, self.after)
        self._ready(self.power, "battery")
        result = self.house.verify(self.power["id"], checks_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_photo_verified_swap")
        confirmed = self.house.confirm_swap(self.power["id"], swap["id"])
        self.assertTrue(confirmed["photo_verified"])
        result = self.house.verify(self.power["id"], checks_confirmed=True)
        self.assertTrue(result["verified"])
        self.assertEqual(result["status"], "verified_owner_recorded")
        self.assertIn("not a safety certification", result["verification_note"].lower())
        self.assertEqual(result["incident"]["verification"]["swap_id"], swap["id"])
        self.assertEqual(result["incident"]["verification"]["qualified_signoff"], "")

    def test_verify_without_swap_passes_for_noncritical(self) -> None:
        self._ready(self.power, "battery")
        result = self.house.verify(self.power["id"], checks_confirmed=True, note="lights back on")
        self.assertTrue(result["verified"])
        self.assertEqual(result["status"], "verified_owner_recorded")
        self.assertIn("owner-recorded", result["message"].lower())

    def test_verify_needs_checks_confirmed(self) -> None:
        result = self.house.verify(self.power["id"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_checks")

    def test_qualified_signoff_for_electrical_and_gas(self) -> None:
        for incident in (self.electrical, self.gas):
            with self.subTest(category=incident["category"]):
                self._ready(incident)
                missing = self.house.verify(incident["id"], checks_confirmed=True)
                self.assertFalse(missing["verified"])
                self.assertEqual(missing["status"], "waiting_for_qualified_signoff")
                signed = self.house.verify(
                    incident["id"],
                    checks_confirmed=True,
                    qualified_signoff="River Electric, licensed electrician",
                )
                self.assertTrue(signed["verified"])
                self.assertEqual(signed["status"], "verified_owner_recorded")
                self.assertIn(
                    "licensed electrician", signed["incident"]["verification"]["qualified_signoff"]
                )
                self.assertEqual(signed["incident"]["category"], incident["category"])

    def test_unknown_swap_id_refused(self) -> None:
        self._ready(self.power, "battery")
        with self.assertRaises(HouseHealError):
            self.house.verify(self.power["id"], checks_confirmed=True, swap_id="nope")

    def test_leak_swap_required_only_after_added(self) -> None:
        self._ready(self.leak, "contain")
        result = self.house.verify(self.leak["id"], checks_confirmed=True)
        self.assertTrue(result["verified"])
        self.house.add_swap(self.leak["id"], "Supply line", self.before, self.after)
        result = self.house.verify(self.leak["id"], checks_confirmed=True)
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "waiting_for_photo_verified_swap")

    def test_persistence_across_instances(self) -> None:
        swap = self.house.add_swap(
            self.power["id"], "Backup battery", self.before, self.after, confirmed=True
        )
        self._ready(self.power, "battery")
        self.house.verify(self.power["id"], checks_confirmed=True, swap_id=swap["id"])
        fresh = HouseHeal(self.root)
        incident = fresh.show(self.power["id"])
        self.assertTrue(incident["verified"])
        self.assertEqual(incident["swaps"][0]["photo_verified"], True)
        self.assertEqual(len(fresh.list_incidents()), 4)


class HouseHealCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.before = _photo(self.root / "before.png", b"before")
        self.after = _photo(self.root / "after.png", b"after")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv):
        items = list(argv)
        if items and items[0] == "house-heal":
            items = items[1:]
        return _run([*items, "--workspace", str(self.root), "--json"])

    def test_power_loss_flow_json(self) -> None:
        code, out, _ = self._ws("house-heal", "detect", "power is out")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        ident = data["id"]
        code, out, _ = self._ws("house-heal", "reroute", ident, "--option", "generator")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["chosen"], "generator")
        code, out, _ = self._ws("house-heal", "guide", ident)
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["steps"])
        steps = json.loads(out)["steps"]
        for step in steps:
            code, out, _ = self._ws("house-heal", "step-done", ident, "--step", str(step["number"]))
            self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["steps"][0]["done"])
        code, out, _ = self._ws(
            "house-heal", "swap-add", ident, "--name", "Battery", "--before", self.before, "--after", self.after
        )
        self.assertEqual(code, 1, out)
        swap = json.loads(out)["swap"]
        self.assertFalse(swap["photo_verified"])
        code, out, _ = self._ws("house-heal", "verify", ident, "--checks-confirmed")
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["status"], "waiting_for_photo_verified_swap")
        code, out, _ = self._ws(
            "house-heal",
            "swap-add",
            ident,
            "--name",
            "Battery again",
            "--before",
            self.before,
            "--after",
            self.after,
            "--confirm",
        )
        self.assertEqual(code, 0, out)
        swap2 = json.loads(out)["swap"]
        self.assertTrue(swap2["photo_verified"])
        code, out, _ = self._ws(
            "house-heal", "verify", ident, "--checks-confirmed", "--swap-id", swap2["id"]
        )
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data["verified"])
        self.assertIn("not a safety certification", data["verification_note"].lower())

    def test_gas_detect_and_reroute_exit_codes(self) -> None:
        code, out, _ = self._ws("house-heal", "detect", "gas leak in kitchen")
        self.assertEqual(code, 1, out)
        data = json.loads(out)
        self.assertEqual(data["category"], "gas")
        self.assertTrue(data["ok"])
        ident = data["id"]
        code, out, _ = self._ws("house-heal", "reroute", ident, "--option", "safe-heat")
        self.assertEqual(code, 1, out)
        self.assertFalse(json.loads(out)["ok"])
        code, out, _ = self._ws("house-heal", "guide", ident)
        for step in json.loads(out)["steps"]:
            code, out, _ = self._ws("house-heal", "step-done", ident, "--step", str(step["number"]))
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("house-heal", "verify", ident, "--checks-confirmed")
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["status"], "waiting_for_qualified_signoff")

    def test_unsafe_reroute_cli(self) -> None:
        code, out, _ = self._ws("house-heal", "detect", "power is out")
        ident = json.loads(out)["id"]
        code, out, _ = self._ws("house-heal", "reroute", ident, "--option", "backfeed")
        self.assertEqual(code, 1, out)
        self.assertIn("refused", json.loads(out)["error"].lower())

    def test_read_actions(self) -> None:
        code, out, _ = self._ws("house-heal", "detect", "water leak under sink")
        ident = json.loads(out)["id"]
        for argv in (
            ("house-heal", "show", ident),
            ("house-heal", "list"),
            ("house-heal", "status"),
            ("house-heal", "safety", "carbon monoxide"),
            ("house-heal", "sources"),
        ):
            with self.subTest(argv=argv):
                code, out, _ = self._ws(*argv)
                self.assertEqual(code, 0, out)
                self.assertTrue(json.loads(out)["ok"])

    def test_bad_input_exit_two(self) -> None:
        code, out, _ = self._ws("house-heal", "detect")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("house-heal", "show", "missing")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("house-heal", "guide")
        self.assertEqual(code, 2, out)


class HouseHealPolicyTests(unittest.TestCase):
    def test_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent
        text = (root / "offgrid" / "field_househeal.py").read_text(encoding="utf-8")
        for needle in (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        ):
            self.assertNotIn(needle, text)

    def test_notes_state_limits(self) -> None:
        self.assertIn("does not certify", LIMITS.lower())
        self.assertIn("does not analyze", PHOTO_NOTE.lower())
        self.assertIn("not a safety certification", VERIFICATION_NOTE.lower())

    def test_all_cited_sources_are_official(self) -> None:
        for source_id in (
            "ready-power-outages",
            "redcross-generator-safety",
            "cdc-co",
            "cpsc-generator",
            "cdc-water-safe",
            "cdc-water-advisory",
            "nws-cold",
            "nws-heat",
            "usfa-smoke-alarms",
            "osha-1910-333",
            "medlineplus-first-aid",
        ):
            with self.subTest(source=source_id):
                record = field_sources.SOURCES[source_id]
                host = record["url"].split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                    host,
                )
                self.assertTrue(record["supports"].strip())


if __name__ == "__main__":
    unittest.main()
