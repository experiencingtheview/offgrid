"""Build guides: turn a saved tutorial transcript into a checked draft."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from offgrid.guide import (
    MAX_GUIDE_BYTES,
    MAX_PROGRESS_BYTES,
    GuideError,
    checklist_from_markdown,
    clean_captions,
    default_path,
    extract_guide,
    guide_fingerprint,
    list_guides,
    progress_path,
    read_guide_progress,
    read_transcript,
    slugify,
    write_guide,
    write_guide_progress,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

TRANSCRIPT = """\
Welcome back. Today we install a 200W solar panel on the RV roof.

Parts:
- One 200W solar panel
- Two MC4 cables
- A 30A charge controller

Tools:
- Drill
- 10mm wrench
- Multimeter

Step 1. Turn off the shore power and the inverter.
Step 2. Mount the panel on the roof with the brackets.
Step 3. Run the cables through the gland.
Warning: Do not connect the battery before you check the polarity.
Never drill into the roof without checking for wires.
Finally, connect the charge controller to the battery.
"""


class GuideTests(unittest.TestCase):
    def test_extracts_steps_parts_tools_and_safety(self):
        guide = extract_guide(TRANSCRIPT, title="Solar test", source="test.txt")

        self.assertEqual(guide.title, "Solar test")
        self.assertEqual(guide.source, "test.txt")
        self.assertTrue(
            any("Turn off the shore power" in step for step in guide.steps)
        )
        self.assertTrue(any("Mount the panel" in step for step in guide.steps))
        self.assertTrue(any("Run the cables" in step for step in guide.steps))
        self.assertTrue(
            any("connect the charge controller" in step for step in guide.steps)
        )
        self.assertIn("One 200W solar panel", guide.parts)
        self.assertIn("Multimeter", guide.tools)
        self.assertIn("solar", guide.safety)
        self.assertIn("roof", guide.safety)
        self.assertIn("battery", guide.safety)
        self.assertIn("electrical", guide.safety)
        warning_text = " ".join(guide.warnings)
        self.assertIn("Do not connect the battery", warning_text)
        self.assertIn("Never drill into the roof", warning_text)

        text = guide.markdown()
        self.assertIn("# Build guide: Solar test", text)
        self.assertIn("Source: test.txt", text)
        self.assertIn("## Safety checks", text)
        self.assertIn("## Warnings found", text)
        self.assertIn("## Parts and materials", text)
        self.assertIn("## Steps", text)
        self.assertIn("Every step below is unverified", text)
        self.assertIn("1. [ ]", text)
        self.assertIn("not a safety certification", text)
        self.assertIn("A video is not a manual.", text)

    def test_dedupes_and_caps_the_lists(self):
        duplicate = extract_guide(
            "Steps:\n1. Turn off the power.\n2. Turn off the power.\n"
        )
        self.assertEqual(len(duplicate.steps), 1)

        many = "Steps:\n" + "\n".join(
            f"{index}. Turn off device {index} at the breaker."
            for index in range(1, 60)
        )
        self.assertEqual(len(extract_guide(many).steps), 40)

    def test_empty_or_unusable_input_is_refused(self):
        with self.assertRaises(GuideError):
            extract_guide("")
        with self.assertRaises(GuideError):
            extract_guide("just a chat with no build instructions at all")

    def test_write_refuses_overwrite_and_lists_guides(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            self.assertTrue(target.is_file())
            self.assertIn("## Steps", target.read_text(encoding="utf-8"))

            with self.assertRaisesRegex(GuideError, "already exists"):
                write_guide(guide, target)
            write_guide(guide, target, force=True)

            rows = list_guides(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["title"], "Roof Solar")
            self.assertEqual(rows[0]["path"], target.relative_to(root).as_posix())

    def test_force_write_replaces_a_symlink_without_following_it(self):
        if os.name != "posix":
            self.skipTest("symlink test needs POSIX")
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root = Path(temp)
            outside_file = Path(outside) / "outside.md"
            outside_file.write_text("keep me\n", encoding="utf-8")
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            target.parent.mkdir(parents=True)
            target.symlink_to(outside_file)

            write_guide(guide, target, force=True)

            self.assertEqual(outside_file.read_text(encoding="utf-8"), "keep me\n")
            self.assertFalse(target.is_symlink())
            self.assertIn("# Build guide: Roof Solar", target.read_text(encoding="utf-8"))

    def test_markdown_round_trips_to_an_interactive_checklist(self):
        guide = extract_guide(TRANSCRIPT, title="Solar test", source="test.txt")
        parsed = checklist_from_markdown(guide.markdown(), "fallback")

        self.assertEqual(parsed["title"], "Solar test")
        self.assertEqual(parsed["source"], "test.txt")
        self.assertEqual(parsed["start_checks"], list(guide.start_checks()))
        self.assertEqual(parsed["warnings"], list(guide.warnings))
        self.assertEqual(parsed["parts"], list(guide.parts))
        self.assertEqual(parsed["tools"], list(guide.tools))
        self.assertEqual(parsed["steps"], list(guide.steps))
        self.assertEqual(
            parsed["unsafe"],
            [
                {"text": text, "reasons": list(reasons)}
                for text, reasons in guide.unsafe
            ],
        )

    def test_placeholders_do_not_become_checklist_items(self):
        guide = extract_guide("1. Turn off the shore power.\n")
        parsed = checklist_from_markdown(guide.markdown())
        self.assertEqual(parsed["parts"], [])
        self.assertEqual(parsed["tools"], [])
        self.assertEqual(parsed["steps"], ["Turn off the shore power."])

    def test_progress_is_a_small_private_file_beside_the_markdown(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            markdown = target.read_text(encoding="utf-8")
            checklist = checklist_from_markdown(markdown)
            digest = guide_fingerprint(checklist)
            last_check = len(checklist["start_checks"]) - 1

            saved = write_guide_progress(
                target,
                digest,
                {"checks": [last_check, 0, 0], "steps": [1]},
                checklist,
            )

            path = progress_path(target)
            self.assertEqual(path.name, "roof-solar.progress.json")
            self.assertTrue(path.is_file())
            self.assertEqual(saved["file"], path.name)
            self.assertEqual(saved["marks"]["checks"], [0, last_check])
            self.assertEqual(saved["marks"]["steps"], [1])
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("# Build guide", text)
            self.assertLess(len(text), 4000)
            self.assertLess(path.stat().st_size, MAX_PROGRESS_BYTES)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

            opened = read_guide_progress(target, digest, checklist)
            self.assertEqual(opened["marks"]["checks"], [0, last_check])
            self.assertEqual(opened["marks"]["steps"], [1])
            self.assertTrue(opened["updated_at"].endswith("Z"))

            stale = read_guide_progress(target, "0" * 64, checklist)
            self.assertEqual(stale["marks"]["checks"], [])

            wrong = dict(checklist)
            wrong["steps"] = []
            self.assertEqual(
                read_guide_progress(target, digest, wrong)["marks"]["steps"],
                [],
            )

            write_guide(guide, target, force=True)
            self.assertFalse(
                progress_path(target).exists(),
                "a forced rebuild starts with no marks",
            )

    def test_forced_rebuild_reports_when_old_marks_cannot_be_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            progress_path(target).mkdir()

            with self.assertRaisesRegex(
                GuideError, "old marks could not be cleared"
            ):
                write_guide(guide, target, force=True)

            self.assertIn(
                "# Build guide: Roof Solar", target.read_text(encoding="utf-8")
            )

    def test_progress_rejects_bad_marks_and_ignores_bad_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            markdown = target.read_text(encoding="utf-8")
            checklist = checklist_from_markdown(markdown)
            digest = guide_fingerprint(checklist)

            for marks in (
                {"steps": [999]},
                {"steps": [True]},
                {"steps": ["0"]},
                {"unknown": []},
                {"steps": "0"},
                None,
            ):
                with self.assertRaises(GuideError):
                    write_guide_progress(target, digest, marks, checklist)

            path = progress_path(target)
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(read_guide_progress(target, digest, checklist)["marks"]["steps"], [])

            path.write_text(
                "[" * 1200 + "0" + "]" * 1200, encoding="utf-8"
            )
            self.assertEqual(read_guide_progress(target, digest, checklist)["marks"]["steps"], [])

            path.write_bytes(b"x" * (MAX_PROGRESS_BYTES + 1))
            self.assertEqual(read_guide_progress(target, digest, checklist)["marks"]["steps"], [])

            if os.name == "posix":
                outside = root / "outside-progress.json"
                outside.write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "guide": target.name,
                            "sha256": digest,
                            "marks": {"steps": [0]},
                        }
                    ),
                    encoding="utf-8",
                )
                path.unlink()
                path.symlink_to(outside)
                self.assertEqual(
                    read_guide_progress(target, digest, checklist)["marks"]["steps"],
                    [],
                )

    def test_empty_progress_clears_marks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            markdown = target.read_text(encoding="utf-8")
            checklist = checklist_from_markdown(markdown)
            digest = guide_fingerprint(checklist)

            write_guide_progress(target, digest, {"steps": [0]}, checklist)
            write_guide_progress(target, digest, {}, checklist)

            opened = read_guide_progress(target, digest, checklist)
            self.assertTrue(all(not values for values in opened["marks"].values()))

    def test_older_progress_revision_cannot_overwrite_a_newer_save(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            markdown = target.read_text(encoding="utf-8")
            checklist = checklist_from_markdown(markdown)
            digest = guide_fingerprint(checklist)

            newest = write_guide_progress(
                target,
                digest,
                {"steps": [0, 1]},
                checklist,
                session="page-1",
                revision=2,
                base_marks={},
                base_revision=0,
            )
            self.assertEqual(newest["marks"]["steps"], [0, 1])

            stale = write_guide_progress(
                target,
                digest,
                {"steps": [0]},
                checklist,
                session="page-1",
                revision=1,
                base_marks={"steps": [0, 1]},
                base_revision=newest["revision"],
            )
            self.assertEqual(stale["marks"]["steps"], [0, 1])
            self.assertEqual(
                read_guide_progress(target, digest, checklist)["marks"]["steps"],
                [0, 1],
            )

            other_page = write_guide_progress(
                target,
                digest,
                {"steps": [0]},
                checklist,
                session="page-2",
                revision=1,
                base_marks=newest["marks"],
                base_revision=newest["revision"],
            )
            self.assertEqual(other_page["marks"]["steps"], [0])

            for revision in (-1, True, "2"):
                with self.assertRaises(GuideError):
                    write_guide_progress(
                        target,
                        digest,
                        {"steps": [0]},
                        checklist,
                        session="page-1",
                        revision=revision,
                        base_marks={},
                        base_revision=0,
                    )

            with self.assertRaisesRegex(GuideError, "base revision"):
                write_guide_progress(
                    target,
                    digest,
                    {"steps": [0]},
                    checklist,
                    session="page-1",
                    revision=4,
                    base_marks={},
                    base_revision=-1,
                )

            with self.assertRaises(GuideError):
                write_guide_progress(
                    target,
                    digest,
                    {"steps": [0]},
                    checklist,
                    session="page-1",
                    revision=5,
                    base_marks={"steps": [999]},
                    base_revision=0,
                )

    def test_concurrent_progress_sessions_merge_marks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            write_guide(guide, target)
            markdown = target.read_text(encoding="utf-8")
            checklist = checklist_from_markdown(markdown)
            digest = guide_fingerprint(checklist)

            first = write_guide_progress(
                target,
                digest,
                {"steps": [0]},
                checklist,
                session="tab-a",
                revision=1,
                base_marks={},
                base_revision=0,
            )
            self.assertEqual(first["marks"]["steps"], [0])
            self.assertFalse(first["merged"])

            second = write_guide_progress(
                target,
                digest,
                {"steps": [1]},
                checklist,
                session="tab-b",
                revision=1,
                base_marks={},
                base_revision=0,
            )
            self.assertEqual(
                second["marks"]["steps"],
                [0, 1],
                "a second tab keeps the first tab's mark",
            )
            self.assertEqual(second["revision"], first["revision"] + 1)
            self.assertTrue(second["merged"])

            third = write_guide_progress(
                target,
                digest,
                {},
                checklist,
                session="tab-a",
                revision=2,
                base_marks=first["marks"],
                base_revision=first["revision"],
            )
            self.assertEqual(
                third["marks"]["steps"],
                [1],
                "unchecking one item keeps another tab's new item",
            )
            self.assertTrue(third["merged"])
            self.assertEqual(
                read_guide_progress(target, digest, checklist)["marks"]["steps"],
                [1],
            )

    def test_list_guides_skips_oversized_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guides = root / ".offgrid" / "guides"
            guides.mkdir(parents=True)
            (guides / "small.md").write_text(
                "# Build guide: Small\n", encoding="utf-8"
            )
            (guides / "large.md").write_bytes(
                b"# Build guide: Large\n" + b"x" * (MAX_GUIDE_BYTES + 1)
            )

            rows = list_guides(root)

            self.assertEqual([row["title"] for row in rows], ["Small"])

    def test_a_symlinked_guides_dir_does_not_list_outside_files(self):
        if os.name != "posix":
            self.skipTest("symlink test needs POSIX")
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root = Path(temp)
            (root / ".offgrid").mkdir()
            (Path(outside) / "secret.md").write_text(
                "# Build guide: Secret\n", encoding="utf-8"
            )
            (root / ".offgrid" / "guides").symlink_to(
                Path(outside), target_is_directory=True
            )

            self.assertEqual(list_guides(root), [])

    def test_concurrent_writes_cannot_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            guide = extract_guide(TRANSCRIPT, title="Roof Solar", source="test.txt")
            target = default_path(root, guide.title)
            barrier = threading.Barrier(2)
            outcomes = []

            def attempt():
                barrier.wait()
                try:
                    write_guide(guide, target)
                except GuideError:
                    outcomes.append("blocked")
                else:
                    outcomes.append("saved")

            threads = [threading.Thread(target=attempt) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertCountEqual(outcomes, ["saved", "blocked"])
            self.assertIn("# Build guide: Roof Solar", target.read_text(encoding="utf-8"))

    def test_unsafe_instructions_are_flagged_not_checklisted(self):
        guide = extract_guide(
            """1. Connect the generator to the house panel without a transfer switch.
2. Bypass the fuse because it keeps blowing.
3. Use undersized wire to save money.
4. Wire it without a fuse.
5. Use a suicide cord.
6. Plug the generator into the dryer outlet.
7. Bypass the BMS.
8. Run the generator in the garage.
9. Check the propane leak with a flame.
10. Cut the ground wire.
11. Put in a bigger breaker.
12. Connect the battery backwards.
13. Use a male-to-male cord.
14. Use a penny in the fuse box.
15. Bypass the LVD.
16. Run the generator in the RV.
17. Turn off the shore power.
18. Connect the wire to the breaker.
19. Check the propane line with soapy water.
"""
        )
        self.assertEqual(len(guide.unsafe), 16)
        self.assertEqual(
            guide.steps,
            (
                "Turn off the shore power.",
                "Connect the wire to the breaker.",
                "Check the propane line with soapy water.",
            ),
        )
        reasons = " ".join(reason for _, items in guide.unsafe for reason in items)
        self.assertIn("transfer switch", reasons)
        self.assertIn("Undersized wire", reasons)
        self.assertIn("no overload protection", reasons)
        self.assertIn("suicide cord", reasons)
        self.assertIn("dryer or range outlet", reasons)
        self.assertIn("BMS", reasons)
        self.assertIn("carbon monoxide", reasons)
        self.assertIn("Reversed battery", reasons)
        self.assertIn("male-to-male", reasons)
        self.assertIn("penny", reasons)
        self.assertIn("low-voltage", reasons)
        self.assertIn("flame", reasons)
        self.assertIn("ground", reasons)
        self.assertIn("larger or higher-rated", reasons)
        text = guide.markdown()
        self.assertIn("## Unsafe instructions found", text)
        self.assertIn("Do not follow these", text)
        self.assertIn("Undersized wire can overheat", text)
        payload = guide.as_dict()
        self.assertEqual(payload["unsafe"][0]["text"], guide.unsafe[0][0])

    def test_negative_warnings_are_not_unsafe(self):
        guide = extract_guide(
            "Never bypass the fuse.\n"
            "Do not use undersized wire.\n"
            "You should never bypass the fuse.\n"
            "Make sure you never bypass the fuse.\n"
            "You must not remove the ground wire.\n"
            "Warning: You should never backfeed the panel.\n"
            "Bypassing the fuse is dangerous.\n"
            "Backfeeding is dangerous.\n"
            "Cutting the ground wire is dangerous.\n"
        )
        self.assertEqual(guide.unsafe, ())
        self.assertEqual(guide.steps, ())
        self.assertEqual(len(guide.warnings), 9)

    def test_inflected_and_panel_hazards_are_flagged(self):
        guide = extract_guide(
            """1. Wiring it without a fuse.
2. Cutting the ground wire.
3. Removing the ground.
4. Increasing the breaker size.
5. Use a fuse with a higher rating.
6. Connect the generator to the house panel.
7. Connect the generator to the house panel with a transfer switch.
"""
        )
        self.assertEqual(len(guide.unsafe), 6)
        self.assertEqual(
            guide.steps,
            ("Connect the generator to the house panel with a transfer switch.",),
        )
        reasons = " ".join(reason for _, items in guide.unsafe for reason in items)
        self.assertIn("no overload protection", reasons)
        self.assertIn("safety path", reasons)
        self.assertIn("larger or higher-rated", reasons)
        self.assertIn("without a transfer switch", reasons)

    def test_warning_list_is_not_silently_capped(self):
        many = "\n".join(
            f"Warning: avoid hazard {index}." for index in range(1, 26)
        )
        guide = extract_guide(many)
        self.assertEqual(len(guide.warnings), 25)

    def test_unsafe_list_is_not_silently_capped(self):
        many = "\n".join(
            f"{index}. Bypass the fuse number {index}." for index in range(1, 26)
        )
        guide = extract_guide(many)
        self.assertEqual(len(guide.unsafe), 25)

    def test_warnings_are_not_also_steps(self):
        guide = extract_guide(
            "Warning: Do not connect the battery before you check the polarity."
        )
        self.assertEqual(len(guide.warnings), 1)
        self.assertEqual(guide.steps, ())
        self.assertEqual(guide.unsafe, ())

        steps = extract_guide(
            "Turn off the shore power. Check the battery voltage before you start."
        )
        self.assertEqual(len(steps.steps), 2)
        self.assertEqual(steps.warnings, ())

    def test_filler_inline_lists_and_tool_names_do_not_become_noise(self):
        guide = extract_guide(
            """Let me show you how to install this.
This video is sponsored by Acme Tools.
I used a drill for the pilot holes.
Parts: solar panel, MC4 cables, charge controller.
Tools: drill, 10mm wrench.
You will need a multimeter and a crimper.
Drill the pilot holes.
Take a look at the wiring.
Use code SAVE10 for ten percent off.
Turn off the shore power.
"""
        )
        self.assertEqual(
            guide.parts, ("solar panel", "MC4 cables", "charge controller")
        )
        self.assertEqual(
            guide.tools[:2], ("drill", "10mm wrench")
        )
        self.assertTrue(any("multimeter" in tool for tool in guide.tools))
        self.assertTrue(any("crimper" in tool for tool in guide.tools))
        self.assertEqual(
            guide.steps, ("Drill the pilot holes.", "Turn off the shore power.")
        )
        for items in (guide.steps, guide.parts, guide.tools, guide.warnings):
            joined = " ".join(items).lower()
            self.assertNotIn("sponsored", joined)
            self.assertNotIn("save10", joined)
            self.assertNotIn("take a look", joined)

    def test_captions_are_cleaned(self):
        captions = """WEBVTT

1
00:00:01,000 --> 00:00:03,000
Turn off the shore power.

2
00:00:03,000 --> 00:00:05,000
<font color="white">Mount the panel</font> on the roof.
"""
        self.assertEqual(
            clean_captions(captions),
            "Turn off the shore power.\nMount the panel on the roof.",
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tutorial.srt"
            path.write_text(captions, encoding="utf-8")
            text = read_transcript(path)
        self.assertIn("Mount the panel on the roof.", text)
        self.assertNotIn("00:00", text)

    def test_slugify_and_binary_transcript(self):
        self.assertEqual(slugify("200W Solar / Roof"), "200w-solar-roof")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.txt"
            path.write_bytes(b"text\x00binary")
            with self.assertRaisesRegex(GuideError, "binary"):
                read_transcript(path)


class GuideCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.transcript = self.root / "tutorial.txt"
        self.transcript.write_text(TRANSCRIPT, encoding="utf-8")

    def run_cli(self, *args, input_text=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["NO_COLOR"] = "1"
        options = {
            "cwd": str(self.root),
            "env": env,
            "capture_output": True,
            "text": True,
            "timeout": 90,
        }
        if input_text is None:
            options["stdin"] = subprocess.DEVNULL
        else:
            options["input"] = input_text
        return subprocess.run([sys.executable, "-m", "offgrid", *args], **options)

    def test_cli_writes_a_guide_and_refuses_to_replace_it(self):
        proc = self.run_cli(
            "guide", "--file", "tutorial.txt", "--name", "Roof Solar"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        guide_path = self.root / ".offgrid" / "guides" / "roof-solar.md"
        self.assertTrue(guide_path.is_file())
        text = guide_path.read_text(encoding="utf-8")
        self.assertIn("# Build guide: Roof Solar", text)
        self.assertIn("Turn off the shore power", text)
        self.assertIn("draft", proc.stdout.lower())

        again = self.run_cli(
            "guide", "--file", "tutorial.txt", "--name", "Roof Solar"
        )
        self.assertEqual(again.returncode, 1)
        self.assertIn("already exists", again.stderr)

        payload = self.run_cli(
            "guide", "--file", "tutorial.txt", "--json", "--force"
        )
        self.assertEqual(payload.returncode, 0, payload.stderr + payload.stdout)
        data = json.loads(payload.stdout)
        self.assertEqual(data["relative_path"], ".offgrid/guides/tutorial.md")
        self.assertTrue(data["steps"])
        self.assertIn("roof", data["safety"])

    def test_cli_reads_stdin_and_refuses_an_outside_path(self):
        piped = self.run_cli("guide", "--name", "Piped", input_text=TRANSCRIPT)
        self.assertEqual(piped.returncode, 0, piped.stderr + piped.stdout)
        self.assertTrue(
            (self.root / ".offgrid" / "guides" / "piped.md").is_file()
        )

        escape = self.run_cli(
            "guide", "--text", TRANSCRIPT, "--out", "../escape.md"
        )
        self.assertEqual(escape.returncode, 2)
        self.assertIn("outside the workspace", escape.stderr)


if __name__ == "__main__":
    unittest.main()
