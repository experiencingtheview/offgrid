# Offline release guard server

The release guard is a small, dependency-free LAN service for a hardware server
that owns the offline release mirror. It verifies the six pinned Python
archives, keeps `launch/python-tree-digests.txt` in sync with them, serves the
files to other machines, and reports every finding.

It never downloads anything. A mirror is healthy only when the files are
already on disk and match the pins in `launch/bootstrap.sh` and
`launch/bootstrap.ps1`.

## What it checks

- the host is POSIX, so archive executable bits survive extraction;
- the serving disk has at least `--min-free-gb` free;
- all six archives exist, are regular files, and match their pinned SHA-256;
- the digest table exists and matches the archives;
- optionally, `--artifacts` contains a signed portable release that verifies
  against the pinned public key.

## What it fixes by itself

When all six archives verify, the guard can rebuild a missing, malformed,
stale, or incomplete digest table. It preserves the table's comment header and
replaces it atomically. A repaired table is reported as `fixed`, not silently
changed.

It does **not** fabricate or download a missing archive, change a broken signed
release, make a read-only table writable, replace failing hardware, or free disk
space. Those are reported as `needs_human` with the exact path and next action.

## Layout on the server

```text
/srv/offgrid/
  repo/                         source checkout (launch/, offgrid/, scripts/)
    launch/python-tree-digests.txt
  archives/
    darwin-arm64.tar.gz
    darwin-x64.tar.gz
    linux-arm64.tar.gz
    linux-x64.tar.gz
    windows-arm64.tar.gz
    windows-x64.tar.gz
  releases/                     optional signed portable release files
    offgrid-portable.zip
    SHA256SUMS
    offgrid-release.json
    offgrid-release.json.sig
/var/lib/offgrid-release-guard/
  active-notifications.json
  notifications.jsonl
```

Copy the archives from a machine that already has the pinned downloads. The
names are the platform keys, not the upstream asset names. The release check
can populate a cache with `--archive-dir` and then the server can use it
directly; no network is needed after that copy.

## One check

```console
python3 scripts/offline_release_server.py --once \
  --repo /srv/offgrid/repo \
  --archives /srv/offgrid/archives \
  --state-dir /var/lib/offgrid-release-guard
```

Exit code `0` means the mirror is healthy. `1` means a human must act. Evidence,
including every failed check and its repair instruction, is printed and written
to the notification log.

## Run the server

```console
python3 scripts/offline_release_server.py \
  --repo /srv/offgrid/repo \
  --archives /srv/offgrid/archives \
  --artifacts /srv/offgrid/releases \
  --state-dir /var/lib/offgrid-release-guard \
  --host 0.0.0.0 --port 8790 --interval 300
```

The dashboard is at `/`, status at `/api/status`, notifications at
`/api/notifications`, health at `/health`, and files at `/artifacts/<name>`.
`/health` returns HTTP `503` while anything needs a human. The server keeps
serving status and files so the failure is visible instead of disappearing.

It serves only known files: the digest table, the six archives, and the four
named release files in `--artifacts`. There is no directory browsing, no
arbitrary file serving, and no path traversal.

## Notifications

Every failed check, every automatic repair, and every recovery is a
notification. Repeated findings are deduplicated across restarts, so a
persistent fault does not fill the log, while a new or changed fault or a
recovery is reported again. New events go to:

- the console and the service journal;
- `notifications.jsonl`;
- `/api/notifications` and the dashboard, which also keeps recent notified
  events so a repair or recovery is visible after it happens;
- optionally, a local command passed as `--notify-command`.

The command receives the notification as one JSON object on stdin and can be
`notify-send`, a local mail command, or a Home Assistant bridge that is already
available on the machine. It is never required for network access. For example:

```console
--notify-command 'notify-send "OffGrid release guard"'
```

## systemd

Create a dedicated user, then install a unit like this:

```ini
[Unit]
Description=OffGrid offline release guard
After=network.target

[Service]
Type=simple
User=offgrid
Group=offgrid
WorkingDirectory=/srv/offgrid/repo
ExecStart=/usr/bin/python3 /srv/offgrid/repo/scripts/offline_release_server.py \
  --repo /srv/offgrid/repo \
  --archives /srv/offgrid/archives \
  --artifacts /srv/offgrid/releases \
  --state-dir /var/lib/offgrid-release-guard \
  --host 0.0.0.0 --port 8790
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Keep the repository and archives readable by the service user and the digest
table writable by it. Do not run the service as root.

## Security and network boundaries

- Bind to `127.0.0.1` unless the mirror must be used from other LAN machines.
- The server has no authentication. Keep it on a trusted private LAN or put a
  TLS reverse proxy in front of it; do not expose it to the internet.
- The dashboard displays paths, hardware details, and check results. It
  contains no credentials, model data, or user files.
- The archive files and signed release files are public release material. The
  guard refuses symlinks and only serves the explicit allowlist.
- The guard does not execute downloaded archives. It extracts them for hashing,
  which is why it must run on a POSIX host.
