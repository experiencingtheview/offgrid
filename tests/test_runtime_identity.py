"""Focused tests for the R0 runtime identity contract."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from offgrid import runtime_identity as identity


def make_runtime(root: Path, kind: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if kind == "python":
        binary = root / "bin" / "python3"
        binary.parent.mkdir()
        binary.write_bytes(b"fake python")
        binary.chmod(0o755)
        (root / "lib").mkdir()
        (root / "lib" / "os.py").write_text("value = 1\n", encoding="utf-8")
    elif kind == "llama":
        binary = root / "llama-server"
        binary.write_bytes(b"fake llama server")
        binary.chmod(0o755)
        (root / "LICENSE").write_text("llama.cpp\n", encoding="utf-8")
    else:
        raise AssertionError(kind)
    return binary


def build(root: Path, kind: str, **overrides):
    values = {
        "kind": kind,
        "platform": "linux-x64",
        "version": "3.12.16" if kind == "python" else "b9000",
        "created": "2026-01-01T00:00:00Z",
        "installation_id": f"{kind}-installation",
    }
    values.update(overrides)
    return identity.build_fingerprint(root, **values)


class TreeDigestTests(unittest.TestCase):
    def test_digest_is_deterministic_across_paths_and_mtimes(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            make_runtime(Path(first), "python")
            make_runtime(Path(second), "python")
            first_report = identity.tree_digest(Path(first))
            second_report = identity.tree_digest(Path(second))
            self.assertEqual(first_report.digest, second_report.digest)
            self.assertEqual(first_report.files, second_report.files)
            self.assertEqual(first_report.bytes, second_report.bytes)
            self.assertEqual(first_report.schema, identity.TREE_SCHEMA)

            os.utime(Path(first) / "lib" / "os.py", (1, 1))
            self.assertEqual(
                identity.tree_digest(Path(first)).digest,
                first_report.digest,
            )

    def test_digest_excludes_local_fingerprint_and_bytecode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "llama")
            before = identity.tree_digest(root).digest
            identity.write_fingerprint(
                root,
                identity.build_fingerprint(
                    root,
                    kind="llama",
                    platform="linux-x64",
                    version="b9000",
                    created="2026-01-01T00:00:00Z",
                    installation_id="local",
                ),
            )
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "x.pyc").write_bytes(b"generated")
            (root / "LICENSE.pyc").write_bytes(b"generated")
            self.assertEqual(identity.tree_digest(root).digest, before)

    def test_digest_changes_when_content_or_permissions_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = make_runtime(root, "python")
            before = identity.tree_digest(root).digest
            (root / "lib" / "os.py").write_text("value = 2\n", encoding="utf-8")
            changed = identity.tree_digest(root).digest
            self.assertNotEqual(changed, before)

            if os.name == "posix":
                binary.chmod(0o644)
                self.assertNotEqual(identity.tree_digest(root).digest, changed)

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_digest_includes_symlink_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "llama")
            link = root / "latest"
            link.symlink_to("llama-server")
            before = identity.tree_digest(root).digest
            link.unlink()
            link.symlink_to("LICENSE")
            self.assertNotEqual(identity.tree_digest(root).digest, before)


class FingerprintTests(unittest.TestCase):
    def test_runtime_id_is_stable_across_install_path_time_and_local_id(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            make_runtime(Path(first), "python")
            make_runtime(Path(second), "python")
            one = build(
                Path(first),
                "python",
                created="2026-01-01T00:00:00Z",
                installation_id="one",
            )
            two = build(
                Path(second),
                "python",
                created="2026-06-01T12:00:00Z",
                installation_id="two",
            )
            self.assertEqual(one["runtime_id"], two["runtime_id"])
            self.assertNotEqual(one["installation_id"], two["installation_id"])
            self.assertEqual(one["binary_path"], "bin/python3")
            self.assertEqual(identity.runtime_id(one), one["runtime_id"])

    def test_runtime_id_changes_with_artifact_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "llama")
            base = build(root, "llama")
            self.assertNotEqual(
                identity.runtime_id(base),
                identity.runtime_id(build(root, "llama", version="b9001")),
            )
            self.assertNotEqual(
                identity.runtime_id(base),
                identity.runtime_id(
                    build(root, "llama", capabilities={"api": "different"})
                ),
            )

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_python_versioned_binary_and_internal_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            versioned = root / "bin" / "python3.12"
            versioned.write_bytes(b"fake python")
            versioned.chmod(0o755)
            (root / "bin" / "python3").symlink_to("python3.12")
            payload = build(root, "python")
            self.assertEqual(payload["binary_path"], "bin/python3")
            identity.write_fingerprint(root, payload)
            report = identity.inspect_runtime(root, "python")
            self.assertTrue(report.verified)
            self.assertEqual(report.binary_path, "bin/python3")

    @unittest.skipUnless(os.name == "posix", "symlink behavior is POSIX-specific")
    def test_external_binary_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            make_runtime(root, "python")
            external = Path(outside) / "python3"
            external.write_bytes(b"outside")
            link = root / "bin" / "python3"
            link.unlink()
            link.symlink_to(external)
            with self.assertRaises(identity.IdentityError):
                build(root, "python")

    def test_write_read_and_inspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "python")
            payload = build(root, "python")
            target = identity.write_fingerprint(root, payload)
            self.assertEqual(target, root / identity.FINGERPRINT_NAME)
            self.assertEqual(identity.read_fingerprint(root), payload)
            report = identity.inspect_runtime(root, "python")
            self.assertTrue(report.verified)
            self.assertTrue(report.recorded)
            self.assertTrue(report.tree_verified)
            self.assertTrue(report.binary_verified)
            self.assertEqual(report.runtime_id, payload["runtime_id"])
            self.assertEqual(report.error, "")

            (root / "lib" / "os.py").write_text("tampered\n", encoding="utf-8")
            report = identity.inspect_runtime(root, "python")
            self.assertFalse(report.verified)
            self.assertFalse(report.tree_verified)
            self.assertIn("tree digest", report.error)

    def test_quick_check_skips_the_tree_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "python")
            payload = build(root, "python")
            identity.write_fingerprint(root, payload)
            with patch.object(
                identity, "tree_digest", side_effect=identity.IdentityError("not read")
            ):
                quick = identity.inspect_runtime(root, "python", full=False)
                full = identity.inspect_runtime(root, "python", full=True)
            self.assertTrue(quick.verified)
            self.assertFalse(quick.tree_verified)
            self.assertEqual(quick.tree_digest, payload["tree_digest"])
            self.assertFalse(full.verified)
            self.assertIn("not read", full.error)

    def test_legacy_fingerprint_is_reported_as_unrecorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "llama")
            (root / identity.FINGERPRINT_NAME).write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "platform": "linux-x64",
                        "version": "b9000",
                        "archive_sha256": "a" * 64,
                        "binary_sha256": identity.sha256_file(root / "llama-server"),
                    }
                ),
                encoding="utf-8",
            )
            report = identity.inspect_runtime(root, "llama")
            self.assertTrue(report.present)
            self.assertFalse(report.recorded)
            self.assertTrue(report.legacy)
            self.assertFalse(report.verified)
            self.assertEqual(report.version, "b9000")
            self.assertIn("version-2 fingerprint", report.error)

    def test_malformed_fingerprint_is_reported_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "python")
            (root / identity.FINGERPRINT_NAME).write_text("{}\n", encoding="utf-8")
            with self.assertRaises(identity.IdentityError):
                identity.read_fingerprint(root)
            report = identity.inspect_runtime(root, "python")
            self.assertTrue(report.present)
            self.assertFalse(report.recorded)
            self.assertFalse(report.verified)
            self.assertIn("schema", report.error)

    def test_invalid_fingerprint_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_runtime(root, "python")
            payload = build(root, "python")
            payload["runtime_id"] = "b" * 64
            with self.assertRaises(identity.IdentityError):
                identity.write_fingerprint(root, payload)


class IdentityTests(unittest.TestCase):
    def test_identity_id_is_stable_and_requires_both_runtimes(self):
        manifest_digest = "a" * 64
        python_id = "b" * 64
        llama_id = "c" * 64
        one = identity.identity_id(
            "0.1.0", manifest_digest, python_id, llama_id
        )
        two = identity.identity_id(
            "0.1.0", manifest_digest, python_id, llama_id
        )
        self.assertEqual(one, two)
        self.assertEqual(len(one), 64)
        self.assertNotEqual(
            one,
            identity.identity_id("0.2.0", manifest_digest, python_id, llama_id),
        )
        self.assertEqual(identity.identity_id("0.1.0", "", python_id, llama_id), "")
        self.assertEqual(
            identity.identity_id("0.1.0", manifest_digest, "", llama_id), ""
        )

    def test_app_report_combines_verified_runtimes_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for kind in ("python", "llama"):
                directory = root / "runtime" / kind
                make_runtime(directory, kind)
                identity.write_fingerprint(directory, build(directory, kind))
            with patch.object(
                identity.install_manifest,
                "load_manifest",
                return_value={"schema": "test"},
            ), patch.object(
                identity.install_manifest,
                "manifest_digest",
                return_value="d" * 64,
            ):
                report = identity.inspect_app(root)
            self.assertEqual(report["runtimes"]["python"]["runtime_id"], build(
                root / "runtime" / "python", "python"
            )["runtime_id"])
            self.assertTrue(report["runtimes"]["python"]["verified"])
            self.assertTrue(report["runtimes"]["llama"]["verified"])
            self.assertEqual(len(report["identity_id"]), 64)
            self.assertNotEqual(report["identity_id"], "")

    def test_missing_runtimes_do_not_fail_the_app_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(identity, "find_app_root", return_value=Path(tmp)):
                report = identity.inspect_app(Path(tmp))
            self.assertEqual(report["identity_id"], "")
            self.assertFalse(report["runtimes"]["python"]["present"])
            self.assertFalse(report["runtimes"]["llama"]["present"])
            self.assertEqual(report["runtimes"]["python"]["summary"], "not installed")


if __name__ == "__main__":
    unittest.main()
