# Learning Center course round: ATAK, Quest AR, FAA flying, drone scanning and scrap server reuse

This folder holds five in-depth Learning Center course guides. They are plain
Markdown and print offline. They add no app code and no new buttons. They are
course content only, written on 30 December 2026.

The guides are:

| Guide | File | Main subject |
| --- | --- | --- |
| 1 | [ATAK_FIELD_COURSE.md](ATAK_FIELD_COURSE.md) | ATAK install, offline maps, markers, geofences, Meshtastic plugin and drone video |
| 2 | [QUEST_AR_LEARNING.md](QUEST_AR_LEARNING.md) | Quest AR learning: passthrough highlights, tabletop twin, grab-to-fly, pinch-zoom, comfort levels and failsafes |
| 3 | [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md) | FAA legal flying: TRUST, Part 107, registration, Remote ID, the sub-250 g myth and airspace |
| 4 | [DRONE_SCAN_PHOTOGRAMMETRY.md](DRONE_SCAN_PHOTOGRAMMETRY.md) | Drone 3D scan, photogrammetry and change detection |
| 5 | [SCRAP_CLUSTER_PHONE_SERVER_FARM.md](SCRAP_CLUSTER_PHONE_SERVER_FARM.md) | Scrap cluster and phone server farm reuse |

## Read this first: documents compared with the real app

Every guide covers two things that must not be mixed:

1. **What OffGrid ships today.** These are features a user can run in the app
   and that exist in the repository.
2. **What is only a plan.** These are roadmap items. They are not built. They
   are not downloadable. No claim says they shipped.

Status words used in every guide:

| Status | Meaning |
| --- | --- |
| **Shipped** | The feature exists in the app on this branch and can be used today. |
| **Partial** | Some support exists, with the stated limits. The missing part is named. |
| **Roadmap — not shipped** | A design or wish only. No code, app screen, plugin or service exists. Do not expect it in the app. |

Audit method: the repository at `origin/main` commit `5257ad4` was searched for
each named feature. Matches were read, and the limits in the code and in
`docs/` were checked against the course text. Terms with no code and no doc
match are listed as roadmap.

### Audit result (30 December 2026)

| Feature asked for | Status on this branch | Evidence and honest limit |
| --- | --- | --- |
| ATAK install and setup | **Roadmap — not shipped** (OffGrid makes no ATAK app or installer) | No `ATAK` match in `offgrid/`, `docs/`, `tests/` or launchers. ATAK is a separate third-party app from tak.gov. The course teaches that app only. |
| ATAK offline maps | **Roadmap — not shipped** | OffGrid has no map downloader, map tile store or offline map import. |
| ATAK markers | **Partial (local grid only)** | `offgrid/field_swarm.py` keeps a local text grid with markers of kind `note`, `need`, `hazard`, `found` and `unit`. It is not a geographic map and does not export to ATAK. |
| ATAK geofences | **Partial (drone planner only)** | `offgrid/drone_center.py` stores a geofence centre and radius for a planned mission and refuses waypoints outside it. It is not an ATAK geofence and sends nothing to a drone. |
| Meshtastic plugin for ATAK | **Roadmap — not shipped** | OffGrid has no ATAK plugin. `offgrid/field_convoy.py` has a Meshtastic-ready transport interface and a local file transport for tests; no real Meshtastic radio bridge has been tested. |
| Drone video visual in ATAK | **Roadmap — not shipped** | OffGrid has a read-only drone telemetry JSON snapshot (`offgrid/drone_telemetry.py`) and an optional camera URL field on a saved drone record. It does not stream, relay or draw video in ATAK. |
| Quest AR app | **Roadmap — not shipped** | No Quest, Meta, Unity, Unreal or OpenXR app exists in the repository. OffGrid only has a phone web AR field view. |
| Phone AR field view (today) | **Shipped with limits** | `offgrid/ar.py` and `offgrid/web/phone/ar.js` show a read-only network HUD over a live camera or snapshot. Labels sit in fixed HUD slots. There is no world anchor, depth, compass, GPS bearing or 3D placement. Physical direction is not known. |
| Passthrough highlights, tabletop twin, grab-to-fly, pinch-zoom, comfort levels, XR failsafes | **Roadmap — not shipped** | None of these terms appears in OffGrid code or docs. The guide teaches the concepts and lists them as plan items only. |
| FAA legal notes in Overwatch | **Shipped (text only)** | `offgrid/field_overwatch.py` `drone-note` prints offline FAA notes: registration at 250 g (0.55 lb) or more, TRUST, visual line of sight, controlled airspace authorization, 400 ft in Class G, Remote ID when required, Part 107 for work, and a waiver for more than one drone at once. Any `drone-command` request is refused. |
| Drone fleet planner and preflight | **Shipped with limits** | `offgrid/drone_center.py`: local registry, geofence centre and radius, up to 50 waypoints, 1 to 120 m altitude, 0.5 to 25 m/s speed, 5000 m mission distance, battery reserve 20 percent, at least 6 GPS satellites, home point, a failsafe/return-to-home check line, and a payload allowlist. Weapons, explosives, poisons and harmful payloads are refused. Execution is a local simulator or dry run unless a caller passes a hardware adapter and confirms. The failsafe check only asks the pilot to confirm controller settings; OffGrid does not configure or test a real failsafe. |
| Read-only drone telemetry | **Shipped with limits** | `offgrid/drone_telemetry.py`: one read-only GET to a private-LAN or loopback JSON bridge. No MAVLink frame parser, no arm, takeoff, mission upload or other command. |
| FAA registration wizard | **Roadmap — not shipped** | No wizard exists. There is no form, no FAA account sign-in and no network submission. FAA registration is done at the official FAA DroneZone site. |
| TRUST course or certificate storage | **Roadmap — not shipped** | OffGrid does not administer TRUST, store a certificate or verify it. |
| Remote ID broadcast or receiver | **Roadmap — not shipped** | No radio, broadcast or receiver code exists. Remote ID is a pilot responsibility and a drone setting. |
| Airspace map, LAANC or B4UFLY link | **Roadmap — not shipped** | No airspace lookup, map layer or FAA data feed exists in OffGrid. |
| Drone 3D scan and photogrammetry | **Roadmap — not shipped** | ``mapping`` is only an allowed payload label in the mission planner. OffGrid takes no photos, runs no reconstruction and has no point cloud, mesh, orthophoto or elevation product. |
| Change detection | **Roadmap — not shipped** | No image comparison, alignment or change report exists. OffGrid's photo features elsewhere store a hash and say plainly that OffGrid does not analyze images. |
| Phone hub on Android | **Shipped with limits** | `docs/TERMUX_HUB.md`: Termux runs Studio and a local model on one Android phone. Fleet peers (`offgrid fleet serve`, `offgrid fleet scan`) let another computer supply a larger model. |
| Phone server farm or scrap cluster | **Roadmap — not shipped** | No cluster scheduler, no multi-phone orchestration, no automatic node join, no container orchestration and no GPU pooling. `offgrid run/chat --endpoints` is a simple client-side round-robin over OpenAI-compatible servers (`docs/LOAD_BALANCER.md`). `offgrid mesh-internet` stores local relay plans and has no internet gateway or radio driver. |

The phrase "phone server" in `docs/PHONE_FIELD_CHECKLIST.md` means the local
HTTP server on a computer that serves the phone field page. It is not a server
farm.

## Course format

Each guide uses the same shape, so a learner can jump around:

- **Status box** - what is shipped, what is partial and what is roadmap only.
- **Who this is for** and **what you can do after**.
- **Key terms** in plain words.
- **Beginner path (Level 0 and Level 1)** - numbered step-by-step moves.
- **Experienced skip-ahead (Level 2 and Level 3)** - start here if the basics
  are already yours.
- **Recall check** with answers, a **field task**, a **teach-back** step and
  two **spaced-review prompts**.
- **Common mistakes**.
- **Safety block** with four parts: **hazard**, **recognize**, **procedure**,
  **stop line**.
- **Privacy line**.
- **Not built yet: roadmap notes** with acceptance gates. A roadmap item is
  never described as a working feature.
- **Sources** with publisher, title, URL, check date and review date. Source
  entries are offline metadata. OffGrid does not fetch these pages at runtime.

General learning safety line: this is educational practice, not certified
trade, medical, legal or drone-operation advice. Follow local rules and use
qualified help for real work.

## Source policy for this course round

- Checked date for every source: **2026-12-30**.
- Review date: **2027-06-30**.
- Rules and menus change. FAA pages, ATAK versions, Meshtastic plugin menus and
  Meta software change often. Re-check the official page before you rely on a
  step on an old page.
- No invented thresholds, prices, frequencies, distances or legal claims. When
  a number is not in a cited page in this folder, the text says "check the
  current official page".
- OffGrid's own behavior is described from the code on this branch, not from
  wish lists or marketing.

## Privacy standard for this round

- Everything here can be studied offline. No guide needs an account or a cloud
  tool to read.
- OffGrid stays local-first: no account, no API key, no telemetry for the
  features listed as shipped.
- Remote ID, photos, map tracks, room scans, flight logs and reused phones all
  carry private data. Each guide has its own privacy line with concrete steps:
  consent, minimize, keep local, delete before reuse, and never publish a
  neighbour's land or a person's location without permission.
- Certificate numbers, serial numbers, keys and home coordinates are personal
  data. Do not paste them into shared course notes or public issues.

## Run the docs checks

From the repository root:

```sh
python -m unittest tests.test_learning_content tests.test_followup_docs \
  tests.test_control_center_docs tests.test_private_data_guard \
  tests.test_integration_repair -q
python scripts/private_data_guard.py
```

The new course files are plain Markdown and are linked from
[docs/LEARNING_CENTER.md](../LEARNING_CENTER.md). A green local run does not
prove the same commit is green on GitHub. Wait for the CI run on the exact
head commit.
