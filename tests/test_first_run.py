"""The plain-language first run states one verdict and defines its words."""

import json
import unittest
from pathlib import Path

from offgrid import first_run
from offgrid.config import Config

SERVERS = [("http://127.0.0.1:8080/v1", ["qwen2.5-coder-0.5b"])]
NOTHING = []

RAW = {
    "os": "Linux",
    "machine": "x86_64",
    "cpu_count": 4,
    "cpu_model": "Test CPU",
    "ram_gb": 8.0,
    "disk_free_gb": 50.0,
    "disk_total_gb": 128.0,
    "accelerators": [],
    "vram_gb": 0.0,
    "android": False,
}


class PlainStatusTests(unittest.TestCase):
    def test_local_model_means_protected(self):
        status = first_run.plain_status(Config(), servers=SERVERS)
        self.assertEqual(status["verdict"], "protected")
        self.assertTrue(status["protected"])
        self.assertEqual(status["headline"], "You are protected.")
        self.assertIn("stay on this machine", status["caveat"])

    def test_no_local_model_means_not_yet_with_a_next_step(self):
        status = first_run.plain_status(Config(), servers=NOTHING)
        self.assertEqual(status["verdict"], "not_yet")
        self.assertFalse(status["protected"])
        self.assertEqual(status["headline"], "You are not protected yet.")
        self.assertIn("Next step", "Next step: " + status["next_step"])

    def test_remote_endpoint_is_not_protected(self):
        config = Config(endpoint="http://203.0.113.5:8080/v1", allow_remote=True)
        status = first_run.plain_status(config, servers=SERVERS)
        self.assertFalse(status["protected"])
        self.assertIn("remote", status["detail"].lower())

    def test_terminal_never_prompts_and_defines_jargon(self):
        config = Config()
        lines = []
        code = first_run.run_first_run(
            config,
            workspace=Path("."),
            out=lines.append,
            servers=NOTHING,
            raw_hardware=RAW,
        )
        text = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("You are not protected yet.", text)
        self.assertIn("Step 1 of 3", text)
        self.assertIn("Step 2 of 3", text)
        self.assertIn("Step 3 of 3", text)
        self.assertIn("RAM:", text)
        self.assertIn("GPU:", text)
        self.assertIn("Telemetry:", text)
        self.assertIn("Broke Boy", text)

    def test_protected_run_exits_zero_and_recommends_starter(self):
        lines = []
        code = first_run.run_first_run(
            Config(),
            workspace=Path("."),
            out=lines.append,
            servers=SERVERS,
            raw_hardware=RAW,
        )
        text = "\n".join(lines)
        self.assertEqual(code, 0)
        self.assertIn("You are protected.", text)
        self.assertIn("Qwen2.5-Coder 0.5B", text)

    def test_json_report_is_complete_and_plain(self):
        lines = []
        code = first_run.run_first_run(
            Config(),
            workspace=Path("."),
            out=lines.append,
            servers=SERVERS,
            raw_hardware=RAW,
            as_json=True,
        )
        payload = json.loads("\n".join(lines))
        self.assertEqual(code, 0)
        self.assertTrue(payload["ready"])
        self.assertEqual(payload["verdict"], "protected")
        self.assertEqual(len(payload["steps"]), 3)
        self.assertIn("RAM", payload["definitions"])
        self.assertIn("glimmer", payload["fit"])
        self.assertEqual(payload["fit"]["glimmer"]["status"], "high_tier_candidate_only")


if __name__ == "__main__":
    unittest.main()
