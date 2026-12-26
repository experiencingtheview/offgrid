# Command Center backup, restore, and move

The Command Center keeps your local profile, learning progress, projects,
guides, notes, and other small state files. The backup module saves that state
into **one encrypted file** and restores it into the same or another workspace.
A USB stick can carry the file to a new laptop. No network or cloud account is
needed.

The code is in `offgrid/command_backup.py`. It uses only the Python standard
library, so it does not need OpenSSL.

## What goes into a backup

| Section | Files |
| --- | --- |
| `state` | Small safe files in `.offgrid/command-center/`: `profile.json`, `learning.json`, `security-events.json`, `drones.json`, `drone-log.jsonl`, `model-proof.json`, `field-mode.json`, `peer-settings.json`, and similar known state files |
| `guides` | Files in `.offgrid/guides/`, including `<guide>.progress.json` sidecars |
| `projects` | Small regular files under `projects/` |
| `library` | Files under `<library>/notes/` and `<library>/manuals/`; the default library is `offgrid-library` |

The library folder is read from `OFFGRID_LIBRARY` or `config.json`, like the
rest of OffGrid. It must stay inside the workspace. A library folder outside
the workspace is not backed up, and a library section is not restored into one.

The saved Command Center loopback local-model endpoint and LAN peer settings in
`.offgrid/command-center/peer-settings.json` (`allow_peer`, `mode`, `peer_name`,
`local_endpoint_enabled`, `local_endpoint_url`, `local_endpoint_model`) are
small state files. They are included in every backup and restored with the
rest of Command Center state. They hold no API key or password. The external
model server and its models are not in the backup.

## What stays out

A backup deliberately leaves out secrets and large assets:

- `.offgrid/hub-access.json`, `studio-key`, `fleet-token`, `sync-token`,
  `wall-lock.json`, session files, cookies, and TLS keys or certificates;
- `models/`, `runtime/`, `.downloads/`, model files, binaries, archives, audio,
  and video;
- logs, temporary files, caches, `.git`, virtual environments, `node_modules`,
  hidden files, and secret-like files such as `.env`, `*.key`, `*.pem`,
  `credentials.json`, and `secrets.json`;
- symlinks, including linked folders;
- library collections (only own `notes/` and `manuals/` are included);
- files larger than 32 MB, and any backup larger than 128 MB or 5000 files.

After a restore on a new machine, OffGrid makes fresh keys and pairing codes
when needed. Never put a passphrase in a file name or a shared note.

## Encryption and integrity

The file starts with the magic `OGCMDBCK`, a format version, and fixed
encryption settings:

- key derivation: PBKDF2-HMAC-SHA256, fresh 16-byte salt, 310,000 rounds,
  producing separate 32-byte encryption and authentication keys;
- encryption: ChaCha20 (RFC 8439) with a fresh 12-byte nonce and counter 1;
- authentication: HMAC-SHA256 over the header and ciphertext (encrypt-then-MAC);
- payload: a gzip-compressed tar archive with a JSON manifest of paths, sizes,
  and SHA-256 hashes for every file.

The passphrase must be at least 8 characters. It is never written to the
archive, a log, or a result. It cannot be recovered if lost.

The construction is simple and versioned, but it has not had an independent
security audit. For very sensitive data, also use full-disk encryption on the
computer and the USB stick.

## Limits

| Limit | Value |
| --- | --- |
| Largest single file | 32 MB |
| Largest total of backed-up files | 128 MB |
| Largest number of files | 5000 |
| Largest backup file | 192 MB |
| Passphrase length | 8 to 1024 characters |

State files over the single-file limit stop the backup with a clear error.
Large optional files in projects, guides, notes, or manuals are skipped.

## Python API

```python
from pathlib import Path
from offgrid.command_backup import (
    cleanup_drill_folders,
    create_backup,
    inspect_backup,
    preview_restore,
    restore_drill,
    restore_backup,
)

backup = create_backup(Path("."), Path("/media/USB/command.ogcb"), passphrase)

# Check the passphrase and list metadata. No files are written.
metadata = inspect_backup(backup, passphrase)

# Check what a restore would write and show file conflicts. No files are written.
plan = preview_restore(backup, Path("D:/new-offgrid"), passphrase)

# Restore into a workspace. Use replace=True only to overwrite existing files.
result = restore_backup(backup, Path("D:/new-offgrid"), passphrase, replace=False)
```

`list_backup` is an alias for `inspect_backup`. `overwrite=True` lets
`create_backup` replace an existing backup file. `library_dir` can be passed to
`preview_restore`, `restore_backup`, and `restore_drill` to choose a
workspace-relative library folder.

All functions except `restore_drill` raise `BackupError` with a short message on
failure. Errors never include the passphrase. `restore_drill` returns a JSON-
ready report with `ok=False` and failed checks instead of raising for a missing,
damaged, or wrong-passphrase backup.

## Restore drill

A restore drill proves that a backup can be opened and restored. It is a
practice run, not a real restore. Run it after you copy a backup to a USB stick
or before you trust a backup for a move.

```python
report = restore_drill(backup, passphrase, workspace_root=Path("."))
if report["ok"]:
    print("restore drill passed")
else:
    print(report["errors"])
```

With the command:

```console
offgrid command-backup drill /media/USB/command.ogcb \
  --workspace /path/to/workspace \
  --passphrase-file /path/to/passphrase.txt \
  --json
```

Add `--keep` to keep the temporary restored workspace for inspection. The
command exits `1` when the drill fails and prints each failed check. In the
Command Center, **Test restore** runs the same drill for the backup path and
password in the Backup and move form. A failed drill returns HTTP `400` with
`ok: false`, an error message, and the failed check list. It never changes the
real workspace.

`restore_drill` does these steps:

1. opens the encrypted container with the passphrase and checks the
authentication tag;
2. checks the manifest, paths, sizes, and every stored file hash;
3. creates a new temporary folder outside your real workspace;
4. restores the backup into that temporary folder with `restore_backup`;
5. walks the restored tree and checks every path, size, and SHA-256 against the
manifest, and checks for missing, unexpected, link, or secret-like paths;
6. removes the temporary folder before it returns.

The report has these keys:

- `ok`: true only when every check passed;
- `archive`, `files`, `bytes`, `sections`, `schema`, `created_at`, and
`manifest_digest`;
- `checks`: a map of `decrypt`, `manifest`, `restore`, `hashes`, `no_secrets`,
`no_unexpected`, and `cleanup`; each value has `ok` and `detail`;
- `errors`: short failure strings, never the passphrase or file contents;
- `kept` and `temp_dir`: `kept` is true only when the temporary workspace was
kept with `keep=True`, and `temp_dir` is shown only then.

Use `keep=True` to keep the temporary workspace for inspection. The caller must
remove it after use. Pass `workspace_root` so the drill refuses to create its
temporary folder inside the real workspace. Without `workspace_root`, the drill
still writes only to a new folder under the system temporary directory.

### Clean up old kept drill folders

Kept drill folders use the prefix `offgrid-restore-drill-` in the system
temporary folder. Remove old ones with:

```python
report = cleanup_drill_folders(temp_root=Path(tempfile.gettempdir()), max_age_days=7, keep=3, workspace_root=Path("."))
if report["ok"]:
    print("removed", len(report["removed"]), "folders")
```

On the command line, run:

```console
offgrid command-backup cleanup-drills [--temp-root DIR] [--max-age-days 7] [--keep-drills 3] [--workspace WS] [--json]
```

`--workspace` protects the real workspace from cleanup; a temporary folder inside
it is refused.

`cleanup_drill_folders` scans only the immediate children of `temp_root`
(default: the system temporary folder) whose names start with
`offgrid-restore-drill-`. It keeps the newest `keep` folders unless they are
older than `max_age_days`, and removes the rest. Links and junctions are
skipped and never followed. It refuses a temporary folder inside
`workspace_root` and never deletes workspace files. `max_age_days` must be
between 1 and 3650; `keep` must be between 0 and 1000. The report has `ok`,
`removed`, `kept`, `skipped`, `freed_bytes`, `errors`, and `temp_root`.

## Scheduled backups

Command Center backup reminders can also run a restore drill after each
scheduled backup. Turn on **Test restore after each scheduled backup (restore
drill)** in the backup schedule settings, or set `"drill": true` in the
schedule file. The drill runs only
after the new backup passes verification. A failed drill removes the new
backup and reports an error, the same way a failed verification does. The
schedule status keeps only a short summary of the latest drill: `ok`, time,
backup name, file count, bytes, bounded check details, and errors. The backup
password is never stored in the schedule or the summary.

Use `cleanup_drill_folders` to remove temporary folders left by drills run
with `--keep` or `keep=True`. Regular drills remove their temporary folder
before they return.

Limits:

- A drill uses temporary disk space up to the restored size. The backup limits
  still apply.
- It checks this computer, this module, and this backup file. It does not prove
  that another computer or editor will open the restored files.
- It does not test the USB stick, a different passphrase, or encryption of the
  disk. Copy the backup to a second place as well.
- A failed cleanup leaves a temporary copy of the restored files. The report
  names the folder in the `cleanup` detail and in `errors`; remove it yourself.
- It never changes the real workspace, and it does not replace a real restore
  check after you move to a new laptop.

## Locked workspace guard

If the workspace's Command Center private lock is locked,
`offgrid command-backup create` and `offgrid command-backup restore` stop with
a clear error so encrypted private files are not copied or overwritten by
surprise. Unlock the workspace in Command Center first. If you really need to
run the command while files are encrypted, add `--allow-locked`. The read-only
`inspect`, `preview`, and `drill` actions stay available.

## Move to another laptop

1. On the old laptop, call `create_backup` with an output path on a USB stick.
2. Copy the file to the new laptop. Keep the passphrase separate.
3. Call `inspect_backup` to verify the file and passphrase. Scheduled backups
   from the Command Center run the same verification check before they update
   the schedule or rotate old files; a failed new backup is removed. When the
   schedule's restore drill option is on, the new backup must also pass
   `restore_drill` before it is kept.
4. Call `preview_restore` to list files and any conflicts. Nothing is written.
5. Call `restore_backup` with the new workspace path.
6. Start the Command Center or Studio and check the restored state.

The backup file is already encrypted. Copying it to a USB stick does not expose
its contents, but anyone with the file and the passphrase can open it.

## Conflicts and rollback

Nothing is written until the passphrase, header, MAC, archive paths, manifest,
and file hashes all pass.

- Without `replace=True`, restore stops if any target file already exists. The
  error lists the first conflicts.
- With `replace=True`, existing target files are overwritten. Other files in
  the workspace are left alone.
- If any write fails during a restore, files already written are put back,
  new files are removed, and new empty folders are cleaned up.
- The restore refuses symlinks in the source archive or in the destination
  path. It also refuses a directory target where a file belongs.

## Honest limits

- This is a backup of small Command Center state, not a full disk image.
- It is not a sync tool. It does not merge two workspaces. The last restore
  decides the state.
- Models, runtimes, library collections, and large project assets must be
  copied or downloaded separately.
- Restoring does not make old secrets come back, and it does not sign you in
  on a new device.
- A backup without a safe passphrase is not private. Use a long, unique
  passphrase and keep a copy somewhere safe.
