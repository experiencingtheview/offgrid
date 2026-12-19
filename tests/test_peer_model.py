"""Tests for the optional trusted-LAN peer router."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from offgrid.models import Completion, Message
from offgrid.peer_model import (
    ModelRouter,
    PeerModelError,
    RouterError,
    _parse_envelope,
    _safe_endpoint,
    _safe_error_text,
)

SECRET = "peer-secret-token-123456"


def _peer(
    name="desk",
    url="http://192.168.1.20:8776",
    token=SECRET,
    score=400.0,
    **extra,
):
    data = {
        "name": name,
        "url": url,
        "token": token,
        "score": score,
        "healthy": True,
        "tier": "capable",
        "models": ("qwen2.5-coder",),
    }
    data.update(extra)
    return SimpleNamespace(**data)


def _envelope(text="peer answer", model="peer-model", **extra):
    data = {
        "choices": [
            {
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2},
        "model": model,
    }
    data.update(extra)
    return data


class FakeEmbedded:
    def __init__(
        self,
        text="embedded answer",
        state="running",
        fail=None,
        endpoint="http://127.0.0.1:8089/v1",
    ):
        self.text = text
        self.state = state
        self.fail = fail
        self.endpoint = endpoint
        self.calls = []
        self.status_calls = 0

    def status(self):
        self.status_calls += 1
        return {
            "state": self.state,
            "endpoint": self.endpoint,
            "model": "embedded-model",
        }

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": list(messages), "kwargs": dict(kwargs)})
        if self.fail is not None:
            raise self.fail
        return Completion(text=self.text, model="embedded-model", elapsed=0.01)


class FakeFleet:
    """Read-only registry stand-in.  Any mutation attempt fails the test."""

    def __init__(self, peers):
        self.peers = list(peers)

    def _forbidden(self, *args, **kwargs):
        raise AssertionError("the peer router must not change the Fleet registry")

    load = save = mark_failed = available = best = wake_peer = ping = _forbidden


class PeerModelRouterTests(unittest.TestCase):
    def setUp(self):
        self.messages = [Message("user", "Explain solar fuses.")]

    def _router(self, embedded=None, peers=(), transport=None, **kwargs):
        embedded = embedded or FakeEmbedded()
        fleet = FakeFleet(peers)
        return (
            ModelRouter(
                embedded,
                fleet,
                peer_transport=transport or (lambda peer, payload, timeout: _envelope()),
                **kwargs,
            ),
            embedded,
            fleet,
        )

    def test_default_embedded_does_not_contact_peer(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            raise AssertionError("peer must not be contacted by default")

        router, embedded, _ = self._router(
            peers=[_peer()], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(self.messages)
        self.assertEqual(result.completion.text, "embedded answer")
        self.assertEqual(
            result.source,
            {
                "kind": "embedded",
                "name": "embedded",
                "endpoint_safe": "http://127.0.0.1:8089/v1",
            },
        )
        self.assertFalse(result.fallback)
        self.assertTrue(result.peer_enabled)
        self.assertEqual(calls, [])
        self.assertEqual(len(embedded.calls), 1)
        self.assertEqual(router.last_source, result.source)
        self.assertEqual(router.last_error, "")
        self.assertIsNotNone(router.last_result)

    def test_peer_mode_without_opt_in_never_contacts_peer(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            raise AssertionError("peer must not be contacted without opt-in")

        router, embedded, _ = self._router(peers=[_peer()], transport=transport)
        result = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(result.completion.text, "embedded answer")
        self.assertEqual(result.source["kind"], "embedded")
        self.assertTrue(result.fallback)
        self.assertFalse(result.peer_enabled)
        self.assertIn("off", result.note.lower())
        self.assertEqual(calls, [])
        self.assertEqual(len(embedded.calls), 1)
        self.assertTrue(
            any(item.get("skipped") and item.get("kind") == "peer" for item in result.attempts)
        )

    def test_per_call_opt_in_does_not_change_saved_default(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append((peer.name, payload, timeout))
            return _envelope("peer one")

        router, embedded, _ = self._router(peers=[_peer()], transport=transport)
        self.assertFalse(router.allow_peer)
        result = router.chat_with_meta(
            self.messages, mode="peer", allow_peer=True, timeout=7
        )
        self.assertEqual(result.completion.text, "peer one")
        self.assertEqual(result.source["kind"], "peer")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], 7.0)
        self.assertNotIn(SECRET, json.dumps(calls[0][1]))
        self.assertNotIn("Authorization", json.dumps(calls[0][1]))

        # The saved default is still off, so the next call stays local.
        second = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(second.source["kind"], "embedded")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(embedded.calls), 1)

    def test_saved_opt_in_can_be_turned_off_for_one_call(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            return _envelope()

        router, _, _ = self._router(
            peers=[_peer()], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(
            self.messages, mode="auto", allow_peer=False
        )
        self.assertEqual(result.source["kind"], "embedded")
        self.assertFalse(result.peer_enabled)
        self.assertFalse(result.fallback)
        self.assertEqual(calls, [])

    def test_peer_source_metadata_is_safe_and_token_free(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append((peer, payload, timeout))
            return _envelope("peer answer")

        router, embedded, _ = self._router(peers=[_peer()], transport=transport)
        result = router.chat_with_meta(self.messages, mode="peer", allow_peer=True)
        self.assertEqual(result.completion.text, "peer answer")
        self.assertEqual(result.completion.prompt_tokens, 4)
        self.assertEqual(result.completion.completion_tokens, 2)
        self.assertEqual(result.completion.model, "peer-model")
        self.assertEqual(
            result.source,
            {
                "kind": "peer",
                "name": "desk",
                "endpoint_safe": "http://192.168.1.20:8776",
            },
        )
        self.assertFalse(result.fallback)
        self.assertTrue(result.peer_enabled)
        dumped = json.dumps(result.as_dict()) + json.dumps(router.status())
        self.assertNotIn(SECRET, dumped)
        self.assertNotIn(SECRET, str(result.metadata()))
        self.assertEqual(len(calls), 1)
        self.assertNotIn(SECRET, json.dumps(calls[0][1]))

    def test_peer_selection_prefers_best_and_honours_explicit_name(self):
        seen = []

        def transport(peer, payload, timeout):
            seen.append(peer.name)
            return _envelope(f"from {peer.name}")

        router, _, _ = self._router(
            peers=[
                _peer(name="desk", score=300.0),
                _peer(name="mini", score=500.0, url="http://192.168.1.30:8776"),
            ],
            transport=transport,
            allow_peer=True,
        )
        first = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(first.source["name"], "mini")
        self.assertEqual(first.completion.text, "from mini")
        self.assertEqual(seen, ["mini"])

        second = router.chat_with_meta(
            self.messages, mode="peer", peer_name="desk"
        )
        self.assertEqual(second.source["name"], "desk")
        self.assertEqual(second.completion.text, "from desk")
        self.assertEqual(seen, ["mini", "desk"])

    def test_unknown_explicit_peer_falls_back_without_contacting(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            return _envelope()

        router, _, _ = self._router(
            peers=[_peer(name="desk")], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(
            self.messages, mode="peer", peer_name="missing"
        )
        self.assertEqual(result.source["kind"], "embedded")
        self.assertTrue(result.fallback)
        self.assertIn("missing", result.error)
        self.assertEqual(calls, [])
        self.assertTrue(
            any(
                item.get("skipped") and "not in the trusted fleet" in item.get("error", "")
                for item in result.attempts
            )
        )

    def test_peer_failure_falls_back_and_redacts_token(self):
        def transport(peer, payload, timeout):
            raise RuntimeError(
                f"Authorization: Bearer {SECRET} at "
                f"http://user:{SECRET}@192.168.1.20:8776/?token={SECRET}"
            )

        router, embedded, _ = self._router(peers=[_peer()], transport=transport)
        result = router.chat_with_meta(self.messages, mode="peer", allow_peer=True)
        self.assertEqual(result.completion.text, "embedded answer")
        self.assertEqual(result.source["kind"], "embedded")
        self.assertTrue(result.fallback)
        self.assertIn("LAN peer did not work", result.note)
        self.assertIn("[redacted]", result.error)
        self.assertNotIn(SECRET, result.error)
        self.assertNotIn(SECRET, json.dumps(result.as_dict()))
        self.assertNotIn(SECRET, json.dumps(router.status()))
        self.assertEqual(len(embedded.calls), 1)
        self.assertNotIn(SECRET, router.last_error)

    def test_peer_failure_tries_next_peer(self):
        seen = []

        def transport(peer, payload, timeout):
            seen.append(peer.name)
            if peer.name == "desk":
                raise TimeoutError("peer timed out")
            return _envelope("second peer answered")

        router, _, _ = self._router(
            peers=[
                _peer(name="desk", score=500.0),
                _peer(name="mini", score=300.0, url="http://192.168.1.30:8776"),
            ],
            transport=transport,
            allow_peer=True,
        )
        result = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(result.source["name"], "mini")
        self.assertEqual(result.completion.text, "second peer answered")
        self.assertFalse(result.fallback)
        self.assertEqual(seen, ["desk", "mini"])
        failures = [item for item in result.attempts if item.get("kind") == "peer"]
        self.assertEqual([item["ok"] for item in failures], [False, True])

    def test_public_or_unsafe_peers_are_skipped(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            return _envelope("lan answer")

        peers = [
            _peer(name="public", url="http://8.8.8.8:8776", score=900.0),
            _peer(
                name="creds",
                url="http://user:pass@192.168.1.9:8776",
                score=800.0,
            ),
            _peer(
                name="query",
                url="http://192.168.1.9:8776/?token=abc",
                score=700.0,
            ),
            _peer(name="local", url="http://192.168.1.40:8776", score=100.0),
        ]
        router, _, _ = self._router(
            peers=peers, transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(result.source["name"], "local")
        self.assertEqual(calls, ["local"])

        only_unsafe = list(peers[:3])
        router2, _, _ = self._router(peers=only_unsafe, transport=transport)
        fallback = router2.chat_with_meta(self.messages, mode="peer", allow_peer=True)
        self.assertEqual(fallback.source["kind"], "embedded")
        self.assertTrue(fallback.fallback)
        self.assertEqual(calls, ["local"])  # no unsafe peer was contacted

    def test_peer_options_and_status_never_expose_tokens(self):
        router, _, _ = self._router(
            peers=[
                _peer(),
                _peer(name="public", url="http://8.8.8.8:8776"),
            ]
        )
        options = router.peer_options()
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["name"], "desk")
        self.assertEqual(options[0]["endpoint_safe"], "http://192.168.1.20:8776")
        self.assertNotIn("token", options[0])
        status = router.status()
        self.assertFalse(status["allow_peer"])
        self.assertEqual(status["peer_count"], 2)
        dumped = json.dumps(status)
        self.assertNotIn(SECRET, dumped)
        description = router.describe()
        self.assertIn("off", description)
        self.assertNotIn(SECRET, description)

    def test_auto_uses_embedded_when_healthy_without_peer_contact(self):
        def transport(peer, payload, timeout):
            raise AssertionError("healthy embedded model must not be bypassed")

        router, embedded, _ = self._router(
            peers=[_peer()], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "embedded")
        self.assertEqual(result.completion.text, "embedded answer")
        self.assertFalse(result.fallback)
        self.assertTrue(result.peer_enabled)
        self.assertEqual(len(embedded.calls), 1)

    def test_auto_uses_peer_when_embedded_is_not_running(self):
        embedded = FakeEmbedded(state="stopped")
        router, _, _ = self._router(
            embedded=embedded, peers=[_peer()], allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "peer")
        self.assertEqual(result.completion.text, "peer answer")
        self.assertTrue(result.fallback)
        self.assertIn("stopped", result.note.lower())
        self.assertEqual(embedded.calls, [])
        self.assertTrue(
            any(
                item.get("kind") == "embedded" and item.get("skipped")
                for item in result.attempts
            )
        )

    def test_auto_uses_peer_when_embedded_is_overloaded(self):
        embedded = FakeEmbedded(state="running")
        router, _, _ = self._router(
            embedded=embedded,
            peers=[_peer()],
            allow_peer=True,
            overloaded_check=lambda status: True,
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "peer")
        self.assertTrue(result.fallback)
        self.assertIn("overloaded", result.note.lower())
        self.assertEqual(embedded.calls, [])

    def test_auto_uses_peer_when_embedded_call_fails(self):
        embedded = FakeEmbedded(fail=RuntimeError("embedded boom"))
        router, _, _ = self._router(
            embedded=embedded, peers=[_peer()], allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "peer")
        self.assertTrue(result.fallback)
        self.assertIn("embedded boom", result.error)
        self.assertIn("embedded model failed", result.note.lower())
        self.assertEqual(len(embedded.calls), 1)

    def test_auto_falls_back_to_embedded_when_peer_fails(self):
        def transport(peer, payload, timeout):
            raise RuntimeError("peer down")

        embedded = FakeEmbedded(state="stopped")
        router, _, _ = self._router(
            embedded=embedded, peers=[_peer()], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "embedded")
        self.assertEqual(result.completion.text, "embedded answer")
        self.assertTrue(result.fallback)
        self.assertIn("peer down", result.error)
        self.assertIn("no lan peer", result.note.lower())
        self.assertEqual(len(embedded.calls), 1)

    def test_auto_with_peers_off_never_contacts_peer(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            raise AssertionError("peer must not be contacted while peers are off")

        embedded = FakeEmbedded(state="stopped")
        router, _, _ = self._router(
            embedded=embedded, peers=[_peer()], transport=transport
        )
        result = router.chat_with_meta(self.messages, mode="auto")
        self.assertEqual(result.source["kind"], "embedded")
        self.assertFalse(result.peer_enabled)
        self.assertFalse(result.fallback)
        self.assertEqual(calls, [])
        self.assertEqual(len(embedded.calls), 1)

    def test_embedded_failure_does_not_use_peer_in_embedded_mode(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            return _envelope()

        embedded = FakeEmbedded(fail=RuntimeError(f"local failed with {SECRET}"))
        router, _, _ = self._router(
            embedded=embedded,
            peers=[_peer()],
            transport=transport,
            allow_peer=True,
        )
        with self.assertRaises(RouterError) as caught:
            router.chat_with_meta(self.messages, mode="embedded")
        message = str(caught.exception)
        self.assertIn("embedded model failed", message)
        self.assertNotIn(SECRET, message)
        self.assertIn("[redacted]", message)
        self.assertEqual(calls, [])
        self.assertEqual(caught.exception.attempts[0]["kind"], "embedded")
        status = router.status()
        self.assertIsNone(status["last_source"])
        self.assertIn("embedded model failed", router.last_error)
        self.assertNotIn(SECRET, json.dumps(status))

    def test_all_sources_failing_raises_safe_error(self):
        def transport(peer, payload, timeout):
            raise RuntimeError(f"peer rejected token {SECRET}")

        embedded = FakeEmbedded(
            fail=RuntimeError(f"local key rejected: Bearer {SECRET}")
        )
        router, _, _ = self._router(
            embedded=embedded,
            peers=[_peer()],
            transport=transport,
            allow_peer=True,
        )
        with self.assertRaises(RouterError) as caught:
            router.chat_with_meta(self.messages, mode="peer")
        text = str(caught.exception)
        self.assertIn("no LAN peer worked", text)
        self.assertIn("embedded model failed", text)
        self.assertNotIn(SECRET, text)
        self.assertIn("[redacted]", text)
        self.assertNotIn(SECRET, json.dumps(caught.exception.attempts))
        self.assertNotIn(SECRET, router.last_error)
        self.assertNotIn(SECRET, json.dumps(router.status()))
        self.assertEqual(router.last_result["ok"], False)
        self.assertGreaterEqual(len(router.last_result["attempts"]), 2)

    def test_provider_adapter_returns_completion_and_keeps_metadata(self):
        seen = []

        def transport(peer, payload, timeout):
            seen.append(payload)
            return _envelope("adapter answer")

        router, _, _ = self._router(peers=[_peer()], transport=transport)
        provider = router.provider(mode="peer", allow_peer=True, peer_name="desk")
        reply = provider.chat(self.messages, max_tokens=77)
        self.assertIsInstance(reply, Completion)
        self.assertEqual(reply.text, "adapter answer")
        self.assertEqual(reply.model, "peer-model")
        self.assertEqual(provider.last_source["kind"], "peer")
        self.assertEqual(router.last_source["name"], "desk")
        self.assertEqual(seen[0]["max_tokens"], 77)
        ok, text = provider.health()
        self.assertTrue(ok)
        self.assertIn("model router", text)
        self.assertNotIn(SECRET, text)

        # Direct chat() also returns a Completion while metadata stays safe.
        direct = router.chat(
            self.messages, mode="peer", allow_peer=True, peer_name="desk"
        )
        self.assertIsInstance(direct, Completion)
        self.assertEqual(direct.text, "adapter answer")
        self.assertEqual(router.last_result["source"]["kind"], "peer")

    def test_heavy_flag_prefers_peer_only_when_enabled(self):
        calls = []

        def transport(peer, payload, timeout):
            calls.append(peer.name)
            return _envelope("heavy answer")

        router, embedded, _ = self._router(
            peers=[_peer()], transport=transport
        )
        # Logged-in heavy option without peer opt-in stays on the embedded model.
        result = router.chat_with_meta(self.messages, heavy=True)
        self.assertEqual(result.source["kind"], "embedded")
        self.assertTrue(result.fallback)
        self.assertIn("off", result.note.lower())
        self.assertEqual(calls, [])

        # With the saved peer option on, heavy prefers the LAN peer.
        before = len(embedded.calls)
        router.allow_peer = True
        heavy = router.chat_with_meta(self.messages, heavy=True)
        self.assertEqual(heavy.source["kind"], "peer")
        self.assertEqual(heavy.completion.text, "heavy answer")
        self.assertEqual(calls, ["desk"])
        self.assertEqual(len(embedded.calls), before)

        # The "heavy" mode alias behaves the same way.
        alias = router.chat_with_meta(self.messages, mode="heavy")
        self.assertEqual(alias.source["kind"], "peer")
        self.assertEqual(calls, ["desk", "desk"])

    def test_tool_calls_are_parsed_from_peer_envelope(self):
        envelope = _envelope(
            "",
            choices=[
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "read_file",
                                    "arguments": '{"path": "notes.txt"}',
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
        )

        def transport(peer, payload, timeout):
            return envelope

        router, _, _ = self._router(
            peers=[_peer()], transport=transport, allow_peer=True
        )
        result = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(len(result.completion.tool_calls), 1)
        self.assertEqual(result.completion.tool_calls[0].name, "read_file")
        self.assertEqual(
            result.completion.tool_calls[0].arguments, {"path": "notes.txt"}
        )
        self.assertEqual(result.completion.finish_reason, "tool_calls")

    def test_embedded_endpoint_is_sanitized(self):
        embedded = FakeEmbedded(
            endpoint="http://user:secretpass@127.0.0.1:8089/v1?key=hidden#frag"
        )
        router, _, _ = self._router(embedded=embedded)
        result = router.chat_with_meta(self.messages)
        self.assertEqual(
            result.source["endpoint_safe"], "http://127.0.0.1:8089/v1"
        )
        self.assertNotIn("secretpass", json.dumps(result.as_dict()))
        self.assertNotIn("hidden", json.dumps(result.as_dict()))

    def test_timeout_comes_from_config_when_passed(self):
        seen = []
        config = SimpleNamespace(fleet_timeout=33, temperature=0.1, max_tokens=512)

        def transport(peer, payload, timeout):
            seen.append((payload, timeout))
            return _envelope("timed answer")

        embedded = FakeEmbedded()
        router = ModelRouter(
            embedded,
            FakeFleet([_peer()]),
            allow_peer=True,
            config=config,
            peer_transport=transport,
        )
        result = router.chat_with_meta(self.messages, mode="peer")
        self.assertEqual(result.completion.text, "timed answer")
        self.assertEqual(seen[0][1], 33.0)
        self.assertEqual(seen[0][0]["max_tokens"], 512)
        self.assertEqual(seen[0][0]["temperature"], 0.1)

    def test_invalid_mode_and_inputs_are_rejected(self):
        embedded = FakeEmbedded()
        with self.assertRaises(ValueError):
            ModelRouter(embedded, FakeFleet([]), mode="bogus")
        with self.assertRaises(TypeError):
            ModelRouter(embedded, FakeFleet([]), peer_transport="not callable")
        router = ModelRouter(embedded, FakeFleet([]))
        with self.assertRaises(ValueError):
            router.chat_with_meta([])
        with self.assertRaises(ValueError):
            router.chat_with_meta(self.messages, mode="bogus")

    def test_http_peer_chat_uses_pinned_opener(self):
        body = json.dumps(_envelope()).encode("utf-8")

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, _limit=-1):
                return body

        class Opener:
            def __init__(self):
                self.requests = []

            def open(self, request, timeout=None):
                self.requests.append((request, timeout))
                return Response()

        opener = Opener()
        router = object.__new__(ModelRouter)
        with mock.patch(
            "offgrid.peer_model.pinned_http_opener", return_value=opener
        ) as pinned:
            answer = router._http_peer_chat(_peer(), {"messages": []}, 3.0)
        self.assertEqual(answer["choices"][0]["message"]["content"], "peer answer")
        self.assertTrue(pinned.called)
        self.assertEqual(pinned.call_args.args[0].host, "192.168.1.20")
        self.assertEqual(opener.requests[0][0].full_url, "http://192.168.1.20:8776/fleet/v1/chat/completions")
        self.assertEqual(opener.requests[0][1], 3.0)

    def test_safe_endpoint_helper(self):
        self.assertEqual(_safe_endpoint(""), "")
        self.assertEqual(_safe_endpoint("ftp://host/file"), "")
        self.assertEqual(
            _safe_endpoint("https://user:pw@192.168.1.5:8443/file?token=x#f"),
            "https://192.168.1.5:8443/file",
        )
        self.assertEqual(
            _safe_endpoint("http://[::1]:8080/v1?x=1"), "http://[::1]:8080/v1"
        )

    def test_safe_error_helper_removes_known_and_pattern_secrets(self):
        text = _safe_error_text(
            f"Bearer {SECRET} api_key=othersecret http://u:p@host/x {SECRET}",
            [SECRET],
        )
        self.assertNotIn(SECRET, text)
        self.assertNotIn("othersecret", text)
        self.assertNotIn("u:p@", text)
        self.assertIn("[redacted]", text)

    def test_parse_envelope_errors_are_clean(self):
        with self.assertRaises(PeerModelError):
            _parse_envelope([], 0.0)
        with self.assertRaises(PeerModelError):
            _parse_envelope({"choices": []}, 0.0)
        with self.assertRaises(PeerModelError):
            _parse_envelope({"choices": [{}]}, 0.0)


if __name__ == "__main__":
    unittest.main()
