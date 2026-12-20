"""Tests for the safe coding workbench."""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offgrid.coding_workbench import (
    CHECK_OUTPUT_LIMIT,
    MAX_CONTENT_BYTES,
    CodingWorkbench,
    CodingWorkbenchError,
)


def proposal_json(path, content, summary="A small change"):
    return json.dumps({"path": path, "content": content, "summary": summary})


class FakeProvider:
    def __init__(self, replies=None, error=None):
        self.replies = list(replies or [])
        self.error = error
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append(
            {
                "messages": [
                    {"role": message.role, "content": message.content}
                    for message in messages
                ],
                "kwargs": dict(kwargs),
            }
        )
        if self.error is not None:
            raise self.error
        if not self.replies:
            raise AssertionError("fake provider ran out of replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeRunner:
    def __init__(self, result=None, error=None):
        self.result = {"returncode": 0, "output": "ok\n"} if result is None else result
        self.error = error
        self.calls = []

    def __call__(self, argv, cwd, timeout):
        self.calls.append({"argv": list(argv), "cwd": cwd, "timeout": timeout})
        if self.error is not None:
            raise self.error
        return self.result


class WorkbenchTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-workbench-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "app.py").write_text("print('old')\n", encoding="utf-8")
        self.state_path = (
            self.root / ".offgrid" / "command-center" / "coding-workbench.json"
        )

    def workbench(self, provider=None, runner=None):
        return CodingWorkbench(self.root, provider=provider, check_runner=runner)


class ProposalTests(WorkbenchTestCase):
    def test_propose_preview_does_not_write_and_stores_private_pending(self):
        provider = FakeProvider(
            [
                proposal_json(
                    "app.py", "print('new')\n", "Change the printed word"
                )
            ]
        )
        workbench = self.workbench(provider)
        result = workbench.propose("change the greeting", target="app.py")

        self.assertEqual(result["path"], "app.py")
        self.assertEqual(result["summary"], "Change the printed word")
        self.assertFalse(result["applied"])
        self.assertEqual(result["content"], "print('new')\n")
        self.assertIn("-print('old')", result["diff"])
        self.assertIn("+print('new')", result["diff"])
        self.assertFalse(result["is_new"])
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )
        self.assertNotIn("print('new')", (self.root / "app.py").read_text(encoding="utf-8"))

        pending = workbench.pending()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], result["id"])
        self.assertNotIn("content", pending[0])
        full = workbench.get_proposal(result["id"])
        self.assertEqual(full["content"], "print('new')\n")

        self.assertTrue(self.state_path.is_file())
        self.assertIn(".offgrid", self.state_path.parts)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.state_path.stat().st_mode), 0o600)
        prompt = provider.calls[0]["messages"][1]["content"]
        self.assertIn("print('old')", prompt)
        self.assertIn("JSON", provider.calls[0]["messages"][0]["content"])

    def test_propose_accepts_fenced_json_and_equivalent_keys_for_new_file(self):
        reply = (
            "```json\n"
            + json.dumps(
                {
                    "file": "projects/demo/greet.py",
                    "new_content": "def greet():\n    return 'hi'\n",
                    "explanation": "Add a greeting helper",
                }
            )
            + "\n```"
        )
        workbench = self.workbench(FakeProvider([reply]))
        result = workbench.propose(
            "add greet helper", target="projects/demo/greet.py"
        )
        self.assertEqual(result["path"], "projects/demo/greet.py")
        self.assertTrue(result["is_new"])
        self.assertEqual(result["summary"], "Add a greeting helper")
        self.assertIn("--- /dev/null", result["diff"])
        self.assertIn("+++ b/projects/demo/greet.py", result["diff"])
        self.assertFalse((self.root / "projects" / "demo" / "greet.py").exists())

    def test_model_can_choose_file_and_nested_file_shape_is_accepted(self):
        reply = json.dumps(
            {
                "file": {
                    "path": "app.py",
                    "content": "print('chosen')\n",
                    "summary": "Use the chosen file",
                }
            }
        )
        workbench = self.workbench(FakeProvider([reply]))
        result = workbench.propose("change the greeting")
        self.assertEqual(result["path"], "app.py")
        self.assertEqual(result["summary"], "Use the chosen file")
        prompt = workbench.provider.calls[0]["messages"][1]["content"]
        self.assertIn("app.py", prompt)
        self.assertIn("Allowed workspace files", prompt)
        self.assertNotIn("Current file content", prompt)

    def test_model_path_must_match_target_and_stay_safe(self):
        provider = FakeProvider(
            [proposal_json("other.py", "print('x')\n", "Wrong file")]
        )
        workbench = self.workbench(provider)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("change it", target="app.py")
        self.assertIn("different file", str(caught.exception))
        self.assertEqual(workbench.pending(), [])

        provider = FakeProvider(
            [proposal_json("../outside.py", "bad\n", "Escape")]
        )
        workbench = self.workbench(provider)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("change it")
        self.assertIn("relative path", str(caught.exception))
        self.assertFalse((self.root.parent / "outside.py").exists())

    def test_identical_content_and_oversized_content_are_refused(self):
        current = (self.root / "app.py").read_text(encoding="utf-8")
        workbench = self.workbench(FakeProvider([proposal_json("app.py", current)]))
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("no change", target="app.py")
        self.assertIn("identical", str(caught.exception))
        self.assertEqual(workbench.pending(), [])

        huge = "x" * (MAX_CONTENT_BYTES + 1)
        workbench = self.workbench(FakeProvider([proposal_json("app.py", huge)]))
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("make it huge", target="app.py")
        self.assertIn("too large", str(caught.exception))

    def test_malformed_json_gets_one_repair_attempt(self):
        good = proposal_json("app.py", "print('fixed')\n", "Fixed after repair")
        provider = FakeProvider(["this is not json", good])
        workbench = self.workbench(provider)
        result = workbench.propose("update greeting", target="app.py")
        self.assertEqual(result["summary"], "Fixed after repair")
        self.assertEqual(len(provider.calls), 2)
        repair_messages = provider.calls[1]["messages"]
        self.assertEqual(repair_messages[-1]["role"], "user")
        self.assertIn("not valid", repair_messages[-1]["content"])
        self.assertEqual(repair_messages[-2]["role"], "assistant")

        other_root = self.root / "other-case"
        other_root.mkdir()
        (other_root / "app.py").write_text("print('old')\n", encoding="utf-8")
        bad_provider = FakeProvider(["nope", "still not json"])
        other = CodingWorkbench(other_root, provider=bad_provider)
        with self.assertRaises(CodingWorkbenchError) as caught:
            other.propose("update greeting", target="app.py")
        self.assertIn("valid JSON", str(caught.exception))
        self.assertEqual(len(bad_provider.calls), 2)
        self.assertEqual(other.pending(), [])
        self.assertFalse(
            (other_root / ".offgrid" / "command-center" / "coding-workbench.json").exists()
        )

    def test_file_changed_while_model_answers_is_refused(self):
        class EditingProvider(FakeProvider):
            def chat(self, messages, **kwargs):
                (self.root / "app.py").write_text("print('other')\n", encoding="utf-8")
                return super().chat(messages, **kwargs)

        provider = EditingProvider([proposal_json("app.py", "print('new')\n")])
        provider.root = self.root
        workbench = self.workbench(provider)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("change it", target="app.py")
        self.assertIn("changed while", str(caught.exception))
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('other')\n"
        )
        self.assertEqual(workbench.pending(), [])

    def test_propose_needs_model_and_reports_provider_error(self):
        workbench = self.workbench(None)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("change it", target="app.py")
        self.assertIn("local model", str(caught.exception))

        workbench = self.workbench(FakeProvider(error=RuntimeError("server down")))
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("change it", target="app.py")
        self.assertIn("request failed", str(caught.exception))


class ApplyUndoTests(WorkbenchTestCase):
    def make_proposal(self, workbench, provider, content, target="app.py", task="edit"):
        provider.replies.append(
            proposal_json(target, content, f"Set content for {target}")
        )
        return workbench.propose(task, target=target)

    def test_apply_requires_confirmation_and_writes_atomically(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        proposal = self.make_proposal(workbench, provider, "print('new')\n")

        for value in (False, None, 1, "yes"):
            with self.subTest(value=value):
                with self.assertRaises(CodingWorkbenchError) as caught:
                    workbench.apply(proposal["id"], confirm=value)
                self.assertIn("confirm=true", str(caught.exception))
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )

        applied = workbench.apply(proposal["id"], confirm=True)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["path"], "app.py")
        self.assertEqual(applied["undo_depth"], 1)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('new')\n"
        )
        self.assertEqual(workbench.pending(), [])
        self.assertEqual(len(workbench.undo_history()), 1)
        self.assertEqual(workbench.history()[-1]["action"], "apply")
        with self.assertRaises(CodingWorkbenchError):
            workbench.apply(proposal["id"], confirm=True)
        with self.assertRaises(CodingWorkbenchError):
            workbench.apply("missing", confirm=True)

    def test_reject_discards_pending_without_writing(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        proposal = self.make_proposal(workbench, provider, "print('new')\n")
        rejected = workbench.reject(proposal["id"])
        self.assertTrue(rejected["ok"])
        self.assertFalse(rejected["changes_made"])
        self.assertEqual(workbench.pending(), [])
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )
        self.assertEqual(workbench.history()[-1]["action"], "reject")
        with self.assertRaises(CodingWorkbenchError):
            workbench.reject(proposal["id"])
        with self.assertRaises(CodingWorkbenchError):
            workbench.reject("")

    def test_apply_refuses_file_changed_after_preview(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        proposal = self.make_proposal(workbench, provider, "print('new')\n")
        (self.root / "app.py").write_text("print('manual')\n", encoding="utf-8")
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.apply(proposal["id"], confirm=True)
        self.assertIn("changed after the preview", str(caught.exception))
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('manual')\n"
        )
        self.assertEqual(len(workbench.pending()), 1)

    def test_apply_refuses_new_file_that_appeared_after_preview(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        target = "notes.txt"
        provider.replies.append(proposal_json(target, "hello\n", "Add note"))
        proposal = workbench.propose("add note", target=target)
        (self.root / target).write_text("someone else\n", encoding="utf-8")
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.apply(proposal["id"], confirm=True)
        self.assertIn("created after the preview", str(caught.exception))
        self.assertEqual(
            (self.root / target).read_text(encoding="utf-8"), "someone else\n"
        )

    def test_undo_restores_several_steps(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        first = self.make_proposal(workbench, provider, "print('v2')\n")
        workbench.apply(first["id"], confirm=True)
        second = self.make_proposal(workbench, provider, "print('v3')\n")
        workbench.apply(second["id"], confirm=True)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('v3')\n"
        )
        self.assertEqual(len(workbench.undo_history()), 2)

        with self.assertRaises(CodingWorkbenchError):
            workbench.undo()
        first_undo = workbench.undo(confirm=True)
        self.assertTrue(first_undo["ok"])
        self.assertEqual(first_undo["undo_depth"], 1)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('v2')\n"
        )
        second_undo = workbench.undo(confirm=True)
        self.assertEqual(second_undo["undo_depth"], 0)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )
        self.assertEqual(workbench.history()[-1]["action"], "undo")
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.undo(confirm=True)
        self.assertIn("no applied change", str(caught.exception))

    def test_undo_removes_a_new_file(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        target = "notes/new-plan.md"
        provider.replies.append(proposal_json(target, "# Plan\n", "Add plan"))
        proposal = workbench.propose("add plan", target=target)
        workbench.apply(proposal["id"], confirm=True)
        new_file = self.root / target
        self.assertTrue(new_file.is_file())
        undone = workbench.undo(confirm=True)
        self.assertTrue(undone["removed_new_file"])
        self.assertFalse(new_file.exists())
        self.assertEqual(workbench.undo_history(), [])

    def test_undo_refuses_to_overwrite_later_user_edits(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        proposal = self.make_proposal(workbench, provider, "print('new')\n")
        workbench.apply(proposal["id"], confirm=True)
        (self.root / "app.py").write_text("print('later')\n", encoding="utf-8")
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.undo(confirm=True)
        self.assertIn("changed after the workbench edit", str(caught.exception))
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('later')\n"
        )
        self.assertEqual(len(workbench.undo_history()), 1)

    def test_failed_state_save_rolls_back_the_workspace_file(self):
        provider = FakeProvider()
        workbench = self.workbench(provider)
        proposal = self.make_proposal(workbench, provider, "print('new')\n")
        with mock.patch.object(
            workbench, "_save_state", side_effect=CodingWorkbenchError("disk full")
        ):
            with self.assertRaises(CodingWorkbenchError):
                workbench.apply(proposal["id"], confirm=True)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )
        self.assertEqual(len(workbench.pending()), 1)

    def test_state_persists_between_instances_and_recovers_from_corruption(self):
        provider = FakeProvider([proposal_json("app.py", "print('new')\n")])
        first = self.workbench(provider)
        proposal = first.propose("change it", target="app.py")

        second = self.workbench([])  # empty provider list is never used here
        self.assertEqual(second.pending()[0]["id"], proposal["id"])
        second.apply(proposal["id"], confirm=True)
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('new')\n"
        )
        third = self.workbench([])
        self.assertEqual(len(third.undo_history()), 1)

        self.state_path.write_text("{not valid json", encoding="utf-8")
        recovered = self.workbench([])
        recovered.overview()
        self.assertEqual(recovered.pending(), [])
        self.assertTrue(
            self.state_path.with_name(self.state_path.name + ".corrupt").is_file()
        )


class PathSafetyTests(WorkbenchTestCase):
    def test_unsafe_targets_are_refused_before_the_model_is_called(self):
        provider = FakeProvider([])
        workbench = self.workbench(provider)
        cases = [
            "../outside.py",
            "..\\outside.py",
            "/etc/passwd",
            "/tmp/outside.py",
            "C:/Windows/win.ini",
            "C:\\temp\\x.txt",
            "folder/../../outside.py",
            "",
            "   ",
            ".env",
            ".git/config",
            "sub/.hidden.py",
            "server.key",
            "my-credentials.json",
            "secrets.txt",
            "id_rsa",
            "runtime/llama/llama-server",
            "models/foo.gguf",
            ".offgrid/command-center/profile.json",
            "node_modules/pkg/index.js",
            "logo.png",
            "archive.zip",
            "bad\x00name.py",
            "dir//file.py",
            "folder/",
        ]
        for target in cases:
            with self.subTest(target=target):
                with self.assertRaises(CodingWorkbenchError):
                    workbench.propose("do something", target=target)
        self.assertEqual(provider.calls, [])
        self.assertEqual(workbench.pending(), [])

    def test_existing_binary_invalid_utf8_and_large_files_are_refused(self):
        (self.root / "blob.dat").write_bytes(b"abc\x00def")
        (self.root / "bad.txt").write_bytes(b"\xff\xfe\xfa")
        (self.root / "big.txt").write_text(
            "x" * (MAX_CONTENT_BYTES + 1), encoding="utf-8"
        )
        provider = FakeProvider([])
        workbench = self.workbench(provider)
        for target, fragment in (
            ("blob.dat", "binary"),
            ("bad.txt", "UTF-8"),
            ("big.txt", "too large"),
        ):
            with self.subTest(target=target):
                with self.assertRaises(CodingWorkbenchError) as caught:
                    workbench.propose("edit", target=target)
                self.assertIn(fragment, str(caught.exception))
        self.assertEqual(provider.calls, [])
        self.assertEqual(
            (self.root / "blob.dat").read_bytes(), b"abc\x00def"
        )

    def test_symlink_target_and_parent_are_refused_when_supported(self):
        target = self.root / "real.txt"
        target.write_text("real\n", encoding="utf-8")
        link = self.root / "link.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available on this system")
        link_dir = self.root / "linked-dir"
        real_dir = self.root / "real-dir"
        real_dir.mkdir()
        (real_dir / "inside.txt").write_text("inside\n", encoding="utf-8")
        try:
            link_dir.symlink_to(real_dir, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        provider = FakeProvider([])
        workbench = self.workbench(provider)
        for path in ("link.txt", "linked-dir/inside.txt"):
            with self.subTest(path=path):
                with self.assertRaises(CodingWorkbenchError) as caught:
                    workbench.propose("edit", target=path)
                self.assertIn("symbolic link", str(caught.exception))
        self.assertEqual(provider.calls, [])

    def test_symlinked_state_directory_is_refused(self):
        outside = Path(self.tmp.name) / "outside-state"
        outside.mkdir()
        try:
            (self.root / ".offgrid").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available on this system")
        provider = FakeProvider([proposal_json("app.py", "print('new')\n")])
        workbench = self.workbench(provider)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.propose("edit", target="app.py")
        self.assertIn("symbolic link", str(caught.exception))
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )


    def test_workbench_excludes_default_and_custom_library_paths(self):
        default_note = self.root / "offgrid-library" / "notes" / "private.md"
        default_note.parent.mkdir(parents=True)
        default_note.write_text("PRIVATE NOTE", encoding="utf-8")
        custom_note = self.root / "docs" / "library" / "notes" / "private.md"
        custom_note.parent.mkdir(parents=True)
        custom_note.write_text("CUSTOM NOTE", encoding="utf-8")
        default_wb = self.workbench()
        custom_wb = CodingWorkbench(self.root, library_dir="docs/library")
        self.assertNotIn("offgrid-library/notes/private.md", default_wb._allowed_files())
        self.assertNotIn("docs/library/notes/private.md", custom_wb._allowed_files())
        for workbench, path in (
            (default_wb, "offgrid-library/notes/private.md"),
            (default_wb, "OFFGRID-LIBRARY/notes/private.md"),
            (custom_wb, "docs/library/notes/private.md"),
            (custom_wb, "DOCS/Library/notes/private.md"),
        ):
            with self.subTest(path=path):
                with self.assertRaises(CodingWorkbenchError):
                    workbench.propose("read the private note", target=path)
        self.assertEqual(default_note.read_text(encoding="utf-8"), "PRIVATE NOTE")
        self.assertEqual(custom_note.read_text(encoding="utf-8"), "CUSTOM NOTE")


class HintAndCheckTests(WorkbenchTestCase):
    def test_hint_only_returns_guidance_and_never_writes(self):
        provider = FakeProvider(["Start by reading the function and its test."])
        workbench = self.workbench(provider)
        result = workbench.hint_only("fix the failing test")
        self.assertEqual(result["mode"], "hint")
        self.assertFalse(result["edited"])
        self.assertFalse(result["changes_made"])
        self.assertEqual(result["changed_files"], [])
        self.assertIn("Start by reading", result["guidance"])
        self.assertEqual(
            (self.root / "app.py").read_text(encoding="utf-8"), "print('old')\n"
        )
        self.assertFalse((self.root / ".offgrid").exists())
        self.assertIn("hint-only", provider.calls[0]["messages"][0]["content"])
        self.assertEqual(provider.calls[0]["kwargs"].get("max_tokens"), 700)

    def test_hint_only_requires_provider_and_reports_empty_reply(self):
        workbench = self.workbench(None)
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.hint_only("fix it")
        self.assertIn("local model", str(caught.exception))
        self.assertFalse((self.root / ".offgrid").exists())

        empty = self.workbench(FakeProvider(["   "]))
        with self.assertRaises(CodingWorkbenchError) as caught:
            empty.hint_only("fix it")
        self.assertIn("no hints", str(caught.exception))

    def test_run_check_builds_only_fixed_unittest_and_pytest_commands(self):
        project = self.root / "projects" / "demo"
        project.mkdir(parents=True)
        test_file = project / "test_main.py"
        test_file.write_text("import unittest\n", encoding="utf-8")
        runner = FakeRunner()
        workbench = self.workbench([], runner)

        result = workbench.run_check("projects/demo", "unittest", timeout=15)
        self.assertTrue(result["ok"])
        self.assertEqual(result["returncode"], 0)
        self.assertFalse(result["truncated"])
        self.assertIn("unittest", result["policy"])
        call = runner.calls[-1]
        self.assertEqual(call["cwd"], str(self.root))
        self.assertEqual(call["timeout"], 15.0)
        self.assertEqual(
            call["argv"],
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(project),
                "-t",
                str(project),
            ],
        )
        self.assertFalse(result["timed_out"])

        runner.result = {"returncode": 0, "stdout": "collected 2 items\npassed\n"}
        result = workbench.run_check("projects/demo/test_main.py", "pytest")
        self.assertTrue(result["ok"])
        self.assertEqual(
            runner.calls[-1]["argv"],
            [sys.executable, "-m", "pytest", "-q", "--", str(test_file)],
        )

        runner.result = {"returncode": 0, "output": "ok\n"}
        workbench.run_check("projects/demo/test_main.py", "unittest")
        self.assertEqual(
            runner.calls[-1]["argv"],
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(project),
                "-p",
                "test_main.py",
            ],
        )

        runner.result = {"returncode": 1, "output": "failed\n"}
        failed = workbench.run_check("projects/demo", "unittest")
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["returncode"], 1)

    def test_run_check_rejects_unknown_modes_and_unsafe_targets(self):
        (self.root / "projects").mkdir()
        (self.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        runner = FakeRunner()
        workbench = self.workbench([], runner)
        for mode in ("shell", "unittest && echo hi", "python", "", None, 1):
            with self.subTest(mode=mode):
                with self.assertRaises(CodingWorkbenchError) as caught:
                    workbench.run_check("projects", mode)
                self.assertIn("mode must be one of", str(caught.exception))
        for target in (
            "../outside",
            "/etc/passwd",
            ".env",
            ".git",
            ".offgrid",
            "missing-folder",
            "bad\x00target",
        ):
            with self.subTest(target=target):
                with self.assertRaises(CodingWorkbenchError):
                    workbench.run_check(target, "unittest")
        self.assertEqual(runner.calls, [])

    def test_run_check_clamps_timeout_and_bounds_output_and_errors(self):
        project = self.root / "projects"
        project.mkdir()
        runner = FakeRunner()
        workbench = self.workbench([], runner)

        workbench.run_check("projects", "unittest", timeout=999)
        self.assertEqual(runner.calls[-1]["timeout"], 120.0)
        workbench.run_check("projects", "unittest", timeout=-3)
        self.assertEqual(runner.calls[-1]["timeout"], 1.0)
        for timeout in ("soon", True, float("nan")):
            with self.subTest(timeout=timeout):
                with self.assertRaises(CodingWorkbenchError):
                    workbench.run_check("projects", "unittest", timeout=timeout)

        runner.result = {"returncode": 0, "output": "x" * (CHECK_OUTPUT_LIMIT + 5000)}
        bounded = workbench.run_check("projects", "unittest")
        self.assertTrue(bounded["truncated"])
        self.assertLessEqual(len(bounded["output"]), CHECK_OUTPUT_LIMIT)
        self.assertIn("output trimmed", bounded["output"])

        runner.error = subprocess.TimeoutExpired(["python"], 30)
        timed_out = workbench.run_check("projects", "unittest")
        self.assertFalse(timed_out["ok"])
        self.assertTrue(timed_out["timed_out"])
        self.assertEqual(timed_out["returncode"], 124)
        self.assertIn("timed out", timed_out["output"])

        runner.error = RuntimeError("runner broke")
        with self.assertRaises(CodingWorkbenchError) as caught:
            workbench.run_check("projects", "unittest")
        self.assertIn("could not run", str(caught.exception))

    def test_run_check_uses_default_runner_safely_and_handles_bad_results(self):
        project = self.root / "projects"
        project.mkdir()

        class FakeProcess:
            def __init__(self, argv, **kwargs):
                self.argv = argv
                self.kwargs = kwargs
                self.stdout = io.BytesIO(b"2 tests passed\n")
                self.returncode = 0

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                self.returncode = -9

        with mock.patch("subprocess.Popen", side_effect=FakeProcess) as popen_mock:
            workbench = self.workbench([])
            result = workbench.run_check("projects", "unittest", timeout=5)
        self.assertTrue(result["ok"])
        self.assertIn("2 tests passed", result["output"])
        called = popen_mock.call_args
        self.assertFalse(called.kwargs.get("shell", False))
        self.assertEqual(called.kwargs.get("stdout"), subprocess.PIPE)
        self.assertNotIn("not a shell", result["command"])

        for bad in (object(), {"returncode": "0"}, {"returncode": True}):
            with self.subTest(bad=bad):
                runner = FakeRunner(result=bad)
                workbench = self.workbench([], runner)
                with self.assertRaises(CodingWorkbenchError):
                    workbench.run_check("projects", "unittest")

    def test_overview_lists_pending_undo_policy_and_history(self):
        provider = FakeProvider([proposal_json("app.py", "print('new')\n")])
        workbench = self.workbench(provider)
        proposal = workbench.propose("change it", target="app.py")
        overview = workbench.overview()
        self.assertEqual(overview["pending_count"], 1)
        self.assertEqual(overview["pending"][0]["id"], proposal["id"])
        self.assertEqual(overview["undo_count"], 0)
        self.assertEqual(overview["check_modes"], ["unittest", "pytest"])
        self.assertIn("unittest", overview["check_policy"])
        self.assertTrue(overview["hint_only_available"])
        workbench.apply(proposal["id"], confirm=True)
        overview = workbench.overview()
        self.assertEqual(overview["pending_count"], 0)
        self.assertEqual(overview["undo_count"], 1)
        self.assertEqual(overview["undo"][0]["path"], "app.py")
        self.assertEqual(overview["history"][-1]["action"], "apply")


if __name__ == "__main__":
    unittest.main()
