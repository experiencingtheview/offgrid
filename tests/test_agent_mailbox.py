"""Tests for the offline agent mailbox, owner grants, store-and-forward and audit."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli
from offgrid.agent_mailbox import (
    AgentMailbox,
    LanSpoolTransport,
    MailboxError,
    MailboxRefused,
    MeshtasticSpoolTransport,
    append_audit,
    verify_audit_log,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class AgentMailboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.clock = FakeClock()
        self.lan = LanSpoolTransport(self.root / "shared-lan.jsonl")
        self.mesh = MeshtasticSpoolTransport(self.root / "shared-mesh.jsonl")
        self.alice_box = AgentMailbox(
            self.root / "alice",
            clock=self.clock,
            transports={"lan": self.lan, "meshtastic": self.mesh},
        )
        self.bob_box = AgentMailbox(
            self.root / "bob",
            clock=self.clock,
            transports={"lan": self.lan, "meshtastic": self.mesh},
        )
        self.alice_box.configure("Alice phone", tier="phone")
        self.bob_box.configure("Bob hub", tier="hub")
        self.alice_box.add_agent("alice", label="Scout")
        self.bob_box.add_agent("bob", label="Helper")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _grant(self, *, scopes="send,receive", channels="lan,meshtastic", consent=True):
        primary = self.alice_box.grant(
            "alice",
            "bob",
            scopes=scopes,
            channels=channels,
            consent=consent,
        )["grant"]
        if consent:
            # The receiving node has its own default-off owner policy.
            self.bob_box.grant(
                "alice",
                "bob",
                scopes=scopes,
                channels=channels,
                consent=True,
            )
        return primary

    def _revoke_both(self, ref, **kwargs):
        results = []
        for box in (self.alice_box, self.bob_box):
            try:
                results.append(box.revoke_grant(ref, **kwargs))
            except MailboxError:
                pass
        return results

    def test_default_off_requires_explicit_grant_and_revocation_blocks_mail(self) -> None:
        with self.assertRaises(MailboxRefused) as caught:
            self.alice_box.send("alice", "bob", "Hello", "Body")
        self.assertIn("grant", str(caught.exception).lower())
        self.assertEqual(self.alice_box.list_grants(), [])
        with self.assertRaises(MailboxRefused):
            self._grant(consent=False)

        grant = self._grant()
        self.assertEqual(grant["from"], "alice")
        self.assertEqual(grant["to"], "bob")
        self.assertEqual(grant["scopes"], ["send", "receive"])
        sent = self.alice_box.send("alice", "bob", "Hello", "Body")
        self.assertTrue(sent["sent"])
        self.assertFalse(sent["queued"])
        message_id = sent["message"]["id"]
        delivered = self.bob_box.receive(channel="lan")
        self.assertEqual(len(delivered["accepted"]), 1)
        self.assertEqual(delivered["accepted"][0]["body"], "Body")
        self.assertEqual(self.bob_box.inbox()[0]["id"], message_id)
        duplicate = self.bob_box.receive(channel="lan")
        self.assertEqual(duplicate["duplicates"], 1)

        # A grant can be revoked by id and stops new sends.
        result = self._revoke_both(grant["id"], reason="done")
        self.assertEqual(result[0]["revoked"], [grant["id"]])
        with self.assertRaises(MailboxRefused):
            self.alice_box.send("alice", "bob", "After", "No")
        self.assertEqual(self.alice_box.list_grants(), [])
        self.assertEqual(len(self.alice_box.list_grants(include_revoked=True)), 1)

        # Revoking after a message is on the spool refuses later receipt.
        second = self._grant()
        self.assertTrue(self.alice_box.send("alice", "bob", "Later", "Spooled")["sent"])
        self._revoke_both(second["id"])
        refused = self.bob_box.receive(channel="lan")
        self.assertEqual(refused["refused"], 1)
        self.assertEqual(refused["accepted"], [])
        self.assertEqual(len(self.bob_box.inbox()), 1)

        # Revoking blocks a queued message and keeps it visible as blocked.
        fourth = self._grant()
        self.lan.available = False
        queued = self.alice_box.send("alice", "bob", "Queued", "Still here")
        self.assertTrue(queued["queued"])
        blocked = self.alice_box.revoke_grant(fourth["id"])
        self.assertEqual(blocked["blocked_queued"], 1)
        self._revoke_both(fourth["id"])
        self.lan.available = True
        flushed = self.alice_box.flush(channel="lan")
        self.assertEqual(flushed["sent"], 0)
        self.assertEqual(flushed["queued_remaining"], 0)
        blocked_row = [row for row in self.alice_box.outbox() if row["status"] == "blocked_revoked"]
        self.assertEqual(len(blocked_row), 1)
        self.assertEqual(blocked_row[0]["id"], queued["message"]["id"])
        self.assertEqual(self.bob_box.receive(channel="lan")["accepted"], [])

    def test_offline_delivery_on_lan_and_meshtastic(self) -> None:
        self._grant()
        self.lan.available = False
        self.mesh.available = False
        first = self.alice_box.send("alice", "bob", "LAN", "Saved for LAN", channel="lan")
        second = self.alice_box.send(
            "alice", "bob", "Meshtastic", "Saved for mesh", channel="meshtastic"
        )
        self.assertTrue(first["queued"] and second["queued"])
        status = self.alice_box.status()
        self.assertEqual(status["outbox"]["queued"], 2)

        # LAN returns first. Only the LAN message moves.
        self.lan.available = True
        flushed = self.alice_box.flush(channel="lan")
        self.assertEqual(flushed["sent"], 1)
        self.assertEqual(flushed["queued_remaining"], 1)
        lan_received = self.bob_box.receive(channel="lan")
        self.assertEqual(len(lan_received["accepted"]), 1)
        self.assertEqual(lan_received["accepted"][0]["subject"], "LAN")
        self.assertEqual(self.bob_box.receive(channel="meshtastic")["accepted"], [])

        # Meshtastic returns later and the queued message is delivered.
        self.mesh.available = True
        flushed_mesh = self.alice_box.flush(channel="meshtastic")
        self.assertEqual(flushed_mesh["sent"], 1)
        self.assertEqual(flushed_mesh["queued_remaining"], 0)
        mesh_received = self.bob_box.receive(channel="meshtastic")
        self.assertEqual(len(mesh_received["accepted"]), 1)
        self.assertEqual(mesh_received["accepted"][0]["subject"], "Meshtastic")
        self.assertEqual(mesh_received["accepted"][0]["channel"], "meshtastic")

        # Replayed spool lines are ignored and bodies stay intact.
        again = self.bob_box.receive()
        self.assertEqual(again["accepted"], [])
        self.assertGreaterEqual(again["duplicates"], 2)
        self.assertEqual(len(self.bob_box.inbox()), 2)

    def test_tier_hand_up_and_down_need_handoff_scope_and_respect_limits(self) -> None:
        base = self._grant(scopes="send,receive")
        self.lan.available = False
        queued = self.alice_box.send("alice", "bob", "Move", "Up and down", channel="lan")
        message_id = queued["message"]["id"]
        self.assertEqual(queued["message"]["tier"], "phone")

        with self.assertRaises(MailboxRefused) as caught:
            self.alice_box.hand_up(message_id)
        self.assertIn("handoff", str(caught.exception).lower())
        self.assertEqual(self.alice_box.outbox()[0]["tier"], "phone")
        self.assertEqual(base["scopes"], ["send", "receive"])

        handoff_grant = self._grant(scopes="send,receive,handoff")
        up = self.alice_box.hand_up(message_id)
        self.assertEqual(up["message"]["tier"], "hub")
        self.assertEqual(up["message"]["handoffs"][0]["direction"], "up")
        self.assertEqual(up["message"]["handoffs"][0]["from_tier"], "phone")
        self.assertEqual(up["message"]["handoffs"][0]["to_tier"], "hub")
        up_again = self.alice_box.hand_up(message_id)
        self.assertEqual(up_again["message"]["tier"], "server")
        with self.assertRaises(MailboxRefused):
            self.alice_box.hand_up(message_id)  # already at the top tier
        down = self.alice_box.hand_down(message_id, to_tier="phone")
        self.assertEqual(down["message"]["tier"], "phone")
        self.assertEqual(len(down["message"]["handoffs"]), 3)
        with self.assertRaises(MailboxRefused):
            self.alice_box.hand_down(message_id)
        with self.assertRaises(MailboxRefused):
            self.alice_box.hand_up(message_id, to_tier="phone")
        with self.assertRaises(MailboxRefused):
            self.alice_box.hand_down(message_id, to_tier="server")

        # The queued message can still be flushed after handoff while the grant is active.
        self.assertEqual(handoff_grant["scopes"], ["send", "receive", "handoff"])
        self.lan.available = True
        self.assertEqual(self.alice_box.flush(channel="lan")["sent"], 1)
        received = self.bob_box.receive(channel="lan")
        self.assertEqual(len(received["accepted"]), 1)
        self.assertEqual(received["accepted"][0]["id"], message_id)
        self.assertEqual(len(received["accepted"][0]["handoffs"]), 3)

    def test_audit_log_is_complete_and_hash_chained(self) -> None:
        self._grant(scopes="send,receive,handoff")
        self.lan.available = False
        first = self.alice_box.send("alice", "bob", "Audit", "Queued mail")
        message_id = first["message"]["id"]
        self.alice_box.hand_up(message_id)
        self.lan.available = True
        self.alice_box.flush(channel="lan")
        self.bob_box.receive(channel="lan")
        self._revoke_both("alice", to_agent="bob")
        with self.assertRaises(MailboxRefused):
            self.alice_box.send("alice", "bob", "No", "Refused")
        with self.assertRaises(MailboxError):
            self.alice_box.grant("alice", "bob", scopes="send", consent=False)

        entries = self.alice_box.audit_entries()
        actions = [row["action"] for row in entries]
        for expected in (
            "node_configured",
            "agent_added",
            "grant_created",
            "message_queued",
            "tier_handed_up",
            "message_sent",
            "flush_completed",
            "grant_revoked",
            "send_refused",
            "grant_refused",
        ):
            self.assertIn(expected, actions, expected)
        self.assertIn("message_delivered", [row["action"] for row in self.bob_box.audit_entries()])
        self.assertEqual([row["seq"] for row in entries], list(range(1, len(entries) + 1)))
        for index, row in enumerate(entries):
            expected_prev = "0" * 64 if index == 0 else entries[index - 1]["hash"]
            self.assertEqual(row["prev_hash"], expected_prev)
            self.assertEqual(len(row["hash"]), 64)
        report = verify_audit_log(self.alice_box.root)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["entries"], len(entries))

        # Tampering with one entry is detected at its exact position.
        audit_path = self.alice_box.root / ".offgrid" / "mailbox" / "audit.jsonl"
        lines = audit_path.read_text(encoding="utf-8").splitlines()
        tampered = json.loads(lines[1])
        tampered["detail"] = "changed after the fact"
        lines[1] = json.dumps(tampered)
        audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        broken = verify_audit_log(self.alice_box.root)
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["first_bad"], 2)
        self.assertFalse(self.alice_box.verify_audit()["ok"])
        with self.assertRaises(MailboxError):
            append_audit(self.alice_box.root, "after_tamper", detail="must refuse")

    def test_revoking_handoff_grant_keeps_active_send_mail_queued(self) -> None:
        send_grant = self._grant(scopes="send,receive")
        handoff = self._grant(scopes="send,receive,handoff")
        self.lan.available = False
        queued = self.alice_box.send("alice", "bob", "Keep", "Still sendable", channel="lan")
        self.assertTrue(queued["queued"])
        assert handoff["id"] != send_grant["id"]
        result = self.alice_box.revoke_grant(handoff["id"])
        self.assertEqual(result["blocked_queued"], 0)
        self.assertEqual(self.alice_box.outbox()[0]["status"], "queued")
        self.lan.available = True
        self.assertEqual(self.alice_box.flush(channel="lan")["sent"], 1)
        received = self.bob_box.receive(channel="lan")
        self.assertEqual(len(received["accepted"]), 1)
        self.assertEqual(received["accepted"][0]["body"], "Still sendable")

    def test_single_side_receive_revocation_refuses_spooled_mail(self) -> None:
        self._grant()
        self.assertTrue(self.alice_box.send("alice", "bob", "Spooled", "Body")["sent"])
        bob_grant = self.bob_box.list_grants()[0]
        self.bob_box.revoke_grant(bob_grant["id"], reason="receiver revoked")
        refused = self.bob_box.receive(channel="lan")
        self.assertEqual(refused["refused"], 1)
        self.assertEqual(refused["accepted"], [])
        self.assertEqual(self.bob_box.inbox(), [])

    def test_audit_failure_rolls_back_state_and_audit(self) -> None:
        self._grant()
        before_status = self.alice_box.status()
        before_audit = self.alice_box.audit_entries()
        with mock.patch("offgrid.agent_mailbox.append_private_text", side_effect=OSError("disk full")):
            with self.assertRaises(MailboxError):
                self.alice_box.send("alice", "bob", "Fail", "No partial state")
        after_status = self.alice_box.status()
        self.assertEqual(after_status["outbox"]["total"], before_status["outbox"]["total"])
        self.assertEqual(after_status["inbox"], before_status["inbox"])
        self.assertEqual(len(self.alice_box.outbox()), 0)
        self.assertEqual(self.alice_box.audit_entries(), before_audit)
        self.assertTrue(self.alice_box.verify_audit()["ok"])

    def test_spool_paths_must_be_local_and_allow_shared_spool_outside_root(self) -> None:
        shared = self.root / "outside-shared-lan.jsonl"
        node = self.root / "node-a"
        box = AgentMailbox(node, lan_path=str(shared))
        self.assertEqual(box.transports["lan"].path, shared.resolve())
        self.assertFalse(str(box.transports["lan"].path).startswith(str(node.resolve())))

        for bad in ("", "   ", "http://example.com/lan.jsonl", "https://example.com/spool", "lan\x00.jsonl"):
            with self.assertRaises(MailboxError):
                AgentMailbox(node, lan_path=bad)
            with self.assertRaises(MailboxError):
                AgentMailbox(node, meshtastic_path=bad)

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                cli.main(["mailbox", "status", "--workspace", str(node), "--lan-path", ""]),
                2,
            )
            self.assertEqual(cli.main(["mailbox", "status", "--workspace", str(node)]), 0)

        link = self.root / "link-spool.jsonl"
        try:
            link.symlink_to(shared)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            with self.assertRaises(MailboxError):
                AgentMailbox(node, lan_path=str(link))

        outside = Path(os.path.abspath(os.sep)) / "offgrid-outside-spool.jsonl"
        with self.assertRaises(MailboxError):
            AgentMailbox(node, lan_path=str(outside))
        with self.assertRaises(MailboxError):
            AgentMailbox(outside)

    def test_two_processes_send_to_shared_spool_without_losing_messages(self) -> None:
        script = """
import sys
import time
from pathlib import Path
from offgrid.agent_mailbox import AgentMailbox

workspace, spool, count, go, channel, node, ready = sys.argv[1:8]
if channel == "lan":
    box = AgentMailbox(Path(workspace), lan_path=spool)
else:
    box = AgentMailbox(Path(workspace), meshtastic_path=spool)
box.configure(node, tier="phone")
box.add_agent("alice")
box.grant("alice", "bob", channels=channel, scopes="send", consent=True)
Path(ready).write_text("ready", encoding="utf-8")
deadline = time.time() + 30
while not Path(go).exists():
    if time.time() > deadline:
        raise SystemExit("timed out waiting for start file")
    time.sleep(0.005)
for index in range(int(count)):
    result = box.send(
        "alice", "bob", f"Subject {index}", f"Body {node} {index}", channel=channel
    )
    if not result.get("sent"):
        raise SystemExit(f"send was not accepted: {result!r}")
"""
        count = 20
        for channel in ("lan", "meshtastic"):
            spool = self.root / f"concurrent-{channel}.jsonl"
            go = self.root / f"go-{channel}.txt"
            nodes = (f"node-a-{channel}", f"node-b-{channel}")
            ready_files = [self.root / f"ready-{node}.txt" for node in nodes]
            procs = []
            try:
                for node, ready in zip(nodes, ready_files):
                    workspace = self.root / f"workspace-{node}"
                    procs.append(
                        subprocess.Popen(
                            [
                                sys.executable, "-c", script, str(workspace), str(spool),
                                str(count), str(go), channel, node, str(ready),
                            ],
                            cwd=str(REPO_ROOT),
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True,
                        )
                    )
                deadline = time.time() + 30
                while not all(item.exists() for item in ready_files):
                    if time.time() > deadline:
                        self.fail(f"{channel} sender processes did not become ready")
                    time.sleep(0.01)
                go.write_text("go", encoding="utf-8")
                outputs = [proc.communicate(timeout=60) for proc in procs]
                for proc, (out, err) in zip(procs, outputs):
                    self.assertEqual(
                        proc.returncode, 0, f"{channel} sender failed: {out}\n{err}"
                    )
            finally:
                for proc in procs:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()

            transport = (
                LanSpoolTransport(spool)
                if channel == "lan"
                else MeshtasticSpoolTransport(spool)
            )
            envelopes = transport.receive()
            self.assertEqual(len(envelopes), count * 2)
            self.assertEqual(len({item["id"] for item in envelopes}), count * 2)
            expected = {
                f"Body {node} {index}"
                for node in nodes
                for index in range(count)
            }
            self.assertEqual({item["body"] for item in envelopes}, expected)
            lines = [line for line in spool.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), count * 2)

    def test_receive_waits_for_shared_spool_lock(self) -> None:
        spool = self.root / "locked-shared-lan.jsonl"
        transport = LanSpoolTransport(spool)
        transport.send({"id": "msg-1", "body": "Held"})
        results: list = []
        started = threading.Event()

        def read_spool() -> None:
            started.set()
            results.append(transport.receive())

        with transport._spool_lock():
            reader = threading.Thread(target=read_spool)
            reader.start()
            self.assertTrue(started.wait(5))
            time.sleep(0.2)
            self.assertTrue(reader.is_alive())
            self.assertEqual(results, [])
        reader.join(5)
        self.assertFalse(reader.is_alive())
        self.assertEqual(len(results), 1)
        self.assertEqual([item["id"] for item in results[0]], ["msg-1"])

    def test_cli_two_nodes_share_lan_spool_and_deliver_offline(self) -> None:
        shared = self.root / "cli-shared-lan.jsonl"
        sender_ws = self.root / "cli-sender"
        receiver_ws = self.root / "cli-receiver"

        def run(ws, *argv):
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(
                    [
                        "mailbox", *argv,
                        "--workspace", str(ws),
                        "--lan-path", str(shared),
                    ]
                )
            return code, out.getvalue()

        self.assertEqual(run(sender_ws, "configure", "Phone", "--tier", "phone")[0], 0)
        self.assertEqual(run(receiver_ws, "configure", "Hub", "--tier", "hub")[0], 0)
        self.assertEqual(run(sender_ws, "agent-add", "alice")[0], 0)
        self.assertEqual(run(receiver_ws, "agent-add", "bob")[0], 0)
        for ws in (sender_ws, receiver_ws):
            code, text = run(
                ws, "grant", "alice", "bob", "--channels", "lan",
                "--scopes", "send,receive", "--consent", "--json",
            )
            self.assertEqual(code, 0, text)
        code, text = run(
            sender_ws, "send", "alice", "bob", "--subject", "Two nodes",
            "--body", "Over the shared LAN spool", "--channel", "lan", "--json",
        )
        self.assertEqual(code, 0, text)
        self.assertTrue(json.loads(text)["sent"])
        self.assertFalse(json.loads(text)["queued"])
        code, text = run(receiver_ws, "receive", "--channel", "lan", "--json")
        self.assertEqual(code, 0, text)
        accepted = json.loads(text)["accepted"]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["body"], "Over the shared LAN spool")
        code, text = run(receiver_ws, "audit-verify", "--json")
        self.assertEqual(code, 0, text)
        self.assertTrue(json.loads(text)["ok"])

    def test_cli_registration_and_end_to_end_flow(self) -> None:
        self.assertIn("mailbox", cli.COMMANDS)
        self.assertIn("offgrid mailbox", cli.HELP)
        parser = cli.build_parser()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                parser.parse_args(["mailbox", "--help"])
            self.assertEqual(ctx.exception.code, 0)

        workspace = self.root / "cli-ws"
        out = io.StringIO()
        err = io.StringIO()

        def run(*argv):
            out.seek(0)
            out.truncate(0)
            err.seek(0)
            err.truncate(0)
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["mailbox", *argv, "--workspace", str(workspace)])
            return code, out.getvalue(), err.getvalue()

        code, _, _ = run("configure", "CLI node", "--tier", "phone")
        self.assertEqual(code, 0)
        self.assertEqual(run("agent-add", "alice", "--label", "Scout")[0], 0)
        self.assertEqual(run("agent-add", "bob")[0], 0)
        code, text, _ = run(
            "grant", "alice", "bob", "--channels", "lan", "--scopes", "send,receive,handoff",
            "--consent", "--json",
        )
        self.assertEqual(code, 0, text)
        grant = json.loads(text)["grant"]
        code, text, _ = run(
            "send", "alice", "bob", "--subject", "CLI", "--body", "Hello from CLI",
            "--channel", "lan", "--json",
        )
        self.assertEqual(code, 0, text)
        sent = json.loads(text)
        message_id = sent["message"]["id"]
        self.assertTrue(sent["sent"])
        code, text, _ = run("hand-up", message_id, "--json")
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(text)["message"]["tier"], "hub")
        code, text, _ = run("inbox", "--json")
        self.assertEqual(code, 0, text)
        self.assertEqual(len(json.loads(text)["inbox"]), 1)
        self.assertEqual(json.loads(text)["inbox"][0]["status"], "delivered")
        code, text, _ = run("outbox", "--json")
        self.assertEqual(code, 0, text)
        self.assertEqual(len(json.loads(text)["outbox"]), 0)
        code, text, _ = run("audit-verify", "--json")
        self.assertEqual(code, 0, text)
        self.assertTrue(json.loads(text)["ok"])
        code, _, _ = run("grant-revoke", grant["id"], "--json")
        self.assertEqual(code, 0)
        code, text, _ = run("send", "alice", "bob", "--body", "Blocked")
        self.assertEqual(code, 1)
        self.assertIn("Refused", text)
        code, text, _ = run("status", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["grants_active"], 0)

    def test_validation_and_no_network_code(self) -> None:
        with self.assertRaises(MailboxError):
            self.alice_box.configure("")
        with self.assertRaises(MailboxError):
            self.alice_box.configure("Node", tier="laptop")
        with self.assertRaises(MailboxError):
            self.alice_box.add_agent("Bad Agent")
        with self.assertRaises(MailboxError):
            self._grant(channels="wifi")
        with self.assertRaises(MailboxError):
            self._grant(scopes="admin")
        with self.assertRaises(MailboxError):
            self.alice_box.send("alice", "bob", "x", "body", channel="wifi")
        source = (REPO_ROOT / "offgrid" / "agent_mailbox.py").read_text(encoding="utf-8")
        for token in ("urllib.request", "http.client", "import socket", "requests.", "stripe"):
            self.assertNotIn(token, source)
        for phrase in ("offgrid mailbox", "default-off", "revocable", "store-and-forward", "hand-up", "audit"):
            self.assertIn(phrase, (REPO_ROOT / "docs" / "AGENT_MAILBOX.md").read_text(encoding="utf-8").lower())

    def test_audit_append_helper_without_state_is_valid(self) -> None:
        root = self.root / "helper"
        first = append_audit(root, "test_event", actor="owner", detail="one")
        second = append_audit(root, "test_event", actor="owner", detail="two")
        self.assertEqual(first["seq"], 1)
        self.assertEqual(second["seq"], 2)
        self.assertEqual(second["prev_hash"], first["hash"])
        self.assertTrue(verify_audit_log(root)["ok"])


if __name__ == "__main__":
    unittest.main()
