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
from offgrid.embedded_runtime import EmbeddedRuntime, EmbeddedRuntimeError, MODELS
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
        root = kwargs.pop("root", self.root)
        defaults.update(kwargs)
        return ControlCenterApp(root, **defaults)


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


class PlatformFollowupRouteTests(FollowupCase):
    def test_chat_threads_create_select_rename_delete_and_persist(self) -> None:
        status, data = _get(self.app, "/api/chat/threads")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["threads"]), 1)
        first_id = data["active_id"]
        self.app._append_chat_history("hello there", "hi back")
        status, data = _get(self.app, "/api/chat/threads")
        self.assertEqual(data["threads"][0]["title"], "hello there")
        self.assertEqual(data["threads"][0]["message_count"], 2)
        status, data = _post(self.app, "/api/chat/threads/new", {"title": "Second chat"})
        self.assertEqual(status, 200, data)
        second_id = data["active_id"]
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(data["messages"], [])
        self.assertEqual(len(data["threads"]), 2)
        self.app._append_chat_history("second question", "second reply")
        status, data = _post(self.app, "/api/chat/threads/rename", {"id": second_id, "title": "Renamed"})
        self.assertEqual(status, 200, data)
        self.assertTrue(any(row["title"] == "Renamed" for row in data["threads"]))
        status, data = _post(self.app, "/api/chat/threads/select", {"id": first_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_id"], first_id)
        self.assertEqual(len(data["messages"]), 2)
        status, data = _post(self.app, "/api/chat/threads/delete", {"id": second_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["threads"]), 1)
        self.assertEqual(data["active_id"], first_id)
        status, data = _post(self.app, "/api/chat/threads/delete", {"id": first_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["threads"]), 1)
        self.assertNotEqual(data["active_id"], first_id)
        self.assertEqual(data["messages"], [])
        reloaded = self._make_app()
        status, data = _get(reloaded, "/api/chat/threads")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_id"], data["threads"][0]["id"])
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertIn("threads", data)
        self.assertIn("active_id", data)

    def test_chat_thread_title_and_preview_do_not_store_secrets(self) -> None:
        status, data = _post(self.app, "/api/chat/threads/new", {})
        self.assertEqual(status, 200, data)
        self.app._append_chat_history("token=sk-title secret1234567890", "reply with sk-othersecret9876543210")
        status, data = _get(self.app, "/api/chat/threads")
        self.assertEqual(status, 200, data)
        serialized = json.dumps(data)
        self.assertNotIn("sk-title", serialized)
        self.assertNotIn("sk-othersecret", serialized)
        stored = (self.app.root / ".offgrid" / "command-center" / "chat_history.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-title", stored)
        self.assertNotIn("sk-othersecret", stored)

    def test_chat_legacy_list_upgrades_and_clear_keeps_thread(self) -> None:
        path = self.app.root / ".offgrid" / "command-center" / "chat_history.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                [
                    {"role": "user", "content": "old question", "at": "2026-01-01T00:00:00Z"},
                    {"role": "assistant", "content": "old reply", "at": "2026-01-01T00:00:01Z"},
                ]
            ),
            encoding="utf-8",
        )
        status, data = _get(self.app, "/api/chat/history")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["messages"]), 2)
        self.assertEqual(data["threads"][0]["title"], "old question")
        status, data = _post(self.app, "/api/chat/clear", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["cleared"], 2)
        status, data = _get(self.app, "/api/chat/threads")
        self.assertEqual(len(data["threads"]), 1)
        self.assertEqual(data["threads"][0]["message_count"], 0)

    def test_global_search_finds_topics_notes_and_field_items(self) -> None:
        _post(self.app, "/api/learning/topics", {"title": "Water tank repair", "description": "fix a pump"})
        _post(
            self.app,
            "/api/library/save",
            {"title": "Water tank note", "text": "clean the tank screen", "overwrite": True, "tags": ["water"]},
        )
        status, data = _get(self.app, "/api/search?q=water&limit=5")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertIn("groups", data)
        self.assertGreaterEqual(len(data["groups"]["topics"]), 1)
        self.assertGreaterEqual(len(data["groups"]["notes"]), 1)
        self.assertGreaterEqual(len(data["groups"]["field"]), 1)
        self.assertEqual(data["groups"]["notes"][0]["view"], "library")
        status, data = _get(self.app, "/api/search")
        self.assertEqual(status, 400, data)
        status, data = _get(self.app, "/api/search?q=water&limit=99")
        self.assertEqual(status, 400, data)

    def test_learning_custom_topic_lifecycle_and_practice_filters(self) -> None:
        status, data = _post(
            self.app,
            "/api/learning/topics",
            {"title": "Tiny wind turbine", "description": "safely inspect a small turbine"},
        )
        self.assertEqual(status, 200, data)
        topic_id = data["topic"]["id"]
        status, data = _post(
            self.app,
            "/api/learning/topic/update",
            {"topic_id": topic_id, "title": "Small wind turbine", "description": "inspect safely"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["topic"]["title"], "Small wind turbine")
        self.assertEqual(data["topic"]["id"], topic_id)
        status, data = _post(self.app, "/api/learning/topic/archive", {"topic_id": topic_id})
        self.assertEqual(status, 200, data)
        archived = next(row for row in data["topics"] if row["id"] == topic_id)
        self.assertTrue(archived.get("archived"))
        status, data = _get(self.app, "/api/learning")
        self.assertEqual(status, 200, data)
        self.assertFalse(any(row["topic_id"] == topic_id for row in data["plan"]))
        self.assertIn("topic_progress", data)
        self.assertIn("review_planner", data)
        self.assertIn("due", data["review_planner"])
        status, data = _post(self.app, "/api/learning/topic/archive", {"topic_id": topic_id, "archived": False})
        self.assertEqual(status, 200, data)
        status, data = _post(
            self.app,
            "/api/learning/practice",
            {"limit": 2, "topic_id": topic_id, "game_type": "quick-match"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["focus"]["topic_id"], topic_id)
        self.assertEqual(data["focus"]["game_type"], "quick-match")
        status, data = _post(self.app, "/api/learning/topic/delete", {"topic_id": topic_id})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["deleted"])
        self.assertFalse(any(row["id"] == topic_id for row in data["topics"]))
        status, data = _post(self.app, "/api/learning/topic/delete", {"topic_id": topic_id})
        self.assertEqual(status, 400, data)

    def test_weak_spot_clear_and_review_postpone(self) -> None:
        state = self.app.learning.store.load()
        status, data = _get(self.app, "/api/learning")
        topic_id = data["plan"][0]["topic_id"]
        state["progress"].setdefault("topics", {})[topic_id] = {
            "mastery": 0.3,
            "attempts": 1,
            "completed": 1,
            "wrong": 1,
            "weak_points": ["Test weak spot"],
            "next_review": "2020-01-01T00:00:00Z",
        }
        self.app.learning.store.save(state)
        status, data = _get(self.app, "/api/learning")
        row = next(item for item in data["topic_progress"] if item["topic_id"] == topic_id)
        self.assertIn("Test weak spot", row["weak_points"])
        status, data = _post(
            self.app,
            "/api/learning/weak-spot/clear",
            {"topic_id": topic_id, "weak_key": "Test weak spot"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["cleared"])
        self.assertEqual(data["weak_points"], [])
        status, data = _post(
            self.app, "/api/learning/review/postpone", {"topic_id": topic_id, "days": 3}
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["days"], 3)
        self.assertIn("review_planner", data)
        record = self.app.learning.store.load()["progress"]["topics"][topic_id]
        self.assertNotEqual(record["next_review"], "2020-01-01T00:00:00Z")

    def test_library_notes_update_delete_and_batch_import(self) -> None:
        status, data = _post(
            self.app,
            "/api/library/save",
            {"title": "Pump log", "text": "pressure ok", "tags": ["water", "pump"]},
        )
        self.assertEqual(status, 200, data)
        note_path = data["path"]
        self.assertEqual(data["tags"], ["water", "pump"])
        status, data = _get(self.app, "/api/library")
        self.assertEqual(status, 200, data)
        self.assertTrue(any(row["path"] == note_path for row in data["notes"]))
        status, data = _post(self.app, "/api/library/notes/read", {"path": note_path})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["note"]["text"], "pressure ok")
        self.assertEqual(data["note"]["tags"], ["water", "pump"])
        status, data = _post(
            self.app,
            "/api/library/notes/update",
            {"path": note_path, "title": "Pump notes", "text": "pressure good", "tags": ["pump"]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["title"], "Pump notes")
        new_path = data["path"]
        self.assertNotEqual(new_path, note_path)
        status, data = _post(self.app, "/api/library/notes/delete", {"path": new_path, "confirm": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        source = Path(self.tmp.name) / "source"
        source.mkdir()
        first = source / "pump.txt"
        second = source / "filter.txt"
        first.write_text("Pump maintenance checklist for clean water.", encoding="utf-8")
        second.write_text("Filter screen cleaning steps and safety notes.", encoding="utf-8")
        status, data = _post(
            self.app,
            "/api/library/manuals/import-batch",
            {"paths": [str(source), str(source / "missing.txt")]},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["imported"]), 2)
        self.assertEqual(len(data["errors"]), 1)
        self.assertFalse(data["ok"])

    def test_coding_rename_and_delete_file_actions(self) -> None:
        status, data = _post(
            self.app, "/api/coding/write", {"path": "notes/todo.txt", "content": "one\n", "confirm": True}
        )
        self.assertEqual(status, 200, data)
        status, data = _post(
            self.app,
            "/api/coding/rename",
            {"path": "notes/todo.txt", "new_path": "notes/done.txt", "confirm": True},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["new_path"], "notes/done.txt")
        status, data = _post(self.app, "/api/coding/read", {"path": "notes/done.txt"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["content"], "one\n")
        status, data = _post(self.app, "/api/coding/delete", {"path": "notes/done.txt", "confirm": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        status, data = _post(self.app, "/api/coding/delete", {"path": "notes/done.txt", "confirm": True})
        self.assertEqual(status, 404, data)
        status, data = _post(self.app, "/api/coding/rename", {"path": "x.txt", "new_path": "y.txt"})
        self.assertEqual(status, 400, data)

    def test_embedded_runtime_remove_model_deletes_only_downloaded_file(self) -> None:
        runtime = EmbeddedRuntime(
            Path(self.tmp.name) / "remove-workspace",
            app_root=Path(self.tmp.name) / "remove-app",
            guard_enabled=False,
        )
        key = next(iter(MODELS))
        filename = str((MODELS.get(key) or {}).get("file") or "")
        runtime.models_dir.mkdir(parents=True, exist_ok=True)
        runtime.private_models_dir.mkdir(parents=True, exist_ok=True)
        model_file = runtime.models_dir / filename
        private_file = runtime.private_models_dir / filename
        model_file.write_bytes(b"model-bytes")
        private_file.write_bytes(b"private-model-copy")
        result = runtime.remove_model(key)
        self.assertTrue(result["ok"])
        self.assertEqual(result["removed"], key)
        self.assertEqual(result["freed_bytes"], len(b"model-bytes") + len(b"private-model-copy"))
        self.assertFalse(model_file.exists())
        self.assertFalse(private_file.exists())
        with self.assertRaises(EmbeddedRuntimeError):
            runtime.remove_model(key)
        with self.assertRaises(EmbeddedRuntimeError):
            runtime.remove_model("not-a-model")

    def test_embedded_runtime_remove_model_rejects_linked_ancestors(self) -> None:
        runtime = EmbeddedRuntime(
            Path(self.tmp.name) / "link-workspace",
            app_root=Path(self.tmp.name) / "link-app",
            guard_enabled=False,
        )
        key = next(iter(MODELS))
        filename = str((MODELS.get(key) or {}).get("file") or "")
        runtime.models_dir.mkdir(parents=True, exist_ok=True)
        model_file = runtime.models_dir / filename
        model_file.write_bytes(b"model-bytes")
        with mock.patch.object(
            runtime, "_check_link_ancestors", side_effect=EmbeddedRuntimeError("linked path")
        ):
            with self.assertRaises(EmbeddedRuntimeError):
                runtime.remove_model(key)
        self.assertTrue(model_file.exists())

    def test_system_housekeeping_backup_meta_and_model_remove(self) -> None:
        status, data = _get(self.app, "/api/system")
        self.assertEqual(status, 200, data)
        house = data["housekeeping"]
        self.assertEqual(house["last_backup_at"], "")
        self.assertTrue(any(row["key"] == "0.5b" for row in house["models"]))
        self.assertTrue(all("size_bytes" in row for row in house["models"]))
        self.app._record_backup_meta(Path("backup-test.offgrid"))
        status, data = _get(self.app, "/api/system")
        self.assertTrue(data["housekeeping"]["last_backup_at"])
        self.assertEqual(data["housekeeping"]["last_backup_name"], "backup-test.offgrid")
        removed: List[str] = []
        self.runtime.remove_model = lambda key: removed.append(key) or {
            "ok": True,
            "removed": key,
            "freed_bytes": 123,
            "status": self.runtime.status(),
        }
        status, data = _post(self.app, "/api/model/remove", {"model_key": "0.5b", "confirm": True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["removed"], "0.5b")
        self.assertEqual(data["freed_bytes"], 123)
        self.assertEqual(removed, ["0.5b"])
        status, data = _post(self.app, "/api/model/remove", {"model_key": "0.5b"})
        self.assertEqual(status, 400, data)


if __name__ == "__main__":
    unittest.main()
