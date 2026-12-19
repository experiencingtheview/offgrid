"""Tests for the read-only Command Center readiness self-check."""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, Dict, List

from offgrid.control_readiness import build_readiness_report


class FakeProfiles:
    def __init__(self, data: Any = None, *, error: Exception | None = None) -> None:
        self.data = data
        self.error = error
        self.load_calls = 0

    def load(self) -> Any:
        self.load_calls += 1
        if self.error is not None:
            raise self.error
        return self.data


class FakeRuntime:
    def __init__(self, data: Any = None, *, error: Exception | None = None) -> None:
        self.data = data
        self.error = error
        self.status_calls = 0
        self.mutating_calls: List[str] = []

    def status(self) -> Any:
        self.status_calls += 1
        if self.error is not None:
            raise self.error
        return self.data

    def ensure_running(self, *args: Any, **kwargs: Any) -> Any:
        self.mutating_calls.append("ensure_running")
        raise AssertionError("readiness must not start the model")

    def start(self, *args: Any, **kwargs: Any) -> Any:
        self.mutating_calls.append("start")
        raise AssertionError("readiness must not start the model")

    def stop(self, *args: Any, **kwargs: Any) -> Any:
        self.mutating_calls.append("stop")
        raise AssertionError("readiness must not stop the model")

    def provision(self, *args: Any, **kwargs: Any) -> Any:
        self.mutating_calls.append("provision")
        raise AssertionError("readiness must not download anything")


class FakeLibrary:
    def __init__(self, manuals: Any = None, *, error: Exception | None = None) -> None:
        self.manuals = manuals if manuals is not None else []
        self.error = error
        self.list_calls = 0

    def list_manuals(self) -> Any:
        self.list_calls += 1
        if self.error is not None:
            raise self.error
        return self.manuals


class FakeApp:
    def __init__(self, **overrides: Any) -> None:
        self.profiles = overrides.pop("profiles", FakeProfiles(self.ready_profile()))
        self.runtime = overrides.pop(
            "runtime",
            FakeRuntime(
                {
                    "runtime_found": True,
                    "runtime_integrity": "verified",
                    "model_found": True,
                    "state": "stopped",
                    "on_demand": True,
                }
            ),
        )
        self.library = overrides.pop("library", FakeLibrary([{"id": "manual-1"}]))
        self.clock_value = overrides.pop("clock_value", 1_700_000_000.0)
        self.backup_meta = overrides.pop(
            "backup_meta",
            {
                "last_backup_at": "2023-11-13T22:13:20Z",
                "last_backup_name": "usb-backup.ogcb",
            },
        )
        self.security = overrides.pop("security", None)
        self.power = overrides.pop(
            "power",
            {
                "heavy_jobs_paused": False,
                "reasons": [],
                "battery_percent": 80,
                "temperature_c": 30,
            },
        )
        self.security_summary = overrides.pop(
            "security_summary", {"overall": "pass", "summary": "security pass"}
        )
        self.mutating_calls: List[str] = []
        for name, value in overrides.items():
            setattr(self, name, value)

    @staticmethod
    def ready_profile() -> Dict[str, Any]:
        return {
            "completed": True,
            "measured": {"disk_free_gb": 120.0},
            "limits": {
                "ram_limit_gb": 4.0,
                "disk_limit_gb": 20.0,
                "cpu_threads": 2,
                "vram_limit_gb": 0.0,
                "model_gb_max": 5.0,
                "allow_gpu": False,
                "on_demand_model": True,
            },
        }

    def _backup_meta(self) -> Dict[str, Any]:
        return dict(self.backup_meta)

    def _security_summary(self) -> Dict[str, Any]:
        return dict(self.security_summary)

    def _power_decision(self) -> Dict[str, Any]:
        return dict(self.power)

    def _system_housekeeping(self) -> Dict[str, Any]:
        return {"last_backup_at": "", "last_backup_name": "", "models": []}

    def save(self) -> None:
        self.mutating_calls.append("save")
        raise AssertionError("readiness must not save state")


def _by_id(report: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {item["id"]: item for item in report["checks"]}


class ReadinessTests(unittest.TestCase):
    def test_ready_report_is_read_only_and_complete(self) -> None:
        app = FakeApp()
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "ready")
        self.assertTrue(report["ready"])
        self.assertEqual(report["counts"], {"pass": 10, "warn": 0, "fail": 0})
        self.assertEqual(report["generated_at"], "2023-11-14T22:13:20Z")
        checks = _by_id(report)
        for ident in (
            "setup",
            "limits",
            "disk",
            "engine",
            "model",
            "model_mode",
            "manuals",
            "backup",
            "security",
            "power",
        ):
            self.assertIn(ident, checks)
            self.assertEqual(checks[ident]["status"], "pass", ident)
            self.assertTrue(checks[ident]["label"])
            self.assertTrue(checks[ident]["detail"])
        self.assertEqual(app.runtime.mutating_calls, [])
        self.assertEqual(app.mutating_calls, [])
        self.assertEqual(app.profiles.load_calls, 1)

    def test_warnings_give_attention_status(self) -> None:
        app = FakeApp(
            library=FakeLibrary([]),
            backup_meta={},
            security_summary={"overall": "warn", "summary": "security warn: 0 fail, 1 warn"},
            power={"heavy_jobs_paused": True, "reasons": ["battery is low"]},
            runtime=FakeRuntime(
                {
                    "runtime_found": True,
                    "model_found": True,
                    "state": "stopped",
                    "on_demand": False,
                }
            ),
        )
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        self.assertEqual(report["status"], "attention")
        self.assertFalse(report["ready"])
        self.assertEqual(report["counts"]["fail"], 0)
        self.assertGreater(report["counts"]["warn"], 0)
        checks = _by_id(report)
        self.assertEqual(checks["manuals"]["status"], "warn")
        self.assertEqual(checks["backup"]["status"], "warn")
        self.assertEqual(checks["security"]["status"], "warn")
        self.assertEqual(checks["power"]["status"], "warn")
        self.assertEqual(checks["model_mode"]["status"], "warn")
        self.assertIn("battery", checks["power"]["detail"])
        self.assertEqual(app.runtime.mutating_calls, [])

    def test_old_backup_and_missing_engine_model_are_warnings(self) -> None:
        app = FakeApp(
            backup_meta={"last_backup_at": "2023-10-01T00:00:00Z", "last_backup_name": "old"},
            runtime=FakeRuntime(
                {
                    "runtime_found": False,
                    "model_found": False,
                    "state": "stopped",
                    "on_demand": True,
                }
            ),
        )
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        checks = _by_id(report)
        self.assertEqual(report["status"], "attention")
        self.assertEqual(checks["engine"]["status"], "warn")
        self.assertEqual(checks["model"]["status"], "warn")
        self.assertEqual(checks["backup"]["status"], "warn")
        self.assertIn("days old", checks["backup"]["detail"])
        self.assertEqual(app.runtime.mutating_calls, [])

    def test_incomplete_setup_and_missing_limits_block(self) -> None:
        profile = FakeApp.ready_profile()
        profile["completed"] = False
        profile["limits"] = {"ram_limit_gb": "not-a-number"}
        app = FakeApp(profiles=FakeProfiles(profile))
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["ready"])
        checks = _by_id(report)
        self.assertEqual(checks["setup"]["status"], "fail")
        self.assertEqual(checks["limits"]["status"], "fail")
        self.assertGreater(report["counts"]["fail"], 0)

    def test_profile_exception_blocks_and_reports_safe_details(self) -> None:
        app = FakeApp(profiles=FakeProfiles(error=RuntimeError("disk unreadable")))
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        self.assertEqual(report["status"], "blocked")
        checks = _by_id(report)
        self.assertEqual(checks["setup"]["status"], "fail")
        self.assertIn("disk unreadable", checks["setup"]["detail"])
        self.assertEqual(checks["limits"]["status"], "fail")
        self.assertEqual(checks["disk"]["status"], "warn")
        self.assertEqual(app.runtime.mutating_calls, [])

    def test_bad_services_warn_without_crashing(self) -> None:
        class BrokenApp(FakeApp):
            def _backup_meta(self) -> Dict[str, Any]:
                raise OSError("backup meta unreadable")

            def _security_summary(self) -> Dict[str, Any]:
                raise RuntimeError("security offline")

            def _power_decision(self) -> Dict[str, Any]:
                raise RuntimeError("power unavailable")

        app = BrokenApp(
            runtime=FakeRuntime(error=OSError("runtime status failed")),
            library=FakeLibrary(error=OSError("library failed")),
        )
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        self.assertEqual(report["status"], "attention")
        self.assertEqual(report["counts"]["fail"], 0)
        checks = _by_id(report)
        for ident in ("engine", "model", "model_mode", "manuals", "backup", "security", "power"):
            self.assertEqual(checks[ident]["status"], "warn", ident)
            self.assertTrue(checks[ident]["detail"])
        self.assertEqual(app.runtime.mutating_calls, [])

    def test_disk_and_security_failures_are_honest(self) -> None:
        profile = FakeApp.ready_profile()
        profile["measured"] = {"disk_free_gb": 5.0}
        app = FakeApp(
            profiles=FakeProfiles(profile),
            security_summary={"overall": "fail", "summary": "security fail: 1 fail"},
        )
        report = build_readiness_report(app, clock=lambda: app.clock_value)
        checks = _by_id(report)
        self.assertEqual(checks["disk"]["status"], "warn")
        self.assertEqual(checks["security"]["status"], "fail")
        self.assertEqual(report["status"], "blocked")

    def test_fallback_to_housekeeping_and_security_review(self) -> None:
        class ReviewSecurity:
            def __init__(self) -> None:
                self.calls: List[bool] = []

            def review(self, run_network: bool = True) -> Dict[str, Any]:
                self.calls.append(run_network)
                return {"overall": "pass", "counts": {"pass": 3, "warn": 0, "fail": 0}}

        security = ReviewSecurity()

        class MinimalApp:
            def __init__(self) -> None:
                self.profiles = FakeProfiles(FakeApp.ready_profile())
                self.runtime = FakeRuntime(
                    {"runtime_found": True, "model_found": True, "state": "running"}
                )
                self.library = FakeLibrary([{"id": "m"}])
                self.security = security

            def _system_housekeeping(self) -> Dict[str, Any]:
                return {
                    "last_backup_at": "2023-11-14T12:00:00Z",
                    "last_backup_name": "recent.ogcb",
                }

        app = MinimalApp()
        report = build_readiness_report(app, clock=lambda: 1_700_000_000.0)
        checks = _by_id(report)
        self.assertEqual(checks["backup"]["status"], "pass")
        self.assertEqual(checks["security"]["status"], "pass")
        self.assertEqual(checks["power"]["status"], "warn")
        self.assertEqual(security.calls, [False])
        self.assertEqual(report["status"], "attention")

    def test_generated_at_uses_current_time_when_clock_is_missing(self) -> None:
        app = FakeApp()
        report = build_readiness_report(app)
        self.assertRegex(report["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertTrue(Path("offgrid/control_readiness.py").is_file())


if __name__ == "__main__":
    unittest.main()
