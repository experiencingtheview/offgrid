"""Fleet doctor: firewall hints, token checks, model checks, and a tiny chat."""

import io
import json
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.fleet import Fleet, FleetError, FleetServer, Peer
from offgrid import fleet_doctor
from offgrid.fleet_doctor import format_report, run_fleet_doctor
from offgrid.providers import LocalProvider
from tests.fake_llm import serve, text


class _Response:
    def __init__(self, status=200, body=b""):
        self.status = status
        self._body = body if isinstance(body, bytes) else str(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        if limit is not None and limit >= 0:
            return self._body[:limit]
        return self._body


class _Opener:
    """Small urllib-like opener that answers GET and POST separately."""

    def __init__(self, info=None, chat=None, info_error=None, chat_error=None):
        self.info = info
        self.chat = chat
        self.info_error = info_error
        self.chat_error = chat_error
        self.calls = []

    def open(self, request, timeout=None):
        headers = {key.lower(): value for key, value in request.header_items()}
        self.calls.append(
            {
                "method": request.get_method(),
                "url": request.full_url,
                "headers": headers,
                "timeout": timeout,
                "body": request.data,
            }
        )
        if request.get_method() == "GET":
            if self.info_error is not None:
                raise self.info_error
            body = self.info
        else:
            if self.chat_error is not None:
                raise self.chat_error
            body = self.chat
        if body is None:
            body = b""
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body)
        return _Response(200, body)


def _http_error(url, code, message="error", body=None):
    return urllib.error.HTTPError(
        url,
        code,
        message,
        {},
        io.BytesIO(json.dumps(body or {"error": message}).encode("utf-8")),
    )


class FleetDoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            fleet=True,
            fleet_token="local-config-secret-456",
        )
        self.peer = Peer(
            name="desk",
            url="http://192.168.1.20:8776",
            token="peer-secret-token-123",
            tier="capable",
        )
        self.fleet = Fleet(self.config, peers=[self.peer])
        self.info = {
            "offgrid": 1,
            "name": "desk",
            "tier": "capable",
            "models": ["qwen2.5-coder"],
        }
        self.chat_reply = {
            "choices": [{"message": {"role": "assistant", "content": "OK"}}]
        }

    def tearDown(self):
        self.tmp.cleanup()

    def doctor(self, *, info=None, chat=None, info_error=None, chat_error=None, **kwargs):
        opener = _Opener(
            info=self.info if info is None else info,
            chat=self.chat_reply if chat is None else chat,
            info_error=info_error,
            chat_error=chat_error,
        )
        report = run_fleet_doctor(
            self.config, self.fleet, timeout=0.2, opener=opener, **kwargs
        )
        return report, opener

    @staticmethod
    def check_map(peer_report):
        return {check["id"]: check for check in peer_report["checks"]}

    def test_every_check_passes_and_no_token_is_leaked(self):
        report, opener = self.doctor()

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["summary"], "all checks passed")
        top = {check["id"]: check for check in report["checks"]}
        self.assertTrue(top["fleet_enabled"]["ok"])
        self.assertTrue(top["registry"]["ok"])
        peer = report["peers"][0]
        self.assertTrue(peer["ok"])
        checks = self.check_map(peer)
        for name in ("address", "reachability", "token", "model", "chat"):
            self.assertTrue(checks[name]["ok"], checks[name])
        self.assertIn("qwen2.5-coder", checks["model"]["detail"])
        self.assertIn("OK", checks["chat"]["detail"])

        post = [call for call in opener.calls if call["method"] == "POST"]
        self.assertEqual(len(post), 1)
        self.assertEqual(
            post[0]["headers"]["authorization"], "Bearer peer-secret-token-123"
        )
        payload = json.loads(post[0]["body"].decode("utf-8"))
        self.assertEqual(payload["messages"][0]["content"], "Reply with OK")
        self.assertLessEqual(payload["max_tokens"], 8)

        rendered = json.dumps(report) + format_report(report)
        self.assertNotIn("peer-secret-token-123", rendered)
        self.assertNotIn("local-config-secret-456", rendered)

    def test_refused_token_explains_the_fix_without_showing_the_token(self):
        opener = _Opener(info=self.info)
        original_open = opener.open

        def open_with_refusal(request, timeout=None):
            if request.get_method() == "POST":
                opener.calls.append(
                    {"method": "POST", "url": request.full_url, "timeout": timeout}
                )
                raise _http_error(request.full_url, 401, "bad token")
            return original_open(request, timeout=timeout)

        opener.open = open_with_refusal
        report = run_fleet_doctor(
            self.config, self.fleet, timeout=0.2, opener=opener
        )

        self.assertFalse(report["ok"])
        peer = report["peers"][0]
        checks = self.check_map(peer)
        self.assertFalse(checks["token"]["ok"])
        self.assertEqual(checks["token"]["skipped"], False)
        self.assertIn("401", checks["token"]["detail"])
        self.assertIn("token", checks["token"]["hint"].lower())
        self.assertTrue(checks["chat"]["skipped"])
        rendered = json.dumps(report) + format_report(report)
        self.assertNotIn("peer-secret-token-123", rendered)

    def test_firewall_timeout_is_named_with_port(self):
        error = urllib.error.URLError(socket.timeout("timed out"))
        report, _ = self.doctor(info_error=error)

        self.assertFalse(report["ok"])
        peer = report["peers"][0]
        checks = self.check_map(peer)
        self.assertFalse(checks["reachability"]["ok"])
        self.assertIn("timed out", checks["reachability"]["detail"])
        hint = checks["reachability"]["hint"]
        self.assertIn("firewall", hint.lower())
        self.assertIn("8776", hint)
        self.assertTrue(checks["token"]["skipped"])
        self.assertTrue(checks["model"]["skipped"])
        self.assertTrue(checks["chat"]["skipped"])
        self.assertTrue(any("firewall" in item.lower() for item in peer["hints"]))

    def test_connection_refused_points_to_fleet_serve(self):
        error = urllib.error.URLError(ConnectionRefusedError(111, "refused"))
        report, _ = self.doctor(info_error=error)
        checks = self.check_map(report["peers"][0])
        self.assertFalse(checks["reachability"]["ok"])
        self.assertIn("refused", checks["reachability"]["detail"])
        self.assertIn("fleet serve", checks["reachability"]["hint"])

    def test_missing_model_is_reported(self):
        info = dict(self.info, models=[])
        report, _ = self.doctor(info=info, small_chat=False)
        checks = self.check_map(report["peers"][0])
        self.assertFalse(report["ok"])
        self.assertFalse(checks["model"]["ok"])
        self.assertIn("no loaded model", checks["model"]["detail"])
        self.assertIn("load a model", checks["model"]["hint"])

    def test_small_chat_empty_choices_is_a_failure(self):
        report, _ = self.doctor(chat={"choices": []})
        checks = self.check_map(report["peers"][0])
        self.assertFalse(report["ok"])
        self.assertTrue(checks["token"]["ok"])
        self.assertFalse(checks["chat"]["ok"])
        self.assertIn("no choices", checks["chat"]["detail"])

    def test_small_chat_bad_json_is_a_failure(self):
        report, _ = self.doctor(chat=b"not json")
        checks = self.check_map(report["peers"][0])
        self.assertFalse(report["ok"])
        self.assertFalse(checks["chat"]["ok"])
        self.assertIn("non-JSON", checks["chat"]["detail"])

    def test_small_chat_can_be_disabled_without_a_post(self):
        report, opener = self.doctor(small_chat=False)
        self.assertTrue(report["ok"], report)
        self.assertFalse(any(call["method"] == "POST" for call in opener.calls))
        checks = self.check_map(report["peers"][0])
        self.assertTrue(checks["token"]["skipped"])
        self.assertTrue(checks["chat"]["skipped"])

    def test_non_fleet_json_is_rejected(self):
        report, _ = self.doctor(info={"hello": "world"})
        checks = self.check_map(report["peers"][0])
        self.assertFalse(checks["reachability"]["ok"])
        self.assertIn("offgrid=1", checks["reachability"]["detail"])
        self.assertFalse(report["ok"])

    def test_no_peers_fails_with_a_scan_hint(self):
        report = run_fleet_doctor(
            self.config, Fleet(self.config), opener=_Opener(), timeout=0.2
        )
        self.assertFalse(report["ok"])
        top = {check["id"]: check for check in report["checks"]}
        self.assertFalse(top["registry"]["ok"])
        self.assertIn("fleet scan", top["registry"]["hint"])
        self.assertIn("no peers to check", format_report(report))

    def test_fleet_disabled_is_a_config_failure(self):
        config = Config(
            workspace=str(self.root), color=False, verbose=0, fleet=False
        )
        report, _ = self.doctor_with_config(config)
        top = {check["id"]: check for check in report["checks"]}
        self.assertFalse(report["ok"])
        self.assertFalse(top["fleet_enabled"]["ok"])
        self.assertIn("--fleet", top["fleet_enabled"]["hint"])
        self.assertTrue(report["peers"][0]["ok"])

    def doctor_with_config(self, config):
        opener = _Opener(info=self.info, chat=self.chat_reply)
        report = run_fleet_doctor(
            config, self.fleet, timeout=0.2, opener=opener
        )
        return report, opener

    def test_injected_post_failure_with_status_marks_token_refusal(self):
        def refuse(url, payload, token="", timeout=120):
            raise FleetError("HTTP 401: bad token")

        report = run_fleet_doctor(
            self.config,
            self.fleet,
            timeout=0.2,
            opener=_Opener(info=self.info),
            post=refuse,
        )
        checks = self.check_map(report["peers"][0])
        self.assertFalse(checks["token"]["ok"])
        self.assertIn("401", checks["token"]["detail"])

    def test_injected_post_success_is_used(self):
        calls = []

        def answer(url, payload, token="", timeout=120):
            calls.append((url, payload, token, timeout))
            return self.chat_reply

        report = run_fleet_doctor(
            self.config,
            self.fleet,
            timeout=0.2,
            opener=_Opener(info=self.info),
            post=answer,
        )
        self.assertTrue(report["ok"], report)
        self.assertEqual(calls[0][0], "http://192.168.1.20:8776/fleet/v1/chat/completions")
        self.assertEqual(calls[0][2], "peer-secret-token-123")

    def test_report_scrubs_token_echoed_by_peer_error(self):
        report, _ = self.doctor(
            chat_error=RuntimeError("peer saw peer-secret-token-123"),
            small_chat=True,
        )
        # The custom exception has no HTTP status, so the chat check fails.
        checks = self.check_map(report["peers"][0])
        self.assertFalse(report["ok"])
        self.assertNotIn("peer-secret-token-123", json.dumps(report))
        self.assertNotIn("peer-secret-token-123", format_report(report))

    def test_http_json_default_uses_pinned_opener(self):
        opener = _Opener(info={"offgrid": 1})
        with mock.patch.object(
            fleet_doctor, "pinned_http_opener", return_value=opener
        ) as pinned:
            status, data, error = fleet_doctor._http_json(
                "GET", "http://192.168.1.50:8776/fleet/info"
            )
        self.assertEqual(status, 200)
        self.assertEqual(data, {"offgrid": 1})
        self.assertIsNone(error)
        self.assertTrue(pinned.called)
        self.assertEqual(pinned.call_args.args[0].host, "192.168.1.50")


class FleetDoctorRealServerTests(unittest.TestCase):
    """Run the doctor over real local HTTP against FleetServer and a model."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.model = serve([], default=text("OK"))
        self.peer_root = self.root / "peer"
        self.peer_root.mkdir()
        peer_config = Config(
            endpoint=self.model.url,
            model="peer-model",
            workspace=str(self.peer_root),
            color=False,
            verbose=0,
        )
        self.server = FleetServer(
            peer_config,
            LocalProvider(peer_config),
            token="real-peer-token-789",
            port=0,
            name="desk",
        )
        self.port = self.server.start(host="127.0.0.1")
        self.config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            fleet=True,
        )
        self.peer = Peer(
            name="desk",
            url=f"http://127.0.0.1:{self.port}",
            token="real-peer-token-789",
        )

    def tearDown(self):
        self.server.stop()
        self.model.stop()
        self.tmp.cleanup()

    def test_real_peer_passes_all_checks(self):
        report = run_fleet_doctor(
            self.config,
            [self.peer],
            small_chat=True,
            timeout=15,
        )
        self.assertTrue(report["ok"], format_report(report))
        peer = report["peers"][0]
        checks = {check["id"]: check for check in peer["checks"]}
        self.assertTrue(checks["chat"]["ok"])
        self.assertIn("OK", checks["chat"]["detail"])
        self.assertNotIn("real-peer-token-789", json.dumps(report))
        self.assertNotIn("real-peer-token-789", format_report(report))

    def test_real_peer_with_wrong_token_fails_token_check(self):
        wrong = Peer(
            name="desk",
            url=f"http://127.0.0.1:{self.port}",
            token="wrong-token-000",
        )
        report = run_fleet_doctor(
            self.config, [wrong], small_chat=True, timeout=15
        )
        self.assertFalse(report["ok"])
        checks = {check["id"]: check for check in report["peers"][0]["checks"]}
        self.assertFalse(checks["token"]["ok"])
        self.assertIn("401", checks["token"]["detail"])
        self.assertNotIn("wrong-token-000", json.dumps(report))
        self.assertNotIn("wrong-token-000", format_report(report))


if __name__ == "__main__":
    unittest.main()
