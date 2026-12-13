# Mechanic training: verified knowledge in reviewed memory

The Mechanic training pack gives OffGrid a small, cited knowledge base for
vehicle, generator, electrical and appliance safety. It trains OffGrid's
**reviewed memory**, not model weights. The local model can use a lesson after
you accept it in Training. This keeps a wrong or unsafe fact out of recall
until a person checks it.

## Train it

```console
python3 -m offgrid mechanic knowledge
python3 -m offgrid mechanic train
python3 -m offgrid mechanic train --accept
```

`knowledge` lists the sources. `train` adds 34 short lessons from 24 verified
sources to the pending review queue. The command is safe to run again: a stable
key stops duplicate rows. `--accept` skips the review step; use it only after
you have checked the sources.

In Studio, open **Mechanic** and select **Train verified knowledge**. The
lessons go to the **Training** panel as pending items. Read each one, then
accept or reject it there.

The lessons live in the local memory database, usually
`.offgrid/memory.db`. The source list and lesson text are in
`offgrid/mechanic_knowledge.py`.

## Review gate

`offgrid mechanic train` is the default. It writes pending lessons only.
Pending lessons are not used for recall. `offgrid mechanic train --accept` and
the Training panel accept action are explicit human decisions. A rejected
lesson is kept in the rejection ledger and is not offered again as pending.

A plain `train` never changes a lesson that is already accepted. To revise an
accepted lesson, check the new text and run `train --accept`, or give the
lesson a new slug and review it as a new item.

## Why not fine-tune model weights?

OffGrid must stay useful on a phone or a 16 GB laptop. Fine-tuning needs a
dedicated graphics card (GPU), much more power and time, and a new model or
adapter file for every run. The result is also hard to inspect: the change
lives inside the weights, not in a lesson you can open and check. A wrong fact
can reach many answers before anyone notices. The current 34-lesson pack is
also too small for a stable fine-tune.

A future experiment would need a workstation-class GPU machine: a practical
baseline today is one 24 GB GPU and 64 GB of system RAM for a 7B model (about
7 billion parameters) with a small trained add-on. Training all the weights
would need several 40 to 80 GB GPUs and much more time.

Reviewed memory stays the source of truth. Each lesson keeps its source URL,
stable key and review state. Pending lessons are not used. You can accept or
reject a lesson in Training, or correct it with
`offgrid memory edit ID TEXT`. The rejection ledger keeps a rejected item
from being offered again as a pending lesson. The knowledge is separate from
the model, so a model upgrade does not lose it. If a future experiment runs,
it must use the same reviewed lessons, pass the same checks, and never bypass
the review gate.

## What the pack covers

- VIN checks, safety recalls, tire pressure and tread, brake warnings, exhaust
  carbon monoxide and EV high voltage.
- Generator carbon monoxide, refueling, backfeeding, wet operation, no output
  and low-oil shutdown.
- Lockout/tagout, proving a circuit dead, service-panel limits, GFCI testing,
  damaged cords and electrical backfeed.
- Refrigerant venting and certification, food safety during a power outage,
  unplugging appliances, gas leaks, washer hoses, dryer lint, refrigerator
  coils, appliance recalls, model and serial numbers, and drain filters.

The pack is a safety and lookup aid. It is not a service manual. Use the exact
owner's or service manual for torque, fluid, pressure, electrical values and
model-specific steps.

## Source rules

Every source in the pack must meet all of these rules:

- it is an official government, standards, or manufacturer page;
- it uses HTTPS;
- it is a lookup or safety page, not a copied manual;
- the lesson is a short summary in our own words, not manual text;
- the URL is kept next to the lesson so a reviewer can check it.

The Training panel opens the source URL from each pending Mechanic lesson. The
source list was checked on 2026-12-12. Manufacturer pages change; if a link
moves, update the source entry and run the tests.

## Verified sources

### Vehicle and road safety

- NHTSA VIN decoder: <https://vpic.nhtsa.dot.gov/decoder/>
- NHTSA safety recalls: <https://www.nhtsa.gov/recalls>
- NHTSA tire safety: <https://www.nhtsa.gov/equipment/tires>
- NHTSA electric and hybrid vehicle safety:
  <https://www.nhtsa.gov/equipment/electric-and-hybrid-vehicles>
- eCFR 49 CFR 570.5 service brake system:
  <https://www.ecfr.gov/current/title-49/section-570.5>
- CDC carbon monoxide basics:
  <https://www.cdc.gov/carbon-monoxide/about/index.html>
- CDC NIOSH carbon monoxide at work:
  <https://www.cdc.gov/niosh/carbon-monoxide/about/index.html>

### Generator safety

- CDC generator safety fact sheet:
  <https://www.cdc.gov/carbon-monoxide/factsheets/generator-safety-fact-sheet.html>
- CPSC portable generator safety alert:
  <https://www.cpsc.gov/s3fs-public/5123_SafetyAlert_PortableGenerators_102021.pdf>
- OSHA using portable generators safely:
  <https://www.osha.gov/sites/default/files/publications/OSHA3286.pdf>
- Cummins Onan RV generator manuals:
  <https://www.cummins.com/generators/rv-generators/rv-generator-manuals>
- Generac product manuals:
  <https://www.generac.com/support/product-info-user-manuals>

### Electrical safety

- OSHA control of hazardous energy (lockout/tagout):
  <https://www.osha.gov/control-hazardous-energy>
- OSHA electrical safety: <https://www.osha.gov/electrical>
- U.S. Fire Administration appliance and electrical fire safety:
  <https://www.usfa.fema.gov/prevention/home-fires/prevent-fires/appliance-and-electrical/index.html>

### Refrigerant and appliance safety

- EPA Section 608 refrigerant management: <https://www.epa.gov/section608>
- EPA prohibition on venting refrigerants:
  <https://www.epa.gov/section608/stationary-refrigeration-prohibition-venting-refrigerants>
- EPA motor vehicle A/C service requirements:
  <https://www.epa.gov/mvac/regulatory-requirements-mvac-system-servicing>
- FoodSafety.gov food safety during a power outage:
  <https://www.foodsafety.gov/food-safety-charts/food-safety-during-power-outage>
- CDC keep food safe after an emergency:
  <https://www.cdc.gov/food-safety/foods/keep-food-safe-after-emergency.html>
- CPSC overheated clothes dryers:
  <https://www.cpsc.gov/s3fs-public/5022.pdf>
- CPSC product recalls: <https://www.cpsc.gov/Recalls>

### Manufacturer manual lookups

Only manual pages that a lesson cites are listed here. The Mechanic's wider
lookup list is in [MECHANIC.md](MECHANIC.md#real-manual-sources).

- Whirlpool: <https://www.whirlpool.com/services/manuals.html>
- GE Appliances:
  <https://www.geappliances.com/ge/service-and-support/literature.htm>

## Checks

```console
python3 -m unittest tests.test_mechanic_knowledge tests.test_mechanic
```

The tests check that every lesson has a secure official source, a unique key,
short text, and the pending review gate. They also check that training is
idempotent and that `--accept` moves lessons out of the review queue.

## Limits

It does not download a manual, call a recall API, or repair equipment. It
gives the model short, reviewed facts and links so a later answer can point
to the right official source.
