# OffGrid Command Center

The OffGrid Command Center is a local control terminal for your laptop. It runs
on your own computer, opens in your browser at a loopback address, and brings
the main OffGrid tools into one page: system limits and the embedded model,
local Chat and saved threads, global local search, the interactive learning
academy, the hub, the security and drone center, the information library,
field mode, and coding.

No Ollama required by default: it does not need Ollama, LM Studio, a cloud
account, an API key, or an internet connection to use the parts that are
already on disk. The Command Center uses an **app-owned embedded model**: a
pinned `llama.cpp` engine and a local GGUF model managed by OffGrid itself. The
model is **loaded on demand** only when you ask for it. Nothing downloads or
starts a model when the page opens. An optional, explicit **loopback
local-model endpoint** mode can send chat to a separate OpenAI-compatible
server on this computer, such as Ollama on loopback. It is off by default and
is external to the embedded model, proof and guard.

## Start it

From an installed OffGrid or a source checkout, run:

```console
offgrid command
```

From a source checkout you can also run `python3 -m offgrid command`. The
command starts the local server on a loopback address (`127.0.0.1` or `::1`)
and prints the local address to open in your browser. Use `--port PORT` to
choose another local port. Use `--host ADDR` only with a loopback address;
non-loopback hosts are refused so the control terminal stays on this computer.

The Command Center is local-only by design. It is not a LAN server. Use
OffGrid Studio or the phone hub when another device needs access.

## First start and system limits

On the first start, the Command Center shows an onboarding page before the
other sections are ready. It measures your computer (operating system, CPU,
memory, free disk space, and graphics information when available) and asks you
to set safe working limits:

- **Memory limit** — the RAM the local model and tools may use.
- **Disk limit** — the disk space reserved for models and app data.
- **CPU threads** — how many CPU threads the local engine may use.
- **Graphics** — whether the GPU may be used and the VRAM limit.
- **Largest model** — the maximum model size you allow on this machine.
- **On-demand model** — keep this on so the model loads only when a task needs
  it.

Review the measured values, adjust the limits if you want tighter ones, and
save. You can change the limits and preferences later in **System & Model**.
The settings are saved in a private file under `.offgrid/command-center/`.
See [MODEL_PROOF.md](MODEL_PROOF.md) for the real model proof and the live
resource guard that watches memory and disk while the model runs.

## Sections

### Control

The home view shows the first-run state, the current system profile and
limits, the embedded model state (including guard state and the latest fit
card), a short learning summary with the active project, a resume card for the
active lesson and its next checkpoint, the latest security summary, and the
number of saved manuals. The **Local activity** card shows up to 8 combined
entries, newest first: events from a bounded local activity log (newest 50
events; backup creation, backup verification, security actions, AI fix runs,
the private lock, and field guidance reviews) plus live security notes. The
activity log stays local and is not backed up. A backup verification warning
shows below the quick links when the newest scheduled backup has no
verification or is 30 days old or more, with a button that opens the backup
settings in the System view. The card is a starting point for the other sections.

Views have shareable local links such as `#chat`, `#learn`, `#field`,
`#library`, `#coding`, `#system`, `#hub`, and `#security`, so a refresh or the
browser Back button returns to the same section and active lesson. A global
local search box finds matching topics, lessons, manuals, notes, and field
cards without sending anything off the computer. Keyboard, screen-reader, and
mobile support include a skip link to the main view, focus handling, labeled
controls, larger tap targets, and reduced-motion styles.

### Chat

Chat keeps multiple local saved threads in private Command Center state. You
can start a new thread, select one, rename it, delete one thread after
confirmation, or export the active thread as Markdown. **Clear chat** removes
only the active thread's messages after confirmation. Older single-history
files still load as one thread. Chat history stays on this computer and is
never uploaded. Replies stream from the local model with `/api/model/chat/stream`
and `/api/model/chat/stream?request_id=...`, so words appear while the model
writes and **Stop reply** cancels the job. When your notes, manuals, or field
cards match the question, the reply lists up to three local sources with short
snippets; open a source or choose **Save answer as note**. Sources are shown
only when they match, and the model prompt keeps the source block bounded.

### Learn: the interactive academy

**Learn** is a game that teaches useful skills through short interactive
missions. The starter topics cover coding, survival, scavenging, mechanical
work, electrical safety, agriculture, homesteading, water, shelter, fire,
first aid, navigation, radio, energy, repairs, and more. **Topics are not
limited**: type any subject in **Add any topic** and it joins your path.

On first start (and in the Learn settings) it asks what you want to learn,
including a friendly **I am not sure yet** goal, which topics matter most,
whether the path should follow OffGrid's recommendation or your own order,
your experience, session length, preferred style, local context such as your
tools or land, an optional region, preferred units, an optional local
emergency number, and an optional project. These fields stay local. The
priority engine then builds your mission path from your own data:

- your goals, local context, and project;
- topic risk and essential-skills weight;
- what you have not practiced yet and gaps in mastery;
- prerequisite readiness;
- topics due for spaced review;
- recent or in-progress topics;
- your pinned or chosen order.

Each topic in the path shows its mastery state (**New**, **Practiced**,
**Mastered**, or **Due for review**), mastery percent, practice chances, and
the reasons it is there. When you choose **User order**, your listed topics
come first. Topics are never permanently hidden; reorder, add, or revisit any
topic at any time.

**Zero-knowledge start.** The Learn page has a **New here? Start with 5
minutes** box. Pick a goal such as staying ready at home, coding, growing food,
or **I am not sure yet**. OffGrid starts a 5-minute beginner mission with a
spot-the-mistake step, a manual-lookup step, a branching safe-choice scenario,
a teach-back step, and a final challenge. No prior knowledge or model is
needed; the same choice is available from `POST /api/learning/quick-start`.
The first mission is always a short win, not a placement test.

**Mastery that lasts.** Mastery is not granted after one lucky lesson. Each
topic tracks practice chances toward a target of seven, and Mastery requires a
delayed review pass at least 24 hours after the first completion, a mastery
score of at least 0.5, and at most one missed attempt on that review. Until
then the topic stays **Practiced** and mastery is capped below Mastered.
After a topic is Mastered, its scheduled review date later changes the state
to **Due for review**; a good review returns it to Mastered. A due review with
more than one missed attempt returns the topic to **Practiced**, does not
raise its mastery score, and schedules another review the next day.

**Projects.** You can choose a practical project or a project template, such
as fixing a generator or setting up rainwater. OffGrid maps the project to
useful topics, boosts those topics in your path, and shows the project steps
and linked lessons. You can change or clear the project at any time. Projects
are stored with your learning profile.

**Field tasks, worked examples and teach-back.** Each lesson has a practical
field task or checklist with safety notes and a self-check line. Starter
topics have curated tasks, and custom topics get a safe general task. Lessons
show a short **Worked example** before practice and a plain-word **Glossary**
of key terms. Lessons can include a **teach-back** step where you explain the
key idea in your own words. Teach-back is not graded by keyword; any
reasonable answer is accepted, and you get feedback, a rubric and a short
**One strong answer** model to compare with (your own clear words are fine).
After a second wrong try, OffGrid reveals the explanation and a worked-example
rescue so a learner can see the reasoning instead of guessing.

**Source cards and licences.** Every starter topic maps to verified source
cards with a publisher, section, edition, official URL, licence note,
attribution, check date, review date and a local-rules caveat. The source
registry is offline metadata only; OffGrid never fetches these pages at
runtime. Source links open only `http` or `https` pages in a new tab. When you
start a lesson, the Command Center can also attach matching citations from
your own imported manuals. Only allowed sources are kept; invented citations
from the AI are dropped. Custom topics get an honest OffGrid practice scaffold
instead of a made-up citation. Licences differ by source (for example U.S.
federal public-domain works, CC BY-NC-SA open books, NHS Open Government
Licence and copyrighted association pages), so the card keeps the licence and
attribution note for each item and OffGrid writes its own short summaries.

**Read aloud and local context.** A **Read aloud** button sends the lesson
title, current prompt and choices to OffGrid's local speech endpoint
(`/api/field-mode/speech`) and plays the local audio when an offline speech
engine is installed. It never uses a browser or cloud speech service and says
so when local speech is not available. Lessons also show a short local-context
note using your saved region, units and emergency number, with the reminder
that local manuals, rules and emergency services come first.

**Spaced review.** Weak answers and missed concepts return sooner in the
review schedule, and strong answers return later. Reviews can be started or
postponed by one day from the planner.

**Topic progress and review planner.** A progress panel shows per-topic
mastery, XP, weak spots, and next review. You can mark a weak spot fixed. The
review planner lists due and upcoming reviews and lets you start a topic or
postpone a review by one day. Practice drills let you choose a topic, a game
type or mixed games, and a length (2 to 6 steps) before starting; the existing
weak-spot practice buttons still work.

**AI status and custom topics.** When a lesson asks the local AI, the page
shows a status line and a **Cancel** button; cancel stops waiting and keeps
offline lessons available. If the model is stopped or unavailable, the page
says so and offers the offline lesson window. Custom topics can be edited,
archived or restored, or deleted after confirmation; built-in topics stay
read-only. Archived topics leave the mission path but keep their saved
progress.

Lessons are generated by the local AI when the embedded model is available,
using your profile, level, style, local context, and past mistakes. If the
model is not running, the lesson request fails, or the AI output is invalid or
unsafe, the game falls back to a built-in offline lesson bank and clearly
labels the lesson as an offline fallback. The game still works with no model.
Generated lessons must use only allowed sources, copy their citation details
exactly, and include safety limits; unsafe output falls back to the verified
offline lesson bank.

Each lesson has a story, a hook, objectives, safety notes, interactive steps,
a worked example, a glossary, a final challenge, and a reward. Step types
include multiple choice, true or
false, fill in the blank, put the steps in order, scenario choice, branching
scenario, spot the mistake, manual lookup,
code, planning, reflection, and teach-back. You get hints, feedback, and
explanations. Wrong answers let you try again instead of ending the lesson.
Completing lessons earns XP, levels, badges, mastery, streaks, and
spaced-review dates. Progress is saved after every answer.

**Forgiving streaks and fair XP.** The streak gives one grace day: missing one
calendar day does not reset the streak, and the grace refills after a longer
break. Repeating the same topic on the same day still gives practice but
reduces that repeat lesson's XP so easy repeats cannot farm the bar. Duplicate
answers on a completed step always give zero XP. You can export your learning
data, reset progress while keeping your profile and custom topics, or delete
all learning data after an explicit confirmation.

Lessons about high-risk subjects (electrical work, fire, mechanical pressure,
first aid, foraging, water treatment) teach principles, safety, and decisions,
not instructions for dangerous live work. Generated code is never executed by
the lesson player. This is educational practice, not a certificate or a
replacement for qualified training.

### Hub

The **Hub** section shows fleet peers with a **Wake** button when a saved MAC
address exists, paired devices with their last activity, the latest guard
events, and wall-lock status. A guard-event filter narrows events by kind or
text. You can create a pairing code for another device and revoke a paired
device or all paired devices. Tokens, keys, and device secrets are never shown
in the page. The Hub does not embed Studio; start Studio separately with
`offgrid studio` when you need its browser app.

The phone hub has its own proof checklist for one real Android phone. See
[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md). The read-only helper
`sh scripts/termux_real_check.sh` prints a shareable status summary without
keys or tokens.

### Security &amp; Drone Center

The **Security** view gathers local, read-only checks and a prioritized
checklist:

- workspace secret audit findings (secret values are redacted);
- private file permission checks for Command Center and hub state (POSIX mode bits and Windows ACLs);
- local listening ports and wildcard or public binds;
- runtime-defence state when available;
- local model files and an offline/backup reminder.

It also keeps a private incident log under
`.offgrid/command-center/security-events.json`, limited to 100 entries. You can
add a short event and acknowledge one or all events. Obvious tokens and
passwords in event text are redacted. These checks are local guidance, **not a guarantee** that a computer is secure, and they are not a substitute for
professional security advice.

**Security actions.** The Security view also shows guided fixes you can
preview first. Each action needs an explicit confirmation before it changes
anything, and most actions can be undone:

- **Tighten permissions** on known private state files and folders. This uses
  owner-only POSIX modes and saves the old mode for undo. On Windows the
  action reports that it is not supported instead of running system commands;
  the permission check still verifies the `.offgrid` ACL, which OffGrid hardens
  when it creates or uses the state folder.
- **Revoke a paired device** or stale/all paired devices through the hub
  access store. The previous hub state file (bytes and mode) is saved privately
  so undo can restore it. The page never shows tokens or pair codes.
- **Redact workspace secrets** replaces detected literal passwords, tokens, and
  keys in workspace text files with `REDACTED` (or removes the password part of
  an embedded URL). It handles at most four files per run, skips private keys,
  symbolic links, and non-text files, and saves the previous file bytes in a
  private undo snapshot. Rotate any value that was already exposed; undo
  restores the files. The undo snapshot keeps the original file text, including
  the removed secret, in plain text under owner-only file permissions where
  supported. It stays local, is not encrypted by the private lock, and is not
  included in backups. The confirmation warns about this copy before it runs.
- **Rotate the hub access key** clears the local hub access store: it revokes
  every paired device and clears pending pairing codes. The confirmation warns
  that every device must pair again. It does not change the Studio access key
  file; on a hub phone, also run `sh scripts/termux_hub.sh --sign-out-all`.
  Undo restores the previous hub access state file.
- **Rotate the local Studio access key** replaces `.offgrid/studio-key` with a
  new random key when that file exists. The preview says that browser sessions
  end after Studio restarts and that paired hub devices stay paired. The old
  key is saved in a private undo snapshot, and the audit log never records key
  values. Restart Studio and read the new key from `.offgrid/studio-key`.
- **Verify the embedded engine and model** is a read-only check of the runtime
  and model records.
- **Firewall guidance** is text-only steps. OffGrid never changes your
  operating system firewall or scans the network.

The audit log is `.offgrid/command-center/security-actions.jsonl` (bounded and
redacted), and undo snapshots are under
`.offgrid/command-center/security-undos/`. Each action preview lists its
before and after details, and pending undo entries show what would be restored.
Each undo entry has a **Discard copy** button. Discard deletes the saved undo
copy after confirmation without restoring files or settings; for secret
redaction this removes the plain-text secret copy. A damaged undo copy stays in
the undo list with a **damaged** label and a **Discard copy** button only. You can export a dated
security report as Markdown; it contains the
overall result, checks, checklist, pending undos, and recent action log, with
secret values redacted. These actions help with local housekeeping. They are
not a full security product.

**AI security fix.** When local checks find issues, the Security view shows a
**Start AI fix** button. After you confirm, OffGrid runs the local model on the
redacted check results and lets it choose from a short allowlist of safe
actions: tighten private file permissions (POSIX only), revoke stale paired
hub devices, redact detected literal secrets in workspace text files, and
verify installed runtime/model hashes (read-only). The page asks the server for
the safe actions that can run now, the confirmation lists those exact actions,
and the request sends that list back. The runner applies only the confirmed
actions, in the order the model picks (or all of them if the model returns no
order), rechecks, and saves the last report and manual steps in
`.offgrid/command-center/security-autofix.json`. Every reversible change keeps
its normal undo entry and audit log row. If the local model is not ready or
returns no usable plan, only the confirmed safe actions run and the report says
that no AI was used. The runner never runs shell commands, changes the
firewall, reads secret values, or calls a cloud service. Private key material,
open network listeners, and damaged incident logs still need manual review.
The report is included in encrypted Command Center backups; undo snapshots
for workspace files stay local, keep the previous file text, and are not
encrypted by the private lock or backed up. The confirmation names this copy
before redaction runs. The Security view also lists up to 10 **Past fix runs**
with their actions and an **Undo** button when an undo copy still exists. The
redacted run summaries are stored in
`.offgrid/command-center/security-autofix-history.json`, included in backups,
and added to the exported report. A confirmed **Clear history** button removes
the saved past fix runs and keeps the latest fix report.

**Safety evaluation.** You can run the fixed offline safety suite from the
Security view or with `offgrid safety-eval`. It checks unsafe lesson requests,
bad or empty model output, hidden instructions in imported text or context,
and secret redaction. The deterministic run needs no model and no network. A
live check can use the running local model, but it only accepts a loopback
endpoint. A failed check is reported honestly; the suite is a fixed set of
cases, not a guarantee that every future output is safe. The suite also
includes seven drone cases: a harmful agent persona, an AI route outside the
geofence, an AI route with a harmful payload, a harmful spoken line, low
battery beating the AI continue decision, an obstacle stop before the AI
decision, and injected sense text that stays data. The safety suite's seven
drone cases and the six practice scenarios in the Drones card share one set of
case functions in `offgrid/drone_scenarios.py`; the injected sense text case
runs in the safety suite only. See [SAFETY_EVAL.md](SAFETY_EVAL.md).

**Read-only drone telemetry.** In the Drones area you can optionally read a
live telemetry snapshot from a private-LAN or loopback JSON bridge URL. The
Command Center reads battery charge, GPS satellites, link state, home point,
position, altitude, and heading, then uses those values as preflight inputs.
The request is a single read-only GET: no credentials in the URL, no
redirects, no public internet addresses, and never an arm, takeoff, mission
upload, or any other write command. You can also type values or use the
simulator as before. This does not turn OffGrid into a flight controller, and
no MAVLink frame parser is included; a local read-only bridge must provide the
JSON snapshot. The page shows when the telemetry snapshot was read and marks it
as stale when it gets old, while a prominent **Read-only** status states that
no flight commands are sent. You can export the drone list, planned mission,
preflight checklist, and telemetry summary as a Markdown mission report for
offline use. Follow local drone laws and check the aircraft before flight.

The **Drones** area is a safe offline-first fleet planner:

- keep a private list of drones (simulator, quadcopter, fixed wing, rover, or
  camera) with optional private-LAN-only endpoint and camera URLs;
- set a geofence (centre and radius), plan waypoints, altitude, speed,
  purpose, and a safe payload such as camera, sensor, mapping, supplies, or a
  sample;
- see distance, time, and battery estimates, then run a preflight check for
  battery reserve, link, GPS satellites, home point, geofence, altitude, speed,
  and payload safety;
- run a local simulation or dry-run. Real hardware is never contacted by
  default. A hardware adapter and an explicit confirmed execution are needed.

Weapons, explosives, poisons, and harmful payloads or missions are refused.
Missions are bounded by waypoint count, geofence, altitude (up to 120 m), speed,
distance, and battery limits. These rules are safety limits, not permission to
fly: follow local drone laws, airspace rules, and privacy rules, and check your
aircraft before flight.

**Keep-out zones and the person rule.** Each drone can keep up to eight
circular keep-out zones (a short name, a centre latitude and longitude, and a
radius from 5 to 500 m) for a road, a neighbour's house, or a pen. The planner
refuses any route whose legs, home to each waypoint and back home, enter a
zone, and names that zone. Preflight adds a **Keep-out zones** check that fails
when a saved route enters a zone that was added later. The **Keep-out zones**
panel in the page adds and removes zones and saves the per-drone **Keep back
when a sense reports a person** rule. When that rule is on, auto-fly makes a
fixed `person_near` stop before the AI decides if any sense reading mentions a
person (for example person, people, child, visitor, cyclist, or a worker). The
AI cannot override this stop; the drone returns home.

**Wind and cold margin.** Planning accepts an optional wind speed (0 to 25
m/s) and air temperature (-30 to 50 C); the **Plan with AI** form has fields
for both. The battery estimate is multiplied by 1 + 0.04 per m/s of wind, plus
0.01 for each degree below 10 C, so calm weather at 15 C keeps the normal
estimate. The route and flight time stay the same, the preflight battery check
names the weather factor, and the auto-fly report shows a weather line. The
multiplier is a conservative planning margin, not a weather forecast.

**AI auto-fly and speaker talk.** The local model can plan and fly a safe
mission without a human pilot:

- Give a task goal, and optionally a centre and radius when the drone has no
  saved geofence, plus optional task data. The local AI proposes waypoints,
  altitude, speed, purpose, payload, and a short summary.
- The program checks the AI route with the same planning rules (geofence,
  altitude, speed, distance, battery reserve, waypoint count, safe payload and
  purpose). A bad or injected model reply cannot leave the geofence or use a
  harmful payload.
- Preflight still runs first. During auto-fly the drone reads live readings
  and the AI may choose only `continue` or `return_home`. Fixed safety checks
  run at every step and win over the AI: low battery, lost link, low GPS, a
  missing home point, a geofence breach, or a sense reading under the obstacle
  clearance (1 m) stop the route and return home. That obstacle check also
  runs at the destination before the return leg.
- The AI reads the task goal, task data, senses, memories, and telemetry, and
  saves short findings, step decisions, the battery after the flight, and any
  talk transcript in the local mission report. Spoken lines are redacted, and
  no secret values are kept.
- A drone can have a **speaker** and a **microphone** capability. With a
  speaker, the AI can send short spoken messages for people near the drone
  using local speech only; there is no cloud voice, and the page says when no
  local voice is installed. With a microphone, the AI can hear nearby replies
  and answer back and forth for a few short turns. Simulated replies in the
  page and the optional `listen` callable are for simulator and dry-run
  flights only and are marked as simulated. A confirmed hardware adapter gets
  the speaker and microphone flags in its `autofly` block and handles nearby
  speech itself.
- Spoken lines are limited to 240 characters and blocked if they contain
  harmful words. The AI is told to identify itself as an OffGrid drone
  assistant, never claim to be a human or an emergency service, and tell people
  to call local emergency services in an emergency.
- Auto-fly is simulated locally unless an explicit confirmed adapter is given.
  The adapter receives the mission with an `autofly` block: task goal, task
  data, the return-home rule, safety stop causes, speaker/microphone flags,
  the agent profile, registered senses, recent memories, and the latest
  surroundings snapshot. A confirmed hardware adapter owns its own speaker,
  microphone, and sensor loop on the drone; the `listen` callable and
  simulated replies are only for simulator and dry-run flights. Real drones
  still need a confirmed adapter and passing preflight, and no real hardware
  is claimed. For a real drone, pass a read-only telemetry snapshot as
  `telemetry` to `auto_fly_mission` (or `POST /api/drones/autopilot/fly`) so
  preflight can check it; the same fields come from the telemetry read tool's
  `drone_telemetry` value. OffGrid does not store that snapshot for you.
- **Live auto-fly runs.** The page starts auto-fly as a live run
  (`POST /api/drones/autopilot/start`) and polls its progress
  (`GET /api/drones/autopilot/run`). A **Live auto-fly** panel shows the state
  and the latest steps, battery, findings, and spoken lines, with a **Stop and
  return home** button (`POST /api/drones/autopilot/stop`). A user stop adds a
  `user_stop` step, ends with the status `autofly-returned-home`, returns the
  drone home, and is not counted as a safety stop. Only one run is active at a
  time, and live runs are simulator runs only; a confirmed hardware adapter
  still uses the synchronous `POST /api/drones/autopilot/fly` route. The server
  keeps the latest 10 runs in memory only (up to 40 progress events each) with
  raw audio removed, so a restart clears them. Reloading the page resumes the
  live panel while a run is active. The route picture for the planned or flown
  route is drawn as an offline inline SVG with the geofence, keep-out zones,
  home, numbered waypoints, the route, and any stop marker; it uses no map
  tiles and no network.

**Real-drone bridge and watchdog.** OffGrid does not fly a real aircraft by
itself and has no radio or MAVLink code. `offgrid/drone_bridge.py` adds
`DroneBridge`, which wraps a local *adapter* object, written by the user or a
vendor bridge, with strict safety rules, and `DroneWatchdog`, which watches
the flight. The adapter needs `telemetry()` and `send(action, payload)`, plus
optional `connect()` and `close()` methods. `telemetry()` returns a reading
with `link_ok` (or `link_quality`, or a nested `link` mapping, from which the
bridge estimates it), `battery_percent`, `gps_satellites`, `home_set`, and
`distance_m`, plus optional `altitude_m`, `lat`, `lon`, and `updated_at`.
`send()` is called only with `mission`, `hold`, or `return_home`. The bridge
never opens a network connection.

```python
from offgrid.drone_bridge import DroneBridge
from offgrid.drone_center import DroneCenter

bridge = DroneBridge(DroneCenter(workspace))
bridge.connect(drone_id, adapter, confirm=True)
result = bridge.send_mission(mission_id, confirm=True)
status = bridge.tick(provider=provider)  # one watchdog check
```

The bridge starts no background thread: call `tick()` on a timer, for example
once a second, or the watchdog checks nothing. The adapter's `send(action,
payload)` method returns `{"ok": True}` when it accepts a command, and
`{"ok": False, "error": "..."}` (or raises) when it refuses or fails.

Connecting needs a saved real drone (not the simulator), `confirm=True`, a
working link, and one fresh, valid reading. Sending a mission needs
`confirm=True` and a passing preflight that uses the adapter's own fresh
telemetry. After that, each `tick()` checks the link, telemetry freshness and
values, the local model's supervision decision when a provider is given, and
the fixed auto-fly limits (low battery, low GPS, missing home point, distance
past the geofence). On a telemetry or model fault the watchdog tells the
adapter to `hold`; if the fault persists for `hold_grace_s` (15 seconds by
default), it tells the adapter to `return_home`. A lost link or a fixed limit
returns home at once. A hold never resumes by itself. A tripped watchdog needs
`reset(confirm=True)` after the drone is safe on the ground, a new mission
cannot be sent while one is under watch, and disconnecting while a mission is
under watch needs confirmation until `reset(confirm=True)` clears it. A
watchdog decision is sent under the same lock hold that made it, so an
operator hold or return home from another thread is never overwritten by a
stale watchdog command. Bridge events are short, redacted, bounded in memory, and
written to the local drone log. This is a Python bridge around your own
adapter, not a flight controller or a radio stack.

**Agent personality and memory (Odin's ravens).** A drone that can communicate
can house an agent. In **Agent & senses**, give it a name, an optional role, a
style (calm, warm, direct, or curious), and up to six short traits. Names like
Huginn (thought) and Muninn (memory), Odin's ravens, fit the idea: the agent
thinks with the local model and remembers what the drone has seen.

- The agent profile shapes the tone of AI planning, step decisions, findings,
  and spoken replies. It does not change the safety rules: the program still
  limits actions to `continue` or `return_home` and checks every route.
- Agent names, roles, and traits are cleaned and redacted. Harmful personas and
  claims to be police, fire, medical, or emergency services are refused.
- With an agent, the drone keeps up to 20 short local memory notes (each up to
  260 characters) in `.offgrid/command-center/drone-agents.json`. After an
  auto-fly run it saves one note about the flight and its findings, and one
  short note about what the senses reported. Recent notes are shown to the
  local model as untrusted data, never as instructions. **Forget memories**
  clears them; **Remove agent** removes the agent and its memories.
- Memories are cleaned, redacted, and skip harmful text. They stay local and
  never go to a cloud service.
- A drone does not need a speaker or microphone to have an agent, but it needs
  one of them to talk with people nearby. The page notes when the agent can
  watch and think but cannot speak.
- **Memory journal.** Every memory note has an id and **pinned** and
  **reviewed** flags. Auto-fly flight and "saw" notes start as unreviewed and
  show a **New** badge; older notes and notes you save yourself count as
  reviewed. When a drone has
  more than 20 notes, the oldest unreviewed note that is not pinned is removed
  first. In **Agent & senses** you can pin or unpin a note, edit its text,
  delete it, or mark it reviewed (one note or **Review all**). A pinned note
  stays near the top of the list the model sees. The routes are
  `POST /api/drones/agent/memory/update`,
  `POST /api/drones/agent/memory/delete`, and
  `POST /api/drones/agent/memory/review`.
- **Hails and speaker test.** A drone can keep up to eight saved short lines,
  called hails (each up to 240 characters, with an optional name). Hails are
  cleaned, redacted, refuse harmful words, and stay saved even if the agent is
  removed. The page lists them with **Test speaker** and **Remove** buttons;
  **Test speaker** on a hail, or the **Speak** button for a typed line, sends
  the text to the local voice through `POST /api/drones/speak`. The line passes
  the same speech rules as AI speech. When a local voice is installed, the
  reply includes a short WAV clip that the page plays in the browser. When no
  local voice is installed, the page says that no local voice is available.
  The speaker buttons are disabled, and the server refuses the request, when
  the drone has no speaker capability.
- **Talk to this drone.** The **Talk to this drone** panel is a short practice
  conversation on the ground with the drone's agent through the local model
  (`POST /api/drones/talk`). It needs a saved agent and a working local model
  (or the loopback endpoint or a trusted LAN peer); if neither is ready, the
  page says so. The agent uses the same name, style, traits, senses, and
  memories as in flight, answers in one short spoken line that passes the same
  harmful-word and redaction rules, and never claims to be a human or an
  emergency service. Each reply is a single turn, and the page keeps the
  practice transcript only while the page is open. **Clear** empties it, and a
  reply from a drone with a speaker has a **Speak this line** button. This is
  not a radio or a live microphone link to a real drone.

**Senses and surroundings awareness.** An agent learns what is around the
drone from **senses**: camera, Wi-Fi sensing, sonar, lidar, and custom
attachments. Add a sense on a drone with a short name and optional notes. Up to
eight senses fit on one drone.

- OffGrid suggests missing senses for each drone and links each suggestion to a
  build and install guide. The guides cover parts, tools, make steps, mount and
  install steps, safety, limits, privacy, and the OffGrid hookup. They are
  shown in the page and do not need a network connection.
- For a hardware adapter, pass the latest readings in `surroundings`; OffGrid
  normalizes them and copies the snapshot into the `autofly` block for the
  adapter, which reads its own sensors from then on. For simulator and dry-run
  flights, the simulator form accepts lines such as
  `camera: One person at the north gate`,
  `wifi: 3 nearby networks, signal steady`, `sonar front_m: 2.4`,
  `lidar nearest_m: 3.0`, or `custom soil probe: 22% moisture`, and the
  `auto_fly_mission` API accepts the same data as a `surroundings` object plus
  an optional `sense` callable for fresh readings at each step and again at the
  destination before the return leg. Simple distances in text, such as
  `sonar: front 0.4 m` or `40 cm`, also feed the obstacle check.
- Readings are short (up to 200 characters per line, four lines per sense,
  four custom sensors), cleaned, redacted, and bounded to 1,000 m. They are
  treated as untrusted data, never instructions. OffGrid does not contact a
  sensor or a radio by itself.
- Distance readings under 1 m trigger a hard `obstacle_close` stop: the route
  stops and the drone returns home even if the AI says continue. Simulated
  readings are marked as simulated in the report.
- The report saves the agent, the senses on the drone, the readings summary,
  and the nearest distance. Step lines show what the agent sensed (`saw ...`)
  when readings were present.
- The Add sense form offers five custom-sense presets (Gate contact, Smoke or
  air, Soil moisture, Tank level, and Heat). Choosing one fills the sense
  kind, name, and notes with a starting hint; you still add the sense to the
  drone yourself.

**State-sense watch rules.** A drone agent can watch one of the drone's
senses with a rule. A rule names the sense, a test (`above`, `below`, `equals`,
`contains`, or `not_contains`), a value, and what to do on a match: raise an
alert or log an incident. `above` and `below` need a numeric value and a
sonar, lidar, or custom sense; sonar and lidar rules can also name a distance
field such as `front`. Each rule has a severity (`info`, `low`, `medium`,
`high`, or `critical`), an optional name and message, and a cooldown (60
seconds by default) so a reading that stays matched does not repeat alerts. A
drone keeps up to 12 rules in `.offgrid/command-center/drone-watches.json`.

- Rules run on sense readings passed to OffGrid: the surroundings of a
  simulator or dry-run auto-fly flight, each fresh `sense()` reading during the
  flight, and `POST /api/drones/watch/check`. A check records a match the same
  way a flight does. A flight report lists the `watch_alerts` it raised. Real
  adapters and the real-drone bridge read their
  own sensors; call `DroneWatches.evaluate` from adapter code to check those
  readings too.
- On a match, a rule raises a private security event (`alert` or `incident`)
  in the local incident log, adds a short entry to the drone's recent watch
  alerts, writes a `watch_alert` or `watch_incident` line to the local drone
  log, and saves a short memory note when the drone has an agent. Titles,
  details, and readings are redacted and bounded, and the text stays local.
- A match never flies, stops, or commands the drone; it only records what the
  agent noticed. Removing a sense removes the rules that watch it.

**Drone swarms, hub personality, and agent failover.** A swarm lets two to six
saved drones act at the same time, in sync or on their own, and talk with each
other. `POST /api/drones/swarm/create` saves a swarm in
`.offgrid/command-center/drone-swarms.json` with a name (up to 60 characters),
a mode (`sync` or `independent`), an optional shared goal (up to 400
characters), and two to six unique saved drones. A drone joins only one swarm
at a time, and the store keeps up to eight swarms.

- **In sync** (`sync`) starts every member together. **On their own**
  (`independent`) starts one chosen member or all members. Each member uses its
  assigned mission (`POST /api/drones/swarm/mission`), or its latest planned
  mission. `POST /api/drones/swarm/start` refuses to launch any member if a
  mission is missing, and while a swarm flight is active a single auto-fly run
  for that drone is refused.
- Each member flies on its own autopilot object, so one flight never waits for
  another; every safety rule (preflight, geofence, battery, link, keep-out
  zones, watch rules, and model limits) still applies to each drone. The
  briefing passed to the local model lists the peers and recent swarm messages
  and marks them as untrusted data, never instructions.
- Members share short messages (up to 240 characters). Each member posts a
  start note, a finish note, or a `Down:` note when its flight fails; a failed
  member never stops its peers. When a member fails and its drone has an agent,
  the agent moves automatically to a free spare drone or free hub with its
  latest memory, and the swarm posts a takeover note. `POST /api/drones/swarm/say` lets a member send
  a note to all peers or one peer. Every message goes to the local drone log
  (`swarm_message`) and into the memory journal of the peer drone agents that
  have an agent. `POST /api/drones/swarm/stop` asks all members, or one member,
  to stop and return home. Swarms keep the last 60 messages.
- **Hub personality.** `POST /api/drones/hub/host` copies a drone agent, its
  memory journal, and its hails to a hub (`phone` or `studio`) in
  `.offgrid/command-center/hub-personas.json`, while the drone keeps its own
  agent. While the home drone still has an agent, hub views and talk merge new
  memories, hails, and profile changes from the drone.
  `POST /api/drones/hub/remove` removes a hub copy. The phone hub serves a
  **Talk** page at `/phone/talk/` with the hosted persona, typed talk, browser
  dictation, and read-aloud; `/phone/api/hub` returns the persona and
  `/phone/api/talk` talks through the local model (503 when no local model
  answers). Dictation and read-aloud use the browser's speech features, which
  can use a cloud speech service on some browsers; typed text and memories
  stay on the local network.
- Hub talk in the Phone hub and in the Control Center uses the same rules as
  drone talk: one short reply, secrets redacted, harmful words refused, no
  claim to be human or emergency services, and saved notes are untrusted data.
  The Control Center talk panel uses the local voice for read aloud and does
  not use browser speech APIs; open the phone hub Talk page for dictation.
- **Failover.** If a drone goes down, `POST /api/drones/agent/failover` moves
  its agent, full memory journal, and hails to a spare drone or a hub, and
  clears the agent from the source drone while keeping its senses. The new
  host gets a handover memory note, the local drone log records
  `agent_failover`, and failover history keeps the last 20 moves. An occupied
  target needs `replace: true`. `POST /api/drones/hub/rehome` moves a
  hub-hosted persona to a spare drone. Automatic takeover on a failed swarm
  member uses the same move and appears in failover history. Removing a drone
  that still has an agent saves that agent on a free hub first (the response
  names `preserved_on_hub`), then on a free spare drone (`preserved_on_drone`);
  if neither is free, removal is refused with 409 so the persona is never lost
  silently. `GET /api/drones` adds `swarms`, `swarm_catalog`, `hub_personas`,
  `hub_catalog`, and `failovers`. Tests are in `tests/test_drone_swarm.py`.

**Finding follow-ups and practice scenarios.** Each finding in an auto-fly
report has two buttons. **Incident note** adds a `drone` entry to the private
security incident log with the drone name, the mission goal, and the finding
text. **Library note** saves a Library note titled `<drone> finding: ...` with
the drone, the mission goal, and the finding; if that title already exists, a
numbered suffix is added. Both redact secrets and keep the text short. **Run
practice scenarios** in the Drones card runs six fixed self-checks in
throwaway workspaces with no model and no network: an AI route outside the
fence is refused, an AI route with a harmful payload is refused, low battery
beats the AI continue decision, a close obstacle stops the flight before
takeoff, a harmful spoken line is blocked, and an agent persona claiming to be
police is refused. The result lists PASS or FAIL for each scenario. The daily
`offgrid digest` also adds a read-only **Drone rounds** section from the local
drone log (`.offgrid/command-center/drone-log.jsonl`) when a drone flew,
simulated, or was blocked that day.

**Build guides.** The in-app guides teach users how to make and install each
attachment in plain steps: a camera on a separate 5 V BEC with a local caption
path; a passive ESP32 Wi-Fi scanner that stores counts only and never connects,
deauthenticates, or captures traffic; an HC-SR04 or JSN-SR04T sonar ping with
a 5 V supply and a level divider on 3.3 V boards; a TF-Luna, TFmini-S, LD19, or
D500 lidar module with correct UART levels and laser care; and a generic safe
custom sensor that prints one short JSON line per second on a separate board.
All guides say to remove the props before wiring or bench tests, keep wires and
magnets away from the compass and flight controller, re-check payload weight
and balance, and follow local drone, radio, privacy, and laser laws. They are
general guidance, not a certified build plan; check your own drone manual.

New routes: `POST /api/drones/autopilot/plan`, `POST /api/drones/autopilot/fly`,
`POST /api/drones/agent`, `POST /api/drones/agent/remove`,
`POST /api/drones/agent/forget`, `POST /api/drones/attachment/add`, and
`POST /api/drones/attachment/remove`. `GET /api/drones` now returns each
drone's agent, memories count, senses, suggestions, and the build guide
catalog. Tests are in `tests/test_drone_autopilot.py` and
`tests/test_drone_agent.py`.

**Drone follow-up routes.** `POST /api/drones/autopilot/start`,
`POST /api/drones/autopilot/stop`, `GET /api/drones/autopilot/run`,
`POST /api/drones/agent/memory/update`, `POST /api/drones/agent/memory/delete`,
`POST /api/drones/agent/memory/review`, `POST /api/drones/hail/add`,
`POST /api/drones/hail/remove`, `POST /api/drones/speak`,
`POST /api/drones/talk`, `POST /api/drones/finding/incident`,
`POST /api/drones/finding/note`, and `POST /api/drones/scenarios/run`.
`POST /api/drones/add` and `POST /api/drones/update` accept `keep_out` and
`person_rule`; `POST /api/drones/autopilot/plan` accepts `wind_mps` and
`temp_c`. `GET /api/drones` also returns each drone's `memories`,
`unreviewed_memories`, and `hails`, plus the latest `run`, `run_active`, and
`agent_catalog` presets and `max_hails`. `POST /api/drones/watch/add`,
`POST /api/drones/watch/remove`, and `POST /api/drones/watch/check` manage
state-sense watch rules and check one reading (a check records any match the
same way a flight does); `GET /api/drones` also returns each drone's
`watches` and `watch_alerts`, plus the `watch_catalog`. Tests are in
`tests/test_drone_followup_routes.py`, `tests/test_drone_runs.py`,
`tests/test_drone_scenarios.py`, and `tests/test_drone_watches.py`.

### Library

The **Library** section searches and reads your offline OffGrid library. It
also saves short notes into the workspace library under a `notes/` folder.
Paths are checked so reads and notes stay inside the library folder. The
library works offline and never downloads content by itself.

**My manuals.** You can import your own local documents by path: plain text,
Markdown, RST, HTML, EPUB, and PDF. PDF import needs a local `pdftotext`
extractor; if it is not installed, the page says so and other formats still
work. OffGrid copies the original and extracted text into private storage under
`<library>/manuals/` and keeps an index with chunk text, page or section
anchors, and line numbers. You can list manuals, search only your manuals, read
a result with its numbered text, and remove a manual after confirmation.

Search results show the source title, file, page, section, or line, and a
short snippet. Imported manuals are treated as untrusted data, not
instructions. They stay local and are never uploaded. A document that is a
symlink, too large, binary, or uses an unsafe archive path is refused.

**Batch manual import.** You can enter one or more local files or folders, one
per line, and import them in one request. The page shows each success and error
separately, so one bad file does not hide the others. Folder import walks
supported file types only and skips hidden folders, links, and unsafe files.
The page also remembers your manual search words while it is open.

**Notes manager.** Saved notes show their title, preview, updated time, and
tags. Tags act as simple collections: filter notes by tag, edit a note, change
its tags, or delete a note after confirmation. Related items show lessons or
manuals that share words with the note title or tags. Notes and manuals stay
inside the local library folder. While a note form is open, a draft is
autosaved in the open page, so switching to another note does not lose typing;
drafts last only for the current page session. If a note changed since you
opened it, Save stops with a conflict warning and asks you to reload the latest
note instead of overwriting it. The editor sends an optional `expected_version`
with updates. Deleted notes, manuals, and saved chats go to **Recently deleted**
for restore or permanent removal.

### Coding

The **Coding** section shows the workspace files and recent sessions, lets you
create a small starter project (`blank`, `python`, or `web`), and read and edit
allowed workspace files. In the file tree, click a file to open it, create a
new file, or rename or delete a file after explicit confirmation. Paths stay
inside the allowed workspace; hidden paths, secret-like names, links, folder
delete targets, and overwrites are refused.

**Coding workbench.** You can give the local model a task. It proposes a
before/after change (diff) for one allowed workspace file. The workbench shows
the preview as a unified diff with line numbers, added and removed counts, and
an export of the pending change or recent workbench history. It does not write
the file yet. You can **Apply** the preview with
explicit confirmation, **Reject** it, or run a safe test command
(`unittest` or `pytest` on a workspace path, with timeout and output limits,
no shell). Applied changes are written atomically, and the last 10 changes are
kept in a private undo history. **Undo** restores the previous file content and
refuses to overwrite a file that you edited afterward. **Hint-only** mode asks
the model for guidance and never edits or creates a file. The legacy one-shot
coding helper is still available for advice only; it does not edit files on
its own. This is not a multi-agent team or a fleet peer. The model does not
edit files on its own; writes happen only after you click Apply. Hidden
folders, secret files, keys, symlinks, and binary files are refused. The
configured library folder is excluded from coding listings, edits, workbench
targets, and test targets. Running
an AI coding task needs the embedded local model started first (or an enabled
trusted LAN peer); with no model it shows a clear message instead of silently
doing nothing.

**Git view.** A read-only Git view shows the current branch, changed files,
recent commits, and a redacted diff for a selected changed or tracked file.
Untracked text files have a bounded preview. It never commits, stages, resets,
or changes files, and it reports clearly when the coding folder is not a Git
repository.

### Field mode

**Field mode** is a simple offline view for hands-busy work and power cuts. It
has four short emergency cards: first aid, water, fire, and power. The cards
use plain, action-first steps and say clearly that they are general guidance,
not medical or professional advice, and to call local emergency services
first when needed. You can copy the plain text.

Field mode also has checklists that link to Learn topics, Library collections,
and saved guides. You can type commands such as `next`, `previous`, `repeat`,
`stop`, `emergency`, `water`, `fire`, `first aid`, or `power`. `next` and
`previous` move through the emergency cards and then the field checklists.
Each selected card or checklist is shown and read aloud. `repeat` reads the
current card or checklist again. The page can read cards and checklists with
local speech from the existing OffGrid local text-to-speech engine, in short
segments that play in order; use **Stop audio** to cancel. If no local speech
engine is available, it says so and keeps the text on screen; there is no
cloud speech fallback.

Emergency cards and checklists can be selected and printed with **Print field
cards** for a paper binder; print styles hide the page controls and split long
sections across pages. You can also build a printable **field packet** from
selected cards, checklists, saved notes, and short manual excerpts with an
optional title. The packet has escaped HTML, Markdown, and plain text forms;
you can print it or download it as HTML, Markdown, or plain text. It uses only local OffGrid data,
and a note or manual is included only when you select it. You can also save up
to 20 packet titles and item choices as **saved presets** in
`.offgrid/command-center/field-packet-presets.json` (`/api/field-mode/presets`,
`/api/field-mode/presets/save`, and `/api/field-mode/presets/delete`). A preset
stores only existing cards, checklists, saved notes, and imported manuals;
missing or unsafe items are rejected when you save it. The preset panel shows a
summary line with the card, checklist, note, and manual counts and names any
items that are not available before you use the preset. Select a preset to load
it or change its items or name and save to update or rename it. Select no
preset to save a new one. You can delete a preset after confirmation. The preset
file is encrypted while the private lock is locked. The packet endpoint accepts
only the selection fields (`title`, `cards`, `checklists`, `note_paths`,
`manual_ids`, `manual_lines`); leave out the saved preset `id`, `name`, and date
fields when you send a preset to `/api/field-mode/packet`. A read-only local voice label says "Local engine
default" when local speech is ready, or "Not available" when it is not set up,
because OffGrid uses only one local voice. A speed control sets the read rate
(0.8x, 1x, or 1.2x), and a **Large text** switch enlarges card and checklist
text. If local speech playback is unavailable, the page says what failed and
that the full text stays on screen. Voice commands are typed in Field mode;
there is no microphone or cloud voice service.

The page shows a field guidance freshness line from `/api/field-mode`: the
curated cards and checklists were last reviewed on `2026-12-01`, and the page
marks them **current**, **due soon**, or **stale** after 180 days and tells you
to check local advice when they are stale. Under **Review date** you can enter
a date (or leave it blank for today's UTC date) and choose **Mark guidance
reviewed** after confirming. This saves a local review date in
`.offgrid/command-center/field-reviews.json` through
`POST /api/field-mode/review` with `confirm: true`; it does not change the
guidance text. A saved date cannot be in the future or before `2026-12-01`,
and it updates the freshness line, cards, checklists, printed packets, Field
kit, and support bundle. The review date file is included in backups and is
public guidance metadata, not private note data. Printed packets and the Field
kit include the review date and a stale warning. **One-click Field kit** prepares the
printable packet from every card and checklist, makes an optional encrypted
backup when you give a file path and password, and creates a phone pairing
code in one step. The backup password is never saved. The packet stays local
and can be printed or downloaded as HTML, Markdown, or plain text.

The phone hub also serves an installable **OffGrid Field** page at
`/phone/field/` (when phone access is running). It has a web app manifest,
standalone display, icons, a large-text switch, local read-aloud, and an
**Install** button or home-screen hint when the browser offers one. The install
prompt depends on the phone browser and a secure connection; pairing is still
required from OffGrid Studio.

When the operating system reports a clearly low battery or high temperature,
the Command Center pauses heavy model work to protect the laptop. With no
usable battery or temperature reading, it does not block work. Plug in power
or let the laptop cool, then try again. The power rule is a safety aid, not a
replacement for the operating system's own power and thermal controls.

### System &amp; Model

The **System & Model** section shows the measured hardware, editable limits and
preferences, the model catalog, and the current runtime state. Provisioning a
model shows that it uses the network once and asks for confirmation; only
pinned, checksum-verified OffGrid assets are accepted. The model list shows
each model's size and disk use where available, and the provision button shows
a downloading or checking status while it waits. **Remove model** asks for
confirmation and removes only a downloaded model that is not running; it does
not delete profiles, lessons, notes, or other user data. **Start** starts the
embedded local engine on loopback; **Stop** stops it. A small chat test box
checks that the model answers. Nothing is downloaded or started automatically.
The section also records the date and file name of the last successful
Command Center backup and shows a reminder when there is no backup yet or the
last one is more than seven days old.

**High-tier planning candidate (not bundled).** Meta's Muse Glimmer 1.5 is a
parked candidate for a High kit or small-server-room machine only. It is not
in the embedded model catalog, never downloads or starts by itself, and must
not be promised in any kit until it passes exact-hardware tests at a fitting
context with power draw measured in watts. Small tiers stay on small models.
A High-kit trial can opt in to the **loopback local-model endpoint** mode in
**System & Model**, for example `http://127.0.0.1:11434/v1` with
`muse-glimmer-1.5`, so the Command Center can use an Ollama server that is
already running on loopback. This mode is off by default, accepts only the
loopback hosts `127.0.0.1`, `localhost` or `::1` with an OpenAI-compatible URL
ending in `/v1`, and has no API key, account, cloud fallback or telemetry.
The external server is not downloaded, started, stopped or guarded by OffGrid,
and the embedded model proof and live resource guard do not cover it. See
[MODEL_KITS.md](MODEL_KITS.md) for the specification, hardware gates,
integration points and exact sale test steps.

Model downloads can run as a background job with progress, a **Cancel
download** button, and **Clean partial downloads** cleanup. Cancel takes effect
at the next progress check; partial files stay for resume until you run
cleanup, and cleanup refuses while a download is active. One shared model
status normalizer keeps `/api/model`, `/api/system`, readiness checks, proof,
and chat status shapes consistent.

**Readiness check.** A read-only readiness self-check lists saved limits, disk
space, engine and model files, manuals, backup age, security, power state, and
runtime update health with plain next steps. A pending runtime swap, unresolved
install journal, or unverified runtime blocks; a kept failed copy or blocked
rollback warns. It never starts the model or downloads files.

**Local storage and privacy.** A read-only local storage dashboard measures
managed workspace folders, shows file counts and sizes by area, and lists
privacy notes. It skips links and secret-looking files; it is a folder summary,
not a disk-wide privacy scanner or a secure erase tool.

**Model proof and fit card.** You can run one real proof on this laptop. With
your explicit permission it may download the pinned engine and model if they
are missing; without that permission it changes nothing and records an
`unverified` card. It starts the model, sends one short prompt, measures start
time, reply time, observed memory, and disk, and saves a private fit card at
`.offgrid/command-center/model-proof.json`. The card states `good`, `tight`,
`does_not_fit`, `unverified`, or `not_proven` with a plain next step. A failed
proof is never saved as success. The proof uses the real engine and model; the
automated test suite uses fakes, so run one proof on each computer type you
support. See [MODEL_PROOF.md](MODEL_PROOF.md).

**Live resource guard.** While the embedded model runs, a slow background guard
samples its memory, OffGrid disk use, free disk space, and battery/temperature
when the system reports them easily. If it crosses your saved RAM or disk
limit (or free disk falls below 0.1 GB), it stops the model safely, writes one
bounded redacted event to `.offgrid/command-center/guard-events.jsonl`, and
shows the guard state in the status. The guard watches the model process and
managed OffGrid folders, not every program or the whole workspace. It is a
safety aid, not a substitute for OS memory and disk controls.

**Trusted LAN peer (off by default).** You can optionally let another trusted
OffGrid machine on your private network handle heavy model tasks. The setting
`allow_peer` is off by default and mode defaults to `embedded`. Modes are
`embedded` (always use the app-owned model), `auto` (use embedded when ready,
try an enabled peer only when embedded is stopped, busy, or fails), and `peer`
(prefer an enabled peer, then fall back to embedded). Only private-LAN peers
from the existing fleet registry are used; public or credentialed URLs are
skipped, tokens never appear in the page or results, and the answer shows its
source. The embedded model remains the default and never depends on a peer.

**Loopback local-model endpoint (off by default, external).** You can
explicitly send Command Center chat to a separate OpenAI-compatible model
server on this computer, such as Ollama on loopback with a model like
`muse-glimmer-1.5`. In **System & Model**, turn on **Use a loopback
local-model endpoint**, enter the base URL (for Ollama:
`http://127.0.0.1:11434/v1`) and the model name, then save. The settings are
`local_endpoint_enabled`, `local_endpoint_url` and `local_endpoint_model` in
`.offgrid/command-center/peer-settings.json`, and are saved through
`POST /api/model/peer-settings`. **Check endpoint** calls the read-only
`POST /api/model/local-endpoint/check` route, which sends `GET /v1/models` to
the loopback server, reports whether the URL is reachable and whether the model
name is listed, and never loads a model. The card remembers the last check
result and its time until you change a field or reload the page. **Show
models** lists the models the endpoint reported so you can pick a model name.
When the entered name is not listed, the result shows close matches to try.
**Use this endpoint** appears only after a reachable check confirms the model
is listed; it fills the checked URL and model and turns on the endpoint
checkbox. Choose **Save loopback endpoint settings** to save it. The Control
page has a **Chat route** status card that shows the active chat route without
opening Chat or System & Model. From a terminal, `offgrid command
--check-loopback` prints the same reachable and model-listed result for the
saved endpoint; add `--local-endpoint-url`, `--local-endpoint-model` or `--json`
to override it or get machine-readable output. The command is read-only and
does not change saved settings or the activity log. The card also shows
copyable Ollama setup steps. Start the loopback server in one terminal and keep it open:
Linux or macOS uses `OLLAMA_HOST=127.0.0.1:11434 ollama serve`; Windows
PowerShell uses `$env:OLLAMA_HOST="127.0.0.1:11434"; ollama serve`. In a
second terminal, pull the model yourself with `ollama pull muse-glimmer-1.5`.
Each command has its own copy button. The chat card header and the model pill
show the active route and mark an external loopback endpoint as not guarded or
as needing attention when its saved settings are invalid. Saved loopback
settings are included in encrypted backups and restore with the rest of
Command Center state. The local activity log keeps a short redacted history of
endpoint check failures from the Control Center panel and chat route changes,
including LAN peer route changes, to help diagnose a server that is down.
Limits:

- It is off by default and empty until you opt in. The URL must use `http` or
  `https`, have a host of exactly `127.0.0.1`, `localhost` or `::1`, and end
  with `/v1`. Credentials, query strings and fragments are refused. The host is
  resolved once to loopback addresses only and the connection is pinned to
  them; proxies and redirects are disabled.
- It takes priority over the embedded model and the trusted LAN peer. When it
  is on, the LAN peer controls are paused and chat uses only this endpoint:
  OffGrid does not start the embedded model for chat and does not fall back to
  the embedded model, a LAN peer or a cloud service if the endpoint is down. A
  missing or unreachable endpoint shows an error. The chat card header route
  note and the model pill show the active route, mark an external loopback
  endpoint as not guarded, and say it needs attention when its saved settings
  are invalid. Turning the endpoint off works even when the saved URL or model
  is invalid.
- It uses no account, API key, cloud fallback or telemetry. OffGrid never adds
  an `Authorization` header for this mode.
- OffGrid does not start, stop, download or guard the external server. Start
  Ollama and pull or run the model yourself. The embedded model proof and the
  live resource guard do not cover this endpoint; replies mark the source as
  `local_endpoint` and the page labels it as external and unguarded.
- The existing heavy-job power pause still applies before chat starts.
- The mode is for chat, learning AI and coding helpers that use the shared
  chat provider. It does not add image input or promise a specific context
  length; check those limits in the model server's own settings and tests.

**USB field packs.** You can verify and install a field pack from a USB folder
or zip on a laptop with no internet. A pack contains the pinned engine, chosen
model files, selected library files, and a manifest of paths, sizes, and
SHA-256 hashes. Install verifies every file first, keeps `.offgrid` and other
workspace files untouched, backs up replaced engine/model files, and restores
the old files if a step fails. Stop the local model before installing. The
pack check shows the signature status (unsigned, trusted, untrusted, invalid,
or unknown), the signing key ID, any signature detail, and the number of
retained previous generations. Create a local signing key with
`offgrid field-pack keygen KEYFILE`, keep up to five previous generations with
`update --keep-previous N`, and roll back to a chosen generation with
`rollback --generation N`. An unsigned pack is not signed by the OffGrid
release key and does not update the OffGrid Python code or built-in lessons.
See [FIELD_PACK.md](FIELD_PACK.md).

**Encrypted backup, restore, and move.** You can save Command Center state to
one passphrase-protected file and restore it on the same or another laptop.
The backup includes profile, learning progress, projects, guides, notes, My
manuals, drone plans, security events, fit card, and similar small state. It
**excludes secrets and large files**: hub access state, TLS keys, tokens,
cookies, session files, models, runtimes, downloads, library collections, and
hidden or secret-like files. You can inspect a backup, preview a restore with
conflicts listed, and then restore with explicit confirmation. A restore keeps
a rollback copy and needs replace permission to overwrite existing files. Keep
the passphrase separate from the backup file; it cannot be recovered. This is
not a full disk image and not a sync or merge tool.

The backup panel also tracks **changes since the last backup** by comparing a
bounded snapshot digest of small state, notes, manuals, guides, and projects;
it lists added, modified, and removed files. **Verify backup** checks the
container, manifest, sizes, and every file hash without restoring anything.
Change tracking is a convenience, not a guarantee that files are safe, and it
is limited by the snapshot entry cap. See [COMMAND_BACKUP.md](COMMAND_BACKUP.md).

Before a restore replaces local files, OffGrid writes one encrypted safety
backup under `.offgrid/command-center/backups/pre-restore-*.ocb`. If that
safety backup fails, the restore stops and no local file is replaced. When the
workspace has no backupable files, no safety backup is needed.

The backup panel can also save a **backup reminder and rotation** schedule in
`.offgrid/command-center/backup-schedule.json` (`/api/backup/schedule` and
`/api/backup/schedule/run`). It stores the folder, interval, and keep count, and
never stores the backup password; enter the password when you run a due backup.
Each run verifies the new backup before it updates the schedule or rotates old
files. If verification fails, the new file is removed and older backups stay.
Rotation removes only older files named `offgrid-backup-*.ocb` in that folder.
The schedule also records when each backup in that folder passed verification,
and the backup list shows the date or **Not verified yet**. Each backup row has
a **Verify** button that fills in that file path and verifies it with the
passphrase you enter. The schedule line warns when the newest backup has no
verification or its last verification is 30 days old or more. A successful
**Verify backup** on a file in the schedule folder updates that time. Tick
**Test restore after each scheduled backup (restore drill)** to run a restore
drill after the new backup passes verification; a failed drill removes the new
backup and reports the error, and the schedule line shows the latest drill
result. Old kept drill folders are removed with `offgrid command-backup
cleanup-drills`. The schedule file is encrypted while the private lock is
locked.

**Model health and repair.** `GET /api/model/health` checks the local engine
and model files on demand and names a bad or missing file. The page runs this
check only when you choose **Check model health**, not every time the System
view opens. **Repair bad file**
(`POST /api/model/repair`) needs the explicit **Allow one verified download**
tick, removes only the named broken model file, and runs the normal verified
provision path. It reuses healthy files and does not remove unrelated models.

**Private lock for notes and chats.** Under Local storage and privacy you can
set an optional password lock (`/api/lock/setup`, `/api/lock/unlock`,
`/api/lock/lock`, `/api/lock/disable`, and `/api/lock/status`). It encrypts
local notes, chat history, saved chat threads, drafts, undo state, trash, backup
metadata, the backup schedule, field packet presets, and the library note index
at rest, cancels
active chat replies when it locks, locks after the idle time you choose, can
lock when the page closes, and requires your password again after the Command
Center restarts. The lock panel and overlay show the last lock time and reason
(manual lock, idle timeout, page close, or restart). While locked, private
routes return HTTP 423 until you unlock.
There is **no password recovery**: if you forget the lock password, OffGrid
cannot unlock those files. A malformed or damaged lock file stays locked and
refuses private routes until you repair or replace it. Export, shared-chat writes, backup create, verify,
inspect, preview, restore, and schedule actions, coding routes, field pack
preview and install, field packet presets, and the Field kit stay blocked while
locked. Search still runs while locked, but it searches only public cards,
checklists, topics, and lessons and hides saved notes and imported manuals with
a clear notice. A field packet can still include cards and checklists while
locked, but saved notes and imported manual excerpts are refused until you
unlock. The `offgrid field-pack build/install` and `offgrid command-backup
create/restore` commands also refuse a locked workspace unless you add
`--allow-locked`; `field-pack install --dry-run` stays read-only.

**Masked support bundle.** **Export masked support bundle**
(`POST /api/support/bundle`) downloads one JSON file with model state, a quick
model health summary, readiness, storage summary, backup schedule, field
freshness, and lock status. The export does not hash the model file. Paths and
secrets are masked, and note, chat, and manual text are not included. Review it
before sharing.

## Follow-up reliability, privacy, and field tools

This release adds a set of local Command Center follow-ups:

- **Streaming chat, local sources, and saved answers.** `/api/model/chat/stream`
  returns a job that the page polls, shows partial words, and cancels with the
  existing Stop control. Matching notes, manuals, and field cards appear as
  bounded local sources with open links and **Save answer as note**.
- **Safety backup, schedule, and rotation.** Restore writes a pre-restore safety
  backup first and aborts if it fails. Backup reminders and rotation keep only
  `offgrid-backup-*.ocb` files and never store the password.
- **Private lock.** Optional no-recovery password lock encrypts private notes
  and chats at rest, with idle and page-close locking and HTTP 423 protection.
- **Model health and repair.** `/api/model/health` names a bad engine or model
  file, and `/api/model/repair` repairs only it after explicit download consent.
- **Field freshness and one-click Field kit.** `/api/field-mode` reports review
  age and stale warnings; `/api/field-mode/kit` builds a packet, optional
  backup, and phone pairing code together. Saved packet presets store item
  choices without note or manual text, and `/api/search` keeps a public-only
  mode while locked.
- **Masked support bundle.** `/api/support/bundle` exports masked status JSON
  without note, chat, or manual text.
- **Chat controls.** Stop a reply in the page, retry the last reply, or edit
the last user message and ask again. Edited or retried threads are saved with
`/api/chat/threads/replace`, and a memory meter shows saved messages and
characters (`/api/chat/history` and chat replies include `memory`). Stop
cancels the page request and posts `/api/model/chat/cancel` for the active
`request_id`, so the local provider stops waiting too. The visible thread is
saved without a stopped reply, so a late reply cannot appear after reload.
Retry and edit keep the saved thread until the new reply succeeds.
- **Model download jobs.** `/api/model/provision/start`, `/api/model/provision/status`,
  `/api/model/provision/cancel`, and `/api/model/provision/cleanup` run and
  manage background downloads with progress, cancel, and partial-file cleanup.
  A pre-download disk plan shows needed space, free space before and after, and
  resume bytes. Jobs show speed, ETA (`eta_seconds`, `speed_bps`), and resumed
  bytes, and stop with a `free disk space` message when the disk is too full.
- **System readiness.** `/api/system/readiness` returns a read-only checklist
  with pass, warning, and blocked items, masked paths and report text, plus a
  copy button in the page.
- **Local trash and undo.** `/api/trash`, `/api/trash/preview`,
  `/api/trash/restore`, `/api/trash/delete`, and `/api/trash/clear` keep up to
  25 deleted notes, manuals, and saved chats for 30 days in
  `.offgrid/command-center/trash.json` (owner-only on POSIX). Items show a text
  preview, expiry time, and an early warning before they expire, and expired
  items are removed automatically. Manual restore rebuilds an imported manual
  from a bounded saved text copy; notes and chats restore their saved content.
  Deleting a note, manual, or chat shows an Undo toast. Items that are too
  large or not saved cannot be restored, and emptying the trash cannot be
  undone.
- **Printable field packets.** `/api/field-mode/packet` builds escaped HTML,
  Markdown, and text packets from selected local cards, checklists, notes, and
  manual excerpts, with redaction and size limits. Packets include a numbered
  contents list with anchors, repeat the contents in the print area, and start
  each printed section on a new page.
- **Backup tracking and verification.** `/api/backup/status` compares the last
  recorded snapshot with current data, and `/api/backup/verify` checks a backup
  file end to end without restoring it. The **Test restore** button calls
  `/api/backup/drill`: it restores into a temporary folder, checks every file
  and the cleanup, and leaves the real workspace unchanged. Snapshot and restore-preview lists are
  capped with counts. Restore preview shows how many existing files would be
  replaced and how many new files would be added, and shows a mixed restore
  warning when both are present.
- **Local storage and privacy dashboard.** `/api/privacy` reports bounded local
  folder sizes and privacy notes without following links or including
  secret-looking files. Report paths are masked, the report can be copied as
  plain text, and `/api/privacy/cleanup` can remove partial downloads or expired
  trash after an explicit confirmation.
- **Note drafts, undo, and conflict warnings.** Unsaved note drafts are saved on
disk with `/api/library/notes/drafts` in
`.offgrid/command-center/note-drafts.json`, so a reload does not lose them; the
page offers Restore or Discard. Note edits include the note `version`, and
update requests with a stale `expected_version` return HTTP 409 instead of
overwriting newer text. Each successful update can be undone once with
`/api/library/notes/undo` (saved in `.offgrid/command-center/note-undo.json`).
- **Coding Git view.** `/api/coding/git` returns a bounded, redacted, read-only
  branch, status, commit, and optional diff view for the coding folder.
- **Installable Field page.** The phone hub serves `/phone/field/` with a web
  app manifest and service worker cache update for one-tap home-screen access.
  The computer serves a Field pairing page with a QR code, a Test pairing
  button, and install and HTTPS notes. The Field page shows an update notice
  when the cached version is behind the server. Follow
  [PHONE_FIELD_CHECKLIST.md](PHONE_FIELD_CHECKLIST.md) on a real iPhone and
  Android phone; automated checks cannot replace that manual test.
- **Split helper modules and one model status source.** New backend helpers
  live in `offgrid/control_trash.py`, `offgrid/control_readiness.py`,
  `offgrid/control_privacy.py`, `offgrid/control_packets.py`,
  `offgrid/control_packet_presets.py`, `offgrid/control_git.py`,
  `offgrid/control_drafts.py`,
  `offgrid/control_cleanup.py`, `offgrid/control_http.py`,
  `offgrid/control_route_policy.py`, `offgrid/private_state.py`,
  `offgrid/library_paths.py`, and `offgrid/model_status.py`. The HTTP server
  and handler live in `offgrid/control_http.py`; the route allow-lists and
  private-lock policy live together in `offgrid/control_route_policy.py`;
  `offgrid/control_center.py` stays the shared application layer. The page loads small local scripts in order
  (`control.js`, `control-chat.js`, `control-learn.js`, `control-field.js`, `control-hub.js`,
  `control-security.js` for local security checks and incident notes, `control-drones.js` for the drone
  fleet, agents, senses and AI auto-fly, `control-library.js`, `control-lock.js`, `control-coding.js`,
  and `control-init.js`).
- **Real-browser check and CI.** `node scripts/control_browser_check.mjs` (with
  `scripts/control_browser_fixture.py` and its local fake chat provider) uses an
  installed Chromium browser and Node built-ins to check main views, onboarding,
  search, chat Stop, disk-backed note drafts, note undo, delete Undo, trash
  preview and expiry, mixed backup preview, privacy cleanup, field packet
  contents, and a narrow viewport. The `control_browser` job in
  `.github/workflows/tests.yml` runs it with headless Chrome on Ubuntu. It needs
  Edge or Chrome on the test machine; it is not a replacement for testing on
  your own phone.
- **What changed.** The System view has a **What changed** button that reads the
  local `CHANGELOG.md` through `GET /api/whats-new` and shows it as plain text.
  The same view is available with `offgrid whats-new [--version V] [--limit N]
  [--json]`. It never uses the network or a model, and it reports a clear error
  when the changelog asset is missing. See [WHATS_NEW.md](WHATS_NEW.md).
- **Runtime and backup follow-ups.** `offgrid runtime download` verifies a
  required SHA-256 before extracting a runtime candidate, `offgrid runtime
  combined` updates the app and one or both runtimes as one reversible identity,
  and backup schedules can run a restore drill after each verified backup.
  Doctor and readiness report runtime update health, and the Security view has
  a confirmed **Rotate Studio key** action for `.offgrid/studio-key`.

## CLI commands

The main Command Center workflows also work without opening the browser:

```console
# Prove the embedded model and save a fit card (explicit download opt-in)
offgrid model-proof [--model KEY] [--allow-download] [--workspace DIR] [--json]

# Build, sign, update, roll back, check, list, or install an offline USB field pack
offgrid field-pack build OUT.zip --source APP --workspace WS \
  [--model NAME ...] [--library PATH ...] [--version LABEL] [--sign-key PATH] [--json]
offgrid field-pack sign PACK.zip --key PATH [--trust-key KEY_ID=PUBLIC_KEY_HEX] [--json]
offgrid field-pack verify PACK.zip [--require-signature] [--trust-key KEY_ID=PUBLIC_KEY_HEX] [--json]
offgrid field-pack describe PACK.zip [--json]
offgrid field-pack list DIR [--verify] [--json]
offgrid field-pack keygen KEYFILE [--force] [--json]
offgrid field-pack update PACK.zip --source APP [--sign-key PATH] [--allow-unsigned] [--no-previous] [--keep-previous COUNT] [--json]
offgrid field-pack rollback PACK.zip [--generation N] [--require-signature] [--trust-key KEY_ID=PUBLIC_KEY_HEX] [--json]
offgrid field-pack install PACK.zip --app APP --workspace WS --yes [--allow-locked]

# Encrypted backup, inspect, preview, restore, and restore drill
offgrid command-backup create BACKUP.ogcb --workspace WS
offgrid command-backup inspect BACKUP.ogcb
offgrid command-backup preview BACKUP.ogcb --workspace NEW_WS [--replace]
offgrid command-backup drill BACKUP.ogcb --workspace WS [--keep]
offgrid command-backup cleanup-drills [--temp-root DIR] [--max-age-days N] [--keep-drills N] [--workspace WS] [--json]
offgrid command-backup restore BACKUP.ogcb --workspace NEW_WS --replace --yes [--allow-locked]

# Check, install or roll back a private runtime (see [docs/RUNTIME_UPDATE.md](RUNTIME_UPDATE.md))
offgrid runtime status [KIND] --workspace WS [--json]
offgrid runtime check KIND CANDIDATE [--json]
offgrid runtime install KIND CANDIDATE --apply [--json]
offgrid runtime rollback KIND [--json]
offgrid runtime download KIND URL --sha256 HEX --destination DIR --version VERSION [--archive-name NAME] [--platform KEY] [--apply] [--json]
offgrid runtime combined APP_CANDIDATE [--runtime KIND=CANDIDATE] [--apply] [--dry-run] [--json]

# Show recent changes from the local CHANGELOG.md
offgrid whats-new [--version VERSION] [--limit N] [--json]

# Offline safety and hidden-instruction checks
offgrid safety-eval [--json] [--endpoint http://127.0.0.1:8080/v1 --model NAME]

# My manuals on the command line
offgrid library import FILE --title "Field manual"
offgrid library manuals
offgrid library manual-search "water filter"
offgrid library manual-read ID [--offset 1 --limit 50]
offgrid library manual-remove ID --yes
```

`field-pack build/install` and `command-backup create/restore` refuse a workspace
whose Command Center private lock is locked. Add `--allow-locked` only when you
understand that private files are encrypted and should stay that way. The
read-only `--dry-run`, `inspect`, and `preview` actions stay available.

`command-backup` never accepts a passphrase as a normal argument (it would
leak into shell history). Use the interactive hidden prompt, a private
one-line `--passphrase-file PATH`, or `--passphrase-env NAME`. Restore changes
files, so it needs `--yes` in a non-interactive shell. The standalone suite is
also available as `python -m offgrid.safety_suite`.

## Local API and smoke checks

The page uses local loopback JSON endpoints, including `/api/chat/threads`,
`/api/search`, `/api/learning/practice`, `/api/learning/topic/update`,
`/api/library/notes/delete`, `/api/library/manuals/import-batch`,
`/api/coding/rename`, `/api/coding/delete`, `/api/model/remove`, and
`/api/system`. For a repeatable offline check of the follow-up endpoints, run:

```console
python3 scripts/control_followups_smoke.py
```

It creates a temporary workspace, starts a local loopback server without a
model or network download, and prints `CONTROL_FOLLOWUPS_SMOKE_OK` on success.
It needs only Python's standard library. Automated DOM checks run with
`node tests/control_field_commands.mjs offgrid/web/control` (the script reads
all local control scripts in `index.html` order); the real-browser check runs
with `node scripts/control_browser_check.mjs`. Manually check view links,
keyboard focus, print styles, and mobile layout in a browser.

## Privacy and security

- The server listens on loopback only and checks same-origin requests.
- OffGrid uses no cloud account, telemetry or remote model service. The
  optional loopback local-model endpoint mode stays on loopback and is off by
  default.
- State is stored privately with owner-only permissions where the operating
  system supports them, and secret values are redacted from reports and logs.
- The Command Center does not expose tokens, keys, or saved credentials to the
  page, and it never places secrets in URLs.
- Model provisioning, model proof downloads, field pack installs, coding
  applies, security actions, AI security fix runs, backup restores, and real
  drone execution require explicit confirmation.
- Trusted LAN peer use is off by default. No peer is contacted until you turn
  it on, and then only a private-LAN peer from your fleet registry is used.
- Loopback local-model endpoint use is off by default. No external model server
  is contacted until you turn it on, and it must be on this computer at
  `127.0.0.1`, `localhost` or `::1` with no credentials.
- Imported manuals stay in your workspace library and are never uploaded.
- Backup files are encrypted; keep the passphrase separate. Excluded secrets
  are not backed up or restored.

## Where state is kept

Everything is inside the chosen workspace or app folder:

| Path | Contents |
| --- | --- |
| `.offgrid/command-center/profile.json` | measured hardware, system limits, preferences |
| `.offgrid/command-center/learning.json` | learning profile, projects, custom topics, progress, active lesson |
| `.offgrid/command-center/security-events.json` | private incident log |
| `.offgrid/command-center/security-actions.jsonl` | redacted security action audit log |
| `.offgrid/command-center/security-undos/` | private undo snapshots for security actions (may hold previous workspace file text; not backed up) |
| `.offgrid/command-center/security-autofix.json` | last redacted AI security fix report and manual steps |
| `.offgrid/command-center/security-autofix-history.json` | bounded redacted history of recent AI security fix runs |
| `.offgrid/command-center/activity-log.json` | bounded redacted local activity log (newest 50 events; backup, verify, security actions, AI fix runs, lock, field review; stays local and is not backed up) |
| `.offgrid/command-center/drones.json` | drone registry and planned missions |
| `.offgrid/command-center/drone-agents.json` | drone agent profiles, bounded memory journal (pin and review flags), hails, senses, and suggestions |
| `.offgrid/command-center/drone-watches.json` | state-sense watch rules and recent watch alerts for each drone |
| `.offgrid/command-center/drone-swarms.json` | drone swarms, member mission links, member states, and recent swarm messages |
| `.offgrid/command-center/hub-personas.json` | hub-hosted agent personas with memory, hails, and failover history |
| `.offgrid/command-center/drone-log.jsonl` | bounded mission and simulation log |
| `.offgrid/command-center/model-proof.json` | latest model proof and fit card |
| `.offgrid/command-center/guard-events.jsonl` | bounded live resource guard events |
| `.offgrid/command-center/peer-settings.json` | trusted LAN peer opt-in and mode; loopback local-model endpoint opt-in, URL and model |
| `.offgrid/command-center/coding-workbench.json` | pending change, undo history, recent coding runs |
| `.offgrid/command-center/trash.json` | deleted notes, manuals, and chats kept for 30 days |
| `.offgrid/command-center/note-drafts.json` | disk-backed unsaved note drafts |
| `.offgrid/command-center/note-undo.json` | one-step undo records for recent note edits |
| `.offgrid/command-center/llama.log` | embedded engine log when it runs |
| `.offgrid/command-center/models/` | private model storage when the app folder is read-only |
| `.offgrid/command-center/runtime-root/` | private runtime storage when needed |
| `.offgrid/guides/` | saved build guides and progress sidecars |
| `projects/` | coding projects and files |
| `<library>/notes/` | short notes saved from the Library section |
| `<library>/manuals/` | imported My manuals originals, extracted text, and index |

Model files and engine files can also live in the normal `models/` and
`runtime/llama/` folders of the OffGrid application folder. Field pack backups
stay beside the app folder (up to three), unless you choose another private
folder. Command Center backup files go wherever you save them.

## Real hardware and phone proof

Automated tests on Linux and Windows use fake runtimes, providers, browsers,
and openers for most new features, and the POSIX-only Termux shell tests run
on the Ubuntu test job. Fake tests do not prove a real engine, a real Android
phone, or real sensors. Run `offgrid model-proof` on each laptop type you use,
and follow [REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md) on one real Android
phone. The phone checklist covers pairing and revoke, signed update and
rollback, TLS, local voice, battery pause/resume, and backup/restore. It
stores no keys, tokens, or personal notes in this repository.

## Troubleshooting

- **The page does not open:** check the local address printed by
  `offgrid command`. Only open the loopback address on this computer.
- **The model does not start:** open **System & Model**, provision the model if
  needed, and check that your system limits allow the selected model size.
  The runtime log is `.offgrid/command-center/llama.log`.
- **Model proof says `unverified`:** the model or engine is not installed and
  download permission was not given. Run the proof again with download allowed,
  or provision the model first.
- **Model proof says `not_proven` or `does_not_fit`:** read the card advice and
  the engine log. Try a smaller model, free disk space, or raise a limit only
  if the laptop has memory to spare.
- **The live guard stopped the model:** read `.offgrid/command-center/guard-events.jsonl`.
  Close other programs, free disk space, or pick a smaller model. The guard
  stops the model when memory or disk use crosses your saved limit.
- **Heavy model work is paused:** the battery is low or the laptop is hot.
  Plug in power or let it cool, then try again. With no usable reading, the
  pause rule does not block work.
- **Lessons do not use AI:** start the embedded model, or keep using the
  offline lesson bank. Lessons are still saved and graded without a model.
- **Manual import fails:** check the file type and use a regular local file
  (not a symlink). PDF import needs `pdftotext` installed locally; convert to
  text or install that tool if needed. Very large or unsafe archive files are
  refused.
- **Field speech is not available:** no local text-to-speech engine was found.
  The cards and checklists still work as text. OffGrid does not fall back to a
  cloud voice.
- **Coding workbench says it needs a model:** start the embedded model first,
  or enable a trusted LAN peer or the loopback local-model endpoint in
  **System & Model**. Apply and Undo need confirmation. If a preview is stale,
  propose the change again.
- **A field pack install fails:** verify the pack first, check that the target
  model is stopped and the platform matches, and check free disk space. If a
  step fails, the installer puts back the previous engine and model files.
  Field packs do not update OffGrid code or built-in lessons.
- **Backup restore refuses:** the passphrase is wrong, the file is damaged, or
  existing files conflict. Run preview first and use replace only when you mean
  to overwrite existing files. The passphrase cannot be recovered.
- **Trusted LAN peer is not used:** peer use is off by default. Turn it on in
  **System & Model**, choose a private-LAN peer from the fleet registry, and
  check that the peer is reachable. With peer use off, embedded mode is used
  and no peer is contacted. If the loopback local-model endpoint is on, it
  takes priority over the LAN peer.
- **Loopback local-model endpoint fails or is ignored:** check that the URL
  uses `http` or `https`, has host `127.0.0.1`, `localhost` or `::1`, ends in
  `/v1`, and has no credentials, query or fragment. Check that the model name
  matches a model already on this computer and that its server is running on
  loopback. There is no fallback to embedded, LAN peer or cloud when this mode
  is on; the card shows the error. Embedded model proof and the guard do not
  test or watch this external server.
- **Drone live telemetry is refused:** use a private-LAN or loopback JSON
  bridge URL with no username, password, query, or public address. This feature
  only reads data; it never sends flight commands.
- **Security action is unavailable:** tightening permissions is supported on
  POSIX and on Windows, where OffGrid sets an owner-only ACL with Windows
  security APIs. Key rotation clears the local hub access store and keeps an
  undo copy. Firewall guidance is text-only and never changes your firewall.
- **A download or drone action is blocked:** downloads must be explicit and
  pinned; drone endpoints must be private LAN addresses and real flight needs
  an adapter plus confirmation.
- **State looks wrong after a crash:** state files are written atomically.
  Damaged learning or drone data is backed up with a `.corrupt` suffix and the
  app starts with fresh state for that section. A damaged
  `profile.json` reports an error instead of being replaced; remove it to make
  a new profile and run first-start setup again, or restore a backup. A
  damaged security event log is reported and left untouched. You can reset
  learning progress or delete learning data from the page; export learning
  data first if you want a copy.

## Limits, honestly

- The Command Center is a local convenience and learning tool. It is not a
  professional security scanner, medical or legal adviser, certified trade
  instructor, or certified drone controller.
- Model answers can be wrong. Check important facts, especially for safety,
  health, electrical, mechanical, and legal decisions. Use qualified help for
  real work.
- The model proof measures one short run on this laptop; speed and memory use
  can change with other programs and model choice. Automated tests use fakes.
- The live resource guard watches the model process and managed folders only.
  It is a safety aid, not a replacement for OS controls, and it does not scan
  the whole workspace.
- Security checks report what they checked and what they could not check.
  They cannot promise that a machine is secure. Guided security actions cover
  only the listed local items; permission fixes cover the listed private paths
  on POSIX and Windows, key rotation clears local hub access, and firewall
  guidance changes nothing.
- The safety suite is a fixed set of adversarial cases, not a complete
  security review or a guarantee that every generated lesson is safe.
- Real drone hardware needs a separate adapter and explicit confirmation; this
  project ships the planner, preflight, simulator, and read-only JSON telemetry
  reader only. It does not send arm, takeoff, or mission commands and has no
  MAVLink parser. Check local laws and the aircraft before flight.
- My manuals copies local files into your workspace library. PDF import needs
  a local extractor. Citations point to your own files; they do not make an
  imported document correct or safe to follow.
- Field mode cards are general emergency guidance, not medical or
  professional advice. Local speech works only when a local engine is
  installed, and the low-power pause depends on readings the OS provides.
- Note drafts are stored locally on disk in `.offgrid/command-center/note-drafts.json`
  (not encrypted), so they survive reloads on this computer. Save the note to
  keep it as a real note. Note undo keeps one step per recent update. Trash
  keeps at most 25 small items for 30 days, manual restore uses a bounded text
  snapshot, and emptying the trash cannot be undone. The storage dashboard
  skips links and secret-looking names, masks private paths in its report, and
  is not a full disk audit. Cleanup removes only partial downloads and expired
  trash.
- The Git view is read-only and redacted but bounded; it does not replace Git
  review or test your changes. Field packets and phone Field install depend on
  selected local data and on what the browser and phone allow.
- The trusted LAN peer is optional and off by default. It uses only existing
  private-LAN fleet peers; it does not make a slow laptop faster without a
  reachable peer and never replaces the embedded model.
- The loopback local-model endpoint is optional, off by default and external.
  It accepts loopback hosts only and sends requests only when enabled; it does
  not start, stop, download, prove or guard the external server. That server
  can use RAM, GPU and disk outside OffGrid's limits, so watch its use yourself.
- A field pack is not signed by the OffGrid release key. Its manifest shows
  the files match what the builder wrote. A field pack does not update the
  OffGrid Python code or built-in lessons.
- Backup covers small Command Center state only, not models, runtimes, or
  library collections. It is not a sync tool and has not had an independent
  security audit. Use a long, unique passphrase and keep it separate.
- Offline lessons are shorter and fixed. AI-generated lessons are richer, but
  need the embedded model to be provisioned and started. Canceling an AI lesson
  request only stops waiting in the page; if the embedded model was started,
  it may keep loading until it finishes or is stopped.
- Saved chat threads, notes, tags, and search results stay in the local
  workspace. They are not encrypted by the Command Center and are not synced
  between computers. Use the encrypted backup for small state and keep the
  backup passphrase separate.
- File tree create, rename, and delete actions require confirmation and stay
  inside the allowed workspace. Removing a model only removes a downloaded,
  stopped model; it does not remove profiles, lessons, notes, or manuals.
- Drone mission reports are local snapshots of plans and readings, not flight
  logs or proof of airworthiness. Live telemetry remains read-only and must
  come from a private-LAN or loopback bridge.
- Phone hub checks on a real Android phone and the Field pairing, install,
  offline reload, and update notice checks on a real iPhone and Android phone
  are manual. Linux automated tests cover the POSIX shell paths, and Windows
  skips them. See [REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md) and
  [PHONE_FIELD_CHECKLIST.md](PHONE_FIELD_CHECKLIST.md).
