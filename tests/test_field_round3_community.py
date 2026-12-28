"""Tests for the Round 3 community-layer field tools."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from offgrid import (
    cli,
    field_apprentice,
    field_certpath,
    field_classusb,
    field_doctoring,
    field_emergencycard,
    field_lowpower,
    field_meshmap,
    field_mode,
    field_packreviews,
    field_sources,
    field_waterbudget,
)
from offgrid import field_pack
from offgrid.field_convoy import Convoy
from offgrid.learning_game import LearningGame
from offgrid.field_telepathy import KINDS as TELEPATHY_KINDS
from offgrid.field_telepathy import Telepathy

COMMANDS = (
    "mesh-map",
    "skill-swap",
    "pack-reviews",
    "class-in-a-box",
    "certification-path",
    "apprentice-mode",
    "blackout-mode",
    "water-budget",
    "doctoring",
    "emergency-card",
)

MODULES = (
    "field_meshmap.py",
    "field_skillswap.py",
    "field_packreviews.py",
    "field_classusb.py",
    "field_certpath.py",
    "field_apprentice.py",
    "field_lowpower.py",
    "field_waterbudget.py",
    "field_doctoring.py",
    "field_emergencycard.py",
)

SAFETY_MODULES = (
    field_meshmap,
    field_lowpower,
    field_waterbudget,
    field_certpath,
    field_apprentice,
    field_packreviews,
    field_classusb,
    field_doctoring,
    field_emergencycard,
)

BANNED_IMPORTS = (
    "import urllib",
    "import requests",
    "import socket",
    "import http.client",
    "import ftplib",
    "import smtplib",
    "import imaplib",
    "from urllib",
    "from http",
    "from requests",
    "from socket",
)


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _ws(root, *argv):
    code, out, err = _run([*argv, "--workspace", str(root), "--json"])
    try:
        data = json.loads(out) if out.strip() else {}
    except ValueError as exc:
        raise AssertionError(f"not JSON for {argv}: {out!r} {err!r}") from exc
    return code, data


def _pair_rigs(*roots, radio):
    owner = Convoy(roots[0], radio_path=radio)
    created = owner.create("Neighborhood", "Rig One")
    if not created.get("in_convoy"):
        raise AssertionError("convoy create failed")
    invite = owner.invite_code()
    for index, root in enumerate(roots[1:], start=2):
        joined = Convoy(root, radio_path=radio).join(
            invite, consent=True, label=f"Rig {index}"
        )
        if not joined.get("in_convoy"):
            raise AssertionError("convoy join failed")


def _make_pack(base: Path) -> Path:
    app = base / "pack-source-app"
    (app / "models").mkdir(parents=True, exist_ok=True)
    workspace = base / "pack-source-workspace"
    library = workspace / "offgrid-library" / "notes"
    library.mkdir(parents=True, exist_ok=True)
    (library / "water.md").write_text("# Water\nBoil first.\n", encoding="utf-8")
    pack = base / "test-pack"
    field_pack.build_pack(
        app,
        pack,
        version="test-v1",
        platform="any",
        created="2026-01-02T03:04:05Z",
        workspace=workspace,
        models=[],
        library_files=["notes/water.md"],
        include_runtime=False,
    )
    return pack


class CommunityRegistrationTests(unittest.TestCase):
    def test_commands_registered_and_have_help(self) -> None:
        parser = cli.build_parser()
        for name in COMMANDS:
            with self.subTest(name=name):
                self.assertIn(name, cli.COMMANDS)
                self.assertIn(f"offgrid {name}", cli.HELP)
                self.assertTrue(callable(cli.COMMANDS[name]))
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        parser.parse_args([name, "--help"])
                    self.assertEqual(ctx.exception.code, 0)

    def test_modules_have_no_network_imports(self) -> None:
        root = Path(__file__).resolve().parent.parent / "offgrid"
        for filename in MODULES:
            text = (root / filename).read_text(encoding="utf-8")
            for needle in BANNED_IMPORTS:
                with self.subTest(module=filename, needle=needle):
                    self.assertNotIn(needle, text)

    def test_all_safety_sources_are_official_and_blocks_are_complete(self) -> None:
        for module in SAFETY_MODULES:
            with self.subTest(module=module.__name__):
                block = module.SAFETY
                for key in ("hazard", "why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
                    self.assertTrue(block.get(key), key)
                self.assertEqual(
                    [row["id"] for row in block["sources"]],
                    list(module.SOURCE_IDS),
                )
                for source_id in module.SOURCE_IDS:
                    self.assertIn(source_id, field_sources.SOURCES)
                for row in block["sources"]:
                    self.assertTrue(row["url"].startswith("https://"), row["url"])
                    host = row["url"].split("/")[2].lower()
                    self.assertTrue(
                        any(
                            host == allowed or host.endswith("." + allowed)
                            for allowed in field_sources.OFFICIAL_HOSTS
                        ),
                        f"{source_id} host is not official: {host}",
                    )
                    for key in ("publisher", "title", "supports"):
                        self.assertTrue(row[key].strip(), key)

    def test_status_safety_and_sources_work_for_all_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for command in COMMANDS:
                with self.subTest(command=command):
                    code, data = _ws(root, command, "status")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["ok"])
                    self.assertTrue(data["safety"]["stop_and_get_help"])
                    code, data = _ws(root, command, "safety")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["stop_and_get_help"])
                    self.assertTrue(data["sources"])
                    code, data = _ws(root, command, "sources")
                    self.assertEqual(code, 0, data)
                    self.assertTrue(data["sources"])
                    for row in data["sources"]:
                        self.assertTrue(row["url"].startswith("https://"))


class MeshMapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_consent_location_opt_in_and_revocation(self) -> None:
        code, data = _ws(self.root, "mesh-map", "node-add", "North hub", "--consent-by", "Sam")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "mesh-map",
            "node-add",
            "North hub",
            "--kind",
            "service",
            "--services",
            "solar, radio",
            "--area",
            "North",
            "--grid",
            "B3",
            "--consent",
            "--consent-by",
            "Sam",
        )
        self.assertEqual(code, 0, data)
        node = data["node"]
        node_id = node["id"]
        self.assertIsNone(node["location"])
        self.assertFalse(node["location_consent"])
        code, data = _ws(self.root, "mesh-map", "location-set", node_id, "--lat", "40.1", "--lon", "-105.2")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "mesh-map",
            "location-set",
            node_id,
            "--lat",
            "40.1",
            "--lon",
            "-105.2",
            "--location-consent",
        )
        self.assertEqual(code, 0, data)
        self.assertEqual(data["node"]["location"], {"lat": 40.1, "lon": -105.2})

        code, data = _ws(self.root, "mesh-map", "location-revoke", node_id)
        self.assertEqual(code, 0, data)
        self.assertIsNone(data["node"]["location"])
        self.assertFalse(data["node"]["location_consent"])

        code, data = _ws(
            self.root,
            "mesh-map",
            "location-set",
            node_id,
            "--lat",
            "40.2",
            "--lon",
            "-105.3",
            "--location-consent",
        )
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "mesh-map", "node-revoke", node_id)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["node"]["content_hidden"])
        self.assertFalse(data["node"]["location_consent"])
        code, data = _ws(self.root, "mesh-map", "node-reconsent", node_id, "--consent", "--consent-by", "Sam")
        self.assertEqual(code, 0, data)
        self.assertIsNone(data["node"]["location"])
        self.assertFalse(data["node"]["location_consent"])
        code, data = _ws(self.root, "mesh-map", "node-list", "--all")
        self.assertEqual(len(data["nodes"]), 1)
        self.assertEqual(data["nodes"][0]["name"], "North hub")

    def test_paired_mesh_hides_unconsented_and_revoked_peers(self) -> None:
        rig_a = self.root / "rig-a"
        rig_b = self.root / "rig-b"
        rig_a.mkdir()
        rig_b.mkdir()
        radio = self.root / "radio.jsonl"
        _pair_rigs(rig_a, rig_b, radio=radio)
        peer = Telepathy(rig_b, radio_path=radio)
        peer.share("status", True, consent=True)
        peer.send_status("hub online")
        code, data = _ws(rig_a, "mesh-map", "receive", "--radio", str(radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["node_count"], 0)
        self.assertEqual(data["mesh_peers"], [])
        self.assertEqual(data["reachable_count"], 0)
        code, out, _ = _run(["mesh-map", "status", "--workspace", str(rig_a), "--radio", str(radio)])
        self.assertEqual(code, 0)
        self.assertNotIn("Rig 2", out)

        code, data = _ws(
            rig_a,
            "mesh-map",
            "node-add",
            "Rig 2",
            "--area",
            "North",
            "--services",
            "radio",
            "--consent",
            "--consent-by",
            "Rig 2",
        )
        self.assertEqual(code, 0, data)
        node_id = data["node"]["id"]
        code, data = _ws(rig_a, "mesh-map", "receive", "--radio", str(radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["node_count"], 1)
        self.assertEqual(data["reachable_count"], 1)
        self.assertEqual(len(data["mesh_peers"]), 1)
        node = data["nodes"][0]
        self.assertTrue(node["reachable"])
        self.assertEqual(node["freshness"], "fresh")
        self.assertIsNone(node["location"])
        self.assertEqual(node["mesh_status"]["text"], "hub online")
        self.assertIn("last valid radio packet", data["last_heard_note"])
        self.assertIn("does not promise", data["coverage_note"].lower())
        self.assertNotIn("unmapped_peer_count", data)

        code, data = _ws(rig_a, "mesh-map", "node-revoke", node_id)
        self.assertEqual(code, 0, data)
        code, data = _ws(rig_a, "mesh-map", "receive", "--radio", str(radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["nodes"], [])
        self.assertEqual(data["mesh_peers"], [])
        self.assertEqual(data["reachable_count"], 0)
        code, out, _ = _run(["mesh-map", "status", "--workspace", str(rig_a), "--radio", str(radio)])
        self.assertEqual(code, 0)
        self.assertNotIn("Rig 2", out)
        self.assertNotIn("not on the consent map", out)

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_meshmap, "MAX_NODES", 1):
            code, data = _ws(self.root, "mesh-map", "node-add", "One", "--consent", "--consent-by", "A")
            self.assertEqual(code, 0, data)
            code, data = _ws(self.root, "mesh-map", "node-add", "Two", "--consent", "--consent-by", "B")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            self.assertIn("no nodes were deleted", data["error"])
            code, data = _ws(self.root, "mesh-map", "node-list", "--all")
            self.assertEqual(len(data["nodes"]), 1)


class SkillSwapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_board_matches_swaps_and_revocation(self) -> None:
        code, data = _ws(self.root, "skill-swap", "neighbor-add", "Maya", "--offered", "Cooking", "--consent-by", "Maya")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "skill-swap",
            "neighbor-add",
            "Maya",
            "--offered",
            "Cooking, First aid",
            "--needed",
            "Solar repair",
            "--contact-preference",
            "Ask at the gate",
            "--consent",
            "--consent-by",
            "Maya",
        )
        self.assertEqual(code, 0, data)
        maya = data["neighbor"]["id"]
        code, data = _ws(
            self.root,
            "skill-swap",
            "neighbor-add",
            "Noah",
            "--offered",
            "solar repair",
            "--needed",
            "cooking",
            "--consent",
            "--consent-by",
            "Noah",
        )
        self.assertEqual(code, 0, data)
        noah = data["neighbor"]["id"]
        code, data = _ws(self.root, "skill-swap", "board")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["opt_in_count"], 2)
        self.assertFalse(data["money_involved"])
        self.assertFalse(data["prices_recorded"])
        code, data = _ws(self.root, "skill-swap", "match")
        self.assertEqual(code, 0, data)
        skills = sorted(row["skill"].casefold() for row in data["matches"])
        self.assertEqual(skills, ["cooking", "solar repair"])
        code, data = _ws(self.root, "skill-swap", "swap-add", "--from", maya, "--to", noah, "--skill", "Cooking")
        self.assertEqual(code, 0, data)
        self.assertFalse(data["money_involved"])
        self.assertEqual(data["swap"]["skill"], "Cooking")
        code, data = _ws(self.root, "skill-swap", "swap-add", "--from", maya, "--to", noah, "--skill", "Baking")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])

        code, data = _ws(self.root, "skill-swap", "neighbor-revoke", maya)
        self.assertEqual(code, 0, data)
        self.assertFalse(data["neighbor"]["consent"])
        self.assertTrue(data["neighbor"]["content_hidden"])
        code, data = _ws(self.root, "skill-swap", "swap-list")
        self.assertTrue(data["swaps"][0]["content_hidden"])
        code, data = _ws(self.root, "skill-swap", "match")
        self.assertEqual(data["matches"], [])
        raw = json.loads((self.root / ".offgrid" / "field" / "skillswap.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["swaps"][0]["from_name"], "Maya")
        code, data = _ws(self.root, "skill-swap", "neighbor-reconsent", maya, "--consent", "--consent-by", "Maya")
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "skill-swap", "swap-list")
        self.assertFalse(data["swaps"][0]["content_hidden"])
        self.assertEqual(data["swaps"][0]["from_name"], "Maya")

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_skill_swap_module(), "MAX_NEIGHBORS", 1):
            code, data = _ws(self.root, "skill-swap", "neighbor-add", "One", "--offered", "Cooking", "--consent", "--consent-by", "A")
            self.assertEqual(code, 0, data)
            code, data = _ws(self.root, "skill-swap", "neighbor-add", "Two", "--offered", "Repair", "--consent", "--consent-by", "B")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(self.root, "skill-swap", "neighbor-list", "--all")
            self.assertEqual(len(data["neighbors"]), 1)


def field_skill_swap_module():
    from offgrid import field_skillswap

    return field_skillswap


class PackReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.pack = _make_pack(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_signed_review_bundle_import_and_tamper(self) -> None:
        first = self.root / "reviews-a"
        first.mkdir()
        code, data = _ws(first, "pack-reviews", "key-create")
        self.assertEqual(code, 0, data)
        key_id = data["key_id"]
        code, data = _ws(
            first,
            "pack-reviews",
            "review-add",
            "--pack",
            str(self.pack),
            "--rating",
            "5",
            "--title",
            "Good offline pack",
            "--body",
            "Used it on a trip.",
            "--reviewer",
            "Alex",
        )
        self.assertEqual(code, 0, data)
        review = data["review"]
        self.assertTrue(review["signature_valid"])
        self.assertFalse(review["identity_verified"])
        self.assertEqual(review["rating"], 5)
        self.assertEqual(review["key_id"], key_id)
        seed = (first / ".offgrid" / "field" / "packreviews-key.txt").read_text(encoding="ascii").strip()
        self.assertNotIn(seed, json.dumps(data))
        code, data = _ws(first, "pack-reviews", "review-add", "--pack", str(self.pack), "--rating", "5.5", "--title", "Bad")
        self.assertEqual(code, 2)
        self.assertFalse(data["ok"])

        bundle = self.root / "bundle.json"
        code, data = _ws(first, "pack-reviews", "bundle-export", "--out", str(bundle))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["reviews"], 1)
        before = bundle.read_bytes()
        code, data = _ws(first, "pack-reviews", "bundle-export", "--out", str(bundle))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertEqual(bundle.read_bytes(), before)

        second = self.root / "reviews-b"
        second.mkdir()
        code, data = _ws(second, "pack-reviews", "bundle-import", "--bundle", str(bundle))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["imported"], 1)
        self.assertEqual(data["invalid_signatures"], 0)
        code, data = _ws(second, "pack-reviews", "bundle-import", "--bundle", str(bundle))
        self.assertEqual(data["imported"], 0)
        self.assertEqual(data["duplicates"], 1)
        code, data = _ws(second, "pack-reviews", "status")
        self.assertEqual(data["valid_signature_count"], 1)

        payload = json.loads(bundle.read_text(encoding="utf-8"))
        payload["reviews"][0]["title"] = "Changed title"
        tampered = self.root / "tampered.json"
        tampered.write_text(json.dumps(payload), encoding="utf-8")
        third = self.root / "reviews-c"
        third.mkdir()
        code, data = _ws(third, "pack-reviews", "bundle-import", "--bundle", str(tampered))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["imported"], 0)
        self.assertEqual(data["invalid_signatures"], 1)

        state_path = second / ".offgrid" / "field" / "packreviews.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["reviews"][0]["body"] = "Tampered local body"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        code, data = _ws(second, "pack-reviews", "review-show", state["reviews"][0]["id"])
        self.assertEqual(code, 0, data)
        self.assertFalse(data["review"]["signature_valid"])
        self.assertIn("Signature is not valid", data["review"]["signature_note"])

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_packreviews, "MAX_REVIEWS", 1):
            for title in ("First", "Second"):
                code, data = _ws(
                    self.root,
                    "pack-reviews",
                    "review-add",
                    "--pack",
                    str(self.pack),
                    "--rating",
                    "4",
                    "--title",
                    title,
                )
                if title == "First":
                    self.assertEqual(code, 0, data)
                else:
                    self.assertEqual(code, 1)
                    self.assertTrue(data["refused"])
            code, data = _ws(self.root, "pack-reviews", "review-list")
            self.assertEqual(len(data["reviews"]), 1)
            self.assertEqual(data["reviews"][0]["title"], "First")


class ClassInABoxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_build_verify_tamper_and_extra_file(self) -> None:
        code, data = _ws(self.root, "class-in-a-box", "courses")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["courses"])
        course = data["courses"][0]["id"]
        package = self.root / "course-package"
        code, data = _ws(self.root, "class-in-a-box", "build", "--course", course, "--out", str(package))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["lesson_count"], data["topic_count"])
        self.assertFalse(data["network_required"])
        self.assertEqual(data["executables"], 0)
        for name in ("index.html", "README.txt", "class-in-a-box.json"):
            self.assertTrue((package / name).is_file(), name)
        for path in package.rglob("*"):
            if path.is_file():
                self.assertIn(path.suffix, {".json", ".txt", ".html", ""})
        html_text = (package / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", html_text.lower())
        self.assertNotIn("<form", html_text.lower())
        self.assertNotIn("fetch(", html_text)
        manifest = json.loads((package / "class-in-a-box.json").read_text(encoding="utf-8"))
        self.assertFalse(manifest["network_required"])
        self.assertEqual(manifest["executables"], 0)
        lesson_files = [row for row in manifest["files"] if row["path"].startswith("lessons/")]
        self.assertEqual(len(lesson_files), data["lesson_count"] * 2)
        self.assertTrue(any(row["path"].endswith(".txt") for row in lesson_files))

        code, data = _ws(self.root, "class-in-a-box", "verify", str(package))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["checked_files"], len(manifest["files"]))

        occupied = self.root / "occupied"
        occupied.mkdir()
        keep = occupied / "keep.txt"
        keep.write_text("keep me", encoding="utf-8")
        code, data = _ws(self.root, "class-in-a-box", "build", "--course", course, "--out", str(occupied))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertEqual(keep.read_text(encoding="utf-8"), "keep me")

        package2 = self.root / "course-package-2"
        code, data = _ws(self.root, "class-in-a-box", "build", "--course", course, "--out", str(package2))
        self.assertEqual(code, 0, data)
        (package2 / "extra.txt").write_text("unexpected", encoding="utf-8")
        code, data = _ws(self.root, "class-in-a-box", "verify", str(package2))
        self.assertEqual(code, 2)
        self.assertIn("unexpected file", data["error"])
        (package2 / "extra.txt").unlink()

        index = package2 / "index.html"
        index.write_text(index.read_text(encoding="utf-8") + "tampered", encoding="utf-8")
        code, data = _ws(self.root, "class-in-a-box", "verify", str(package2))
        self.assertEqual(code, 2)
        self.assertIn("index.html", data["error"])

    def test_package_does_not_copy_personal_learning_profile(self) -> None:
        game = LearningGame(self.root)
        game.save_profile(
            {
                "goals": ["water"],
                "project": "SECRET-PROJECT-731",
                "region": "SECRET-REGION-731",
                "emergency_number": "+1 555 0199",
                "units": "metric",
            }
        )
        code, data = _ws(self.root, "class-in-a-box", "courses")
        self.assertEqual(code, 0, data)
        course = data["courses"][0]["id"]
        package = self.root / "profile-safe-package"
        code, data = _ws(self.root, "class-in-a-box", "build", "--course", course, "--out", str(package))
        self.assertEqual(code, 0, data)
        sentinels = (
            "SECRET-PROJECT-731",
            "SECRET-REGION-731",
            "+1 555 0199",
            "555 0199",
            "Your saved local emergency number",
            "Your saved region",
            "Your project:",
        )
        for path in package.rglob("*"):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for sentinel in sentinels:
                self.assertNotIn(sentinel, text, f"{sentinel!r} leaked into {path.name}")
        lesson_paths = sorted((package / "lessons").glob("*.json"))
        self.assertTrue(lesson_paths)
        lesson = json.loads(lesson_paths[0].read_text(encoding="utf-8"))
        self.assertEqual(
            lesson["local_note"],
            "Local manuals, local rules and local emergency services come first.",
        )
        self.assertEqual(game.profile()["project"], "SECRET-PROJECT-731")

    def test_verify_rejects_drive_paths_and_oversized_files(self) -> None:
        code, data = _ws(self.root, "class-in-a-box", "courses")
        course = data["courses"][0]["id"]
        package = self.root / "path-test-package"
        code, data = _ws(self.root, "class-in-a-box", "build", "--course", course, "--out", str(package))
        self.assertEqual(code, 0, data)
        manifest_path = package / "class-in-a-box.json"
        original = manifest_path.read_bytes()
        manifest = json.loads(original.decode("utf-8"))
        manifest["files"][0]["path"] = "C:/Windows/win.ini"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        code, data = _ws(self.root, "class-in-a-box", "verify", str(package))
        self.assertEqual(code, 2)
        self.assertIn("unsafe file path", data["error"])
        self.assertNotIn("size mismatch", data["error"])
        manifest_path.write_bytes(original)
        with mock.patch.object(field_classusb, "MAX_PACKAGE_FILE_BYTES", 10):
            code, data = _ws(self.root, "class-in-a-box", "verify", str(package))
        self.assertEqual(code, 2)
        self.assertIn("too large to verify", data["error"])
        with mock.patch.object(field_classusb, "MAX_MANIFEST_BYTES", 10):
            code, data = _ws(self.root, "class-in-a-box", "verify", str(package))
        self.assertEqual(code, 2)
        self.assertIn("class-in-a-box.json is too large", data["error"])


class CertPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_ordered_local_verification_revocation_and_consent(self) -> None:
        code, data = _ws(self.root, "certification-path", "path-add", "--name", "Water basics", "--description", "Home water")
        self.assertEqual(code, 0, data)
        path_id = data["path"]["id"]
        milestone_ids = []
        for title, criteria in (("Boil water", "Rolling boil for one minute"), ("Store water", "Clean covered container")):
            code, data = _ws(
                self.root,
                "certification-path",
                "milestone-add",
                "--path",
                path_id,
                "--title",
                title,
                "--criteria",
                criteria,
            )
            self.assertEqual(code, 0, data)
            milestone_ids.append(data["milestone"]["id"])
        code, data = _ws(self.root, "certification-path", "enroll", "--path", path_id, "--learner", "Alex")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "certification-path",
            "enroll",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--consent",
            "--consent-by",
            "Alex",
        )
        self.assertEqual(code, 0, data)
        self.assertTrue(data["enrollment"]["consent"])
        code, data = _ws(
            self.root,
            "certification-path",
            "verify",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--milestone",
            milestone_ids[1],
            "--verifier",
            "Sam",
            "--evidence",
            "saw it",
            "--confirm",
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "certification-path",
            "verify",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--milestone",
            milestone_ids[0],
            "--verifier",
            "alex",
            "--evidence",
            "self",
            "--confirm",
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "certification-path",
            "verify",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--milestone",
            milestone_ids[0],
            "--verifier",
            "Sam",
            "--evidence",
            "saw a rolling boil",
            "--confirm",
        )
        self.assertEqual(code, 0, data)
        first_verification = data["verification"]["id"]
        code, data = _ws(
            self.root,
            "certification-path",
            "verify",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--milestone",
            milestone_ids[1],
            "--verifier",
            "Sam",
            "--evidence",
            "saw clean covered tank",
            "--confirm",
        )
        self.assertEqual(code, 0, data)
        second_verification = data["verification"]["id"]
        code, data = _ws(self.root, "certification-path", "show", "--path", path_id)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["authority"], "none")
        self.assertTrue(data["not_a_certificate"])
        self.assertEqual(data["learners"][0]["completed"], 2)

        code, data = _ws(self.root, "certification-path", "verify-revoke", first_verification)
        self.assertEqual(code, 0, data)
        self.assertIn(second_verification, data["dependent_revoked"])
        code, data = _ws(self.root, "certification-path", "show", "--path", path_id)
        self.assertEqual(data["learners"][0]["completed"], 0)
        code, data = _ws(
            self.root,
            "certification-path",
            "verify",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--milestone",
            milestone_ids[1],
            "--verifier",
            "Sam",
            "--evidence",
            "again",
            "--confirm",
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        for milestone_id, evidence in ((milestone_ids[0], "boil again"), (milestone_ids[1], "store again")):
            code, data = _ws(
                self.root,
                "certification-path",
                "verify",
                "--path",
                path_id,
                "--learner",
                "Alex",
                "--milestone",
                milestone_id,
                "--verifier",
                "Sam",
                "--evidence",
                evidence,
                "--confirm",
            )
            self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "certification-path", "learner-revoke", "--path", path_id, "--learner", "Alex")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["hidden_verifications"], 2)
        code, data = _ws(self.root, "certification-path", "status")
        self.assertEqual(data["active_learner_count"], 0)
        self.assertEqual(data["revoked_learner_count"], 1)
        self.assertEqual(data["active_verification_count"], 0)
        self.assertEqual(data["revoked_verification_count"], 4)
        code, data = _ws(self.root, "certification-path", "show", "--path", path_id)
        self.assertEqual(data["learners"], [])
        raw = json.loads((self.root / ".offgrid" / "field" / "certpath.json").read_text(encoding="utf-8"))
        self.assertEqual(len(raw["verifications"]), 4)
        self.assertTrue(all(row["learner"] == "Alex" for row in raw["verifications"]))
        code, data = _ws(
            self.root,
            "certification-path",
            "learner-reconsent",
            "--path",
            path_id,
            "--learner",
            "Alex",
            "--consent",
            "--consent-by",
            "Alex",
        )
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "certification-path", "status")
        self.assertEqual(data["active_learner_count"], 1)
        self.assertEqual(data["active_verification_count"], 2)
        self.assertEqual(data["revoked_verification_count"], 2)
        code, data = _ws(self.root, "certification-path", "show", "--path", path_id)
        self.assertEqual(data["learners"][0]["completed"], 2)

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_certpath, "MAX_PATHS", 1):
            code, data = _ws(self.root, "certification-path", "path-add", "--name", "One")
            self.assertEqual(code, 0, data)
            code, data = _ws(self.root, "certification-path", "path-add", "--name", "Two")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(self.root, "certification-path", "status")
            self.assertEqual(data["path_count"], 1)


class ApprenticeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_guided_session_steps_stop_complete_and_name_revocation(self) -> None:
        code, data = _ws(self.root, "apprentice-mode", "tasks")
        self.assertEqual(code, 0, data)
        self.assertEqual(len(data["tasks"]), len(field_mode.field_checklists()))
        task = data["tasks"][0]
        task_id = task["id"]
        self.assertTrue(task["steps"])
        self.assertTrue(task["stop_conditions"])
        code, data = _ws(self.root, "apprentice-mode", "start", "--task", task_id, "--apprentice", "Alex", "--mentor", "Sam")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "apprentice-mode",
            "start",
            "--task",
            task_id,
            "--apprentice",
            "Alex",
            "--mentor",
            "Sam",
            "--consent",
            "--consent-by",
            "Alex",
        )
        self.assertEqual(code, 0, data)
        session = data["session"]
        session_id = session["id"]
        self.assertEqual(len(session["steps"]), len(task["steps"]))
        self.assertEqual(session["stop_lines"], task["stop_conditions"])
        code, data = _ws(self.root, "apprentice-mode", "step-done", session_id, "--step", "2")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(self.root, "apprentice-mode", "complete", session_id, "--confirm")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        for number in range(1, len(session["steps"]) + 1):
            code, data = _ws(self.root, "apprentice-mode", "step-done", session_id, "--step", str(number), "--note", "done")
            self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "apprentice-mode", "complete", session_id)
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(self.root, "apprentice-mode", "complete", session_id, "--confirm")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["session"]["status"], "completed")
        self.assertIn("not a certificate", data["message"].lower())

        code, data = _ws(
            self.root,
            "apprentice-mode",
            "start",
            "--task",
            task_id,
            "--apprentice",
            "Alex",
            "--mentor",
            "Sam",
            "--consent",
            "--consent-by",
            "Alex",
        )
        stopped_id = data["session"]["id"]
        code, data = _ws(self.root, "apprentice-mode", "stop", stopped_id, "--reason", "smelled gas")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["session"]["status"], "stopped")
        code, data = _ws(self.root, "apprentice-mode", "complete", stopped_id, "--confirm")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])

        code, data = _ws(
            self.root,
            "apprentice-mode",
            "start",
            "--task",
            task_id,
            "--apprentice",
            "Taylor",
            "--mentor",
            "Jordan",
            "--consent",
            "--consent-by",
            "Taylor",
        )
        revoked_id = data["session"]["id"]
        code, data = _ws(self.root, "apprentice-mode", "session-revoke", revoked_id)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["session"]["names_withdrawn"])
        self.assertEqual(data["session"]["status"], "stopped")
        code, data = _ws(self.root, "apprentice-mode", "show", revoked_id)
        self.assertEqual(data["session"]["apprentice"], "withdrawn")
        self.assertEqual(data["session"]["mentor"], "withdrawn")
        self.assertFalse(data["session"]["consent"])
        self.assertEqual(data["session"]["consent_by"], "withdrawn")
        self.assertNotIn("Taylor", json.dumps(data))
        self.assertNotIn("Jordan", json.dumps(data))
        raw = json.loads((self.root / ".offgrid" / "field" / "apprentice.json").read_text(encoding="utf-8"))
        stored = next(row for row in raw["sessions"] if row["id"] == revoked_id)
        self.assertFalse(stored["consent"])
        self.assertEqual(stored["consent_by"], "withdrawn")
        code, data = _ws(self.root, "apprentice-mode", "step-done", revoked_id, "--step", "1")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])

    def test_cap_refuses_without_trimming(self) -> None:
        task_id = field_mode.field_checklists()[0]["id"]
        with mock.patch.object(field_apprentice, "MAX_SESSIONS", 1):
            code, data = _ws(
                self.root,
                "apprentice-mode",
                "start",
                "--task",
                task_id,
                "--apprentice",
                "One",
                "--mentor",
                "Mentor",
                "--consent",
                "--consent-by",
                "One",
            )
            self.assertEqual(code, 0, data)
            code, data = _ws(
                self.root,
                "apprentice-mode",
                "start",
                "--task",
                task_id,
                "--apprentice",
                "Two",
                "--mentor",
                "Mentor",
                "--consent",
                "--consent-by",
                "Two",
            )
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(self.root, "apprentice-mode", "sessions")
            self.assertEqual(len(data["sessions"]), 1)


class BlackoutModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_plan_only_posture_prioritizes_medical_and_comms(self) -> None:
        for name, watts, category in (
            ("Oxygen concentrator", "200", "medical"),
            ("Radio charger", "50", "comms"),
            ("Fridge", "100", "critical"),
            ("TV", "120", "comfort"),
            ("Space heater", "1500", "deferrable"),
        ):
            code, data = _ws(self.root, "blackout-mode", "load-add", "--name", name, "--watts", watts, "--category", category)
            self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "blackout-mode", "load-add", "--name", "Bad", "--watts", "10", "--category", "fun")
        self.assertEqual(code, 2)
        code, data = _ws(self.root, "blackout-mode", "plan")
        self.assertEqual(code, 0, data)
        self.assertFalse(data["active"])
        self.assertEqual(data["keep"], [])
        self.assertEqual(data["shed"], [])
        self.assertEqual(data["kept_watts"], 0)
        code, data = _ws(self.root, "blackout-mode", "activate", "--budget-watts", "400")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(self.root, "blackout-mode", "activate", "--budget-watts", "400", "--dim-percent", "25", "--consent")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["active"])
        self.assertEqual(data["dim_percent"], 25)
        self.assertFalse(data["dim_applied"])
        self.assertFalse(data["hardware_control"])
        self.assertFalse(data["alarms_silenced"])
        self.assertFalse(data["quiet_hours_changed"])
        self.assertEqual(
            [row["name"] for row in data["keep"]],
            ["Oxygen concentrator", "Radio charger", "Fridge"],
        )
        self.assertEqual([row["name"] for row in data["shed"]], ["TV", "Space heater"])
        self.assertEqual(data["kept_watts"], 350)
        self.assertTrue(any("Dim screens" in line for line in data["manual_actions"]))
        self.assertTrue(any("20 feet" in line for line in data["manual_actions"]))
        self.assertTrue(any("not switch" in line.lower() or "planning only" in line.lower() for line in [data["note"]]))

        code, data = _ws(self.root, "blackout-mode", "activate", "--budget-watts", "200", "--consent")
        self.assertEqual(code, 0, data)
        self.assertEqual(len(data["keep"]), 3)
        self.assertTrue(any("exceed the budget" in warning for warning in data["warnings"]))
        self.assertIn("exceed the budget", " ".join(data["warnings"]))

        code, data = _ws(self.root, "blackout-mode", "deactivate")
        self.assertEqual(code, 0, data)
        self.assertFalse(data["mode"]["active"])
        code, data = _ws(self.root, "blackout-mode", "plan")
        self.assertFalse(data["active"])
        self.assertEqual(data["keep"], [])
        self.assertEqual(data["shed"], [])

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_lowpower, "MAX_LOADS", 1):
            code, data = _ws(self.root, "blackout-mode", "load-add", "--name", "One", "--watts", "10", "--category", "comfort")
            self.assertEqual(code, 0, data)
            code, data = _ws(self.root, "blackout-mode", "load-add", "--name", "Two", "--watts", "10", "--category", "comfort")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(self.root, "blackout-mode", "load-list")
            self.assertEqual(len(data["loads"]), 1)


class WaterBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.fixed = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc).timestamp()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_estimate_zero_use_days_reserve_and_alerts(self) -> None:
        tracker = field_waterbudget.WaterBudgetTracker(self.root, clock=lambda: self.fixed)
        tank = tracker.add_tank("Cistern", capacity_gallons=100, level_gallons=60, reserve_gallons=10)["tank"]
        second = tracker.add_tank("Small barrel", capacity_gallons=50, level_gallons=5, reserve_gallons=10)["tank"]
        estimate = tracker.estimate()
        self.assertEqual(estimate["usable_gallons"], 50)
        self.assertEqual(estimate["total_level_gallons"], 65)
        self.assertIsNone(estimate["days_remaining"])
        self.assertFalse(estimate["days_remaining_known"])
        self.assertTrue(estimate["warnings"])

        tracker.add_use(20, on="2026-12-24")
        estimate = tracker.estimate()
        self.assertEqual(estimate["window_days"], 7)
        self.assertEqual(estimate["divisor_days"], 3)
        self.assertEqual(estimate["average_daily_use_gallons"], 6.667)
        self.assertEqual(estimate["days_remaining"], 7.5)
        self.assertEqual(estimate["runs_out_on"], "2027-01-02")

        tracker.add_use(10, on="2026-12-26")
        estimate = tracker.estimate()
        self.assertEqual(estimate["window_use_gallons"], 30)
        self.assertEqual(estimate["average_daily_use_gallons"], 10.0)
        self.assertEqual(estimate["days_remaining"], 5.0)
        self.assertFalse(estimate["warnings"])

        tracker.add_use(5, on="2026-12-19")
        tracker.set_window(3)
        estimate = tracker.estimate()
        self.assertEqual(estimate["window_start"], "2026-12-24")
        self.assertEqual(estimate["divisor_days"], 3)
        self.assertEqual(estimate["window_use_gallons"], 30)
        with self.assertRaises(field_waterbudget.WaterBudgetError):
            tracker.add_use(1, on="2027-01-01")

        tracker.set_level(tank["id"], 10)
        estimate = tracker.estimate()
        self.assertEqual(estimate["usable_gallons"], 0)
        self.assertEqual(estimate["days_remaining"], 0.0)
        self.assertTrue(any("reserve" in warning.lower() or "usable water" in warning.lower() for warning in estimate["warnings"]))
        tracker.set_level(tank["id"], 60)
        tracker.disable_tank(second["id"])
        self.assertEqual(tracker.estimate()["usable_gallons"], 50)
        tracker.disable_tank(tank["id"])
        no_tanks = tracker.estimate()
        self.assertIsNone(no_tanks["days_remaining"])
        self.assertEqual(no_tanks["runs_out_on"], "")
        self.assertFalse(no_tanks["days_remaining_known"])
        self.assertTrue(any("No active water tanks" in warning for warning in no_tanks["warnings"]))

    def test_cli_level_zero_and_window_validation(self) -> None:
        code, data = _ws(
            self.root,
            "water-budget",
            "tank-add",
            "--name",
            "Tank",
            "--capacity-gallons",
            "100",
            "--level-gallons",
            "40",
            "--reserve-gallons",
            "5",
        )
        self.assertEqual(code, 0, data)
        tank_id = data["tank"]["id"]
        code, data = _ws(self.root, "water-budget", "level-set", tank_id, "--level-gallons", "0")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["tank"]["level_gallons"], 0)
        code, data = _ws(self.root, "water-budget", "level-set", tank_id, "--gallons", "25")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["tank"]["level_gallons"], 25)
        code, data = _ws(self.root, "water-budget", "tank-add", "--name", "Too full", "--capacity-gallons", "10", "--level-gallons", "11")
        self.assertEqual(code, 2)
        code, data = _ws(self.root, "water-budget", "window-set", "--window-days", "0")
        self.assertEqual(code, 2)
        code, data = _ws(self.root, "water-budget", "window-set", "--window-days", "14")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["window_days"], 14)

    def test_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_waterbudget, "MAX_TANKS", 1):
            code, data = _ws(self.root, "water-budget", "tank-add", "--name", "One", "--capacity-gallons", "10")
            self.assertEqual(code, 0, data)
            code, data = _ws(self.root, "water-budget", "tank-add", "--name", "Two", "--capacity-gallons", "10")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
            code, data = _ws(self.root, "water-budget", "tank-list")
            self.assertEqual(len(data["tanks"]), 1)


class DoctoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.requester = self.root / "requester"
        self.helper = self.root / "helper"
        self.requester.mkdir()
        self.helper.mkdir()
        self.radio = self.root / "doc-radio.jsonl"
        _pair_rigs(self.requester, self.helper, radio=self.radio)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _request(self, need):
        return _ws(
            self.requester,
            "doctoring",
            "request",
            "--need",
            need,
            "--checks",
            "app,field_state,radio_pairing",
            "--radio",
            str(self.radio),
            "--consent",
        )

    def _receive(self, root):
        return _ws(root, "doctoring", "receive", "--radio", str(self.radio))

    def test_request_approval_requester_summary_advice_revocation_and_tamper(self) -> None:
        code, data = _ws(
            self.requester,
            "doctoring",
            "request",
            "--need",
            "Hub will not pair",
            "--radio",
            str(self.radio),
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = self._request("Hub will not pair")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["sent"])
        self.assertEqual(data["request"]["status"], "pending")

        lines = self.radio.read_text(encoding="utf-8").splitlines()
        tampered = json.loads(lines[-1])
        tampered["mac"] = "0" * 64
        lines[-1] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
        self.radio.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["accepted"], [])
        self.assertGreaterEqual(data["rejected"]["bad_mac"], 1)

        requester_field = self.requester / ".offgrid" / "field"
        helper_field = self.helper / ".offgrid" / "field"
        requester_field.mkdir(parents=True, exist_ok=True)
        helper_field.mkdir(parents=True, exist_ok=True)
        (requester_field / "private-notes.json").write_text(
            json.dumps({"secret": "TOP-SECRET-REQUESTER-VALUE"}), encoding="utf-8"
        )
        for index in range(6):
            (requester_field / f"req-extra-{index}.json").write_text(
                json.dumps({"n": index}), encoding="utf-8"
            )
        (helper_field / "helper-extra.json").write_text(json.dumps({"helper": True}), encoding="utf-8")
        requester_count = len(list(requester_field.glob("*.json")))
        helper_count = len(list(helper_field.glob("*.json")))
        self.assertNotEqual(requester_count, helper_count)

        code, data = self._request("Radio will not pair")
        self.assertEqual(code, 0, data)
        request_id = data["request"]["id"]
        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual([item["request_id"] for item in data["accepted"]], [request_id])
        code, data = _ws(self.helper, "doctoring", "incoming", "--radio", str(self.radio))
        self.assertEqual(data["incoming"][0]["status"], "pending")
        code, data = _ws(self.helper, "doctoring", "diagnose", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertIn("Only the requester", data["error"])
        code, data = _ws(self.helper, "doctoring", "approve", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(self.helper, "doctoring", "approve", request_id, "--radio", str(self.radio), "--consent")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["sent"])
        code, data = _ws(
            self.helper,
            "doctoring",
            "advise",
            request_id,
            "--note",
            "Try again by hand",
            "--radio",
            str(self.radio),
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertIn("read-only summary first", data["error"])
        code, data = _ws(self.requester, "doctoring", "diagnose", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertIn("must approve", data["error"])

        code, data = self._receive(self.requester)
        self.assertEqual(code, 0, data)
        self.assertEqual([item["kind"] for item in data["accepted"]], ["approve"])
        code, data = _ws(self.requester, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertEqual(data["request"]["status"], "approved")
        self.assertIsNone(data["request"]["summary"])

        code, data = _ws(self.requester, "doctoring", "diagnose", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertTrue(data["sent"])
        summary = data["summary"]
        self.assertTrue(summary["read_only"])
        self.assertFalse(summary["auto_fix_applied"])
        self.assertTrue(summary["not_medical_advice"])
        self.assertEqual(summary["commands_run"], 0)
        self.assertEqual(summary["files_changed"], 0)
        self.assertIn("app", summary["checks"])
        self.assertIn("field_state", summary["checks"])
        self.assertIn("radio_pairing", summary["checks"])
        self.assertEqual(summary["checks"]["field_state"]["json_files"], requester_count)
        self.assertNotEqual(summary["checks"]["field_state"]["json_files"], helper_count)
        self.assertNotIn("TOP-SECRET-REQUESTER-VALUE", json.dumps(data))

        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual([item["kind"] for item in data["accepted"]], ["summary"])
        code, data = _ws(self.helper, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertEqual(data["request"]["status"], "summary_received")
        helper_summary = data["request"]["summary"]
        self.assertEqual(helper_summary["checks"]["field_state"]["json_files"], requester_count)
        self.assertNotEqual(helper_summary["checks"]["field_state"]["json_files"], helper_count)
        self.assertTrue(helper_summary["read_only"])
        self.assertFalse(helper_summary["auto_fix_applied"])
        self.assertEqual(helper_summary["commands_run"], 0)
        self.assertNotIn("TOP-SECRET-REQUESTER-VALUE", json.dumps(data))

        code, data = _ws(
            self.helper,
            "doctoring",
            "advise",
            request_id,
            "--note",
            "Check the radio pairing screen, then retry by hand.",
            "--radio",
            str(self.radio),
        )
        self.assertEqual(code, 0, data)
        self.assertTrue(data["sent"])
        self.assertEqual(data["advice"]["text"], "Check the radio pairing screen, then retry by hand.")
        self.assertEqual(data["request"]["status"], "advised")
        code, data = self._receive(self.requester)
        self.assertEqual(code, 0, data)
        self.assertEqual([item["kind"] for item in data["accepted"]], ["advice"])
        code, data = _ws(self.requester, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertEqual(data["request"]["status"], "advised")
        self.assertEqual(data["request"]["advice"]["text"], "Check the radio pairing screen, then retry by hand.")
        self.assertEqual(data["request"]["summary"]["checks"]["field_state"]["json_files"], requester_count)

        code, data = _ws(self.requester, "doctoring", "revoke", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = _ws(self.requester, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        self.assertEqual(data["request"]["status"], "revoked")
        self.assertNotIn("summary", data["request"])
        self.assertNotIn("advice", data["request"])
        raw = json.loads((self.requester / ".offgrid" / "field" / "doctoring.json").read_text(encoding="utf-8"))
        stored = next(row for row in raw["outgoing"] if row["id"] == request_id)
        self.assertIn("Read-only summary", stored["summary"]["summary"])
        self.assertEqual(stored["advice"]["text"], "Check the radio pairing screen, then retry by hand.")

        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual([item["kind"] for item in data["accepted"]], ["revoke"])
        code, data = _ws(self.helper, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        helper_raw = json.loads((self.helper / ".offgrid" / "field" / "doctoring.json").read_text(encoding="utf-8"))
        helper_stored = next(row for row in helper_raw["incoming"] if row["id"] == request_id)
        self.assertIn("Read-only summary", helper_stored["summary"]["summary"])
        self.assertEqual(helper_stored["advice"]["text"], "Check the radio pairing screen, then retry by hand.")
        code, data = _ws(
            self.helper,
            "doctoring",
            "advise",
            request_id,
            "--note",
            "More advice",
            "--radio",
            str(self.radio),
        )
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])

        peer = Telepathy(self.helper, radio_path=self.radio)
        peer.share("status", True, consent=True)
        peer.send_status("ok")
        code, data = self._receive(self.requester)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["accepted"], [])
        self.assertGreaterEqual(data["rejected"]["ignored"], 1)

    def test_helper_revoke_broadcast_revoke_and_cap(self) -> None:
        code, data = self._request("First request")
        self.assertEqual(code, 0, data)
        first_id = data["request"]["id"]
        with mock.patch.object(field_doctoring, "MAX_REQUESTS", 1):
            code, data = self._request("Second request")
            self.assertEqual(code, 1)
            self.assertTrue(data["refused"])
        code, data = self._receive(self.helper)
        self.assertIn(first_id, [item["request_id"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "revoke", first_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.helper)
        self.assertIn("revoke", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.helper, "doctoring", "show", first_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])

        code, data = self._request("Third request")
        self.assertEqual(code, 0, data)
        third_id = data["request"]["id"]
        code, data = self._receive(self.helper)
        self.assertIn(third_id, [item["request_id"] for item in data["accepted"]])
        code, data = _ws(self.helper, "doctoring", "approve", third_id, "--radio", str(self.radio), "--consent")
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("approve", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "diagnose", third_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.helper)
        self.assertIn("summary", [item["kind"] for item in data["accepted"]])
        code, data = _ws(
            self.helper,
            "doctoring",
            "advise",
            third_id,
            "--note",
            "Plain advice from the helper.",
            "--radio",
            str(self.radio),
        )
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("advice", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "show", third_id, "--radio", str(self.radio))
        self.assertEqual(data["request"]["status"], "advised")
        code, data = _ws(self.helper, "doctoring", "revoke", third_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("revoke", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "show", third_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        self.assertEqual(data["request"]["status"], "revoked")
        self.assertEqual(TELEPATHY_KINDS, ("position", "status", "pin", "town", "road"))
        code, data = _ws(self.requester, "doctoring", "status", "--radio", str(self.radio))
        self.assertTrue(data["paired"])
        self.assertFalse(data["remote_access"])
        self.assertFalse(data["remote_commands_accepted"])
        self.assertFalse(data["auto_fix"])

    def test_broadcast_helper_revoke_before_approval_is_accepted(self) -> None:
        code, data = self._request("Broadcast request")
        self.assertEqual(code, 0, data)
        request_id = data["request"]["id"]
        code, data = self._receive(self.helper)
        self.assertIn(request_id, [item["request_id"] for item in data["accepted"]])
        code, data = _ws(self.helper, "doctoring", "revoke", request_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("revoke", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "show", request_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        self.assertEqual(data["request"]["status"], "revoked")

    def test_revoke_stays_local_when_unpaired_or_outbox_full(self) -> None:
        code, data = self._request("Revoke with full outbox")
        self.assertEqual(code, 0, data)
        first_id = data["request"]["id"]
        with mock.patch.object(field_doctoring, "MAX_OUTBOX", 0), mock.patch.object(
            field_doctoring.HubDoctoring, "_send_envelope", return_value="radio down"
        ):
            code, data = _ws(self.requester, "doctoring", "revoke", first_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertFalse(data["peer_notified"])
        self.assertFalse(data["peer_queued"])
        self.assertIn("not notified", data["message"])
        code, data = _ws(self.requester, "doctoring", "show", first_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        raw = json.loads((self.requester / ".offgrid" / "field" / "doctoring.json").read_text(encoding="utf-8"))
        stored = next(row for row in raw["outgoing"] if row["id"] == first_id)
        self.assertEqual(stored["status"], "revoked")
        self.assertEqual(stored["need"], "Revoke with full outbox")

        code, data = self._request("Revoke while unpaired")
        self.assertEqual(code, 0, data)
        second_id = data["request"]["id"]
        with mock.patch.object(
            field_doctoring.HubDoctoring,
            "_pairing",
            side_effect=field_doctoring.DoctoringRefused("This rig is not paired."),
        ):
            code, data = _ws(self.requester, "doctoring", "revoke", second_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertFalse(data["peer_notified"])
        self.assertIn("not paired", data["peer_error"].lower())
        code, data = _ws(self.requester, "doctoring", "show", second_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        self.assertEqual(data["request"]["status"], "revoked")

    def test_revoke_cancels_queued_messages_and_flush_skips_revoked(self) -> None:
        requester_state = self.requester / ".offgrid" / "field" / "doctoring.json"
        helper_state = self.helper / ".offgrid" / "field" / "doctoring.json"
        # Requester queues a request, then revokes while the radio is down.
        with mock.patch.object(field_doctoring.HubDoctoring, "_send_envelope", return_value="radio down"):
            code, data = self._request("Queued requester request")
            self.assertEqual(code, 0, data)
            self.assertTrue(data["queued"])
            request_id = data["request"]["id"]
            raw = json.loads(requester_state.read_text(encoding="utf-8"))
            self.assertEqual([row["payload"]["kind"] for row in raw["outbox"]], ["request"])
            code, data = _ws(self.requester, "doctoring", "revoke", request_id, "--radio", str(self.radio))
            self.assertEqual(code, 0, data)
            self.assertFalse(data["peer_notified"])
            self.assertTrue(data["peer_queued"])
            raw = json.loads(requester_state.read_text(encoding="utf-8"))
            self.assertEqual([row["payload"]["kind"] for row in raw["outbox"]], ["revoke"])
        code, data = _ws(self.requester, "doctoring", "flush", "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["sent"], 1)
        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["accepted"], [])
        code, data = _ws(self.helper, "doctoring", "incoming", "--radio", str(self.radio))
        self.assertEqual(data["incoming"], [])

        # Helper queues an approval, then revokes; the approval is cancelled.
        code, data = self._request("Queued helper approval")
        self.assertEqual(code, 0, data)
        helper_request_id = data["request"]["id"]
        code, data = self._receive(self.helper)
        self.assertIn(helper_request_id, [item["request_id"] for item in data["accepted"]])
        with mock.patch.object(field_doctoring.HubDoctoring, "_send_envelope", return_value="radio down"):
            code, data = _ws(
                self.helper,
                "doctoring",
                "approve",
                helper_request_id,
                "--radio",
                str(self.radio),
                "--consent",
            )
            self.assertEqual(code, 0, data)
            self.assertTrue(data["queued"])
            raw = json.loads(helper_state.read_text(encoding="utf-8"))
            self.assertEqual([row["payload"]["kind"] for row in raw["outbox"]], ["approve"])
            code, data = _ws(self.helper, "doctoring", "revoke", helper_request_id, "--radio", str(self.radio))
            self.assertEqual(code, 0, data)
            self.assertTrue(data["peer_queued"])
            raw = json.loads(helper_state.read_text(encoding="utf-8"))
            self.assertEqual([row["payload"]["kind"] for row in raw["outbox"]], ["revoke"])
        code, data = _ws(self.helper, "doctoring", "flush", "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["sent"], 1)
        code, data = self._receive(self.requester)
        self.assertIn("revoke", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "show", helper_request_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])

        # A queued summary is not sent after a remote helper revoke arrives.
        code, data = self._request("Remote revoke queued summary")
        self.assertEqual(code, 0, data)
        remote_id = data["request"]["id"]
        code, data = self._receive(self.helper)
        self.assertIn(remote_id, [item["request_id"] for item in data["accepted"]])
        code, data = _ws(
            self.helper,
            "doctoring",
            "approve",
            remote_id,
            "--radio",
            str(self.radio),
            "--consent",
        )
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("approve", [item["kind"] for item in data["accepted"]])
        with mock.patch.object(field_doctoring.HubDoctoring, "_send_envelope", return_value="radio down"):
            code, data = _ws(self.requester, "doctoring", "diagnose", remote_id, "--radio", str(self.radio))
            self.assertEqual(code, 0, data)
            self.assertTrue(data["queued"])
            raw = json.loads(requester_state.read_text(encoding="utf-8"))
            self.assertEqual([row["payload"]["kind"] for row in raw["outbox"]], ["summary"])
        code, data = _ws(self.helper, "doctoring", "revoke", remote_id, "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        code, data = self._receive(self.requester)
        self.assertIn("revoke", [item["kind"] for item in data["accepted"]])
        code, data = _ws(self.requester, "doctoring", "show", remote_id, "--radio", str(self.radio))
        self.assertTrue(data["request"]["content_hidden"])
        code, data = _ws(self.requester, "doctoring", "flush", "--radio", str(self.radio))
        self.assertEqual(code, 0, data)
        self.assertEqual(data["sent"], 0)
        self.assertEqual(data["remaining"], 0)
        code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["accepted"], [])

    def test_incoming_cap_keeps_earlier_messages_from_same_batch(self) -> None:
        for label in ("One", "Two", "Three"):
            code, data = self._request("Request " + label)
            self.assertEqual(code, 0, data)
        with mock.patch.object(field_doctoring, "MAX_REQUESTS", 2):
            code, data = self._receive(self.helper)
        self.assertEqual(code, 0, data)
        self.assertEqual(len(data["accepted"]), 2)
        self.assertEqual(data["rejected"]["list_full"], 1)
        code, data = _ws(self.helper, "doctoring", "incoming", "--radio", str(self.radio))
        self.assertEqual(len(data["incoming"]), 2)
        self.assertTrue(all(row["status"] == "pending" for row in data["incoming"]))


class EmergencyCardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_profile_contacts_consent_export_and_html_escaping(self) -> None:
        code, data = _ws(self.root, "emergency-card", "profile-set", "--name", "Alex", "--allergies", "Penicillin")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "emergency-card",
            "profile-set",
            "--name",
            "Alex",
            "--allergies",
            "Penicillin",
            "--notes",
            '<script>alert("x")</script>',
            "--consent",
            "--consent-by",
            "Alex",
        )
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "emergency-card", "contact-add", "Zelda Contact", "--phone", "555-0199", "--relationship", "Aunt")
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        code, data = _ws(
            self.root,
            "emergency-card",
            "contact-add",
            "Zelda Contact",
            "--phone",
            "555-0199",
            "--relationship",
            "Aunt",
            "--consent",
            "--consent-by",
            "Zelda Contact",
        )
        self.assertEqual(code, 0, data)
        contact_id = data["contact"]["id"]

        code, data = _ws(self.root, "emergency-card", "cards")
        self.assertEqual(code, 0, data)
        self.assertEqual([row["id"] for row in data["cards"]], [card["id"] for card in field_mode.emergency_cards()])
        self.assertTrue(all(row["not_duplicated"] for row in data["cards"]))

        code, data = _ws(self.root, "emergency-card", "show", "--cards", "first_aid,water")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["cards_from"], "offgrid.field_mode")
        self.assertEqual(data["card_count"], 2)
        self.assertEqual(data["cards"][0]["text"], field_mode.card_plain_text("first_aid"))
        self.assertTrue(data["profile_visible"])
        self.assertEqual(data["contacts"][0]["name"], "Zelda Contact")
        with mock.patch.object(field_mode, "card_plain_text", return_value="SENTINEL CARD\n") as fake_card:
            code, data = _ws(self.root, "emergency-card", "card", "water")
            self.assertEqual(code, 0, data)
            self.assertEqual(data["text"], "SENTINEL CARD\n")
            fake_card.assert_called_once_with("water")
            code, data = _ws(self.root, "emergency-card", "show", "--cards", "fire")
            self.assertEqual(data["cards"][0]["text"], "SENTINEL CARD\n")

        text_path = self.root / "card.txt"
        code, data = _ws(self.root, "emergency-card", "export", "--format", "text", "--out", str(text_path))
        self.assertEqual(code, 0, data)
        self.assertFalse(data["uploaded"])
        exported = text_path.read_text(encoding="utf-8")
        self.assertIn("Alex", exported)
        self.assertIn("Penicillin", exported)
        self.assertIn("Zelda Contact", exported)
        self.assertIn("FIRST AID", exported)
        self.assertIn("not a medical record", exported)
        before = text_path.read_bytes()
        code, data = _ws(self.root, "emergency-card", "export", "--format", "text", "--out", str(text_path))
        self.assertEqual(code, 1)
        self.assertTrue(data["refused"])
        self.assertEqual(text_path.read_bytes(), before)

        html_path = self.root / "card.html"
        code, data = _ws(self.root, "emergency-card", "export", "--format", "html", "--out", str(html_path))
        self.assertEqual(code, 0, data)
        html_text = html_path.read_text(encoding="utf-8")
        self.assertTrue(html_text.startswith("<!doctype html>"))
        self.assertNotIn("<script>alert", html_text)
        self.assertIn("&lt;script&gt;alert", html_text)
        self.assertNotIn("<form", html_text.lower())
        self.assertNotIn("http://", html_text)
        self.assertNotIn("https://", html_text)
        code, data = _ws(self.root, "emergency-card", "export", "--format", "pdf", "--out", str(self.root / "card.pdf"))
        self.assertEqual(code, 2)

        code, data = _ws(self.root, "emergency-card", "contact-revoke", contact_id)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["contact"]["content_hidden"])
        code, data = _ws(self.root, "emergency-card", "contact-list", "--all")
        self.assertTrue(any(row.get("content_hidden") for row in data["contacts"]))
        code, data = _ws(self.root, "emergency-card", "show", "--cards", "first_aid")
        self.assertEqual(data["contacts"], [])
        revoked_path = self.root / "card-revoked.txt"
        code, data = _ws(self.root, "emergency-card", "export", "--format", "text", "--out", str(revoked_path))
        self.assertEqual(code, 0, data)
        hidden_text = revoked_path.read_text(encoding="utf-8")
        self.assertNotIn("Zelda Contact", hidden_text)
        self.assertNotIn("555-0199", hidden_text)
        self.assertIn("FIRST AID", hidden_text)
        raw = json.loads((self.root / ".offgrid" / "field" / "emergencycard.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["contacts"][0]["name"], "Zelda Contact")

        code, data = _ws(self.root, "emergency-card", "contact-reconsent", contact_id, "--consent", "--consent-by", "Zelda Contact")
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "emergency-card", "profile-revoke")
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "emergency-card", "show")
        self.assertFalse(data["profile_visible"])
        self.assertEqual(len(data["contacts"]), 1)
        self.assertEqual(data["card_count"], len(field_mode.emergency_cards()))
        code, data = _ws(self.root, "emergency-card", "profile-reconsent", "--consent", "--consent-by", "Alex")
        self.assertEqual(code, 0, data)
        code, data = _ws(self.root, "emergency-card", "show")
        self.assertTrue(data["profile_visible"])
        self.assertEqual(data["profile"]["name"], "Alex")

    def test_contact_cap_refuses_without_trimming(self) -> None:
        with mock.patch.object(field_emergencycard, "MAX_CONTACTS", 1):
            for name in ("First Contact", "Second Contact"):
                code, data = _ws(
                    self.root,
                    "emergency-card",
                    "contact-add",
                    name,
                    "--phone",
                    "555-0100",
                    "--consent",
                    "--consent-by",
                    name,
                )
                if name == "First Contact":
                    self.assertEqual(code, 0, data)
                else:
                    self.assertEqual(code, 1)
                    self.assertTrue(data["refused"])
            code, data = _ws(self.root, "emergency-card", "contact-list", "--all")
            self.assertEqual(len(data["contacts"]), 1)
            self.assertEqual(data["contacts"][0]["name"], "First Contact")


if __name__ == "__main__":
    unittest.main()
