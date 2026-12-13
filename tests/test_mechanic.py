"""Saved equipment and safe mechanic plans."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from offgrid.mechanic import (
    Mechanic,
    MechanicError,
    RecallUnavailable,
    _NoRedirect,
    _cpsc_model_prefix,
    _cpsc_product_name,
    _cpsc_urgent_note,
    _cpsc_urgent_warning,
    _fetch_json,
    _vehicle_urgent_warning,
    _recall_flag,
    format_equipment,
    format_plan,
    format_recall,
    manual_sources,
    recheck_info,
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
        self.assertEqual(item["last_checked"], "")
        self.assertEqual(self.mechanic.snapshot()["count"], 1)
        self.assertEqual(self.mechanic.find("garage generator")["serial"], "ABC-123")
        self.assertIn("Garage Generator", format_equipment(item))
        self.assertIn("Last checked: never", format_equipment(item))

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
        self.assertEqual(plan["recall_banner"]["status"], "not_checked")
        self.assertIn("RECALL STATUS", format_plan(plan))
        self.assertIn("No recall result is stored", format_plan(plan))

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

        leak = self.mechanic.diagnose(item["id"], "refrigerator leaking water")
        leak_text = " ".join(
            step["title"] + " " + step["detail"] for step in leak["steps"]
        ).lower()
        self.assertIn("record where the water appears", leak_text)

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
    def test_make_with_extra_words_still_finds_the_make_page(self):
        urls = " ".join(
            row["url"] for row in manual_sources("vehicle", "Ford F-150")
        )
        self.assertIn("ford.com", urls)
        self.assertNotIn("toyota.com", urls)

    def test_unknown_make_gets_a_manual_note(self):
        item = self.mechanic.add(
            {"name": "Water Heater", "kind": "appliance", "make": "Rheem"}
        )
        plan = self.mechanic.diagnose(item["id"], "no hot water")

        self.assertIn("manual link", plan["manual_note"].lower())
        self.assertIn("MANUAL LOOKUP", format_plan(plan))

        known = self.mechanic.add(
            {"name": "Kitchen Fridge", "kind": "appliance", "make": "LG"}
        )
        known_plan = self.mechanic.diagnose(known["id"], "not cooling")
        self.assertEqual(known_plan["manual_note"], "")

    def test_water_heater_symptoms_route_to_the_right_plan(self):
        item = self.mechanic.add(
            {"name": "Water Heater", "kind": "appliance", "make": "Rheem"}
        )

        no_hot_water = self.mechanic.diagnose(item["id"], "no hot water")
        text = " ".join(
            step["title"] + " " + step["detail"] for step in no_hot_water["steps"]
        ).lower()
        self.assertIn("check power at the outlet", text)
        self.assertNotIn("record where the water appears", text)

        not_warming = self.mechanic.diagnose(item["id"], "water is not warming")
        warming_text = " ".join(
            step["title"] + " " + step["detail"] for step in not_warming["steps"]
        ).lower()
        self.assertNotIn("check the door seal", warming_text)

        leaking = self.mechanic.diagnose(item["id"], "water on the floor")
        leak_text = " ".join(
            step["title"] + " " + step["detail"] for step in leaking["steps"]
        ).lower()
        self.assertIn("record where the water appears", leak_text)

    def test_recall_network_guard_caps_the_answer_size(self):
        class FakeResponse:
            status = 200

            def read(self, _size):
                return b"x" * 11

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        class FakeOpener:
            def open(self, _request, timeout):
                self.timeout = timeout
                return FakeResponse()

        with patch("offgrid.mechanic.RECALL_MAX_BYTES", 10), patch(
            "offgrid.mechanic._RECALL_OPENER", FakeOpener()
        ):
            with self.assertRaisesRegex(RecallUnavailable, "too large"):
                _fetch_json(
                    "https://api.nhtsa.gov/recalls", "api.nhtsa.gov"
                )

    def test_recall_flag_treats_string_false_as_false(self):
        for value in (True, 1, "true", "YES", "1"):
            self.assertTrue(_recall_flag(value), value)
        for value in (False, 0, None, "", "false", "no", "0", "2"):
            self.assertFalse(_recall_flag(value), value)

    def test_recall_network_guard_rejects_other_hosts_and_redirects(self):
        with self.assertRaisesRegex(RecallUnavailable, "not allowed"):
            _fetch_json("http://api.nhtsa.gov/recalls", "api.nhtsa.gov")
        with self.assertRaisesRegex(RecallUnavailable, "not allowed"):
            _fetch_json("https://evil.example/recalls", "api.nhtsa.gov")
        with self.assertRaisesRegex(RecallUnavailable, "redirect"):
            _NoRedirect().redirect_request(
                None, None, 302, "Found", {}, "https://evil.example/recalls"
            )

    def test_online_recall_needs_explicit_consent(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )

        with patch("offgrid.mechanic._fetch_json") as fetch:
            with self.assertRaisesRegex(MechanicError, "consent"):
                self.mechanic.check_recalls(
                    item["id"], consent=False, allow_network=True
                )
        fetch.assert_not_called()

    def test_online_vehicle_recall_decodes_vin_and_returns_nhtsa_results(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "vin": "1FTFW1E50MFA00001",
            }
        )
        calls = []
        before = json.loads(
            (self.root / ".offgrid" / "mechanic.json").read_text(encoding="utf-8")
        )

        def fake_fetch(url, host):
            calls.append((url, host))
            if host == "vpic.nhtsa.dot.gov":
                return {
                    "Results": [
                        {"ModelYear": "2021", "Make": "FORD", "Model": "F-150"}
                    ]
                }
            if host == "api.nhtsa.gov":
                return {
                    "Count": 2,
                    "results": [
                        {
                            "NHTSACampaignNumber": "21V986000",
                            "Component": "POWER TRAIN:DRIVELINE:DRIVESHAFT",
                            "ReportReceivedDate": "16/12/2021",
                            "Summary": "The driveshaft may fracture.",
                            "Consequence": "A loss of drive power can increase the risk of a crash.",
                            "Remedy": "Dealers will inspect and repair the driveshaft.",
                            "parkIt": True,
                            "parkOutSide": False,
                        }
                    ],
                }
            raise AssertionError(host)

        with patch("offgrid.mechanic._fetch_json", side_effect=fake_fetch):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertTrue(result["sent"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["results"][0]["id"], "21V986000")
        self.assertTrue(result["results"][0]["urgent"])
        self.assertIn("do not drive", result["results"][0]["urgent_note"].lower())
        self.assertIn("nhtsa.gov/recalls", result["results"][0]["url"])
        warning = result["urgent_warning"]
        self.assertEqual(warning["count"], 1)
        self.assertEqual(warning["park_it"], 1)
        self.assertEqual(warning["park_outside"], 0)
        self.assertIn("do not drive", warning["message"].lower())
        self.assertIn("nhtsaId=21V986000", warning["url"])
        self.assertEqual(result["all_campaigns"]["label"], "All campaigns on NHTSA")
        self.assertEqual(
            result["all_campaigns"]["url"], "https://www.nhtsa.gov/recalls"
        )
        self.assertEqual(result["consent"]["fields"], ["VIN"])
        self.assertIn("decodes the vin", result["consent"]["note"].lower())
        self.assertIn("modelYear=2021", calls[1][0])
        self.assertNotIn("1FTFW1E50MFA00001", calls[1][0])
        self.assertNotIn("parkIt", json.dumps(result["equipment"]))
        self.assertEqual(result["equipment"]["last_checked"], result["last_checked"])
        self.assertFalse(result["equipment"]["recheck"]["due"])
        after = json.loads(
            (self.root / ".offgrid" / "mechanic.json").read_text(encoding="utf-8")
        )
        self.assertEqual(before["equipment"][0]["last_checked"], "")
        self.assertRegex(after["equipment"][0]["last_checked"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(result["last_checked"], after["equipment"][0]["last_checked"])
        stored = json.dumps(after)
        self.assertNotIn("NHTSACampaignNumber", stored)
        self.assertNotIn("21V986000", stored)
        self.assertNotIn("urgent_warning", stored)
        self.assertNotIn("recall", stored)

    def test_vehicle_urgent_warning_scans_beyond_the_first_ten(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        rows = [
            {
                "NHTSACampaignNumber": f"{index:02d}V000000",
                "Component": "Routine recall",
                "parkIt": False,
                "parkOutSide": False,
            }
            for index in range(10)
        ]
        rows.append(
            {
                "NHTSACampaignNumber": "11V000011",
                "Component": "Do not drive",
                "parkIt": True,
                "parkOutSide": False,
            }
        )
        rows.append(
            {
                "NHTSACampaignNumber": "12V000012",
                "Component": "Park outside",
                "parkIt": False,
                "parkOutSide": True,
            }
        )
        with patch(
            "offgrid.mechanic._fetch_json",
            return_value={"Count": len(rows), "results": rows},
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(len(result["results"]), 10)
        shown = [row["id"] for row in result["results"]]
        self.assertNotIn("11V000011", shown)
        self.assertNotIn("12V000012", shown)
        warning = result["urgent_warning"]
        self.assertEqual(warning["count"], 2)
        self.assertEqual(warning["park_it"], 1)
        self.assertEqual(warning["park_outside"], 1)
        self.assertIn("2 recall campaigns urgent", warning["message"])
        self.assertIn("do not drive", warning["message"].lower())
        self.assertIn("park this vehicle outside", warning["message"].lower())
        self.assertEqual(warning["url"], "https://www.nhtsa.gov/recalls")
        self.assertEqual(
            result["all_campaigns"],
            {
                "label": "All campaigns on NHTSA",
                "url": "https://www.nhtsa.gov/recalls",
            },
        )

        formatted = format_recall(result)
        self.assertIn("do not drive", formatted.lower())
        self.assertIn("Official link: https://www.nhtsa.gov/recalls", formatted)
        self.assertLess(
            formatted.index("do not drive"), formatted.index("00V000000")
        )
        self.assertIn(
            "All campaigns on NHTSA: https://www.nhtsa.gov/recalls", formatted
        )
        self.assertLess(
            formatted.index("Showing the first 10."),
            formatted.index("All campaigns on NHTSA"),
        )
        self.assertLess(
            formatted.index("All campaigns on NHTSA"),
            formatted.index("00V000000"),
        )

    def test_vehicle_recall_has_all_campaigns_link_after_ten(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        rows = [
            {
                "NHTSACampaignNumber": f"{index:02d}V000000",
                "Component": "Routine recall",
            }
            for index in range(12)
        ]
        with patch(
            "offgrid.mechanic._fetch_json",
            return_value={"Count": 12, "results": rows},
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 12)
        self.assertEqual(len(result["results"]), 10)
        self.assertEqual(
            result["all_campaigns"],
            {
                "label": "All campaigns on NHTSA",
                "url": "https://www.nhtsa.gov/recalls",
            },
        )
        formatted = format_recall(result)
        self.assertIn(
            "All campaigns on NHTSA: https://www.nhtsa.gov/recalls", formatted
        )
        self.assertLess(
            formatted.index("Showing the first 10."),
            formatted.index("All campaigns on NHTSA"),
        )
        self.assertLess(
            formatted.index("All campaigns on NHTSA"),
            formatted.index("00V000000"),
        )


    def test_vehicle_recall_has_no_all_campaigns_link_at_ten(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        rows = [
            {
                "NHTSACampaignNumber": f"{index:02d}V000000",
                "Component": "Routine recall",
            }
            for index in range(10)
        ]
        with patch(
            "offgrid.mechanic._fetch_json",
            return_value={"Count": 10, "results": rows},
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(len(result["results"]), 10)
        self.assertIsNone(result["all_campaigns"])
        self.assertNotIn("All campaigns on NHTSA", format_recall(result))

    def test_vehicle_urgent_warning_counts_a_campaign_once(self):
        warning = _vehicle_urgent_warning(
            [
                {
                    "NHTSACampaignNumber": "A",
                    "parkIt": True,
                    "parkOutSide": True,
                }
            ]
        )
        self.assertEqual(warning["count"], 1)
        self.assertEqual(warning["park_it"], 1)
        self.assertEqual(warning["park_outside"], 1)
        self.assertIn("1 campaign says do not drive", warning["message"])
        self.assertIn("1 campaign says park this vehicle outside", warning["message"])
        self.assertIn("nhtsaId=A", warning["url"])
        self.assertIsNone(_vehicle_urgent_warning([]))

    def test_online_vehicle_recall_uses_saved_year_make_and_model(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        with patch(
            "offgrid.mechanic._fetch_json",
            return_value={"Count": 0, "results": []},
        ) as fetch:
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 0)
        self.assertIsNone(result["urgent_warning"])
        self.assertIsNone(result["all_campaigns"])
        self.assertIn("no recall", result["message"].lower())
        self.assertEqual(result["consent"]["fields"], ["Year", "Make", "Model"])
        self.assertTrue(fetch.call_args[0][0].startswith("https://api.nhtsa.gov/"))

    def test_online_vehicle_recall_rejects_a_malformed_answer(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        with patch(
            "offgrid.mechanic._fetch_json",
            return_value={"Count": 5, "results": None},
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertFalse(result["online"])
        self.assertTrue(result["sent"])
        self.assertEqual(result["results"], [])
        self.assertIn("unexpected", result["message"].lower())

    def test_online_recall_failure_returns_official_links(self):
        item = self.mechanic.add(
            {
                "name": "Work Truck",
                "kind": "vehicle",
                "year": "2021",
                "make": "Ford",
                "model": "F-150",
            }
        )
        with patch(
            "offgrid.mechanic._fetch_json",
            side_effect=RecallUnavailable("the service did not answer"),
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertFalse(result["online"])
        self.assertTrue(result["sent"])
        self.assertEqual(result["results"], [])
        self.assertIn("service did not answer", result["message"])
        urls = " ".join(row["url"] for row in result["links"])
        self.assertIn("nhtsa.gov/recalls", urls)
        self.assertIn("vpic.nhtsa.dot.gov/decoder", urls)

    def test_online_appliance_recall_filters_cpsc_matches(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        payload = [
            {
                "RecallNumber": "26407",
                "RecallDate": "2026-04-16T00:00:00",
                "Title": "Generac portable generators GP6500 recall",
                "Description": "Recalled unit types include GP6500.",
                "URL": "https://www.cpsc.gov/Recalls/2026/Generac",
                "Products": [{"Name": "Generac Portable Generators"}],
                "Hazards": [{"Name": "Burn and fire hazard"}],
                "Remedies": [{"Name": "Contact Generac for a repair"}],
            },
            {
                "RecallNumber": "99999",
                "RecallDate": "2026-01-01T00:00:00",
                "Title": "Unrelated dishwasher recall",
                "Description": "A different product.",
                "URL": "https://evil.example/recall",
            },
            {
                "RecallNumber": "99998",
                "RecallDate": "2026-01-02T00:00:00",
                "Title": "Acme GP6500 charger recall",
                "Description": "Acme model GP6500 is not a Generac product.",
                "URL": "https://www.cpsc.gov/Recalls/2026/Acme",
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload) as fetch:
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "26407")
        self.assertEqual(
            result["results"][0]["url"], "https://www.cpsc.gov/Recalls/2026/Generac"
        )
        self.assertEqual(result["results"][0]["agency"], "CPSC")
        self.assertEqual(result["consent"]["fields"], ["Model"])
        self.assertEqual(result["consent"]["summary"], "GP6500")
        self.assertIn("only on this computer", result["consent"]["note"].lower())
        query = fetch.call_args[0][0]
        self.assertNotIn("Manufacturer=", query)
        self.assertIn("RecallDescription=GP6500", query)

    def test_cpsc_groups_reannounced_recalls_by_product_latest_first(self):
        item = self.mechanic.add(
            {
                "name": "Camp Generator",
                "kind": "generator",
                "make": "Generac",
                "model": "GP6500",
            }
        )
        payload = [
            {
                "RecallNumber": "21173",
                "RecallDate": "2021-07-29T00:00:00",
                "Title": (
                    "Generac Recalls Portable Generators Due to Finger "
                    "Amputation and Crushing Hazards"
                ),
                "Description": "The recalled generators include GP6500.",
                "Products": [
                    {
                        "Name": (
                            "Generac® and DR® 6500 Watt and 8000 Watt "
                            "portable generators"
                        )
                    }
                ],
                "Manufacturers": [
                    {"Name": "Generac Power Systems, of Waukesha, Wis."}
                ],
                "URL": "https://www.cpsc.gov/Recalls/2021/Generac",
            },
            {
                "RecallNumber": "19001",
                "RecallDate": "2019-03-01T00:00:00",
                "Title": "Generac Recalls Portable Generators",
                "Description": "The recalled generators include GP6500.",
                "Products": [
                    {
                        "Name": (
                            "Generac® and DR® 6500 Watt and 8000 Watt "
                            "portable generators"
                        )
                    }
                ],
                "Manufacturers": [
                    {"Name": "Generac Power Systems, of Waukesha, Wis."}
                ],
                "URL": "https://www.cpsc.gov/Recalls/2019/Generac",
            },
            {
                "RecallNumber": "23040",
                "RecallDate": "2022-11-10T00:00:00",
                "Title": (
                    "CPSC Reannounces Recall of Generac Portable Generators"
                ),
                "Description": "The recalled generators include GP6500.",
                "Products": [
                    {
                        "Name": (
                            "Generac® and DR® 6500 Watt and 8000-Watt "
                            "portable generators"
                        )
                    }
                ],
                "Manufacturers": [
                    {"Name": "Generac Power Systems, of Waukesha, Wisconsin"}
                ],
                "URL": "https://www.cpsc.gov/Recalls/2023/Generac",
            },
            {
                "RecallNumber": "26407",
                "RecallDate": "2026-04-16T00:00:00",
                "Title": "Generac Power Systems Recalls Portable Generators",
                "Description": "The recalled generators include GP6500.",
                "Products": [{"Name": "Generac Portable Generators"}],
                "Manufacturers": [{"Name": "Generac Power Systems"}],
                "URL": "https://www.cpsc.gov/Recalls/2026/Generac",
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notice_count"], 4)
        self.assertEqual(
            [row["id"] for row in result["results"]], ["26407", "23040"]
        )
        self.assertEqual(
            [notice["id"] for notice in result["results"][1]["notices"]],
            ["23040", "21173", "19001"],
        )
        self.assertEqual(result["results"][1]["date"], "2022-11-10")
        self.assertIn("4 recall notices for 2 products", result["message"])

        formatted = format_recall(result)
        self.assertIn("Earlier official notices:", formatted)
        self.assertNotIn("All official notices:", formatted)
        self.assertLess(formatted.index("26407"), formatted.index("23040"))
        self.assertLess(formatted.index("23040"), formatted.index("21173"))
        self.assertLess(formatted.index("21173"), formatted.index("19001"))
        self.assertEqual(formatted.count("23040"), 1)
        self.assertEqual(formatted.count("21173"), 1)
        self.assertEqual(formatted.count("19001"), 1)
        self.assertEqual(
            formatted.count("https://www.cpsc.gov/Recalls/2023/Generac"), 1
        )
        self.assertEqual(
            formatted.count("https://www.cpsc.gov/Recalls/2021/Generac"), 1
        )
        self.assertEqual(
            formatted.count("https://www.cpsc.gov/Recalls/2019/Generac"), 1
        )

    def test_cpsc_format_skips_the_result_notice_by_id(self):
        result = {
            "agency": "CPSC",
            "online": True,
            "sent": True,
            "checked_at": "2026-12-12T00:00:00+00:00",
            "message": "",
            "results": [
                {
                    "agency": "CPSC",
                    "id": "B",
                    "title": "Current notice",
                    "date": "2021-01-01",
                    "url": "https://www.cpsc.gov/Recalls/B",
                    "notices": [
                        {
                            "id": "A",
                            "date": "2020-01-01",
                            "title": "Older notice",
                            "url": "https://www.cpsc.gov/Recalls/A",
                        },
                        {
                            "id": "B",
                            "date": "2021-01-01",
                            "title": "Current notice",
                            "url": "https://www.cpsc.gov/Recalls/B",
                        },
                        {
                            "id": "C",
                            "date": "2019-01-01",
                            "title": "Oldest notice",
                            "url": "https://www.cpsc.gov/Recalls/C",
                        },
                    ],
                }
            ],
            "links": [],
            "notice": "This check uses public recall data.",
        }

        formatted = format_recall(result)

        self.assertIn("Earlier official notices:", formatted)
        self.assertEqual(formatted.count("Recalls/B"), 1)
        self.assertIn("Recalls/A", formatted)
        self.assertIn("Recalls/C", formatted)

    def test_cpsc_urgent_note_recognizes_official_safety_text(self):
        cases = (
            ("Stop using the generator immediately.", "stop using"),
            ("Stop use immediately.", "stop using"),
            ("Do not use the charger.", "do not use"),
            ("Should not be used.", "do not use"),
            ("Fire hazard.", "fire"),
            ("Burn hazard.", "burns"),
            ("Burning smell.", "burns"),
            ("Electric shock hazard.", "shock"),
            ("Shocking hazard.", "shock"),
        )
        for text, expected in cases:
            note = _cpsc_urgent_note({"Title": text})
            self.assertIn(expected, note.lower(), text)

        for text in (
            "Burner assembly",
            "Contact your local fire department.",
            "Shock absorber assembly.",
            "Fire extinguisher included.",
        ):
            self.assertEqual(_cpsc_urgent_note({"Title": text}), "", text)
        self.assertIsNone(
            _cpsc_urgent_warning(
                [{"Title": "Portable generator recall", "Description": "Normal use."}]
            )
        )
        single = _cpsc_urgent_warning(
            [
                {
                    "RecallNumber": "A",
                    "URL": "https://www.cpsc.gov/Recalls/2026/Generac",
                    "Title": "Do not use the generator.",
                }
            ]
        )
        self.assertEqual(single["count"], 1)
        self.assertEqual(single["label"], "Official CPSC notice")
        self.assertEqual(single["url"], "https://www.cpsc.gov/Recalls/2026/Generac")
        self.assertIn("1 recall notice urgent", single["message"])
        self.assertIn(
            "fire",
            _cpsc_urgent_note(
                {
                    "Title": "Portable generator recall",
                    "Hazards": [{"Name": "Fire"}],
                }
            ).lower(),
        )
        self.assertIn(
            "stop using",
            _cpsc_urgent_note(
                {
                    "Title": "Portable generator recall",
                    "Remedies": [{"Name": "Consumers should stop using it."}],
                }
            ).lower(),
        )

    def test_cpsc_urgent_warning_shows_first_in_cli(self):
        item = self.mechanic.add(
            {
                "name": "Camp Generator",
                "kind": "generator",
                "make": "Generac",
                "model": "GP6500",
            }
        )
        payload = [
            {
                "RecallNumber": "A1",
                "RecallDate": "2026-04-16T00:00:00",
                "Title": "Generac Recalls Portable Generators Due to Fire Hazard",
                "Description": "Consumers should stop using the GP6500 generators.",
                "Products": [{"Name": "Generac portable generators"}],
                "Manufacturers": [{"Name": "Generac Power Systems"}],
                "URL": "https://www.cpsc.gov/Recalls/2026/Generac",
            },
            {
                "RecallNumber": "B1",
                "RecallDate": "2025-01-01T00:00:00",
                "Title": "Generac Recalls Portable Generators",
                "Description": "The GP6500 generators can cause burns.",
                "Products": [{"Name": "Generac portable generators"}],
                "Manufacturers": [{"Name": "Generac Power Systems"}],
                "URL": "https://www.cpsc.gov/Recalls/2025/Generac",
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        warning = result["urgent_warning"]
        self.assertEqual(warning["count"], 2)
        self.assertIn("2 recall notices urgent", warning["message"])
        self.assertIn("stop using", warning["message"].lower())
        self.assertIn("burns", warning["message"].lower())
        self.assertEqual(warning["url"], "https://www.cpsc.gov/Recalls")
        self.assertEqual(warning["label"], "Official CPSC page")
        self.assertTrue(result["results"][0]["urgent"])
        self.assertIn("stop using", result["results"][0]["urgent_note"].lower())

        formatted = format_recall(result)
        self.assertIn("URGENT:", formatted)
        self.assertIn("Official link: https://www.cpsc.gov/Recalls", formatted)
        self.assertLess(formatted.index("URGENT:"), formatted.index("CPSC returned"))

    def test_cpsc_keeps_same_product_name_from_different_makers_separate(self):
        item = self.mechanic.add(
            {"name": "Generator", "kind": "generator", "model": "GEN-1"}
        )
        payload = [
            {
                "RecallNumber": "A1",
                "RecallDate": "2026-01-01T00:00:00",
                "Title": "Acme portable generator recall",
                "Description": "The recalled generator is model GEN-1.",
                "Products": [{"Name": "Portable generators"}],
                "Manufacturers": [{"Name": "Acme Corporation"}],
            },
            {
                "RecallNumber": "B1",
                "RecallDate": "2026-02-01T00:00:00",
                "Title": "Beta portable generator recall",
                "Description": "The recalled generator is model GEN-1.",
                "Products": [{"Name": "Portable generators"}],
                "Manufacturers": [{"Name": "Beta Industries"}],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual(
            [row["id"] for row in result["results"]], ["B1", "A1"]
        )

    def test_cpsc_keeps_all_products_and_notices_past_the_display_limit(self):
        item = self.mechanic.add(
            {"name": "Generator", "kind": "generator", "model": "GEN-1"}
        )
        payload = [
            {
                "RecallNumber": f"{index:05d}",
                "RecallDate": f"2026-01-{index:02d}T00:00:00",
                "Title": f"Maker {index} portable generator recall",
                "Description": "The recalled generator is model GEN-1.",
                "Products": [{"Name": f"Portable generator {index}"}],
                "Manufacturers": [{"Name": f"Maker {index}"}],
            }
            for index in range(1, 12)
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 11)
        self.assertEqual(result["notice_count"], 11)
        self.assertEqual(len(result["results"]), 11)
        self.assertEqual(
            [row["id"] for row in result["results"]],
            [f"{index:05d}" for index in range(11, 0, -1)],
        )

    def test_cpsc_keeps_different_models_with_the_same_product_name_separate(self):
        item = self.mechanic.add(
            {
                "name": "Dishwasher",
                "kind": "appliance",
                "make": "Whirlpool",
                "model": "DU1055XTV",
            }
        )
        payload = [
            {
                "RecallNumber": "A1",
                "RecallDate": "2005-08-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": "The recalled dishwashers have model number DU1055XTV.",
                "Products": [
                    {"Name": "Whirlpool brand dishwashers", "Model": "DU1055XTV"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
            {
                "RecallNumber": "B1",
                "RecallDate": "2005-09-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": "The recalled dishwashers have model number DU1055XTV.",
                "Products": [
                    {"Name": "Whirlpool brand dishwashers", "Model": "DU1100XTP"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual([row["id"] for row in result["results"]], ["B1", "A1"])

    def test_cpsc_groups_short_and_full_maker_name(self):
        item = self.mechanic.add(
            {
                "name": "Camp Generator",
                "kind": "generator",
                "make": "Generac",
                "model": "GP6500",
            }
        )
        payload = [
            {
                "RecallNumber": "21173",
                "RecallDate": "2021-07-29T00:00:00",
                "Title": "Generac Recalls Portable Generators",
                "Description": "The recalled generators include GP6500.",
                "Products": [{"Name": "Portable generators"}],
                "Manufacturers": [{"Name": "Generac"}],
            },
            {
                "RecallNumber": "23040",
                "RecallDate": "2022-11-10T00:00:00",
                "Title": "Generac Reannounces Portable Generators",
                "Description": "The recalled generators include GP6500.",
                "Products": [{"Name": "Portable generators"}],
                "Manufacturers": [
                    {"Name": "Generac Power Systems, of Waukesha, Wis."}
                ],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual(
            [notice["id"] for notice in result["results"][0]["notices"]],
            ["23040", "21173"],
        )

    def test_cpsc_keeps_more_than_ten_notices_for_one_product(self):
        item = self.mechanic.add(
            {
                "name": "Camp Generator",
                "kind": "generator",
                "make": "Generac",
                "model": "GP6500",
            }
        )
        payload = [
            {
                "RecallNumber": f"{index:05d}",
                "RecallDate": f"2026-01-{index:02d}T00:00:00",
                "Title": "Generac reannounces portable generator recall",
                "Description": "The recalled generators include GP6500.",
                "Products": [{"Name": "Generac portable generators"}],
                "Manufacturers": [{"Name": "Generac Power Systems"}],
            }
            for index in range(1, 12)
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["notice_count"], 11)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(len(result["results"][0]["notices"]), 11)
        self.assertEqual(
            [notice["id"] for notice in result["results"][0]["notices"]],
            [f"{index:05d}" for index in range(11, 0, -1)],
        )

    def test_cpsc_brand_filter_ignores_free_text_description_evidence(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        payload = [
            {
                "RecallNumber": "26407",
                "RecallDate": "2026-04-16T00:00:00",
                "Title": "Portable generator recall",
                "Description": "The recalled units include GP6500.",
                "Products": [{"Name": "Portable generators"}],
                "Manufacturers": [{"Name": "Generac Power Systems"}],
            },
            {
                "RecallNumber": "99997",
                "RecallDate": "2026-01-01T00:00:00",
                "Title": "Acme GP6500 charger recall",
                "Description": "A replacement part that works with Generac products.",
                "Products": [
                    {
                        "Name": "Acme charger",
                        "Description": "Works with Generac GP6500 generators",
                    }
                ],
                "Manufacturers": [{"Name": "Acme Corporation"}],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "26407")

    def test_cpsc_model_only_query_finds_an_oem_rebrand_recall(self):
        item = self.mechanic.add(
            {
                "name": "Basement Dehumidifier",
                "kind": "appliance",
                "make": "General Electric",
                "model": "AHG25LAG1",
            }
        )
        payload = [
            {
                "RecallNumber": "01130",
                "RecallDate": "2014-01-22T00:00:00",
                "Title": (
                    "CPSC, LG Electronics Inc. Announce Recall of Goldstar, "
                    "General Electric Dehumidifiers"
                ),
                "Description": (
                    "The recalled dehumidifiers have model number AHG25LAG1."
                ),
                "Manufacturers": [{"Name": "LG Electronics Inc."}],
                "URL": "https://www.cpsc.gov/Recalls/2014/LG-Dehumidifiers",
            }
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload) as fetch:
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "01130")
        self.assertEqual(result["consent"]["fields"], ["Model"])
        query = fetch.call_args[0][0]
        self.assertIn("RecallDescription=AHG25LAG1", query)
        self.assertNotIn("Manufacturer=", query)

    def test_cpsc_product_name_ignores_model_lists_for_grouping(self):
        self.assertEqual(
            _cpsc_product_name(
                "Agrish Adult Portable Bed Rails, models 12014, AG-12011 and 12016"
            ),
            "agrish adult portable bed rail",
        )
        self.assertEqual(
            _cpsc_product_name("All models of Kids2 Rocking Sleepers"),
            "kids2 rocking sleeper",
        )
        self.assertEqual(
            _cpsc_product_name(
                "Generac® and DR® 6500 Watt and 8000-Watt portable generators"
            ),
            "generac and dr 6500 watt and 8000 watt portable generator",
        )
        self.assertEqual(
            _cpsc_product_name("All Models of Rock 'n Play Sleeper"),
            "rock n play sleeper",
        )
        self.assertEqual(
            _cpsc_product_name("All models of Rock 'n Play Sleepers"),
            "rock n play sleeper",
        )
        self.assertEqual(
            _cpsc_product_name("Cooluli Minifridges"),
            _cpsc_product_name(
                "Cooluli Minifridges, 10-Liter and 15-Liter models"
            ),
        )
        self.assertEqual(
            _cpsc_product_name(
                "Black & Decker Spacemaker Coffeemaker "
                "(Models 3660 TY1, 3680 TY1)"
            ),
            _cpsc_product_name("Black & Decker Spacemaker Coffeemaker"),
        )

    def test_cpsc_groups_singular_and_plural_reannouncement(self):
        item = self.mechanic.add(
            {"name": "Sleeper", "kind": "other", "model": "ROCK1"}
        )
        payload = [
            {
                "RecallNumber": "19105",
                "RecallDate": "2019-04-12T00:00:00",
                "Title": "Rock 'n Play Sleeper recall",
                "Description": "The recalled sleeper is model ROCK1.",
                "Products": [{"Name": "All Models of Rock 'n Play Sleeper"}],
                "Manufacturers": [],
            },
            {
                "RecallNumber": "23088",
                "RecallDate": "2023-01-09T00:00:00",
                "Title": "Kids2 Reannounces Rock 'n Play Sleeper recall",
                "Description": "The recalled sleeper is model ROCK1.",
                "Products": [{"Name": "All models of Rock 'n Play Sleepers"}],
                "Manufacturers": [],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual(
            [notice["id"] for notice in result["results"][0]["notices"]],
            ["23088", "19105"],
        )

    def test_cpsc_model_prefix_keeps_different_models_separate(self):
        item = self.mechanic.add(
            {
                "name": "Dishwasher",
                "kind": "appliance",
                "make": "Whirlpool",
                "model": "DU1055XTV",
            }
        )
        payload = [
            {
                "RecallNumber": "A1",
                "RecallDate": "2005-08-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [
                    {"Name": "Whirlpool brand dishwashers", "Model": "DU1055XTV"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
            {
                "RecallNumber": "B1",
                "RecallDate": "2005-09-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [
                    {"Name": "Whirlpool brand dishwashers", "Model": "DU1100XTP"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", side_effect=[[], payload]):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual(
            [row["id"] for row in result["results"]], ["B1", "A1"]
        )

    def test_cpsc_model_prefix_keeps_a_safe_short_handle(self):
        self.assertEqual(_cpsc_model_prefix("DU1055XTV"), "DU1")
        self.assertEqual(_cpsc_model_prefix("du1055xtv"), "du1")
        self.assertEqual(_cpsc_model_prefix("DU-1055XTV"), "DU1")
        self.assertEqual(_cpsc_model_prefix("WMH53520CS"), "WMH5")
        self.assertEqual(_cpsc_model_prefix("JJW2"), "")
        self.assertEqual(_cpsc_model_prefix("ABC"), "")

    def test_cpsc_model_prefix_finds_a_short_listing_without_wrong_brands(self):
        item = self.mechanic.add(
            {
                "name": "Whirlpool dishwasher",
                "kind": "appliance",
                "make": "Whirlpool",
                "model": "DU1055XTV",
            }
        )
        wrong_exact = {
            "RecallNumber": "99998",
            "RecallDate": "2005-07-01T00:00:00",
            "Title": "Maytag Recalls Dishwashers Due to Fire Hazard",
            "Description": (
                "The recalled dishwashers have model number DU1055XTV."
            ),
            "Products": [{"Name": "Maytag brand dishwashers"}],
            "Manufacturers": [{"Name": "Maytag Corporation"}],
        }
        payload = [
            {
                "RecallNumber": "05123",
                "RecallDate": "2005-08-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [{"Name": "Whirlpool brand dishwashers"}],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
                "URL": "https://www.cpsc.gov/Recalls/2005/Whirlpool-Dishwashers",
            },
            {
                "RecallNumber": "99999",
                "RecallDate": "2005-09-01T00:00:00",
                "Title": "Maytag Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [{"Name": "Maytag brand dishwashers"}],
                "Manufacturers": [{"Name": "Maytag Corporation"}],
            },
        ]

        with patch(
            "offgrid.mechanic._fetch_json", side_effect=[[wrong_exact], payload]
        ) as fetch:
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "05123")
        self.assertEqual(fetch.call_count, 2)
        exact = fetch.call_args_list[0][0][0]
        fallback = fetch.call_args_list[1][0][0]
        self.assertIn("RecallDescription=DU1055XTV", exact)
        self.assertIn("RecallDescription=DU1", fallback)
        self.assertNotIn("Manufacturer=", exact + fallback)
        self.assertIn("RecallDescription=DU1", result["source"])
        self.assertEqual(result["consent"]["fields"], ["Model"])

        maytag = self.mechanic.add(
            {
                "name": "Maytag dishwasher",
                "kind": "appliance",
                "make": "Maytag",
                "model": "DU1055XTV",
            }
        )
        with patch("offgrid.mechanic._fetch_json", side_effect=[[], payload[:1]]):
            wrong = self.mechanic.check_recalls(
                maytag["id"], consent=True, allow_network=True
            )

        self.assertTrue(wrong["online"])
        self.assertEqual(wrong["count"], 0, wrong)
        self.assertEqual(wrong["results"], [])

    def test_cpsc_model_prefix_does_not_group_without_model_identity(self):
        item = self.mechanic.add(
            {
                "name": "Dishwasher",
                "kind": "appliance",
                "make": "Whirlpool",
                "model": "DU1055XTV",
            }
        )
        payload = [
            {
                "RecallNumber": "A1",
                "RecallDate": "2005-08-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [{"Name": "Whirlpool brand dishwashers"}],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
            {
                "RecallNumber": "B1",
                "RecallDate": "2005-09-01T00:00:00",
                "Title": "Whirlpool Recalls Dishwashers Due to Fire Hazard",
                "Description": (
                    "The recalled dishwashers have model numbers beginning "
                    "with DU1."
                ),
                "Products": [{"Name": "Whirlpool brand dishwashers"}],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            },
        ]

        with patch("offgrid.mechanic._fetch_json", side_effect=[[], payload]):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["notice_count"], 2)
        self.assertEqual([row["id"] for row in result["results"]], ["B1", "A1"])
        self.assertEqual([len(row["notices"]) for row in result["results"]], [1, 1])

    def test_cpsc_ge_abbreviation_matches_the_full_brand_name(self):
        item = self.mechanic.add(
            {
                "name": "Basement Dehumidifier",
                "kind": "appliance",
                "make": "GE",
                "model": "AHG25LAG1",
            }
        )
        payload = [
            {
                "RecallNumber": "01130",
                "RecallDate": "2014-01-22T00:00:00",
                "Title": (
                    "CPSC, LG Electronics Inc. Announce Recall of Goldstar, "
                    "General Electric Dehumidifiers"
                ),
                "Description": (
                    "The recalled dehumidifiers have model number AHG25LAG1."
                ),
                "Manufacturers": [{"Name": "LG Electronics Inc."}],
            }
        ]

        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "01130")

    def test_cpsc_sister_brands_do_not_match_a_whirlpool_only_recall(self):
        payload = [
            {
                "RecallNumber": "16253",
                "RecallDate": "2016-08-24T00:00:00",
                "Title": "Whirlpool Recalls Microwaves Due to Fire Hazard",
                "Description": "The recalled microwaves have model number WMH53520CS.",
                "Products": [
                    {"Name": "Whirlpool brand microwave hood combinations"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            }
        ]

        for make in ("KitchenAid", "Maytag", "Amana"):
            item = self.mechanic.add(
                {
                    "name": make + " microwave",
                    "kind": "appliance",
                    "make": make,
                    "model": "WMH53520CS",
                }
            )
            with patch("offgrid.mechanic._fetch_json", return_value=payload):
                result = self.mechanic.check_recalls(
                    item["id"], consent=True, allow_network=True
                )
            self.assertEqual(result["count"], 0, make)
            self.assertEqual(result["results"], [], make)

    def test_cpsc_jennair_spellings_match(self):
        payload = [
            {
                "RecallNumber": "15200",
                "RecallDate": "2004-10-07T00:00:00",
                "Title": "Whirlpool Recalls Jenn-Air Wall Ovens Due to Risk of Burns",
                "Description": "The recalled wall ovens have model number JJW2.",
                "Products": [
                    {"Name": "Jenn-Air Single, Double Wall Ovens"}
                ],
                "Manufacturers": [{"Name": "Whirlpool Corporation"}],
            }
        ]

        for make in ("JennAir", "Jenn-Air"):
            item = self.mechanic.add(
                {
                    "name": make + " wall oven",
                    "kind": "appliance",
                    "make": make,
                    "model": "JJW2",
                }
            )
            with patch("offgrid.mechanic._fetch_json", return_value=payload):
                result = self.mechanic.check_recalls(
                    item["id"], consent=True, allow_network=True
                )
            self.assertEqual(result["count"], 1, make)
            self.assertEqual(result["results"][0]["id"], "15200", make)

    def test_online_recall_rejects_an_unsafe_result_url(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        payload = [
            {
                "RecallNumber": "26407",
                "Title": "Generac GP6500 recall",
                "Description": "GP6500 is included.",
                "URL": "https://evil.example/recall",
            }
        ]
        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertEqual(result["results"][0]["url"], "https://www.cpsc.gov/Recalls")
        self.assertEqual(
            result["results"][0]["notices"][0]["url"],
            "https://www.cpsc.gov/Recalls",
        )

    def test_cpsc_handles_malformed_product_lists(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        payload = [
            {
                "RecallNumber": "26407",
                "Title": "Generac GP6500 recall",
                "Description": "GP6500 is included.",
                "Products": {"Name": "not a list"},
                "Manufacturers": "not a list",
                "URL": "https://www.cpsc.gov/Recalls/2026/Generac",
            }
        ]
        with patch("offgrid.mechanic._fetch_json", return_value=payload):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["online"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["id"], "26407")

    def test_recheck_reminder_is_local_and_snapshot_does_not_use_network(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        today = date(2026, 12, 12)

        self.assertTrue(recheck_info(item, today)["due"])
        stale = dict(item, last_checked="2026-09-01")
        stale_info = recheck_info(stale, today)
        self.assertTrue(stale_info["due"])
        self.assertEqual(stale_info["next"], "2026-11-30")
        self.assertIn("Last checked: 2026-09-01", stale_info["note"])
        self.assertIn("Recheck due", stale_info["note"])
        self.assertIn("nothing is sent without your consent", stale_info["note"].lower())

        fresh = dict(item, last_checked="2026-12-12")
        fresh_info = recheck_info(fresh, today)
        self.assertFalse(fresh_info["due"])
        self.assertEqual(fresh_info["next"], "2027-03-12")
        self.assertIn("Next recheck after 2027-03-12", fresh_info["note"])

        with patch("offgrid.mechanic._fetch_json") as fetch:
            snapshot = self.mechanic.snapshot()
        fetch.assert_not_called()
        self.assertEqual(snapshot["equipment"][0]["last_checked"], "")
        self.assertTrue(snapshot["equipment"][0]["recheck"]["due"])

    def test_recheck_survives_unreadable_and_far_future_saved_dates(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        path = self.root / ".offgrid" / "mechanic.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["equipment"][0]["last_checked"] = "2026-02-30"
        path.write_text(json.dumps(data), encoding="utf-8")

        corrupt = self.mechanic.snapshot()["equipment"][0]
        self.assertEqual(corrupt["last_checked"], "2026-02-30")
        self.assertTrue(corrupt["recheck"]["due"])
        self.assertIn("unreadable", corrupt["recheck"]["note"])
        preview = self.mechanic.recall_preview(item["id"])
        self.assertIn("Last local check: 2026-02-30", format_recall(preview))
        added = self.mechanic.add({"name": "Shop Fan", "kind": "other"})
        self.assertEqual(added["last_checked"], "")

        data["equipment"][0]["last_checked"] = "9999-12-31"
        path.write_text(json.dumps(data), encoding="utf-8")
        far = self.mechanic.snapshot()["equipment"][0]
        self.assertEqual(far["last_checked"], "9999-12-31")
        self.assertFalse(far["recheck"]["due"])
        self.assertEqual(far["recheck"]["next"], "")

    def test_diagnosis_plan_banner_uses_only_the_local_check_date(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        path = self.root / ".offgrid" / "mechanic.json"
        data = json.loads(path.read_text(encoding="utf-8"))

        with patch("offgrid.mechanic._fetch_json") as fetch:
            plan = self.mechanic.diagnose(item["id"], "will not start")
        fetch.assert_not_called()
        self.assertEqual(plan["recall_banner"]["status"], "not_checked")
        self.assertIn("not run", plan["recall_banner"]["title"].lower())

        fresh = date.today() - timedelta(days=1)
        data["equipment"][0]["last_checked"] = fresh.isoformat()
        path.write_text(json.dumps(data), encoding="utf-8")
        plan = self.mechanic.diagnose(item["id"], "will not start")
        self.assertEqual(plan["recall_banner"]["status"], "current")
        self.assertIn(
            "Next recheck after "
            + (fresh + timedelta(days=90)).isoformat(),
            plan["recall_banner"]["note"],
        )

        data["equipment"][0]["last_checked"] = (
            date.today() - timedelta(days=200)
        ).isoformat()
        path.write_text(json.dumps(data), encoding="utf-8")
        plan = self.mechanic.diagnose(item["id"], "will not start")
        self.assertEqual(plan["recall_banner"]["status"], "due")
        self.assertIn("Recall check due", format_plan(plan))
        self.assertIn("No recall result is stored", plan["recall_banner"]["note"])

        data["equipment"][0]["last_checked"] = "9999-12-31"
        path.write_text(json.dumps(data), encoding="utf-8")
        plan = self.mechanic.diagnose(item["id"], "will not start")
        self.assertEqual(plan["recall_banner"]["status"], "current")
        self.assertEqual(plan["recall_banner"]["note"], "No recall result is stored.")

        data["equipment"][0]["last_checked"] = "2026-02-30"
        path.write_text(json.dumps(data), encoding="utf-8")
        plan = self.mechanic.diagnose(item["id"], "will not start")
        self.assertEqual(plan["recall_banner"]["status"], "unreadable")
        self.assertIn("unreadable", plan["recall_banner"]["title"].lower())

    def test_failed_online_recall_does_not_update_local_check_date(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        with patch(
            "offgrid.mechanic._fetch_json",
            side_effect=RecallUnavailable("the service did not answer"),
        ):
            result = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=True
            )

        self.assertTrue(result["sent"])
        self.assertFalse(result["online"])
        saved = json.loads(
            (self.root / ".offgrid" / "mechanic.json").read_text(encoding="utf-8")
        )
        self.assertEqual(saved["equipment"][0]["last_checked"], "")

    def test_online_recall_stays_offline_without_network_or_identifiers(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        with patch("offgrid.mechanic._fetch_json") as fetch:
            offline = self.mechanic.check_recalls(
                item["id"], consent=True, allow_network=False
            )
            missing = self.mechanic.add(
                {"name": "Unknown Appliance", "kind": "appliance", "make": "LG"}
            )
            missing_result = self.mechanic.check_recalls(
                missing["id"], consent=True, allow_network=True
            )

        self.assertFalse(offline["online"])
        self.assertFalse(offline["sent"])
        self.assertEqual(offline["checked_at"], "")
        self.assertIn("online checks are off", offline["message"].lower())
        self.assertIn("cpsc.gov/Recalls", " ".join(row["url"] for row in offline["links"]))
        self.assertFalse(missing_result["online"])
        self.assertFalse(missing_result["sent"])
        self.assertIn("model number", missing_result["message"].lower())
        fetch.assert_not_called()

    def test_recall_preview_does_not_use_the_network_or_store_results(self):
        item = self.mechanic.add(
            {"name": "Camp Generator", "kind": "generator", "make": "Generac", "model": "GP6500"}
        )
        before = (self.root / ".offgrid" / "mechanic.json").read_text(encoding="utf-8")
        with patch("offgrid.mechanic._fetch_json") as fetch:
            preview = self.mechanic.recall_preview(item["id"])
        after = (self.root / ".offgrid" / "mechanic.json").read_text(encoding="utf-8")

        self.assertFalse(preview["online"])
        self.assertFalse(preview["sent"])
        self.assertIn("not requested", preview["message"].lower())
        self.assertEqual(before, after)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
