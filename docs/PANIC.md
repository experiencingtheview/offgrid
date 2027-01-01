# Panic button, duress cancel, profiles and audit log

OffGrid panic works on the hub computer, the phone companion and a paired
Zigbee or BLE button. It stays on the local network, works without internet,
and uses the existing convoy mesh fallback for alerts when the bridge is ready.
It does not use a cloud account and does not send audio anywhere.

## Build order (from the spec)

1) response-profile engine + audit log + test mode (software only)
2) phone companion button + hub UI button
3) spoken phrase (offline phrase spotting)
4) physical Zigbee/BLE button pairing via guided setup
5) mesh alert relay with volunteer surfacing

All five steps are implemented. Step 5 relays alerts over the existing convoy
mesh bridge and surfaces opt-in neighbors from the local Neighbor Skill Map as
volunteers without alerting them automatically. Local volunteer surfacing also
works when the mesh bridge is not ready; `mesh_ready` reports relay readiness.

## Safety rules

- local-first, works grid/internet-down, mesh fallback;
- no weaponized response ever;
- no automatic-911 claim unless a verified phone path exists and the UI states exactly who gets alerted;
- phrase recognition on-device only, no audio leaves the hub;
- cancel requires the owner's cancel passphrase ('I'm OK' alone never cancels);
- the duress cancel passphrase appears to cancel but silently keeps the alert active and escalates;
- audit log of every trigger, response, and cancel.

## Triggers

Two trigger families are supported:

1. **Spoken phrases, local only.** The owner sets a spoken panic phrase and a
   quiet duress phrase. Speech is recognized on the hub or phone tier and only
   the text transcript is matched. `offgrid/panic.py` never imports a network
   library, never records audio, and never sends audio to a server, cloud
   service or AI model. The phone companion has a local phrase box for a
   transcript that stays on the phone.
   - The panic phrase starts the full response profile.
   - The quiet duress phrase starts a silent alert and skips the loud alarm and
     lights. The shared screen still sees a normal panic alert start.
   - Matching accepts the phrase inside a longer transcript and ignores case
     and punctuation. Non-matching text is not logged.

2. **Physical paths.**
   - **Hub UI button:** Studio Home (Panic button card) and Command Center Hub
     (Panic button card).
   - **Phone companion widget:** the PANIC button on the companion page. Tap
     once, or press and hold for 1.2 seconds for a long press.
   - **Zigbee or BLE button:** pair it through the guided setup wizard. The
     setup records the guided pairing steps and the gesture (press, long press
     only, or both). OffGrid does not claim radio hardware was tested or that
     a button joined a network.
   - **Long press option:** a long press overrides the anti-spam cooldown. A
     button set to long press only ignores a normal press.

## Response profiles

The owner builds response profiles from these safe actions only:

| Action | What happens |
| --- | --- |
| `silent_alert` | Critical alert on the phone companion page, queued to the sealed encrypted phone link when paired, and queued to the convoy mesh bridge when alerts sharing is ready. Every alert result also surfaces opt-in volunteers from the local Neighbor Skill Map without alerting them automatically, even when the mesh relay is not ready. Delivery over radio is not confirmed. |
| `alarm_lights` | Loud alarm state on the hub and companion; switches the configured light device through the device manager when the home policy allows it. No physical siren hardware is tested. |
| `camera_record` | Saves a local evidence record under `.offgrid/panic/evidence/`. No camera adapter is connected, so no video is recorded; the record states this honestly. |
| `lock_unlock` | Sends a lock or unlock value to the configured device and point through the device manager. Dangerous points and read-only policy are still refused. |
| `valve_power` | Sends a valve or power value to the configured device and point through the device manager. |
| `rover_drone_look` | Simulation only. Logs a go-look request. Existing FAA rules and human-confirmation gates in the drone center are unchanged and are not bypassed. |
| `call_text` | Queues a call and text prompt to the paired phone companion when a paired connection exists. The phone shows the prompt. OffGrid never dials or calls 911 automatically. |

Weaponized responses are refused. Profile names, descriptions, action kinds,
options and false-alarm reasons are checked, and weapon, gun, shoot, taser,
bomb, poison, attack, trap and similar words are rejected with
`No weaponized response is allowed.` The default profile contains silent
alert, loud alarm and lights, camera evidence and a companion call prompt.

## Cancel, duress cancel and I'm OK

- **Cancel requires the owner cancel passphrase.** Saying "I'm OK" alone
  never cancels. The cancel button sends the typed passphrase; the phrase
  "I'm OK" (and common variants) is refused and logged.
- **Duress cancel passphrase.** Entering the duress cancel passphrase returns
  the same answer as a real cancel (`Panic alert canceled.`) and the shared
  hub and phone screens switch to canceled. The alert stays active in the
  backend, increments its escalation level, and quietly runs silent alert and
  call/text prompt actions again to the trusted contacts. Hidden audit entries
  record the truth. Escalation skips the loud alarm.
- A second trigger while the alert is active is suppressed and logged. Only
  the owner cancel passphrase fully cancels a hidden duress-canceled alert.
- All four secrets (panic phrase, quiet duress phrase, cancel passphrase,
  duress cancel passphrase) are stored only as PBKDF2-HMAC-SHA256 salted
  hashes. They must be different where required, and "I'm OK" is refused as a
  cancel passphrase.

## False alarms, test mode and cooldown

- **False-alarm logging:** log a reason after canceling the active alert with
  the owner passphrase. An active alert cannot be marked as a false alarm
  until it is canceled (and a hidden duress-canceled alert stays blocked).
  False alarms are listed in the snapshot and in the audit log.
- **Test mode:** runs the chosen profile in dry-run. Actions show what would
  happen, but no alert is sent, no device is switched, no evidence file is
  written and no call or text is queued. Test entries are marked `test` in the
  audit log. Test mode cannot start while a real alert is active.
- **Cooldown and anti-spam:** after a real alert ends, another trigger is
  suppressed for the saved cooldown (default 30 seconds, range 5 to 3600). A
  long press overrides the cooldown. Active alerts reject duplicate triggers.
  Suppressed triggers are recorded in the audit log.

## Who gets alerted

`who_alerted` states exactly who is alerted and which channel is ready:

- the phone companion page on the home Wi-Fi (always ready locally);
- the encrypted phone link (ready only when paired);
- the convoy mesh alert bridge (ready only when a convoy is joined with alerts
  sharing on; delivery is not confirmed);
- each trusted contact with its channel: `companion`, `mesh`, or `call_text`.

The snapshot also has `volunteer_surfacing`: opt-in neighbors from the local
Neighbor Skill Map (`offgrid neighbor-skills`) who gave explicit consent, with
name, area, owner-entered grid label, skills and contact preference. `alerted`
is `false`, `mesh_ready` says whether the relay is ready, and `available` is
`false` when the map cannot be read, so an unreadable map never looks like an
empty one. `volunteer_lines` gives plain lines for Studio Home, Command Center,
the phone companion and the CLI. Surfacing works locally even when the mesh
relay is not ready. Revoked or unconsented neighbors never appear, and the
mesh alert text does not broadcast their details. No GPS or tracking is used,
and the map does not prove skills or a response. Add, review or revoke consent
with `offgrid neighbor-skills` (`neighbor-add`, `neighbor-list`,
`neighbor-revoke`). The panic card hint points to that command.

Every snapshot has `automatic_911: false` and a plain note that OffGrid does
not call 911 or any emergency service automatically. A call or text is only a
prompt on the paired phone companion when a connection exists.

## Audit log

- `.offgrid/panic/audit.jsonl` is append-only and private. Each line is a JSON
  entry with `at`, `event`, `source`, `incident_id`, `detail`, `test`,
  `hidden` and `meta`.
- Events include `trigger`, `trigger_suppressed`, `action`, `cancel`,
  `duress_cancel`, `escalation`, `cancel_failed`, `cancel_refused_im_ok`,
  `false_alarm`, `test_stopped`, `config_updated`, `button_paired`,
  `button_event` and `wizard_completed`.
- Each entry is also mirrored to the shared field action log
  (`.offgrid/field/actions.json`) for the daily digest.
- The shared hub and phone views hide `hidden` duress entries so a duress
  cancel looks canceled. The owner sees the full log with
  `offgrid panic audit` and with `snapshot(include_hidden=True)`.
- State lives in `.offgrid/panic/state.json`; evidence records live in
  `.offgrid/panic/evidence/`.

## Setup wizard and UI

The plain-language wizard has six steps: spoken phrases, cancel passphrases,
response profile, trusted contacts, optional Zigbee/BLE button, and a test run.
`finish setup` succeeds only after the five required steps are done. Studio
Home, Command Center Hub and the phone companion show the current status, who
gets alerted, cancel, I'm OK, test mode, false-alarm logging and recent audit
entries. Studio Home also has the profile builder, phrase setup, contacts,
button pairing steps and the wizard. Studio Home, Command Center Hub and the
phone companion show the opt-in volunteer list from the Neighbor Skill Map
next to who gets alerted, with a clear note that volunteers are not alerted
automatically.

## Routes and CLI

- Command Center: `GET /api/panic` returns the snapshot; `POST /api/panic`
  accepts `trigger`, `speech`, `cancel`, `im_ok`, `test`, `stop_test`,
  `false_alarm`, `save_phrases`, `save_profile`, `set_default_profile`,
  `save_contacts`, `set_cooldown`, `pair_button`, `button_event`,
  `wizard_step` and `complete_wizard`.
- Studio: `GET /v1/offgrid/panic` and `POST /v1/offgrid/panic` (session auth).
- Phone companion: `POST /phone/api/companion` with actions prefixed
  `panic_` (`panic_trigger`, `panic_speech`, `panic_cancel`, `panic_im_ok`,
  `panic_test`, `panic_stop_test`, `panic_false_alarm`, ...). The companion
  snapshot includes a `panic` block.
- CLI:

```
offgrid panic status [--internal] [--json]
offgrid panic setup --panic-phrase ... --duress-phrase ... --cancel-passphrase ... --duress-cancel-passphrase ...
offgrid panic trigger [--long-press] [--source cli]
offgrid panic speech "spoken words"
offgrid panic test | stop-test
offgrid panic cancel --passphrase ...
offgrid panic im-ok
offgrid panic false-alarm --reason ...
offgrid panic who-alerted
offgrid panic audit
offgrid panic pair-button --kind zigbee --label "Kitchen fob" --gesture both
offgrid panic button-event --id btn-... [--long-press]
offgrid panic profile --name "Night" --actions silent_alert,camera_record
offgrid panic contacts --contact "Mom=companion" --contact "Sam=mesh"
offgrid panic cooldown --seconds 30
offgrid panic complete-wizard
```

## Limits, honestly

- OffGrid does not call 911 or any emergency service automatically. It does
  not operate a phone modem or place calls by itself.
- No weaponized response exists or is accepted.
- Radio hardware (Zigbee, BLE, Meshtastic) and cameras are not tested by
  OffGrid; the guided setup saves steps and records states honestly.
- A loud alarm state is recorded and shown, but no physical siren hardware is
  tested.
- The sealed link and convoy bridge queue alerts; relay or radio delivery is
  not confirmed.
- Rover and drone go-look is a simulation. Existing FAA and human-confirmation
  gates are unchanged.
- Volunteer surfacing is a local list of opt-in neighbors. OffGrid does not
  alert them automatically, does not verify their skills and does not promise
  that they will respond.
- Speech recognition uses a transcript produced on the device. OffGrid does
  not ship a speech recognizer and never sends audio off the device. Audio
  capture hardware is not tested.
- Phone panic actions need the phone to reach the hub on the local network or
  through the sealed link. The local companion page allows the attempt without
  internet and reports if the hub did not answer.

## Tests

`tests/test_panic.py` covers triggers (hub button, phone widget action,
button events and pairing, local speech phrases and quiet duress), profile
execution for every action, weapon refusal, cancel and "I'm OK", duress
cancel hiding and escalation, false alarms, test mode, cooldown and long
press, mesh relay volunteer surfacing (consent only, revoked hidden, no
automatic alert), audit and field log entries, wizard and snapshots, phone and
Command Center routes, CLI output, and static UI markers.
