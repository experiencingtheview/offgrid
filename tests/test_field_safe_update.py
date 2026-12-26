"""Tests for the beginner-proof field-pack update flow (check, update, rollback)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import __version__, _ed25519, field_log, field_pack, release, safe_update

SEED_A = bytes(range(32))
SEED_B = bytes(range(32, 64))
PUBLIC_A = _ed25519.public_key(SEED_A)
PUBLIC_B = _ed25519.public_key(SEED_B)
KEY_A = release.key_id_for_public_key(PUBLIC_A)
KEY_B = release.key_id_for_public_key(PUBLIC_B)
TRUST_A = {KEY_A: PUBLIC_A.hex()}
TRUST_B = {KEY_B: PUBLIC_B.hex()}

ROLLED_BACK = "The update did not work. You are back on the working version."


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _make_source(base: Path) -> tuple[Path, Path]:
    app = base / "app"
    workspace = base / "workspace"
    _write(app / "models" / "keep.gguf", b"MODEL")
    _write(app / "runtime" / "llama" / "llama-server", b"engine v1")
    _write(
        app / "runtime" / "llama" / ".offgrid-runtime.json",
        json.dumps({"version": "b9001", "platform": "any"}).encode("utf-8"),
    )
    _write(workspace / "offgrid-library" / "notes" / "water.md", b"# Water v1\n")
    return app, workspace


def _build_pack(app: Path, workspace: Path, pack: Path, *, version: str, seed=None) -> None:
    pack.parent.mkdir(parents=True, exist_ok=True)
    field_pack.build_pack(
        app,
        pack,
        workspace=workspace,
        version=version,
        platform="any",
        created="2026-01-02T03:04:05Z",
        include_runtime=False,
        models=["keep.gguf"],
        library_files=["notes/water.md"],
        readme=f"Field pack {version}",
        signing_key=seed,
    )


def _manifest_version(pack: Path) -> str:
    return field_pack.verify_pack(
        pack, trusted_keys=TRUST_A, require_signature=False
    ).manifest["version"]


def _cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="offgrid")
    sub = parser.add_subparsers(dest="command")
    update = sub.add_parser("update")
    safe_update.add_arguments(update)
    return parser


def _run_cli(argv):
    args = _cli_parser().parse_args(["update", *argv])
    out = io.StringIO()
    with redirect_stdout(out):
        code = safe_update.handle_cli(args)
    return code, out.getvalue()


class SafeUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app, self.workspace = _make_source(self.root / "source")
        self.usb = self.root / "usb"
        self.usb.mkdir()

    def _unsigned_pack(self, name="pack", version="field-v1") -> Path:
        pack = self.usb / name
        _build_pack(self.app, self.workspace, pack, version=version, seed=None)
        field_pack.install_pack(pack, self.app, workspace=self.workspace)
        return pack

    def _signed_pack(self, name="signed-pack", version="field-v1") -> Path:
        pack = self.usb / name
        _build_pack(self.app, self.workspace, pack, version=version, seed=SEED_A)
        field_pack.install_pack(
            pack, self.app, workspace=self.workspace, trusted_keys=TRUST_A
        )
        return pack

    def test_check_ok_and_unsigned_refusal(self) -> None:
        pack = self._unsigned_pack()
        self.assertEqual(_manifest_version(pack), "field-v1")
        # Default requires a signature: refused, nothing changed.
        refused = safe_update.check_update(pack)
        self.assertFalse(refused["ok"])
        self.assertIn("signature", refused["plain_message"].lower())
        self.assertIn("not touched", refused["plain_message"])
        # Explicitly allowing unsigned passes.
        allowed = safe_update.check_update(pack, require_signature=False)
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["version"], "field-v1")
        self.assertFalse(allowed["signed"])
        self.assertIn("field-v1", allowed["plain_message"])
        self.assertEqual(_manifest_version(pack), "field-v1")

    def test_signed_pack_checks_and_wrong_key_is_refused(self) -> None:
        pack = self._signed_pack()
        good = safe_update.check_update(pack, trusted_keys=TRUST_A)
        self.assertTrue(good["ok"], good)
        self.assertTrue(good["signed"])
        self.assertTrue(good["signature_verified"])
        self.assertEqual(good["signature_status"], "trusted")
        self.assertIn("signed", good["plain_message"].lower())

        wrong = safe_update.check_update(pack, trusted_keys=TRUST_B)
        self.assertFalse(wrong["ok"])
        applied = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            trusted_keys=TRUST_B,
            version="field-v2",
            include_runtime=False,
        )
        self.assertFalse(applied["ok"])
        self.assertFalse(applied["changed"])
        self.assertFalse(applied["rolled_back"])
        self.assertIn("not installed", applied["plain_message"])
        self.assertEqual(_manifest_version(pack), "field-v1")

    def test_tampered_pack_is_refused_without_change(self) -> None:
        pack = self._unsigned_pack()
        readme = pack / field_pack.README_NAME
        readme.write_text("tampered text\n", encoding="utf-8")
        checked = safe_update.check_update(pack, require_signature=False)
        self.assertFalse(checked["ok"])
        self.assertIn("not installed", checked["plain_message"])
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
        )
        self.assertFalse(result["ok"])
        self.assertFalse(result["rolled_back"])
        self.assertFalse(result["changed"])

    def test_apply_unsigned_updates_to_new_version(self) -> None:
        pack = self._unsigned_pack()
        before = (pack / field_pack.README_NAME).read_bytes()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
        )
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["rolled_back"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["version"], "field-v2")
        self.assertTrue(result["previous_kept"])
        self.assertIn("field-v2", result["plain_message"])
        self.assertIn("complete", result["plain_message"])
        self.assertEqual(_manifest_version(pack), "field-v2")
        self.assertNotEqual(
            (pack / field_pack.README_NAME).read_bytes(), before
        )
        self.assertIn(
            "field-v2",
            (pack / field_pack.README_NAME).read_text(encoding="utf-8"),
        )
        entries = field_log.recent(self.workspace)
        self.assertTrue(any(e["title"] == "Update installed" for e in entries))

    def test_signed_apply_updates_and_re_signs(self) -> None:
        pack = self._signed_pack()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            trusted_keys=TRUST_A,
            signing_key=SEED_A,
            version="field-v2",
            include_runtime=False,
        )
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["signed"])
        self.assertFalse(result["rolled_back"])
        report = field_pack.verify_pack(pack, trusted_keys=TRUST_A, require_signature=True)
        self.assertEqual(report.manifest["version"], "field-v2")
        self.assertTrue(report.signature_verified)

    def test_signed_apply_without_key_drops_signature_and_says_so(self) -> None:
        pack = self._signed_pack()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            trusted_keys=TRUST_A,
            version="field-v2",
            include_runtime=False,
        )
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["signed"])
        self.assertIn("not signed", result["plain_message"])
        self.assertEqual(_manifest_version(pack), "field-v2")

    def test_dry_run_changes_nothing(self) -> None:
        pack = self._unsigned_pack()
        before = (pack / field_pack.README_NAME).read_bytes()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
            dry_run=True,
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["changed"])
        self.assertIn("dry run", result["plain_message"].lower())
        self.assertEqual((pack / field_pack.README_NAME).read_bytes(), before)
        self.assertEqual(_manifest_version(pack), "field-v1")

    def test_failed_health_check_rolls_back_with_plain_message(self) -> None:
        pack = self._unsigned_pack()
        before = (pack / field_pack.README_NAME).read_bytes()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
            health_check=lambda _pack: False,
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(result["plain_message"], ROLLED_BACK)
        self.assertEqual(result["version"], "field-v1")
        self.assertEqual(_manifest_version(pack), "field-v1")
        self.assertEqual((pack / field_pack.README_NAME).read_bytes(), before)
        entries = field_log.recent(self.workspace)
        self.assertTrue(
            any("rolled back" in e["title"].lower() for e in entries), entries
        )

    def test_raising_health_check_rolls_back(self) -> None:
        pack = self._unsigned_pack()

        def broken(_pack):
            raise RuntimeError("the new version would not start")

        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
            health_check=broken,
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(result["plain_message"], ROLLED_BACK)
        self.assertIn("would not start", result["detail"])
        self.assertEqual(_manifest_version(pack), "field-v1")

    def test_failed_health_check_rolls_back_signed_pack_too(self) -> None:
        pack = self._signed_pack()
        result = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            trusted_keys=TRUST_A,
            signing_key=SEED_A,
            version="field-v2",
            include_runtime=False,
            health_check=lambda _pack: "smoke test failed",
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(result["plain_message"], ROLLED_BACK)
        report = field_pack.verify_pack(pack, trusted_keys=TRUST_A, require_signature=True)
        self.assertEqual(report.manifest["version"], "field-v1")

    def test_rollback_update_restores_previous_version(self) -> None:
        pack = self._unsigned_pack()
        applied = safe_update.apply_update(
            pack,
            self.app,
            workspace=self.workspace,
            require_signature=False,
            version="field-v2",
            include_runtime=False,
        )
        self.assertTrue(applied["ok"])
        rolled = safe_update.rollback_update(pack, require_signature=False)
        self.assertTrue(rolled["ok"])
        self.assertTrue(rolled["rolled_back"])
        self.assertEqual(rolled["version"], "field-v1")
        self.assertIn("back on the working version", rolled["plain_message"])
        self.assertEqual(_manifest_version(pack), "field-v1")

    def test_rollback_update_without_previous_is_plain_failure(self) -> None:
        pack = self._unsigned_pack()
        result = safe_update.rollback_update(pack, require_signature=False)
        self.assertFalse(result["ok"])
        self.assertFalse(result["rolled_back"])
        self.assertIn("did not work", result["plain_message"])

    def test_cli_check_apply_and_rollback(self) -> None:
        pack = self._unsigned_pack()
        code, out = _run_cli(["check", str(pack), "--allow-unsigned", "--json"])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["ok"])

        code, out = _run_cli(["check", str(pack)])
        self.assertEqual(code, 1)
        self.assertIn("not installed", out)

        # apply without --yes prints the check and changes nothing.
        code, out = _run_cli(
            [
                "apply",
                str(pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--allow-unsigned",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(_manifest_version(pack), "field-v1")

        # dry run needs no --yes and changes nothing.
        code, out = _run_cli(
            [
                "apply",
                str(pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--allow-unsigned",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("dry run", out.lower())
        self.assertEqual(_manifest_version(pack), "field-v1")

        # with --yes the update is applied.
        code, out = _run_cli(
            [
                "apply",
                str(pack),
                "--source",
                str(self.app),
                "--workspace",
                str(self.workspace),
                "--allow-unsigned",
                "--yes",
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("complete", out)
        self.assertEqual(_manifest_version(pack), __version__)

        code, out = _run_cli(
            ["rollback", str(pack), "--allow-unsigned", "--json"]
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["rolled_back"])

    def test_cli_missing_pack_and_source_are_usage_errors(self) -> None:
        code, out = _run_cli(["check"])
        self.assertEqual(code, 2)
        code, out = _run_cli(["apply", "some.zip"])
        self.assertEqual(code, 2)
        self.assertIn("--source", out)
        code, out = _run_cli(["check", "some.zip", "--key", "bad"])
        self.assertEqual(code, 2)
        self.assertIn("KEYID=HEX", out)


if __name__ == "__main__":
    unittest.main()
