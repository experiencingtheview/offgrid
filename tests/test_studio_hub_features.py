"""Integration tests for the new Studio hub features.

These tests live in a separate file so the existing Studio suite keeps its
original coverage.  They exercise the real HTTP routes and private state files.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import ssl
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from offgrid.config import Config
from offgrid.fleet import Fleet
from offgrid.studio import StudioChatRunner, StudioError, StudioServer
from offgrid.studio_tls import StudioTlsError, ensure_studio_certificate
from offgrid.workspace import Workspace


def _json_strings(node):
    """Yield keys and string values from parsed JSON; numbers are skipped."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _json_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _json_strings(item)
    elif isinstance(node, str):
        yield node


def request(
    port,
    path,
    method="GET",
    payload=None,
    headers=None,
    *,
    context=None,
    timeout=20,
):
    scheme = "https" if context is not None else "http"
    url = f"{scheme}://127.0.0.1:{port}{path}"
    data = None
    fields = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        fields.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=fields, method=method)
    handlers = [urllib.request.HTTPSHandler(context=context)] if context else []
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read()
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                body,
            )
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        finally:
            exc.close()
        return exc.code, {key.lower(): value for key, value in exc.headers.items()}, body


class FakeRunner:
    def __init__(self, root):
        self.workspace = types.SimpleNamespace(root=str(root))
        self.tasks = []

    def info(self):
        return {
            "app": "OffGrid Studio",
            "workspace": str(self.workspace.root),
            "endpoint": "http://127.0.0.1:8080/v1",
            "model": "fake",
            "agents": [],
            "warnings": [],
        }

    def run(self, task, model=""):
        self.tasks.append(task)
        return {
            "content": "done: " + task,
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            "meta": {"changed": []},
        }

    def busy(self):
        return False


class SlowRunner(FakeRunner):
    def __init__(self, root):
        super().__init__(root)
        self.started = threading.Event()
        self.release = threading.Event()
        self.running = threading.Event()

    def run(self, task, model=""):
        self.started.set()
        self.running.set()
        try:
            self.release.wait(15.0)
        finally:
            self.running.clear()
        return super().run(task, model)


class HubFeatureTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runner = FakeRunner(self.root)

    def start(self, runner=None, api_key="", **options):
        server = StudioServer(
            "127.0.0.1",
            0,
            runner if runner is not None else self.runner,
            api_key=api_key,
            **options,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def cleanup():
            server.stop()
            thread.join(timeout=3)

        self.addCleanup(cleanup)
        return server

    def login_owner(self, server, key="secret"):
        status, headers, body = request(
            server.port, "/v1/offgrid/session", "POST", {"key": key}
        )
        self.assertEqual(status, 200, body)
        cookie = headers.get("set-cookie", "").split(";", 1)[0]
        self.assertTrue(cookie.startswith("offgrid_studio="))
        return cookie

    def create_pair_code(self, server, owner_cookie, label="Kitchen tablet"):
        status, _, body = request(
            server.port,
            "/v1/offgrid/pair/code",
            "POST",
            {"label": label},
            {"Cookie": owner_cookie},
        )
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def claim_device(self, server, code, label="Kitchen tablet"):
        status, headers, body = request(
            server.port,
            "/v1/offgrid/login",
            "POST",
            {"pair_code": code, "device_label": label},
        )
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertTrue(payload.get("paired"))
        cookie = headers.get("set-cookie", "").split(";", 1)[0]
        self.assertTrue(cookie.startswith("offgrid_studio="))
        token = cookie.split("=", 1)[1]
        self.assertNotIn(token, body.decode("utf-8"))
        return cookie, payload


class PairingTests(HubFeatureTestBase):
    def test_pairing_code_claims_labeled_device_and_owner_can_revoke(self):
        server = self.start(api_key="secret")
        owner = self.login_owner(server)
        created = self.create_pair_code(server, owner)
        code = created["code"]
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertGreater(created["expires_in"], 0)
        self.assertIn("qr_svg", created)
        self.assertNotIn("token", created)
        state = self.root / ".offgrid" / "hub-access.json"
        stored = state.read_text(encoding="utf-8")
        self.assertNotIn(code, stored)
        self.assertNotIn(code.replace("-", "").lower(), stored.lower())

        paired, payload = self.claim_device(server, code, "Kitchen tablet")
        self.assertEqual(payload["device"]["label"], "Kitchen tablet")
        self.assertNotIn(code, payload["device"].values())
        # The code is single-use.
        status, _, body = request(
            server.port,
            "/v1/offgrid/login",
            "POST",
            {"pair_code": code, "device_label": "Second"},
        )
        self.assertEqual(status, 400, body)
        self.assertIn("pairing code", json.loads(body)["error"]["message"])

        status, _, body = request(
            server.port, "/v1/offgrid/session", headers={"Cookie": paired}
        )
        self.assertEqual(status, 200, body)
        info = json.loads(body)
        self.assertTrue(info["authenticated"])
        self.assertTrue(info["paired"])
        self.assertEqual(info["device"]["label"], "Kitchen tablet")
        self.assertGreater(info["expires_in"], 0)

        # A paired device cannot manage other devices.
        status, _, _ = request(
            server.port, "/v1/offgrid/devices", headers={"Cookie": paired}
        )
        self.assertEqual(status, 403)
        status, _, _ = request(
            server.port,
            "/v1/offgrid/pair/code",
            "POST",
            {"label": "Nope"},
            {"Cookie": paired},
        )
        self.assertEqual(status, 403)

        status, _, body = request(
            server.port, "/v1/offgrid/devices", headers={"Cookie": owner}
        )
        self.assertEqual(status, 200, body)
        devices = json.loads(body)
        self.assertEqual(devices["count"], 1)
        self.assertEqual(devices["devices"][0]["label"], "Kitchen tablet")
        self.assertNotIn("token", devices["devices"][0])
        device_id = devices["devices"][0]["id"]

        status, _, body = request(
            server.port,
            "/v1/offgrid/devices/revoke",
            "POST",
            {"id": device_id},
            {"Cookie": owner},
        )
        self.assertEqual(status, 200, body)
        status, _, body = request(
            server.port, "/v1/offgrid/session", headers={"Cookie": paired}
        )
        self.assertFalse(json.loads(body)["authenticated"])
        status, _, _ = request(server.port, "/v1/offgrid/info", headers={"Cookie": paired})
        self.assertEqual(status, 401)

    def test_pair_claim_alias_and_logout_revoke_device(self):
        server = self.start(api_key="secret")
        owner = self.login_owner(server)
        code = self.create_pair_code(server, owner, "Hall tablet")["code"]
        status, headers, body = request(
            server.port,
            "/v1/offgrid/pair/claim",
            "POST",
            {"pair_code": code, "device_label": "Hall tablet"},
        )
        self.assertEqual(status, 200, body)
        paired = headers["set-cookie"].split(";", 1)[0]
        status, _, body = request(
            server.port, "/v1/offgrid/devices", headers={"Cookie": owner}
        )
        self.assertEqual(json.loads(body)["count"], 1)

        status, headers, body = request(
            server.port,
            "/v1/offgrid/logout",
            "POST",
            {},
            {"Cookie": paired},
        )
        self.assertEqual(status, 200, body)
        self.assertIn("Max-Age=0", headers.get("set-cookie", ""))
        status, _, body = request(
            server.port, "/v1/offgrid/devices", headers={"Cookie": owner}
        )
        self.assertEqual(json.loads(body)["count"], 0)

    def test_revoke_all_and_bad_pair_code_are_readable(self):
        server = self.start(api_key="secret")
        owner = self.login_owner(server)
        first = self.create_pair_code(server, owner, "One")["code"]
        second = self.create_pair_code(server, owner, "Two")["code"]
        self.claim_device(server, first, "One")
        self.claim_device(server, second, "Two")

        status, _, body = request(
            server.port,
            "/v1/offgrid/login",
            "POST",
            {"pair_code": "AAAA-BBBB-CCCC", "device_label": "Bad"},
        )
        self.assertEqual(status, 400, body)
        self.assertIn("pairing code", json.loads(body)["error"]["message"])

        status, _, body = request(
            server.port,
            "/v1/offgrid/devices/revoke-all",
            "POST",
            {},
            {"Cookie": owner},
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["revoked"], 2)
        status, _, body = request(
            server.port, "/v1/offgrid/devices", headers={"Cookie": owner}
        )
        self.assertEqual(json.loads(body)["count"], 0)


class SharedHistoryTests(HubFeatureTestBase):
    def test_chat_auto_saves_and_can_be_continued_on_another_device(self):
        server = self.start()
        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [{"role": "user", "content": "plan a small garden"}],
                "conversation_id": "garden-plan",
            },
        )
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertEqual(payload["choices"][0]["message"]["content"], "done: plan a small garden")

        status, _, body = request(server.port, "/v1/offgrid/history")
        self.assertEqual(status, 200, body)
        listing = json.loads(body)
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["conversations"][0]["id"], "garden-plan")
        self.assertEqual(listing["conversations"][0]["title"], "plan a small garden")
        self.assertEqual(listing["memory_count"], 0)

        status, _, body = request(
            server.port, "/v1/offgrid/history/get", "POST", {"id": "garden-plan"}
        )
        self.assertEqual(status, 200, body)
        conversation = json.loads(body)
        self.assertEqual(
            [message["role"] for message in conversation["messages"]],
            ["user", "assistant"],
        )
        self.assertEqual(conversation["messages"][1]["content"], "done: plan a small garden")

        # A second device can list, load, continue and see the new turn.
        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [
                    {"role": "user", "content": "plan a small garden"},
                    {"role": "assistant", "content": "done: plan a small garden"},
                    {"role": "user", "content": "add herbs"},
                ],
                "conversation_id": "garden-plan",
            },
        )
        self.assertEqual(status, 200, body)
        status, _, body = request(
            server.port, "/v1/offgrid/history/get", "POST", {"id": "garden-plan"}
        )
        messages = json.loads(body)["messages"]
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[-2]["content"], "add herbs")
        self.assertEqual(messages[-1]["content"], "done: add herbs")

        # The private file never contains the access key and stores no token.
        state = self.root / ".offgrid" / "studio-chats.json"
        self.assertTrue(state.is_file())
        text = state.read_text(encoding="utf-8")
        self.assertIn("plan a small garden", text)
        self.assertNotIn("secret", text)
        if os.name == "posix":
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)
            self.assertEqual(state.parent.stat().st_mode & 0o777, 0o700)

    def test_new_chats_with_same_first_prompt_do_not_merge(self):
        server = self.start()
        first = "a repeated opening question"
        ids = []
        for _ in range(2):
            status, headers, body = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {"messages": [{"role": "user", "content": first}]},
            )
            self.assertEqual(status, 200, body)
            payload = json.loads(body)
            conversation_id = headers.get("x-offgrid-conversation")
            request_id = headers.get("x-offgrid-request-id")
            self.assertRegex(conversation_id, r"^chat-[0-9a-f]{16}$")
            self.assertTrue(request_id.startswith("chatcmpl-"))
            self.assertEqual(payload["conversation_id"], conversation_id)
            self.assertEqual(payload["id"], request_id)
            ids.append(conversation_id)
        self.assertNotEqual(ids[0], ids[1])
        status, _, body = request(server.port, "/v1/offgrid/history")
        conversations = json.loads(body)["conversations"]
        self.assertEqual(len(conversations), 2)
        self.assertEqual(
            sorted(item["id"] for item in conversations), sorted(ids)
        )
        for conversation_id in ids:
            status, _, body = request(
                server.port,
                "/v1/offgrid/history/get",
                "POST",
                {"id": conversation_id},
            )
            self.assertEqual(status, 200, body)
            messages = json.loads(body)["messages"]
            self.assertEqual([message["role"] for message in messages], ["user", "assistant"])

    def test_followup_without_explicit_id_updates_matching_conversation(self):
        server = self.start()
        first = "start a small garden"
        status, headers, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {"messages": [{"role": "user", "content": first}]},
        )
        self.assertEqual(status, 200, body)
        conversation_id = headers.get("x-offgrid-conversation")
        reply = json.loads(body)["choices"][0]["message"]["content"]

        status, headers, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [
                    {"role": "user", "content": first},
                    {"role": "assistant", "content": reply},
                    {"role": "user", "content": "add herbs"},
                ]
            },
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(headers.get("x-offgrid-conversation"), conversation_id)
        self.assertEqual(json.loads(body)["conversation_id"], conversation_id)

        status, _, body = request(server.port, "/v1/offgrid/history")
        conversations = json.loads(body)["conversations"]
        self.assertEqual([item["id"] for item in conversations], [conversation_id])
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/get",
            "POST",
            {"id": conversation_id},
        )
        messages = json.loads(body)["messages"]
        self.assertEqual(
            [message["role"] for message in messages],
            ["user", "assistant", "user", "assistant"],
        )
        self.assertEqual(messages[-2]["content"], "add herbs")
        self.assertEqual(messages[-1]["content"], "done: add herbs")

    def test_chat_headers_and_client_request_id(self):
        server = self.start()
        status, headers, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [{"role": "user", "content": "headered chat"}],
                "conversation_id": "headers-chat",
                "request_id": "client-req-1",
            },
        )
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertEqual(payload["id"], "client-req-1")
        self.assertEqual(payload["conversation_id"], "headers-chat")
        self.assertEqual(headers.get("x-offgrid-conversation"), "headers-chat")
        self.assertEqual(headers.get("x-offgrid-request-id"), "client-req-1")

        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [{"role": "user", "content": "bad request id"}],
                "request_id": "bad id!",
            },
        )
        self.assertEqual(status, 400, body)
        self.assertIn("request_id", json.loads(body)["error"]["message"])

    def test_streaming_chat_saves_history_and_returns_ids(self):
        server = self.start()
        status, headers, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [{"role": "user", "content": "stream this into history"}],
                "stream": True,
            },
        )
        self.assertEqual(status, 200, body)
        self.assertIn(b"data: [DONE]", body)
        conversation_id = headers.get("x-offgrid-conversation")
        request_id = headers.get("x-offgrid-request-id")
        self.assertRegex(conversation_id, r"^chat-[0-9a-f]{16}$")
        self.assertTrue(request_id.startswith("chatcmpl-"))
        chunks = [
            json.loads(line[len("data: "):])
            for line in body.decode("utf-8").splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        self.assertTrue(chunks)
        self.assertEqual(chunks[0]["conversation_id"], conversation_id)
        self.assertEqual(chunks[-1]["conversation_id"], conversation_id)
        self.assertEqual(chunks[-1]["id"], request_id)
        status, _, listing = request(server.port, "/v1/offgrid/history")
        conversations = json.loads(listing)["conversations"]
        self.assertEqual(len(conversations), 1)
        self.assertEqual(conversations[0]["title"], "stream this into history")
        self.assertEqual(conversations[0]["id"], conversation_id)
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/get",
            "POST",
            {"id": conversation_id},
        )
        messages = json.loads(body)["messages"]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["content"], "done: stream this into history")

    def test_history_export_save_delete_import_and_privacy_delete(self):
        server = self.start(api_key="secret")
        cookie = self.login_owner(server)
        headers = {"Cookie": cookie}
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/save",
            "POST",
            {
                "conversation": {
                    "id": "manual",
                    "title": "Manual note",
                    "messages": [{"role": "user", "content": "remember this"}],
                }
            },
            headers,
        )
        self.assertEqual(status, 200, body)
        saved = json.loads(body)["conversation"]
        self.assertEqual(saved["id"], "manual")

        status, _, body = request(server.port, "/v1/offgrid/history/export", headers=headers)
        self.assertEqual(status, 200, body)
        exported = json.loads(body)
        self.assertEqual(exported["conversations"][0]["id"], "manual")
        self.assertIn("memory", exported)

        status, _, _ = request(server.port, "/v1/offgrid/history")
        self.assertEqual(status, 401)

        status, _, body = request(
            server.port,
            "/v1/offgrid/history/delete",
            "POST",
            {"id": "manual"},
            headers,
        )
        self.assertEqual(status, 200, body)
        status, _, _ = request(
            server.port,
            "/v1/offgrid/history/get",
            "POST",
            {"id": "manual"},
            headers,
        )
        self.assertEqual(status, 404)

        status, _, body = request(
            server.port,
            "/v1/offgrid/history/import",
            "POST",
            {"conversations": exported["conversations"]},
            headers,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["imported"], 1)

        status, _, body = request(
            server.port, "/v1/offgrid/history/clear", "POST", {}, headers
        )
        self.assertEqual(status, 400, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/clear",
            "POST",
            {"confirm": True},
            headers,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["cleared"], 1)

        status, _, body = request(
            server.port,
            "/v1/offgrid/history/delete-memory",
            "POST",
            {"all": True},
            headers,
        )
        self.assertEqual(status, 400, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/delete-memory",
            "POST",
            {"all": True, "confirm": True},
            headers,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["deleted"], 0)

        request(
            server.port,
            "/v1/offgrid/history/save",
            "POST",
            {"id": "again", "messages": [{"role": "user", "content": "x"}]},
            headers,
        )
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/delete-all",
            "POST",
            {"confirm": False},
            headers,
        )
        self.assertEqual(status, 400, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/history/delete-all",
            "POST",
            {"confirm": True},
            headers,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["deleted"]["conversations"], 1)


class WallLockTests(HubFeatureTestBase):
    def test_pin_lock_unlock_and_lan_session_stays_alive(self):
        server = self.start(api_key="secret")
        owner = self.login_owner(server)
        pair = self.create_pair_code(server, owner, "Laptop")["code"]
        paired, _ = self.claim_device(server, pair, "Laptop")
        owner_headers = {"Cookie": owner}
        paired_headers = {"Cookie": paired}

        status, _, body = request(
            server.port, "/v1/offgrid/wall", headers=paired_headers
        )
        self.assertEqual(status, 200, body)
        wall = json.loads(body)
        self.assertFalse(wall["pin_set"])
        self.assertFalse(wall["locked"])
        self.assertIn("idle_view", wall)

        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/pin",
            "POST",
            {"action": "set", "new_pin": "0427"},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["wall"]["pin_set"])
        wall_payload = json.loads(body)["wall"]
        self.assertFalse(any("0427" in text for text in _json_strings(wall_payload)))
        state_text = (self.root / ".offgrid" / "wall-lock.json").read_text(
            encoding="utf-8"
        )
        state = json.loads(state_text)
        # The state file holds live time floats and random hex. A raw substring
        # check on the whole file can match the PIN digits by chance, so check
        # parsed strings and skip the salt/hash fields.
        self.assertEqual(
            set(state["pin"]), {"algorithm", "iterations", "salt", "hash"}
        )
        secrets = {state["pin"]["salt"], state["pin"]["hash"]}
        self.assertFalse(
            any(
                "0427" in text
                for text in _json_strings(state)
                if text not in secrets
            )
        )
        self.assertNotEqual(state["pin"]["hash"], "0427")
        self.assertNotIn("pin_hash", state_text.lower())

        # A paired device cannot set or clear the owner's PIN or auto-lock.
        status, _, _ = request(
            server.port,
            "/v1/offgrid/wall/pin",
            "POST",
            {"action": "set", "new_pin": "8153", "current_pin": "0427"},
            paired_headers,
        )
        self.assertEqual(status, 403)
        status, _, _ = request(
            server.port,
            "/v1/offgrid/wall/auto-lock",
            "POST",
            {"seconds": 60},
            paired_headers,
        )
        self.assertEqual(status, 403)

        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/auto-lock",
            "POST",
            {"seconds": 60},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["wall"]["auto_lock_seconds"], 60)
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/auto-lock",
            "POST",
            {"seconds": 5},
            owner_headers,
        )
        self.assertEqual(status, 400, body)

        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/lock",
            "POST",
            {},
            paired_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["wall"]["locked"])

        # Locking the wall does not sign out or block the other LAN device.
        status, _, body = request(
            server.port, "/v1/offgrid/session", headers=paired_headers
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["authenticated"])
        status, _, body = request(
            server.port, "/v1/offgrid/guard", headers=paired_headers
        )
        self.assertEqual(status, 200, body)

        # The safe idle view has a sanitized title, but no messages or reply.
        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {
                "messages": [{"role": "user", "content": "private garden plan"}],
                "conversation_id": "idle-check",
            },
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        status, _, body = request(
            server.port, "/v1/offgrid/wall/idle", headers=owner_headers
        )
        self.assertEqual(status, 200, body)
        idle = json.loads(body)
        self.assertTrue(idle["locked"])
        self.assertNotIn("messages", idle)
        self.assertNotIn("done:", json.dumps(idle))
        self.assertNotIn("assistant", json.dumps(idle))

        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/unlock",
            "POST",
            {"pin": "9999"},
            owner_headers,
        )
        self.assertEqual(status, 403, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/unlock",
            "POST",
            {"pin": "0427"},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertFalse(json.loads(body)["wall"]["locked"])

        request(
            server.port, "/v1/offgrid/wall/lock", "POST", {}, owner_headers
        )
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/unlock",
            "POST",
            {"access_key": "secret"},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertFalse(json.loads(body)["wall"]["locked"])

        # Changing the PIN needs the current PIN; clearing it turns off the lock.
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/pin",
            "POST",
            {"action": "set", "new_pin": "8153"},
            owner_headers,
        )
        self.assertEqual(status, 403, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/pin",
            "POST",
            {"action": "set", "new_pin": "8153", "current_pin": "0427"},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/wall/pin",
            "POST",
            {"action": "clear", "current_pin": "8153"},
            owner_headers,
        )
        self.assertEqual(status, 200, body)
        self.assertFalse(json.loads(body)["wall"]["pin_set"])
        self.assertFalse(json.loads(body)["wall"]["locked"])


class GuardTests(HubFeatureTestBase):
    def test_queue_full_cancel_queued_and_cancel_active_keep_one_slot(self):
        runner = SlowRunner(self.root)
        env = {
            "OFFGRID_CHAT_QUEUE_LIMIT": "1",
            "OFFGRID_CHAT_COOLDOWN_SECONDS": "0",
            "OFFGRID_CHAT_HEAVY_SECONDS": "0",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            server = self.start(runner=runner)

        first = {}

        def run_first():
            first["result"] = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "first slow question"}],
                    "stream": True,
                },
                timeout=30,
            )

        thread_first = threading.Thread(target=run_first, daemon=True)
        thread_first.start()
        active_id = ""
        for _ in range(150):
            load = json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]
            if load["active"]:
                active_id = load["active"]
                break
            time.sleep(0.02)
        self.assertTrue(active_id.startswith("chatcmpl-"))

        second = {}

        def run_second():
            second["result"] = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {"messages": [{"role": "user", "content": "second queued question"}]},
                timeout=30,
            )

        thread_second = threading.Thread(target=run_second, daemon=True)
        thread_second.start()
        queued_id = ""
        for _ in range(100):
            load = json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]
            if load["queued"]:
                queued_id = load["queued"][0]
                break
            time.sleep(0.02)
        self.assertTrue(queued_id)

        # The waiting queue is now full (limit=1).
        status, headers, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {"messages": [{"role": "user", "content": "third rejected question"}]},
        )
        self.assertEqual(status, 429, body)
        self.assertGreaterEqual(int(headers.get("retry-after", "0")), 1)
        self.assertIn("queue is full", json.loads(body)["error"]["message"])
        self.assertEqual(json.loads(body)["backpressure"]["level"], "full")
        guard_payload = json.loads(
            request(server.port, "/v1/offgrid/guard")[2]
        )
        self.assertEqual(guard_payload["backpressure"]["level"], "full")
        self.assertIn("queue full", guard_payload["last_event"])
        self.assertTrue(guard_payload["events"]["last_unavailable"])

        # Cancel the queued request: it returns 409 and does not take the slot.
        status, _, body = request(
            server.port,
            "/v1/offgrid/chat/cancel",
            "POST",
            {"id": queued_id},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["cancelled"])
        thread_second.join(timeout=5)
        self.assertFalse(thread_second.is_alive())
        self.assertEqual(second["result"][0], 409)
        self.assertIn(
            "cancelled", json.loads(second["result"][2])["error"]["message"]
        )

        # Cancel the active request.  The slot stays busy until the worker
        # returns, even though the HTTP stream reports cancellation right away.
        status, _, body = request(
            server.port,
            "/v1/offgrid/chat/cancel",
            "POST",
            {"id": active_id},
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(
            json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]["active"],
            active_id,
        )
        runner.release.set()
        thread_first.join(timeout=5)
        self.assertFalse(thread_first.is_alive())
        self.assertEqual(first["result"][0], 200)
        self.assertIn(b"chat request was cancelled", first["result"][2])
        for _ in range(100):
            if json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]["active"] is None:
                break
            time.sleep(0.02)
        guard = json.loads(request(server.port, "/v1/offgrid/guard")[2])
        self.assertIsNone(guard["load"]["active"])
        self.assertEqual(guard["load"]["queued"], [])

        # After the worker finishes, the next chat works normally.
        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {"messages": [{"role": "user", "content": "after cancel"}]},
        )
        self.assertEqual(status, 200, body)

        status, _, body = request(
            server.port, "/v1/offgrid/chat/cancel", "POST", {"id": "unknown"}
        )
        self.assertEqual(status, 404, body)

    def test_client_request_id_cancel_and_duplicate_fallback(self):
        runner = SlowRunner(self.root)
        self.addCleanup(runner.release.set)
        env = {
            "OFFGRID_CHAT_QUEUE_LIMIT": "2",
            "OFFGRID_CHAT_COOLDOWN_SECONDS": "0",
            "OFFGRID_CHAT_HEAVY_SECONDS": "0",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            server = self.start(runner=runner)

        first = {}

        def run_first():
            first["result"] = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "client cancelled"}],
                    "request_id": "client-active-1",
                    "stream": True,
                },
                timeout=30,
            )

        thread_first = threading.Thread(target=run_first, daemon=True)
        thread_first.start()
        for _ in range(150):
            load = json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]
            if load["active"] == "client-active-1":
                break
            time.sleep(0.02)
        self.assertEqual(load["active"], "client-active-1")

        # Reusing the active client id falls back to a generated id instead of
        # overwriting or rejecting the queued request.
        second = {}

        def run_second():
            second["result"] = request(
                server.port,
                "/v1/chat/completions",
                "POST",
                {
                    "messages": [{"role": "user", "content": "duplicate id"}],
                    "request_id": "client-active-1",
                },
                timeout=30,
            )

        thread_second = threading.Thread(target=run_second, daemon=True)
        thread_second.start()
        queued_id = ""
        for _ in range(100):
            load = json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]
            if load["queued"]:
                queued_id = load["queued"][0]
                break
            time.sleep(0.02)
        self.assertTrue(queued_id.startswith("chatcmpl-"))
        self.assertNotEqual(queued_id, "client-active-1")

        status, _, body = request(
            server.port, "/v1/offgrid/chat/cancel", "POST", {"id": queued_id}
        )
        self.assertEqual(status, 200, body)
        thread_second.join(timeout=5)
        self.assertFalse(thread_second.is_alive())
        self.assertEqual(second["result"][0], 409)

        status, _, body = request(
            server.port,
            "/v1/offgrid/chat/cancel",
            "POST",
            {"id": "client-active-1"},
        )
        self.assertEqual(status, 200, body)
        runner.release.set()
        thread_first.join(timeout=5)
        self.assertFalse(thread_first.is_alive())
        self.assertEqual(first["result"][0], 200)
        self.assertEqual(
            first["result"][1].get("x-offgrid-request-id"), "client-active-1"
        )
        self.assertIn(b"chat request was cancelled", first["result"][2])
        for _ in range(100):
            load = json.loads(request(server.port, "/v1/offgrid/guard")[2])["load"]
            if load["active"] is None:
                break
            time.sleep(0.02)
        self.assertIsNone(load["active"])

    def test_guard_status_reports_pause_marker_and_cooldown(self):
        env = {
            "OFFGRID_CHAT_QUEUE_LIMIT": "2",
            "OFFGRID_CHAT_COOLDOWN_SECONDS": "1.5",
            "OFFGRID_CHAT_HEAVY_SECONDS": "0",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            server = self.start()
        status, _, body = request(
            server.port,
            "/v1/chat/completions",
            "POST",
            {"messages": [{"role": "user", "content": "heavy enough"}]},
        )
        self.assertEqual(status, 200, body)
        guard = json.loads(request(server.port, "/v1/offgrid/guard")[2])
        self.assertGreater(guard["load"]["cooldown_remaining"], 0)
        self.assertFalse(guard["paused_marker"])
        pause = self.root / ".offgrid" / "battery-pause"
        pause.write_text("battery 12% < 25%\n", encoding="utf-8")
        guard = json.loads(request(server.port, "/v1/offgrid/guard")[2])
        self.assertTrue(guard["paused_marker"])
        self.assertIn("last_event", guard)


@unittest.skipUnless(shutil.which("openssl"), "HTTPS tests need openssl")
class TlsTests(HubFeatureTestBase):
    def test_https_wraps_server_marks_cookie_secure_and_reports_fingerprint(self):
        server = self.start(api_key="secret", https=True)
        context = ssl._create_unverified_context()
        self.assertTrue(server.uses_https)
        self.assertIsNotNone(server.tls)
        self.assertTrue(server.url.startswith("https://127.0.0.1:"))

        status, headers, body = request(
            server.port,
            "/v1/offgrid/session",
            "POST",
            {"key": "secret"},
            context=context,
        )
        self.assertEqual(status, 200, body)
        set_cookie = headers.get("set-cookie", "")
        self.assertIn("Secure", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        cookie = set_cookie.split(";", 1)[0]

        status, _, body = request(
            server.port, "/v1/offgrid/tls", context=context
        )
        self.assertEqual(status, 401, body)
        status, _, body = request(
            server.port,
            "/v1/offgrid/tls",
            headers={"Cookie": cookie},
            context=context,
        )
        self.assertEqual(status, 200, body)
        info = json.loads(body)
        self.assertTrue(info["enabled"])
        self.assertEqual(info["scheme"], "https")
        self.assertRegex(info["fingerprint"], r"^[0-9A-F]{2}(:[0-9A-F]{2})+$")
        self.assertIn("HTTPS protects", info["guidance"])
        self.assertEqual(info["fingerprint"], server.tls.fingerprint)
        self.assertNotIn("studio.key", body.decode("utf-8"))

        status, _, body = request(
            server.port,
            "/v1/offgrid/session",
            headers={"Cookie": cookie},
            context=context,
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["authenticated"])
        # Session renewal over HTTPS stays Secure.
        self.assertIn("Secure", request(
            server.port,
            "/v1/offgrid/session",
            headers={"Cookie": cookie},
            context=context,
        )[1].get("set-cookie", ""))

        tls_dir = self.root / ".offgrid" / "studio-tls"
        self.assertTrue((tls_dir / "studio.crt").is_file())
        self.assertTrue((tls_dir / "studio.key").is_file())
        key_text = (tls_dir / "studio.key").read_text(encoding="utf-8")
        self.assertIn("PRIVATE KEY", key_text)
        self.assertNotIn(key_text.strip(), body.decode("utf-8"))

    def test_plain_http_reports_https_off(self):
        server = self.start()
        status, _, body = request(server.port, "/v1/offgrid/tls")
        self.assertEqual(status, 200, body)
        info = json.loads(body)
        self.assertFalse(info["enabled"])
        self.assertEqual(info["fingerprint"], "")
        self.assertFalse(server.uses_https)

    def test_tls_failure_is_a_readable_start_error(self):
        with mock.patch(
            "offgrid.studio.ensure_studio_certificate",
            side_effect=StudioTlsError("openssl is not installed"),
        ):
            with self.assertRaises(OSError) as raised:
                StudioServer("127.0.0.1", 0, self.runner, https=True)
        self.assertIn("Studio HTTPS could not start", str(raised.exception))
        self.assertIn("openssl is not installed", str(raised.exception))


class FleetIntegrationTests(HubFeatureTestBase):
    def test_fleet_status_reports_mac_and_live_registry_is_reloaded(self):
        config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
            fleet=True,
        )
        Fleet(config).add("desk", "http://127.0.0.1:9", token="shared", mac="AA:BB:CC:DD:EE:FF")
        runner = StudioChatRunner(config, Workspace(str(self.root)))
        with mock.patch("offgrid.fleet.Fleet.ping", return_value=False):
            status = runner.fleet_status()
            self.assertEqual(status["peers"][0]["mac"], "aa:bb:cc:dd:ee:ff")
            self.assertTrue(status["peers"][0]["can_wake"])
            later = Fleet(config).load()
            later.add("late", "http://127.0.0.1:10")
            status = runner.fleet_status()
            self.assertEqual(
                sorted(peer["name"] for peer in status["peers"]), ["desk", "late"]
            )
            info = runner.info()
            self.assertTrue(any("late" in warning for warning in info["warnings"]))

    def test_fleet_wake_route_and_errors(self):
        class WakeRunner(FakeRunner):
            def __init__(self, root):
                super().__init__(root)
                self.woken = []

            def wake_peer(self, name):
                if name == "missing":
                    raise StudioError("no peer named 'missing' is registered")
                self.woken.append(name)
                return {"ok": True, "name": name, "target": "255.255.255.255", "port": 9}

        runner = WakeRunner(self.root)
        server = self.start(runner=runner)
        status, _, body = request(
            server.port,
            "/v1/offgrid/fleet/wake",
            "POST",
            {"name": "desk"},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(runner.woken, ["desk"])

        status, _, body = request(
            server.port,
            "/v1/offgrid/fleet/wake",
            "POST",
            {"name": "missing"},
        )
        self.assertEqual(status, 400, body)
        self.assertIn("no peer named", json.loads(body)["error"]["message"])

        status, _, body = request(
            server.port, "/v1/offgrid/fleet/wake", "POST", {}
        )
        self.assertEqual(status, 400, body)

    def test_real_chat_runner_wake_peer_uses_fleet_mac(self):
        config = Config(
            workspace=str(self.root),
            color=False,
            verbose=0,
            command_policy="deny",
            fleet=True,
        )
        fleet = Fleet(config).load()
        fleet.add("desk", "http://127.0.0.1:9", token="shared", mac="AA:BB:CC:DD:EE:FF")
        runner = StudioChatRunner(config, Workspace(str(self.root)))
        report = {
            "ok": True,
            "mac": "aa:bb:cc:dd:ee:ff",
            "target": "255.255.255.255",
            "port": 9,
        }
        with mock.patch("offgrid.wake_on_lan.wake", return_value=report) as wake:
            result = runner.wake_peer("desk")
        self.assertTrue(result["ok"])
        self.assertEqual(result["name"], "desk")
        self.assertEqual(wake.call_args.args[0], "aa:bb:cc:dd:ee:ff")

        config.fleet = False
        with self.assertRaises(StudioError):
            runner.wake_peer("desk")


if __name__ == "__main__":
    unittest.main()
