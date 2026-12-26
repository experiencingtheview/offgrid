"""Tests for hazard-flag schema, safety explanations and scavenging guidance."""

from __future__ import annotations

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from offgrid import field_parts, field_recycling, field_repair
from offgrid.field_hazard_rules import HAZARD_RULES, REQUIRED_FLAG_KEYS, validate_rules
from offgrid.field_parts import PartsLibrary
from offgrid.field_recycling import (
    HAZARD_SCHEMA_VERSION,
    RULESET_ID,
    SOURCES,
    detect_hazard_ids,
    recycling_guidance,
    repair_options,
)

OFFICIAL_HOSTS = (
    "epa.gov",
    "osha.gov",
    "cdc.gov",
    "nrc.gov",
    "cpsc.gov",
)

CATEGORY_CASES = {
    "lithium-battery": "swollen lithium battery pack from a drill",
    "capacitor": "old microwave capacitor and power supply board",
    "refrigerant": "window air conditioner with refrigerant line",
    "lead-paint": "chipping lead paint on an old door trim",
    "asbestos": "old asbestos pipe wrap insulation",
    "fuel-gas": "propane gas can and fuel container",
    "compressed-gas": "dented compressed gas cylinder",
    "mold-contamination": "carpet wet with flood water and mold",
    "ewaste": "cracked laptop circuit board and charger",
}


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _all_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _all_strings(item)


class HazardSchemaTests(unittest.TestCase):
    def test_rule_table_is_valid_and_complete(self) -> None:
        self.assertEqual(validate_rules(), [])
        self.assertGreaterEqual(len(HAZARD_RULES), 15)
        for rule in HAZARD_RULES:
            with self.subTest(rule=rule["id"]):
                for key in REQUIRED_FLAG_KEYS:
                    if key in ("id", "level", "sources"):
                        continue
                    self.assertTrue(str(rule.get(key) or "").strip(), key)
                self.assertIsInstance(rule["sources"], tuple)
                self.assertTrue(rule["sources"])

    def test_every_required_hazard_category_gets_a_full_safe_path(self) -> None:
        for hazard_id, text in CATEGORY_CASES.items():
            with self.subTest(hazard=hazard_id):
                hazardous, flags, _caution = field_parts.assess_hazards({"name": text})
                self.assertTrue(hazardous)
                ids = [flag["id"] for flag in flags]
                self.assertIn(hazard_id, ids)
                flag = flags[ids.index(hazard_id)]
                self._assert_complete_flag(flag)

    def _assert_complete_flag(self, flag) -> None:
        self.assertEqual(flag["level"], "hazard")
        for key in (
            "label",
            "why",
            "recognize",
            "handling",
            "cleaning",
            "testing",
            "storage",
            "do_not_use",
            "disposal",
            "recycling",
        ):
            self.assertTrue(str(flag.get(key) or "").strip(), key)
        # Never a bare warning: label, why and safe path travel together.
        for token in ("HAZARDOUS", flag["label"], flag["why"], flag["do_not_use"], flag["disposal"]):
            self.assertTrue(str(token).strip())
        self.assertIsInstance(flag["ppe"], list)
        self.assertTrue(flag["ppe"])
        self.assertTrue(all(str(item).strip() for item in flag["ppe"]))
        self.assertTrue(flag["sources"])
        for source in flag["sources"]:
            self.assertIn(source["id"], SOURCES)
            self.assertTrue(source["url"].startswith("https://"))
            self.assertTrue(source["publisher"])
            self.assertTrue(source["title"])
            self.assertTrue(source["supports"])
        self.assertEqual(flag["source_url"], flag["sources"][0]["url"])

    def test_user_flag_and_not_assessed_caution_are_not_bare(self) -> None:
        _haz, flags, caution = field_parts.assess_hazards(
            {"name": "plain wooden crate"}, ["smells like solvent"]
        )
        self.assertEqual(caution, field_parts.CAUTION_TEXT)
        self.assertEqual(len(flags), 2)
        for flag in flags:
            for key in ("id", "label", "why", "recognize", "handling", "cleaning", "testing", "storage", "do_not_use", "disposal", "recycling"):
                self.assertTrue(str(flag.get(key) or "").strip(), key)
            self.assertTrue(flag["ppe"])
            self.assertTrue(flag["sources"])
        user_flag = flags[0]
        self.assertEqual(user_flag["label"], "You flagged this: smells like solvent")
        self.assertEqual(user_flag["level"], "hazard")
        self.assertEqual(flags[1]["level"], "caution")

    def test_no_rule_or_source_has_unknown_source_or_non_official_url(self) -> None:
        for source_id, row in SOURCES.items():
            with self.subTest(source=source_id):
                self.assertTrue(row["url"].startswith("https://"))
                host = row["url"].split("/")[2].lower()
                self.assertTrue(
                    any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS),
                    host,
                )
                self.assertTrue(row["supports"].strip())

    def test_no_bare_warning_or_invented_numeric_threshold_in_rule_text(self) -> None:
        for rule in HAZARD_RULES:
            text = " ".join(str(value) for key, value in rule.items() if key != "pattern")
            with self.subTest(rule=rule["id"]):
                self.assertNotRegex(text, r"\b\d+\s*(?:°|deg(?:rees)?\s*[CF]|ppm|mg/|psi|bar\b)")
                self.assertIn("local", text.lower())


class PartsRecyclingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.library = PartsLibrary(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_entry_carries_full_schema_sources_recycling_and_format(self) -> None:
        entry = self.library.add(
            {
                "name": "Swollen laptop battery pack",
                "category": "electronics",
                "condition": "puffed case",
                "source": "curb find",
            }
        )
        self.assertEqual(entry["hazard_schema"], HAZARD_SCHEMA_VERSION)
        self.assertEqual(entry["ruleset"], RULESET_ID)
        self.assertTrue(entry["hazardous"])
        self.assertTrue(entry["hazard_sources"])
        flag = entry["hazards"][0]
        self.assertEqual(flag["id"], "lithium-battery")
        self.assertTrue(flag["recognize"])
        self.assertTrue(flag["storage"])
        self.assertTrue(flag["source_url"].startswith("https://"))
        guidance = entry["recycling"]
        for key in ("sorting", "decontamination", "local_rules", "disposal_is_correct", "sources"):
            self.assertTrue(guidance.get(key), key)
        note = guidance["local_rules"]["note"]
        self.assertIn("does not know your local", note.lower())
        self.assertIn("local solid waste agency", note.lower())
        self.assertTrue(guidance["local_rules"]["questions"])
        self.assertTrue(any("household hazardous waste" in line.lower() for line in guidance["disposal_is_correct"]))
        self.assertTrue(
            any("battery recycler" in line.lower() or "household hazardous waste" in line.lower() for line in guidance["sorting"])
        )
        text = field_parts.format_entry(entry)
        self.assertTrue(text.startswith("HAZARDOUS:"))
        for label in (
            "What it is:",
            "How to spot it:",
            "Protect yourself:",
            "What to do:",
            "Cleaning:",
            "Testing:",
            "Storage:",
            "Do not use:",
            "Dispose properly:",
            "Recycling:",
            "Source:",
            "Local rules:",
            "Sorting:",
            "Decontamination:",
            "When disposal is the correct answer:",
        ):
            self.assertIn(label, text)

    def test_old_style_entry_is_refreshed_on_load(self) -> None:
        entry = self.library.add({"name": "Old microwave capacitor", "category": "electronics"})
        self.assertIn("capacitor", [flag["id"] for flag in entry["hazards"]])
        catalog = self.root / ".offgrid/field/parts/catalog.json"
        raw = json.loads(catalog.read_text(encoding="utf-8"))
        for item in raw["parts"]:
            item.pop("hazard_schema", None)
            item.pop("recycling", None)
            item["hazards"] = [
                {
                    "id": "capacitor",
                    "level": "hazard",
                    "label": "Old capacitor label",
                    "why": "Old why",
                    "handling": "Old handling",
                    "source": "Old source",
                }
            ]
        catalog.write_text(json.dumps(raw), encoding="utf-8")
        loaded = self.library.show(entry["id"])
        self.assertEqual(loaded["hazard_schema"], HAZARD_SCHEMA_VERSION)
        flag = loaded["hazards"][0]
        for key in ("recognize", "cleaning", "testing", "storage", "do_not_use", "disposal", "recycling"):
            self.assertTrue(str(flag[key]).strip(), key)
        self.assertTrue(flag["ppe"])
        self.assertTrue(flag["sources"])
        self.assertTrue(flag["source_url"].startswith("https://"))
        self.assertTrue(loaded["recycling"]["sorting"])

    def test_export_and_import_keep_provenance_and_reeses_locally(self) -> None:
        entry = self.library.add({"name": "Propane gas can", "category": "fuel"})
        out = self.root / "share" / "gas.json"
        out.parent.mkdir()
        result = self.library.export_entry(entry["id"], out)
        self.assertTrue(result["ok"])
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["hazard_ruleset"], RULESET_ID)
        self.assertEqual(payload["hazard_schema"], HAZARD_SCHEMA_VERSION)
        self.assertTrue(payload["hazard_sources"])
        exported = payload["entries"][0]
        self.assertTrue(exported["hazard_sources"])
        self.assertTrue(exported["recycling"]["local_rules"]["note"])
        for source in payload["hazard_sources"]:
            self.assertTrue(source["url"].startswith("https://"))

        other = PartsLibrary(self.root / "other")
        imported = other.import_share(out)
        self.assertTrue(imported["ok"])
        copy = imported["entries"][0]
        self.assertEqual(copy["ruleset"], RULESET_ID)
        self.assertTrue(copy["hazard_sources"])
        self.assertIn("fuel-gas", [flag["id"] for flag in copy["hazards"]])

    def test_recycling_action_general_and_per_part(self) -> None:
        guidance = self.library.recycling()
        self.assertIn("local solid waste agency", guidance["local_rules"]["note"].lower())
        self.assertTrue(guidance["sorting"])
        self.assertTrue(guidance["decontamination"])
        self.assertTrue(guidance["disposal_is_correct"])
        entry = self.library.add({"name": "Fluorescent tube", "category": "lighting"})
        one = self.library.recycling(entry["id"])
        self.assertTrue(any("mercury" in line.lower() for line in one["sorting"]))
        out = io.StringIO()
        args = _parts_args(self.root, action="recycling", target=entry["id"])
        with contextlib.redirect_stdout(out):
            code = field_parts.handle_cli(args)
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("Local rules:", text)
        self.assertIn("Ask:", text)
        self.assertIn("Decontamination:", text)
        out = io.StringIO()
        args = _parts_args(self.root, action="recycling", target="", json=True)
        with contextlib.redirect_stdout(out):
            code = field_parts.handle_cli(args)
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertIn("local_rules", data)


def _parts_args(root: Path, **values):
    class Args:
        pass

    args = Args()
    args.workspace = str(root)
    args.action = values.get("action", "list")
    args.target = values.get("target", "")
    for name in ("category", "condition", "source", "notes", "out"):
        setattr(args, name, values.get(name, ""))
    for name in ("spec", "use", "photo", "hazard"):
        setattr(args, name, values.get(name, []))
    args.hazardous = values.get("hazardous", False)
    args.with_photos = values.get("with_photos", False)
    args.yes = values.get("yes", False)
    args.json = values.get("json", False)
    return args


class RecyclingGuidanceTests(unittest.TestCase):
    def test_guidance_teaches_local_rules_and_never_invents_them(self) -> None:
        for hazard_ids in ((), ("lithium-battery",), ("refrigerant", "ewaste"), ("mold-contamination",), ("asbestos",)):
            with self.subTest(hazards=hazard_ids):
                guidance = recycling_guidance(hazard_ids, item="test item")
                local = guidance["local_rules"]
                self.assertIn("does not know your local waste rules", local["note"].lower())
                self.assertGreaterEqual(len(local["questions"]), 3)
                self.assertTrue(guidance["sorting"])
                self.assertTrue(guidance["decontamination"])
                self.assertTrue(guidance["disposal_is_correct"])
                self.assertTrue(guidance["sources"])
                for source in guidance["sources"]:
                    self.assertTrue(source["url"].startswith("https://"))
                joined = " ".join(_all_strings(guidance)).lower()
                self.assertNotIn("offgrid recommends", joined)
                self.assertNotIn("you must take it to", joined)

    def test_sorting_decontamination_and_disposal_specifics(self) -> None:
        li = recycling_guidance(["lithium-battery"])
        sort_text = " ".join(li["sorting"]).lower()
        self.assertIn("tape", sort_text)
        self.assertIn("household trash", sort_text)
        self.assertIn("household hazardous waste", sort_text)
        fridge = recycling_guidance(["refrigerant"])
        self.assertTrue(any("certified technician" in line.lower() for line in fridge["sorting"]))
        mold = recycling_guidance(["mold-contamination"])
        decon = " ".join(mold["decontamination"]).lower()
        self.assertIn("n-95", decon)
        self.assertIn("do not mix", decon)
        self.assertTrue(any("cannot be cleaned and dried completely" in line.lower() for line in mold["disposal_is_correct"]))
        asbestos = recycling_guidance(["asbestos"])
        self.assertTrue(any("professional" in line.lower() for line in asbestos["disposal_is_correct"]))
        self.assertTrue(any("do not break" in line.lower() for line in asbestos["sorting"]))
        # Unknown hazard text still gets the household hazardous waste source.
        plain = recycling_guidance([])
        self.assertEqual(plain["sources"][0]["id"], "epa-hhw")

    def test_detect_hazard_ids_matches_required_categories(self) -> None:
        for hazard_id, text in CATEGORY_CASES.items():
            with self.subTest(hazard=hazard_id):
                self.assertIn(hazard_id, detect_hazard_ids(text))


class RepairScavengingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _assert_options(self, result) -> None:
        options = result.get("scavenging_options") or []
        self.assertEqual([opt["id"] for opt in options], ["reuse", "salvage", "recycle", "buy_new"])
        for option in options:
            with self.subTest(option=option["id"]):
                self.assertTrue(option["label"])
                self.assertTrue(str(option["safety"]).strip())
                self.assertTrue(option["procedure"])
                self.assertTrue(option["stop_and_get_help"])
                for line in option["stop_and_get_help"]:
                    self.assertIsInstance(line, str)
                    self.assertNotIn("(\'", line)
                for source in option.get("sources") or []:
                    self.assertTrue(source["url"].startswith("https://"))
                    self.assertIn(source["id"], SOURCES)
        recycle = options[2]
        self.assertIn("does not know your local", recycle["local_rules"]["note"].lower())
        self.assertTrue(recycle["disposal_is_correct"])
        assumptions = " ".join(_all_strings(options)).lower()
        self.assertNotRegex(assumptions, r"\b\d+\s*(?:°|deg|ppm|psi|bar)\b")
        provenance = result["provenance"]
        self.assertEqual(provenance["ruleset"], RULESET_ID)
        for source in provenance["sources"]:
            self.assertTrue(source["url"].startswith("https://"))

    def test_every_repair_flow_gets_four_safe_branches(self) -> None:
        starts = (
            ("bicycle", "tire is flat", 1, "complete"),
            ("kitchen chair", "one leg wobbles", 1, "complete"),
            ("jacket", "zipper is stuck", 1, "complete"),
            ("portable lamp", "no light, bulb may be burnt out", 1, "complete"),
            ("kitchen sink", "drip under sink", 1, "stopped"),
        )
        for item, symptom, choice, expected in starts:
            with self.subTest(item=item):
                start = field_repair.start(item, symptom, workspace=self.root)
                self.assertEqual(start["status"], "question")
                plan = field_repair.answer(start["session_id"], choice, workspace=self.root)
                if plan["status"] == "question":
                    plan = field_repair.answer(start["session_id"], 1, workspace=self.root)
                self.assertIn(plan["status"], (expected, "complete", "stopped"))
                self._assert_options(plan)
                text = field_repair.format_result(plan)
                self.assertIn("Scavenging and recycling options:", text)
                for label in (
                    "Reuse the repaired item",
                    "Salvage usable parts",
                    "Recycle or dispose properly",
                    "Buy a replacement",
                    "Get help:",
                    "Local rules:",
                    "When disposal is correct:",
                ):
                    self.assertIn(label, text)

    def test_stop_cards_keep_empty_steps_and_offer_only_safe_branches(self) -> None:
        cases = (
            ("smell gas near stove", "fuel-gas", "epa-hhw"),
            ("swollen lithium battery in a power tool", "lithium-battery", "epa-liion-faq"),
            ("AC refrigerant leak", "refrigerant", "epa-608-certification"),
            ("asbestos around a pipe", "asbestos", "epa-asbestos"),
            ("fuel line leaking on a mower", "fuel-gas", "epa-hhw"),
            ("breaker panel sparking", "mains-voltage", "osha-1910-333"),
        )
        for text, hazard_id, source_id in cases:
            with self.subTest(text=text):
                result = field_repair.start("item", text, workspace=self.root)
                self.assertEqual(result["status"], "stop", result)
                self.assertEqual(result["steps"], [])
                self.assertEqual(result["tools"], [])
                self.assertEqual(result["parts"], [])
                self._assert_options(result)
                self.assertIn(hazard_id, result["provenance"]["hazard_ids"])
                self.assertIn(source_id, [source["id"] for source in result["provenance"]["sources"]])
                options = {opt["id"]: opt for opt in result["scavenging_options"]}
                self.assertFalse(options["reuse"]["allowed"])
                self.assertFalse(options["salvage"]["allowed"])
                self.assertIn("Do not reuse", options["reuse"]["safety"])
                self.assertIn("Do not salvage", options["salvage"]["safety"])
                formatted = field_repair.format_result(result)
                self.assertTrue(formatted.startswith("STOP AND GET HELP"))
                self.assertNotIn("Tools:", formatted)
                self.assertNotIn("Steps:", formatted)
                self.assertIn("Scavenging and recycling options:", formatted)
                self.assertIn("Do not reuse this item", formatted)
                self.assertIn("Hazard topics found:", formatted)
                self.assertIn("Hazard source:", formatted)

    def test_outside_scope_and_lamp_cord_stop_carry_scavenging_options(self) -> None:
        outside = field_repair.start("microwave oven", "makes a loud buzzing noise", workspace=self.root)
        self.assertEqual(outside["status"], "outside_scope")
        self._assert_options(outside)
        self.assertIn("capacitor", outside["provenance"]["hazard_ids"])
        self.assertIn("ewaste", outside["provenance"]["hazard_ids"])
        formatted = field_repair.format_result(outside)
        self.assertIn("Scavenging and recycling options:", formatted)
        self.assertNotIn("Steps:", formatted)

        cord = field_repair.start("desk lamp", "the cord is frayed and feels hot", workspace=self.root)
        self.assertEqual(cord["status"], "stop")
        self._assert_options(cord)
        self.assertIn("mains-voltage", cord["provenance"]["hazard_ids"])
        self.assertIn("Do not reuse this item", field_repair.format_result(cord))

    def test_lamp_reuse_and_salvage_give_mercury_and_help_lines(self) -> None:
        options = {opt["id"]: opt for opt in repair_options("lamp", hazard_ids=["mercury"])}
        self.assertIn("cord", options["reuse"]["safety"].lower())
        self.assertTrue(any("mercury" in line.lower() for line in options["salvage"]["stop_and_get_help"]))
        self.assertTrue(any("qualified" in line.lower() for line in options["buy_new"]["stop_and_get_help"]))


if __name__ == "__main__":
    unittest.main()
