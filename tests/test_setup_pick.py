"""Setup auto-pick: browser setup preselects and auto-starts the right model."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import cli
from offgrid.config import Config
from offgrid.easy import EasyController
from offgrid.hardware import Capability


def cap(*, ram, disk=64.0, machine="x64", android=False, vram=0.0):
    return Capability(
        os_name="linux",
        machine=machine,
        cpu_count=8,
        ram_gb=ram,
        disk_free_gb=disk,
        vram_gb=vram,
        android=android,
        tier="minimal" if android else "capable",
    )


class SetupAutoPickTests(unittest.TestCase):
    def _controller(self, root, capability, *, auto_pick):
        with patch("offgrid.hardware.probe", return_value=capability):
            controller = EasyController(
                Config(), root / "work", auto_pick=auto_pick
            )
        return controller

    def test_phone_auto_picks_the_2b_hub_model_and_plain_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(
                root, cap(ram=5.62, android=True, machine="aarch64"), auto_pick=True
            )
            status = controller.status()
        self.assertEqual(status["model_key"], "2b")
        self.assertIsNotNone(status["local_pick"])
        plain = " ".join(status["local_pick"]["plain"])
        self.assertIn("Qwen3.5-2B", plain)
        self.assertIn("Device tier: phone-hub", plain)
        self.assertEqual(status["local_pick"]["selected_model_key"], "2b")

    def test_desktop_auto_picks_3b_and_names_the_larger_bundle_rung(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(
                root, cap(ram=15.7, machine="x64"), auto_pick=True
            )
            status = controller.status()
        self.assertEqual(status["model_key"], "3b")
        pick = status["local_pick"]
        self.assertEqual(pick["recommended_model_key"], "12b")
        text = " ".join(pick["plain"])
        self.assertIn("Setup will install Qwen2.5-Coder 3B", text)
        self.assertIn("offgrid models pick", text)

    def test_small_computer_auto_picks_3b_when_6_gb_fits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = self._controller(
                root, cap(ram=8.0, machine="aarch64"), auto_pick=True
            )
            status = controller.status()
        self.assertEqual(status["model_key"], "3b")

    def test_without_auto_pick_the_starter_stays_and_no_probe_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("offgrid.hardware.probe") as probe:
                controller = EasyController(Config(), root / "work")
            probe.assert_not_called()
            status = controller.status()
        self.assertEqual(status["model_key"], "0.5b")
        self.assertIsNone(status["local_pick"])

    def test_setup_page_shows_pick_words_and_starts_the_download_once(self):
        script = (
            Path(__file__).resolve().parent.parent
            / "offgrid"
            / "web"
            / "setup.js"
        ).read_text(encoding="utf-8")
        self.assertIn("status.local_pick", script)
        self.assertIn("autostartTried", script)
        self.assertIn("installModel();", script)
        self.assertIn("local-pick", script)


class HardwarePickCliTests(unittest.TestCase):
    def test_hardware_json_includes_the_auto_pick(self):
        capability = cap(ram=15.7, machine="x64")
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with patch("offgrid.cli.probe", return_value=capability):
                with contextlib.redirect_stdout(out):
                    code = cli.main(
                        ["hardware", "--json", "--no-scale", "--workspace", tmp]
                    )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
        self.assertEqual(payload["pick"]["model_key"], "12b")
        self.assertEqual(payload["pick"]["device_tier"], "workhorse")
        # The older recommendation string stays for existing callers.
        self.assertIn("recommendation", payload)


if __name__ == "__main__":
    unittest.main()
