"""Tests for the Termux phone benchmark."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "termux_bench.py"


def load_bench():
    spec = importlib.util.spec_from_file_location("termux_bench", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load_bench()


class ParsingTests(unittest.TestCase):
    def test_meminfo_keeps_numeric_kib_values(self):
        values = bench.parse_meminfo(
            "MemTotal:       5964396 kB\n"
            "MemFree:         123456 kB\n"
            "MemAvailable:    2345678 kB\n"
            "NotANumber:          x kB\n"
        )

        self.assertEqual(values["MemTotal"], 5964396)
        self.assertEqual(values["MemAvailable"], 2345678)

    def test_memory_report_uses_available_then_free(self):
        report = bench.memory_report(
            {"MemTotal": 4096, "MemAvailable": 2048, "MemFree": 1024}
        )
        fallback = bench.memory_report({"MemTotal": 4096, "MemFree": 1024})

        self.assertEqual(report["available_mib"], 2.0)
        self.assertEqual(fallback["available_mib"], 1.0)
        self.assertIsNone(bench.memory_report({}))

    def test_vm_rss_is_read_in_kib(self):
        self.assertEqual(bench.parse_vm_rss("Name:\tpython\nVmRSS:\t  4512 kB\n"), 4512)
        self.assertIsNone(bench.parse_vm_rss("VmRSS: many kB\n"))
        self.assertIsNone(bench.parse_vm_rss("Name:\tpython\n"))

    def test_pid_file_uses_the_first_number(self):
        self.assertEqual(bench.parse_pid_file("1234 87 boot-id\n"), 1234)
        self.assertIsNone(bench.parse_pid_file("not-a-pid 87 boot\n"))
        self.assertIsNone(bench.parse_pid_file("0 87 boot\n"))

    def test_pid_arguments_accept_name_and_plain_forms(self):
        self.assertEqual(
            bench.parse_pid_arguments(["work=123", "456"]),
            {"work": 123, "pid2": 456},
        )
        with self.assertRaises(ValueError):
            bench.parse_pid_arguments(["bad"])


class ThermalTests(unittest.TestCase):
    def test_cpu_thermal_zone_is_read_in_celsius(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "thermal_zone0"
            cpu.mkdir()
            (cpu / "type").write_text("cpu-thermal\n", encoding="utf-8")
            (cpu / "temp").write_text("45000\n", encoding="utf-8")
            gpu = root / "thermal_zone1"
            gpu.mkdir()
            (gpu / "type").write_text("gpu-thermal\n", encoding="utf-8")
            (gpu / "temp").write_text("60000\n", encoding="utf-8")

            self.assertEqual(bench.cpu_temperature(root), 45.0)

    def test_tenths_are_normalized_and_missing_zones_are_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zone = root / "thermal_zone0"
            zone.mkdir()
            (zone / "type").write_text("soc_thermal\n", encoding="utf-8")
            (zone / "temp").write_text("450\n", encoding="utf-8")

            self.assertEqual(bench.cpu_temperature(root), 45.0)
            self.assertIsNone(bench.cpu_temperature(root / "missing"))


class BatteryTests(unittest.TestCase):
    def test_json_battery_is_normalized(self):
        report = bench.battery_from_json(
            json.dumps(
                {
                    "percentage": 85,
                    "status": "CHARGING",
                    "plugged": "PLUGGED_USB",
                    "temperature": 31.4,
                    "health": "GOOD",
                }
            )
        )

        self.assertEqual(report["percentage"], 85.0)
        self.assertEqual(report["temperature_c"], 31.4)
        self.assertEqual(report["health"], "GOOD")

    def test_raw_sysfs_temperature_is_converted(self):
        report = bench.battery_from_json(
            json.dumps({"percentage": "50", "temperature": "305"})
        )

        self.assertEqual(report["percentage"], 50.0)
        self.assertEqual(report["temperature_c"], 30.5)

    def test_sysfs_battery_directory_is_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "capacity").write_text("85\n", encoding="utf-8")
            (battery / "status").write_text("Charging\n", encoding="utf-8")
            (battery / "temp").write_text("310\n", encoding="utf-8")
            (battery / "health").write_text("Good\n", encoding="utf-8")

            report = bench.battery_from_sysfs(root)

        self.assertEqual(report["percentage"], 85.0)
        self.assertEqual(report["temperature_c"], 31.0)
        self.assertEqual(report["status"], "Charging")
        self.assertEqual(report["health"], "Good")

    def test_sysfs_missing_battery_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AC").mkdir()
            (root / "AC" / "type").write_text("Mains\n", encoding="utf-8")
            self.assertIsNone(bench.battery_from_sysfs(root))


class StatePidTests(unittest.TestCase):
    def test_state_pid_files_are_read_and_invalid_ones_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "supervisor.pid").write_text("111 1 boot\n", encoding="utf-8")
            (root / "studio.pid").write_text("222 2 boot\n", encoding="utf-8")
            (root / "llama.pid").write_text("broken\n", encoding="utf-8")

            pids = bench.read_state_pids(root)

        self.assertEqual(pids, {"supervisor": 111, "studio": 222})


class ChatTests(unittest.TestCase):
    def setUp(self):
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                seen["path"] = self.path
                seen["authorization"] = self.headers.get("Authorization")
                seen["body"] = json.loads(self.rfile.read(length).decode("utf-8"))
                payload = json.dumps(
                    {"choices": [{"message": {"content": "ready"}}]}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.seen = seen
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_chat_posts_the_key_and_returns_latency(self):
        result = bench.probe_chat(self.url, "secret", timeout=5)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["reply"], "ready")
        self.assertGreaterEqual(result["latency_ms"], 0)
        self.assertEqual(self.seen["path"], "/v1/chat/completions")
        self.assertEqual(self.seen["authorization"], "Bearer secret")
        self.assertEqual(self.seen["body"]["model"], "offgrid")
        self.assertEqual(self.seen["body"]["max_tokens"], 8)
        self.assertEqual(self.seen["body"]["messages"][0]["role"], "user")
        self.assertFalse(self.seen["body"]["stream"])

    def test_missing_key_does_not_make_a_request(self):
        result = bench.probe_chat(self.url, "", timeout=5)

        self.assertFalse(result["ok"])
        self.assertIn("key is missing", result["error"])
        self.assertNotIn("path", self.seen)


class CliTests(unittest.TestCase):
    def test_json_mode_keeps_going_when_the_hub_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--json",
                    "--no-chat",
                    "--state-dir",
                    tmp,
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("memory", payload)
        self.assertIn("battery", payload)
        self.assertIn("processes", payload)
        self.assertIn("errors", payload)


if __name__ == "__main__":
    unittest.main()
