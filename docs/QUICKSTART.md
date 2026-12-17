# OffGrid Quickstart

**A free, local helper that works offline.**

OffGrid is free and open source. It starts small on one computer and can grow
with you: one room, a home, farm, business, motorhome, village or convoy. It
needs no account, no API key and no cloud service. A feature is marked
**planned** until it has code, tests, limits and instructions.

Print this page and keep it near the computer.

## Start in seven steps

1. **Open OffGrid.**
   - macOS: double-click `OffGrid.command`.
   - Windows: double-click `OffGrid.bat`.
   - Linux: open a terminal in the folder and run `./OffGrid.sh`.
   - Or double-click the OffGrid shortcut on your desktop.
   - A terminal window may open. Keep it open while you use OffGrid.

2. **Talk to it or use the menu.**
   - Type a question or task. Example: `Help me plan a small garden.`
   - In a terminal, run `offgrid chat`. For a one-time job, run `offgrid run "task"`.
   - Prefer numbers? Run `offgrid home menu` and type a number. Type `0` to close.
   - New here? Run `offgrid home welcome` for a short guided tour. It asks
     your place and name. Type `0` to stop at any time.

3. **Choose your place.**
   - Run `offgrid home setup --profile room`. Other profiles: `motorhome`,
     `property`, `business`, `farm`, `village`, `convoy`. Add
     `--name "My place"` if you like.
   - Setup only saves a local plan. It does **not** turn on a camera, drone,
     microphone or controller. In the menu, choose `3`.

4. **Add offline knowledge.**
   - With internet, run `python3 scripts/fetch_library.py --get survival coding`
     to download open reference collections. This is a manual step.
   - Add the built-in starter guides offline: `offgrid library guides --install`.
   - In the menu, choose `2` to search the library.

5. **Check your local helper.**
   - `offgrid doctor` checks the model and setup.
   - `offgrid security review` checks local security.
   - If a key may have leaked, run `offgrid security rotate`. It replaces local
     keys, clears peer links and paired devices, and arms decoy keys. Friends
     must re-link; running servers load new keys without a restart.
   - `offgrid home` shows the plain home screen.

6. **Record an incident or clip when you need to.**
   - Run `offgrid home record camera motion "What happened" --clip clip.mp4`.
   - Run `offgrid home camera check` to test for ffmpeg, then
     `offgrid home camera watch` to save local frame-change motion as
     incidents. It does not recognize people, animals or threats.
   - Read them with `offgrid home incidents`. Keep clips with
     `offgrid home pin ID`. Unpinned clips cycle under the stored size and age
     limits.
   - Sharing is off by default. It needs system opt-in and an explicit request
     for each incident.

7. **Get help.**
   - Run `offgrid home welcome` again for the guided first-run tour.
   - Run `offgrid home guide` to show this guide again.
   - Print it from a terminal: `offgrid home guide --html > offgrid-quickstart.html`
     then open the file in a browser and print.
   - Run `offgrid demo --no-color` to check the install without a model.
   - Add `--no-color` to any command, or set `NO_COLOR=1`, to turn off colour.
     Pipes already have no colour.
   - See `docs/TROUBLESHOOTING.md` for common fixes. If a message is unclear,
     ask OffGrid to explain it simply.

## Ready now in this build

- Code and chat: multi-agent runs, chat, tests and honest reports.
- Offline library and memory: source citations; new lessons wait for review;
  flagged lessons go to quarantine.
- Place plan, plain home screen and numbered menu for a room through a convoy.
- Local security: file review, connection-change watch, file/folder
  encryption, one-action key rotation (clears peer links and paired devices),
  decoy keys, and lockdown when a decoy is used. Running hub, sync, fleet and
  pairing servers load new keys without a restart.
- Local evidence ledger: incidents, clips, pinning, cycling, and explicit
  export to a local folder.
- Local camera motion capture: `offgrid home camera check` and `watch` use
  ffmpeg and a local camera to spot frame changes and save incidents in the
  local ledger. It does not recognize people, animals or threats.
- Phone or laptop pairing on your local network: one-time codes, a phone
  browser page, alerts, a local dictation inbox and opt-in clip downloads.
  It uses unencrypted local HTTP, so use only a network you trust.
- Guided first-run tour with `offgrid home welcome`.
- Opt-in local wake-word voice call: `offgrid voice call --enable-voice` uses a
  configurable wake word (default `hey offgrid`) and a deterministic simulated
  audio backend that needs no microphone, then records exchanges in a private
  local log. Real microphone capture needs hardware validation.
- Idle-gated maintenance: `offgrid maintain --improve --idle-only` skips
  improvement work while you are active.
- Read replies aloud with a voice on your machine (`--speak`). No cloud voice.
- Sync and hub mesh with friends: explicit opt-in, scanned incoming lessons,
  signed and sealed messages.
- Starter guides: repair habits, mechanical and electrical safety, agriculture,
  building, landscaping, sciences and comfort.

## Planned, not active yet

- Cameras with smart recognition and automatic capture. Frame-change motion
  capture is ready, but no recognition is built.
- Local drones with lights, tracking, wildlife deterrence and road survey
  hardware.
- Automatic greenhouse and equipment control.
- Real microphone capture and hardware validation for wake-word voice calls.
  The opt-in software flow with a simulated backend is ready; real microphone
  audio is not tested in this build.
- A native phone or laptop app, push notifications and encrypted pairing links.
  The pairing page runs in a phone browser over local HTTP.
- A guided desktop first-run wizard and local voice guidance.

## Local and private rules

- No telemetry, no account, no hidden upload.
- Network tools, sync, hub, online research and downloads run only when you
  start or schedule them.
- Local state lives in the private `.offgrid` folder. On Linux and macOS,
  OffGrid sets owner-only permissions.
- A remote friend or hub cannot control your shell, camera, drone, greenhouse
  or agent.
- Footage cycles locally. Saving clips, pinning incidents and sharing are
  explicit choices.
- Camera motion capture stays local and does not recognize people, animals or
  threats. It does not control a camera, light or drone.
- Phone pairing uses token-protected access on your local network with no
  remote shell or control. Use it only on a network you trust.
- Voice mode is opt-in and local only: no cloud audio. The simulated backend
  needs no microphone; real microphone capture needs hardware validation and
  its transcript log stays private.
- Physical tools are not weapons. Follow local law, show why an alert fired,
  and never treat recognition as proof of a threat.
- On a vehicle, the driver makes the final call. A clearance estimate is
  advice, not a guarantee.
- Key rotation replaces local keys, clears trusted links and paired devices,
  and cannot erase copies already taken or change a friend's device.

## The honesty promise

- Do the task you ask for, then give the honest take.
- Bad news comes first and plainly. A joke or comfort line never hides a fact
  or invents good news.
- When OffGrid does not know, it should say so.
- Planned features stay marked planned until they are built and tested.

## Where to get help

- `offgrid home welcome`
- `offgrid home guide`
- `offgrid home guide --html > offgrid-quickstart.html`
- `offgrid home menu`
- `offgrid home pair status` and `offgrid home camera check`
- `offgrid voice status` and `offgrid voice log`
- `offgrid doctor`
- `offgrid demo --no-color`
- `docs/TROUBLESHOOTING.md`, `docs/MISSION.md`, `docs/ACCESSIBILITY.md`
