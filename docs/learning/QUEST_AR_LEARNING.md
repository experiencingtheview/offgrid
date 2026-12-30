# Quest AR learning: passthrough highlights, tabletop twin, grab-to-fly, pinch-zoom, comfort levels and failsafes

Status box for this guide (30 December 2026):

- **Shipped in OffGrid:** the phone web AR field view (`offgrid/ar.py` and
  `offgrid/web/phone/ar.js`). It draws a read-only network HUD over a live
  camera or a camera snapshot. Labels sit in fixed HUD slots. Live camera needs
  a secure page; a snapshot works over the local HTTP page. Physical direction
  is not known, there is no compass, GPS bearing, depth or 3D placement, and
  the view writes nothing to a device.
- **Partial:** the HUD shows real local device readings and lets you open
  diagnostics, but it is not spatial AR and has no headset support.
- **Roadmap - not shipped:** every Quest feature named in this guide:
  passthrough highlights, tabletop twin, grab-to-fly, pinch-zoom, comfort
  levels and XR failsafes. There is no Quest, Meta, Unity, Unreal or OpenXR
  app in OffGrid. Do not look for a Quest download or a VR button.

This guide teaches the design, the safety thinking and the acceptance gates
for a future OffGrid Quest learning mode. It never calls a plan a shipped
feature.

## Who this is for and what you can do after

For a person who wants to learn mixed reality (MR) and headset AR for
practical field skills, and for a builder who wants to add a safe learning
layer later. After this guide you can:

- Explain passthrough, spatial anchors and the difference from the phone HUD.
- Design a tabletop twin and pinch-zoom map that does not make false location
  claims.
- Describe grab-to-fly honestly: a UI idea, not drone control.
- Pick comfort settings that reduce motion sickness.
- List the failsafes a headset learning app must have.
- State what OffGrid ships today and what is only planned.

## Key terms in plain words

- **Passthrough (video see-through)**: the headset cameras show the real room
  on the display, with computer graphics drawn on top.
- **Mixed reality (MR)**: graphics that are anchored to the real room instead
  of a fully virtual world.
- **Spatial anchor**: a saved point in the room or on a table that the headset
  uses to keep a virtual object in the same place.
- **Passthrough highlight**: a glow, outline or label drawn on a real object,
  such as a device or a map point.
- **Tabletop twin**: a scaled 3D copy of a place, building or device drawn on a
  real table, with markers on it.
- **Grab-to-fly**: picking up a drone marker or tabletop drone model with the
  hand and dropping it at a map point to set a destination. It is only a UI
  plan. It must never be a flight command path in OffGrid.
- **Pinch-zoom**: two-finger scale and move of the tabletop twin.
- **Comfort level**: a setting or rating for how much smooth motion a person
  can handle. Meta rates experiences by comfort; OffGrid would default to the
  lowest motion.
- **Failsafe**: a safe default when something goes wrong, such as a lost
  controller, a lost boundary, a crash or a low battery.

## Beginner path (Level 0 and Level 1)

### Level 0: try the real OffGrid AR field view

1. Start OffGrid Studio or the phone server and pair a phone on the same local
   network.
2. Open the phone page and tap **AR field**, or open `/phone/ar/` on the
   phone while the phone server runs.
3. Choose **Take snapshot** or **Start camera**. A live camera needs the local
   secure HTTPS view; a snapshot works over plain local HTTP.
4. Read the labels around the screen. Each label is a slot in a fixed HUD,
   not a pin on a real object. Tap one to open its full diagnostics.
5. Read the page message: "Physical direction is not known." This is the key
   limit. The view is a network health HUD over a camera image, not spatial AR.
6. Open **All** to see the list of components: this computer's CPU, memory,
   storage, graphics, network and platform, plus configured local devices and
   their readings.
7. Stop the camera when you finish. The page stops the camera when you switch
   away or close it.

### Level 1: learn the MR ideas on paper

1. **Passthrough highlight.** Imagine the headset draws a soft glowing outline
   around a real solar controller and a label "battery 82%". Ask: where does
   the number come from? It must come from a real local reading, with a time
   stamp. If the reading is old or unknown, the highlight must say so, not
   glow green.
2. **Tabletop twin.** Pick one room or one small property. Draw a rectangle on
   paper to represent a real table. Sketch walls, doors, a water tank and a
   panel. Add markers. Write the scale (for example 1:50) and the compass
   direction. A twin without a scale and a direction can mislead a learner.
3. **Pinch-zoom.** Practice on a phone map: two fingers scale and move the
   model. With a headset, the same gesture should have limits, snap back to a
   safe view and never make the room feel like it is moving fast.
4. **Grab-to-fly.** On paper, move a drone cut-out from "home" to a waypoint.
   Ask: what would this do in the real app? The honest answer for OffGrid is:
   at most set a local plan waypoint in a simulator, never send a command to
   real hardware. OffGrid never arms, takes off or uploads a mission from the
   Command Center. A headset would not change that.
5. **Comfort levels.** Learn three habits: start seated, keep sessions short
   (10 to 15 minutes at first), and stop at the first sign of nausea, eye
   strain or headache. Choose snap-turn over smooth-turn and avoid smooth
   lateral motion in a learning app.
6. **Failsafes.** On paper, list what happens when the controller dies, the
   headset battery is low, the boundary is crossed, or the app crashes. A
   learning app must pause, hide moving graphics, save progress locally and
   show a plain "take the headset off" instruction.

## Experienced skip-ahead (Level 2 and Level 3)

### Level 2: design rules for an honest learning layer

- **Truthful overlay.** Every highlight has: source, time stamp, age state
  (fresh/stale/unknown), and a plain text fallback in the HUD list. Never let
  a headset overlay imply a real device was found in the room by direction
  when the data is only from a registry.
- **Anchoring limits.** Room scanning and anchors drift over time and fail in
  poor light, on glossy or blank walls, and in large rooms. Show a
  "re-align" step. Mark workspace boundaries.
- **Privacy of the room.** Passthrough cameras, room meshes and hand tracking
  are sensitive. Prefer on-device processing, ask before saving any room scan,
  and delete scans after the lesson. OffGrid has no Quest app, so it collects
  no headset data today.
- **Learning loop.** Use the existing Learning Center shape: hook, three
  objectives, one concept per step with active recall, a hands-on field task,
  teach-back, payoff, two spaced-review prompts and a next step. In MR, a
  recall step can be "tap the device whose battery is stale" on the tabletop
  twin, with a plain list alternative for people who cannot use a headset.
- **Motion budget.** Default to: static tabletop, no smooth locomotion,
  snap-turn only, no forced camera shake, no first-person roller-coaster
  moves, and a comfort rating displayed before a lesson starts.

### Level 3: safety case and acceptance gates

Write a one-page safety case for a Quest learning feature before any code:

1. **Hazard list.** Falls and tripping in the room, collision with people or
   pets, nausea and eye strain, battery overheating, camera privacy, wrong
   information shown as fact, accidental control of a real drone.
2. **Controls.** Clear play space, seated default, short sessions, pause and
   quit gesture, boundary with passthrough fade, low-battery and thermal
   warnings, no command path to hardware, honest stale data labels, on-device
   room data and delete controls.
3. **Test gates.** No feature ships until: comfort default is lowest motion;
   controller loss shows a plain stop screen; app crash recovers local
   progress; a real room test passes with a seated beginner; and a security
   review confirms no flight or device command is reachable from the headset.
4. **Teach-back.** Explain to a non-XR teammate why grab-to-fly must be a UI
   gesture only, and how the app says "unknown" instead of glowing green.

## Recall check (answers below)

1. What does the current OffGrid AR field view show, and what is its biggest
   limit?
2. What is a tabletop twin?
3. Why must a passthrough highlight show a time stamp and an age state?
4. What should grab-to-fly do in OffGrid?
5. Which three comfort defaults should a learning lesson use?

**Answers**

1. A read-only network HUD over a camera image or snapshot, built from this
   computer and configured local devices. It does not know physical direction
   or place labels in the room.
2. A scaled 3D model of a real place drawn on a real table, with markers and a
   known scale and orientation.
3. So the learner can tell a current reading from an old or missing one. Old
   or unknown data must not look healthy.
4. At most set a local plan waypoint in the simulator; never send a flight
   command. OffGrid does not control drones.
5. Seated start, short sessions, and snap-turn or low-motion defaults with an
   easy stop.

## Field task

1. Run the real phone AR field view once and take one snapshot.
2. Draw a tabletop twin of one room on paper, with scale, north arrow, three
   markers and a legend.
3. Write a 10-line safety card for a seated 10-minute MR lesson: play space,
   boundary, pause gesture, battery check, stop signs and what to do if
   someone feels sick.
4. List three things the current OffGrid AR view does not do.

## Teach-back

In one minute, explain to a partner what passthrough is, what a tabletop twin
is, why grab-to-fly is a plan only in OffGrid, and one comfort rule you will
always use.

## Spaced-review prompts

1. In two days: name three limits of passthrough room anchoring.
2. In seven days: list the five failsafes a headset learning app needs.

## Common mistakes

- Calling the phone HUD "spatial AR". It is a fixed-slot network HUD.
- Promising a Quest app that OffGrid has not built.
- Showing stale device data as healthy green.
- Adding smooth locomotion to a learning lesson.
- Letting a hand gesture send a flight command.
- Saving room scans or camera frames without consent.
- Using a headset for long sessions without breaks.

## Safety block

- **Hazard.** In a headset you cannot see the real room well. Falls, tripping
  and collisions with people or pets are real. Motion sickness, eye strain and
  headache can start quickly. Lithium batteries can overheat. Passthrough
  cameras and room scans capture private spaces and people. A learning overlay
  can show a wrong fact or imply control of a real device.
- **Recognize.** Nausea, sweating, dizziness, eye strain or headache; a
  boundary you cannot see clearly; pets or children in the room; a hot or
  swelling headset or battery; low battery; a lost controller; a graphic that
  drifts away from the table; data with no time stamp or marked "unknown".
- **Procedure.** Play seated first, clear the play space, set the boundary,
  keep sessions short, use snap-turn and low motion, take breaks, stop and
  remove the headset at the first bad feeling, keep the headset cool and on a
  hard surface while charging, and never point a headset camera at people or
  private rooms without consent. Use the plain list view rather than a
  headset when a learner prefers it.
- **Stop line.** Stop at once and take the headset off if you feel sick,
  dizzy or in pain, if the boundary fades or the controller is lost, if
  someone enters the play space, or if the headset or battery is hot, swollen
  or smoking. Move away from a hot or smoking battery and call local emergency
  services for fire; do not touch a swollen or burning lithium battery. Call
  local emergency services for any injury. OffGrid never sends a drone or
  device command from AR; do not add one.

## Privacy line

Passthrough cameras, hand tracking, room scans and eye tracking are some of
the most private data a person can produce. OffGrid has no Quest app and
collects none of it. The shipped phone AR field view is read-only and stays on
the local network; tokens and device secrets are never sent to the page. If a
Quest layer is built later, room scans must stay on the device, be deleted on
request, and require explicit consent before any recording or upload.

## Not built yet: roadmap notes

All of the following are plans only. None exists in OffGrid today.

| Feature | Planned behavior | Gate before build |
| --- | --- | --- |
| Quest AR app | Seated learning app with passthrough highlights from local OffGrid readings | Real headset test, on-device data only, no command path |
| Passthrough highlights | Outline or label on a device or map point with source, time and stale state | Stale and unknown states proven; text list fallback |
| Tabletop twin | Scaled 3D model of a site with markers and compass | Scale and orientation shown; drift re-align step |
| Grab-to-fly | Move a drone marker to set a local simulator plan waypoint | Never sends a flight command; legal and safety review |
| Pinch-zoom | Two-hand scale and move of the twin with limits | Comfort test; snap-back; no fast zoom |
| Comfort levels | Lowest-motion default, comfort rating shown before lessons | Seated beginner test passes |
| XR failsafes | Boundary fade, pause, controller-loss screen, crash recovery, battery and thermal warnings | Failure-injection tests on real headset |

## Sources (offline metadata; checked 2026-12-30, review 2027-06-30)

- Meta, *Horizon developer documentation*, https://developers.meta.com/horizon/.
  Starting point for Quest development, mixed reality, passthrough, anchors
  and comfort guidance. Check the current page for supported headsets, sdk
  versions and comfort ratings.
- Khronos Group, *OpenXR specification and registry*,
  https://registry.khronos.org/OpenXR/. Open standard for XR runtime access,
  including passthrough extensions.
- W3C, *WebXR Device API*, https://www.w3.org/TR/webxr/. Web standard for XR
  views in a browser; useful for a low-install fallback.
- OffGrid docs: [CONTROL_CENTER.md](../CONTROL_CENTER.md) (Drones area and
  read-only rules). OffGrid source: `offgrid/ar.py`,
  `offgrid/web/phone/ar.js`, `tests/test_ar.py`. The phone HUD message
  "Physical direction is not known" is the shipped limit.
- Drone rules: see [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md). OffGrid does
  not control drones from the phone or a headset.
