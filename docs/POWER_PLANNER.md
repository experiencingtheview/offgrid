# Power budget planner

`offgrid power-plan` estimates how much solar you make per day, whether the
battery covers the gap, and which loads to shed first. It is offline, uses no
model, and reads only numbers you give it.

```console
offgrid power-plan --panel-w 200 --panels 2 --sun-hours 4 \
  --battery-ah 100 --battery-v 12 --dod 50 --loss 15 \
  --load fridge:60:8:2 --load lights:10:4:3 --load medical:20:24:1
offgrid power-plan --json --panel-w 100 --load lights:10:4
```

## Inputs

- `--panel-w W` watts per panel and `--panels N` count. Enter the panel rating
  from its label, not a guessed value.
- `--sun-hours H` full-sun hours per day. If omitted, the plan uses **3.5** and
  marks it as a labelled default, not a measurement. Replace it with a local
  value.
- `--battery-wh WH`, or `--battery-ah AH --battery-v V`. If none is given, no
  battery runtime is estimated.
- `--dod PCT` depth of discharge. Default **50%**, labelled as a default. Use
  your battery maker's limit.
- `--loss PCT` system loss for heat and wiring. Default **15%**, labelled.
- `--load NAME:WATTS:HOURS[:PRIORITY]` repeatable. Priority `1` = keep,
  `2` = normal (default), `3` = shed first. Hours must be 0-24.

## Math shown in the report

- Daily solar = panels x watts x sun hours x (1 - loss%).
- Daily balance = daily solar - sum of loads (watts x hours).
- Usable battery = battery Wh x depth of discharge%.
- Battery-only runtime = usable battery / average load, or days of shortfall
  when the sun cannot keep up.
- Shed order: priority 3 first, then priority 2, largest daily use first.
  Priority 1 (`keep`) is never suggested for shedding. If the shortfall remains
  after shedding every shed-able load, the report says so.

## Limits and safety

- OffGrid does not measure watts, sun, or battery health. Every number comes
  from you or is clearly marked as a default assumption.
- These are estimates for planning and teaching, not a wiring design. Use a
  qualified person for fuses, breakers, wire size, and battery safety.
- Keep medical and life-safety loads on their own supply. A radio or battery
  plan is not a substitute for emergency services.
