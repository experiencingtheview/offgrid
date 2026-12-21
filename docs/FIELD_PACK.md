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
`bytes`, `zip`, `signed`, and `signature_key_id`.

Pass `signing_key=` (a 32-byte Ed25519 seed or a key file path) to build a
signed pack. The key file holds exactly 64 hexadecimal characters; on POSIX it
must not be readable by other users (`chmod 600`). With the command:

```console
offgrid field-pack build /media/USB/offgrid-field-pack.zip \
  --source /path/to/offgrid-app \
  --sign-key /path/to/field-signing.key
```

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
- a manifest with wrong totals or unknown fields;
- a signature that is present but invalid, does not match the manifest, or
  names a key that is not trusted.

`verify_pack(path, platform=...)` also refuses a pack made for another
platform. The default does not add a platform check.

Each `PackReport`, `describe_pack`, `list_packs`, install, update, and rollback
result includes the JSON-ready signature trust fields:

- `signature_status`: one of `unsigned`, `trusted`, `untrusted`, or `invalid`
  (`list_packs` uses `unknown` for a pack that could not be verified at all);
- `signature_trusted`: true only when a signature is present, valid, and made
  by a trusted key;
- `signature_key_id`, `signature_verified`, and `signature_error`;
- `signature_required`: true when the call passed `require_signature=True`.

The older `signed` field is still included. An unsigned pack stays valid by
default, but `signature_trusted` is false and the pack is not authenticated.
Pass `require_signature=True` (or `--require-signature`) to refuse unsigned
packs. A signature must always be valid and trusted when it is present; it is
never silently ignored. `describe_pack(verify=True)` returns the same trust
fields a page can show as a badge.

## Sign and verify a pack

Signing uses the existing Ed25519 code and the pinned public keys in
`offgrid/release_keys.py`. No key is fetched from the network. The signature is
a detached file named `field-pack.json.sig` in a folder pack or inside a zip
pack. It is not listed in the manifest file list. It records the schema,
algorithm, key ID, manifest SHA-256, and signature value, and it signs the
exact canonical bytes of `field-pack.json` with a field-pack domain prefix.

By default, the pinned OffGrid release keys are trusted. To trust a local
key, pass a mapping of key ID to public key with `trusted_keys=`. The mapping
adds or overrides entries and never removes the pinned keys. For the command,
repeat `--trust-key KEY_ID=PUBLIC_KEY_HEX`; the public key is 64 hexadecimal
characters. Keep the private seed out of the pack, the repository, and chat.

```python
from offgrid.field_pack import sign_pack, verify_pack, verify_pack_signature

# Public key derived from an ephemeral test seed; use your own key.
local_key_id = "ed25519-..."
local_public_key = "..."
trusted = {local_key_id: local_public_key}

sign_pack(
    "/media/USB/offgrid-field-pack.zip",
    "/path/to/field-signing.key",       # 32-byte seed or 0600 key file
    trusted_keys=trusted,
    replace=False,
)
report = verify_pack(
    "/media/USB/offgrid-field-pack.zip",
    trusted_keys=trusted,
    require_signature=True,
)
print(report.signed, report.signature_key_id, report.signature_verified)
print(verify_pack_signature("/media/USB/offgrid-field-pack.zip", trusted_keys=trusted))
```

`sign_pack` verifies the whole pack before writing the signature. It refuses a
pack that is already signed unless `replace=True` is given. It also refuses a
manifest that is not canonical JSON; rebuild or update the pack first.
`sign_pack` accepts the seed bytes or a key file path, and
`key_id_for_signing_key` returns the matching key ID.

### Make a signing key

`generate_signing_key(path, force=False)` creates a new Ed25519 signing key for
local field-pack signing. It writes exactly 64 lowercase hexadecimal characters
(the 32-byte seed) to the file, atomically and with owner-only permissions where
the system supports them. It refuses to replace an existing file unless
`force=True` and refuses symbolic links. The function does not print or return
the private seed.

```python
from offgrid.field_pack import generate_signing_key, signing_key_info

key = generate_signing_key("/path/to/field-signing.key")
print(key.key_id, key.public_key, key.trusted_key)
print(signing_key_info("/path/to/field-signing.key"))
```

`signing_key_info` returns the public key details and a ready-to-use
`KEY_ID=PUBLIC_KEY_HEX` entry, never the private seed. Keep the key file private
and offline; do not copy it into a pack or the repository.

```console
offgrid field-pack keygen /path/to/field-signing.key
offgrid field-pack sign /media/USB/offgrid-field-pack.zip \
  --key /path/to/field-signing.key \
  --trust-key KEY_ID=PUBLIC_KEY_HEX

offgrid field-pack verify /media/USB/offgrid-field-pack.zip \
  --require-signature \
  --trust-key KEY_ID=PUBLIC_KEY_HEX
```

The verification and describe commands print the signature trust state. Pass
`--trust-key` for local keys; only the pinned release keys are trusted by
default.

A signature proves that the manifest was signed by a trusted key. It does not
prove that the pack is safe to run or that the signing key was kept secret. An
unsigned pack still proves only that its files match the manifest written by
its builder, not who built it.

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
  --workspace /path/to/target/workspace \
  --require-signature
```

Pass `trusted_keys=` or `--trust-key` to install a pack signed by a local key
that is not in the pinned release key list.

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
- `--sign-key PATH` re-signs the new manifest with that key. A signed pack is
refused when its manifest changes and no signing key is given, unless
`--allow-unsigned` is passed to drop the signature.
- `--no-previous` does not keep any previous generation after a successful
  update. By default one previous generation is kept for rollback. Use
  `--keep-previous N` (or `keep_previous=N` / `keep_previous_count=N` in
  Python) to keep up to five previous generations.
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

### Previous generations and rollback

After a successful update, the newest previous pack is kept beside the current
pack as `.<pack-name>.field-pack-previous` (a folder for folder packs, a file
for zip packs). Older retained generations use the same name with `-2`, `-3`,
and so on, up to `MAX_PREVIOUS_GENERATIONS` (5). The default is one previous
generation, which matches older releases: `keep_previous=True` keeps one and
`keep_previous=False` removes all retained generations. Pass a whole number such
as `keep_previous=3` or `keep_previous_count=3` to keep several; a later update
rotates the list and drops the oldest generation beyond the bound.

Folder packs store only the changed or removed old files, the old manifest, the
old signature when present, and a small journal in each generation folder.
Older folder generations are reconstructed through the newer backup chain and
the current pack, so unchanged large models stay shared and are not copied
again. Zip packs keep the whole old archive for each retained generation, so
budget disk space for each extra zip.

```console
offgrid field-pack update /media/USB/offgrid-field-pack.zip \
  --source /path/to/new-offgrid-app \
  --keep-previous 3 \
  --sign-key /path/to/field-signing.key

offgrid field-pack rollback /media/USB/offgrid-field-pack.zip --generation 2
```

`rollback_pack(pack_path, trusted_keys=..., require_signature=...,
 generation=1)` checks the selected generation before it changes anything.
Generation `1` is the newest; `2` is one generation older, and so on up to the
configured history. It verifies every old file's size and SHA-256, the old
manifest, and the old signature when that generation was signed. It refuses a
missing, damaged, or untrusted generation and leaves the current pack
unchanged. When the checks pass, it restores the pack and keeps the failed
current pack beside the pack as `.<pack-name>.field-pack-failed` for diagnosis.
Signed rollback restores that generation's manifest and signature bytes
exactly.

A successful rollback consumes the selected generation and all newer retained
generations; any older generations are renumbered from `1`. The failed copy
stays until the next rollback replaces it. If a process stops partway through an
update or rollback, the next update or rollback recovers the pack state and the
generation order before it starts. A dry-run update still reports an
interrupted folder update without writing.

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
`bytes_written`, `bytes_reused`, the signature trust fields, `previous`
(the newest retained previous path when one was kept), and
`previous_generations` (all retained paths, newest first). `rollback_pack`
returns a `PackRollbackResult` with the restored manifest, `restored_from`,
`failed_copy`, `generation`, `previous_generations`, and signature status.

Update only changes the pack contents. It does not update the OffGrid Python
code or built-in lessons on a target computer. Large zip packs still take
time to verify and rewrite the archive container, even when stored model bytes
are copied without recompression.

## Limits

- Signing is optional. Without a signature, the manifest proves only that the
  files match what the builder wrote, not who built them. A pack built here is
  unsigned unless you pass a signing key. A local signing key is not trusted
  until you pass its key ID and public key; only the pinned release keys are
  trusted by default. Keep the USB stick under your control if that matters.
- Signing does not protect against a lost signing key or a compromised build
  machine. Verify the key ID and keep the private seed offline (`chmod 600`).
  `generate_signing_key` makes a key file but cannot protect it from a
  compromised account.
- Rollback keeps one previous generation by default and can keep up to five,
  plus one failed copy, so it needs disk space for them. A folder pack keeps
  only changed and removed old files; a zip pack keeps a full copy of the old
  archive for each retained generation. Rollback does not remove the failed
  copy automatically.
- A folder pack that keeps several generations needs the chain intact; a damaged
  older generation is refused instead of guessing at missing files.
- A field pack updates the engine, models, and library files only. It does not
  update the OffGrid Python code or the built-in lessons.
- Install one pack at a time. A second install waits with a clear error if the
  install lock is active. Updates and rollbacks share the update lock.
- Large models make large packs. Packing and verifying hash every file, so
  expect it to take time.
