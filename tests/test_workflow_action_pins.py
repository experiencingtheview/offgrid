"""Pinned GitHub Actions in every workflow.

A third-party action referenced by a moving tag can change without a commit in
this repository.  Every external ``uses:`` line must name a full commit SHA and
keep a ``# vN`` comment that says which major version it came from.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<target>[^\s#]+)(?P<rest>.*)$")
PINNED_ACTION = re.compile(
    r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[^@\s]+)?@[0-9a-f]{40}$"
)
VERSION_COMMENT = re.compile(r"#\s*v[0-9]+\s*$")


class WorkflowActionPinTests(unittest.TestCase):
    def test_workflow_files_exist(self):
        workflows = sorted(WORKFLOW_DIR.glob("*.yml"))
        self.assertTrue(workflows)
        self.assertIn("tests.yml", [path.name for path in workflows])

    def test_every_third_party_action_is_pinned_to_a_commit_sha(self):
        checked = 0
        for workflow in sorted(WORKFLOW_DIR.glob("*.yml")):
            text = workflow.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                match = USES_LINE.match(line)
                if not match:
                    continue
                target = match.group("target").strip("'\"")
                if target.startswith("./"):
                    continue
                checked += 1
                with self.subTest(workflow=workflow.name, line=number, target=target):
                    self.assertRegex(
                        target,
                        PINNED_ACTION,
                        f"{workflow.name}:{number} must pin the action to a "
                        "40-character lowercase commit SHA, not a tag",
                    )
                    self.assertRegex(
                        match.group("rest"),
                        VERSION_COMMENT,
                        f"{workflow.name}:{number} must end with a '# vN' "
                        "version comment",
                    )
        self.assertGreater(checked, 0)

    def test_version_comments_match_action_majors(self):
        expected = {
            "actions/checkout": "v4",
            "actions/setup-python": "v5",
            "actions/setup-node": "v4",
            "actions/upload-artifact": "v4",
            "actions/download-artifact": "v4",
        }
        seen = {}
        for workflow in sorted(WORKFLOW_DIR.glob("*.yml")):
            for line in workflow.read_text(encoding="utf-8").splitlines():
                match = USES_LINE.match(line)
                if not match:
                    continue
                target = match.group("target").strip("'\"")
                if target.startswith("./"):
                    continue
                name = target.partition("@")[0]
                comment = VERSION_COMMENT.search(match.group("rest"))
                if comment is not None:
                    seen.setdefault(name, set()).add(comment.group(0).strip())
        for name, major in expected.items():
            with self.subTest(action=name):
                self.assertEqual(seen.get(name), {f"# {major}"})


if __name__ == "__main__":
    unittest.main()
