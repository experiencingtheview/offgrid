"""Tests for the real model proof and saved fit card."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from offgrid.model_proof import (
    FIT_CARD_FILENAME,
    fit_card_path,
    fit_card_summary,
    load_fit_card,
    run_model_proof,
)
from offgrid.resource_guard import GIB


class Ticker:
    def __init__(self, start=100.0, step=0.75):
        self.value = start
        self.step = step
        self.calls = 0

    def __call__(self):
        self.calls += 1
        value = self.value
        self.value += self.step
        return value


class FakeRuntime:
    def __init__(self, root, *, needs_provision=False, state="stopped", on_demand=True):
        self.root = Path(root)
        self.state_dir = self.root / ".offgrid" / "command-center"
        self._selected_key = "0.5b"
        self.state = state
        self.needs_provision = needs_provision
        self.on_demand = on_demand
        self.limits = {
            "ram_limit_gb": 2.0,
            "disk_limit_gb": 8.0,
            "cpu_threads": 2,
            "vram_limit_gb": 0.0,
            "model_gb_max": 3.0,
            "allow_gpu": False,
            "on_demand_model": on_demand,
        }
        self.models = [
            {
                "key": "0.5b",
                "label": "Qwen2.5-Coder 0.5B",
                "file": "qwen-0.5b.gguf",
                "gb": 0.4,
                "ram_gb": 1.0,
                "fits_limits": True,
                "limit_reasons": [],
            },
            {
                "key": "3b",
                "label": "Qwen2.5-Coder 3B",
                "file": "qwen-3b.gguf",
                "gb": 2.0,
                "ram_gb": 3.0,
                "fits_limits": True,
                "limit_reasons": [],
            },
        ]
        self.calls = []
        self.provision_error = None
        self.start_error = None
        self.chat_error = None
        self.chat_reply = {"content": "ready"}
        self.provision_starts = False
        self.guard_metrics = {}
        self._child = None

    def status(self):
        spec = next((item for item in self.models if item["key"] == self._selected_key), {})
        model = spec.get("file") or "qwen-0.5b.gguf"
        state = self.state
        if self.needs_provision and state == "stopped":
            state = "not_provisioned"
        return {
            "state": state,
            "needs_provision": bool(self.needs_provision),
            "on_demand": bool(self.on_demand),
            "model_key": self._selected_key,
            "model": model,
            "model_label": spec.get("label") or model,
            "models": copy.deepcopy(self.models),
            "limits": copy.deepcopy(self.limits),
            "effective_limits": copy.deepcopy(self.limits),
            "endpoint": "http://127.0.0.1:18000/v1" if state == "running" else "",
            "guard": {
                "enabled": True,
                "state": "watching" if state == "running" else "idle",
                "metrics": copy.deepcopy(self.guard_metrics),
                "breach": None,
            },
        }

    def select_model(self, key):
        self.calls.append(("select", key))
        if key not in {item["key"] for item in self.models}:
            raise ValueError(f"unknown local model '{key}'")
        self._selected_key = key
        return self.status()

    def provision(self, model_key="0.5b", allow_download=False):
        self.calls.append(("provision", model_key, bool(allow_download)))
        if self.provision_error is not None:
            raise self.provision_error
        if not allow_download:
            raise AssertionError("provision must have explicit permission")
        self._selected_key = model_key
        self.needs_provision = False
        if self.provision_starts:
            self.state = "running"
            self._child = SimpleNamespace(pid=2468)
        return self.status()

    def start(self, wait_seconds=30.0):
        self.calls.append(("start", float(wait_seconds)))
        if self.start_error is not None:
            raise self.start_error
        self.state = "running"
        self._child = SimpleNamespace(pid=2468)
        return self.status()

    def chat(self, messages, **kwargs):
        self.calls.append(("chat", list(messages), kwargs))
        if self.chat_error is not None:
            raise self.chat_error
        return self.chat_reply

    def stop(self):
        self.calls.append(("stop",))
        self.state = "stopped"
        self._child = None
        return self.status()


class ModelProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir()
        self.runtime = FakeRuntime(self.root)
        self.samples = [
            int(0.4 * GIB),
            int(0.9 * GIB),
            int(0.9 * GIB),
        ]

    def rss(self, pid):
        if not self.samples:
            return int(0.9 * GIB)
        return self.samples.pop(0)

    def run_proof(self, **overrides):
        settings = {
            "model_key": None,
            "allow_download": False,
            "prompt": "Reply with ready.",
            "start_timeout": 12.0,
            "now": lambda: 1700000000.0,
            "monotonic": Ticker(),
            "rss_sampler": self.rss,
            "free_disk_sampler": lambda: 40.0,
            "disk_used_sampler": lambda: 0.6,
        }
        settings.update(overrides)
        return run_model_proof(self.runtime, **settings)

    def card(self):
        return load_fit_card(self.runtime.root)

    def test_success_measures_and_saves_private_fit_card(self):
        result = self.run_proof()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["reason"], "passed")
        self.assertEqual(result["model_key"], "0.5b")
        self.assertEqual(result["model_label"], "Qwen2.5-Coder 0.5B")
        self.assertEqual(result["fit"]["verdict"], "good")
        self.assertEqual(result["fit"]["label"], "Fits this laptop")
        self.assertEqual(result["memory"]["observed_rss_gb"], 0.9)
        self.assertEqual(result["fit"]["observed_rss_gb"], 0.9)
        self.assertGreaterEqual(result["fit"]["recommended_ram_gb"], 1.0)
        self.assertEqual(result["disk"]["free_disk_gb"], 40.0)
        self.assertEqual(result["disk"]["used_disk_gb"], 0.6)
        self.assertTrue(result["stopped_after_proof"])
        self.assertEqual(result["runtime_state_after"], "stopped")
        self.assertEqual(result["reply_preview"], "ready")
        self.assertGreater(result["elapsed_seconds"]["chat"], 0)
        self.assertGreater(result["elapsed_seconds"]["start"], 0)
        self.assertGreater(result["elapsed_seconds"]["total"], 0)
        self.assertTrue(result["saved"])
        names = [call[0] for call in self.runtime.calls]
        self.assertNotIn("provision", names)
        self.assertEqual(names.count("start"), 1)
        self.assertEqual(names.count("chat"), 1)
        self.assertEqual(names.count("stop"), 1)

        saved_path = self.runtime.state_dir / FIT_CARD_FILENAME
        self.assertTrue(saved_path.is_file())
        if os.name == "posix":
            self.assertEqual(saved_path.stat().st_mode & 0o777, 0o600)
        loaded = self.card()
        self.assertEqual(loaded["ok"], True)
        self.assertEqual(loaded["fit"]["verdict"], "good")
        summary = fit_card_summary(loaded)
        self.assertEqual(summary["label"], "Fits this laptop")
        self.assertEqual(summary["answered_seconds"], result["elapsed_seconds"]["chat"])
        self.assertTrue(summary["saved"])

    def test_missing_model_without_permission_downloads_and_starts_nothing(self):
        runtime = FakeRuntime(self.root, needs_provision=True, state="not_provisioned")
        self.runtime = runtime
        result = self.run_proof()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "permission_required")
        self.assertEqual(result["fit"]["verdict"], "unverified")
        self.assertEqual(result["fit"]["label"], "Not checked yet")
        self.assertEqual(result["next_steps"][0], "Nothing was downloaded or started.")
        self.assertIsNone(result["memory"]["observed_rss_gb"])
        self.assertFalse((runtime.state_dir / "models.json").exists())
        names = [call[0] for call in runtime.calls]
        self.assertNotIn("provision", names)
        self.assertNotIn("start", names)
        self.assertNotIn("chat", names)
        self.assertNotIn("stop", names)
        self.assertTrue(result["saved"])
        self.assertTrue((runtime.state_dir / FIT_CARD_FILENAME).is_file())
        saved = load_fit_card(runtime.root)
        self.assertFalse(saved["ok"])
        self.assertEqual(saved["reason"], "permission_required")

    def test_permission_allows_one_pinned_provision_then_proof(self):
        runtime = FakeRuntime(self.root, needs_provision=True, state="not_provisioned")
        self.runtime = runtime
        result = self.run_proof(allow_download=True)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["reason"], "passed")
        self.assertIn(("provision", "0.5b", True), runtime.calls)
        self.assertEqual(result["fit"]["verdict"], "good")

    def test_provision_failure_is_reported_and_redacted(self):
        runtime = FakeRuntime(self.root, needs_provision=True, state="not_provisioned")
        runtime.provision_error = RuntimeError(
            "network failed token=SUPERSECRET password: hunter2"
        )
        self.runtime = runtime
        result = self.run_proof(allow_download=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "provisioning_failed")
        self.assertNotIn("SUPERSECRET", json.dumps(result))
        self.assertNotIn("hunter2", json.dumps(result))
        raw = (runtime.state_dir / FIT_CARD_FILENAME).read_text(encoding="utf-8")
        self.assertNotIn("SUPERSECRET", raw)
        self.assertNotIn("hunter2", raw)
        names = [call[0] for call in runtime.calls]
        self.assertEqual(names.count("provision"), 1)
        self.assertNotIn("start", names)
        self.assertNotIn("chat", names)
        self.assertEqual(result["fit"]["verdict"], "not_proven")
        self.assertTrue(result["next_steps"])

    def test_start_failure_is_honest_and_saved(self):
        self.runtime.start_error = RuntimeError("the model exited before it was ready")
        result = self.run_proof()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "start_failed")
        self.assertEqual(result["fit"]["verdict"], "not_proven")
        self.assertIn("log", " ".join(result["fit"]["advice"]).lower())
        names = [call[0] for call in self.runtime.calls]
        self.assertNotIn("chat", names)
        self.assertEqual(names.count("stop"), 0)
        self.assertFalse(result["stopped_after_proof"])
        self.assertTrue((self.runtime.state_dir / FIT_CARD_FILENAME).is_file())

    def test_empty_reply_is_failure_and_model_is_stopped(self):
        self.runtime.chat_reply = {"content": "   "}
        result = self.run_proof()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "empty_reply")
        self.assertEqual(result["fit"]["verdict"], "not_proven")
        self.assertTrue(result["stopped_after_proof"])
        self.assertEqual(result["runtime_state_after"], "stopped")
        names = [call[0] for call in self.runtime.calls]
        self.assertEqual(names.count("stop"), 1)

    def test_chat_exception_records_failure_and_stops_started_model(self):
        self.runtime.chat_error = RuntimeError("socket closed")
        result = self.run_proof()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "chat_failed")
        self.assertIn("socket closed", result["error"])
        self.assertTrue(result["stopped_after_proof"])
        self.assertTrue((self.runtime.state_dir / FIT_CARD_FILENAME).is_file())

    def test_tight_memory_gives_advice_but_still_ok(self):
        self.samples = [int(0.5 * GIB), int(1.7 * GIB), int(1.7 * GIB)]
        result = self.run_proof()
        self.assertTrue(result["ok"])
        self.assertEqual(result["fit"]["verdict"], "tight")
        self.assertEqual(result["fit"]["label"], "Fits, with little room")
        self.assertIn("Close other apps", " ".join(result["fit"]["advice"]))
        self.assertIn("Close other apps", " ".join(result["next_steps"]))

    def test_over_limit_memory_is_marked_does_not_fit(self):
        self.samples = [int(1.0 * GIB), int(2.5 * GIB), int(2.5 * GIB)]
        result = self.run_proof()
        self.assertTrue(result["ok"])
        self.assertEqual(result["fit"]["verdict"], "does_not_fit")
        self.assertFalse(result["fit"]["fits_limits"])
        self.assertIn("smaller model", " ".join(result["fit"]["advice"]).lower())

    def test_on_demand_off_keeps_model_running_after_proof(self):
        runtime = FakeRuntime(self.root, on_demand=False)
        runtime.provision_starts = True
        runtime.state = "running"
        self.runtime = runtime
        result = self.run_proof()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["stopped_after_proof"])
        names = [call[0] for call in runtime.calls]
        self.assertNotIn("start", names)
        self.assertNotIn("stop", names)
        self.assertEqual(result["runtime_state_after"], "running")

    def test_provision_that_auto_starts_is_not_stopped_when_on_demand_off(self):
        runtime = FakeRuntime(self.root, needs_provision=True, on_demand=False)
        runtime.provision_starts = True
        self.runtime = runtime
        # Cannot call FakeRuntime.select_model? it is fine; needs_provision
        # triggers provision which starts it and returns running.
        result = self.run_proof(allow_download=True)
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["stopped_after_proof"])
        names = [call[0] for call in runtime.calls]
        self.assertEqual(names.count("provision"), 1)
        self.assertNotIn("stop", names)

    def test_switching_model_while_running_is_refused(self):
        runtime = FakeRuntime(self.root, state="running")
        self.runtime = runtime
        result = self.run_proof(model_key="3b")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "model_busy")
        names = [call[0] for call in runtime.calls]
        self.assertNotIn("select", names)
        self.assertNotIn("start", names)
        self.assertNotIn("chat", names)
        self.assertNotIn("stop", names)
        self.assertTrue((runtime.state_dir / FIT_CARD_FILENAME).is_file())

    def test_unknown_model_is_refused_without_start(self):
        result = self.run_proof(model_key="9b")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "invalid_model")
        self.assertIn(("select", "9b"), self.runtime.calls)
        self.assertNotIn("start", [call[0] for call in self.runtime.calls])

    def test_model_selection_updates_card_and_card_helpers(self):
        result = self.run_proof(model_key="3b")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["model_key"], "3b")
        self.assertEqual(result["model_label"], "Qwen2.5-Coder 3B")
        self.assertIn(("select", "3b"), self.runtime.calls)

        missing_root = Path(self.tmp.name) / "empty"
        self.assertIsNone(load_fit_card(missing_root))
        self.assertEqual(
            fit_card_path(missing_root),
            missing_root / ".offgrid" / "command-center" / FIT_CARD_FILENAME,
        )
        self.assertIsNone(fit_card_summary(None))
        broken = self.runtime.state_dir / FIT_CARD_FILENAME
        broken.write_text("{not json", encoding="utf-8")
        self.assertIsNone(load_fit_card(self.runtime.root))

    def test_empty_prompt_is_rejected(self):
        with self.assertRaises(ValueError):
            run_model_proof(self.runtime, prompt="  ")
        with self.assertRaises(ValueError):
            run_model_proof(self.runtime, prompt="x" * 600)

    def test_card_save_failure_is_reported(self):
        # A directory cannot be replaced by the card file.
        result = run_model_proof(
            self.runtime,
            prompt="Reply with ready.",
            card_path=Path(self.tmp.name),
            rss_sampler=self.rss,
            free_disk_sampler=lambda: 40.0,
            disk_used_sampler=lambda: 0.6,
            monotonic=Ticker(),
        )
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["saved"])
        self.assertIn("save_error", result)


if __name__ == "__main__":
    unittest.main()
