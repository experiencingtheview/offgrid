# Round six follow-up tools

Round six adds ten modular, local-first product tools. They stay free, MIT,
offline-capable, and free of accounts, API keys, telemetry, and cloud
dependencies. Each command accepts `--workspace DIR` after its own flags.
No tool adds prices, checkout, publishing, or deletion of user files or chats.

The safety cards used by these tools are in `offgrid/safety_cards.py`. Each
card gives the hazard why, recognition signs, safe steps, a stop-and-get-help
line, and official source links checked on 2026-12-21. OffGrid does not fetch
those pages at runtime. Always check the current edition and local rules.

## 2. Kit Graduation Day (priority)

```console
offgrid kit-graduation start --owner "Alex"
offgrid kit-graduation complete security-check
offgrid scavenger-route passport-add --source "County reuse area" --item "Oak pallet" --safety-note "Gloves worn"
offgrid kit-graduation complete salvage-passport
offgrid kit-graduation complete backup-drill --backup ~/Backups/kit.ogcb --passphrase-file ~/pass.txt
offgrid kit-graduation graduate
```

The first week has three real checks:

1. **Security check:** runs the real `offgrid security-report` self-checks and
   passes only when every self-check passes with no mismatches.
2. **First salvage passport:** passes only when the salvage passport has at
   least one saved find.
3. **Backup drill:** runs the real restore drill on an encrypted backup and
   passes only on the plain **Your data is safe.** verdict. The passphrase is
   not stored.

`graduate` refuses until all three days are done. The local certificate lists
the completed days and a fingerprint. It is a record of practice, not a
license or a replacement for a qualified technician. Lesson content stays in
the Learning Center: the flow stores only topic ids as references, never
copies lesson text. State is in `.offgrid/round6/kit_graduation.json`.

## 5. Scavenger's Route Planner (priority)

```console
offgrid scavenger-route templates
offgrid scavenger-route add "County reuse area" --kind transfer_station --town "Springfield" \
  --legal-basis public_reuse_area --rules "Check in; take only from the marked pad." --rules-checked \
  --finds "pallets,lumber" --season-months 4,5,6 --lat 46.0 --lon -122.0
offgrid scavenger-route plan 46.0,-122.0 --month 5 --round-trip --mpg 20
offgrid scavenger-route map ~/Desktop/scavenge-route.html --start 46.0,-122.0 --month 5
offgrid scavenger-route passport-add --source "County reuse area" --item "Oak pallet"
offgrid scavenger-route passport
```

- OffGrid ships **no business listings** and does not decide whether a site is
  legal for you. A source is saved only after you confirm the site rules with
  `--rules-checked`, and it records the legal basis you confirmed.
- Templates describe source kinds, typical finds, and seasonal notes. They do
  not claim a real place exists or is open.
- `plan` orders stops by nearest-neighbor from your start point when every
  stop has latitude and longitude. Distances are straight-line estimates, not
  driving directions. Fuel is estimated only from distance and the efficiency
  you enter; no fuel price is used. Missing coordinates produce a warning and
  no distance or fuel number.
- `map` writes a self-contained offline HTML/SVG sketch with numbered stops.
  It says clearly: **Not for navigation.** It refuses to overwrite a file.
- The passport records finds, condition, and a safety note. The salvage card
  says to ask site staff, wear gloves and eye protection, and never enter a
  closed site or cut open a sealed or pressurized part.

## 8. Rig Health Twin (priority)

```console
offgrid rig-twin name "My RV"
offgrid rig-twin add Fridge "Cooling unit" --source scavenged --installed 2025-01-01 \
  --life-months 60 --service-months 12
offgrid rig-twin service fridge-cooling-unit --date 2026-01-15 --note "Cleaned and checked"
offgrid rig-twin status
```

- Records parts by system, source (`new`, `refurbished`, `scavenged`,
  `unknown`), install date, expected life, service interval, and service
  history.
- Predictions are **planning estimates from dates you enter**, not a
  measurement of part condition. Expected life is multiplied by a labelled
  planning factor: new 1.0, refurbished 0.85, scavenged 0.70, unknown 0.65.
  Scavenged parts therefore show up earlier for inspection.
- Each part gets GREEN, AMBER, or RED with a reason, a predicted failure
  window, service due date, and a plain next step. Recording service resets
  the service clock; it does not extend planning life.
- State is in `.offgrid/round6/rig_twin.json`.

## 1. OffGrid Doctor's Bag

```console
offgrid doctor-bag build /media/USB/offgrid-doctor-bag --label "Truck kit"
offgrid doctor-bag verify /media/USB/offgrid-doctor-bag
offgrid doctor-bag run /media/USB/offgrid-doctor-bag --check-dir /path/to/OffGrid-folder --output /media/USB/report.txt
```

The bag is a self-contained folder with a read-only diagnostic helper
(`doctor_bag.py`), a plain `README.md`, a SHA-256 manifest, and checksums.
It checks a target OffGrid folder read-only and reports OK/WARN/FAIL with a
next step for each warning or failure. It also checks host, Python version,
disk space, and a temporary-folder write test. It does not touch user files
and does not connect to the network.

**Limit:** OffGrid does not supply an operating system image and does not make
a USB stick bootable. To boot a scavenged laptop, use a trusted live USB/DVD
you already have. The README and the boot safety card explain how to choose
the one-time boot menu and warn not to pick install or format options on a
computer with data that is not backed up. `verify` detects changed or missing
bag files, and `run` refuses to run a bag that fails its own check.

## 3. Neighborhood Watch Reimagined

```console
offgrid neighborhood-watch enable "North ridge" --consent
offgrid neighborhood-watch record --alerts-file alerts.json
offgrid neighborhood-watch bulletin
offgrid neighborhood-watch receive neighbor-bulletin.json
offgrid neighborhood-watch summary
offgrid neighborhood-watch disable
```

- Sharing is **off by default**. `enable` requires the `--consent` flag.
  `disable` revokes sharing for future bulletins and keeps local data.
- A bulletin shares only counts of alert keys by severity in 6-hour buckets,
  a trend word compared with the previous window, and a coarse area label
  chosen by you. Raw alert text, names, exact locations, and device ids are
  not included.
- Camera, image, photo, video, audio, feed, face, and plate fields are refused
  in local alerts, the area label, outbound bulletins, and received bulletins.
  A received bulletin must state `contains_camera_data: false`.
- Received neighbor patterns are saved without a sender identity and are
  labelled as unconfirmed reports.
- OffGrid builds the pattern bulletin locally. It does not send it over mesh
  by itself; use your normal Meshtastic or mesh tool to share it. State is in
  `.offgrid/round6/neighborhood_watch.json`.

## 4. Fuel & Propane Prophet

```console
offgrid fuel-prophet add-tank "Main propane" --fuel propane --capacity 20 --unit lb --reserve 4
offgrid fuel-prophet reading main-propane 18 --at 2026-01-01T00:00:00Z
offgrid fuel-prophet reading main-propane 16 --at 2026-01-03T00:00:00Z
offgrid fuel-prophet estimate main-propane
offgrid fuel-prophet list
```

- Learns daily burn from your level readings. A rise is marked as a refill and
  resets the burn baseline, so refills never create negative burn.
- Needs at least two readings and measured use before it gives a date.
  Otherwise it says there is not enough data and what to record next.
- Shows current level, learned burn, number of intervals used, confidence
  (low, medium, high), run-out date, a fastest/slowest interval window, and a
  best town-run date based on your `--plan-ahead` and `--refill-lead` days.
- No fuel prices are used. This is a planning estimate, not a gauge or leak
  detector. The fuel-storage safety card is shown with every estimate.

## 6. Apprentice Exchange

```console
offgrid apprentice-exchange add-member Ana --role learner --skills "water, first aid"
offgrid apprentice-exchange add-member Ben --role mentor --skills "first aid, repairs"
offgrid apprentice-exchange offer ana ben --skills "first aid"
offgrid apprentice-exchange accept pair-1 --mentor ben
offgrid apprentice-exchange plan pair-1 --topics water-purification --goals "Safe storage"
offgrid apprentice-exchange sign-off pair-1 --skill "first aid" --safety-card mentoring \
  --mentor-confirmed --learner-confirmed
offgrid apprentice-exchange swap pair-1 --teacher ana --learner ben --skill "water storage" \
  --hours 1.5 --mentor-confirmed --learner-confirmed
offgrid apprentice-exchange credits
```

- A pairing starts as an offer made by the learner and becomes active only
  when the named mentor accepts. Either person can revoke it at any time;
  saved records are kept.
- The mesh invite is short plain text for you to share over mesh. OffGrid does
  not send it by itself.
- Lesson plans store Learning Center topic ids and `offgrid teach handout`
  reference commands only. Lesson content stays owned by the Learning Center.
- A safety sign-off needs both the mentor and learner to confirm and a known
  safety card id. The card's stop line is saved with the sign-off.
- Skill-swap credit records hours taught and learned when both people confirm.
  It is not money or a formal certificate.

## 7. Blackout Radio Hour

```console
offgrid blackout-radio enable --consent --station "Ridge Radio" --schedule "08:00,18:00" --max-chars 240
offgrid blackout-radio outage on
offgrid blackout-radio add-item roads "Main street open one lane." --expires 2026-01-02T00:00:00Z
offgrid blackout-radio add-item water "Fill point at the school."
offgrid blackout-radio add-item help_needed "Need sandbags at the old bridge."
offgrid blackout-radio bulletin
offgrid blackout-radio status
offgrid blackout-radio disable
```

- Sections are ROADS, WATER, HELP NEEDED, and MORALE. Each item has an expiry
  time (default 24 hours later), so old news drops out without deleting data.
- Bulletins are built only when you run `bulletin` or `--force` for a drill.
  Outage mode marks the text BLACKOUT; otherwise it is marked DRILL.
- The text is shortened to fit `--max-chars` (180 to 500; default 240). Items
  that do not fit are counted as held back, and the emergency line is always
  kept. If no MORALE item is active, a short built-in morale line is used.
- The status output shows the next scheduled time from your schedule. OffGrid
  does not send the bulletin on a timer or over the network by itself; paste
  the payload into your own mesh tool. The radio safety card says a bulletin
  never replaces a local emergency call.

## 9. Water Harvesting Optimizer

```console
offgrid water-harvest --roof-length 40 --roof-width 20 --roof-unit ft \
  --rainfall 4 --rainfall-unit in --events 8 \
  --runoff 0.85 --filter-eff 0.90 --first-flush 2 \
  --daily-use 30 --volume-unit gal --tank-size 400 --storage-days 14
```

- Inputs: roof footprint, 12 monthly rainfall values (or one value repeated),
  12 monthly rain-event counts (or one repeated), runoff coefficient, filter
  efficiency, first-flush depth in mm per event, daily use, volume unit, tank
  size, barrel size, and storage days.
- Math: `gross = roof area m2 x rainfall mm` in liters; `after runoff = gross x
  runoff`; first flush is `roof area x first-flush mm x events`, limited to
  the water collected; harvest is `(after runoff - first flush) x filter
  efficiency`. Suggested storage is `daily use x storage days`; barrel count
  rounds up from that. All units are converted explicitly.
- First-flush diverter size is the discarded volume per rain event. Gutter
  perimeter is shown for measuring; the tool does not design gutters or
  downspouts. Ask a qualified installer.
- Returns are shown; no rainfall is measured. Runoff, filter efficiency,
  first-flush, and default barrel size are labelled assumptions. The output
  warns: **Do not drink untreated rainwater** and says to test and treat water
  with advice from your local health department.

## 10. Legacy Mode

```console
offgrid legacy configure --i-am-the-owner --owner-name "Sam" \
  --trusted-contact "Pat (sister)" --incapacity-notes "Call Pat first. My advance directive is with Dr. Lee." \
  --data-recipient "Pat" --backup-location "Small safe, labeled OffGrid backup" \
  --passphrase-location "Sealed envelope with Pat" --include notes,progress,stories \
  --transfer-notes "Hand the laptop and USB backup to Pat."
offgrid legacy add-story --i-am-the-owner --title "The lake" --body "We camped by the lake in 1998."
offgrid legacy add-transfer --i-am-the-owner --system "Laptop" --handover-to "Pat" --note "Includes backup drive"
offgrid legacy show --for-trusted-person
offgrid legacy export ~/Handover --i-am-the-owner
offgrid legacy revoke
```

- Legacy Mode is off until the owner configures it with explicit
  `--i-am-the-owner`. Every change and activation needs that flag.
- It stores trusted contacts, incapacity wishes, data recipient, backup
  location, where the passphrase is kept, included data sections, system
  transfer notes, and stories. Passwords and passphrases are never stored;
  only a note of where they are kept.
- `show` and `export` need `--for-trusted-person` or `--i-am-the-owner` while
  Legacy Mode is active. `revoke` blocks handover access until the owner
  activates it again. Stories and notes are never deleted.
- `export` writes a new local folder (`HANDOVER.md`, `handover.json`,
  `stories.md`, `README.txt`) and refuses to overwrite an existing folder. It
  does not publish or send anything. No data is restored or erased
  automatically; a trusted person does that by hand.
- The local state file gets private permissions (0700 folder, 0600 file on
  POSIX). It is **not encrypted by Legacy Mode itself**. For an encrypted copy,
  make an OffGrid backup and keep it separately. Anyone with access to this
  computer and this workspace can read the local plan.
- **Important:** this is not a legal will, advance directive, or medical
  order. Have a qualified local professional check legal and medical wishes,
  and tell a trusted person where the plan and backup are. In an emergency,
  call your local emergency number. Before handing a device to another person,
  copy what is needed and follow a media sanitization guide for the rest.

## Limits and conflicts to know

- Round four or five modules were not present in this workspace, so these
  tools were added as new modules and commands without changing earlier
  round-three code. `offgrid/cli.py`, `README.md`, `CHANGELOG.md`,
  `pyproject.toml`, and `docs/ROUND_SIX.md` are shared contact points that
  another parallel thread may also edit; rebase and keep both sides if they
  conflict.
- No network feature was added. The tools build text, files, and reports
  locally; sharing over mesh or USB copies is done by the user.
- The Doctor's Bag is not bootable media. Boot a scavenged laptop from a
  trusted live system you already have.
