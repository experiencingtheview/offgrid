# Drone 3D scan, photogrammetry and change detection

Status box for this guide (30 December 2026):

- **Shipped in OffGrid:** a local drone fleet planner (`offgrid/drone_center.py`)
  that can tag a mission with the allowed payload label `mapping`, set a
  geofence centre and radius, plan waypoints up to 50 points, set altitude
  between 1 and 120 m, speed between 0.5 and 25 m/s, mission distance up to
  5000 m, and run preflight checks (battery reserve 20 percent, link, at least
  6 GPS satellites, home point, failsafe confirmation). Execution is a local
  simulator or dry run unless a caller passes a hardware adapter and confirms.
  A read-only telemetry snapshot reader exists for a local JSON bridge.
- **Partial:** `mapping` is only a payload label. OffGrid takes no photos,
  stores no flight images, runs no reconstruction and produces no 3D model.
- **Roadmap - not shipped:** drone 3D scan, photogrammetry, point cloud, mesh,
  orthophoto, digital elevation model, volume measurement, change detection
  and image comparison. None exists in OffGrid. Elsewhere OffGrid stores a
  photo hash and states plainly that it does not analyze images.

The practical workflow below uses separate tools, mainly OpenDroneMap and
WebODM (open-source photogrammetry), on your own computer. This is educational
content, not a certified survey, engineering or legal service.

## Who this is for and what you can do after

For a person who wants to map a field, roof, yard, garden, trail, soil pile or
building site from drone photos. After this guide you can:

- Plan a legal, safe photo mission with enough overlap and control points.
- Run a local photogrammetry job and read its products: point cloud, mesh,
  orthophoto, elevation model.
- Do an honest change comparison between two dates and state its limits.
- Keep scans local and respect neighbours, people and private property.
- Tell exactly where OffGrid's drone planner ends and where roadmap starts.

## Key terms in plain words

- **Photogrammetry**: building a 3D model and measurements from many
  overlapping photos taken from different angles.
- **Overlap**: how much one photo shares with the next. Front overlap is along
  the flight line; side overlap is between lines. Too little overlap gives
  holes and warped shapes.
- **Ground control point (GCP)**: a marked point on the ground with a known
  position that ties the model to the real world and shows error.
- **Sparse and dense point cloud**: a first set of matched points, then a much
  denser set of 3D points that describes surfaces.
- **Mesh**: triangles joining points to make a continuous surface.
- **Orthophoto**: a flat, corrected aerial image that you can measure on.
- **DSM / DTM**: a surface model including tops of plants and roofs (DSM), and
  a bare-ground model (DTM) with surface objects removed.
- **Change detection**: comparing two models or images of the same place taken
  at different times to find what moved, grew, was built or was removed.
- **Simulator / dry run**: OffGrid's local test mode. No real drone is
  contacted.

## Beginner path (Level 0 and Level 1)

### Level 0: the first safe decision

1. Ask the three first questions: **Is this flight legal? Is it safe? Is this
   place private?** Mapping for work, pay or research needs Part 107. Hobby
   mapping can fit the recreational exception only if every condition is met.
   Read [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md) first.
2. Pick a small test subject with no people, no roads and no private homes in
   view: a garden bed, a soil pile or a shed roof you own.
3. Plan a short flight at a low legal height in Class G, inside visual line of
   sight, with the sun behind the camera and little wind.
4. Before any real flight, open OffGrid's Drones view and plan a simulator
   mission with the `mapping` payload, a geofence around the subject and a
   battery reserve. Preflight must pass on the simulator first.
5. Practice the photo plan on the ground: take 20 overlapping photos of a
   flower bed with a phone camera. Look at them on the computer. Do they
   overlap clearly? Are they sharp? This is the cheapest photogrammetry
   lesson.

### Level 1: plan and capture a small real scan

1. **Permission and privacy.** Ask every landowner in the frame. Keep people,
   faces, licence plates and neighbours' backyards out of the photos. Check
   local privacy law.
2. **Choose the area and resolution.** Smaller area means fewer photos and
   shorter flights. Decide the smallest area that answers your question, with
   a margin on each side.
3. **Set overlap and height.** Use the overlap and height guidance in the
   OpenDroneMap documentation for your version. A common starting point for
   careful work is high front and side overlap and a regular grid; do not
   guess - check the current guide. Lower height means finer detail and more
   photos.
4. **Set the camera.** Lock focus and exposure if your drone allows it. Use
   the same settings for both dates of a change comparison. Shoot RAW or
   high-quality JPEG as your processing guide recommends.
5. **Add control.** If you need real measurements, place ground control
   points with known positions (for example measured with a survey tool) and
   record their coordinates. Without control, treat measurements as relative
   and rough.
6. **Fly the plan legally and safely.** Use VLOS, respect the geofence, keep
   the battery reserve, watch wind, people and manned aircraft. Stop if anyone
   approaches or an aircraft comes near.
7. **Bring the photos home.** Copy the card into a dated local folder, for
   example `scans/2026-12-30-yard/photos/`, and keep an untouched copy. Do not
   upload to a cloud service.
8. **Run a local photogrammetry job.** Install WebODM or OpenDroneMap from
   its official documentation. Create a project, add the photos, choose the
   default preset, and run. Read the job log; if it fails, fix photo overlap
   or lighting before changing settings at random.
9. **Read the products honestly.** Open the orthophoto, elevation model and 3D
   view. Look for holes, bendy edges and floating parts. Compare with what you
   can see on the ground. Check reported error if you added control points.
10. **Store a short report.** Write the date, place, weather, drone and camera
    settings, number of photos, tool version, overlap, control method and
    known limits.

## Experienced skip-ahead (Level 2 and Level 3)

### Level 2: measurement and quality

- **Accuracy comes from control and geometry, not from a pretty mesh.** Use
  ground control points or check points, record residuals, and report the
  error in plain numbers. Never present a model as a certified survey unless a
  licensed surveyor does the work.
- **Lighting and surfaces.** Glossy roofs, water, moving leaves, shadows and
  plain white walls break photo matching. Fly on overcast, calm days, or at
  the same time of day for repeat scans. Use more overlap and cross-grid
  lines for tall or complex objects.
- **Processing cost.** Photogrammetry is heavy on CPU, RAM and disk. Use a
  desktop or laptop that meets the OpenDroneMap documentation's requirements,
  run one job at a time, and keep room for the photos and outputs. OffGrid's
  Command Center is not a photogrammetry engine.
- **Change detection basics.** Use the same camera settings, similar sun angle
  and season, the same control points and the same processing preset. Align
  both models on control points or fixed objects. Compare orthophotos, and
  compare elevation models with a stated error band. A height difference
  smaller than your error is not a change you can claim.
- **What change detection can see.** Piles grew or shrank, a fence was added,
  a roof panel was replaced, vegetation was cleared, a path was cut. What it
  cannot do alone: prove structural safety, identify a person, or settle a
  boundary dispute.

### Level 3: a repeatable local scan workflow and a report

- Keep a local folder per site and date, with photos, control file, tool
  version, outputs and a text report. Hash or date the folders so you can pair
  dates.
- Write a two-page change report: question, dates, method, quality checks,
  measured differences, an error band, pictures side by side and a plain
  "what this does not prove" section.
- Teach back the five limits: photo overlap, control, lighting, error band and
  legal/privacy scope.
- Never publish a scan of someone else's land or a person's location without
  permission. Delete faces and neighbours before sharing anything.

## Recall check (answers below)

1. Name three inputs besides photos that make a scan more accurate.
2. Why does a change comparison need similar lighting and the same processing
   preset?
3. Is a height difference of 3 cm with 2 cm error a proven change?
4. Does OffGrid analyze drone photos or produce a 3D model?
5. What legal rule applies to a paid mapping flight?

**Answers**

1. Ground control or check points, good overlap and a regular flight grid,
   and photo sharpness or camera settings.
2. To reduce false differences from shadows, colour and reconstruction
   changes.
3. No. The difference is close to the error; state it as uncertain and gather
   better control or data.
4. No. Both are roadmap items only; `mapping` is only a payload label in the
   planner.
5. Part 107, with a remote pilot certificate and a registered drone.

## Field task

1. Take 20 overlapping photos of a small owned object from the ground.
2. Run a local photogrammetry tool on them, or inspect an existing model in a
   viewer.
3. Find one hole or warped edge and explain the likely cause.
4. Write a short quality note with photo count, overlap, tool, known defects
   and limits.
5. In the OffGrid Drones view, plan a simulator `mapping` mission for the same
   area with a geofence and pass preflight. Note that this OffGrid step is a
   plan and does not take photos.

## Teach-back

In one minute: explain the path from photos to orthophoto to elevation model to
change detection, and three reasons a difference between two scans may be
false. Say clearly what OffGrid does and does not do.

## Spaced-review prompts

1. In two days: list the four products of a photogrammetry job.
2. In seven days: explain how ground control points change what you can claim.

## Common mistakes

- Downloading or expecting an OffGrid 3D scan feature. None exists.
- Flying a mapping mission without checking airspace or privacy.
- Too little overlap, then blaming the software.
- Comparing scans from different seasons or heights and calling the difference
  damage.
- Calling a mesh a certified survey.
- Uploading private scans or neighbours' homes to a public cloud account.

## Safety block

- **Hazard.** Drone flight can strike people, property or aircraft; lithium
  batteries can catch fire; a mapping flight at low height over uneven ground
  can hit trees, wires or buildings; a heavy processing computer can overheat;
  a false change claim can lead to damage or a legal dispute.
- **Recognize.** No VLOS, wind or rain, low battery or high heat, a swollen
  battery, an unmarked wire or tree in the frame, people or traffic below,
  holes or warping in a model, error numbers larger than the difference you
  claim, an old or wrong map.
- **Procedure.** Preflight the drone and battery, check B4UFLY and local
  rules, fly VLOS, keep the geofence and reserve, land before the reserve is
  low, process locally on a ventilated computer, store batteries safely, use
  control points for real measurements, and write the error band in every
  report.
- **Stop line.** Stop and land at once if any aircraft approaches, you lose
  sight of the drone, a person enters the area, or the battery is hot or
  swelling. Move away from a hot or smoking battery and call emergency
  services for fire; never touch a swollen or burning lithium battery. Stop
  the report at once if the measured difference is inside the error band or
  the legal/privacy scope is unclear; get qualified survey and legal help.
  Call local emergency services for any emergency.

## Privacy line

Photos from above see into neighbours' yards and windows, roads, cars and
people. Get permission before imaging any land you do not own, keep people
and licence plates out of frames, keep scans and models on your own machine,
and share only a cropped or blurred report with permission. OffGrid stores the
drone registry privately under `.offgrid/command-center/drones.json`.

## Not built yet: roadmap notes

All of the following are plans only. None exists in OffGrid today.

- **Local scan job folder.** A dated folder with photos, a hash list, a note
  of the mission plan and an exported OffGrid mission report. No image
  analysis, no cloud upload.
- **Optional local processing wrapper.** Call an installed OpenDroneMap engine
  by explicit user action, show the log and outputs locally, and never upload
  photos. Gate: no bundled engine claim, disk and RAM checks, failure is shown
  honestly.
- **Change report.** Compare two same-site jobs with the same control and
  preset, show an error band, and say plainly what the report cannot prove. No
  automatic claim of damage, structure safety, people or legal boundary.
- **Roadmap safety line.** OffGrid would never take off, fly the scan route or
  judge a photo as a safe flight condition. The pilot stays responsible for
  legal flying and safety.

## Sources (offline metadata; checked 2026-12-30, review 2027-06-30)

- OpenDroneMap, *OpenDroneMap documentation*, https://docs.opendronemap.org/.
  Official open-source photogrammetry documentation: photo requirements,
  overlap, ground control, products and hardware needs. Check the current page
  for exact settings and requirements.
- OpenDroneMap, *WebODM*, https://www.opendronemap.org/webodm/. Local web
  interface for OpenDroneMap jobs.
- FAA, *Part 107* and *Recreational Flyers*, https://www.faa.gov/uas/ - see
  [FAA_LEGAL_FLYING.md](FAA_LEGAL_FLYING.md) for full source entries.
- OffGrid docs: [CONTROL_CENTER.md](../CONTROL_CENTER.md) (Drones area),
  [FIELD_TOOLS.md](../FIELD_TOOLS.md) section 47 (Swarm, no drone control).
  OffGrid source: `offgrid/drone_center.py`, `offgrid/drone_telemetry.py`,
  `tests/test_drone_center.py`.
