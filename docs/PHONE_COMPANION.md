# Guided setup, phone companion, and app checklist

This round adds three connected pieces on the same local-first rules as the rest
of OffGrid: no account, no cloud service, no telemetry, and no silent installs.

1. A guided first-run wizard that pairs one sensor in plain words.
2. A phone companion page that opens on your main phone over local Wi-Fi by QR
   pairing.
3. An auto-install checklist for Meshtastic, MeshCore and ATAK in both the phone
   companion and the Android phone-hub setup page.

Automated tests use temporary folders and local loopback servers only. They do
not prove that a real phone, a real store install, a real Home Assistant server,
or real Meshtastic radios work. Use the manual checks at the end on real
hardware.

## 1. Guided first sensor setup

Open **Command Center → System & Model → Guided first sensor setup**.

- The first step explains what a sensor is in plain words. Extra detail stays
  behind **Show me more**, so the main text stays short.
- **I've got this** switches to quick steps for the rest of the wizard.
- **Skip ahead** jumps past an explanation step. It never skips a step that
  needs your answer.
- **Where is your sensor?** offers two paths:
  - **Home Assistant on my Wi-Fi**: enter the local address and a long-lived
    access token. Only read-only sensors, gauges and binary sensors are listed
    for the first sensor. The token is kept in memory only until the connection
    is saved; it is never written to the wizard state file.
  - **Try a sample sensor (no hardware needed)**: adds a simulator temperature
    sensor with a reading of 68.5 F. It needs no hardware and no network.
- **Add this sensor** writes one device to `.offgrid/devices.json` and leaves
  other devices and the policy unchanged.
- **Check the reading** reads the sensor once. A failed read stays on the verify
  step with a plain problem note; it is never shown as done.
- The wizard uses `.offgrid/guided-setup.json` for its own state and works
  without internet on the sample-sensor path.

## 2. Phone companion

Open **Command Center → Hub → Phone companion** and press **Show companion QR
code**. Show the code on the computer and scan it with your main phone camera.
Both devices must use the same local Wi-Fi or Ethernet network.

- The pairing code is single use, expires after about 10 minutes, and can be
  replaced by pressing the button again.
- `/phone/companion-pair/` and `/phone/api/companion-pair` are shown on the
  computer only (loopback clients). The phone claims the code at
  `/phone/pair/companion` and gets the normal `offgrid_phone` session cookie.
- The companion page lives at `/phone/companion/` and is also linked from the
  main phone page as **Companion**. It is your local phone command center.
- The PWA has its own manifest (`companion-manifest.webmanifest`) and is served
  by the same service worker cache (`offgrid-phone-v4`). After the first load it
  keeps the last screen in `localStorage` for offline viewing on the LAN. Actions
  wait until the phone can reach the hub again.
- Install it with the browser menu **Add to Home Screen** (or **Install app**
  where the browser allows it). A plain LAN HTTP page may only offer the home
  screen shortcut; the full install prompt needs HTTPS or localhost.

### What the companion does

- **House mode**: Home or Leaving. Changes are saved in
  `.offgrid/phone-companion.json`.
- **Alerts**: shows alerts stored on the hub, with **Mark seen**. A companion
  refresh turns each failed device reading into one unread warning alert
  (`source: home`, one per failed reading key). The page does not claim a cloud
  push service. Other local tools can add alerts through the companion API.
- **Panic button**: the companion page has a **Panic button** card with a big
  PANIC button (tap or press and hold for a long press), a cancel passphrase
  box, **I'm OK** (never cancels), **Run test**, a local spoken phrase box,
  **Who gets alerted**, false-alarm logging and recent panic audit entries.
  Panic actions use `POST /phone/api/companion` with the `panic_` prefix and
  the snapshot includes a `panic` block. Speech is recognized only on the
  device and no audio leaves it. OffGrid does not call 911 automatically and
  does not allow weaponized responses. See [docs/PANIC.md](PANIC.md).
- **House now**: local device readings from the hub, with failed readings shown
  as problems.
- **Nightly report**: built on the hub from local readings, unread alerts and
  the local field digest. The default schedule is 21:00 local time. **Make
  report now** builds one on demand. Nothing is sent to a cloud service.
- **Talk to the house**: a local text box for commands such as `status`,
  `leaving`, `home`, `nightly report`, or `turn off porch light`. Speech is not
  sent to a cloud service. Only safe light, fan and simple-switch controls that
  are read/write and non-dangerous are offered, and only when the home policy
  is `auto`. Read-only policy refuses with a plain message.
- **Meshtastic fallback**: off by default. To turn it on, the hub must already
  have a convoy with alerts sharing on:
  `offgrid convoy create "Camp Convoy"`, then
  `offgrid convoy share alerts on`. When it is on, unacknowledged warning and
  critical alerts are queued to the local Convoy radio bridge
  (`.offgrid/field/convoy-radio/radio.jsonl`) after a delay. Leaving mode is the
  local stand-in for off-LAN use: while the mode is Leaving and fallback is on,
  each companion refresh queues any old unacknowledged warning or critical alert
  once. In Home mode alerts are queued only when explicitly requested. This is a local
  queue through the existing Convoy transport. OffGrid does not confirm radio
  delivery and does not test real Meshtastic hardware. Convoy keys and channel
  names are never put in the companion snapshot.

The companion snapshot stays on the local gateway: it contains mode, alerts,
report text, readings, talk history, fallback readiness, panic status and the
app checklist.
It contains no Home Assistant token, no Studio access key and no convoy key.

## 3. Auto-install checklist

The same checklist appears in two places:

- **Personal-phone companion**: section **Phone apps to install** on
  `/phone/companion/`.
- **Phone-hub setup**: section **Install your mesh apps** on the setup page
  served by the phone hub. It is shown only on Android (Termux). State is
  separate for each surface in `.offgrid/companion-apps.json`. On Android the
  setup page stays open when OffGrid is ready, with the checklist and an
  **Open OffGrid** button, instead of redirecting at once.

### Apps and official links

| App | Android | iOS | Other devices |
| --- | --- | --- | --- |
| Meshtastic | Google Play `com.geeksville.mesh` | App Store | meshtastic.org |
| MeshCore | Google Play `com.liamcottle.meshcore.android` | App Store | Official MeshCore repository |
| ATAK (CivTAK) | Google Play `com.atakmap.app.civ` | Official TAK download page (Android-first app) | Official TAK download page |

Only HTTPS links on the official hosts (`play.google.com`, `apps.apple.com`,
`meshtastic.org`, `github.com` for the official MeshCore repository, and
`tak.gov`) are accepted by the server. Store links come from server JSON; the
companion page has no external address written into its own files.

### Rules the checklist follows

1. **No silent installs.** OffGrid never installs an app. Tapping an official
   store link opens the store page in a new tab and records only
   `Store opened - not verified yet`. You approve the install in the store.
2. **Verify it opens before done.** Press **Check that it opens**, then open the
   app on the phone. OffGrid must see the page lose visibility or be left (the
   phone left for the app; a tap that stays on the page does not count) **and**
   you must press **Yes, it opened**. Missing either one
   stays `Not verified yet`; a mismatched or expired check (10 minutes) is
   refused. Only then does the status become `Opens correctly`.
3. **First-open steps after verification.** These are recorded only after the
   open check passes:
   - **Meshtastic**: allow Bluetooth and Nearby devices; connect to the radio;
     Settings → LoRa → Region **United States (US)**; Modem preset **LongFast**.
   - **MeshCore**: allow Bluetooth; connect the companion radio; choose the
     preset your radio or local group uses (keep the app default when unsure).
   - **ATAK**: allow permissions; while online, download **offline map tiles for
     your home area**; add the **Meshtastic plugin** and confirm it loads. Menu
     labels vary by app version.
4. **Skip options.** You can skip the whole app (`Skipped`, never shown as
   installed) or skip the first-open steps after verification. You can try a
   skipped app again later.
5. **Honest offline deferral.** Store downloads need internet once. When the
   phone is offline, tapping the store link queues that app as
   `Needs internet once - queued`; nothing is opened and nothing is marked
   installed. You can also press **No internet now - queue it** (companion) or
   **Queue - no internet now** (phone hub) at any time to queue the link
   honestly. When internet is back, **Internet is back - clear queue** clears the
   offline queue and shows the store link again as `Not started`; it does not
   claim the store opened. Tap the store link to open it.

Plain safety notes are shown for each app (local radio rules, firmware and app
updates, and offline tile coverage).

## 4. Encrypted phone link (tunnel, relay, WAN policy)

The companion stays a normal app on your personal phone. OffGrid never locks
the screen, never kiosk-locked the phone and never takes over the display. Wall
or lock style actions (`kiosk`, `wall_lock`, `fullscreen`, `lock_screen`,
`pin_lock`) are refused by the local gateway with HTTP 403. The separate Studio
wall display mode is a different feature and is not used by the companion.

Open **Command Center → Hub → Phone companion → Secure remote link**. The
panel prepares a WireGuard-class encrypted tunnel and sealed alert relay for a
personal phone:

- **Relay endpoint**: public UDP `host:port` for the WireGuard relay. Private,
  loopback and `.local` relay endpoints are refused; tests may pass
  `allow_private` in code only.
- **Home LAN subnet**: one or more private home LAN subnets (default
  `192.168.1.0/24`). Public subnets, `0.0.0.0/0`, loopback, link-local and the
  tunnel subnet `10.77.0.0/24` are refused.
- **Alert relay URL**: optional HTTPS URL for the sealed packet relay. Plain
  HTTP is accepted only on loopback for tests.
- **Starlink WAN plan**: **Starlink Residential (unlimited)** is the WAN plan
  now; **Starlink Mini (metered)** is selectable for later.

**Set up secure tunnel** writes three WireGuard configs to
`.offgrid/companion-link/` (`hub.conf`, `relay.conf`, `phone.conf`) and keys to
`.offgrid/companion-link/keys.json`. Private keys never appear in snapshots.

- The hub config has no `ListenPort` and uses `PersistentKeepalive = 25`. The
  home hub dials out to the relay, so this is **Starlink CGNAT** safe,
  **outbound only** and needs **no port forwarding**.
- The phone config is split tunnel: `AllowedIPs = 10.77.0.0/24, <home LAN>`. It
  never routes `0.0.0.0/0` or `::/0`, so **local traffic never leaves the LAN**
  and ordinary phone traffic does not use the tunnel.
- The hub computer is the bridge into the home LAN (your own router is the LAN
  core): enable IP forwarding and NAT from `10.77.0.0/24` to the home LAN on
  the hub, or add a static route `10.77.0.0/24` via `10.77.0.2` on the router,
  and allow return traffic to `10.77.0.3`. OffGrid writes the configs and does
  not change router, firewall or NAT settings.
- The relay config has `ListenPort` and the hub and phone peers.
- **Show link QR code** makes a single-use `offgrid-link:` pairing code. The
  QR opens the already-paired Companion page with the code in its address; the
  phone generates its own X25519 key pair, sends the public key through
  `link_pair`, and both sides derive the same shared key (X25519, HKDF-SHA256,
  ChaCha20 with HMAC-SHA256). If the camera cannot scan the QR, copy the code
  into the Companion page and press **Pair this phone**. The hub keeps only key
  digests and sealed packets; the phone keeps its link keys in local storage on
  that phone.
- **Check relay inbox** on the Companion page pulls sealed envelopes from the
  HTTPS relay with the pull key, checks HMAC-SHA256, decrypts alerts, messages
  and report summaries on the phone, and acknowledges them so the relay drops
  them. Sealed video is never queued or pulled. The phone-side crypto is pure
  JS in `companion-link.js` and is checked against the Python vectors in
  `tests/companion_link_crypto.mjs`.
- Relay server: `python -m offgrid.companion_relay` binds loopback by default.
  Public relay use needs HTTPS. Push and pull use separate keys; the relay
  stores ciphertext only, with envelope, mailbox and expiry caps.

### Path policy

- Home Wi-Fi wins whenever it works. Local traffic never leaves the LAN, even
  when the WAN is up.
- A **WAN drop** while the phone is on home Wi-Fi keeps the companion on the
  local network.
- When the phone is away, sealed alerts go through the relay tunnel.
- When no path works, reconnect attempts back off 1, 2, 4, ... up to 60 seconds
  and reset when a path returns.

### Alert and WAN policy

- **Alerts are tiny sealed packets**: alert cap 768 bytes, message cap 512
  bytes, report summary cap 768 bytes and ack cap 192 bytes.
- **Video stays on demand** and is never queued or relayed.
- The **packet-size audit** (`GET /api/companion/link`) measures worst-case
  sealed packets, checks every relayed packet stays at or below 1024 bytes, and
  estimates about 20 alerts, 10 messages and 1 report summary per day.
- While mode is **Leaving**, unacknowledged warning and critical alerts queue
  for the encrypted phone link as well as any Meshtastic fallback. In Home mode
  they stay local.

### Honest limits

- OffGrid prepares WireGuard configs and keys and tracks the path the phone
  reports. It does not run WireGuard, does not install apps, does not host a
  relay and does not prove carrier, tunnel or radio behavior.
- Delivery is not confirmed: a push only means the relay accepted the sealed
  packet.
- The companion page still works on the home Wi-Fi without the tunnel. Away
  from home the page needs the tunnel or relay.
- Hub crypto and the relay are pure-Python local-first code, not a constant-time
  hardened library. Review them and use TLS on the relay before public use.

## Manual checks on real phones

1. **Stranger setup**: on a computer with no devices, open Command Center →
   System & Model. Follow the guided setup with **Skip ahead** and **Show me
   more**, pair the sample sensor, and confirm the reading step shows `68.5 F`.
   Then make a fresh run and press **I've got this**; confirm the steps are
   short.
2. **Home Assistant**: connect a local Home Assistant instance, confirm only
   read-only sensors are listed, pair one, and confirm the reading shows in the
   verify step. Confirm the token is not in
   `.offgrid/guided-setup.json`.
3. **QR pairing**: Command Center → Hub → **Show companion QR code**, scan with
   a phone camera on the same Wi-Fi, and confirm the Companion page opens with
   the **Paired** note. Confirm a second scan of the same code fails.
4. **Offline LAN**: load the Companion page once, install it to the home screen,
   turn off mobile data, and open it again on the home Wi-Fi. Confirm the last
   saved copy appears. Confirm an action waits or fails with a clear message
   when the hub is unreachable.
5. **Companion features**: set Leaving and Home, mark an alert seen, run **Make
   report now**, say `status` in Talk to the house, and turn on a safe light
   when the home policy is `auto`.
6. **Meshtastic fallback (optional)**: pair a real convoy and radio bridge,
   enable fallback, trigger a warning alert, and confirm the queue file receives
   it. Real radio delivery is not verified by OffGrid tests.
7. **App checklist, companion and hub**: on Android, open the checklist in the
   Companion page and again in the phone-hub setup page. Open an official store
   link, install an app yourself, return and press **Check that it opens**.
   Confirm it stays not verified if you do not leave the page or do not confirm.
   Complete the open check, then tick the first-open steps. Then turn off
   internet, tap another store link, and confirm it is queued and not installed.
8. **Skip and resume**: skip one app and confirm it never says installed. Skip
   first-open steps on a verified app and confirm that is shown honestly.
9. **Secure link setup**: in Command Center → Hub → Secure remote link, enter a
   public relay endpoint and your home LAN subnet, press **Set up secure
   tunnel**, and confirm the phone config QR code appears and the packet-size
   audit passes. Confirm a private relay endpoint or `0.0.0.0/0` is refused.
10. **Tunnel and pairing**: import the phone config in the WireGuard app, put
    the relay config on a reachable relay host, press **Show link QR code**,
    and pair the phone link. Confirm the hub config has no `ListenPort`. On the
    phone press **Check relay inbox** after a sealed alert was pushed and
    confirm it opens once and is acknowledged.
11. **Path fallback**: on home Wi-Fi confirm the path is Home Wi-Fi. Drop the
    WAN and confirm the path stays local. Switch to mobile data and confirm the
    path uses the relay, then confirm reconnect backoff when both paths fail.
12. **Personal phone stays yours**: open the Companion page and confirm it
    never locks the screen, never enters a kiosk mode and leaves the phone
    normal. Confirm a lock action is refused by the gateway.
13. **Browser smoke check (no phone needed)**: run
    `node scripts/companion_browser_check.mjs`. It starts a loopback hub and
    sealed relay, opens the Companion page at 390 px width with a phone user
    agent, pairs the link by QR URL and by pasted code, pushes an alert through
    Leaving mode, and opens and acknowledges it in the relay inbox. A real
    phone and a real relay host are still needed for the checks above.

## Automated tests

- `tests/test_guided_setup.py`: stranger simulation, adaptive depth controls,
  Home Assistant path with a fake local server object, token non-persistence,
  and fail-closed verification.
- `tests/test_companion_apps.py`: catalog links, checklist state verification,
  offline deferral and resume, skips, config steps and separate surfaces.
- `tests/test_phone_companion.py`: QR pairing, one-time codes, loopback-only
  pairing pages, companion API actions, PWA asset rules, talk-to-house, nightly
  report schedule, Meshtastic fallback queue, and no-secret snapshots.
- `tests/test_companion_link.py` and `tests/companion_link_crypto.mjs`: RFC
  7748 X25519 and RFC 8439 ChaCha20 vectors on both hub and phone JS, sealed
  packet tamper checks, phone-side pairing and relay CORS, WireGuard
  hub/relay/phone configs
  (outbound only, split tunnel, no `0.0.0.0/0`), tunnel input refusals,
  single-use pairing, encrypted relay round trip with ciphertext-only store,
  tunnel reconnect backoff, WAN-drop local fallback, packet-size audit,
  metered WAN policy and personal-phone no-kiosk guards.
- `tests/test_companion_integration.py`: Command Center routes and cards,
  real-gateway pairing route, `/api/companion/link` setup, pairing, probe and
  audit routes, Android phone-hub `/api/apps`, and setup page markers.
- `tests/test_companion_browser_check.py`: static markers and a fixture
  start/command check for the real-browser Companion check
  (`scripts/companion_browser_check.mjs` and `scripts/companion_browser_fixture.py`).
