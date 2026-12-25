"""Tests for the Round 11 priority-five field follow-ups."""

from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from offgrid import cli, field_sources
from offgrid import (
    field_batterywatch,
    field_heritage,
    field_iceload,
    field_laundry,
    field_migration,
    field_nightpower,
    field_roadreport,
    field_scrapmetal,
    field_skillmap,
    field_tankcoach,
)
from offgrid.field_convoy import Convoy

COMMANDS = (
    "ice-load",
    "laundry",
    "road-report",
    "heritage",
    "battery-watch",
    "tank-coach",
    "neighbor-skills",
    "migration",
    "scrap-metal",
    "night-power",
)

MODULES = (
    "field_p5common.py",
    "field_iceload.py",
    "field_laundry.py",
    "field_roadreport.py",
    "field_heritage.py",
    "field_batterywatch.py",
    "field_tankcoach.py",
    "field_skillmap.py",
    "field_migration.py",
    "field_scrapmetal.py",
    "field_nightpower.py",
)

SAFETY_MODULES = (
    field_iceload,
    field_laundry,
    field_roadreport,
    field_heritage,
    field_batterywatch,
    field_tankcoach,
    field_skillmap,
    field_migration,
    field_scrapmetal,
    field_nightpower,
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _data(out):
    return json.loads(out)


def _pair_rigs(*roots, radio, clock=None):
    owner = Convoy(roots[0], radio_path=radio, clock=clock)
    created = owner.create("Road convoy", "Rig A")
    if not created.get("in_convoy"):
        raise AssertionError("convoy create failed")
    invite = owner.invite_code()
    for index, root in enumerate(roots[1:], start=2):
        joined = Convoy(root, radio_path=radio, clock=clock).join(
            invite, consent=True, label=f"Rig {index}"
        )
        if not joined.get("in_convoy"):
            raise AssertionError("convoy join failed")


class Round11Priority5RegistrationTests(unittest.TestCase):
    def test_commands_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        banned = (
            "import urllib",
            "import requests",
            "import socket",
            "import http.client",
            "from urllib",
            "from http",
        )
        for filename in MODULES:
            text = (root / filename).read_text(encoding="utf-8")
            for needle in banned:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)

    def test_new_and_all_sources_use_official_hosts(self) -> None:
        expected = {
            "nws-snowloads",
            "nws-snow",
            "nws-ice-dams",
            "nws-shoveling",
            "cdc-cistern-safety",
            "cdc-bleach-safety",
            "cdc-laundry",
        }
        self.assertTrue(expected.issubset(field_sources.ROUND11_SOURCES))
        for source_id, row in field_sources.SOURCES.items():
            with self.subTest(source=source_id):
                url = row["url"]
                self.assertTrue(url.startswith("https://"), url)
                host = url.split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in field_sources.OFFICIAL_HOSTS),
                    f"{source_id} host is not official: {host}",
                )
                for key in ("publisher", "title", "supports"):
                    self.assertTrue(row[key].strip(), key)

    def test_every_safety_block_is_complete(self) -> None:
        for module in SAFETY_MODULES:
            with self.subTest(module=module.__name__):
                block = module.SAFETY
                for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(block.get(key), key)
                self.assertTrue(block["sources"])
                for source in block["sources"]:
                    self.assertTrue(source["url"].startswith("https://"), source["url"])


class Round11Priority5FlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv, root=None):
        return _run([*argv, "--workspace", str(root or self.root), "--json"])

    def test_ice_load_estimates_and_flags_signs(self) -> None:
        code, out, _ = self._ws("ice-load", "site-add", "Cabin roof", "--limit-psf", "20")
        self.assertEqual(code, 0, out)
        site = _data(out)["site"]
        self.assertEqual(site["limit_psf"], 20.0)
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "2"
        )
        self.assertEqual(code, 0, out)
        reading = _data(out)["reading"]
        self.assertEqual(reading["estimated_psf"], 10.4)
        self.assertFalse(_data(out)["alerts"])
        code, out, _ = self._ws(
            "ice-load",
            "reading-add",
            "--site",
            site["id"],
            "--water-inches",
            "4",
            "--signs",
            "sagging",
        )
        self.assertEqual(code, 1, out)
        data = _data(out)
        self.assertEqual(data["reading"]["estimated_psf"], 20.8)
        kinds = {alert["type"] for alert in data["alerts"]}
        self.assertIn("structural_warning", kinds)
        self.assertIn("owner_limit_reached", kinds)
        self.assertIn("stop_and_get_help", data["alerts"][0]["safety"])
        code, out, _ = _run(
            ["ice-load", "show", "--site", site["id"], "--workspace", str(self.root)]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("STOP AND GET HELP", out.upper())

    def test_ice_load_without_owner_limit_makes_no_limit_claim(self) -> None:
        code, out, _ = self._ws("ice-load", "site-add", "Shed")
        self.assertEqual(code, 0, out)
        site = _data(out)["site"]
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "1"
        )
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertEqual(data["reading"]["estimated_psf"], 5.2)
        self.assertFalse(data["limit_known"])
        self.assertFalse(data["alerts"])

    def test_laundry_consent_overlap_and_cancel_history(self) -> None:
        code, out, _ = self._ws("laundry", "machine-add", "Washer 1", "--location", "North wall")
        self.assertEqual(code, 0, out)
        machine = _data(out)["machine"]
        args = (
            "laundry",
            "reserve",
            "--machine",
            machine["id"],
            "--person",
            "Ana",
            "--date",
            "2030-01-01",
            "--start",
            "09:00",
            "--end",
            "10:00",
        )
        code, out, _ = self._ws(*args)
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws(*args, "--consent")
        self.assertEqual(code, 0, out)
        first = _data(out)["reservation"]
        code, out, _ = self._ws(*args, "--consent")
        self.assertEqual(code, 1, out)
        self.assertIn("overlaps", _data(out)["error"])
        code, out, _ = self._ws(
            "laundry",
            "reserve",
            "--machine",
            machine["id"],
            "--person",
            "Ana",
            "--date",
            "2026-99-99",
            "--start",
            "11:00",
            "--end",
            "12:00",
            "--consent",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("YYYY-MM-DD", _data(out)["error"])
        code, out, _ = self._ws("laundry", "reserve-cancel", "--reservation", first["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["reservation"]["status"], "cancelled")
        code, out, _ = self._ws("laundry", "reservation-list")
        self.assertEqual(code, 0, out)
        rows = _data(out)["reservations"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "cancelled")

    def test_road_report_consent_mesh_timestamp_confidence_and_stale(self) -> None:
        radio = self.root / "shared-radio.jsonl"
        ws_a = self.root / "a"
        ws_b = self.root / "b"
        _pair_rigs(ws_a, ws_b, radio=radio)
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--radio-path", str(radio), root=ws_a
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws_a
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["sharing"])
        code, out, _ = self._ws(
            "road-report",
            "report",
            "Creek crossing",
            "--condition",
            "flooded",
            "--confidence",
            "high",
            "--observed-at",
            "2020-01-01T00:00:00Z",
            "--radio-path",
            str(radio),
            root=ws_a,
        )
        self.assertEqual(code, 0, out)
        sent = _data(out)
        self.assertTrue(sent["sent"])
        self.assertTrue(sent["report"]["id"])
        radio_text = radio.read_text(encoding="utf-8")
        self.assertNotIn("Creek crossing", radio_text)
        self.assertIn("tp-road", radio_text)
        code, out, _ = self._ws(
            "road-report", "receive", "--radio-path", str(radio), root=ws_b
        )
        self.assertEqual(code, 0, out)
        received = _data(out)
        self.assertEqual(received["added"], 1)
        row = received["reports"][0]
        self.assertEqual(row["location"], "Creek crossing")
        self.assertEqual(row["condition"], "flooded")
        self.assertEqual(row["confidence"], "high")
        self.assertEqual(row["observed_at"], "2020-01-01T00:00:00Z")
        self.assertTrue(row["received_at"])
        self.assertTrue(row["stale"])
        self.assertEqual(row["sender"], "Rig A")
        code, out, _ = self._ws(
            "road-report", "status", "--radio-path", str(radio), root=ws_b
        )
        self.assertEqual(code, 0, out)
        self.assertIn(row["id"], out)
        self.assertTrue(_data(out)["paired"])

    def test_heritage_consent_revoke_hides_without_deleting(self) -> None:
        code, out, _ = self._ws("heritage", "elder-add", "Elder One")
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws(
            "heritage", "elder-add", "Elder One", "--consent", "--consent-by", "Elder One"
        )
        self.assertEqual(code, 0, out)
        elder = _data(out)["elder"]
        base = (
            "heritage",
            "demo-add",
            "--elder",
            elder["id"],
            "--skill",
            "Basket weaving",
            "--steps",
            "Soak reeds, weave base, finish rim.",
        )
        code, out, _ = self._ws(*base)
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws(*base, "--consent")
        self.assertEqual(code, 0, out)
        demo = _data(out)["demo"]
        code, out, _ = self._ws("heritage", "elder-revoke", elder["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("heritage", "demo-show", demo["id"])
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws("heritage", "status")
        self.assertEqual(code, 0, out)
        status = _data(out)
        self.assertEqual(status["demo_count"], 0)
        self.assertEqual(len(status["demos"]), 1)
        self.assertTrue(status["safety"]["sources"])

    def test_battery_watch_owner_limit_and_failure_event(self) -> None:
        code, out, _ = self._ws(
            "battery-watch",
            "pack-add",
            "House bank",
            "--chemistry",
            "li-ion",
            "--limit-c",
            "50",
        )
        self.assertEqual(code, 0, out)
        pack = _data(out)["pack"]
        code, out, _ = self._ws(
            "battery-watch",
            "reading-add",
            "--pack",
            pack["id"],
            "--temp-c",
            "30",
        )
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["alerts"])
        code, out, _ = self._ws(
            "battery-watch",
            "reading-add",
            "--pack",
            pack["id"],
            "--temp-c",
            "55",
        )
        self.assertEqual(code, 1, out)
        data = _data(out)
        self.assertEqual(data["reading"]["delta_c"], 25.0)
        self.assertIn("owner_temp_limit_reached", {a["type"] for a in data["alerts"]})
        code, out, _ = self._ws(
            "battery-watch",
            "reading-add",
            "--pack",
            pack["id"],
            "--temp-c",
            "31",
            "--event",
            "smoke",
        )
        self.assertEqual(code, 1, out)
        data = _data(out)
        self.assertIn("battery_failure_event", {a["type"] for a in data["alerts"]})
        self.assertIn("get everyone out", data["alerts"][0]["safety"]["stop_and_get_help"].lower())
        code, out, _ = self._ws(
            "battery-watch",
            "reading-add",
            "--pack",
            pack["id"],
            "--temp-c",
            "25",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("battery-watch", "status")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["critical_count"], 1)
        self.assertTrue(_data(out)["packs"][0]["has_critical"])
        code, out, _ = self._ws("battery-watch", "acknowledge", "--pack", pack["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["cleared_alert_count"], 2)
        code, out, _ = self._ws("battery-watch", "status")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["critical_count"], 0)
        code, out, _ = self._ws(
            "battery-watch",
            "reading-add",
            "--pack",
            pack["id"],
            "--temp-c",
            "26",
            "--event",
            "odor",
        )
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws("battery-watch", "status")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["critical_count"], 1)

    def test_tank_coach_refusals_and_cdc_dose(self) -> None:
        code, out, _ = self._ws(
            "tank-coach", "tank-add", "Rain cistern", "--source", "untreated", "--gallons", "500"
        )
        self.assertEqual(code, 0, out)
        untreated = _data(out)["tank"]
        args = (
            "tank-coach",
            "plan",
            "--tank",
            untreated["id"],
            "--water-gallons",
            "400",
            "--reason",
            "official",
            "--label-confirmed",
            "--treatment-isolated",
        )
        code, out, _ = self._ws(*args)
        self.assertEqual(code, 1, out)
        self.assertIn("untreated", _data(out)["error"])
        code, out, _ = self._ws(
            "tank-coach", "tank-add", "House cistern", "--source", "treated", "--gallons", "500"
        )
        self.assertEqual(code, 0, out)
        tank = _data(out)["tank"]
        base = (
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "400",
            "--bleach-percent",
            "6",
            "--reason",
            "evacuated",
        )
        code, out, _ = self._ws(*base)
        self.assertEqual(code, 1, out)
        self.assertIn("label", _data(out)["error"].lower())
        code, out, _ = self._ws(*base, "--label-confirmed", "--treatment-isolated")
        self.assertEqual(code, 0, out)
        plan = _data(out)["plan"]
        self.assertEqual(plan["bleach_cups"], 12.0)
        self.assertTrue(any("12 hours" in step for step in plan["steps"]))
        self.assertTrue(any("sanitary sewer" in step for step in plan["steps"]))
        self.assertTrue(any("no chlorine smell remains" in step for step in plan["steps"]))
        code, out, _ = self._ws(
            *base, "--bleach-percent", "12", "--label-confirmed", "--treatment-isolated"
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])

    def test_neighbor_skills_opt_in_map_and_revoke(self) -> None:
        args = (
            "neighbor-skills",
            "neighbor-add",
            "Sam",
            "--consent-by",
            "Sam",
            "--area",
            "East row",
            "--grid",
            "B3",
            "--skills",
            "first aid, cooking",
        )
        code, out, _ = self._ws(*args)
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws(*args, "--consent")
        self.assertEqual(code, 0, out)
        neighbor = _data(out)["neighbor"]
        code, out, _ = self._ws("neighbor-skills", "map")
        self.assertEqual(code, 0, out)
        map_data = _data(out)
        self.assertEqual(map_data["opt_in_count"], 1)
        self.assertEqual(map_data["areas"][0]["area"], "East row")
        self.assertIn("Sam", out)
        code, out, _ = self._ws(
            "neighbor-skills",
            "neighbor-add",
            "Pat",
            "--consent",
            "--consent-by",
            "Pat",
            "--skills",
            "meals",
            "--grid",
            "40.1,-105.2",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("not a GPS", _data(out)["error"])
        code, out, _ = self._ws("neighbor-skills", "neighbor-revoke", neighbor["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("neighbor-skills", "map")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["opt_in_count"], 0)
        code, out, _ = self._ws("neighbor-skills", "neighbor-list", "--all")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(_data(out)["neighbors"]), 1)
        self.assertFalse(_data(out)["neighbors"][0]["consent"])

    def test_migration_dates_checklist_and_phase(self) -> None:
        code, out, _ = self._ws(
            "migration",
            "plan-add",
            "Winter move",
            "--from",
            "North camp",
            "--to",
            "South camp",
            "--depart",
            "2030-01-10",
            "--return",
            "2030-03-10",
            "--household",
            "2",
        )
        self.assertEqual(code, 0, out)
        plan = _data(out)["plan"]
        code, out, _ = self._ws(
            "migration",
            "plan-show",
            "--plan",
            plan["id"],
            "--on",
            "2030-01-01",
        )
        self.assertEqual(code, 0, out)
        shown = _data(out)["plan"]
        self.assertEqual(shown["days_until_departure"], 9)
        self.assertEqual(shown["phase"], "before_departure")
        self.assertFalse(shown["complete"])
        code, out, _ = self._ws(
            "migration",
            "checklist-set",
            "--plan",
            plan["id"],
            "--key",
            "route_weather",
            "--done",
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["plan"]["checklist"]["route_weather"])
        code, out, _ = self._ws("migration", "plan-close", plan["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("migration", "plan-list")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["plans"], [])
        code, out, _ = self._ws("migration", "plan-list", "--all")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(_data(out)["plans"]), 1)

    def test_scrap_metal_possible_match_and_cut_refusals(self) -> None:
        code, out, _ = self._ws(
            "scrap-metal",
            "item-add",
            "Red wire",
            "--color",
            "red",
            "--magnet",
            "no",
            "--spark",
            "none",
            "--weight",
            "medium",
        )
        self.assertEqual(code, 0, out)
        item = _data(out)["item"]
        code, out, _ = self._ws("scrap-metal", "identify", "--item", item["id"])
        self.assertEqual(code, 0, out)
        data = _data(out)
        metals = [row["metal"] for row in data["matches"]]
        self.assertIn("copper", metals)
        self.assertIn("not proof", data["note"].lower())
        code, out, _ = self._ws(
            "scrap-metal", "cut-plan", "--item", item["id"], "--method", "shears"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["allowed"])
        self.assertTrue(_data(out)["plan"]["refusals"] == [])
        code, out, _ = self._ws(
            "scrap-metal",
            "cut-plan",
            "--item",
            item["id"],
            "--method",
            "torch",
            "--sealed",
        )
        self.assertEqual(code, 1, out)
        plan = _data(out)["plan"]
        self.assertFalse(plan["allowed"])
        self.assertGreaterEqual(len(plan["refusals"]), 2)
        code, out, _ = self._ws(
            "scrap-metal",
            "cut-plan",
            "--item",
            item["id"],
            "--method",
            "grinder",
            "--painted",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("painted", " ".join(_data(out)["plan"]["refusals"]).lower())
        code, out, _ = self._ws("scrap-metal", "cut-plan", "--method", "shears")
        self.assertEqual(code, 2, out)
        self.assertIn("item id", _data(out)["error"].lower())

    def test_night_power_priority_budget_and_no_hardware(self) -> None:
        for name, watts, priority in (
            ("Medical device", "100", "critical"),
            ("Fridge", "300", "comfort"),
            ("Space heater", "200", "deferrable"),
        ):
            code, out, _ = self._ws(
                "night-power",
                "load-add",
                name,
                "--watts",
                watts,
                "--priority",
                priority,
                "--hours",
                "8",
            )
            self.assertEqual(code, 0, out)
        args = (
            "night-power",
            "mode-enable",
            "--start",
            "22:00",
            "--end",
            "06:00",
            "--budget-watts",
            "500",
        )
        code, out, _ = self._ws(*args)
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws(*args, "--consent")
        self.assertEqual(code, 0, out)
        note = _data(out)["note"].lower()
        self.assertIn("no circuit", note)
        self.assertIn("switched", note)
        code, out, _ = self._ws("night-power", "plan", "--at", "23:00")
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertTrue(data["in_night_window"])
        self.assertFalse(data["hardware_control"])
        selected = {row["name"] for row in data["selected"]}
        self.assertEqual(selected, {"Medical device", "Fridge"})
        self.assertEqual([row["name"] for row in data["deferred"]], ["Space heater"])
        self.assertEqual(data["selected_watts"], 400.0)
        self.assertEqual(data["estimated_energy_wh"], 3200.0)
        code, out, _ = self._ws("night-power", "plan", "--at", "12:00")
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertFalse(data["in_night_window"])
        self.assertEqual({row["name"] for row in data["selected"]}, {"Medical device"})
        self.assertIn("outside the night window", " ".join(data["warnings"]).lower())
        self.assertIn("offgrid quiet", data["note"].lower())

    def test_road_report_receive_refuses_at_cap_without_trimming(self) -> None:
        ws_a = self.root / "a"
        ws_b = self.root / "b"
        radio = self.root / "radio.jsonl"
        _pair_rigs(ws_a, ws_b, radio=radio)
        state_dir = ws_b / ".offgrid" / "field"
        old_rows = [
            {
                "id": f"road-old-{i}",
                "location": "Old road",
                "condition": "wet",
                "confidence": "low",
                "observed_at": "2026-01-01T00:00:00Z",
                "sent_at": "2026-01-01T00:00:00Z",
                "received_at": "2026-01-01T00:00:00Z",
                "notes": "",
                "sender": "Neighbor",
                "origin": "received",
            }
            for i in range(300)
        ]
        (state_dir / "roadreport.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "share_consent_at": "",
                    "stale_minutes": 120,
                    "own_reports": [],
                    "reports": old_rows,
                    "seen_ids": [],
                }
            ),
            encoding="utf-8",
        )
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws_a
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "road-report",
            "report",
            "New road",
            "--condition",
            "ice",
            "--confidence",
            "high",
            "--observed-at",
            "2026-12-25T00:00:00Z",
            "--radio-path",
            str(radio),
            root=ws_a,
        )
        self.assertEqual(code, 0, out)
        new_id = _data(out)["report"]["id"]
        code, out, _ = self._ws(
            "road-report", "receive", "--radio-path", str(radio), root=ws_b
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no reports were deleted", _data(out)["error"].lower())
        saved = json.loads((state_dir / "roadreport.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["reports"]), 300)
        self.assertNotIn(new_id, {row["id"] for row in saved["reports"]})

    def test_battery_readings_refuse_at_global_cap_without_trimming(self) -> None:
        state_dir = self.root / ".offgrid" / "field"
        state_dir.mkdir(parents=True)
        readings = [
            {
                "id": f"temp-old-{i}",
                "pack_id": "pack-a",
                "at": "2026-01-01T00:00:00Z",
                "temp_c": 20.0,
                "delta_c": None,
                "event": "none",
                "note": "",
                "alerts": [],
            }
            for i in range(1000)
        ]
        (state_dir / "batterywatch.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "packs": [
                        {
                            "id": "pack-a",
                            "name": "Pack A",
                            "chemistry": "li-ion",
                            "location": "",
                            "limit_c": None,
                            "note": "",
                            "created_at": "2026-01-01T00:00:00Z",
                        },
                        {
                            "id": "pack-b",
                            "name": "Pack B",
                            "chemistry": "li-ion",
                            "location": "",
                            "limit_c": None,
                            "note": "",
                            "created_at": "2026-01-01T00:00:00Z",
                        },
                    ],
                    "readings": readings,
                }
            ),
            encoding="utf-8",
        )
        code, out, _ = self._ws(
            "battery-watch", "reading-add", "--pack", "pack-b", "--temp-c", "25"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no readings were deleted", _data(out)["error"].lower())
        saved = json.loads((state_dir / "batterywatch.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["readings"]), 1000)
        self.assertEqual(saved["readings"][0]["id"], "temp-old-0")

    def test_scrap_cut_plan_refuses_at_cap_without_trimming(self) -> None:
        state_dir = self.root / ".offgrid" / "field"
        state_dir.mkdir(parents=True)
        old_plans = [
            {
                "id": f"cut-old-{i}",
                "item_id": "scrap-1",
                "item_name": "Pipe",
                "method": "none",
                "allowed": True,
                "refusals": [],
                "warnings": [],
                "note": "",
                "created_at": "2026-01-01T00:00:00Z",
            }
            for i in range(300)
        ]
        (state_dir / "scrapmetal.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "items": [
                        {
                            "id": "scrap-1",
                            "name": "Pipe",
                            "color": "gray",
                            "magnet": "yes",
                            "spark": "short",
                            "weight": "medium",
                            "description": "",
                            "created_at": "2026-01-01T00:00:00Z",
                        }
                    ],
                    "cut_plans": old_plans,
                }
            ),
            encoding="utf-8",
        )
        code, out, _ = self._ws(
            "scrap-metal", "cut-plan", "--item", "scrap-1", "--method", "shears"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("no cut plans were deleted", _data(out)["error"].lower())
        saved = json.loads((state_dir / "scrapmetal.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["cut_plans"]), 300)
        self.assertEqual(saved["cut_plans"][0]["id"], "cut-old-0")


class Round11Priority5ReviewFixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _ws(self, *argv, root=None):
        return _run([*argv, "--workspace", str(root or self.root), "--json"])

    @staticmethod
    def _strict_json(text):
        def _reject(constant):
            raise ValueError("non-finite JSON constant: " + constant)

        return json.loads(text, parse_constant=_reject)

    def test_docs_help_and_parser_action_lists_match(self) -> None:
        parser = cli.build_parser()
        sub = next(
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        docs = (
            Path(__file__).resolve().parent.parent / "docs" / "FIELD_TOOLS.md"
        ).read_text(encoding="utf-8")
        for command in COMMANDS:
            with self.subTest(command=command):
                choices = None
                for action in sub.choices[command]._actions:
                    if action.dest == "action" and getattr(action, "choices", None):
                        choices = list(action.choices)
                self.assertIsNotNone(choices)
                help_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", cli.HELP)
                docs_match = re.search(rf"offgrid {re.escape(command)} \[([^\]]+)\]", docs)
                self.assertIsNotNone(help_match, command)
                self.assertIsNotNone(docs_match, command)
                self.assertEqual(help_match.group(1).split("|"), choices)
                self.assertEqual(docs_match.group(1).split("|"), choices)

    def test_road_report_requires_pairing_and_encrypts_envelopes(self) -> None:
        radio = self.root / "radio.jsonl"
        ws = self.root / "a"
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        self.assertIn("convoy", _data(out)["error"].lower())
        code, out, _ = self._ws("road-report", "receive", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 1, out)
        self.assertIn("convoy", _data(out)["error"].lower())
        code, out, _ = self._ws("road-report", "status", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["paired"])
        self.assertFalse(_data(out)["sharing"])
        _pair_rigs(ws, radio=radio)
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "road-report",
            "report",
            "Secret crossing",
            "--condition",
            "flooded",
            "--notes",
            "hidden note",
            "--observed-at",
            "2026-12-25T00:00:00Z",
            "--radio-path",
            str(radio),
            root=ws,
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["sent"])
        text = radio.read_text(encoding="utf-8")
        self.assertNotIn("Secret crossing", text)
        self.assertNotIn("hidden note", text)
        self.assertIn("tp-road", text)

    def test_road_report_queued_report_sends_on_flush_and_dedupes(self) -> None:
        ws_a = self.root / "a"
        ws_b = self.root / "b"
        radio = self.root / "radio.jsonl"
        _pair_rigs(ws_a, ws_b, radio=radio)
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws_a
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["sharing"])
        radio.mkdir()
        code, out, _ = self._ws(
            "road-report",
            "report",
            "Queued road",
            "--condition",
            "debris",
            "--radio-path",
            str(radio),
            root=ws_a,
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["queued"])
        self.assertFalse(_data(out)["sent"])
        radio.rmdir()
        code, out, _ = self._ws("road-report", "flush", "--radio-path", str(radio), root=ws_a)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["sent"], 1)
        self.assertEqual(_data(out)["failed"], 0)
        code, out, _ = self._ws("road-report", "board", "--radio-path", str(radio), root=ws_a)
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["reports"][0]["sent"])
        self.assertFalse(_data(out)["reports"][0]["queued"])
        code, out, _ = self._ws("road-report", "receive", "--radio-path", str(radio), root=ws_b)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["added"], 1)
        code, out, _ = self._ws("road-report", "receive", "--radio-path", str(radio), root=ws_b)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["added"], 0)
        self.assertEqual(len(_data(out)["reports"]), 1)

    def test_road_report_flush_does_not_claim_sent_when_outbox_row_is_gone(self) -> None:
        ws_a = self.root / "a"
        ws_b = self.root / "b"
        radio = self.root / "radio.jsonl"
        _pair_rigs(ws_a, ws_b, radio=radio)
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws_a
        )
        self.assertEqual(code, 0, out)
        radio.mkdir()
        code, out, _ = self._ws(
            "road-report",
            "report",
            "Queued road",
            "--condition",
            "debris",
            "--radio-path",
            str(radio),
            root=ws_a,
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["queued"])
        radio.rmdir()
        # Telepathy share-off drops the outbox row behind road-report's back.
        code, out, _ = self._ws("telepathy", "share", "road", "--off", root=ws_a)
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("road-report", "board", "--radio-path", str(radio), root=ws_a)
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["reports"][0]["queued"])
        code, out, _ = self._ws("telepathy", "share", "road", "--on", "--consent", root=ws_a)
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("road-report", "flush", "--radio-path", str(radio), root=ws_a)
        self.assertEqual(code, 0, out)
        flushed = _data(out)
        self.assertEqual(flushed["sent"], 0)
        self.assertEqual(flushed["dropped"], 1)
        self.assertFalse(radio.exists())
        code, out, _ = self._ws("road-report", "board", "--radio-path", str(radio), root=ws_a)
        self.assertEqual(code, 0, out)
        row = _data(out)["reports"][0]
        self.assertFalse(row["sent"])
        self.assertFalse(row["queued"])

    def test_road_report_future_observed_time_is_flagged(self) -> None:
        now = [1_700_000_000.0]  # 2023-11-14T22:13:20Z
        radio = self.root / "radio.jsonl"
        a_root = self.root / "sender"
        b_root = self.root / "receiver"
        _pair_rigs(a_root, b_root, radio=radio, clock=lambda: now[0])
        sender = field_roadreport.RoadReporter(a_root, radio_path=radio, clock=lambda: now[0])
        sender.share(True, consent=True)
        sent = sender.report("Future road", "wet", observed_at="2023-11-15T02:00:00+00:00")
        self.assertTrue(sent["sent"])
        receiver = field_roadreport.RoadReporter(b_root, radio_path=radio, clock=lambda: now[0])
        self.assertEqual(receiver.receive()["added"], 1)
        row = receiver.board()[0]
        self.assertTrue(row["future"])
        self.assertFalse(row["stale"])
        self.assertEqual(receiver.status()["future_count"], 1)

    def test_scrap_cut_plan_without_method_is_refused(self) -> None:
        code, out, _ = self._ws(
            "scrap-metal", "item-add", "Clean pipe", "--color", "gray", "--magnet", "yes", "--spark", "short"
        )
        self.assertEqual(code, 0, out)
        item = _data(out)["item"]
        code, out, _ = self._ws("scrap-metal", "cut-plan", "--item", item["id"])
        self.assertEqual(code, 1, out)
        data = _data(out)
        self.assertFalse(data["allowed"])
        self.assertIn("no cutting method", " ".join(data["plan"]["refusals"]).lower())

    def test_history_actions_and_skill_filter(self) -> None:
        code, out, _ = self._ws("battery-watch", "pack-add", "Pack", "--limit-c", "50")
        pack = _data(out)["pack"]
        code, out, _ = self._ws(
            "battery-watch", "reading-add", "--pack", pack["id"], "--temp-c", "55", "--event", "smoke"
        )
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws("battery-watch", "history", "--pack", pack["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(_data(out)["readings"]), 1)
        state_path = self.root / ".offgrid" / "field" / "batterywatch.json"
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        saved["packs"][0]["alerts_acknowledged_count"] = "not-a-number"
        state_path.write_text(json.dumps(saved), encoding="utf-8")
        code, out, _ = self._ws("battery-watch", "acknowledge", "--pack", pack["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["cleared_alert_count"], 2)
        code, out, _ = self._ws(
            "tank-coach", "tank-add", "Tank", "--source", "treated", "--gallons", "500"
        )
        tank = _data(out)["tank"]
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "100",
            "--bleach-percent",
            "6",
            "--reason",
            "official",
            "--label-confirmed",
            "--treatment-isolated",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("tank-coach", "history")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(_data(out)["plans"]), 1)
        for name, skill in (("Ana", "cooking"), ("Ben", "carpentry")):
            code, out, _ = self._ws(
                "neighbor-skills",
                "neighbor-add",
                name,
                "--consent",
                "--consent-by",
                name,
                "--skills",
                skill,
            )
            self.assertEqual(code, 0, out)
        code, out, _ = self._ws("neighbor-skills", "map", "--skill", "cook")
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertEqual(data["opt_in_count"], 1)
        self.assertEqual(data["areas"][0]["neighbors"][0]["name"], "Ana")

    def test_status_safety_and_sources_work_for_all_commands(self) -> None:
        for command in COMMANDS:
            with self.subTest(command=command):
                code, out, _ = self._ws(command, "status")
                self.assertEqual(code, 0, out)
                self.assertTrue(_data(out)["ok"])
                self.assertTrue(_data(out)["safety"]["stop_and_get_help"])
                self.assertTrue(_data(out)["sources"])
                code, out, _ = self._ws(command, "safety")
                self.assertEqual(code, 0, out)
                self.assertTrue(_data(out)["stop_and_get_help"])
                self.assertTrue(_data(out)["sources"])
                code, out, _ = self._ws(command, "sources")
                self.assertEqual(code, 0, out)
                self.assertTrue(_data(out)["sources"])

    def test_night_power_over_budget_warning_and_mode_disable(self) -> None:
        code, out, _ = self._ws(
            "night-power", "load-add", "Oxygen concentrator", "--watts", "600", "--priority", "critical"
        )
        self.assertEqual(code, 0, out)
        load = _data(out)["load"]
        code, out, _ = self._ws(
            "night-power", "mode-enable", "--start", "22:00", "--end", "06:00", "--budget-watts", "500", "--consent"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("night-power", "plan", "--at", "23:00")
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertEqual([row["name"] for row in data["selected"]], ["Oxygen concentrator"])
        self.assertTrue(any("exceed" in warning for warning in data["warnings"]))
        self.assertFalse(data["hardware_control"])
        code, out, _ = self._ws("night-power", "load-disable", "--load", load["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("night-power", "mode-disable")
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["mode"]["enabled"])
        self.assertEqual(_data(out)["mode"]["consent_at"], "")
        code, out, _ = self._ws("night-power", "status")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["load_count"], 0)
        self.assertEqual(_data(out)["inactive_load_count"], 1)

    def test_migration_undone_and_closed_plan_refusal(self) -> None:
        code, out, _ = self._ws(
            "migration",
            "plan-add",
            "Winter move",
            "--from",
            "North camp",
            "--to",
            "South camp",
            "--depart",
            "2030-01-10",
            "--return",
            "2030-03-10",
        )
        self.assertEqual(code, 0, out)
        plan = _data(out)["plan"]
        code, out, _ = self._ws(
            "migration", "checklist-set", "--plan", plan["id"], "--key", "route_weather", "--done"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["plan"]["checklist"]["route_weather"])
        code, out, _ = self._ws(
            "migration", "checklist-set", "--plan", plan["id"], "--key", "route_weather", "--undone"
        )
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["plan"]["checklist"]["route_weather"])
        code, out, _ = self._ws("migration", "plan-close", plan["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws(
            "migration", "checklist-set", "--plan", plan["id"], "--key", "route_weather", "--done"
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws("migration", "plan-close", plan["id"])
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])

    def test_nonfinite_numbers_are_refused_without_bad_state(self) -> None:
        code, out, _ = self._ws("ice-load", "site-add", "Roof", "--limit-psf", "nan")
        self.assertEqual(code, 2, out)
        self.assertIn("finite", _data(out)["error"])
        code, out, _ = self._ws("ice-load", "site-add", "Roof", "--area-sqft", "inf")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("ice-load", "site-add", "Roof")
        self.assertEqual(code, 0, out)
        site = _data(out)["site"]
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "nan"
        )
        self.assertEqual(code, 2, out)
        self.assertIn("finite", _data(out)["error"])
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "1", "--depth-inches", "inf"
        )
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "1"
        )
        self.assertEqual(code, 0, out)

        code, out, _ = self._ws("battery-watch", "pack-add", "Bank", "--limit-c", "inf")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws("battery-watch", "pack-add", "Bank", "--limit-c=-100")
        self.assertEqual(code, 0, out)
        pack = _data(out)["pack"]
        self.assertEqual(pack["limit_c"], -100.0)
        code, out, _ = self._ws(
            "battery-watch", "reading-add", "--pack", pack["id"], "--temp-c", "nan"
        )
        self.assertEqual(code, 2, out)
        self.assertIn("finite", _data(out)["error"])

        code, out, _ = self._ws(
            "tank-coach", "tank-add", "Tank", "--source", "treated", "--gallons", "nan"
        )
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws(
            "tank-coach", "tank-add", "Tank", "--source", "treated", "--gallons", "500"
        )
        self.assertEqual(code, 0, out)
        tank = _data(out)["tank"]
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "400",
            "--bleach-percent",
            "nan",
            "--reason",
            "official",
            "--label-confirmed",
            "--treatment-isolated",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("finite", _data(out)["error"])
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "inf",
            "--reason",
            "official",
            "--label-confirmed",
            "--treatment-isolated",
        )
        self.assertEqual(code, 2, out)

        code, out, _ = self._ws("night-power", "load-add", "Fridge", "--watts", "nan")
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws(
            "night-power", "load-add", "Fridge", "--watts", "300", "--hours", "inf"
        )
        self.assertEqual(code, 2, out)
        code, out, _ = self._ws(
            "night-power",
            "mode-enable",
            "--start",
            "22:00",
            "--end",
            "06:00",
            "--budget-watts",
            "nan",
            "--consent",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("finite", _data(out)["error"])

        state_dir = self.root / ".offgrid" / "field"
        written = list(state_dir.glob("*.json"))
        self.assertTrue(written)
        for path in written:
            with self.subTest(path=path.name):
                self._strict_json(path.read_text(encoding="utf-8"))

    def test_road_report_flush_does_not_send_after_sharing_is_off(self) -> None:
        ws = self.root / "a"
        radio = self.root / "radio.jsonl"
        _pair_rigs(ws, radio=radio)
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws
        )
        self.assertEqual(code, 0, out)
        radio.mkdir()
        code, out, _ = self._ws(
            "road-report",
            "report",
            "Creek crossing",
            "--condition",
            "flooded",
            "--radio-path",
            str(radio),
            root=ws,
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["queued"])
        radio.rmdir()
        code, out, _ = self._ws("road-report", "share", "--off", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["cleared_queued"], 1)
        code, out, _ = self._ws("road-report", "flush", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["sent"], 0)
        self.assertFalse(radio.exists())
        code, out, _ = self._ws("road-report", "board", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 0, out)
        self.assertFalse(_data(out)["reports"][0]["queued"])
        code, out, _ = self._ws(
            "road-report", "share", "--on", "--consent", "--radio-path", str(radio), root=ws
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("road-report", "flush", "--radio-path", str(radio), root=ws)
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["sent"], 0)
        self.assertFalse(radio.exists())

    def test_road_report_received_reports_age_into_stale(self) -> None:
        now = [1_700_000_000.0]  # 2023-11-14T22:13:20Z
        radio = self.root / "radio.jsonl"
        a_root = self.root / "sender"
        b_root = self.root / "receiver"
        _pair_rigs(a_root, b_root, radio=radio, clock=lambda: now[0])
        sender = field_roadreport.RoadReporter(a_root, radio_path=radio, clock=lambda: now[0])
        sender.share(True, consent=True)
        sent = sender.report("Creek crossing", "ice", observed_at="2023-11-14T22:00:00Z")
        self.assertTrue(sent["sent"])
        receiver = field_roadreport.RoadReporter(b_root, radio_path=radio, clock=lambda: now[0])
        first = receiver.receive()
        self.assertEqual(first["added"], 1)
        row = receiver.board()[0]
        self.assertFalse(row["stale"])
        self.assertEqual(row["age_minutes"], 13)
        now[0] += 3 * 3600
        row = receiver.board()[0]
        self.assertTrue(row["stale"])
        self.assertEqual(row["age_minutes"], 193)
        self.assertEqual(receiver.status()["stale_count"], 1)
        receiver.set_stale_minutes(10080)
        self.assertFalse(receiver.board()[0]["stale"])
        self.assertEqual(receiver.status()["stale_count"], 0)

    def test_road_report_board_orders_by_parsed_time(self) -> None:
        now = [1_700_000_000.0]
        radio = self.root / "radio.jsonl"
        a_root = self.root / "sender"
        b_root = self.root / "receiver"
        _pair_rigs(a_root, b_root, radio=radio, clock=lambda: now[0])
        sender = field_roadreport.RoadReporter(a_root, radio_path=radio, clock=lambda: now[0])
        sender.share(True, consent=True)
        # 12:00-07:00 is 19:00Z, later than 15:00Z, though it sorts earlier as text.
        sender.report("Offset road", "wet", observed_at="2023-11-14T12:00:00-07:00")
        sender.report("Utc road", "wet", observed_at="2023-11-14T15:00:00Z")
        receiver = field_roadreport.RoadReporter(b_root, radio_path=radio, clock=lambda: now[0])
        self.assertEqual(receiver.receive()["added"], 2)
        board = receiver.board()
        self.assertEqual([row["location"] for row in board], ["Offset road", "Utc road"])

    def test_night_power_mode_note_persists(self) -> None:
        code, out, _ = self._ws(
            "night-power",
            "mode-enable",
            "--start",
            "22:00",
            "--end",
            "06:00",
            "--budget-watts",
            "500",
            "--consent",
            "--note",
            "keep fridge cold",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("night-power", "status")
        self.assertEqual(_data(out)["mode"]["note"], "keep fridge cold")
        code, out, _ = self._ws(
            "night-power", "load-add", "Fridge", "--watts", "300", "--hours", "8"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("night-power", "plan", "--at", "23:00")
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["mode"]["note"], "keep fridge cold")
        code, out, _ = self._ws("night-power", "status")
        self.assertEqual(_data(out)["mode"]["note"], "keep fridge cold")

    def test_tank_coach_refuses_zero_cup_dose_and_unsafe_reasons(self) -> None:
        code, out, _ = self._ws(
            "tank-coach", "tank-add", "House cistern", "--source", "treated", "--gallons", "500"
        )
        self.assertEqual(code, 0, out)
        tank = _data(out)["tank"]
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "0.1",
            "--bleach-percent",
            "6",
            "--reason",
            "official",
            "--label-confirmed",
            "--treatment-isolated",
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        self.assertIn("zero-cup", _data(out)["error"])
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "100",
            "--reason",
            "because",
            "--label-confirmed",
            "--treatment-isolated",
        )
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws(
            "tank-coach",
            "plan",
            "--tank",
            tank["id"],
            "--water-gallons",
            "100",
            "--reason",
            "official",
            "--label-confirmed",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("treatment", _data(out)["error"].lower())
        code, out, _ = self._ws("tank-coach", "history")
        self.assertEqual(_data(out)["plans"], [])

    def test_scrap_metal_lead_suspect_item_is_refused_for_cutting(self) -> None:
        code, out, _ = self._ws(
            "scrap-metal",
            "item-add",
            "Dull weight",
            "--color",
            "dull_gray",
            "--magnet",
            "no",
            "--spark",
            "none",
            "--weight",
            "heavy",
        )
        self.assertEqual(code, 0, out)
        lead = _data(out)["item"]
        code, out, _ = self._ws("scrap-metal", "identify", "--item", lead["id"])
        self.assertEqual(code, 0, out)
        self.assertIn("lead", [row["metal"] for row in _data(out)["matches"]])
        code, out, _ = self._ws(
            "scrap-metal", "cut-plan", "--item", lead["id"], "--method", "shears"
        )
        self.assertEqual(code, 1, out)
        data = _data(out)
        self.assertFalse(data["allowed"])
        self.assertIn("lead", " ".join(data["plan"]["refusals"]).lower())
        code, out, _ = self._ws(
            "scrap-metal",
            "item-add",
            "Steel plate",
            "--color",
            "gray",
            "--magnet",
            "yes",
            "--spark",
            "short",
            "--weight",
            "heavy",
        )
        self.assertEqual(code, 0, out)
        steel = _data(out)["item"]
        code, out, _ = self._ws(
            "scrap-metal", "cut-plan", "--item", steel["id"], "--method", "shears"
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(_data(out)["allowed"])

    def test_ice_load_critical_alert_stays_until_acknowledged(self) -> None:
        code, out, _ = self._ws("ice-load", "site-add", "Cabin roof")
        self.assertEqual(code, 0, out)
        site = _data(out)["site"]
        code, out, _ = self._ws(
            "ice-load",
            "reading-add",
            "--site",
            site["id"],
            "--water-inches",
            "4",
            "--signs",
            "sagging",
        )
        self.assertEqual(code, 1, out)
        code, out, _ = self._ws(
            "ice-load", "reading-add", "--site", site["id"], "--water-inches", "1"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("ice-load", "status")
        self.assertEqual(code, 0, out)
        data = _data(out)
        self.assertEqual(data["critical_count"], 1)
        self.assertEqual(data["sites"][0]["unresolved_alert_count"], 1)
        code, out, _ = _run(
            ["ice-load", "show", "--site", site["id"], "--workspace", str(self.root)]
        )
        self.assertIn("STOP AND GET HELP", out.upper())
        self.assertIn("Open alerts: 1", out)
        code, out, _ = self._ws("ice-load", "acknowledge", "--site", site["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["cleared_alert_count"], 1)
        code, out, _ = self._ws("ice-load", "status")
        data = _data(out)
        self.assertEqual(data["critical_count"], 0)
        self.assertEqual(data["sites"][0]["unresolved_alert_count"], 0)
        code, out, _ = _run(
            ["ice-load", "show", "--site", site["id"], "--workspace", str(self.root)]
        )
        self.assertNotIn("STOP AND GET HELP", out.upper())

    def test_heritage_hidden_text_is_withheld_until_reconsent(self) -> None:
        code, out, _ = self._ws(
            "heritage", "elder-add", "Elder Secret", "--consent", "--consent-by", "Elder Secret"
        )
        self.assertEqual(code, 0, out)
        elder = _data(out)["elder"]
        code, out, _ = self._ws(
            "heritage",
            "demo-add",
            "--elder",
            elder["id"],
            "--skill",
            "Secret craft",
            "--steps",
            "SECRET STEPS HERE",
            "--materials",
            "SECRET REEDS",
            "--consent",
        )
        self.assertEqual(code, 0, out)
        demo = _data(out)["demo"]
        code, out, _ = self._ws("heritage", "elder-revoke", elder["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["hidden_demos"], 1)
        code, out, _ = self._ws("heritage", "status")
        self.assertEqual(code, 0, out)
        self.assertNotIn("SECRET STEPS HERE", out)
        self.assertNotIn("SECRET REEDS", out)
        self.assertNotIn("Elder Secret", out)
        rows = _data(out)["demos"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["content_hidden"])
        self.assertNotIn("steps", rows[0])
        code, out, _ = self._ws("heritage", "demo-list", "--all")
        self.assertEqual(code, 0, out)
        self.assertNotIn("SECRET STEPS HERE", out)
        self.assertNotIn("Elder Secret", out)
        code, out, _ = self._ws(
            "heritage",
            "elder-reconsent",
            elder["id"],
            "--consent",
            "--consent-by",
            "Elder Secret",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("heritage", "demo-show", "--demo", demo["id"])
        self.assertEqual(code, 0, out)
        self.assertIn("SECRET STEPS HERE", out)

    def test_laundry_name_withdrawal_keeps_slot_history(self) -> None:
        code, out, _ = self._ws("laundry", "machine-add", "Washer 1")
        self.assertEqual(code, 0, out)
        machine = _data(out)["machine"]
        code, out, _ = self._ws(
            "laundry",
            "reserve",
            "--machine",
            machine["id"],
            "--person",
            "Ana",
            "--date",
            "2030-01-01",
            "--start",
            "09:00",
            "--end",
            "10:00",
            "--consent",
        )
        self.assertEqual(code, 0, out)
        first = _data(out)["reservation"]
        code, out, _ = self._ws("laundry", "reserve-revoke", "--reservation", first["id"])
        self.assertEqual(code, 0, out)
        row = _data(out)["reservation"]
        self.assertEqual(row["person"], "withdrawn")
        self.assertTrue(row["person_withdrawn"])
        self.assertEqual(row["status"], "active")
        code, out, _ = self._ws("laundry", "reservation-list")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Ana", out)
        rows = _data(out)["reservations"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["person_withdrawn"])
        code, out, _ = self._ws("laundry", "reserve-revoke", "--reservation", first["id"])
        self.assertEqual(code, 1, out)
        self.assertTrue(_data(out)["refused"])
        code, out, _ = self._ws("laundry", "reserve-done", "--reservation", first["id"])
        self.assertEqual(code, 0, out)
        self.assertEqual(_data(out)["reservation"]["status"], "done")

    def test_revoked_neighbor_details_are_withheld_until_reconsent(self) -> None:
        code, out, _ = self._ws(
            "neighbor-skills",
            "neighbor-add",
            "Sam Private",
            "--consent",
            "--consent-by",
            "Sam Private",
            "--area",
            "East row",
            "--grid",
            "B3",
            "--skills",
            "first aid",
            "--contact-preference",
            "knock after 09:00",
        )
        self.assertEqual(code, 0, out)
        neighbor = _data(out)["neighbor"]
        code, out, _ = self._ws("neighbor-skills", "neighbor-revoke", neighbor["id"])
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("neighbor-skills", "neighbor-list", "--all")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Sam Private", out)
        self.assertNotIn("knock after", out)
        self.assertNotIn("first aid", out)
        rows = _data(out)["neighbors"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["consent"])
        self.assertTrue(rows[0]["content_hidden"])
        code, out, _ = self._ws(
            "neighbor-skills",
            "neighbor-reconsent",
            neighbor["id"],
            "--consent",
            "--consent-by",
            "Sam Private",
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self._ws("neighbor-skills", "map")
        self.assertEqual(code, 0, out)
        self.assertIn("Sam Private", out)


if __name__ == "__main__":
    unittest.main()
