# Recover the OffGrid phone hub

Use this when the hub, Studio, the model or the phone stops working. These
steps keep your chats, models, logs and key. The full hub guide is in
[TERMUX_HUB.md](TERMUX_HUB.md); the hub feature commands (pairing, HTTPS,
shared chats, wall lock, backups, fleet wake/doctor and self-test) are in
[TERMUX_FEATURES.md](TERMUX_FEATURES.md).

In Termux, go to the OffGrid folder and run the read-only check:

```console
cd ~/offgrid-0.1.0
sh scripts/termux_repair.sh
```

## 1. Check the hub

```console
sh scripts/termux_hub.sh --status
```

Look for the hub process, Studio health, the URL, the mode, the battery state
and the saved limits. Start the hub if it is not running:

```console
sh scripts/termux_hub.sh
```

Keep Termux open. Do not swipe it away.

## 2. Open Studio

On the phone, open `http://127.0.0.1:8099`, or `https://127.0.0.1:8099` when
the hub was started with `--https` or `OFFGRID_HUB_HTTPS=1`. From another
device on the same Wi-Fi, use the address and scheme from `--status`.

Read the key with `cat "$HOME/.offgrid/termux-hub/studio-key"`. Keep it private.
The hub uses plain HTTP by default on the local network; use trusted Wi-Fi and
do not forward the port from the router. With HTTPS, the browser shows a
certificate warning because the certificate is local and self-signed. Compare
the SHA-256 fingerprint printed by Studio and in **Hub → Security** with the
browser certificate details before you continue. Do not install or copy the
private key.

## 3. Restart the wall phone

```console
sh scripts/termux_wall.sh restart
```

If that script is missing, run `sh scripts/termux_hub.sh --stop` and then
`sh scripts/termux_hub.sh`. If the browser tab is closed, run
`sh scripts/termux_wall.sh open`.

### Update from a signed release

Keep the release ZIP, `offgrid-release.json` and `offgrid-release.json.sig` in
the same folder. Then run:

```console
sh scripts/termux_hub.sh --update /path/to/offgrid-portable.zip
```

The command checks the signature, file hashes and startup settings before it
stops the hub. It keeps the `.offgrid` state folder, the `models` folder, logs,
config and other top-level user files, then restarts the hub. If the new hub
does not answer its health check, the old app files and state are restored and
the old hub starts again. If the battery guard pauses the new hub, the update
is kept and the hub stays paused until the phone is safe.
Do not delete `.offgrid` or `models` to fix an update. Read the command output
if rollback cannot finish; it prints the backup folder to keep.

### Restore an encrypted backup

Use this on a new phone or after losing the state folder. Install the same
OffGrid version and copy the `.ogbackup` file to the phone. Then run:

```console
sh scripts/termux_hub.sh --restore ~/storage/downloads/offgrid-hub.ogbackup
```

The command asks for the backup passphrase (or reads
`OFFGRID_BACKUP_PASSWORD`), stops a running hub, checks the passphrase, file
hashes and every archive path, restores chats, settings, memory, peers, guides
and battery settings, then starts the hub again only if it was running before.
It uses `--replace` so an existing app folder can be updated and saves copies
of conflicting files in a timestamped folder. Without the hub wrapper, run
`python3 scripts/termux_backup.py restore FILE --root <ROOT> --state-dir
<STATE_DIR> --replace`. Never restore a backup from a source you do not trust.
Models are not in the backup; download them again if needed.

### Run the read-only self-test

Before guessing, collect a shareable report with no keys or tokens:

```console
python3 scripts/termux_selftest.py
python3 scripts/termux_selftest.py --json
```

It checks the key/state permissions, port, health, battery source and guard,
wake lock, notifications, boot hook, watchpet, model, peers and voice helper.
For HTTPS hubs it recognises the saved HTTPS mode automatically. Exit status 1
means a check failed; 0 allows warnings. Read the lines before sharing.

### If the battery guard paused the hub

This is normal, not a crash. `sh scripts/termux_hub.sh --status` shows the
battery state and a `last event: ...` line, and Termux posts an **OffGrid
paused** notification with the reason. Charge above the resume level or let the
phone cool, then start the hub again if Android stopped Termux during a long
pause. Do not disable the guard to hide a bad battery or a hot phone. The
watchdog does not alert or restart while the pause marker is present.

## 4. Sign out or revoke devices

To remove one lost tablet or laptop without signing out the other devices, open
**Hub → Devices** and choose **Revoke**, or run:

```console
sh scripts/termux_hub.sh --devices
sh scripts/termux_hub.sh --revoke <DEVICE_ID>
```

For a shared or lost owner key, sign out every device:

```console
sh scripts/termux_hub.sh --sign-out-all --yes
```

This stops the hub, removes every paired and owner session and writes a new
key. Start the hub again. Do not delete the key by hand. If the wall PIN is
forgotten, unlock the wall browser with the Studio access key in the lock
overlay and change or clear the PIN under **Hub → Wall lock**. A PIN lock does
not replace the Android lock screen.

## 5. Recover after a reboot or Wi-Fi loss

1. Keep Wi-Fi on. Android 10 and later cannot let a normal app turn it on.
2. Disable battery optimization for Termux. Check the Termux wake lock and the
   Termux:Boot hook.
3. Run `sh scripts/termux_hub.sh --status`.
4. Wait for `LAN ready: http://...`. Use the new address if it changed.
5. If the Studio tab closed, run `sh scripts/termux_wall.sh open`.

The hub starts before Wi-Fi. The LAN watcher reports the address when the
network returns.

## 6. Repair the model

```console
sh scripts/termux_setup.sh
python3 -m offgrid doctor
```

Follow the setup page if it opens. Keep the screen on while the model downloads.
Do not delete the `models` folder or the private state folder.

## 7. Read the hub log

```console
tail -n 100 "$HOME/.offgrid/termux-hub/studio-hub.log"
```

Look at the last lines first. The log shows hub starts, model starts, LAN
changes, battery pauses and restarts. Do not delete it.

## 8. Local voice and wall mode

Install the local voice helper and the small wake and reply speech models:

```console
sh scripts/termux_voice_setup.sh --install --wake-model --tts-model
```

`--tts-model` downloads the pinned Piper voice and lexicon and checks their
SHA-256. The hub starts the helper with Studio when `scripts/termux_voice.sh`
is present; use `OFFGRID_HUB_VOICE_AUTOSTART=0` to stop that. To manage it
yourself:

```console
sh scripts/termux_voice.sh --start
sh scripts/termux_voice.sh --status
sh scripts/termux_voice.sh --check-wake
sh scripts/termux_voice.sh --check-tts
sh scripts/termux_voice.sh --stop
```

In Studio's Voice panel, tap **Local wake** and say **“Hey OffGrid”**. When it
hears the phrase, it starts a local recording; speak your message and tap **Stop
and send**. **Local talk** records one message directly. Replies play from
local WAV audio when the reply voice is ready; otherwise Studio shows a note
and falls back to browser speech. The browser speech service remains the
fallback for **Start listening**, and the typed chat works without either.

For wall mode, open Studio and tap **Wall**, or run
`sh scripts/termux_wall.sh open`. Tap **Wall** again to leave fullscreen. The
screen wake lock is released when wall mode ends. On a wall phone, set a quick
PIN under **Hub → Wall lock** so a person who picks up the phone cannot read
chats or use controls. The overlay unlocks with the PIN or Studio access key,
and auto-lock follows the chosen idle time.

## What not to do

- Do not delete the `.offgrid` state folder or the `models` folder to "reset".
- Do not edit or replace `studio-key` by hand. Use `--sign-out-all`.
- Do not expose the hub through the router or run it as root.
- Do not share the Studio key, backup passphrase or a pairing code. A pairing
  code works once and expires; use **Hub → Devices** to revoke a lost device.
- Do not rely on wall lock as disk encryption; use the Android lock screen for
  physical security.
- Do not skip checking the HTTPS certificate fingerprint or restore a backup
  from a source you do not trust.
