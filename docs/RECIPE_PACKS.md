# Off-grid recipe packs

Off-grid recipe packs are fixed, reviewed offline guides for common off-grid
situations. They add content, not another automation editor. The Home tab still
owns the small closed set of fixed automations it can write to Home Assistant.

| Pack | What it covers |
|---|---|
| `cabin` | Cold warning and open-door reminder for an empty cabin. |
| `solar` | Low and critical battery notifications for a solar bank. |
| `well` | Low-water warning for a well, cistern or storage tank. |
| `freezer` | Warm-freezer alert with a 10-minute delay. |
| `generator` | Low and critical fuel alerts for a backup generator. |
| `leak` | Wet-sensor alert and offline-sensor reminder. |
| `away` | Sunset porch light plus leak and freezer alerts, gated by one Away mode helper. |

Every pack includes:

- **Prerequisites**: the sensors and setup to prepare, marked required or
  optional. The pack never claims a missing sensor exists.
- **Safe defaults**: conservative thresholds and delays, each with a plain
  reason. Change a threshold only to the limit your equipment maker allows.
- **Explanations**: why the outcome exists, what it does, and what it cannot
  do. Each recipe also carries its own explanation.
- **A rehearsal**: a small form of typed values that checks the pack's fixed
  rules and shows which outcomes would trigger and why.

## What a rehearsal does

A rehearsal evaluates fixed rules against the values you type or pass in. It
never contacts Home Assistant, devices or the network, and it never saves,
enables or changes anything. The result lists each input, every check as `met`
or `not met`, the text Home Assistant would show, and an explicit reminder that
nothing was sent.

The default values are examples meant to show a result. Change a number or
checkbox to test a boundary, such as a freezer at `6°F` or a leak sensor that
is offline for only 5 minutes.

## Use a fixed Home card from a pack

Two pack recipes match an existing fixed Home card exactly:

- The **Freezer** pack recipe `freezer-too-warm` matches the fixed card
  **Freezer too warm**.
- The **Leak detection** pack recipe `leak-sensor-wet` matches the fixed card
  **Leak sensor wet**.

When a pack detail shows one of these recipes, it has a **Show fixed Home
card** button. The button scrolls to and highlights that existing card and
moves focus to its Enable or Remove button when the button is enabled. When
the card button is disabled, it focuses the card so the reason is visible. If
the Home data has not loaded the card yet, the button reloads the Home data
once and tries again. It does not enable, remove or write anything. All checks
on the card still apply: target home, exact entity, write policy and ownership
marker.

Other pack recipes have no fixed-card button. That includes the Away mode
outcomes and its sunset porch light, because the Away gate changes what the
outcome means. In particular, the Home tab's fixed **Porch light at sunset**
card runs every day and is not a substitute for the Away gate.

The CLI prints a `Fixed Home card:` line in `offgrid recipe-pack show freezer`
and `offgrid recipe-pack show leak`. No command enables or removes a card.

## Safety limits

The packs only describe and rehearse notifications, with one bounded control
outcome: the Away mode sunset porch light. That light still needs light
control allowed and the home's write policy set to `auto`; the Home tab card
checks the real policy and exact entity before any write.

No pack starts or stops a heater, well pump, fuel supply or generator, closes a
valve, arms a lock or camera, or treats water. Alerts are prompts, not a
guarantee: follow your equipment manuals, local food-safety and water guidance,
and keep manual backups. The Home tab cards `Freezer too warm`,
`Leak sensor wet` and `Porch light at sunset` remain the only fixed
automations OffGrid can enable.

## CLI

```console
offgrid recipe-pack list
offgrid recipe-pack show cabin
offgrid recipe-pack rehearse freezer
offgrid recipe-pack rehearse solar --input battery_percent=15 --input low_minutes=12 --input critical_minutes=6
offgrid recipe-pack rehearse leak --input leak_wet=true --input sensor_online=false --input offline_minutes=15 --json
```

`--input` takes `KEY=VALUE` and can be repeated. `show` prints the
prerequisites, safe defaults, explanations and recipe details. Every command
works offline and writes no files.

## Studio Home panel

Open **What should happen?** in Studio and scroll to **Off-grid recipe packs**.
Select **Open pack** to read its prerequisites, safe defaults and recipes, then
press **Run rehearsal**. The rehearsal result shows which outcomes would
trigger, the met checks and the exact notification text. Nothing is sent to
Home Assistant and nothing is saved.

## API

Both endpoints require the same Studio authentication as the other Home routes
and work without a Home Assistant connection:

- `GET /v1/offgrid/home/packs` returns the pack catalog, inputs, defaults and
  recipes. It makes no network request. The two mapped recipe entries also
  carry `fixed_recipe`, which names the existing fixed Home card they match.
- `POST /v1/offgrid/home/packs/rehearse` with `{"id": "freezer", "inputs":
  {"freezer_temp_f": 10, "warm_minutes": 12}}` returns the rehearsal result.
  Unknown packs and invalid or out-of-range values return HTTP 400 with a plain
  message.

The module lives in `offgrid/recipe_packs.py`. Tests are in
`tests/test_recipe_packs.py`; the browser flow check is
`tests/recipe_packs_browser.test.mjs`.
