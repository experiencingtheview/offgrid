"""Tests for the tool library ledger (offgrid.field_tool_ledger)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from offgrid import field_tool_ledger
from offgrid.field_log import recent
from offgrid.field_tool_ledger import ToolLedger, ToolLedgerError


def _cli(argv, root):
    parser = argparse.ArgumentParser(prog="offgrid")
    sub = parser.add_subparsers(dest="command")
    tools = sub.add_parser("tools")
    field_tool_ledger.add_arguments(tools)
    args = parser.parse_args(["tools"] + list(argv) + ["--workspace", str(root)])
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_tool_ledger.handle_cli(args)
    return code, out.getvalue()


def _photo(path: Path, payload: bytes = b"\x89PNG\r\n\x1a\n" + b"0" * 40) -> Path:
    path.write_bytes(payload)
    return path


class ToolLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "rig-a"
        self.root.mkdir()
        self.ledger = ToolLedger(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_lend_return_and_status(self) -> None:
        tool = self.ledger.add("Cordless drill", category="power tools", notes="18V, two batteries")
        self.assertEqual(tool["status"], "available")
        self.assertTrue(tool["id"])
        self.assertEqual(self.ledger.status()["available"], 1)
        lent = self.ledger.lend(tool["id"], "Sam", due_date="2026-12-24", note="for the fence")
        self.assertEqual(lent["status"], "borrowed")
        self.assertEqual(lent["borrower"], "Sam")
        self.assertEqual(lent["due_date"], "2026-12-24")
        self.assertTrue(lent["lent_at"])
        self.assertEqual(self.ledger.status()["borrowed"], 1)
        with self.assertRaises(ToolLedgerError):
            self.ledger.lend(tool["id"], "Alex", due_date="2026-12-30")
        with self.assertRaises(ToolLedgerError):
            self.ledger.lend(tool["id"], "Alex", due_date="tomorrow")
        with self.assertRaises(ToolLedgerError):
            self.ledger.lend(tool["id"], "  ", due_date="")
        returned = self.ledger.return_tool(tool["id"], note="clean")
        self.assertEqual(returned["status"], "available")
        self.assertEqual(returned["borrower"], "")
        self.assertEqual(self.ledger.status()["available"], 1)
        self.assertEqual(self.ledger.status()["borrowed"], 0)
        titles = [entry["title"] for entry in recent(self.root, 20)]
        self.assertIn("Added a tool to the ledger", titles)
        self.assertIn("Lent a tool", titles)
        self.assertIn("Tool returned", titles)
        with self.assertRaises(ToolLedgerError):
            self.ledger.return_tool(tool["id"])
        with self.assertRaises(ToolLedgerError):
            self.ledger.show("not-a-tool")

    def test_duplicate_names_need_an_id(self) -> None:
        first = self.ledger.add("Wrench")
        second = self.ledger.add("Wrench")
        self.assertNotEqual(first["id"], second["id"])
        with self.assertRaises(ToolLedgerError):
            self.ledger.lend("wrench", "Sam")
        self.assertEqual(self.ledger.lend(first["id"], "Sam")["id"], first["id"])

    def test_overdue_uses_due_date_and_due_today_is_not_overdue(self) -> None:
        ladder = self.ledger.add("Ladder", category="access")
        saw = self.ledger.add("Saw", category="wood")
        level = self.ledger.add("Level", category="layout")
        self.ledger.lend(ladder["id"], "Sam", due_date="2026-12-20")
        self.ledger.lend(saw["id"], "Alex", due_date="2026-12-21")
        self.ledger.lend(level["id"], "Jo", due_date="2026-12-22")
        overdue = self.ledger.overdue(today="2026-12-21")
        self.assertEqual([tool["name"] for tool in overdue], ["Ladder"])
        fixed = ToolLedger(
            self.root, clock=lambda: datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp()
        )
        self.assertEqual(fixed.status()["overdue"], 1)
        # A returned tool is never overdue.
        self.ledger.return_tool(ladder["id"])
        self.assertEqual(self.ledger.overdue(today="2026-12-21"), [])
        # A tool without a due date is not overdue.
        self.ledger.add("Tarp")
        self.ledger.lend("Tarp", "Sam")
        self.assertEqual(self.ledger.overdue(today="2026-12-21"), [])
        self.assertEqual(
            [tool["name"] for tool in self.ledger.overdue(today="2026-12-23")],
            ["Saw", "Level"],
        )

    def test_condition_photo_is_copied_hashed_and_original_kept(self) -> None:
        tool = self.ledger.add("Circular saw")
        source = _photo(self.base / "saw.png")
        original = source.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        updated = self.ledger.add_condition(tool["id"], note="blade guard cracked", photo=source)
        self.assertEqual(len(updated["condition_events"]), 1)
        photo = updated["condition_events"][0]["photo"]
        self.assertEqual(photo["sha256"], digest)
        self.assertEqual(photo["bytes"], len(original))
        self.assertEqual(photo["name"], "saw.png")
        saved = self.root / photo["path"]
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), original)
        self.assertTrue(source.is_file())
        self.assertEqual(source.read_bytes(), original)
        # A return can also carry a condition photo.
        self.ledger.lend(tool["id"], "Sam", due_date="2026-12-24")
        back = self.ledger.return_tool(tool["id"], note="returned", photo=source)
        self.assertEqual(back["condition_events"][-1]["type"], "returned")
        self.assertIn("photo", back["condition_events"][-1])
        with self.assertRaises(ToolLedgerError):
            self.ledger.add_condition(tool["id"])

    def test_bad_or_link_photos_are_rejected(self) -> None:
        tool = self.ledger.add("Sander")
        with self.assertRaises(ToolLedgerError):
            self.ledger.add_condition(tool["id"], photo=self.base / "missing.png")
        empty = self.base / "empty.png"
        empty.write_bytes(b"")
        with self.assertRaises(ToolLedgerError):
            self.ledger.add_condition(tool["id"], photo=empty)
        wrong_type = self.base / "photo.txt"
        wrong_type.write_text("not a photo", encoding="utf-8")
        with self.assertRaises(ToolLedgerError):
            self.ledger.add_condition(tool["id"], photo=wrong_type)
        target = _photo(self.base / "real.png")
        link = self.base / "link.png"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(ToolLedgerError):
            self.ledger.add_condition(tool["id"], photo=link)

    def test_state_path_link_is_rejected(self) -> None:
        outside = self.base / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        folder = self.root / ".offgrid" / "field"
        folder.mkdir(parents=True)
        link = folder / "tools.json"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(ToolLedgerError):
            self.ledger.add("Drill")
        self.assertEqual(outside.read_text(encoding="utf-8"), "{}")

    def test_mesh_send_needs_consent_and_writes_nothing_without_it(self) -> None:
        self.ledger.add("Axe", category="camp")
        radio = self.base / "radio.jsonl"
        with self.assertRaises(ToolLedgerError):
            self.ledger.mesh_send(radio)
        with self.assertRaises(ToolLedgerError):
            self.ledger.mesh_send(radio, consent=False)
        self.assertFalse(radio.exists())
        result = self.ledger.mesh_send(radio, consent=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["sent"], 1)
        lines = [line for line in radio.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        envelope = json.loads(lines[0])
        self.assertEqual(envelope["type"], "offgrid-tool-ledger/1")
        self.assertEqual(envelope["version"], 1)
        self.assertEqual(envelope["tools"][0]["name"], "Axe")
        decisions = [entry for entry in recent(self.root, 20) if entry["category"] == "decision"]
        self.assertEqual(decisions[0]["title"], "Shared tool ledger over the mesh radio")

    def test_mesh_receive_adds_new_skips_duplicates_and_keeps_local_edits(self) -> None:
        self.ledger.add("Axe", category="camp")
        radio = self.base / "radio.jsonl"
        self.ledger.mesh_send(radio, consent=True)
        other_root = self.base / "rig-b"
        other_root.mkdir()
        other = ToolLedger(other_root)
        first = other.mesh_receive(radio)
        self.assertEqual(first, {"received": 1, "added": 1, "skipped": 0})
        self.assertEqual(other.list()[0]["name"], "Axe")
        # Local changes in rig B are not overwritten by a repeat receive.
        axe = other.list()[0]
        other.add_condition(axe["id"], note="handle wrapped")
        before = other.show(axe["id"])
        second = other.mesh_receive(radio)
        self.assertEqual(second, {"received": 1, "added": 0, "skipped": 1})
        after = other.show(axe["id"])
        self.assertEqual(after["condition_events"], before["condition_events"])
        # Another rig's tool is added next to the existing one.
        extra_root = self.base / "rig-c"
        extra_root.mkdir()
        extra = ToolLedger(extra_root)
        extra.add("Shovel")
        extra.mesh_send(radio, consent=True)
        third = other.mesh_receive(radio)
        self.assertEqual(third["received"], 2)
        self.assertEqual(third["added"], 1)
        self.assertEqual(third["skipped"], 1)
        self.assertEqual(sorted(tool["name"] for tool in other.list()), ["Axe", "Shovel"])

    def test_mesh_receive_ignores_other_messages_and_bad_fields(self) -> None:
        radio = self.base / "radio.jsonl"
        radio.write_text(
            "\n".join(
                [
                    json.dumps({"type": "some-other-tool", "version": 1}),
                    json.dumps(
                        {
                            "type": "offgrid-tool-ledger/1",
                            "version": 1,
                            "tools": [
                                {"id": "not-hex", "name": "Bad"},
                                {"id": "abcdef1234", "name": "Good", "status": "borrowed", "borrower": "Sam"},
                            ],
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        result = self.ledger.mesh_receive(radio)
        self.assertEqual(result, {"received": 1, "added": 1, "skipped": 1})
        self.assertEqual(self.ledger.list()[0]["name"], "Good")
        self.assertEqual(self.ledger.mesh_receive(self.base / "missing.jsonl")["added"], 0)

    def test_format_output_is_plain(self) -> None:
        tool = self.ledger.add("Bolt cutters")
        self.ledger.lend(tool["id"], "Sam", due_date="2026-12-24")
        text = field_tool_ledger.format_tool(self.ledger.show(tool["id"]))
        self.assertIn("Bolt cutters", text)
        self.assertIn("lent to Sam", text)
        self.assertIn("2026-12-24", text)
        self.assertIn("No tools are saved yet", field_tool_ledger.format_list([]))
        self.assertIn("1 total", field_tool_ledger.format_status(self.ledger.status()))

    def test_cli_json_flow_and_mesh_consent_refusal(self) -> None:
        code, out = _cli(["add", "Chainsaw", "--category", "wood", "--json"], self.root)
        self.assertEqual(code, 0, out)
        tool = json.loads(out)
        ident = tool["id"]
        # Keep the CLI overdue check correct on any run date.
        due = (date.today() + timedelta(days=7)).isoformat()
        code, out = _cli(["lend", ident, "--to", "Sam", "--due", due, "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["borrower"], "Sam")
        photo = _photo(self.base / "chain.png")
        code, out = _cli(["condition", ident, "--note", "chain loose", "--photo", str(photo), "--json"], self.root)
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["condition_events"][-1]["photo"]["name"], "chain.png")
        code, out = _cli(["overdue", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 0)
        code, out = _cli(["list", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["count"], 1)
        code, out = _cli(["status", "--json"], self.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["borrowed"], 1)
        radio = self.base / "cli-radio.jsonl"
        code, out = _cli(["mesh", "--direction", "send", "--file", str(radio)], self.root)
        self.assertEqual(code, 1)
        self.assertIn("consent", out.lower())
        self.assertFalse(radio.exists())
        code, out = _cli(
            ["mesh", "--direction", "send", "--file", str(radio), "--consent", "--json"],
            self.root,
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["sent"], 1)
        code, out = _cli(["add", "", "--json"], self.root)
        self.assertEqual(code, 2)
        self.assertIn("error", json.loads(out))


if __name__ == "__main__":
    unittest.main()
