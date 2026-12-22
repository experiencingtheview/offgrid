"""Contract tests for the portable-download CPU benchmark."""

from __future__ import annotations

import json
import shutil
import statistics
import subprocess
import unittest
from pathlib import Path

from tests import public_site_archive  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_site_download.mjs"
ARCHIVE = public_site_archive(ROOT)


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
        self.assertEqual(result["archive_bytes"], ARCHIVE.stat().st_size)
        self.assertEqual(Path(result["archive_source"]).name, ARCHIVE.name)
        self.assertRegex(result["archive_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(result["gate_statistic"], "median")
        self.assertEqual(result["samples"], 3)
        samples = result["samples_cpu_ms"]
        self.assertAlmostEqual(
            result["measured_cpu_ms"], statistics.median(samples)
        )
        self.assertGreaterEqual(result["measured_cpu_ms"], result["fastest_cpu_ms"])
        self.assertLessEqual(result["measured_cpu_ms"], result["slowest_cpu_ms"])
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
            "0.001",
            "--json",
        )
        self.assertNotEqual(completed.returncode, 0)
        result = json.loads(completed.stdout)
        self.assertFalse(result["ok"])
        self.assertGreaterEqual(result["measured_cpu_ms"], result["max_cpu_ms"])
        self.assertIn("safety margin lost", result["message"])

    def test_default_run_uses_fifteen_requests(self) -> None:
        completed = self.run_benchmark("--json")
        result = json.loads(completed.stdout)
        self.assertEqual(result["samples"], 15)
        self.assertEqual(result["warmup_samples"], 3)
        self.assertEqual(result["gate_statistic"], "median")
        self.assertNotIn("batch_size", result)
        self.assertEqual(completed.returncode == 0, result["ok"])

    def test_ci_runs_the_gate_and_saves_json_evidence(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        start = workflow.index("  portable_download_benchmark:")
        end = workflow.index("\n  secret-scan:", start)
        job = workflow[start:end]
        self.assertIn("name: Portable download CPU benchmark", job)
        self.assertIn("node scripts/benchmark_release_download.mjs", job)
        self.assertIn("offgrid-portable-download-benchmark.json", job)
        self.assertIn("actions/upload-artifact@", job)
        self.assertIn("offgrid-portable-download-benchmark", job)
        self.assertIn("if: always()", job)
        self.assertIn("if-no-files-found: error", job)

    def test_hosted_benchmark_is_advisory_and_target_stays_blocking(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(
            encoding="utf-8"
        )
        start = workflow.index("  portable_download_benchmark:")
        end = workflow.index("\n  secret-scan:", start)
        job = workflow[start:end]
        self.assertIn(
            "runs-on: ${{ vars.OFFGRID_BENCHMARK_RUNNER || 'ubuntu-latest' }}",
            job,
        )
        advisory = (
            "continue-on-error: ${{ vars.OFFGRID_BENCHMARK_RUNNER == '' }}"
        )
        self.assertEqual(job.count(advisory), 2)
        self.assertIn("hard 10 ms CPU limit", job)
        step_start = job.index("- name: Run the benchmark and write its JSON")
        step_end = job.index("- name: Upload benchmark JSON evidence", step_start)
        step = job[step_start:step_end]
        self.assertIn("timeout-minutes: 12", step)
        target_start = step.index('if [ -n "$BENCHMARK_RUNNER" ]; then')
        else_at = step.index("else", target_start)
        fi_at = step.index("fi", else_at)
        target_block = step[target_start:else_at]
        hosted_block = step[else_at:fi_at]
        self.assertIn("benchmark_release_download.mjs", target_block)
        self.assertNotIn("--safety-margin-ms", target_block)
        self.assertNotIn("--cpu-budget-ms", target_block)
        self.assertIn("--safety-margin-ms 0", hosted_block)
        self.assertNotIn("--cpu-budget-ms", hosted_block)

    def test_release_checklist_uses_the_digest_named_archive(self) -> None:
        checklist = (ROOT / "docs" / "RELEASE_CHECKLIST.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("benchmark_release_download.mjs", checklist)
        self.assertIn("--archive", checklist)
        self.assertIn("archive_bytes", checklist)
        self.assertIn("measured_cpu_ms", checklist)

    def test_release_helper_uses_the_named_archive_and_keeps_status(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "benchmark.json"
            completed = subprocess.run(
                [
                    shutil.which("node") or "node",
                    str(ROOT / "scripts" / "benchmark_release_download.mjs"),
                    "--samples",
                    "3",
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                cwd=ROOT,
            )
            self.assertTrue(output.is_file())
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(result["archive_bytes"], ARCHIVE.stat().st_size)
            self.assertEqual(Path(result["archive_source"]).name, ARCHIVE.name)
            self.assertIn("archive_bytes:", completed.stdout)
            self.assertIn("measured_cpu_ms:", completed.stdout)
            self.assertEqual(completed.returncode == 0, result["ok"])

    def test_default_envelope_is_the_documented_ten_and_two_ms(self) -> None:
        completed = self.run_benchmark("--samples", "1", "--json")
        result = json.loads(completed.stdout)
        self.assertEqual(result["cpu_budget_ms"], 10)
        self.assertEqual(result["safety_margin_ms"], 2)
        self.assertEqual(result["max_cpu_ms"], 8)
        self.assertEqual(result["samples"], 1)
        self.assertEqual(completed.returncode == 0, result["ok"])

    def test_median_gate_ignores_one_spike_but_fails_sustained_overage(self) -> None:
        completed = subprocess.run(
            [
                shutil.which("node") or "node",
                str(ROOT / "tests" / "site_benchmark_stats.mjs"),
            ],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
