# Round three follow-up tools

These tools keep OffGrid free, local-first, and offline-capable. None of them
needs an account, an API key, or a cloud service. Every command accepts
`--workspace DIR` after its own flags.

## 4. Low-bandwidth update manager

```console
offgrid update check --source UPDATE_SOURCE
offgrid update check --offline
offgrid update download --source UPDATE_SOURCE
offgrid update apply --install-dir APP_FOLDER
offgrid update rollback --install-dir APP_FOLDER
```

- `check` reports `current`, `update available`, `offline`, or `error`.
- `check` shows the size before download. `download` is the explicit consent step; running that command starts the download.
- Releases are verified with the existing Ed25519 signature check before
  anything is staged. A change without a trusted signature is refused.
- `apply` uses the existing install transaction, health-checks the new copy,
  and restores the previous version automatically if the check fails.
- `rollback` restores the previous version from the recovery archive.
- Nothing updates automatically. Offline use is never blocked by a failed
  check.
- State lives locally in `.offgrid/update-manager/state.json`; pending files
  stay in `.offgrid/update-manager/pending/`.
- This release manager runs when no pack path is given: `check` and `download`,
  or `apply` and `rollback` with a release flag such as `--install-dir`. A pack
  path (`offgrid update check PACK`) uses the field update command to check,
  verify, apply, or roll back a signed update pack.

## 7. Health check dashboard

```console
offgrid health --auto-hub
offgrid health --hub-url http://127.0.0.1:8787
```

Pass `--auto-hub`, `--hub-url`, `--gateway`, or `--hub-token-env` to run this
one-screen dashboard. Plain `offgrid health` and `offgrid health check` run the
newer 0-100 field health score; `offgrid health record-tests` saves a test run
for that score.

One screen answers "is everything OK?" for the hub, sensors,
battery/solar, mesh link, storage, last backup, and last update. Each row is
GREEN, YELLOW, or RED and carries a plain next step when it is not green.
Technical terms are defined in the output.

## 10. "Why did it do that?" explainer

```console
offgrid explain --hub-url http://127.0.0.1:8787
offgrid explain --hub-url http://127.0.0.1:8787 --record
offgrid explain --records 10
```

Each alert and autonomous action gets a plain-language record with the
trigger, the data used, the rule that fired, and how to change that rule.
`--record` appends to a local, reviewable JSONL file. In the RV Hub, every
alert includes a **Why did it do that?** expandable row. Unknown alert keys
say no specific rule is documented instead of inventing one. Safety alerts
tell the user to follow the safety line and get help.

## 1. Guided sensor wiring

```console
offgrid sensor-wiring guide temperature
offgrid sensor-wiring check battery_solar --hub-url http://127.0.0.1:8787
```

Supported sensors: `temperature`, `water_level`, `battery_solar`, `motion`,
and `tank`. Each guide has plain steps, an ASCII wiring diagram, parts, and
safety warnings. Anything involving mains power or battery terminals says
**STOP AND GET HELP** and asks a qualified person to do that part.

`check` reads that sensor's current value from the RV Hub and compares it
with a named scenario from the batch-one simulator. The simulator value is
labelled fake; a real reading does not need to match it exactly. A simulated
hub state is reported as `not_real`, never as a working real sensor.

## 2. Offline map pack manager

```console
offgrid map-pack list
offgrid map-pack fetch https://LOCAL_OR_TRUSTED_SOURCE/region.ogmap --require-signature --trust-key KEY_ID=PUBLIC_HEX
offgrid map-pack verify ~/maps/region.ogmap --require-signature --trust-key KEY_ID=PUBLIC_HEX
```

A map pack is a zip file ending in `.ogmap` with a `map-manifest.json`
(region name, bounds, zoom range, file sizes and SHA-256 hashes) and map
files. An optional Ed25519 signature (`map-manifest.json.sig`) can be checked
against keys you trust.

- `fetch` accepts a local file or an `https://` URL, verifies integrity
  before keeping the pack, shows coverage and storage use, and stores it under
  `offgrid-maps/` in the workspace.
- A pack for a region you already saved is reused only when the bytes match;
  a different pack for the same region is refused instead of overwriting it.
- `list` works offline and shows coverage, file sizes, and verification state.
- OffGrid keeps no download history and no tracking of which areas you fetch.
- Plan limits: this tool manages and verifies pack files. OffGrid does not
  ship a map tile viewer, so showing the tiles on a map screen depends on a
  separate map viewer that reads the stored files.

## 3. Household alert routing

```console
offgrid alerts summary
offgrid alerts add-recipient Alex --channels in_app,meshtastic --min-severity warning
offgrid alerts quiet-hours --start 22:00 --end 07:00
offgrid alerts route --alert-key smoke-alarm --severity critical
offgrid alerts record --alert-key fresh-low --severity warning
offgrid alerts escalations
offgrid alerts ack ALERT_ID --member Alex
```

- Channels are `in_app`, `meshtastic`, and `local_network`.
- The default is one local recipient on the in-app screen only.
- Quiet hours hold back non-critical Meshtastic and local-network plan items,
  but every alert still stays in the in-app record.
- Critical and safety alerts are never suppressed by quiet hours. They stay in
  the plan for every configured channel whose minimum severity allows it.
  Safety keys include smoke, carbon monoxide, propane, water leak, load shed,
  river flood, dust storm, and elder fall.
- Unacknowledged alerts appear in `escalations` with the elapsed time and
  next step. Critical alerts escalate after 5 minutes in the plan.
- `summary` prints who gets which alert in plain language. Config and state
  stay in `.offgrid/alerts/`.
- **Plan only:** OffGrid builds and records the local delivery plan. It does
  not send radio or network messages by itself; a hub or bridge can act on it.
- OffGrid does not call emergency services. For a real emergency, call your
  local emergency number.

## 5. One-click data export

```console
offgrid export
offgrid export ~/Desktop/offgrid-data
offgrid export --verify ~/Desktop/offgrid-data
```

`export` writes a new folder with:

- `sensor-history.csv` and `sensor-history.json` (RV Hub history samples)
- `sensor-state.json` (latest saved RV Hub state, if present)
- `notes/` (your notes files)
- `progress/` (learning progress, teach class records, and explainer records)
- `settings/settings.json` and `settings/settings.md` (non-secret settings)
- `README.md` (plain explanation of what is included and left out)
- `manifest.json` (file sizes and SHA-256 hashes)

All formats are open: CSV, JSON, and Markdown. `api_key` and other secrets
are excluded, and the command never overwrites an existing export folder or
deletes your data. `--verify` checks a folder against its manifest.

## 6. Accessibility pass

```console
offgrid accessibility
```

The RV Hub header has **Large text** and **High contrast** buttons. Both save
the choice in that browser only, expose `aria-pressed`, and keep a visible
keyboard focus outline. A plain-language status line on every screen
summarizes battery, fresh water, alert count, and whether data is simulated.

`offgrid accessibility` audits the shipped UI files for a skip link, live
regions, accessible names on icon buttons, large text, high contrast, focus
styles, alert explainer keys, and the plain summary. It also prints a manual
keyboard-only checklist.

**What is verified here:** the static audit and the Node tests for preference
handling and page markers pass. **What is not verified here:** this
environment has no supported browser, so keyboard-only navigation and
screen-reader announcements were not run. The command reports those steps as
NOT verified rather than claiming they pass.

## 8. Multi-hub household sync

```console
# On hub A (the hub showing the pairing code):
offgrid hub-sync serve --bind 0.0.0.0 --address 192.168.1.50
offgrid hub-sync info --address 192.168.1.50

# On hub B (same local network):
offgrid hub-sync join https://192.168.1.50:8792 ABCD-EF12
offgrid hub-sync peers
offgrid hub-sync status
```

- Hub A prints a random short pairing code stored locally. The code is not
  derived from the TLS certificate; rotate it with `hub-sync rotate-code`.
- Hub B types that code. After a valid code, the request waits as pending.
  A local person on Hub A must approve it with `hub-sync requests` and
  `hub-sync approve REQUEST_ID` (or deny it). Only then does Hub A issue a
  token. Hub B pins the certificate fingerprint and saves the token.
- Pairing attempts are rate-limited and pending requests expire after 10
  minutes. Remove a paired hub with `hub-sync unpair PEER_ID`; revoke a peer's
  token on the serving hub with `hub-sync revoke PEER_ID`.
- Traffic uses TLS and is accepted only on loopback or private local-network
  addresses. A plain `http://` URL or a public domain name is refused.
- Shared: alerts (title, severity, detail, key, simulated flag), battery
  percent, solar watts, tank percentages, hub name/id, and snapshot time. The
  snapshot has no local file path or workspace path.
- Not shared: notes, chats, guides, learning progress, settings, secrets,
  camera images, files, backups, location, and map packs.
- `status` combines local and paired hub alerts and prints both shared and
  not-shared lists. It works on the local network when the internet is down.
- Pairing tokens and peers stay in `.offgrid/hub-sync/peers.json` with
  private permissions. The certificate is local and self-signed; the random
  code, local approval, and pinned certificate confirm the pairing.
- Plan limit: this is a command-line sync endpoint. The RV Hub web screen does
  not yet show the pairing code or the combined list; use the commands above.

## 9. Seasonal maintenance reminders

```console
offgrid maintenance status
offgrid maintenance done battery-check --note "water and terminals checked"
offgrid maintenance snooze map-pack-refresh --days 14
offgrid maintenance history
```

Locally stored tasks: battery check, sensor calibration, backup drill, and
map pack refresh. `status` says what is due, soon, snoozed, or OK and gives a
gentle reminder without nagging. `done` records the completion date and next
due date; `snooze` hides the reminder for 1 to 90 days. History is kept in
`.offgrid/maintenance/state.json`. No telemetry and no account.

## Safety limits

- Wiring guides stop at the point of mains power or battery terminals and tell
  the user to get a qualified person.
- Alerts, explains, and reminders never replace emergency services.
- No tool in this round adds prices, checkout, publishing, or deletion of
  user files or chats.
- Updates, downloads, and pairing never run without an explicit command from
  the user.
