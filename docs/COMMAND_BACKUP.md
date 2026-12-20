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
| `state` | Small safe files in `.offgrid/command-center/`: `profile.json`, `learning.json`, `security-events.json`, `drones.json`, `drone-log.jsonl`, `model-proof.json`, `field-mode.json`, and similar known state files |
| `guides` | Files in `.offgrid/guides/`, including `<guide>.progress.json` sidecars |
| `projects` | Small regular files under `projects/` |
| `library` | Files under `<library>/notes/` and `<library>/manuals/`; the default library is `offgrid-library` |

The library folder is read from `OFFGRID_LIBRARY` or `config.json`, like the
rest of OffGrid. It must stay inside the workspace. A library folder outside
the workspace is not backed up, and a library section is not restored into one.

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
    create_backup,
    inspect_backup,
    preview_restore,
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
`preview_restore` and `restore_backup` to choose a workspace-relative library
folder.

All functions raise `BackupError` with a short message on failure. Errors never
include the passphrase.

## Locked workspace guard

If the workspace's Command Center private lock is locked,
`offgrid command-backup create` and `offgrid command-backup restore` stop with
a clear error so encrypted private files are not copied or overwritten by
surprise. Unlock the workspace in Command Center first. If you really need to
run the command while files are encrypted, add `--allow-locked`. The read-only
`inspect` and `preview` actions stay available.

## Move to another laptop

1. On the old laptop, call `create_backup` with an output path on a USB stick.
2. Copy the file to the new laptop. Keep the passphrase separate.
3. Call `inspect_backup` to verify the file and passphrase. Scheduled backups
   from the Command Center run the same verification check before they update
   the schedule or rotate old files; a failed new backup is removed.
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
