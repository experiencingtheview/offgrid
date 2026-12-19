"""Tests for the canonical Command Center model status shape."""

from __future__ import annotations

import unittest

from offgrid.model_status import (
    merge_model_status,
    model_status_from_runtime,
    normalize_model_status,
)


class NormalizeModelStatusTests(unittest.TestCase):
    def test_none_is_safe_unknown_status(self) -> None:
        result = normalize_model_status(None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["running"])
        self.assertFalse(result["runtime_found"])
        self.assertFalse(result["model_found"])
        self.assertTrue(result["on_demand"])
        self.assertTrue(result["needs_provision"])
        self.assertEqual(result["models"], [])
        self.assertEqual(result["catalog"], [])
        self.assertIsNone(result["guard"])
        self.assertIsNone(result["provision"])
        self.assertIsNone(result["peer"])

    def test_mapping_aliases_and_state_derivation(self) -> None:
        source = {
            "state": "Running",
            "runtime_found": True,
            "model_found": True,
            "model_key": "0.5b",
            "model_label": "Small model",
            "models": [{"key": "0.5b", "label": "Small model"}],
            "guard": {"state": "ok"},
            "provision": {"state": "idle"},
            "peer": {"allow_peer": False},
            "gpu_enabled": "yes",
            "gpu_supported": 0,
            "token": "secret-value",
            "api_key": "another-secret",
        }
        result = normalize_model_status(source)
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "running")
        self.assertTrue(result["running"])
        self.assertTrue(result["runtime_found"])
        self.assertTrue(result["model_found"])
        self.assertEqual(result["model_key"], "0.5b")
        self.assertEqual(result["models"], source["models"])
        self.assertEqual(result["catalog"], source["models"])
        self.assertIsNot(result["models"], result["catalog"])
        self.assertEqual(result["guard"], {"state": "ok"})
        self.assertEqual(result["provision"], {"state": "idle"})
        self.assertEqual(result["peer"], {"allow_peer": False})
        self.assertTrue(result["gpu_enabled"])
        self.assertFalse(result["gpu_supported"])
        self.assertNotIn("token", result)
        self.assertNotIn("api_key", result)
        self.assertFalse(result["needs_provision"])

    def test_running_flag_derives_state_and_catalog_aliases_models(self) -> None:
        result = normalize_model_status(
            {
                "running": True,
                "runtime_found": True,
                "model_found": True,
                "catalog": [{"key": "3b"}],
            }
        )
        self.assertEqual(result["state"], "running")
        self.assertTrue(result["running"])
        self.assertEqual(result["models"], [{"key": "3b"}])
        self.assertEqual(result["catalog"], [{"key": "3b"}])
        self.assertFalse(result["needs_provision"])

    def test_stopped_state_is_derived_when_installed(self) -> None:
        result = normalize_model_status(
            {"runtime_found": True, "model_found": True, "running": False}
        )
        self.assertEqual(result["state"], "stopped")
        self.assertFalse(result["running"])
        self.assertFalse(result["needs_provision"])

    def test_odd_types_and_nested_secrets_are_cleaned(self) -> None:
        class Item:
            def as_dict(self):
                return {
                    "ok": "false",
                    "state": 123,
                    "models": "not-a-list",
                    "guard": {"ok": True, "secret": "hide-me"},
                    "message": "bad\x00message",
                    "extra": {"password": "hide", "note": "kept"},
                    "model_key": "keep-this-key",
                }

        result = normalize_model_status(Item())
        self.assertFalse(result["ok"])
        self.assertEqual(result["models"], [])
        self.assertEqual(result["catalog"], [])
        self.assertEqual(result["guard"], {"ok": True})
        self.assertNotIn("\x00", result["message"])
        self.assertEqual(result["extra"], {"note": "kept"})
        self.assertEqual(result["model_key"], "keep-this-key")

    def test_does_not_mutate_input(self) -> None:
        source = {"state": "stopped", "models": [{"key": "0.5b"}]}
        snapshot = {"state": "stopped", "models": [{"key": "0.5b"}]}
        result = normalize_model_status(source)
        result["models"].append({"key": "changed"})
        result["catalog"].append({"key": "changed"})
        self.assertEqual(source, snapshot)


class ModelStatusFromRuntimeTests(unittest.TestCase):
    def test_reads_status_without_starting_runtime(self) -> None:
        class Runtime:
            def __init__(self):
                self.calls = []

            def status(self):
                self.calls.append("status")
                return {"state": "stopped", "model_found": True, "runtime_found": True}

            def start(self):
                self.calls.append("start")
                raise AssertionError("start must not be called")

            def ensure_running(self):
                self.calls.append("ensure_running")
                raise AssertionError("ensure_running must not be called")

            def provision(self, *args, **kwargs):
                self.calls.append("provision")
                raise AssertionError("provision must not be called")

        runtime = Runtime()
        result = model_status_from_runtime(runtime)
        self.assertEqual(runtime.calls, ["status"])
        self.assertEqual(result["state"], "stopped")
        self.assertTrue(result["model_found"])
        self.assertTrue(result["ok"])

    def test_runtime_error_returns_unknown_without_raising(self) -> None:
        class BrokenRuntime:
            def status(self):
                raise RuntimeError("token=abc123 bad state")

            def start(self):
                raise AssertionError("start must not be called")

        result = model_status_from_runtime(BrokenRuntime())
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unknown")
        self.assertIn("Model status could not be read", result["message"])
        self.assertNotIn("abc123", result["message"])

    def test_runtime_mapping_is_accepted(self) -> None:
        result = model_status_from_runtime({"state": "running", "model_found": True})
        self.assertEqual(result["state"], "running")
        self.assertTrue(result["running"])

    def test_none_runtime_is_unknown(self) -> None:
        result = model_status_from_runtime(None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unknown")


class MergeModelStatusTests(unittest.TestCase):
    def test_primary_values_win_and_fallback_fills_gaps(self) -> None:
        primary = {
            "state": "stopped",
            "running": False,
            "model_found": False,
            "runtime_found": True,
            "message": "",
        }
        fallback = {
            "state": "running",
            "running": True,
            "model_found": True,
            "runtime_found": True,
            "models": [{"key": "0.5b"}],
            "guard": {"state": "ok"},
            "message": "ready",
        }
        merged = merge_model_status(primary, fallback)
        self.assertEqual(merged["state"], "stopped")
        self.assertFalse(merged["running"])
        self.assertTrue(merged["runtime_found"])
        self.assertTrue(merged["model_found"])
        self.assertEqual(merged["models"], [{"key": "0.5b"}])
        self.assertEqual(merged["catalog"], [{"key": "0.5b"}])
        self.assertEqual(merged["guard"], {"state": "ok"})
        self.assertEqual(merged["message"], "ready")

    def test_unknown_primary_takes_fallback_state_and_running(self) -> None:
        primary = {"state": "unknown", "runtime_found": False, "needs_provision": True}
        fallback = {
            "state": "running",
            "running": True,
            "runtime_found": True,
            "model_found": True,
            "needs_provision": False,
            "models": [{"key": "3b"}],
        }
        merged = merge_model_status(primary, fallback)
        self.assertEqual(merged["state"], "running")
        self.assertTrue(merged["running"])
        self.assertTrue(merged["runtime_found"])
        self.assertTrue(merged["model_found"])
        self.assertFalse(merged["needs_provision"])
        self.assertEqual(merged["models"], [{"key": "3b"}])

    def test_none_handling(self) -> None:
        only_fallback = merge_model_status(None, {"state": "stopped", "model_found": True})
        self.assertEqual(only_fallback["state"], "stopped")
        self.assertTrue(only_fallback["model_found"])
        both_none = merge_model_status(None, None)
        self.assertFalse(both_none["ok"])
        self.assertEqual(both_none["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
