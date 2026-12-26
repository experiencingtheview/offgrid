# Demo mode

`offgrid demo-mode` starts the RV Hub with a fake RV, fake sensors, and a
guided tour in one command. Everything is clearly labelled **DEMO** and
**SIMULATED**, and the demo uses a separate data folder.

```console
offgrid demo-mode             # start, wait, and open the browser
offgrid demo-mode --tour      # print the guided tour only
offgrid demo-mode --no-open   # start without opening the browser
offgrid demo-mode --json      # print URL, env, and tour for scripts
```

If Node.js 20.10 or newer is not installed, the command says so plainly,
changes nothing, and exits 1. `--tour` still works.

## Isolation

- Demo data is stored in `<workspace>/.offgrid/demo/rv-hub`, never in the real
  `rv-hub/data` folder. The command never deletes files.
- The launcher sets `RV_HUB_DEMO=1`, removes `RV_HUB_ADAPTER_URL`,
  `RV_HUB_ADAPTER_MODULE`, and `RV_HUB_ADAPTER_TOKEN` from the child
  environment, and binds only to `127.0.0.1`.
- The server in `RV_HUB_DEMO=1` mode always uses the built-in simulator and
  never loads a real hardware adapter. If `RV_HUB_DATA` is unset it uses
  `rv-hub/demo-data`.
- Stopping with Ctrl+C leaves real data untouched.

## Labels and tour

- `/api/health` reports `demo: true` and `demo_label: "DEMO"`.
- The RV Hub page shows a DEMO banner and changes the badge to
  **DEMO · SIMULATED** when `/api/health` reports demo mode.
- `/api/demo/tour` returns the tour steps only in demo mode.
- Every state, history sample, event, and alert is already marked SIMULATED by
  the sensor simulator (see `rv-hub/README.md`).

## Guided tour steps

1. Check the top banner says DEMO and SIMULATED.
2. Open Power to see simulated battery, solar, and load data.
3. Open Water and Climate to see simulated tanks, outside temperature, and
   room temperatures.
4. Look at Active alerts: they are labelled SIMULATED and are not real safety
   alerts.
5. Change the power mode or toggle a light to see interlock rules without
   hardware.
6. Load a scenario (typical day, low battery, tanks full, night motion, cold
   night) to teach one lesson at a time.
7. Stop the demo with Ctrl+C. Real RV Hub data was not touched.

**Safety:** this is a demo with fake data. Do not use it for real safety
decisions. For a real emergency, call local emergency services.
