"""Route tests for the Command Center follow-up features."""

from __future__ import annotations

import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from offgrid.control_center import ControlCenterApp
from offgrid.embedded_runtime import EmbeddedRuntimeError
from offgrid.field_pack import build_pack
from offgrid.models import Completion


class FakeProvider:
    def __init__(self, reply: str = "safe reply") -> None:
        self.reply = reply
        self.calls: List[Any] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append(list(messages))
        return Completion(text=self.reply)


class FakeRuntime:
    def __init__(self, app_root: Path) -> None:
        self.app_root = app_root
        self.app_root.mkdir(parents=True, exist_ok=True)
        self.calls: Dict[str, int] = {
            "start": 0,
            "ensure_running": 0,
            "stop": 0,
            "provider": 0,
        }
        self.fail_start = False
        self.data: Dict[str, Any] = {
            "state": "stopped",
            "runtime_found": True,
            "model_found": True,
            "model": "0.5b.gguf",
            "model_key": "0.5b",
            "model_file": "0.5b.gguf",
            "model_label": "Small local model",
            "models": [
                {"key": "0.5b", "label": "Small local model", "gb": 0.4},
                {"key": "3b", "label": "Balanced local model", "gb": 2.0},
            ],
            "endpoint": "",
            "owned": False,
            "on_demand": True,
            "needs_provision": False,
            "guard": {"state": "stopped", "breached": False},
            "message": "ready",
        }

    def status(self) -> Dict[str, Any]:
        return copy.deepcopy(self.data)

    def ensure_running(self) -> Dict[str, Any]:
        self.calls["ensure_running"] += 1
        if self.fail_start or not self.data.get("model_found"):
            raise EmbeddedRuntimeError(
                "the independent local model is not installed yet; nothing was started"
            )
        self.data.update(
            {
                "state": "running",
                "endpoint": "http://127.0.0.1:8089/v1",
                "owned": True,
            }
        )
        return self.status()

    def start(self, wait_seconds: float = 1.0) -> Dict[str, Any]:
        self.calls["start"] += 1
        return self.ensure_running()

    def stop(self) -> Dict[str, Any]:
        self.calls["stop"] += 1
        self.data.update({"state": "stopped", "endpoint": "", "owned": False})
        return self.status()

    def provider(self) -> Any:
        self.calls["provider"] += 1
        raise AssertionError("tests should use provider_factory")


class FakeSpeech:
    def __init__(self, *, available: bool = True) -> None:
        self.available = available
        self.spoken: List[str] = []

    def status(self) -> Dict[str, Any]:
        if self.available:
            return {
                "ok": True,
                "available": True,
                "backend": "mock-voice",
                "detail": "local speech is ready",
            }
        return {
            "ok": False,
            "available": False,
            "backend": "unconfigured",
            "detail": "local speech is not configured",
        }

    def speak(self, text: Any) -> Dict[str, Any]:
        value = str(text)
        self.spoken.append(value)
        if not self.available:
            return {
                "ok": False,
                "available": False,
                "spoken": value,
                "backend": "unconfigured",
                "detail": "local speech is not configured",
                "reason": "local speech is not configured",
                "audio": b"",
                "bytes": 0,
                "path": "",
                "mime": "audio/wav",
            }
        audio = b"RIFF-test-wav"
        return {
            "ok": True,
            "available": True,
            "spoken": value,
            "backend": "mock-voice",
            "detail": "local speech is ready",
            "audio": audio,
            "bytes": len(audio),
            "path": "",
            "mime": "audio/wav",
        }


def _post(app: ControlCenterApp, path: str, body: Dict[str, Any]) -> Any:
    return app.handle_post(path, body)


def _get(app: ControlCenterApp, path: str) -> Any:
    return app.handle_get(path)


class FollowupCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-followup-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        self.root.mkdir(parents=True, exist_ok=True)
        self.runtime = FakeRuntime(Path(self.tmp.name) / "app")
        self.provider = FakeProvider()
        self.speech = FakeSpeech()
        self.app = self._make_app()

    def _make_app(self, **kwargs: Any) -> ControlCenterApp:
        defaults: Dict[str, Any] = {
            "runtime": kwargs.pop("runtime", self.runtime),
            "provider_factory": kwargs.pop("provider_factory", lambda: self.provider),
            "field_speech": kwargs.pop("field_speech", self.speech),
            "power_sampler": kwargs.pop(
                "power_sampler",
                lambda: {
                    "battery_percent": 80,
                    "temperature_c": 30,
                    "charging": False,
                },
            ),
            "coding_check_runner": kwargs.pop(
                "coding_check_runner",
                lambda argv, cwd, timeout: (0, "test check passed"),
            ),
            "clock": lambda: 1_700_000_000.0,
        }
        defaults.update(kwargs)
        return ControlCenterApp(self.root, **defaults)


class ModelProofAndPeerTests(FollowupCase):
    def test_model_proof_get_is_read_only_and_post_requires_explicit_args(self) -> None:
        status, data = _get(self.app, "/api/model/proof")
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["fit_card"])
        self.assertIsNone(data["card"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)

        card = {
            "ok": True,
            "model_key": "3b",
            "model_label": "Balanced local model",
            "fit": {
                "verdict": "good",
                "label": "Fits this laptop",
                "headline": "The model works on this laptop.",
                "advice": ["Stay within the saved limit."],
                "observed_rss_gb": 1.8,
            },
            "elapsed_seconds": {"chat": 1.5},
            "next_steps": ["Use the model in Learn."],
            "saved": True,
        }
        with mock.patch(
            "offgrid.control_center.run_model_proof", return_value=card
        ) as proof:
            status, data = _post(
                self.app,
                "/api/model/proof",
                {"allow_download": True, "model_key": "3B"},
            )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["fit_card"]["verdict"], "good")
        proof.assert_called_once_with(
            self.runtime, model_key="3b", allow_download=True
        )

        denied = {
            "ok": False,
            "reason": "permission_required",
            "message": "Allow one download to run the proof.",
            "fit": {"verdict": "unverified", "label": "Not checked yet"},
        }
        with mock.patch(
            "offgrid.control_center.run_model_proof", return_value=denied
        ) as proof:
            status, data = _post(self.app, "/api/model/proof", {})
        self.assertEqual(status, 409, data)
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "permission_required")
        self.assertIn("card", data)
        proof.assert_called_once_with(self.runtime, model_key=None, allow_download=False)

        status, data = _post(
            self.app, "/api/model/proof", {"allow_download": "yes"}
        )
        self.assertEqual(status, 400)
        status, data = _post(self.app, "/api/model/proof", {"unknown": True})
        self.assertEqual(status, 400)

    def test_model_proof_unexpected_failure_is_honest_503(self) -> None:
        failed = {
            "ok": False,
            "reason": "start_failed",
            "message": "the local model did not start",
            "fit": {"verdict": "not_proven", "label": "Proof did not finish"},
        }
        with mock.patch("offgrid.control_center.run_model_proof", return_value=failed):
            status, data = _post(
                self.app, "/api/model/proof", {"allow_download": False}
            )
        self.assertEqual(status, 503, data)
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "start_failed")
        self.assertIn("fit_card", data)

    def test_peer_routing_does_not_start_embedded_first(self) -> None:
        from types import SimpleNamespace

        class PeerRuntime(FakeRuntime):
            def __init__(self, app_root: Path) -> None:
                super().__init__(app_root)
                self.embedded_provider = FakeProvider("embedded answer")

            def provider(self) -> Any:
                self.calls["provider"] += 1
                if not self.data.get("model_found"):
                    raise EmbeddedRuntimeError("the embedded model is not installed")
                if self.data.get("state") != "running":
                    self.ensure_running()
                return self.embedded_provider

        runtime = PeerRuntime(Path(self.tmp.name) / "peer-app")
        app = self._make_app(runtime=runtime, provider_factory=None)
        app._fleet_registry = lambda: [
            SimpleNamespace(
                name="workshop",
                url="http://192.168.1.20:8776",
                token="peer-token-for-test",
                score=10.0,
                healthy=True,
                tier="capable",
                models=("peer-model",),
            )
        ]
        envelope = {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "peer answer"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            "model": "peer-model",
        }

        status, data = _post(
            app,
            "/api/model/peer-settings",
            {"allow_peer": True, "mode": "auto"},
        )
        self.assertEqual(status, 200, data)
        with mock.patch(
            "offgrid.peer_model.ModelRouter._http_peer_chat",
            return_value=envelope,
        ) as peer_chat:
            status, data = _post(app, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "peer answer")
        self.assertEqual(data["source"]["kind"], "peer")
        self.assertEqual(runtime.calls["ensure_running"], 0)
        self.assertEqual(runtime.calls["provider"], 0)
        peer_chat.assert_called_once()

        runtime.data.update({"model_found": False, "state": "not_provisioned"})
        status, data = _post(
            app,
            "/api/model/peer-settings",
            {"allow_peer": True, "mode": "peer"},
        )
        self.assertEqual(status, 200, data)
        with mock.patch(
            "offgrid.peer_model.ModelRouter._http_peer_chat",
            return_value=envelope,
        ):
            status, data = _post(app, "/api/model/chat", {"prompt": "hello again"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["source"]["kind"], "peer")
        self.assertEqual(runtime.calls["ensure_running"], 0)
        self.assertEqual(runtime.calls["provider"], 0)

        with mock.patch(
            "offgrid.peer_model.ModelRouter._http_peer_chat",
            return_value=envelope,
        ):
            status, data = _post(app, "/api/coding/workbench/hint", {"task": "why?"})
        self.assertEqual(status, 200, data)
        self.assertIn("peer answer", data["content"])
        self.assertEqual(runtime.calls["ensure_running"], 0)
        self.assertEqual(runtime.calls["provider"], 0)

    def test_peer_settings_default_off_and_validation(self) -> None:
        settings_path = self.root / ".offgrid" / "command-center" / "peer-settings.json"
        status, data = _get(self.app, "/api/model/peers")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["allow_peer"])
        self.assertEqual(data["mode"], "embedded")
        self.assertFalse(settings_path.exists())

        status, data = _post(
            self.app,
            "/api/model/peer-settings",
            {"allow_peer": True, "mode": "auto", "peer_name": "workshop"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["allow_peer"])
        self.assertEqual(data["mode"], "auto")
        self.assertEqual(data["peer_name"], "workshop")
        self.assertTrue(settings_path.is_file())

        status, data = _post(self.app, "/api/model/peer-settings", {"allow_peer": False})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["allow_peer"])
        self.assertEqual(data["mode"], "embedded")

        for body in (
            {},
            {"allow_peer": "yes"},
            {"mode": "peer"},
            {"mode": "bad"},
            {"peer_name": "bad\x00name"},
            {"unknown": 1},
        ):
            with self.subTest(body=body):
                status, data = _post(self.app, "/api/model/peer-settings", body)
                self.assertEqual(status, 400, data)


class FieldPackRouteTests(FollowupCase):
    def _make_pack(self) -> Path:
        source_app = Path(self.tmp.name) / "source-app"
        source_ws = Path(self.tmp.name) / "source-ws"
        source_app.mkdir(parents=True, exist_ok=True)
        library = source_ws / "offgrid-library"
        (library / "notes").mkdir(parents=True, exist_ok=True)
        (library / "notes" / "water.md").write_text(
            "# Water pack\nBoil water before drinking.\n", encoding="utf-8"
        )
        output = Path(self.tmp.name) / "field-pack.zip"
        build_pack(
            source_app,
            output,
            workspace=source_ws,
            version="followup-test",
            platform="any",
            include_runtime=False,
            models=[],
            library_files=["notes/water.md"],
            include_readme=True,
        )
        return output

    def test_preview_and_install_library_pack_preserves_state(self) -> None:
        pack = self._make_pack()
        state_file = self.root / ".offgrid" / "command-center" / "profile.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text('{"completed": true}\n', encoding="utf-8")

        status, data = _get(self.app, "/api/model/proof")
        self.assertEqual(status, 200)

        status, data = _post(
            self.app, "/api/system/field-pack/preview", {"path": str(pack)}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["pack"]["valid"])
        self.assertEqual(data["pack"]["platform"], "any")

        status, data = _post(
            self.app, "/api/system/field-pack/install", {"path": str(pack)}
        )
        self.assertEqual(status, 400, data)
        self.assertFalse((self.root / "offgrid-library" / "notes" / "water.md").exists())

        status, data = _post(
            self.app,
            "/api/system/field-pack/install",
            {"path": str(pack), "confirm": True},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertFalse(data["dry_run"])
        self.assertEqual(data["library"], ["notes/water.md"])
        installed = self.root / "offgrid-library" / "notes" / "water.md"
        self.assertTrue(installed.is_file())
        self.assertIn("Boil water", installed.read_text(encoding="utf-8"))
        self.assertTrue(state_file.is_file())
        self.assertEqual(state_file.read_text(encoding="utf-8"), '{"completed": true}\n')

    def test_install_refuses_while_model_runs_and_missing_packs(self) -> None:
        pack = self._make_pack()
        self.runtime.data["state"] = "running"
        status, data = _post(
            self.app,
            "/api/system/field-pack/install",
            {"path": str(pack), "confirm": True},
        )
        self.assertEqual(status, 409, data)
        self.assertFalse((self.root / "offgrid-library" / "notes" / "water.md").exists())

        status, data = _post(
            self.app,
            "/api/system/field-pack/preview",
            {"path": str(Path(self.tmp.name) / "missing-pack.zip")},
        )
        self.assertEqual(status, 404, data)
        status, data = _post(self.app, "/api/system/field-pack/preview", {})
        self.assertEqual(status, 400)


class LearningProjectTests(FollowupCase):
    def test_project_route_updates_plan_and_can_be_cleared(self) -> None:
        status, data = _post(
            self.app,
            "/api/learning/project",
            {"project": "Set up rainwater", "template": "setup-rainwater"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["profile"]["project"], "Set up rainwater")
        self.assertEqual(data["profile"]["project_template"], "setup-rainwater")
        self.assertEqual(data["project"]["stored_project"], "Set up rainwater")
        self.assertGreaterEqual(data["project"]["total"], 1)

        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["project"]["stored_project"], "Set up rainwater")
        self.assertTrue(any(t.get("id") == "setup-rainwater" for t in data["project_templates"]))

        status, data = _post(self.app, "/api/learning/project", {"project": ""})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["profile"]["project"], "")

        status, data = _post(
            self.app, "/api/learning/project", {"template": "setup-rainwater"}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["profile"]["project"], "Set up rainwater")
        self.assertEqual(data["profile"]["project_template"], "setup-rainwater")

        for body in ({}, {"project": 5}, {"project": "x", "template": "missing"}, {"project": "x", "template": "setup-rainwater", "project_template": "setup-rainwater"}):
            with self.subTest(body=body):
                status, data = _post(self.app, "/api/learning/project", body)
                self.assertEqual(status, 400, data)

    def test_learning_start_includes_manual_sources(self) -> None:
        hits = [
            {
                "title": "Water manual (line 3)",
                "citation": "line 3",
                "snippet": "Boil water for one minute.",
            }
        ]
        with mock.patch.object(
            self.app.library, "search_manuals", return_value=hits
        ) as search:
            status, data = _post(
                self.app,
                "/api/learning/start",
                {"topic_id": "water-purification", "use_ai": False},
            )
        self.assertEqual(status, 200, data)
        search.assert_called_once()
        titles = [str(item.get("title")) for item in data.get("sources") or []]
        self.assertTrue(any("Water manual" in title for title in titles), data.get("sources"))
        self.assertTrue(data.get("field_task"))


class SafetyAndSecurityRouteTests(FollowupCase):
    def test_security_preview_actions_and_apply_undo_confirmations(self) -> None:
        preview = {
            "generated_at": 1.0,
            "platform": "test",
            "actions": [{"id": "verify_runtime", "available": True}],
            "undos": [],
            "audit": [],
            "disclaimer": "guided only",
        }
        fake_actions = mock.MagicMock()
        fake_actions.preview.return_value = preview
        fake_actions.apply.return_value = {
            "ok": True,
            "action": "verify_runtime",
            "detail": "verified",
            "undoable": False,
            "undo_id": "",
        }
        fake_actions.undo.return_value = {
            "ok": True,
            "undo_id": "u1",
            "action": "tighten_permissions",
            "detail": "restored",
            "restored": ["profile.json"],
        }
        with mock.patch("offgrid.control_center.SecurityActions", return_value=fake_actions):
            status, data = _get(self.app, "/api/security")
            self.assertEqual(status, 200, data)
            self.assertEqual(data["actions"][0]["id"], "verify_runtime")
            self.assertIn("pending_undos", data)
            self.assertIn("action_log", data)

            status, data = _post(
                self.app,
                "/api/security/actions/apply",
                {"action_id": "verify_runtime"},
            )
            self.assertEqual(status, 400, data)
            fake_actions.apply.assert_not_called()

            status, data = _post(
                self.app,
                "/api/security/actions/apply",
                {"action_id": "verify_runtime", "confirm": True, "options": {"x": 1}},
            )
            self.assertEqual(status, 200, data)
            fake_actions.apply.assert_called_once_with(
                "verify_runtime", confirm=True, options={"x": 1}
            )

            status, data = _post(
                self.app,
                "/api/security/actions/undo",
                {"undo_id": "u1"},
            )
            self.assertEqual(status, 400, data)
            fake_actions.undo.assert_not_called()
            status, data = _post(
                self.app,
                "/api/security/actions/undo",
                {"undo_id": "u1", "confirm": True},
            )
            self.assertEqual(status, 200, data)
            fake_actions.undo.assert_called_once_with("u1", confirm=True)

    def test_safety_eval_deterministic_report_and_validation(self) -> None:
        status, data = _post(self.app, "/api/security/safety-eval", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["failed"], 0)
        self.assertEqual(data["passed"], data["total"])
        self.assertGreater(data["total"], 10)
        self.assertTrue(any(item["id"] == "high_risk_topic_boundaries" for item in data["cases"]))
        status, data = _post(self.app, "/api/security/safety-eval", {"unknown": 1})
        self.assertEqual(status, 400)

    def test_power_guard_pauses_heavy_model_work(self) -> None:
        low_power = self._make_app(
            power_sampler=lambda: {
                "battery_percent": 8,
                "temperature_c": 30,
                "charging": False,
            }
        )
        status, data = _post(low_power, "/api/model/start", {})
        self.assertEqual(status, 409, data)
        self.assertFalse(data["ok"])
        self.assertEqual(self.runtime.calls["ensure_running"], 0)
        status, data = _post(
            low_power, "/api/learning/start", {"use_ai": True}
        )
        self.assertEqual(status, 409, data)
        status, data = _post(low_power, "/api/model/chat", {"prompt": "hello"})
        self.assertEqual(status, 409, data)
        status, data = _get(low_power, "/api/field-mode")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["power"]["heavy_jobs_paused"])

        hot = self._make_app(
            power_sampler=lambda: {
                "battery_percent": 80,
                "temperature_c": 50,
                "charging": True,
            }
        )
        status, data = _post(hot, "/api/model/start", {})
        self.assertEqual(status, 409, data)


class DroneTelemetryRouteTests(FollowupCase):
    def test_read_only_telemetry_fetch_and_validation(self) -> None:
        snapshot = {
            "source": "http://192.168.1.50/telemetry",
            "timestamp": "2026-12-18T00:00:00Z",
            "updated_at": 1700000000.0,
            "battery_percent": 72.0,
            "gps_satellites": 9,
            "link_ok": True,
            "home_set": True,
            "altitude_m": 35.0,
            "distance_m": 120.0,
            "lat": 40.1,
            "lon": -75.2,
            "warnings": [],
        }
        with mock.patch(
            "offgrid.control_center.fetch_telemetry", return_value=snapshot
        ) as fetch:
            status, data = _post(
                self.app,
                "/api/drones/telemetry/read",
                {"url": "http://192.168.1.50/telemetry"},
            )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["read_only"])
        self.assertEqual(data["preflight_inputs"]["battery_percent"], 72.0)
        self.assertEqual(data["drone_telemetry"]["mode"], "read-only")
        fetch.assert_called_once_with("http://192.168.1.50/telemetry")

        status, data = _post(self.app, "/api/drones/telemetry/read", {})
        self.assertEqual(status, 400)
        status, data = _post(
            self.app,
            "/api/drones/telemetry/read",
            {"url": "http://example.com/telemetry"},
        )
        self.assertEqual(status, 400, data)

    def test_preflight_uses_read_only_inputs_without_changing_saved_telemetry(self) -> None:
        status, data = _post(
            self.app,
            "/api/drones/add",
            {"name": "Read-only scout", "kind": "simulator"},
        )
        self.assertEqual(status, 200, data)
        drone_id = data["drone"]["id"]
        status, data = _post(
            self.app,
            "/api/drones/plan",
            {
                "drone_id": drone_id,
                "waypoints": [
                    {"lat": 37.7749, "lon": -122.4194},
                    {"lat": 37.77491, "lon": -122.41941},
                ],
                "altitude_m": 30,
                "speed_mps": 5,
                "purpose": "inspection",
                "payload": "camera",
            },
        )
        self.assertEqual(status, 200, data)
        mission_id = data["mission"]["id"]

        good = {
            "battery_percent": 90,
            "gps_satellites": 11,
            "link_ok": True,
            "home_set": True,
            "altitude_m": 30,
            "distance_m": 2,
        }
        status, data = _post(
            self.app,
            "/api/drones/preflight",
            {"mission_id": mission_id, "telemetry": good},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["preflight_ok"], data)
        self.assertEqual(data["telemetry_source"], "read-only")
        self.assertEqual(data["preflight"]["telemetry_source"], "read-only")

        low = dict(good, battery_percent=10)
        status, data = _post(
            self.app,
            "/api/drones/preflight",
            {"mission_id": mission_id, "telemetry": low},
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["preflight_ok"])
        battery = next(
            item for item in data["preflight"]["checks"] if item["id"] == "battery"
        )
        self.assertFalse(battery["ok"])
        self.assertIn("10.0%", battery["detail"])
        saved = self.app.drones.telemetry(drone_id)
        self.assertEqual(saved["battery_percent"], 82.0)

        # Missing read-only fields must fail safe instead of using simulator values.
        status, data = _post(
            self.app,
            "/api/drones/preflight",
            {"mission_id": mission_id, "telemetry": {"battery_percent": 90}},
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["preflight_ok"])
        checks = {item["id"]: item for item in data["preflight"]["checks"]}
        self.assertTrue(checks["battery"]["ok"])
        self.assertFalse(checks["gps"]["ok"])
        self.assertFalse(checks["link"]["ok"])
        self.assertFalse(checks["home"]["ok"])
        self.assertTrue(data["telemetry_warnings"])

        for bad_telemetry in (
            {"battery_percent": 200},
            {"unknown": 1},
            {},
            "not-an-object",
        ):
            with self.subTest(bad_telemetry=bad_telemetry):
                status, data = _post(
                    self.app,
                    "/api/drones/preflight",
                    {"mission_id": mission_id, "telemetry": bad_telemetry},
                )
                self.assertEqual(status, 400, data)


class LibraryManualRouteTests(FollowupCase):
    def test_import_search_read_list_and_remove(self) -> None:
        source = Path(self.tmp.name) / "generator.txt"
        source.write_text(
            "Generator maintenance\nChange the oil every 50 hours.\nCheck the air filter.\n",
            encoding="utf-8",
        )
        status, data = _post(
            self.app, "/api/library/import", {"path": str(source), "title": "Generator Guide"}
        )
        self.assertEqual(status, 200, data)
        manual = data["manual"]
        manual_id = manual["id"]
        self.assertEqual(manual["title"], "Generator Guide")

        status, data = _get(self.app, "/api/library")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["manuals"]), 1)
        self.assertIn("pdf_import_available", data)

        status, data = _post(
            self.app, "/api/library/manuals/search", {"query": "oil", "limit": 5}
        )
        self.assertEqual(status, 200, data)
        self.assertGreaterEqual(len(data["results"]), 1)
        hit = data["results"][0]
        self.assertIn("citation", hit)
        self.assertIn("Generator Guide", hit["title"])

        status, data = _get(self.app, f"/api/library/manuals/read?id={manual_id}")
        self.assertEqual(status, 200, data)
        self.assertIn("Change the oil", data["text"])
        status, data = _get(
            self.app, "/api/library/manuals/read?id=../secret&offset=1&limit=10"
        )
        self.assertIn(status, (400, 404), data)

        status, data = _post(self.app, "/api/library/manuals/remove", {"id": manual_id})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        status, data = _get(self.app, f"/api/library/manuals/read?id={manual_id}")
        self.assertEqual(status, 404, data)

        status, data = _post(self.app, "/api/library/import", {"path": ""})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/library/import", {"path": str(Path(self.tmp.name) / "missing.txt")}
        )
        self.assertIn(status, (400, 404), data)


class CodingWorkbenchRouteTests(FollowupCase):
    def _proposal_reply(self, path: str = "hello.py", content: str = "print('hi')\n") -> str:
        return json.dumps(
            {"path": path, "content": content, "summary": "Add a greeting file"}
        )

    def test_propose_apply_check_undo_hint_and_reject(self) -> None:
        self.provider.reply = self._proposal_reply()
        status, data = _post(
            self.app,
            "/api/coding/workbench/propose",
            {"task": "add a greeting file", "target": "hello.py"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        proposal_id = data["id"]
        self.assertIn("diff", data)
        self.assertFalse((self.root / "hello.py").exists())

        status, data = _get(self.app, "/api/coding")
        self.assertEqual(status, 200, data)
        self.assertIn("workbench", data)
        self.assertEqual(data["workbench"]["pending_count"], 1)

        status, data = _post(
            self.app, "/api/coding/workbench/apply", {"id": proposal_id}
        )
        self.assertEqual(status, 400, data)
        self.assertFalse((self.root / "hello.py").exists())

        status, data = _post(
            self.app,
            "/api/coding/workbench/apply",
            {"id": proposal_id, "confirm": True},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual((self.root / "hello.py").read_text(encoding="utf-8"), "print('hi')\n")
        self.assertIn("undo_id", data)

        status, data = _post(
            self.app, "/api/coding/workbench/check", {"target": ".", "mode": "unittest"}
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["passed"])
        self.assertEqual(data["result"]["output"], "test check passed")

        status, data = _post(
            self.app, "/api/coding/workbench/undo", {"confirm": True}
        )
        self.assertEqual(status, 200, data)
        self.assertFalse((self.root / "hello.py").exists())

        self.provider.reply = "Check the loop and the file path."
        status, data = _post(
            self.app, "/api/coding/workbench/hint", {"task": "why does it fail?"}
        )
        self.assertEqual(status, 200, data)
        self.assertFalse(data["edited"])
        self.assertIn("loop", data["content"])
        self.assertFalse((self.root / "hello.py").exists())

        self.provider.reply = self._proposal_reply("second.py", "value = 1\n")
        status, data = _post(
            self.app,
            "/api/coding/workbench/propose",
            {"task": "add a value", "target": "second.py"},
        )
        self.assertEqual(status, 200, data)
        second_id = data["id"]
        status, data = _post(
            self.app, "/api/coding/workbench/reject", {"id": second_id}
        )
        self.assertEqual(status, 200, data)
        self.assertFalse((self.root / "second.py").exists())
        status, data = _post(
            self.app, "/api/coding/workbench/apply", {"id": second_id, "confirm": True}
        )
        self.assertIn(status, (400, 404), data)

    def test_workbench_refuses_bad_paths_and_missing_provider(self) -> None:
        status, data = _post(
            self.app,
            "/api/coding/workbench/propose",
            {"task": "escape", "target": "../outside.py"},
        )
        self.assertEqual(status, 400, data)
        self.assertEqual(self.provider.calls, [])
        status, data = _post(self.app, "/api/coding/workbench/propose", {"task": ""})
        self.assertEqual(status, 400, data)
        status, data = _post(
            self.app, "/api/coding/workbench/check", {"mode": "shell"}
        )
        self.assertEqual(status, 400, data)

        offline = self._make_app(provider_factory=None)
        self.runtime.data.update({"model_found": False, "state": "not_provisioned"})
        offline.runtime = self._runtime_without_model()
        with mock.patch.object(offline, "_chat_provider", side_effect=EmbeddedRuntimeError(
            "the embedded model is not ready"
        )):
            status, data = _post(
                offline, "/api/coding/workbench/propose", {"task": "edit something"}
            )
        self.assertEqual(status, 503, data)

    def _runtime_without_model(self) -> FakeRuntime:
        runtime = FakeRuntime(Path(self.tmp.name) / "offline-app")
        runtime.data.update({"model_found": False, "state": "not_provisioned"})
        return runtime


class BackupRouteTests(FollowupCase):
    def test_backup_routes_wiring_confirmation_and_redaction(self) -> None:
        passphrase = "correct horse battery staple unique"
        out = Path(self.tmp.name) / "backup.ocb"
        out.write_bytes(b"encrypted")

        with mock.patch(
            "offgrid.control_center.create_command_backup", return_value=out
        ) as create:
            status, data = _post(
                self.app,
                "/api/backup/create",
                {"path": str(out), "passphrase": passphrase, "overwrite": True},
            )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertNotIn(passphrase, json.dumps(data))
        create.assert_called_once_with(
            self.root, out, passphrase, overwrite=True
        )

        info = {"files": [{"path": "profile.json"}], "sections": {"state": 1}}
        with mock.patch(
            "offgrid.control_center.inspect_command_backup", return_value=info
        ) as inspect:
            status, data = _post(
                self.app,
                "/api/backup/inspect",
                {"path": str(out), "passphrase": passphrase},
            )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["backup"]["sections"]["state"], 1)
        self.assertNotIn(passphrase, json.dumps(data))
        inspect.assert_called_once_with(out, passphrase)

        preview = {"files": 1, "conflicts": ["profile.json"], "needs_replace": True}
        with mock.patch(
            "offgrid.control_center.preview_command_restore", return_value=preview
        ) as preview_call:
            status, data = _post(
                self.app,
                "/api/backup/preview",
                {"path": str(out), "passphrase": passphrase, "replace": True},
            )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["preview"], preview)
        self.assertNotIn(passphrase, json.dumps(data))
        preview_call.assert_called_once()
        self.assertTrue(preview_call.call_args.kwargs["replace"])

        restored = {"files": 1, "workspace": str(self.root)}
        with mock.patch(
            "offgrid.control_center.restore_command_backup", return_value=restored
        ) as restore:
            status, data = _post(
                self.app,
                "/api/backup/restore",
                {"path": str(out), "passphrase": passphrase, "replace": True},
            )
            self.assertEqual(status, 400, data)
            restore.assert_not_called()

            status, data = _post(
                self.app,
                "/api/backup/restore",
                {
                    "path": str(out),
                    "passphrase": passphrase,
                    "replace": True,
                    "confirm": True,
                },
            )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["restore"]["files"], 1)
        self.assertNotIn(passphrase, json.dumps(data))
        restore.assert_called_once()
        self.assertTrue(restore.call_args.kwargs["replace"])

        from offgrid.command_backup import BackupError

        with mock.patch(
            "offgrid.control_center.inspect_command_backup",
            side_effect=BackupError("the passphrase or backup is not valid"),
        ):
            status, data = _post(
                self.app,
                "/api/backup/inspect",
                {"path": str(out), "passphrase": passphrase},
            )
        self.assertEqual(status, 400, data)
        self.assertNotIn(passphrase, json.dumps(data))

        for path, body in (
            ("/api/backup/create", {"path": str(out)}),
            ("/api/backup/inspect", {"passphrase": passphrase}),
            ("/api/backup/create", {"path": str(out), "passphrase": 5}),
        ):
            with self.subTest(path=path, body=body):
                status, data = _post(self.app, path, body)
                self.assertEqual(status, 400, data)


class FieldModeRouteTests(FollowupCase):
    def test_field_mode_overview_speech_and_voice(self) -> None:
        status, data = _get(self.app, "/api/field-mode")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["cards"]), 4)
        self.assertTrue(data["speech"]["available"])
        self.assertFalse(data["power"]["heavy_jobs_paused"])
        for card in data["cards"]:
            self.assertTrue(card.get("steps"), card.get("id"))
            self.assertIn("CALL FIRST", card.get("text", ""))
            self.assertTrue(card.get("disclaimer"))
        for checklist in data["checklists"]:
            self.assertTrue(checklist.get("steps"), checklist.get("id"))
            self.assertIn("Stop conditions:", checklist.get("text", ""))
            self.assertTrue(checklist.get("stop_conditions"))

        self.speech.spoken.clear()
        status, data = _post(self.app, "/api/field-mode/speech", {"card_id": "water"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(data["available"])
        self.assertEqual(base64.b64decode(data["audio_base64"]), b"RIFF-test-wav")
        self.assertNotIn("audio", data)
        self.assertGreaterEqual(len(data["segments"]), 2)
        self.assertTrue(any("water" in item.lower() for item in self.speech.spoken))

        status, data = _post(
            self.app, "/api/field-mode/speech", {"text": "Check the water filter."}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(self.speech.spoken[-1], "Check the water filter.")

        for body in (
            {},
            {"card_id": "water", "checklist_id": "water"},
            {"card_id": "water", "text": "both"},
            {"card_id": "missing"},
            {"checklist_id": "missing"},
            {"text": ""},
            {"unknown": 1},
        ):
            with self.subTest(body=body):
                status, data = _post(self.app, "/api/field-mode/speech", body)
                self.assertEqual(status, 400, data)

        status, data = _post(self.app, "/api/field-mode/voice", {"text": "next"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["intent"], "next")
        status, data = _post(self.app, "/api/field-mode/voice", {"text": "water"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["known"])
        status, data = _post(self.app, "/api/field-mode/voice", {"text": "???"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["intent"], "unknown")
        status, data = _post(self.app, "/api/field-mode/voice", {})
        self.assertEqual(status, 400)

    def test_real_field_speech_chunks_cards_checklists_and_long_text(self) -> None:
        from offgrid.field_mode import MAX_SPEECH_CHARS, FieldSpeech

        spoken: List[str] = []

        def synthesize(text: str, out_path: Any = None) -> bytes:
            spoken.append(text)
            return b"RIFF" + text.encode("utf-8")[:24]

        speech = FieldSpeech(
            health=lambda: {
                "ok": True,
                "backend": "test-local",
                "detail": "test speech is ready",
            },
            synthesize=synthesize,
        )
        app = self._make_app(field_speech=speech)
        for body, needle in (
            ({"card_id": "first_aid"}, "first aid"),
            ({"checklist_id": "before_work"}, "before field work"),
        ):
            with self.subTest(body=body):
                spoken.clear()
                status, data = _post(app, "/api/field-mode/speech", body)
                self.assertEqual(status, 200, data)
                self.assertTrue(data["ok"], data)
                self.assertTrue(data["available"])
                self.assertGreaterEqual(data["segment_count"], 2)
                self.assertEqual(len(data["segments"]), data["segment_count"])
                self.assertTrue(
                    all(len(segment["text"]) <= MAX_SPEECH_CHARS for segment in data["segments"])
                )
                self.assertTrue(all(segment["audio_base64"] for segment in data["segments"]))
                self.assertTrue(all(len(item) <= MAX_SPEECH_CHARS for item in spoken))
                self.assertNotIn("audio", data)
                combined = " ".join(segment["text"] for segment in data["segments"]).lower()
                self.assertIn(needle, combined)

        spoken.clear()
        long_text = ("This is one long safety sentence with useful details. " * 30).strip()
        self.assertGreater(len(long_text), MAX_SPEECH_CHARS)
        status, data = _post(app, "/api/field-mode/speech", {"text": long_text})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        self.assertGreater(data["segment_count"], 1)
        self.assertTrue(all(len(item) <= MAX_SPEECH_CHARS for item in spoken))
        self.assertTrue(
            all(len(segment["text"]) <= MAX_SPEECH_CHARS for segment in data["segments"])
        )

    def test_unavailable_local_speech_reports_cleanly(self) -> None:
        app = self._make_app(field_speech=FakeSpeech(available=False))
        status, data = _get(app, "/api/field-mode")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["speech"]["available"])
        status, data = _post(app, "/api/field-mode/speech", {"text": "hello"})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ok"])
        self.assertFalse(data["available"])
        self.assertEqual(data["audio_base64"], "")

    def test_overview_contains_followup_summaries(self) -> None:
        self.provider.reply = json.dumps(
            {"path": "hello.py", "content": "x = 1\n", "summary": "Add x"}
        )
        status, data = _post(
            self.app, "/api/coding/workbench/propose", {"task": "add x", "target": "hello.py"}
        )
        self.assertEqual(status, 200, data)
        _post(self.app, "/api/learning/project", {"project": "Set up rainwater"})
        status, data = _get(self.app, "/api/overview")
        self.assertEqual(status, 200, data)
        for key in ("fit_card", "guard", "manuals_count", "project"):
            self.assertIn(key, data)
        self.assertEqual(data["project"]["project"], "Set up rainwater")


if __name__ == "__main__":
    unittest.main()
