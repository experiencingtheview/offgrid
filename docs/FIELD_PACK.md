# OffGrid USB field packs

A field pack carries the files an offline computer needs into one checked
folder or zip file:

- the pinned `llama.cpp` engine under `runtime/llama/`;
- one or more chosen `.gguf` model files under `models/`;
- selected files from the workspace library under `library/`;
- a plain `README.txt` (optional) and a `field-pack.json` manifest.

Built-in lessons ship inside the OffGrid code, so they are not copied into a
pack. The pack holds no `.offgrid` state, settings, keys, tokens, or account
files. A build refuses secret-looking names such as `.env`, `*.key`, `*.pem`,
`config.json`, `hub-access.json`, and `id_rsa`.

The pack is for copies between computers. Build it on a machine that has the
files, then verify and install it on the offline machine. Nothing in the pack
tools uses the network.

## Build a pack

From Python:

```python
from pathlib import Path
from offgrid.field_pack import build_pack

build_pack(
    Path("/path/to/offgrid-app"),          # app folder with runtime/ and models/
    Path("/media/USB/offgrid-field-pack.zip"),
    workspace=Path("/path/to/workspace"),  # holds offgrid-library/
    version="field-2026-1",
    models=["Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf"],
    library_files=["notes/water.md", "guides/"],
)
```

With the app command:

```console
offgrid field-pack build /media/USB/offgrid-field-pack.zip \
  --source /path/to/offgrid-app \
  --workspace /path/to/workspace \
  --version field-2026-1 \
  --model Qwen2.5-Coder-0.5B-Instruct-Q4_K_M.gguf \
  --library notes/water.md --library guides
```

Pass `--all-models` (or omit `models=` in Python) to include every `.gguf` in
`models/`. Use `--no-runtime`, `--no-readme`, or a library-only selection for a
smaller pack. The output can be a `.zip` file or a folder. An existing output
needs `--force` (or `force=True`).

`build_pack` returns a `PackBuildResult` with `output`, `manifest`, `files`,
`bytes`, and `zip`.

### Manifest

`field-pack.json` has schema `offgrid.field-pack/1`. It records:

- the pack version, platform (for example `windows-x64` or `any`), build time,
  app version, and llama.cpp runtime version;
- every file with its POSIX path, kind (`runtime`, `model`, `library`, or
  `document`), size, SHA-256, and executable flag;
- counts and totals, plus the list of excluded patterns.

Paths must be relative and canonical. Absolute paths, drive letters, `..`,
backslashes, hidden or secret names, duplicate names, and symlinks are refused.

## Check a pack

```python
from offgrid.field_pack import verify_pack, describe_pack, list_packs

report = verify_pack("/media/USB/offgrid-field-pack.zip")
print(report.version, report.platform, report.files, report.bytes)

print(describe_pack("/media/USB/offgrid-field-pack.zip"))
print(list_packs("/media/USB"))
```

```console
offgrid field-pack verify /media/USB/offgrid-field-pack.zip
offgrid field-pack list /media/USB
```

Verification checks every file's size and SHA-256 and rejects:

- a changed file (same size or different size);
- a missing file or an extra file;
- a symlink or special file in a zip or folder pack;
- unsafe names or traversal paths;
- a manifest with wrong totals or unknown fields.

`verify_pack(path, platform=...)` also refuses a pack made for another
platform. The default does not add a platform check.

## Install or update

```python
from offgrid.field_pack import install_pack

report = install_pack(
    "/media/USB/offgrid-field-pack.zip",
    Path("/path/to/target/offgrid-app"),
    workspace=Path("/path/to/target/workspace"),
)
print(report.as_dict())
```

```console
offgrid field-pack install /media/USB/offgrid-field-pack.zip \
  --app /path/to/target/offgrid-app \
  --workspace /path/to/target/workspace
```

The installer:

1. verifies the whole pack before changing anything;
2. checks the pack platform unless `--allow-platform-mismatch` is given;
3. stages the files in a temporary folder;
4. moves the old `runtime/llama/` and any replaced model or library files into
   a private backup folder;
5. swaps in the new runtime and writes the new model and library files;
6. keeps `.offgrid`, other workspace files, and models or library files that
   are not in the pack untouched;
7. writes a small install receipt with no secrets.

If any step fails, the old runtime, model, and library files are put back and
an error is raised. The old files are kept after a successful update under
`.<app-folder-name>-field-pack-backups/` beside the app folder. Up to three
backups are kept. Use `--backup-dir` (or `backup_dir=`) to choose another
private folder. A backup folder inside `.offgrid` is refused.

Installed files and backups use owner-only permissions where the system
supports them: `0600` for files and `0700` for executables and folders.

Use `dry_run=True` (`--dry-run`) to verify the pack and see the planned file
counts without changing the target.

### Library files

When the target workspace is given, library files go to
`<workspace>/offgrid-library/<path>` by default. Use `library_dir` /
`--library-dir` to choose another relative folder. Hidden folders, `..`, and
anything inside `.offgrid` are refused. Only files named in the pack are
written; other files in the library folder stay as they are.

### Locked workspace guard

If the workspace's Command Center private lock is locked, `offgrid field-pack
build` and `offgrid field-pack install` stop with a clear error before reading
or writing private files. This check reads `private-lock.json` only and never
marks an unlocked session as locked. Unlock the workspace in Command Center
first. If you really need to build or install while files are encrypted, add
`--allow-locked`; `--dry-run` remains read-only and does not need the flag.

## Limits

- A pack is not signed by the OffGrid release key. Its manifest proves the
  files match what the builder wrote; keep the USB stick under your control if
  that matters.
- A field pack updates the engine, models, and library files only. It does not
  update the OffGrid Python code or the built-in lessons.
- Install one pack at a time. A second install waits with a clear error if the
  install lock is active.
- Large models make large packs. Packing and verifying hash every file, so
  expect it to take time.
