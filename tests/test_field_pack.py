"""Tests for verified USB field packs (build, verify, install, rollback)."""

import json
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from offgrid import field_pack
from offgrid.field_pack import (
    FieldPackError,
    build_pack,
    describe_pack,
    install_pack,
    list_packs,
    update_pack,
    verify_pack,
)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _tree_snapshot(root: Path) -> dict:
    snapshot = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            snapshot[relative] = ("symlink", os.readlink(path))
        elif path.is_file():
            snapshot[relative] = ("file", path.read_bytes())
        elif path.is_dir():
            snapshot[relative] = ("dir",)
    return snapshot


def make_source(base: Path):
    app = base / "source-app"
    workspace = base / "source-workspace"
    runtime = app / "runtime" / "llama"
    _write(runtime / "llama-server", b"engine v2")
    _write(runtime / "ggml.dll", b"library v2")
    _write(
        runtime / ".offgrid-runtime.json",
        json.dumps({"version": "b9001", "platform": "any"}).encode("utf-8"),
    )
    if os.name == "posix":
        (runtime / "llama-server").chmod(0o755)
    _write(app / "models" / "model-a.gguf", b"MODEL-A-V2")
    _write(app / "models" / "model-b.gguf", b"MODEL-B-V2")
    _write(app / "models" / "README.txt", b"not a model")
    _write(app / "config.json", b'{"api_key": "SECRET-CONFIG"}')
    _write(app / ".offgrid" / "hub-access.json", b'{"token": "SECRET-TOKEN"}')
    library = workspace / "offgrid-library"
    _write(library / "notes" / "water.md", b"# Water v2\nBoil first.\n")
    _write(library / "guides" / "fire.md", b"# Fire v2\nDry wood.\n")
    _write(library / "other" / "skip.md", b"not selected")
    _write(workspace / "keep.txt", b"user file")
    _write(
        workspace / ".offgrid" / "command-center" / "profile.json",
        b'{"completed": true}',
    )
    return app, workspace


def make_target(base: Path):
    root = base / "target"
    app = root / "app"
    workspace = root / "workspace"
    _write(app / "runtime" / "llama" / "llama-server", b"OLD ENGINE")
    _write(app / "runtime" / "llama" / "ggml.dll", b"OLD LIB")
    _write(app / "models" / "model-a.gguf", b"OLD MODEL A")
    _write(app / "models" / "model-keep.gguf", b"KEEP MODEL")
    _write(app / "models" / "old-only.gguf", b"OLD ONLY")
    _write(app / "offgrid" / "app.py", b"# app code\n")
    _write(app / ".offgrid" / "command-center" / "profile.json", b'{"profile": "keep"}')
    _write(app / ".offgrid" / "hub-access.json", b'{"token": "KEEP-SECRET"}')
    library = workspace / "offgrid-library"
    _write(library / "notes" / "water.md", b"# Old water\n")
    _write(library / "other" / "keep.md", b"keep library file")
    _write(library / "guides" / "old.md", b"old guide")
    _write(workspace / "keep.txt", b"keep workspace file")
    _write(
        workspace / ".offgrid" / "command-center" / "learning.json",
        b'{"xp": 55}',
    )
    return app, workspace


def rewrite_zip(source: Path, destination: Path, *, replace=None, remove=None, add=None):
    replace = dict(replace or {})
    remove = set(remove or ())
    add = dict(add or {})
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(destination, "w") as zout:
        for info in zin.infolist():
            if info.filename in remove:
                continue
            data = zin.read(info.filename)
            if info.filename in replace:
                data = replace[info.filename]
            zout.writestr(info.filename, data)
        for name, data in add.items():
            zout.writestr(name, data)


class FieldPackBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app, self.workspace = make_source(self.root)

    def test_build_zip_verify_describe_and_list(self):
        output = self.root / "offgrid-field-pack.zip"
        result = build_pack(
            self.app,
            output,
            workspace=self.workspace,
            version="field-2026-1",
            platform="any",
            models=["model-a.gguf"],
            library_files=["notes", "guides/fire.md"],
        )
        self.assertTrue(output.is_file())
        self.assertTrue(result.zip)
        self.assertEqual(result.files, 7)  # 3 runtime + 1 model + 2 library + README
        report = verify_pack(output)
        manifest = report.manifest
        self.assertEqual(manifest["schema"], field_pack.SCHEMA)
        self.assertEqual(manifest["version"], "field-2026-1")
        self.assertEqual(manifest["platform"], "any")
        self.assertEqual(manifest["runtime_version"], "b9001")
        self.assertEqual(
            manifest["totals"],
            {"files": 7, "bytes": manifest["totals"]["bytes"], "runtime": 3, "models": 1, "library": 2},
        )
        paths = [entry["path"] for entry in manifest["files"]]
        self.assertEqual(paths, sorted(paths))
        self.assertIn("runtime/llama/llama-server", paths)
        self.assertIn("runtime/llama/.offgrid-runtime.json", paths)
        self.assertIn("models/model-a.gguf", paths)
        self.assertIn("library/notes/water.md", paths)
        self.assertIn("library/guides/fire.md", paths)
        self.assertIn("README.txt", paths)
        self.assertNotIn("models/model-b.gguf", paths)
        self.assertNotIn("library/other/skip.md", paths)
        self.assertNotIn("runtime/llama/../config.json", paths)
        self.assertFalse(
            any(
                path.startswith(".offgrid/")
                or "/.offgrid/" in path
                or path in ("config.json", ".offgrid/hub-access.json")
                for path in paths
            )
        )
        entries = {entry["path"]: entry for entry in manifest["files"]}
        self.assertTrue(entries["runtime/llama/llama-server"]["executable"])
        self.assertFalse(entries["runtime/llama/ggml.dll"]["executable"])
        self.assertEqual(entries["models/model-a.gguf"]["size"], len(b"MODEL-A-V2"))

        with zipfile.ZipFile(output) as archive:
            readme = archive.read("README.txt").decode("utf-8")
            self.assertIn("field-2026-1", readme)
            self.assertIn("models/model-a.gguf", readme)
            self.assertIn("Boil", archive.read("library/notes/water.md").decode("utf-8"))
            self.assertNotIn("SECRET", archive.read("field-pack.json").decode("utf-8"))

        described = describe_pack(output, verify=True)
        self.assertTrue(described["valid"])
        self.assertEqual(described["models"], ["model-a.gguf"])
        self.assertEqual(
            described["library"], ["guides/fire.md", "notes/water.md"]
        )
        self.assertTrue(described["has_readme"])
        self.assertTrue(described["has_runtime"])
        self.assertFalse(describe_pack(output, verify=False)["verified"])

        usb = self.root / "usb"
        usb.mkdir()
        shutil.copy2(output, usb / output.name)
        listed = list_packs(usb, verify=True)
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["valid"], listed)

        (usb / "broken.zip").write_bytes(b"not a zip")
        (usb / "readme.txt").write_text("ignore me", encoding="utf-8")
        listed = list_packs(usb, verify=False)
        self.assertEqual({item["name"] for item in listed}, {output.name, "broken.zip"})
        broken = [item for item in listed if item["name"] == "broken.zip"][0]
        self.assertFalse(broken["valid"])
        self.assertIn("error", broken)

    def test_build_directory_pack_without_readme_and_custom_readme(self):
        directory = self.root / "library-pack"
        result = build_pack(
            self.app,
            directory,
            workspace=self.workspace,
            version="lib-only",
            platform="any",
            include_runtime=False,
            models=[],
            library_files=["notes/water.md"],
            include_readme=False,
        )
        self.assertTrue(directory.is_dir())
        self.assertFalse(result.zip)
        report = verify_pack(directory)
        paths = [entry["path"] for entry in report.manifest["files"]]
        self.assertEqual(paths, ["library/notes/water.md"])
        self.assertFalse(describe_pack(directory)["has_readme"])

        custom = self.root / "custom.zip"
        build_pack(
            self.app,
            custom,
            version="custom",
            platform="any",
            models=["model-b.gguf"],
            include_runtime=False,
            readme="Read this before use.\n",
        )
        report = verify_pack(custom)
        self.assertEqual(
            [entry["path"] for entry in report.manifest["files"]],
            ["README.txt", "models/model-b.gguf"],
        )
        with zipfile.ZipFile(custom) as archive:
            self.assertEqual(archive.read("README.txt"), b"Read this before use.\n")

    def test_build_force_and_missing_output_refusal(self):
        output = self.root / "same.zip"
        build_pack(
            self.app,
            output,
            version="v1",
            platform="any",
            models=["model-a.gguf"],
            include_runtime=False,
        )
        with self.assertRaisesRegex(FieldPackError, "already exists"):
            build_pack(
                self.app,
                output,
                version="v2",
                platform="any",
                models=["model-a.gguf"],
                include_runtime=False,
            )
        build_pack(
            self.app,
            output,
            version="v2",
            platform="any",
            models=["model-a.gguf"],
            include_runtime=False,
            force=True,
        )
        self.assertEqual(verify_pack(output).version, "v2")

        directory = self.root / "same-dir"
        build_pack(
            self.app,
            directory,
            workspace=self.workspace,
            version="v1",
            platform="any",
            models=[],
            library_files=["notes/water.md"],
            include_runtime=False,
            include_readme=False,
        )
        build_pack(
            self.app,
            directory,
            workspace=self.workspace,
            version="v2",
            platform="any",
            models=[],
            library_files=["notes/water.md"],
            include_runtime=False,
            include_readme=False,
            force=True,
        )
        self.assertEqual(verify_pack(directory).version, "v2")

    def test_build_refuses_secret_files_missing_runtime_and_path_escape(self):
        _write(self.workspace / "offgrid-library" / "notes" / "private.key", b"KEY")
        with self.assertRaisesRegex(FieldPackError, "secret-looking"):
            build_pack(
                self.app,
                self.root / "secret.zip",
                workspace=self.workspace,
                models=[],
                include_runtime=False,
                library_files=["notes/private.key"],
            )
        _write(self.app / "outside.gguf", b"outside")
        with self.assertRaisesRegex(FieldPackError, "must stay inside"):
            build_pack(
                self.app,
                self.root / "escape.zip",
                models=["../outside.gguf"],
                include_runtime=False,
            )
        with self.assertRaisesRegex(FieldPackError, "must stay inside"):
            build_pack(
                self.app,
                self.root / "escape-lib.zip",
                workspace=self.workspace,
                models=[],
                include_runtime=False,
                library_files=["../keep.txt"],
            )
        empty = self.root / "empty-app"
        empty.mkdir()
        with self.assertRaisesRegex(FieldPackError, "runtime"):
            build_pack(empty, self.root / "no-runtime.zip", models=[])
        with self.assertRaisesRegex(FieldPackError, "at least one"):
            build_pack(
                self.app,
                self.root / "nothing.zip",
                models=[],
                library_files=[],
                include_runtime=False,
                include_readme=True,
            )

    def test_build_refuses_missing_model_and_bad_platform(self):
        with self.assertRaisesRegex(FieldPackError, "not found|was not found"):
            build_pack(
                self.app,
                self.root / "missing.zip",
                models=["missing.gguf"],
                include_runtime=False,
            )
        _write(self.app / "models" / "plain.txt", b"not a model")
        with self.assertRaisesRegex(FieldPackError, "gguf"):
            build_pack(
                self.app,
                self.root / "not-gguf.zip",
                models=["plain.txt"],
                include_runtime=False,
            )
        with self.assertRaisesRegex(FieldPackError, "platform"):
            build_pack(
                self.app,
                self.root / "bad-platform.zip",
                platform="bad platform!",
                models=["model-a.gguf"],
                include_runtime=False,
            )

    @unittest.skipUnless(os.name == "posix", "symbolic link creation needs POSIX")
    def test_build_refuses_symlinked_library_file(self):
        link = self.workspace / "offgrid-library" / "notes" / "link.md"
        link.symlink_to(self.workspace / "keep.txt")
        with self.assertRaisesRegex(FieldPackError, "symbolic link"):
            build_pack(
                self.app,
                self.root / "symlink.zip",
                workspace=self.workspace,
                models=[],
                include_runtime=False,
                library_files=["notes"],
            )


class FieldPackVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app, self.workspace = make_source(self.root)
        self.pack = self.root / "pack.zip"
        build_pack(
            self.app,
            self.pack,
            workspace=self.workspace,
            version="verify-1",
            platform="linux-x64",
            models=["model-a.gguf"],
            library_files=["notes/water.md"],
        )

    def test_verify_platform_check_and_restore_after_tamper(self):
        report = verify_pack(self.pack, platform="linux-x64")
        self.assertEqual(report.platform, "linux-x64")
        self.assertEqual(verify_pack(self.pack).version, "verify-1")
        with self.assertRaisesRegex(FieldPackError, "for linux-x64"):
            verify_pack(self.pack, platform="windows-x64")

    def test_zip_tamper_missing_extra_and_traversal_rejected(self):
        changed = self.root / "changed.zip"
        rewrite_zip(
            self.pack,
            changed,
            replace={"models/model-a.gguf": b"MODEL-A-V9"},
        )
        with self.assertRaisesRegex(FieldPackError, "SHA-256 mismatch: models/model-a.gguf"):
            verify_pack(changed)

        missing = self.root / "missing.zip"
        rewrite_zip(self.pack, missing, remove={"runtime/llama/ggml.dll"})
        with self.assertRaisesRegex(FieldPackError, "missing file: runtime/llama/ggml.dll"):
            verify_pack(missing)

        extra = self.root / "extra.zip"
        rewrite_zip(self.pack, extra, add={"models/extra.gguf": b"EXTRA"})
        with self.assertRaisesRegex(FieldPackError, "unexpected file: models/extra.gguf"):
            verify_pack(extra)

        traversal_member = self.root / "traversal.zip"
        rewrite_zip(self.pack, traversal_member, add={"../outside.txt": b"evil"})
        with self.assertRaisesRegex(FieldPackError, "unsafe component|must be relative"):
            verify_pack(traversal_member)

        absolute_member = self.root / "absolute.zip"
        rewrite_zip(self.pack, absolute_member, add={"/etc/evil": b"evil"})
        with self.assertRaisesRegex(FieldPackError, "must be relative"):
            verify_pack(absolute_member)

        symlink_member = self.root / "symlink.zip"
        with zipfile.ZipFile(self.pack) as zin, zipfile.ZipFile(symlink_member, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info.filename, zin.read(info.filename))
            link = zipfile.ZipInfo("models/link.gguf")
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            zout.writestr(link, "model-a.gguf")
        with self.assertRaisesRegex(FieldPackError, "symlink"):
            verify_pack(symlink_member)

    def test_zip_size_mismatch_and_malicious_manifest_rejected(self):
        size_changed = self.root / "size.zip"
        rewrite_zip(self.pack, size_changed, replace={"models/model-a.gguf": b"LONG-MODEL-V2"})
        with self.assertRaisesRegex(FieldPackError, "size mismatch"):
            verify_pack(size_changed)

        with zipfile.ZipFile(self.pack) as archive:
            manifest = json.loads(archive.read("field-pack.json"))
        manifest["files"][0]["path"] = "../evil.txt"
        malicious = self.root / "malicious-manifest.zip"
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("field-pack.json", json.dumps(manifest))
        with self.assertRaisesRegex(FieldPackError, "unsafe component|must be relative"):
            verify_pack(malicious)

        with zipfile.ZipFile(self.pack) as archive:
            manifest = json.loads(archive.read("field-pack.json"))
        manifest["files"][0]["size"] += 1
        totals = self.root / "bad-totals.zip"
        with zipfile.ZipFile(totals, "w") as archive:
            archive.writestr("field-pack.json", json.dumps(manifest))
        with self.assertRaisesRegex(FieldPackError, "totals"):
            verify_pack(totals)

    def test_directory_tamper_missing_extra_and_symlink_rejected(self):
        directory = self.root / "pack-dir"
        build_pack(
            self.app,
            directory,
            workspace=self.workspace,
            version="dir-1",
            platform="any",
            models=["model-a.gguf"],
            library_files=["notes/water.md"],
        )
        self.assertEqual(verify_pack(directory).version, "dir-1")

        original = (directory / "models" / "model-a.gguf").read_bytes()
        (directory / "models" / "model-a.gguf").write_bytes(original + b"x")
        with self.assertRaisesRegex(FieldPackError, "size mismatch|SHA-256 mismatch"):
            verify_pack(directory)
        (directory / "models" / "model-a.gguf").write_bytes(original)

        (directory / "extra.txt").write_bytes(b"extra")
        with self.assertRaisesRegex(FieldPackError, "unexpected file: extra.txt"):
            verify_pack(directory)
        (directory / "extra.txt").unlink()

        (directory / "library" / "notes" / "water.md").unlink()
        with self.assertRaisesRegex(FieldPackError, "missing file: library/notes/water.md"):
            verify_pack(directory)

        _write(directory / "field-pack.json", b"{bad")
        with self.assertRaisesRegex(FieldPackError, "invalid field-pack.json"):
            verify_pack(directory)

    @unittest.skipUnless(os.name == "posix", "symbolic link creation needs POSIX")
    def test_directory_symlink_rejected(self):
        directory = self.root / "pack-dir"
        build_pack(
            self.app,
            directory,
            version="dir-link",
            platform="any",
            models=["model-a.gguf"],
            include_runtime=False,
        )
        (directory / "library" / "notes").mkdir(parents=True)
        link = directory / "library" / "notes" / "link.md"
        link.symlink_to(self.root / "elsewhere.md")
        with self.assertRaisesRegex(FieldPackError, "symbolic link"):
            verify_pack(directory)


class FieldPackInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source_app, self.source_ws = make_source(self.root / "source")
        self.target_app, self.target_ws = make_target(self.root / "target")

    def _pack(self, name="pack.zip", version="field-2", app=None, workspace=None, models=None, library=None):
        app = app or self.source_app
        workspace = workspace or self.source_ws
        return build_pack(
            app,
            self.root / name,
            workspace=workspace,
            version=version,
            platform="any",
            models=models if models is not None else ["model-a.gguf"],
            library_files=library if library is not None else ["notes/water.md", "guides/fire.md"],
        )

    def test_install_updates_files_backs_up_old_and_preserves_state(self):
        pack = self._pack().output
        profile_before = (self.target_app / ".offgrid" / "command-center" / "profile.json").read_bytes()
        secret_before = (self.target_app / ".offgrid" / "hub-access.json").read_bytes()
        workspace_before = (self.target_ws / "keep.txt").read_bytes()
        learning_before = (
            self.target_ws / ".offgrid" / "command-center" / "learning.json"
        ).read_bytes()

        report = install_pack(pack, self.target_app, workspace=self.target_ws)
        self.assertTrue(report.ok)
        self.assertEqual(report.version, "field-2")
        self.assertTrue(report.runtime)
        self.assertEqual(report.models, ("model-a.gguf",))
        self.assertEqual(report.library, ("guides/fire.md", "notes/water.md"))
        self.assertEqual(
            (self.target_app / "runtime" / "llama" / "llama-server").read_bytes(),
            b"engine v2",
        )
        self.assertEqual(
            (self.target_app / "runtime" / "llama" / "ggml.dll").read_bytes(),
            b"library v2",
        )
        self.assertEqual(
            (self.target_app / "models" / "model-a.gguf").read_bytes(), b"MODEL-A-V2"
        )
        self.assertEqual(
            (self.target_app / "models" / "model-keep.gguf").read_bytes(), b"KEEP MODEL"
        )
        self.assertEqual(
            (self.target_app / "models" / "old-only.gguf").read_bytes(), b"OLD ONLY"
        )
        library = self.target_ws / "offgrid-library"
        self.assertEqual(
            (library / "notes" / "water.md").read_bytes(), b"# Water v2\nBoil first.\n"
        )
        self.assertEqual(
            (library / "guides" / "fire.md").read_bytes(), b"# Fire v2\nDry wood.\n"
        )
        self.assertEqual((library / "other" / "keep.md").read_bytes(), b"keep library file")
        self.assertEqual((library / "guides" / "old.md").read_bytes(), b"old guide")
        # README.txt belongs to the pack, not the installed app folder.
        self.assertFalse((self.target_app / "README.txt").exists())
        self.assertFalse((self.target_app / "library").exists())

        self.assertEqual(
            (self.target_app / ".offgrid" / "command-center" / "profile.json").read_bytes(),
            profile_before,
        )
        self.assertEqual(
            (self.target_app / ".offgrid" / "hub-access.json").read_bytes(), secret_before
        )
        self.assertEqual((self.target_ws / "keep.txt").read_bytes(), workspace_before)
        self.assertEqual(
            (self.target_ws / ".offgrid" / "command-center" / "learning.json").read_bytes(),
            learning_before,
        )

        backup = Path(report.backup_dir)
        self.assertTrue(backup.is_dir())
        self.assertEqual(
            (backup / "runtime" / "llama" / "llama-server").read_bytes(), b"OLD ENGINE"
        )
        self.assertEqual(
            (backup / "runtime" / "llama" / "ggml.dll").read_bytes(), b"OLD LIB"
        )
        self.assertEqual(
            (backup / "models" / "model-a.gguf").read_bytes(), b"OLD MODEL A"
        )
        self.assertEqual(
            (backup / "library" / "notes" / "water.md").read_bytes(), b"# Old water\n"
        )
        self.assertTrue(Path(report.receipt).is_file())
        receipt = json.loads(Path(report.receipt).read_text(encoding="utf-8"))
        self.assertEqual(receipt["version"], "field-2")
        self.assertEqual(receipt["models"], ["model-a.gguf"])
        self.assertFalse(any(self.root.glob("**/.install.lock")))
        self.assertFalse(any(self.root.rglob(".*-field-pack-stage-*")))
        self.assertFalse(any(self.target_app.rglob("*.tmp")))

        if os.name == "posix":
            self.assertEqual(
                stat.S_IMODE((self.target_app / "runtime" / "llama" / "llama-server").stat().st_mode),
                0o700,
            )
            self.assertEqual(
                stat.S_IMODE((self.target_app / "models" / "model-a.gguf").stat().st_mode),
                0o600,
            )
            self.assertEqual(
                stat.S_IMODE((backup / "models" / "model-a.gguf").stat().st_mode),
                0o600,
            )

    def test_second_update_and_first_install_directory_pack(self):
        first = self._pack("first.zip", version="field-1").output
        install_pack(first, self.target_app, workspace=self.target_ws)
        # Change the source tree for a second pack.
        _write(self.source_app / "runtime" / "llama" / "llama-server", b"engine v3")
        _write(self.source_app / "models" / "model-a.gguf", b"MODEL-A-V3")
        _write(
            self.source_ws / "offgrid-library" / "notes" / "water.md", b"# Water v3\n"
        )
        second = self._pack("second.zip", version="field-3").output
        report = install_pack(second, self.target_app, workspace=self.target_ws)
        self.assertEqual(report.version, "field-3")
        self.assertEqual(
            (self.target_app / "runtime" / "llama" / "llama-server").read_bytes(),
            b"engine v3",
        )
        self.assertEqual(
            (self.target_app / "models" / "model-a.gguf").read_bytes(), b"MODEL-A-V3"
        )
        self.assertEqual(
            (self.target_ws / "offgrid-library" / "notes" / "water.md").read_bytes(),
            b"# Water v3\n",
        )
        backup = Path(report.backup_dir)
        self.assertEqual(
            (backup / "runtime" / "llama" / "llama-server").read_bytes(), b"engine v2"
        )
        self.assertEqual(
            (backup / "models" / "model-a.gguf").read_bytes(), b"MODEL-A-V2"
        )
        self.assertEqual(
            (backup / "library" / "notes" / "water.md").read_bytes(),
            b"# Water v2\nBoil first.\n",
        )

        # First install from a directory pack into an empty app and workspace.
        fresh_root = self.root / "fresh"
        fresh_app = fresh_root / "app"
        fresh_ws = fresh_root / "workspace"
        fresh_app.mkdir(parents=True)
        fresh_ws.mkdir(parents=True)
        (fresh_app / ".offgrid").mkdir()
        (fresh_app / ".offgrid" / "keep.txt").write_bytes(b"state")
        (fresh_ws / ".offgrid").mkdir()
        (fresh_ws / ".offgrid" / "keep.txt").write_bytes(b"state")
        directory = self.root / "dir-pack"
        build_pack(
            self.source_app,
            directory,
            workspace=self.source_ws,
            version="field-dir",
            platform="any",
            models=["model-a.gguf"],
            library_files=["notes/water.md"],
        )
        report = install_pack(directory, fresh_app, workspace=fresh_ws)
        self.assertEqual(report.version, "field-dir")
        self.assertEqual(
            (fresh_app / "runtime" / "llama" / "llama-server").read_bytes(),
            b"engine v3",
        )
        self.assertEqual(
            (fresh_ws / "offgrid-library" / "notes" / "water.md").read_bytes(),
            b"# Water v3\n",
        )
        self.assertEqual((fresh_app / ".offgrid" / "keep.txt").read_bytes(), b"state")
        self.assertEqual((fresh_ws / ".offgrid" / "keep.txt").read_bytes(), b"state")
        self.assertEqual(report.backup_dir, "")
        self.assertTrue(Path(report.receipt).is_file())

    def test_dry_run_platform_mismatch_and_unsafe_library_dir(self):
        before = _tree_snapshot(self.target_app)
        workspace_before = _tree_snapshot(self.target_ws)
        pack = self._pack().output
        dry = install_pack(pack, self.target_app, workspace=self.target_ws, dry_run=True)
        self.assertTrue(dry.dry_run)
        self.assertEqual(dry.files_written, 6)
        self.assertEqual(_tree_snapshot(self.target_app), before)
        self.assertEqual(_tree_snapshot(self.target_ws), workspace_before)
        self.assertFalse(any(self.root.glob("**/.install.lock")))
        self.assertFalse(any(self.root.glob("**/latest.json")))

        mismatch = build_pack(
            self.source_app,
            self.root / "mismatch.zip",
            version="mismatch",
            platform="plan9-vax",
            models=["model-a.gguf"],
            include_runtime=False,
        ).output
        with self.assertRaisesRegex(FieldPackError, "for plan9-vax"):
            install_pack(mismatch, self.target_app, workspace=self.target_ws)
        self.assertEqual(_tree_snapshot(self.target_app), before)
        report = install_pack(
            mismatch,
            self.target_app,
            workspace=self.target_ws,
            allow_platform_mismatch=True,
        )
        self.assertTrue(report.ok)

        with self.assertRaisesRegex(FieldPackError, "library_dir"):
            install_pack(
                pack,
                self.target_app,
                workspace=self.target_ws,
                library_dir="../outside",
            )
        with self.assertRaisesRegex(FieldPackError, "library_dir"):
            install_pack(
                pack,
                self.target_app,
                workspace=self.target_ws,
                library_dir=".offgrid",
            )
        with self.assertRaisesRegex(FieldPackError, "target app folder"):
            install_pack(pack, self.root / "missing-target", workspace=self.target_ws)

    def test_rollback_restores_old_files_and_state_on_injected_failure(self):
        pack = self._pack().output
        before_app = _tree_snapshot(self.target_app)
        before_ws = _tree_snapshot(self.target_ws)
        for stage in ("runtime_replaced", "models_written", "library_written", "before_commit"):
            with self.subTest(stage=stage):
                def fail_at(current):
                    if current == stage:
                        raise RuntimeError(f"injected failure at {current}")

                with self.assertRaisesRegex(
                    FieldPackError, "previous files were restored|rolled back"
                ):
                    install_pack(
                        pack,
                        self.target_app,
                        workspace=self.target_ws,
                        hook=fail_at,
                    )
                self.assertEqual(_tree_snapshot(self.target_app), before_app)
                self.assertEqual(_tree_snapshot(self.target_ws), before_ws)
                self.assertFalse(any(self.root.glob("**/.install.lock")))
                self.assertFalse(any(self.root.glob("**/latest.json")))
                self.assertFalse(any(self.target_app.rglob("*.tmp")))
                backup_root = self.root / "target" / ".app-field-pack-backups"
                if backup_root.exists():
                    self.assertFalse(any(p.is_dir() for p in backup_root.iterdir()))

    def test_first_install_failure_leaves_no_new_files(self):
        fresh = self.root / "first-fail"
        app = fresh / "app"
        workspace = fresh / "workspace"
        app.mkdir(parents=True)
        workspace.mkdir(parents=True)
        (app / ".offgrid").mkdir()
        (app / ".offgrid" / "state.json").write_bytes(b"state")
        before_app = _tree_snapshot(app)
        before_ws = _tree_snapshot(workspace)
        pack = self._pack().output

        def fail_at(stage):
            if stage == "before_commit":
                raise RuntimeError("injected first install failure")

        with self.assertRaisesRegex(FieldPackError, "restored|rolled back"):
            install_pack(pack, app, workspace=workspace, hook=fail_at)
        self.assertEqual(_tree_snapshot(app), before_app)
        self.assertEqual(_tree_snapshot(workspace), before_ws)
        self.assertFalse((app / "runtime").exists())
        self.assertFalse((app / "models").exists())
        self.assertFalse((workspace / "offgrid-library").exists())
        self.assertFalse(any(fresh.glob("**/.install.lock")))
        self.assertFalse(any(fresh.glob("**/latest.json")))

    def test_stale_install_lock_file_does_not_block_install(self):
        lock = (
            self.target_app.parent
            / f".{self.target_app.name}-field-pack-backups"
            / ".install.lock"
        )
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("pid=999999\nstarted=0\n", encoding="utf-8")
        report = install_pack(
            self._pack().output, self.target_app, workspace=self.target_ws
        )
        self.assertTrue(report.ok)
        self.assertFalse(lock.exists())

    def test_failure_while_writing_model_restores_backed_up_file(self):
        pack = self._pack().output
        before_app = _tree_snapshot(self.target_app)
        before_ws = _tree_snapshot(self.target_ws)
        original = field_pack._install_file
        calls = []

        def failing(staged, target):
            calls.append(target.name)
            if target.name == "model-a.gguf":
                raise OSError("injected write failure")
            return original(staged, target)

        original_install = field_pack._install_file
        field_pack._install_file = failing
        try:
            with self.assertRaisesRegex(FieldPackError, "restored|rolled back"):
                install_pack(pack, self.target_app, workspace=self.target_ws)
        finally:
            field_pack._install_file = original_install
        self.assertEqual(calls[0], "model-a.gguf")
        self.assertEqual(_tree_snapshot(self.target_app), before_app)
        self.assertEqual(_tree_snapshot(self.target_ws), before_ws)

    @unittest.skipUnless(os.name == "posix", "symbolic link creation needs POSIX")
    def test_symlink_in_target_is_refused(self):
        link = self.target_app / "models" / "model-a.gguf"
        link.unlink()
        link.symlink_to(self.target_ws / "keep.txt")
        pack = self._pack().output
        before = _tree_snapshot(self.target_app)
        with self.assertRaisesRegex(FieldPackError, "symbolic link"):
            install_pack(pack, self.target_app, workspace=self.target_ws)
        self.assertEqual(_tree_snapshot(self.target_app), before)


class FieldPackUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app, self.workspace = make_source(self.root / "source")

    def _build(self, output, *, version="field-2"):
        return build_pack(
            self.app,
            output,
            workspace=self.workspace,
            version=version,
            platform="any",
            created="2026-01-02T03:04:05Z",
            models=["model-a.gguf", "model-b.gguf"],
            library_files=["notes/water.md", "guides/fire.md"],
        )

    @staticmethod
    def _hardlinks_supported(folder):
        if not hasattr(os, "link"):
            return False
        probe = folder / ".link-probe"
        probe.mkdir(exist_ok=True)
        first = probe / "one"
        second = probe / "two"
        first.write_bytes(b"probe")
        try:
            if second.exists():
                second.unlink()
            os.link(first, second)
            return os.stat(first).st_ino == os.stat(second).st_ino
        except OSError:
            return False
        finally:
            for path in (second, first):
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                probe.rmdir()
            except OSError:
                pass

    def test_update_directory_reuses_model_and_replaces_runtime(self):
        pack = self.root / "pack-dir"
        self._build(pack)
        old_model_inode = os.stat(pack / "models" / "model-a.gguf").st_ino
        old_ggml_inode = os.stat(pack / "runtime" / "llama" / "ggml.dll").st_ino
        old_library = (pack / "library" / "notes" / "water.md").read_bytes()
        hardlinks = self._hardlinks_supported(self.root)
        # Change the engine.  The source models are changed or removed on
        # purpose: update without model flags must not read them.
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
        _write(self.app / "models" / "model-a.gguf", b"MODEL-A-V3")
        (self.app / "models" / "model-b.gguf").unlink()

        result = update_pack(
            pack,
            self.app,
            version="field-3",
            created="2026-02-03T04:05:06Z",
        )

        self.assertFalse(result.dry_run)
        self.assertFalse(result.zip)
        self.assertEqual(result.manifest["version"], "field-3")
        self.assertEqual(result.manifest["created"], "2026-02-03T04:05:06Z")
        self.assertEqual(result.manifest["platform"], "any")
        self.assertIn("runtime/llama/llama-server", result.changed)
        self.assertIn("README.txt", result.changed)
        self.assertIn("models/model-a.gguf", result.reused)
        self.assertIn("models/model-b.gguf", result.reused)
        self.assertIn("library/notes/water.md", result.reused)
        self.assertIn("runtime/llama/ggml.dll", result.reused)
        self.assertEqual(result.removed, ())
        self.assertGreater(result.bytes_reused, 0)
        self.assertGreater(result.bytes_written, 0)
        self.assertEqual(
            (pack / "runtime" / "llama" / "llama-server").read_bytes(), b"engine v3"
        )
        self.assertEqual(
            (pack / "models" / "model-a.gguf").read_bytes(), b"MODEL-A-V2"
        )
        self.assertEqual(
            (pack / "models" / "model-b.gguf").read_bytes(), b"MODEL-B-V2"
        )
        self.assertEqual(
            (pack / "library" / "notes" / "water.md").read_bytes(), old_library
        )
        if hardlinks:
            self.assertEqual(
                os.stat(pack / "models" / "model-a.gguf").st_ino, old_model_inode
            )
            self.assertEqual(
                os.stat(pack / "runtime" / "llama" / "ggml.dll").st_ino,
                old_ggml_inode,
            )

        report = verify_pack(pack)
        self.assertEqual(report.version, "field-3")
        files = {entry["path"]: entry for entry in report.manifest["files"]}
        self.assertEqual(files["models/model-a.gguf"]["size"], len(b"MODEL-A-V2"))
        self.assertEqual(files["models/model-b.gguf"]["size"], len(b"MODEL-B-V2"))
        self.assertEqual(report.manifest["runtime_version"], "b9001")
        readme = (pack / "README.txt").read_text(encoding="utf-8")
        self.assertIn("Version: field-3", readme)
        self.assertIn("model-a.gguf", readme)
        leftovers = [
            item.name
            for item in self.root.iterdir()
            if ".update-" in item.name or item.name.endswith(".field-pack-update.lock")
        ]
        self.assertEqual(leftovers, [])

    def test_update_directory_reuses_models_without_hardlinks_or_copies(self):
        pack = self.root / "usb-pack"
        self._build(pack)
        model = pack / "models" / "model-a.gguf"
        before = model.stat()
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v4")
        with mock.patch.object(
            field_pack.os, "link", side_effect=OSError("no hardlinks on this drive")
        ):
            with mock.patch.object(
                field_pack.shutil,
                "copyfile",
                side_effect=AssertionError("reused model was copied"),
            ):
                result = update_pack(
                    pack,
                    self.app,
                    version="field-4",
                    created="2026-02-04T05:06:07Z",
                )
        self.assertIn("models/model-a.gguf", result.reused)
        self.assertIn("runtime/llama/llama-server", result.changed)
        after = model.stat()
        self.assertEqual(
            (after.st_ino, after.st_size, after.st_mtime_ns),
            (before.st_ino, before.st_size, before.st_mtime_ns),
        )
        self.assertEqual(model.read_bytes(), b"MODEL-A-V2")
        self.assertEqual(
            (pack / "runtime" / "llama" / "llama-server").read_bytes(),
            b"engine v4",
        )
        self.assertEqual(verify_pack(pack).version, "field-4")

    def test_update_recovers_interrupted_directory_update(self):
        pack = self.root / "crash-pack"
        self._build(pack)
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine crash")
        planned = update_pack(
            pack,
            self.app,
            version="field-crash",
            created="2026-05-06T07:08:09Z",
            dry_run=True,
        )
        backup = field_pack._update_backup_dir(pack)
        files_dir = backup / "files"
        (files_dir / "runtime" / "llama").mkdir(parents=True)
        shutil.move(
            str(pack / "runtime" / "llama" / "llama-server"),
            str(files_dir / "runtime" / "llama" / "llama-server"),
        )
        shutil.move(
            str(pack / "field-pack.json"), str(files_dir / "field-pack.json")
        )
        (pack / "runtime" / "llama" / "llama-server").write_bytes(b"partial engine")
        new_file = pack / "library" / "guides" / "new.md"
        new_file.parent.mkdir(parents=True, exist_ok=True)
        new_file.write_bytes(b"new file from the interrupted update")
        (pack / "field-pack.json").write_bytes(
            field_pack._manifest_bytes(planned.manifest)
        )
        (backup / "journal.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "pack": pack.name,
                    "state": "prepared",
                    "new_paths": [
                        "library/guides/new.md",
                        "runtime/llama/llama-server",
                        "field-pack.json",
                    ],
                    "backup_paths": ["runtime/llama/llama-server", "field-pack.json"],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(FieldPackError):
            verify_pack(pack)
        with self.assertRaisesRegex(FieldPackError, "interrupted update"):
            update_pack(pack, self.app, dry_run=True)
        result = update_pack(
            pack,
            self.app,
            version="field-recovered",
            created="2026-05-07T08:09:10Z",
        )
        self.assertIn("runtime/llama/llama-server", result.changed)
        self.assertIn("models/model-a.gguf", result.reused)
        self.assertFalse(backup.exists())
        self.assertFalse((pack / "library" / "guides" / "new.md").exists())
        self.assertTrue((pack / "library" / "guides" / "fire.md").is_file())
        report = verify_pack(pack)
        self.assertEqual(report.version, "field-recovered")
        self.assertEqual(
            (pack / "runtime" / "llama" / "llama-server").read_bytes(),
            b"engine crash",
        )

    def test_update_cleans_committed_backup_after_interruption(self):
        pack = self.root / "done-pack"
        self._build(pack)
        backup = field_pack._update_backup_dir(pack)
        files_dir = backup / "files"
        files_dir.mkdir(parents=True)
        (files_dir / "field-pack.json").write_bytes(b"old manifest copy")
        (backup / "journal.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "pack": pack.name,
                    "state": "committed",
                    "new_paths": [],
                    "backup_paths": [],
                }
            ),
            encoding="utf-8",
        )
        result = update_pack(
            pack,
            self.app,
            version="field-committed",
            created="2026-05-08T09:10:11Z",
        )
        self.assertFalse(backup.exists())
        self.assertEqual(result.manifest["version"], "field-committed")
        self.assertEqual(verify_pack(pack).version, "field-committed")

    def test_update_cleanup_failure_keeps_committed_backup(self):
        if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can remove folders from a read-only parent")
        pack = self.root / "cleanup-pack"
        self._build(pack)
        backup = field_pack._update_backup_dir(pack)
        opened = []
        locked_files = None

        def block_cleanup(stage):
            nonlocal locked_files
            if stage != "before_commit" or locked_files is not None:
                return
            if os.name == "nt":
                opened.append(open(backup / "files" / "field-pack.json", "rb"))
            else:
                locked_files = backup / "files"
                os.chmod(locked_files, 0o500)

        try:
            with self.assertRaisesRegex(FieldPackError, "was committed"):
                update_pack(
                    pack,
                    self.app,
                    version="field-cleanup",
                    created="2026-05-11T11:12:13Z",
                    hook=block_cleanup,
                    keep_previous=False,
                )
            self.assertTrue(backup.is_dir())
            journal = json.loads(
                (backup / "journal.json").read_text(encoding="utf-8")
            )
            self.assertEqual(journal["state"], "committed")
        finally:
            for handle in opened:
                handle.close()
            if locked_files is not None and locked_files.exists():
                os.chmod(locked_files, 0o700)
        self.assertEqual(verify_pack(pack).version, "field-cleanup")
        result = update_pack(
            pack,
            self.app,
            version="field-cleanup-next",
            created="2026-05-12T11:12:13Z",
            keep_previous=False,
        )
        self.assertFalse(backup.exists())
        self.assertEqual(result.manifest["version"], "field-cleanup-next")
        self.assertEqual(verify_pack(pack).version, "field-cleanup-next")

    def test_update_refuses_unknown_files_in_journal_less_backup(self):
        pack = self.root / "odd-backup-pack"
        self._build(pack)
        backup = field_pack._update_backup_dir(pack)
        (backup / "files").mkdir(parents=True)
        sentinel = backup / "notes.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        with self.assertRaisesRegex(FieldPackError, "no journal"):
            update_pack(pack, self.app)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep me\n")
        verify_pack(pack)
        sentinel.unlink()
        (backup / "journal.json.crash.tmp").write_text("{}", encoding="utf-8")
        result = update_pack(
            pack,
            self.app,
            version="field-no-journal",
            created="2026-05-13T12:13:14Z",
        )
        self.assertFalse(backup.exists())
        self.assertEqual(result.manifest["version"], "field-no-journal")
        self.assertEqual(verify_pack(pack).version, "field-no-journal")

    def test_update_zip_reuses_models_and_rebuilds_runtime(self):
        pack = self.root / "pack.zip"
        self._build(pack)
        with zipfile.ZipFile(pack) as archive:
            old_readme = archive.read("README.txt")
            old_model = archive.read("models/model-a.gguf")
            old_library = archive.read("library/notes/water.md")
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
        _write(self.app / "models" / "model-a.gguf", b"MODEL-A-V3")

        result = update_pack(
            pack,
            self.app,
            version="field-3",
            created="2026-02-03T04:05:06Z",
        )

        self.assertTrue(result.zip)
        self.assertIn("models/model-a.gguf", result.reused)
        self.assertIn("library/notes/water.md", result.reused)
        self.assertIn("runtime/llama/ggml.dll", result.reused)
        self.assertIn("runtime/llama/llama-server", result.changed)
        self.assertIn("README.txt", result.changed)
        report = verify_pack(pack)
        self.assertEqual(report.version, "field-3")
        with zipfile.ZipFile(pack) as archive:
            self.assertEqual(archive.read("models/model-a.gguf"), old_model)
            self.assertEqual(archive.read("library/notes/water.md"), old_library)
            self.assertEqual(
                archive.read("runtime/llama/llama-server"), b"engine v3"
            )
            self.assertNotEqual(archive.read("README.txt"), old_readme)
            for info in archive.infolist():
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        leftovers = [
            item.name
            for item in self.root.iterdir()
            if ".update-" in item.name
            or item.name.endswith(".old")
            or item.name.endswith(".field-pack-update.lock")
        ]
        self.assertEqual(leftovers, [])

    def test_update_model_and_library_selection_reuses_matches_and_removes_old(self):
        pack = self.root / "select.zip"
        self._build(pack)
        _write(self.app / "runtime" / "llama" / "llama-server", b"engine v3")
        _write(self.app / "models" / "model-b.gguf", b"MODEL-B-V3")
        _write(self.workspace / "offgrid-library" / "guides" / "fire.md", b"# Fire v3\n")

        result = update_pack(
            pack,
            self.app,
            version="field-3",
            created="2026-02-03T04:05:06Z",
            workspace=self.workspace,
            models=["model-a.gguf", "model-b.gguf"],
            library_files=["guides/fire.md"],
        )

        self.assertIn("models/model-a.gguf", result.reused)
        self.assertIn("models/model-b.gguf", result.changed)
        self.assertIn("library/guides/fire.md", result.changed)
        self.assertIn("library/notes/water.md", result.removed)
        self.assertIn("runtime/llama/llama-server", result.changed)
        report = verify_pack(pack)
        models = [
            entry["path"]
            for entry in report.manifest["files"]
            if entry["kind"] == "model"
        ]
        library = [
            entry["path"]
            for entry in report.manifest["files"]
            if entry["kind"] == "library"
        ]
        self.assertEqual(models, ["models/model-a.gguf", "models/model-b.gguf"])
        self.assertEqual(library, ["library/guides/fire.md"])
        with zipfile.ZipFile(pack) as archive:
            self.assertEqual(archive.read("models/model-b.gguf"), b"MODEL-B-V3")
            self.assertEqual(archive.read("library/guides/fire.md"), b"# Fire v3\n")
            self.assertNotIn("library/notes/water.md", archive.namelist())

        result = update_pack(
            pack,
            self.app,
            version="field-4",
            created="2026-02-04T05:06:07Z",
            models=[],
        )
        self.assertIn("models/model-a.gguf", result.removed)
        self.assertIn("models/model-b.gguf", result.removed)
        report = verify_pack(pack)
        self.assertEqual(report.manifest["totals"]["models"], 0)
        self.assertEqual(report.manifest["totals"]["library"], 1)

    def test_update_dry_run_and_failures_leave_pack_unchanged(self):
        for name, expect_zip in (("dry-dir", False), ("dry.zip", True)):
            with self.subTest(dry_run=name):
                pack = self.root / name
                self._build(pack)
                before_tree = _tree_snapshot(pack) if pack.is_dir() else None
                before_bytes = None if pack.is_dir() else pack.read_bytes()
                _write(
                    self.app / "runtime" / "llama" / "llama-server",
                    ("engine " + name).encode("utf-8"),
                )
                dry = update_pack(
                    pack,
                    self.app,
                    version="field-4",
                    created="2026-03-04T05:06:07Z",
                    dry_run=True,
                )
                self.assertTrue(dry.dry_run)
                self.assertEqual(dry.zip, expect_zip)
                self.assertIn("runtime/llama/llama-server", dry.changed)
                self.assertIn("models/model-a.gguf", dry.reused)
                if pack.is_dir():
                    self.assertEqual(_tree_snapshot(pack), before_tree)
                else:
                    self.assertEqual(pack.read_bytes(), before_bytes)
                leftovers = [
                    item.name
                    for item in self.root.iterdir()
                    if ".update-" in item.name
                    or item.name.endswith(".field-pack-update.lock")
                ]
                self.assertEqual(leftovers, [])

        for name, expect_zip in (("fail-dir", False), ("fail.zip", True)):
            for stage in ("staged", "before_commit"):
                with self.subTest(pack=name, stage=stage):
                    pack = self.root / name
                    if not pack.exists():
                        self._build(pack)
                    before_tree = _tree_snapshot(pack) if pack.is_dir() else None
                    before_bytes = None if pack.is_dir() else pack.read_bytes()
                    _write(
                        self.app / "runtime" / "llama" / "ggml.dll",
                        b"library " + stage.encode("ascii"),
                    )

                    def fail_at(current, wanted=stage):
                        if current == wanted:
                            raise RuntimeError("injected update failure at " + current)

                    with self.assertRaisesRegex(
                        FieldPackError, "previous pack was left unchanged"
                    ):
                        update_pack(
                            pack,
                            self.app,
                            version="field-5",
                            created="2026-03-05T06:07:08Z",
                            hook=fail_at,
                        )
                    if pack.is_dir():
                        self.assertEqual(_tree_snapshot(pack), before_tree)
                    else:
                        self.assertEqual(pack.read_bytes(), before_bytes)
                    leftovers = [
                        item.name
                        for item in self.root.iterdir()
                        if ".update-" in item.name
                        or item.name.endswith(".field-pack-update.lock")
                    ]
                    self.assertEqual(leftovers, [])

        pack = self.root / "missing-runtime.zip"
        self._build(pack)
        before = pack.read_bytes()
        shutil.rmtree(self.app / "runtime")
        with self.assertRaisesRegex(FieldPackError, "runtime"):
            update_pack(pack, self.app, version="field-6")
        self.assertEqual(pack.read_bytes(), before)

    def test_update_can_keep_runtime_readme_and_all_entries(self):
        pack = self.root / "keep.zip"
        self._build(pack)
        old_report = verify_pack(pack)
        empty = self.root / "empty-app"
        empty.mkdir()
        result = update_pack(
            pack,
            empty,
            version="field-7",
            created="2026-04-05T06:07:08Z",
            include_runtime=False,
            include_readme=False,
        )
        self.assertEqual(result.changed, ())
        self.assertEqual(result.removed, ())
        self.assertEqual(
            set(result.reused),
            {entry["path"] for entry in old_report.manifest["files"]},
        )
        self.assertEqual(result.bytes_written, 0)
        self.assertEqual(result.manifest["runtime_version"], "b9001")
        self.assertEqual(result.manifest["files"], old_report.manifest["files"])
        report = verify_pack(pack)
        self.assertEqual(report.version, "field-7")
        self.assertEqual(report.files, old_report.files)
        with zipfile.ZipFile(pack) as archive:
            self.assertEqual(
                archive.read("runtime/llama/llama-server"), b"engine v2"
            )
            self.assertIn(b"Version: field-2", archive.read("README.txt"))

    def test_update_refuses_tampered_old_pack_without_changes(self):
        good = self.root / "good.zip"
        self._build(good)
        tampered = self.root / "tampered.zip"
        rewrite_zip(
            good,
            tampered,
            replace={"models/model-a.gguf": b"MODEL-X-V2"},
        )
        before = tampered.read_bytes()
        with self.assertRaisesRegex(FieldPackError, "SHA-256 mismatch"):
            update_pack(tampered, self.app, version="field-3")
        self.assertEqual(tampered.read_bytes(), before)
        self.assertFalse(
            any(
                item.name.endswith(".field-pack-update.lock")
                for item in self.root.iterdir()
            )
        )


if __name__ == "__main__":
    unittest.main()
