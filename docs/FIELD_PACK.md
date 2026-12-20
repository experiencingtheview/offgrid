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

## Install a pack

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
build`, `offgrid field-pack install`, and `offgrid field-pack update` stop with
a clear error before reading or writing private files. This check reads
`private-lock.json` only and never marks an unlocked session as locked. Unlock
the workspace in Command Center first. If you really need to build, install,
or update while files are encrypted, add `--allow-locked`; `--dry-run` remains
read-only and does not need the flag.

## Update an existing pack

Use `update` to refresh a pack in place from a new app or workspace folder.
The existing pack is verified first. Large unchanged files, such as models,
are reused from the old pack instead of being copied from the new source.

```console
offgrid field-pack update /media/USB/offgrid-field-pack.zip \
  --source /path/to/new-offgrid-app \
  --version field-2026-2
```

By default, update:

1. rebuilds `runtime/llama/` from the new `--source` app folder;
2. rebuilds `README.txt` from the new metadata and contents;
3. keeps the existing model entries unchanged, without reading the source
   models;
4. keeps the existing library entries unchanged;
5. keeps the old platform unless `--platform` is given;
6. uses this app version for `--version` when no label is given.

Options change one part at a time:

- `--model NAME` selects new models from the source, `--all-models` includes
every `.gguf` there, and `--no-models` removes model files from the pack.
Selected models replace the old model set.
- `--library PATH` replaces the pack library with the selected files or folders
from the workspace. Use `--workspace` and `--library-dir` to choose the
library folder. Use `--no-library` to remove all library files from the pack;
it cannot be combined with `--library`.
- `--no-runtime` keeps the existing engine files, and `--no-readme` keeps the
existing `README.txt`. With `--no-runtime` and no model selection, `--source`
can be an empty folder.
- `--dry-run` verifies the old pack and reports changed, reused, and removed
files without writing anything. `--json` prints the same counts and file path
lists as JSON.

Update reuses any entry whose path, size, SHA-256, and executable flag match
the new plan. For a folder pack, unchanged files stay in place untouched, so
models are not copied or rewritten even on FAT or exFAT drives without
hardlinks. Replaced and removed files move into a private backup folder beside
the pack, new files are written in place, and the new manifest is written last
and verified. On any failure, the old files are moved back and the backup
folder is removed, so the previous pack stays unchanged. If the process stops
partway through, the next update finds the journal beside the pack and
restores the old pack before it starts; a dry run reports the interrupted
state without writing. For a zip pack, a new
archive is staged with stored bytes copied without recompressing, verified,
and then atomically replaced. Reused files are still listed in the new manifest
and checked by the final verify.

An update lock beside the pack stops two updates from writing it at once.

From Python:

```python
from pathlib import Path
from offgrid.field_pack import update_pack

result = update_pack(
    Path("/media/USB/offgrid-field-pack.zip"),
    Path("/path/to/new-offgrid-app"),
    version="field-2026-2",
    workspace=Path("/path/to/workspace"),
)
print(result.as_dict())
print("reused:", result.reused)
```

Omit `models` or `library_files` to keep those entries. Pass a list to replace
the selection, `models=None` to include every `.gguf` from the source, or an
empty list to remove that kind. `include_runtime=False` and
`include_readme=False` keep the old engine and README. `update_pack` returns a
`PackUpdateResult` with `changed`, `reused`, and `removed` pack paths plus
`bytes_written` and `bytes_reused`.

Update only changes the pack contents. It does not update the OffGrid Python
code or built-in lessons on a target computer. Large zip packs still take
time to verify and rewrite the archive container, even when stored model bytes
are copied without recompression.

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
