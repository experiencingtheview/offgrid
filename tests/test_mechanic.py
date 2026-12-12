"""Saved equipment and safe mechanic plans."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from offgrid.mechanic import (
    Mechanic,
    MechanicError,
    format_equipment,
    format_plan,
    manual_sources,
)


class MechanicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mechanic = Mechanic(self.root)

    def test_add_list_find_and_remove_equipment(self):
        item = self.mechanic.add(
            {
                "name": "Garage Generator",
                "kind": "genny",
                "make": "Generac",
                "model": "GP6500",
                "serial": "ABC-123",
                "year": "2024",
                "manual": "https://www.generac.com/support/product-info-user-manuals",
                "notes": "Stored by the back door.",
            }
        )

        self.assertEqual(item["id"], "garage-generator")
        self.assertEqual(item["kind"], "generator")
        self.assertEqual(item["vin"], "")
        self.assertEqual(self.mechanic.snapshot()["count"], 1)
        self.assertEqual(self.mechanic.find("garage generator")["serial"], "ABC-123")
        self.assertIn("Garage Generator", format_equipment(item))

        removed = self.mechanic.remove("garage-generator")

        self.assertEqual(removed["name"], "Garage Generator")
        self.assertEqual(self.mechanic.snapshot()["count"], 0)
        self.assertTrue((self.root / ".offgrid" / "mechanic.json").is_file())

    def test_vehicle_vin_is_kept_and_duplicates_are_refused(self):
        vin = "1FTFW1E50MFA00001"
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "truck",
                "make": "Ford",
                "model": "F-150",
                "vin": vin.lower(),
            }
        )

        self.assertEqual(item["kind"], "vehicle")
        self.assertEqual(item["vin"], vin)
        with self.assertRaisesRegex(MechanicError, "already saved"):
            self.mechanic.add(
                {"name": "Second Truck", "kind": "vehicle", "vin": vin}
            )

    def test_bad_vin_manual_and_year_are_refused(self):
        with self.assertRaisesRegex(MechanicError, "VIN"):
            self.mechanic.add({"name": "Bad VIN", "kind": "vehicle", "vin": "VIN123"})
        with self.assertRaisesRegex(MechanicError, "manual"):
            self.mechanic.add(
                {
                    "name": "Bad manual",
                    "kind": "appliance",
                    "manual": "file:///etc/passwd",
                }
            )
        with self.assertRaisesRegex(MechanicError, "year"):
            self.mechanic.add({"name": "Bad year", "kind": "other", "year": "99"})

    def test_generator_plan_has_safety_manual_lookup_and_steps(self):
        item = self.mechanic.add(
            {
                "name": "Camp Generator",
                "kind": "generator",
                "make": "Generac",
                "model": "GP6500",
            }
        )

        plan = self.mechanic.diagnose(item["id"], "will not start")

        self.assertEqual(plan["symptom"], "will not start")
        self.assertTrue(any("carbon monoxide" in line.lower() for line in plan["safety"]))
        self.assertTrue(any("outdoors" in line.lower() for line in plan["safety"]))
        self.assertTrue(any("record" in step["title"].lower() for step in plan["steps"]))
        self.assertTrue(any("cdc.gov" in row["url"] for row in plan["references"]))
        self.assertIn("STOP AND GET HELP", format_plan(plan))
        self.assertIn("not the full service manual", format_plan(plan))

    def test_brake_symptom_routes_to_brake_checks_and_brand_manual(self):
        item = self.mechanic.add(
            {
                "name": "Commuter Car",
                "kind": "vehicle",
                "make": "Chevrolet",
                "model": "Malibu",
            }
        )

        plan = self.mechanic.diagnose(item["id"], "brakes grinding")

        text = " ".join(
            [step["title"] + " " + step["detail"] for step in plan["steps"]]
        ).lower()
        self.assertIn("brake", text)
        self.assertNotIn("obd-ii", " ".join(plan["tools"]).lower())
        urls = " ".join(row["url"] for row in plan["references"])
        self.assertIn("chevrolet.com", urls)
        self.assertIn("nhtsa.gov/recalls", urls)
        self.assertNotIn("ford.com", urls)
        self.assertNotIn("toyota.com", urls)

    def test_generator_output_symptom_routes_to_output_checks(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac"}
        )

        plan = self.mechanic.diagnose(item["id"], "runs but has no output")

        text = " ".join(
            [step["title"] + " " + step["detail"] for step in plan["steps"]]
        ).lower()
        self.assertIn("breaker", text)
        self.assertIn("no output", text)
        self.assertTrue(any("generac.com" in row["url"] for row in plan["references"]))

    def test_electrical_trip_symptom_routes_to_breaker_checks(self):
        item = self.mechanic.add(
            {"name": "Shop Outlet", "kind": "electrical", "make": ""}
        )

        plan = self.mechanic.diagnose(item["id"], "breaker trips when I plug in a heater")

        text = " ".join(
            [step["title"] + " " + step["detail"] for step in plan["steps"]]
        ).lower()
        self.assertIn("breaker", text)
        self.assertIn("electrician", text)
        self.assertTrue(any("osha.gov" in row["url"] for row in plan["references"]))

    def test_appliance_cooling_symptom_routes_to_cooling_checks(self):
        item = self.mechanic.add(
            {
                "name": "Kitchen Fridge",
                "kind": "refrigerator",
                "make": "LG",
                "model": "LFXS26973S",
            }
        )

        plan = self.mechanic.diagnose(item["id"], "refrigerator is not cooling")

        text = " ".join(
            [step["title"] + " " + step["detail"] for step in plan["steps"]]
        ).lower()
        self.assertIn("condenser", text)
        self.assertTrue(any("sealed refrigerant" in line.lower() for line in plan["stop"]))
        urls = " ".join(row["url"] for row in plan["references"])
        self.assertIn("lg.com", urls)
        self.assertNotIn("whirlpool.com", urls)

    def test_unknown_make_does_not_get_another_makes_manual(self):
        vehicle_urls = " ".join(
            row["url"] for row in manual_sources("vehicle", "Dodge")
        )
        self.assertNotIn("ford.com", vehicle_urls)
        self.assertNotIn("toyota.com", vehicle_urls)
        self.assertEqual(manual_sources("appliance", "Dodge"), [])

    def test_appliance_plan_stops_at_gas_and_sealed_systems(self):
        item = self.mechanic.add(
            {
                "name": "Laundry Washer",
                "kind": "washer",
                "make": "Whirlpool",
                "model": "WTW5000DW",
                "serial": "W123",
            }
        )

        plan = self.mechanic.diagnose(item["id"], "will not drain")

        text = " ".join(plan["safety"] + plan["stop"]).lower()
        self.assertIn("gas", text)
        self.assertIn("sealed refrigerant", text)
        self.assertTrue(any("drain" in step["detail"].lower() for step in plan["steps"]))
        self.assertTrue(any("whirlpool" in row["url"] for row in plan["references"]))

    def test_empty_symptom_becomes_general_inspection(self):
        item = self.mechanic.add({"name": "Shop Fan", "kind": "other"})

        plan = self.mechanic.diagnose(item["id"], "")

        self.assertEqual(plan["symptom"], "general inspection")

    def test_malformed_registry_is_reported(self):
        path = self.root / ".offgrid" / "mechanic.json"
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")

        with self.assertRaisesRegex(MechanicError, "could not read"):
            self.mechanic.snapshot()

    def test_malformed_timestamp_is_reported_as_a_registry_error(self):
        path = self.root / ".offgrid" / "mechanic.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "equipment": [
                        {
                            "id": "shop-fan",
                            "name": "Shop Fan",
                            "kind": "other",
                            "created": "not-a-time",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(MechanicError, "timestamp"):
            self.mechanic.snapshot()

    def test_manual_sources_are_real_lookup_pages(self):
        rows = manual_sources()

        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(row["label"])
            self.assertTrue(row["url"].startswith("https://"))
        self.assertTrue(any("nhtsa" in row["url"] for row in manual_sources("vehicle")))

    def test_duplicate_names_get_stable_ids(self):
        first = self.mechanic.add({"name": "Shop Fan", "kind": "other"})
        second = self.mechanic.add({"name": "Shop Fan", "kind": "other"})

        self.assertEqual(first["id"], "shop-fan")
        self.assertEqual(second["id"], "shop-fan-2")
        self.assertEqual(self.mechanic.snapshot()["count"], 2)


if __name__ == "__main__":
    unittest.main()
