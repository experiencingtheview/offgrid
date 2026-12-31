# Hardware fit checker

`offgrid fit` reads the computer and states which OffGrid kit tier it is and
which local models fit. It is offline and read-only. It does not start a
model, download a file, or change state.

```console
offgrid fit
offgrid fit --json
offgrid fit --power-budget-wh 1000 --load-w 50
```

`offgrid first-run` runs the same check as its first step.

## What it reads

- **CPU:** core count and model name.
- **RAM:** total working memory in GB.
- **GPU:** detected graphics adapters and their VRAM in GB.
- **Storage:** free space and total size for the workspace disk.
- **Power budget:** only numbers you enter with `--power-budget-wh` and
  `--load-w`. OffGrid does not measure watts.

If a probe fails, the value is reported as missing or unknown. OffGrid does
not invent a number or a tier.

## Tiers

Tier rules follow `docs/MODEL_KITS.md`:

| Tier | Rule (conservative) | Models it may run |
|---|---|---|
| Broke Boy (phone or Pi) | Android phone or tablet; a small ARM board with no graphics chip; or a computer under 8 GB RAM and under 4 GB VRAM | 0.5B and 3B starters |
| Starter | About 8-15 GB RAM or 4-7 GB VRAM | up to 7B |
| Mid | About 16-31 GB RAM or 8-23 GB VRAM | up to 14B |
| High / small server room | 32 GB RAM or more, or a 24 GB GPU or more | up to 35B (80B is opt-in only) |

A model also needs enough free disk for its download size and enough RAM for
the figure in the README model table. If either is short, the check says why
the model does not fit.

## Glimmer 1.5

Meta Muse Glimmer 1.5 is a **High-tier candidate only**. It is never shown as
the recommended model and never fits a smaller tier. It is not bundled with
OffGrid, is not downloaded by OffGrid, and is not promised in any kit until a
test on the exact hardware passes at a fitting context with measured power
draw. The full gate is in `docs/MODEL_KITS.md`.

## Power budget and assumptions

With no power input, the report says that no runtime estimate is made.
With your own numbers, it shows simple arithmetic:

- Daily energy budget (Wh) divided by your entered computer draw (W) gives
  rough runtime hours.
- Both numbers are labelled as entered by you, not measured.
- The estimate ignores inverter losses, battery depth of discharge, heat, and
  other loads. It is not a measurement of this computer.

## Honest limits

- This is a fit check, not a speed benchmark.
- CPU-only machines are slower.
- Phones and small boards can overheat and drain the battery.
- Download size is not the same as working memory.
- Power draw is not measured.
