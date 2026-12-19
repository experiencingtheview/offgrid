import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import offgrid.hub_history as hub_history
from offgrid.hub_history import (
    HubHistoryError,
    HubHistoryStore,
    MAX_MESSAGE_CHARS,
    MAX_MESSAGES,
    MAX_TITLE_CHARS,
)
from offgrid.memory import MemoryStore


class HubHistoryConversationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = [1000.0]
        self.store = HubHistoryStore(self.root, clock=lambda: self.now[0])

    def test_create_list_get_update_delete_clear_round_trip(self):
        conversation = self.store.create_conversation(
            title="Phone setup",
            messages=[
                {"role": "user", "content": "  How do I pair the phone?\n"},
                {"role": "assistant", "content": "Open Studio and show the code."},
            ],
        )
        self.assertRegex(conversation["id"], r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
        self.assertEqual(conversation["title"], "Phone setup")
        self.assertEqual(conversation["created"], 1000.0)
        self.assertEqual(conversation["updated"], 1000.0)
        self.assertEqual(len(conversation["messages"]), 2)
        self.assertEqual(conversation["messages"][0]["role"], "user")
        self.assertEqual(conversation["messages"][0]["content"], "  How do I pair the phone?\n")
        self.assertRegex(conversation["messages"][0]["id"], r"^m_[0-9a-f]+$")

        summaries = self.store.list_conversations()
        self.assertEqual(len(summaries), 1)
        summary = summaries[0]
        self.assertEqual(
            set(summary),
            {"id", "title", "created", "updated", "message_count", "preview"},
        )
        self.assertEqual(summary["message_count"], 2)
        self.assertEqual(summary["preview"], "Open Studio and show the code.")

        loaded = self.store.get_conversation(conversation["id"])
        self.assertEqual(loaded, conversation)
        loaded["messages"].append({"id": "x", "role": "user", "content": "x", "created": 1})
        self.assertEqual(len(self.store.get_conversation(conversation["id"])["messages"]), 2)

        message_id = conversation["messages"][0]["id"]
        self.now[0] = 2000.0
        updated = self.store.update_conversation(
            conversation["id"],
            title="Pairing",
            messages=[
                {"id": message_id, "role": "user", "content": "Edited question"},
                {"role": "assistant", "content": "New answer"},
            ],
        )
        self.assertEqual(updated["created"], 1000.0)
        self.assertEqual(updated["updated"], 2000.0)
        self.assertEqual(updated["title"], "Pairing")
        self.assertEqual(updated["messages"][0]["id"], message_id)
        self.assertEqual(updated["messages"][0]["created"], 1000.0)
        self.assertEqual(updated["messages"][0]["content"], "Edited question")
        self.assertEqual(updated["messages"][1]["created"], 2000.0)
        self.assertEqual(updated["messages"][1]["role"], "assistant")

        reopened = HubHistoryStore(self.root)
        self.assertEqual(reopened.get_conversation(conversation["id"]), updated)

        self.assertTrue(self.store.delete_conversation(conversation["id"]))
        self.assertFalse(self.store.delete_conversation(conversation["id"]))
        self.assertIsNone(self.store.get_conversation(conversation["id"]))
        self.assertEqual(self.store.list_conversations(), [])

        second = self.store.create_conversation("One")
        self.store.create_conversation("Two")
        self.assertEqual(self.store.clear_conversations(), 2)
        self.assertEqual(self.store.list_conversations(), [])
        self.assertEqual(self.store.clear_conversations(), 0)
        self.assertIsNotNone(second["id"])

    def test_timestamps_and_ids_are_set_by_server(self):
        self.now[0] = 5000.0
        saved = self.store.upsert_conversation(
            {
                "id": "client-id",
                "title": "  Hello  ",
                "created": 1,
                "updated": 2,
                "messages": [
                    {
                        "id": "m-fixed",
                        "role": "USER",
                        "content": "Hi",
                        "created": 3,
                    }
                ],
                "secret_extra": "must not be stored",
            }
        )
        self.assertEqual(saved["id"], "client-id")
        self.assertEqual(saved["title"], "Hello")
        self.assertEqual(saved["created"], 5000.0)
        self.assertEqual(saved["updated"], 5000.0)
        self.assertEqual(saved["messages"][0]["role"], "user")
        self.assertEqual(saved["messages"][0]["created"], 5000.0)
        self.assertNotIn("secret_extra", saved)
        raw = json.loads(
            (self.root / ".offgrid" / "studio-chats.json").read_text(encoding="utf-8")
        )
        self.assertNotIn("secret_extra", raw["conversations"][0])
        self.assertNotIn("client-id", raw["conversations"][0]["messages"][0])

        self.now[0] = 6000.0
        updated = self.store.upsert_conversation(
            {"id": "client-id", "title": "Hello again"}
        )
        self.assertEqual(updated["created"], 5000.0)
        self.assertEqual(updated["updated"], 6000.0)
        self.assertEqual(updated["messages"], saved["messages"])

    def test_upsert_without_id_generates_unique_ids_and_derives_title(self):
        first = self.store.create_conversation(
            messages=[{"role": "user", "content": "first line\nsecond line"}]
        )
        second = self.store.create_conversation(
            messages=[{"role": "user", "content": "another chat"}]
        )
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["title"], "first line second line")
        self.assertEqual(
            self.store.create_conversation()["title"],
            "New chat",
        )

    def test_title_cap_and_validation(self):
        long_title = "x" * (MAX_TITLE_CHARS + 50)
        saved = self.store.create_conversation(long_title)
        self.assertEqual(len(saved["title"]), MAX_TITLE_CHARS)
        self.assertEqual(saved["title"], "x" * MAX_TITLE_CHARS)

        for title in ("bad\nline", "bad\tline", "bad\x00line", "bad\x7fline"):
            with self.assertRaises(HubHistoryError):
                self.store.create_conversation(title)
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation(123)  # type: ignore[arg-type]

    def test_id_and_message_validation(self):
        for bad_id in ("", "../evil", "has space", "bad\nid", "x" * 65, 123):
            with self.assertRaises(HubHistoryError):
                self.store.create_conversation("title", conversation_id=bad_id)
        with self.assertRaises(HubHistoryError):
            self.store.get_conversation("bad/id")
        with self.assertRaises(HubHistoryError):
            self.store.delete_conversation("bad\x00id")

        for role in ("root", "", "admin", None):
            with self.assertRaises(HubHistoryError):
                self.store.create_conversation(
                    "title", messages=[{"role": role, "content": "hi"}]
                )
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation(
                "title", messages=[{"role": "user", "content": 5}]
            )
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation("title", messages="not a list")
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation("title", messages=[{"role": "user"}])
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation(
                "title",
                messages=[
                    {"id": "same", "role": "user", "content": "one"},
                    {"id": "same", "role": "assistant", "content": "two"},
                ],
            )
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation(
                "title",
                messages=[{"id": "bad/id", "role": "user", "content": "one"}],
            )
        with self.assertRaises(HubHistoryError):
            self.store.upsert_conversation("not a dict")  # type: ignore[arg-type]

    def test_message_count_and_length_bounds(self):
        too_many = [{"role": "user", "content": "x"}] * (MAX_MESSAGES + 1)
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation("title", messages=too_many)
        at_limit = [{"role": "user", "content": "x"}] * MAX_MESSAGES
        saved = self.store.create_conversation("title", messages=at_limit)
        self.assertEqual(len(saved["messages"]), MAX_MESSAGES)
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation(
                "title",
                messages=[{"role": "user", "content": "x" * (MAX_MESSAGE_CHARS + 1)}],
            )

    def test_conversation_limit(self):
        with mock.patch.object(hub_history, "MAX_CONVERSATIONS", 2):
            self.store.create_conversation("One")
            self.store.create_conversation("Two")
            with self.assertRaises(HubHistoryError):
                self.store.create_conversation("Three")
            # Updating an existing conversation still works at the limit.
            ident = self.store.list_conversations()[0]["id"]
            self.assertEqual(
                self.store.update_conversation(ident, title="Still here")["title"],
                "Still here",
            )

    def test_list_summaries_newest_first_and_preview_bound(self):
        first = self.store.create_conversation("First")
        self.now[0] = 1100.0
        second = self.store.create_conversation(
            "Second",
            messages=[{"role": "user", "content": "word " * 100}],
        )
        summaries = self.store.list_conversations()
        self.assertEqual([item["id"] for item in summaries], [second["id"], first["id"]])
        preview = summaries[0]["preview"]
        self.assertLessEqual(len(preview), 160)
        self.assertTrue(preview.endswith("..."))
        self.assertNotIn("\n", preview)

        self.now[0] = 1200.0
        self.store.update_conversation(first["id"], title="First updated")
        self.assertEqual(
            [item["id"] for item in self.store.list_conversations()],
            [first["id"], second["id"]],
        )

    def test_concurrent_upserts_do_not_lose_conversations(self):
        errors = []

        def worker(index):
            try:
                self.store.create_conversation(
                    f"Chat {index}", conversation_id=f"chat-{index}"
                )
            except Exception as exc:  # pragma: no cover - only on failure
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.store.list_conversations()), 8)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_state_directory_and_file_are_private(self):
        self.store.create_conversation("Private chat")
        state = self.root / ".offgrid"
        chats = state / "studio-chats.json"
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(chats.stat().st_mode), 0o600)
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)

    def test_corrupt_history_is_preserved_with_clear_error(self):
        state = self.root / ".offgrid"
        chats = state / "studio-chats.json"
        raw = b'{"version": 1, "conversations": [broken'
        chats.write_bytes(raw)
        with self.assertRaises(HubHistoryError) as caught:
            self.store.list_conversations()
        self.assertIn("corrupt", str(caught.exception))
        backup = state / "studio-chats.json.corrupt"
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.read_bytes(), raw)
        self.assertEqual(chats.read_bytes(), raw)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        # A second read reuses the verified backup instead of piling up copies.
        with self.assertRaises(HubHistoryError):
            self.store.list_conversations()
        self.assertFalse((state / "studio-chats.json.corrupt.1").exists())

    def test_structurally_invalid_history_is_treated_as_corrupt(self):
        state = self.root / ".offgrid"
        chats = state / "studio-chats.json"
        raw = json.dumps({"version": 1, "conversations": "wrong"}).encode("utf-8")
        chats.write_bytes(raw)
        with self.assertRaises(HubHistoryError):
            self.store.export_conversations()
        backup = state / "studio-chats.json.corrupt"
        self.assertEqual(backup.read_bytes(), raw)

    def test_corrupt_backup_does_not_overwrite_earlier_different_backup(self):
        state = self.root / ".offgrid"
        chats = state / "studio-chats.json"
        first_raw = b"first broken"
        chats.write_bytes(first_raw)
        with self.assertRaises(HubHistoryError):
            self.store.list_conversations()
        second_raw = b"second broken"
        chats.write_bytes(second_raw)
        with self.assertRaises(HubHistoryError):
            self.store.list_conversations()
        self.assertEqual((state / "studio-chats.json.corrupt").read_bytes(), first_raw)
        self.assertEqual(
            (state / "studio-chats.json.corrupt.1").read_bytes(), second_raw
        )

    def test_symlinked_history_file_is_refused(self):
        victim = self.root / "victim.txt"
        victim.write_text("do not touch", encoding="utf-8")
        link = self.root / ".offgrid" / "studio-chats.json"
        try:
            link.symlink_to(victim)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable here")
        with self.assertRaises(HubHistoryError) as caught:
            self.store.list_conversations()
        self.assertIn("symbolic link", str(caught.exception))
        with self.assertRaises(HubHistoryError):
            self.store.create_conversation("Nope")
        self.assertEqual(victim.read_text(encoding="utf-8"), "do not touch")

    def test_symlinked_state_directory_is_refused(self):
        other_root = Path(self.tmp.name) / "other"
        other_root.mkdir()
        target = other_root / "real-state"
        target.mkdir()
        link = other_root / ".offgrid"
        try:
            link.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable here")
        with self.assertRaises(HubHistoryError) as caught:
            HubHistoryStore(other_root)
        self.assertIn("symbolic link", str(caught.exception))
        self.assertEqual(list(target.iterdir()), [])

    def test_export_conversations_shape_and_no_hidden_fields(self):
        self.store.create_conversation(
            "One", messages=[{"role": "user", "content": "Hello"}]
        )
        exported = self.store.export_conversations()
        self.assertEqual(exported["version"], 1)
        self.assertEqual(exported["exported_at"], 1000.0)
        self.assertEqual(len(exported["conversations"]), 1)
        json.dumps(exported)


class HubHistoryMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = HubHistoryStore(self.root)
        self.db = self.root / ".offgrid" / "memory.db"

    def test_export_memory_reads_accepted_pending_lessons_and_rejections(self):
        memory = MemoryStore(self.db)
        fact_id = memory.remember("The Studio port is 8099", kind="fact")
        lesson_id = memory.remember("Run the tests before the release", kind="lesson")
        pending_id = memory.remember(
            "A pending lesson about late night updates", kind="lesson", status="pending"
        )
        rejected_id = memory.remember(
            "A rejected lesson about serial cables", kind="lesson", status="pending"
        )
        self.assertEqual(memory.reject([rejected_id]), 1)
        memory.close()

        exported = self.store.export_memory()
        self.assertTrue(exported["available"])
        self.assertEqual(len(exported["entries"]), 3)
        self.assertEqual(len(exported["accepted"]), 2)
        self.assertEqual(len(exported["pending"]), 1)
        self.assertEqual(len(exported["lessons"]), 2)
        self.assertEqual(exported["pending"][0]["id"], pending_id)
        self.assertEqual(exported["lessons"][0]["kind"], "lesson")
        self.assertEqual(len(exported["rejected"]), 1)
        self.assertEqual(exported["rejected"][0]["kind"], "lesson")
        self.assertIn("serial cables", exported["rejected"][0]["text"])
        self.assertEqual(
            {item["id"] for item in exported["entries"]},
            {fact_id, lesson_id, pending_id},
        )
        json.dumps(exported)

    def test_delete_memory_item_and_items_and_lessons(self):
        memory = MemoryStore(self.db)
        first = memory.remember("The Studio port is 8099", kind="fact")
        second = memory.remember("The phone address is 192.168.1.20", kind="fact")
        lesson = memory.remember("Run the tests before the release", kind="lesson")
        pending = memory.remember(
            "A pending lesson about late night updates", kind="lesson", status="pending"
        )
        rejected_seed = memory.remember(
            "A rejected lesson about serial cables", kind="lesson", status="pending"
        )
        memory.reject([rejected_seed])
        memory.close()

        self.assertTrue(self.store.delete_memory_item(first))
        self.assertFalse(self.store.delete_memory_item(first))
        with self.assertRaises(HubHistoryError):
            self.store.delete_memory_item(True)  # type: ignore[arg-type]
        self.assertEqual(self.store.delete_memory_items([second]), 1)
        self.assertEqual(self.store.delete_memory_items([]), 0)
        exported = self.store.export_memory()
        self.assertEqual({item["id"] for item in exported["entries"]}, {lesson, pending})
        self.assertEqual(len(exported["rejected"]), 1)

        counts = self.store.delete_lessons()
        self.assertEqual(counts, {"lessons": 2, "rejections": 1})
        self.assertEqual(self.store.export_memory()["entries"], [])
        self.assertEqual(self.store.export_memory()["rejected"], [])
        self.assertEqual(self.store.delete_lessons(), {"lessons": 0, "rejections": 0})

    def test_delete_memory_items_none_deletes_all_entries(self):
        memory = MemoryStore(self.db)
        memory.remember("The Studio port is 8099", kind="fact")
        memory.remember("Run the tests before the release", kind="lesson")
        memory.close()
        self.assertEqual(self.store.delete_memory_items(), 2)
        self.assertEqual(self.store.export_memory()["entries"], [])
        self.assertEqual(self.store.delete_memory_items(), 0)

    def test_missing_memory_database_is_a_clean_empty_state(self):
        exported = self.store.export_memory()
        self.assertFalse(exported["available"])
        self.assertEqual(exported["entries"], [])
        self.assertEqual(exported["accepted"], [])
        self.assertEqual(exported["pending"], [])
        self.assertEqual(exported["lessons"], [])
        self.assertEqual(exported["rejected"], [])
        self.assertFalse(self.db.exists())
        self.assertFalse(self.store.delete_memory_item(1))
        self.assertEqual(self.store.delete_memory_items(), 0)
        self.assertEqual(self.store.delete_memory_items([1, 2]), 0)
        self.assertEqual(self.store.delete_lessons(), {"lessons": 0, "rejections": 0})

    def test_corrupt_memory_database_raises_clear_error(self):
        self.db.write_bytes(b"not a sqlite database")
        with self.assertRaises(HubHistoryError) as caught:
            self.store.export_memory()
        self.assertIn("memory database", str(caught.exception))
        self.assertEqual(self.db.read_bytes(), b"not a sqlite database")

    def test_symlinked_memory_database_is_refused(self):
        victim = self.root / "victim.db"
        victim.write_bytes(b"do not touch")
        try:
            self.db.symlink_to(victim)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable here")
        with self.assertRaises(HubHistoryError) as caught:
            self.store.export_memory()
        self.assertIn("symbolic link", str(caught.exception))
        with self.assertRaises(HubHistoryError):
            self.store.delete_memory_items()
        self.assertEqual(victim.read_bytes(), b"do not touch")


class HubHistoryExportDeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = HubHistoryStore(self.root)

    def _seed_all(self):
        memory = MemoryStore(self.root / ".offgrid" / "memory.db")
        memory.remember("The Studio port is 8099", kind="fact")
        pending = memory.remember(
            "A pending lesson about late night updates", kind="lesson", status="pending"
        )
        rejected_seed = memory.remember(
            "A rejected lesson about serial cables", kind="lesson", status="pending"
        )
        memory.reject([rejected_seed])
        memory.close()
        self.store.create_conversation(
            "Private plan",
            messages=[{"role": "user", "content": "Secret chat text"}],
        )
        return pending

    def test_export_all_combines_and_never_leaks_unrelated_secrets(self):
        self._seed_all()
        state = self.root / ".offgrid"
        secrets = {
            "studio-key": "ACCESS-KEY-DO-NOT-EXPORT",
            "fleet-token": "FLEET-TOKEN-DO-NOT-EXPORT",
            "studio-sessions.json": '{"sessions": {"digest": {"secret": "SESSION-SECRET"}}}',
            "phone-tls-key": "TLS-PRIVATE-KEY",
        }
        for name, value in secrets.items():
            (state / name).write_text(value, encoding="utf-8")

        exported = self.store.export_all()
        self.assertEqual(exported["version"], 1)
        self.assertIn("exported_at", exported)
        self.assertEqual(len(exported["conversations"]), 1)
        self.assertTrue(exported["memory"]["available"])
        self.assertEqual(len(exported["memory"]["entries"]), 2)
        self.assertEqual(len(exported["memory"]["rejected"]), 1)
        text = json.dumps(exported, ensure_ascii=False)
        for secret in secrets.values():
            self.assertNotIn(secret, text)
        self.assertIn("Secret chat text", text)
        self.assertNotIn("ACCESS-KEY", text)

    def test_delete_all_requires_confirmation_and_keeps_unrelated_files(self):
        pending = self._seed_all()
        state = self.root / ".offgrid"
        (state / "fleet-token").write_text("keep-this-token", encoding="utf-8")
        (state / "studio-key").write_text("keep-this-key", encoding="utf-8")
        (self.root / "models").mkdir()
        (self.root / "models" / "keep.bin").write_bytes(b"model")

        with self.assertRaises(HubHistoryError):
            self.store.delete_all()
        with self.assertRaises(HubHistoryError):
            self.store.delete_all(confirm=1)  # type: ignore[arg-type]
        self.assertEqual(len(self.store.list_conversations()), 1)
        self.assertEqual(len(self.store.export_memory()["entries"]), 2)

        counts = self.store.delete_all(confirm=True)
        self.assertEqual(counts, {"conversations": 1, "memory": 2, "rejections": 1})
        self.assertEqual(self.store.list_conversations(), [])
        memory_export = self.store.export_memory()
        self.assertEqual(memory_export["entries"], [])
        self.assertEqual(memory_export["rejected"], [])
        self.assertEqual((state / "fleet-token").read_text(encoding="utf-8"), "keep-this-token")
        self.assertEqual((state / "studio-key").read_text(encoding="utf-8"), "keep-this-key")
        self.assertEqual((self.root / "models" / "keep.bin").read_bytes(), b"model")
        chats_text = (state / "studio-chats.json").read_text(encoding="utf-8")
        self.assertNotIn("Secret chat text", chats_text)
        self.assertIsInstance(pending, int)

    def test_delete_all_without_memory_or_chats_is_safe(self):
        self.assertEqual(
            self.store.delete_all(confirm=True),
            {"conversations": 0, "memory": 0, "rejections": 0},
        )
        self.assertFalse((self.root / ".offgrid" / "memory.db").exists())


if __name__ == "__main__":
    unittest.main()
