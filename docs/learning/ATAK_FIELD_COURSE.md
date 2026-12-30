# ATAK field course: install, offline maps, markers, geofences, Meshtastic plugin and drone video

Status box for this guide (30 December 2026):

- **Shipped in OffGrid:** nothing in this guide is an OffGrid app feature. The
  only related shipped pieces are the local field tools: a text grid with
  markers in `offgrid swarm`, a drone plan geofence in the Command
  Center Drones view, a Meshtastic-ready transport interface in
  `offgrid convoy` with a local test transport, and a read-only drone
  telemetry JSON snapshot.
- **Partial:** the swarm markers are a local grid, not a geographic map. The
  convoy transport has no tested real Meshtastic radio bridge.
- **Roadmap - not shipped:** an OffGrid ATAK integration, ATAK plugin, offline
  map downloader, ATAK export, ATAK geofence sync, ATAK Meshtastic bridge and
  ATAK drone video feed. None exists in OffGrid. Do not look for an OffGrid
  ATAK menu or download.

ATAK (Android Team Awareness Kit) is a separate situational awareness app for
Android, distributed by the TAK Product Center at tak.gov. This guide teaches
that app and its companion pieces, and states plainly what OffGrid does not do.

## Who this is for and what you can do after

For a person who wants a map, markers and radio messages on one phone or
tablet in the field, including when cell service is gone. After this guide you
can:

- Install ATAK-CIV from the official source and do a safe first run.
- Prepare and load offline map data before you lose signal.
- Place markers and draw a geofence, and explain what each is for.
- Pair Meshtastic radios through the Meshtastic ATAK plugin (if your radio and
  version support it).
- Decide what to do about drone video without inventing a feed that is not
  there.
- Keep the same information in OffGrid's local tools while knowing their
  limits.

## Key terms in plain words

- **ATAK-CIV**: the civilian build of ATAK. Download it only from tak.gov.
- **Offline map**: map tiles or imagery stored on the phone before the trip.
- **Marker**: a point on the map with text, time and sender, such as "water
  point" or "downed wire".
- **Geofence**: a drawn area or circle that can trigger an alert when a team
  member or track crosses it. It is a planning and awareness tool, not a legal
  airspace clearance.
- **Meshtastic**: an open-source LoRa radio mesh system. Phones and radios
  talk over Bluetooth; radios relay text and positions between nodes.
- **ATAK plugin**: an add-on loaded inside ATAK. The Meshtastic Android app
  installs a companion ATAK plugin that passes message and position data
  between Meshtastic and ATAK.
- **Drone video feed**: a live or recorded camera stream shown inside ATAK. It
  needs a video source, a stream and the correct ATAK video settings or
  plugin. OffGrid provides none of these.

## Beginner path (Level 0 and Level 1)

### Level 0: safe first install

1. Use an Android phone or tablet you own and can lock. Check that it is on a
   supported Android version from the tak.gov download page.
2. Go to **https://tak.gov/** in a browser and find the ATAK-CIV download and
   user guide. tak.gov may ask for a free account or approval. Follow the
   current official page; do not use third-party APK mirrors.
3. Allow install from the browser or file manager only for as long as you need
   it, install the package, then turn that permission off again.
4. Open ATAK. During first run, read the device and network prompts. Grant
   location permission only if you want own-position display. Do not enable
   auto-connect to strangers' servers.
5. Stay in offline mode for the first session: skip server or account setup
   you do not understand, open the map, and confirm the map draws.
6. Test the device offline: turn on airplane mode, reopen ATAK, and check that
   the app still opens and the map still loads. If the map is blank, go to the
   offline map steps below.
7. Learn where the emergency/clear button is and how to close the app. Practice
   the steps in daylight, in a known place, with a charged battery and a backup
   battery.

### Level 1: offline maps, markers and a first geofence

1. **Prepare the map at home.** While you still have Wi-Fi, choose the area
   you will need: the camp, the route, the water points and the edge of the
   search area. Add a margin around it so the edge is not blank.
2. **Load offline map data in ATAK.** Open the map tools and import the
   offline map source or map package you prepared. Menu names and supported
   package types change between ATAK versions and plugins, so check the ATAK
   user guide from tak.gov for your version. Start with one small area and
   confirm it draws in airplane mode before you trust a big pack.
3. **Check scale and date.** Pan and zoom to the real place while offline.
   Confirm the imagery is the area you expect and is recent enough for your
   task. Old imagery can miss new fences, roads and water tanks.
4. **Set a marker.** Long-press or tap the map at the point, name it, add one
   short note and save. Use a clear naming habit: `WATER-1`, `HAZ-WIRE-2`,
   `MEET-3`. Add markers for hazards, water, meet points and your vehicle.
5. **Share only on purpose.** A marker can be sent to a team over a connected
   network or radio. Confirm the recipient and the send button before you
   send. Do not broadcast a home or camp location to an open channel.
6. **Draw a geofence.** Draw a circle or polygon around the safe area, give it
   a name, and set a simple rule such as "alert if a tracked team member
   leaves". Keep it small and clear. A geofence works only for devices that
   are sharing position and only after you test it.
7. **Test the geofence.** Have a consenting helper carry a paired device out
   and back while you watch. If no alert appears, do not assume it is working
   in the field. Note that OffGrid has no geofence sync: this is ATAK's own
   geofence, separate from the OffGrid drone planner geofence.

## Meshtastic plugin for ATAK (Level 1 to Level 2)

1. Get compatible Meshtastic radios and a phone that can run the Meshtastic
   Android app. Check https://www.meshtastic.org/docs/ for current supported
   hardware and app install steps.
2. Install the Meshtastic Android app. Pair one radio over Bluetooth using the
   app's current steps. Set the region that matches your actual location (the
   radio must follow local radio rules) and the shared channel for your team.
   Keep the channel key private.
3. In the Meshtastic app settings, open the ATAK plugin option described in
   the current Meshtastic docs and install/load the companion ATAK plugin as
   instructed.
4. In ATAK, enable the Meshtastic plugin from the ATAK plugin manager, then
   open the Meshtastic plugin settings and start the connection. The
   Meshtastic app must stay running so it can relay between the radio and
   ATAK.
5. Test plain text first between two radios in the same room. Then test a
   marker or position report. Keep the test small and confirm messages arrive
   in both directions.
6. Remember coverage: LoRa is low power and low bandwidth. Hills, buildings
   and distance block it. Messages can be delayed. Do not use it for
   emergency dispatch or for real-time control of a drone.
7. OffGrid's own convoy and telepathy tools share a similar idea, but they are
   separate. They use a local file transport for tests and a transport
   interface meant for a future radio bridge. No real Meshtastic radio has
   been tested with OffGrid, and OffGrid has no ATAK plugin.

## Drone video visual in ATAK (Level 2)

1. Understand the chain: a camera on a drone sends video to a receiver or
   computer; a stream reaches the phone or tablet; ATAK shows the stream in a
   video window. Each link must exist and be tested. A saved camera URL in
   OffGrid is not a video link and OffGrid does not open, relay or draw it.
2. If you have a legal, tested video source, enter its stream address in
   ATAK's video settings or the plugin your operator uses, following the ATAK
   user guide from tak.gov. Do not guess stream formats; confirm the format
   the ATAK version supports.
3. Check that the video window shows the right camera and that time delay is
   small enough for your use. A delay of several seconds is normal on mesh
   links and makes manual flying by video unsafe.
4. Keep flying by hand under the FAA rules in
   [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md). A video window does not replace
   visual line of sight or legal airspace checks.
5. **OffGrid status:** no drone video pipeline exists. The OffGrid drone plan
   screen does not stream to ATAK. Treat "ATAK drone visual" as a future plan
   only.

## Experienced skip-ahead (Level 2 and Level 3)

- **Map packaging workflow.** Build one offline pack per mission area with a
  margin, record its map source and date in a text note, and keep the pack on
  a known folder on the phone. Test every new pack in airplane mode before
  going out.
- **Marker discipline.** Use a short structured name, a time stamp in the note
  and a sender name. Delete stale markers or keep a separate drill layer. On
  shared networks, assume everything you send can be read by the team and
  possibly beyond it; use a private channel and check recipients.
- **Geofence design.** Keep a guard band between the geofence edge and the
  real hazard. Test with a tracked helper. Do not geofence a hazard you have
  not marked accurately on the map. Never rely on an alert to stop a person
  from stepping off a cliff or into traffic.
- **Mesh planning.** Place one radio at a high point as a relay if you have a
  consenting helper, keep hop counts small for private traffic, use unique
  channel keys, and keep radios out of direct sun and off hot surfaces. Battery
  and antenna quality decide coverage more than settings do.
- **OffGrid cross-checks.** Use `offgrid swarm` for a local grid map with
  cell states and marker kinds (`note`, `need`, `hazard`, `found`, `unit`).
  Use the Command Center Drones view for a planned drone geofence and
  preflight. Use `offgrid overwatch drone-note` for the offline FAA note.
  None of these talks to ATAK; they are separate local notebooks.
- **Level 3 drill.** Run a 30-minute two-person radio drill: offline map,
  three markers, one geofence, one text both ways, and a drone video check on
  a simulator or test stream. Then debrief what failed.

## Recall check (answers below)

1. Where do you get ATAK-CIV?
2. Why must you test an offline map in airplane mode?
3. What does a geofence alert depend on to work?
4. Does OffGrid have an ATAK plugin or ATAK export today?
5. What is the video chain for drone video in ATAK, and which part does OffGrid
   provide?

**Answers**

1. Only from the official TAK Product Center at tak.gov, following its
   download steps.
2. To prove the tiles are actually stored on the phone before you have no
   signal.
3. A tracked device that is sharing position, a tested rule, and a working
   connection. A geofence is not a physical barrier.
4. No. Both are roadmap items only.
5. Camera to receiver or computer, a stream to the device, and ATAK video
   settings or a plugin to show it. OffGrid provides none of these links.

## Field task

1. Build one small offline map pack for your home area and test it in airplane
   mode in ATAK.
2. Add three markers: water, hazard and meet point.
3. Draw a geofence around a safe test area and test it with a consenting
   helper.
4. If you have two Meshtastic radios, send one text and one marker both ways
   in a room.
5. Write a one-page note of ATAK version, map source and date, radio models,
   channel name (never the key) and test results. Keep the key off the page.

## Teach-back

Explain in one minute: what ATAK is, what it is not, how an offline map gets
onto the phone, what a geofence does, how Meshtastic moves a text to ATAK, and
what OffGrid does not do for ATAK.

## Spaced-review prompts

1. In two days: list the four steps to load and verify an offline map.
2. In seven days: explain the difference between an ATAK geofence and a legal
   airspace authorization.

## Common mistakes

- Downloading ATAK from an unofficial APK site.
- Going out with a map that was never tested in airplane mode.
- Expecting OffGrid to export to ATAK or to offer an ATAK plugin. It does not.
- Sharing markers or a home point on an open channel.
- Using Meshtastic for urgent medical or emergency dispatch. Use local
  emergency services.
- Treating a geofence alert as a physical safety stop.
- Flying by a delayed video feed.

## Safety block

- **Hazard.** A blank map or dead radio can leave a team without direction.
  Lithium batteries and radios can overheat in a hot vehicle. Shared markers
  can expose a camp or a person to strangers. Distraction from a screen near
  traffic, water or heights can hurt someone.
- **Recognize.** No map tiles in airplane mode; radio not paired or battery
  low; messages not arriving; a missing position icon; a device that is hot or
  swelling; a stranger requesting your location; a plan that depends on an
  alert you have not tested.
- **Procedure.** Build maps early, test offline, carry a paper backup with the
  route and hazards, keep batteries cool and charged, use a private channel
  and consent for location sharing, and stop moving before you read or tap the
  screen.
- **Stop line.** Stop the drill or outing at once if the map is blank, a
  device is hot or swelling, a battery is damaged, or someone is missing or
  hurt. Do not enter water, downed lines, smoke, gas or unsafe structures to
  test a feature. Call local emergency services for real danger. Never touch a
  swollen or burning battery; move away and call for help.

## Privacy line

Map pins, tracks and position sharing can reveal homes, camps, routes and
people. Get consent before sharing anyone's location, use a private channel
and unique radio keys, send markers only to the intended team, and keep
drill data out of public posts. OffGrid's own local markers and convoy keys
stay in `.offgrid/field/` on your machine with owner-only permissions.

## Not built yet: roadmap notes

All of the following are plans only. None exists in OffGrid today.

- **ATAK export bridge.** Export a local OffGrid marker or swarm grid point to
  an ATAK-compatible file that the owner imports by hand. No plugin, no
  background sync, no automatic send. Gate: plain text disclaimer that ATAK is
  a separate app, no network calls.
- **Offline map checklist.** A local note that records which ATAK map pack was
  loaded, its source, date and offline test result. No map downloader.
- **Meshtastic bridge.** A real transport for convoy/telepathy on top of
  Meshtastic, with consent, revocation and honest last-heard times. Gate: real
  radio hardware test, no promise of coverage, no emergency dispatch claim.
- **Drone visual.** A read-only camera snapshot link or explicit opt-in local
  stream view with a large "not for flight control" label. It must never
  become a command path. Gate: no flight commands, no MAVLink parser, clear
  latency label.

## Sources (offline metadata; checked 2026-12-30, review 2027-06-30)

- TAK Product Center, *ATAK-CIV and TAK documentation*, https://tak.gov/.
  Home of the official civilian ATAK download and user guides. Menus and
  supported map and video formats depend on the version; always read the
  current official guide.
- Meshtastic, *Documentation*, https://www.meshtastic.org/docs/. Covers radio
  hardware, the Android app, the ATAK plugin and channel settings. Check the
  current page for exact install steps.
- OffGrid docs: [FIELD_TOOLS.md](../FIELD_TOOLS.md) sections 7 (Convoy),
  32 (Telepathy) and 47 (Swarm); [CONTROL_CENTER.md](../CONTROL_CENTER.md)
  (Security & Drone Center - Drones). OffGrid source: `offgrid/field_swarm.py`,
  `offgrid/field_convoy.py`, `offgrid/drone_center.py`,
  `offgrid/drone_telemetry.py`, `offgrid/ar.py`.
- Drone rules: see [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md) sources
  (FAA recreational flyers and Part 107 pages, https://www.faa.gov/uas/).
