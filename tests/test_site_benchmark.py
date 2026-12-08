"""Contract tests for the portable-download CPU benchmark."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_site_download.mjs"


@unittest.skipUnless(shutil.which("node"), "needs node for the benchmark")
class SiteDownloadBenchmarkTests(unittest.TestCase):
    def run_benchmark(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [shutil.which("node") or "node", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )

    def test_benchmark_records_archive_cpu_and_budget(self) -> None:
        completed = self.run_benchmark(
            "--samples",
            "3",
            "--cpu-budget-ms",
            "1000",
            "--json",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["archive_bytes"], 5_410_130)
        self.assertIn("synthetic", result["archive_source"])
        self.assertRegex(result["archive_sha256"], r"^[0-9a-f]{64}$")
        self.assertGreaterEqual(result["measured_cpu_ms"], 0)
        self.assertEqual(result["cpu_budget_ms"], 1000)
        self.assertEqual(result["safety_margin_ms"], 2)
        self.assertEqual(result["max_cpu_ms"], 998)
        self.assertIn("samples_cpu_ms", result)

    def test_benchmark_exits_nonzero_when_safety_margin_is_lost(self) -> None:
        completed = self.run_benchmark(
            "--samples",
            "3",
            "--cpu-budget-ms",
            "0.001",
            "--safety-margin-ms",
            "0",
            "--json",
        )
        self.assertNotEqual(completed.returncode, 0)
        result = json.loads(completed.stdout)
        self.assertFalse(result["ok"])
        self.assertGreaterEqual(result["measured_cpu_ms"], result["max_cpu_ms"])
        self.assertIn("safety margin lost", result["message"])

    def test_default_envelope_is_the_documented_ten_and_two_ms(self) -> None:
        completed = self.run_benchmark(
            "--samples",
            "1",
            "--batch",
            "1",
            "--json",
        )
        result = json.loads(completed.stdout)
        self.assertEqual(result["cpu_budget_ms"], 10)
        self.assertEqual(result["safety_margin_ms"], 2)
        self.assertEqual(result["max_cpu_ms"], 8)
        self.assertEqual(completed.returncode == 0, result["ok"])


if __name__ == "__main__":
    unittest.main()
