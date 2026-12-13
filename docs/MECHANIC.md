# Mechanic: saved equipment and safe first plans

The Mechanic is a local equipment record and a safe first-step diagnostic
guide. It covers vehicles, generators, electrical equipment, appliances and
other equipment. It does not replace the manufacturer's service manual, and it
does not control or repair equipment.

The tool is deliberately conservative:

- it starts every plan with stop conditions and safety checks;
- it points to the manufacturer's manual for the exact model, and uses the
  saved make to choose the right make-specific lookup page when it knows one;
- it stops at fuel systems, gas lines, service panels, high voltage, airbags,
  sealed refrigerant systems and other work that needs a qualified technician;
- it stores equipment on this machine. It sends recall fields only when you
  start a one-time online check and approve the exact fields. It stores only
  the local check date, not the recall result.

## Save equipment

The registry is `.offgrid/mechanic.json` in the workspace. Use any name, and
add the model number and VIN or serial number when you have them:

```console
python3 -m offgrid mechanic add "Work Truck" \
  --kind vehicle --make Ford --model-number F-150 \
  --vin 1FTFW1E50MFA00001 --year 2021 \
  --manual https://www.ford.com/support/owner-manuals

python3 -m offgrid mechanic add "Garage Generator" \
  --kind generator --make Generac --model-number GP6500 \
  --serial 1234567890 \
  --manual https://www.generac.com/support/product-info-user-manuals

python3 -m offgrid mechanic list
python3 -m offgrid mechanic show work-truck
python3 -m offgrid mechanic diagnose work-truck --symptom "will not start"
python3 -m offgrid mechanic recalls work-truck
python3 -m offgrid mechanic sources --kind vehicle --make Chevrolet
python3 -m offgrid mechanic remove work-truck
```

`--kind` accepts `vehicle`, `generator`, `electrical`, `appliance` or `other`.
Common aliases such as `truck`, `washer`, `fridge` and `genny` also work. The
manual link must be an `http` or `https` link. `mechanic sources` prints the
same official manual lookup pages without changing the saved registry.

In Studio, open **Mechanic** in the OffGrid badge. Add the same fields in the
form. Choose an item, type what is wrong, and select **Build safe plan**. The
plan shows the stop conditions, safety checks, tools, checks and official
lookups.

## Optional online recall check

The plan already includes official recall links. You can also ask OffGrid to
check the saved item against public agency data. This is optional and off by
default.

- For a vehicle, NHTSA decodes the saved VIN, or uses the saved year, make and
  model. It then asks the NHTSA recall API for campaigns for that vehicle.
- For an appliance, generator, electrical item or other equipment, CPSC
  searches its public recall data for the saved model. OffGrid uses the saved
  make on your computer to hide recalls for other brands. CPSC's own maker
  filter can miss products sold under another brand, so OffGrid does not send
  the make. For a longer model number, OffGrid may try a short model prefix,
  but it still applies the saved-make check. A prefix-only result without a
  model field stays in its own group. CPSC can publish a reannouncement
  for the same product. OffGrid groups notices for the same product, shows the
  newest notice as the result, and lists earlier notices under it. The result
  count is the number of products; each product keeps a `notices` list with
  every official notice, newest first. Different model numbers stay in separate
  groups, and a shortened maker name groups with the full maker name. If CPSC
  text says stop using, do not use, or warns of fire, burns or electric shock,
  the result starts with an urgent warning and the official CPSC link.

If NHTSA marks a campaign "do not drive" or "park outside", the result starts
with a count and the official NHTSA link. It scans every returned campaign,
not only the first 10 shown. When NHTSA has more campaigns than the 10 shown,
the result links to the full official list.

OffGrid asks for consent first. The consent text lists the exact fields. It
sends only those fields to the named agency. It does not send the serial
number, private notes, manual link or the rest of the registry. After a
successful check, it saves only the local date in the equipment file; it does
not save the result. A failed or offline check returns the official NHTSA, VIN
decoder or CPSC links instead of a guessed result, and it does not change the
saved date.

The saved equipment list shows the last local check date. It marks an item
for a recheck when it was never checked or when the date is 90 days old or
more. The reminder is local text. Opening the list or seeing a reminder sends
no network request. A new check still needs the consent prompt.

The diagnosis plan starts with a recall status banner. Before a check it says
that no recall result is stored and that a check needs your consent. After a
check in the same Studio page, the banner shows the session result: no recalls,
a count, an urgent warning, or a failed check. The equipment item also gets a
short badge. Both the banner and the badge live only in the open page; a
reload removes them. OffGrid never writes a recall result to the equipment
file.

```console
python3 -m offgrid mechanic recalls work-truck
python3 -m offgrid mechanic recalls work-truck --check
python3 -m offgrid mechanic recalls work-truck --check --yes
```

`recalls` without `--check` prints the consent summary and official links. It
sends nothing. `--check` asks for a `y/N` approval in a terminal. `--yes`
skips the prompt, so use it only after you have read the fields. In a script or
pipe, `--check` needs `--yes`. `--offline` or `network: deny` stops the send and
returns the official links.

In Studio, select **Check official recalls online**. Review the fields, tick
**I agree to this one-time send**, then select **Send this check**. The result
appears below the plan. The plan banner and the item badge show the session
status, and the item shows the local check date and its next recheck date.
Only that date is stored; the result is never stored. In offline mode the
button reads **Show official recall links** and sends nothing.

A recall result is public data, not a repair order. It can be incomplete or
out of date. Confirm the campaign on the official agency page and follow the
maker's instructions. Do not use a recall check as a substitute for a safety
inspection.

## Train the verified knowledge

The Mechanic has a cited training pack for the local model. It trains reviewed
memory, not model weights. The lessons stay pending until you accept them in
**Training**:

```console
python3 -m offgrid mechanic knowledge
python3 -m offgrid mechanic train
python3 -m offgrid mechanic train --accept
```

In Studio, select **Train verified knowledge** in the Mechanic panel. See
[docs/MECHANIC_TRAINING.md](MECHANIC_TRAINING.md) for the source list, review
gate and limits.

## What a plan contains

Each plan is deterministic and can run offline:

1. **Stop and get help if** — fire, fuel, gas, shock, carbon monoxide, water
   near electrical parts, or work that needs a qualified technician.
2. **Safety first** — isolate energy, use the right protection and keep the
   work within your skills.
3. **Tools** — the small set of tools needed for the first checks.
4. **Checks** — record the symptom, model, serial and error code; check the
   simple energy source; use the manual's diagnostic chart.
5. **Official lookups** — manufacturer manual and NHTSA/CPSC recall pages.

The plan never tells you to open a fuel system, a gas line, a service panel, a
high-voltage battery, an airbag or a sealed refrigerant system. Stop and use a
qualified technician for those jobs.

## Real manual sources

These are official lookup pages, not copies of manuals. Enter the exact model
or VIN on the maker's page and keep the downloaded manual with your records.
When the saved make is known, the Mechanic narrows the lookup to that make's
official page instead of showing unrelated brands. If the make is unknown, the
plan says so and asks for the exact manual link. It does not show another
brand's page.

### Vehicles

- NHTSA VIN decoder: <https://vpic.nhtsa.dot.gov/decoder/>
- NHTSA vPIC API: <https://vpic.nhtsa.dot.gov/api/>
- Ford owner manuals: <https://www.ford.com/support/owner-manuals>
- Toyota owner's manuals:
  <https://www.toyota.com/owners/warranty-owners-manuals>
- Chevrolet owner manuals:
  <https://www.chevrolet.com/support/vehicle/manuals-guides>
- GMC owner manuals:
  <https://www.gmc.com/support/vehicle/manuals-guides>
- Buick owner manuals:
  <https://www.buick.com/support/vehicle/manuals-and-guides>
- Cadillac owner manuals:
  <https://www.cadillac.com/support/vehicle/manuals-guides>
- Honda owner's manuals:
  <https://mygarage.honda.com/s/manuals-search?brand=honda>
- Nissan owner manuals:
  <https://www.nissanusa.com/owners/manuals-guides.html>

### Generators

- Cummins Onan RV generator manuals:
  <https://www.cummins.com/generators/rv-generators/rv-generator-manuals>
- Example Onan RV service manual:
  <https://www.cummins.com/sites/default/files/2024-10/0981-0522-i32-hdkax-service-manual.pdf>
- Generac product manuals:
  <https://www.generac.com/support/product-info-user-manuals>
- CDC generator safety:
  <https://www.cdc.gov/carbon-monoxide/about/index.html>

### Appliances

- Whirlpool manuals: <https://www.whirlpool.com/services/manuals.html>
- GE Appliances manuals:
  <https://www.geappliances.com/ge/service-and-support/literature.htm>
- Samsung manuals: <https://www.samsung.com/us/support/downloads>
- LG manuals and documents: <https://www.lg.com/us/support/manuals>

### Electrical safety

- OSHA lockout/tagout: <https://www.osha.gov/control-hazardous-energy>
- OSHA electrical safety: <https://www.osha.gov/electrical>
- 29 CFR 1910.147:
  <https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147>

## Recall checks

Every plan includes the official recall lookup for its equipment kind. Vehicles
link to NHTSA safety recalls and the VIN decoder. Generators, appliances and
electrical equipment link to CPSC recalls. The optional online check uses the
same agencies and falls back to these links. Recall work is separate from this
tool; follow the maker or agency instructions.

This is an operator aid, not a safety-rated controller and not a repair order.
Use the manual for torque, fuel pressure, electrical values and model-specific
procedures. A qualified technician should do work that needs a fuel system, gas
line, service panel, high voltage, airbag or sealed refrigerant system.

The registry can contain a VIN, serial number and private notes. On POSIX the
file is written with mode 0600. On Windows, OffGrid relies on the permissions of
your Windows user account; it does not add a separate file ACL. Keep the
workspace on a drive and account you trust. The online check is the only path
that sends any of these fields off the machine, and only after your one-time
consent.
