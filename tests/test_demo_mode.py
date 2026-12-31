"""Demo mode is isolated, labelled DEMO/SIMULATED, and never touches real data."""

import os
import tempfile
import unittest
from pathlib import Path

from offgrid import demo_mode


class DemoModeTests(unittest.TestCase):
    def test_demo_data_folder_is_isolated_from_real_rv_hub_data(self):
        with tempfile.TemporaryDirectory() as temp:
            data = demo_mode.demo_data_dir(temp)
            real = demo_mode.repo_root() / "rv-hub" / "data"
            self.assertNotEqual(data.resolve(), real.resolve())
            self.assertIn(".offgrid", str(data))
            info = demo_mode.demo_instructions(temp)
            self.assertTrue(info["isolated"])
            self.assertTrue(info["demo"])
            self.assertTrue(info["simulated"])
            self.assertEqual(info["label"], "DEMO")

    def test_environment_forces_demo_and_removes_real_adapters(self):
        with tempfile.TemporaryDirectory() as temp:
            env = demo_mode.demo_environment(
                temp,
                port=9001,
                base_env={
                    "RV_HUB_ADAPTER_URL": "http://127.0.0.1:9999",
                    "RV_HUB_ADAPTER_MODULE": "real.mjs",
                    "RV_HUB_ADAPTER_TOKEN": "secret",
                    "KEEP": "yes",
                },
            )
            self.assertEqual(env["RV_HUB_DEMO"], "1")
            self.assertEqual(env["RV_HUB_DATA"], str(demo_mode.demo_data_dir(temp)))
            self.assertEqual(env["RV_HUB_HOST"], "127.0.0.1")
            self.assertEqual(env["RV_HUB_PORT"], "9001")
            self.assertEqual(env["KEEP"], "yes")
            for key in ("RV_HUB_ADAPTER_URL", "RV_HUB_ADAPTER_MODULE", "RV_HUB_ADAPTER_TOKEN"):
                self.assertNotIn(key, env)

    def test_tour_is_plain_labelled_demo_and_has_safety_line(self):
        with tempfile.TemporaryDirectory() as temp:
            text = "\n".join(demo_mode.format_tour(temp))
            self.assertIn("DEMO MODE", text)
            self.assertIn("SIMULATED", text)
            self.assertIn("Fake RV", text)
            self.assertIn("Ctrl+C", text)
            self.assertIn("not touched", text)
            self.assertIn("Do not use it for real safety decisions", text)
            self.assertIn("emergency services", text)

    def test_missing_server_script_fails_plainly(self):
        lines = []
        code = demo_mode.run_demo_mode(
            ".",
            port=8799,
            open_browser=False,
            node_binary="/nonexistent/node",
            out=lines.append,
        )
        self.assertEqual(code, 1)
        joined = "\n".join(lines).lower()
        self.assertTrue("node" in joined or "not found" in joined or "not found next" in joined)


if __name__ == "__main__":
    unittest.main()
