"""Tests for the auto model picker (device -> best model that runs properly)."""

import unittest

from offgrid import model_picker as mp
from offgrid.hardware import Capability


def cap(
    *,
    ram=16.0,
    disk=100.0,
    vram=0.0,
    machine="x64",
    android=False,
    cpu_count=8,
    tier="modest",
):
    return Capability(
        os_name="linux",
        machine=machine,
        cpu_count=cpu_count,
        ram_gb=ram,
        disk_free_gb=disk,
        vram_gb=vram,
        android=android,
        tier=tier,
    )


class PickerTests(unittest.TestCase):
    def test_phone_5_62_gb_picks_the_tested_2b_hub_model(self):
        picked = mp.pick(
            5.62, disk_free_gb=20.0, android=True, machine="aarch64", cpu_count=8
        )
        self.assertEqual(picked["device_tier"], "phone")
        self.assertEqual(picked["model_key"], "2b")
        self.assertIn("Qwen3.5-2B", picked["model"])
        self.assertEqual(picked["file_gb"], 1.27)
        self.assertEqual(picked["working_ram_gb"], 2.4)
        self.assertAlmostEqual(picked["headroom_gb"], 3.22, places=2)
        self.assertTrue(picked["fits"])
        self.assertFalse(picked["bundled"])
        self.assertTrue(any("short voice-style answers" in line for line in picked["plain"]))

    def test_phone_never_counts_virtual_ram(self):
        # 5.62 GB real + 4 GB zram must NOT open 3B or 7B on a phone.
        picked = mp.pick(
            5.62, disk_free_gb=50.0, android=True, virtual_ram_gb=4.0
        )
        self.assertEqual(picked["model_key"], "2b")
        self.assertEqual(picked["virtual_ram_ignored_gb"], 4.0)
        self.assertTrue(any("Virtual RAM" in line for line in picked["plain"]))
        self.assertTrue(any("ignored" in warning for warning in picked["warnings"]))

    def test_phone_with_3_gb_real_ram_falls_back_to_the_tiny_starter(self):
        picked = mp.pick(3.0, disk_free_gb=20.0, android=True, virtual_ram_gb=4.0)
        self.assertEqual(picked["model_key"], "0.5b")

    def test_phone_with_1_gb_cannot_run_a_model_properly(self):
        picked = mp.pick(1.0, disk_free_gb=20.0, android=True)
        self.assertFalse(picked["fits"])
        self.assertIsNone(picked["model_key"])
        self.assertIn("thin client", picked["why"])

    def test_small_computer_8_gb_arm_picks_the_3b_workhorse(self):
        picked = mp.pick(8.0, disk_free_gb=32.0, machine="aarch64", cpu_count=4)
        self.assertEqual(picked["device_tier"], "small_computer")
        self.assertEqual(picked["model_key"], "3b")

    def test_16_gb_arm_laptop_is_a_workhorse_not_a_pi(self):
        picked = mp.pick(15.7, disk_free_gb=100.0, machine="arm64", cpu_count=8)
        self.assertEqual(picked["device_tier"], "workhorse")
        self.assertEqual(picked["model_key"], "12b")

    def test_small_computer_4_gb_falls_back_to_0_5b(self):
        picked = mp.pick(4.0, disk_free_gb=32.0, machine="aarch64", cpu_count=4)
        self.assertEqual(picked["model_key"], "0.5b")

    def test_16_gb_laptop_picks_12b_when_disk_allows(self):
        picked = mp.pick(16.0, disk_free_gb=100.0, machine="x64")
        self.assertEqual(picked["device_tier"], "workhorse")
        self.assertEqual(picked["model_key"], "12b")
        self.assertTrue(picked["bundled"])
        self.assertTrue(any("can:" in line.lower() for line in picked["plain"]))
        self.assertTrue(any("cannot:" in line.lower() for line in picked["plain"]))

    def test_small_disk_blocks_the_bigger_model_honestly(self):
        picked = mp.pick(16.0, disk_free_gb=6.0, machine="x64")
        self.assertEqual(picked["model_key"], "7b")
        keys = [row["model_key"] for row in picked["too_big"]]
        self.assertIn("12b", keys)
        row = next(r for r in picked["too_big"] if r["model_key"] == "12b")
        self.assertIn("free disk", row["reason"])

    def test_unknown_disk_is_warned_not_hidden(self):
        picked = mp.pick(16.0, disk_free_gb=0.0, machine="x64")
        self.assertEqual(picked["model_key"], "12b")
        self.assertIsNone(picked["disk_ok"])
        self.assertTrue(any("disk" in warning for warning in picked["warnings"]))
        self.assertTrue(any("check that at least" in line for line in picked["plain"]))

    def test_high_kit_picks_glimmer_candidate_at_32_gb_or_24_gb_vram(self):
        picked = mp.pick(32.0, disk_free_gb=100.0, machine="x64")
        self.assertEqual(picked["device_tier"], "high_kit")
        self.assertEqual(picked["model_key"], "glimmer")
        self.assertFalse(picked["bundled"])
        self.assertTrue(any("candidate" in line for line in picked["plain"]))
        gpu = mp.pick(16.0, disk_free_gb=100.0, vram_gb=24.0, machine="x64")
        self.assertEqual(gpu["device_tier"], "high_kit")
        self.assertEqual(gpu["model_key"], "glimmer")

    def test_high_kit_64_gb_prefers_80b_over_glimmer(self):
        picked = mp.pick(64.0, disk_free_gb=200.0, machine="x64")
        self.assertEqual(picked["device_tier"], "high_kit")
        self.assertEqual(picked["model_key"], "80b")

    def test_high_kit_24_gb_picks_14b(self):
        picked = mp.pick(24.0, disk_free_gb=100.0, machine="x64")
        self.assertEqual(picked["model_key"], "14b")

    def test_fits_properly_names_the_reason_for_a_phone(self):
        result = mp.fits_properly("7b", cap(ram=5.62, android=True, machine="aarch64"))
        self.assertFalse(result["fits"])
        self.assertTrue(any("phone-hub" in reason for reason in result["reasons"]))

    def test_fits_properly_accepts_a_fitting_desktop_model(self):
        result = mp.fits_properly("7b", cap(ram=16.0))
        self.assertTrue(result["fits"])
        self.assertEqual(result["reasons"], [])

    def test_pick_for_capability_matches_pick(self):
        capability = cap(ram=16.0, disk=100.0)
        self.assertEqual(
            mp.pick_for_capability(capability)["model_key"],
            mp.pick(16.0, disk_free_gb=100.0)["model_key"],
        )

    def test_phone_2b_download_spec_matches_the_tested_checksum(self):
        spec = mp.download_spec("2b")
        self.assertEqual(spec["file"], "Qwen3.5-2B-Q4_K_M.gguf")
        self.assertEqual(
            spec["sha256"],
            "0bfe35afc9f05b7fac3fa04925e051ac7939a42a8a17ea11afc99701bea825cc",
        )
        self.assertIn("huggingface.co/lmstudio-community/Qwen3.5-2B-GGUF", spec["url"])

    def test_every_rung_states_what_it_can_and_cannot_do(self):
        for model in mp.LADDER:
            with self.subTest(model=model["key"]):
                self.assertTrue(model["can"])
                self.assertTrue(model["cannot"])
                self.assertGreater(model["working_ram_gb"], 0)
                self.assertLessEqual(
                    model["min_real_ram_gb"], model["min_real_ram_gb"] + 1e9
                )
                self.assertGreaterEqual(
                    model["min_real_ram_gb"], model["working_ram_gb"]
                )

    def test_unknown_key_raises(self):
        with self.assertRaises(mp.PickerError):
            mp.download_spec("does-not-exist")


if __name__ == "__main__":
    unittest.main()
