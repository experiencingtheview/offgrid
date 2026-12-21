"""The fit checker names a tier, recommends only models that fit, and is honest."""

import unittest

from offgrid import fit_check


def raw(**overrides):
    data = {
        "os": "Linux",
        "machine": "x86_64",
        "cpu_count": 8,
        "cpu_model": "AMD Ryzen 7",
        "ram_gb": 16.0,
        "disk_free_gb": 200.0,
        "disk_total_gb": 512.0,
        "accelerators": [],
        "vram_gb": 0.0,
        "android": False,
    }
    data.update(overrides)
    return data


class TierTests(unittest.TestCase):
    def test_phone_is_broke_boy_tier(self):
        report = fit_check.build_report(raw(android=True, ram_gb=6.0, machine="aarch64"))
        self.assertEqual(report["tier"]["key"], "broke_boy")
        self.assertIn("Broke Boy", report["tier"]["label"])

    def test_small_board_is_broke_boy_tier(self):
        report = fit_check.build_report(raw(machine="aarch64", ram_gb=8.0, cpu_count=4))
        self.assertEqual(report["tier"]["key"], "broke_boy")

    def test_eight_gb_laptop_is_starter(self):
        self.assertEqual(fit_check.build_report(raw(ram_gb=8.0))["tier"]["key"], "starter")

    def test_sixteen_gb_machine_is_mid(self):
        self.assertEqual(fit_check.build_report(raw(ram_gb=16.0))["tier"]["key"], "mid")

    def test_24gb_gpu_is_high_tier(self):
        report = fit_check.build_report(raw(ram_gb=16.0, vram_gb=24.0, accelerators=["nvidia:RTX 4090 24GB"]))
        self.assertEqual(report["tier"]["key"], "high")

    def test_32gb_memory_is_high_tier(self):
        self.assertEqual(fit_check.build_report(raw(ram_gb=32.0))["tier"]["key"], "high")

    def test_missing_memory_is_unknown_not_guessed(self):
        report = fit_check.build_report({"os": "Linux", "machine": "x86_64", "ram_gb": 0, "vram_gb": 0})
        self.assertEqual(report["tier"]["key"], "unknown")
        self.assertIsNone(report["recommended"])


class ModelFitTests(unittest.TestCase):
    def test_small_tiers_never_recommend_large_models_or_glimmer(self):
        for ram in (4.0, 6.0, 8.0):
            report = fit_check.build_report(raw(ram_gb=ram))
            self.assertNotEqual(report["tier"]["key"], "high")
            glimmer = report["glimmer"]
            self.assertFalse(glimmer["fits"])
            self.assertEqual(glimmer["status"], "high_tier_candidate_only")
            recommended = report["recommended"]
            self.assertIsNotNone(recommended)
            self.assertNotIn(recommended["id"], ("35b", "80b", "glimmer"))

    def test_broke_boy_never_gets_a_seven_b(self):
        report = fit_check.build_report(raw(android=True, ram_gb=6.0, machine="aarch64"))
        self.assertEqual(report["recommended"]["id"], "3b")
        seven = next(item for item in report["models"] if item["id"] == "7b")
        self.assertFalse(seven["fits"])

    def test_glimmer_is_high_tier_candidate_only_and_never_default(self):
        report = fit_check.build_report(raw(ram_gb=32.0, disk_free_gb=100.0))
        self.assertTrue(report["glimmer"]["fits"])
        self.assertIn("parked candidate", report["glimmer"]["note"].lower())
        self.assertNotEqual(report["recommended"]["id"], "glimmer")
        self.assertEqual(report["recommended"]["id"], "35b")

    def test_glimmer_needs_high_gate_and_disk(self):
        low_disk = fit_check.build_report(raw(ram_gb=32.0, disk_free_gb=10.0))
        self.assertFalse(low_disk["glimmer"]["fits"])
        self.assertIn("19 GB", low_disk["glimmer"]["note"])

    def test_80b_is_opt_in_and_never_auto_recommended(self):
        report = fit_check.build_report(raw(ram_gb=64.0, disk_free_gb=200.0))
        eighty = next(item for item in report["models"] if item["id"] == "80b")
        self.assertTrue(eighty["fits"])
        self.assertTrue(eighty["opt_in"])
        self.assertEqual(report["recommended"]["id"], "35b")

    def test_disk_limit_blocks_a_model_that_needs_more_space(self):
        report = fit_check.build_report(raw(ram_gb=16.0, disk_free_gb=5.0))
        fourteen = next(item for item in report["models"] if item["id"] == "14b")
        self.assertFalse(fourteen["fits"])
        self.assertIsNotNone(report["recommended"])
        self.assertIn(report["recommended"]["id"], ("0.5b", "3b", "7b"))


class PowerTests(unittest.TestCase):
    def test_no_power_input_makes_no_runtime_claim(self):
        report = fit_check.build_report(raw())
        self.assertIsNone(report["power"]["budget_wh"])
        self.assertIsNone(report["power"]["runtime_hours"])
        self.assertIn("does not measure", report["power"]["note"])

    def test_power_runtime_is_simple_arithmetic_with_visible_assumptions(self):
        report = fit_check.build_report(raw(), power={"budget_wh": 1000, "load_w": 50})
        self.assertEqual(report["power"]["runtime_hours"], 20.0)
        text = " ".join(report["power"]["assumptions"]).lower()
        self.assertIn("entered by you", text)
        self.assertIn("not measured", text)
        self.assertIn("ignores", text)

    def test_report_is_json_serialisable_and_mentions_limits(self):
        import json

        report = fit_check.build_report(raw())
        blob = json.dumps(report)
        self.assertIn("honest_limits", blob)
        lines = "\n".join(fit_check.format_fit_report(report))
        self.assertIn("Glimmer 1.5: High-tier candidate only", lines)
        self.assertIn("Hardware fit check", lines)


class DetectTests(unittest.TestCase):
    def test_detect_fit_reports_this_machine(self):
        report = fit_check.detect_fit(".")
        self.assertIn("tier", report)
        self.assertIn("label", report["tier"])
        self.assertGreaterEqual(report["hardware"]["cpu_count"], 1)


if __name__ == "__main__":
    unittest.main()
