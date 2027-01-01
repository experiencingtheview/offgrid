# Software-only appliance setup and health check

OffGrid has a software-only slice of the planned preconfigured home appliance:
a read-only first-boot checklist and a local health check for a dedicated
computer running OffGrid. It does not include, test or claim any hardware.

## Commands

```console
offgrid appliance setup
offgrid appliance first-boot
offgrid appliance check
offgrid appliance check --strict
offgrid appliance check --json
```

`setup` and `first-boot` are the same read-only checklist. `check` is the
default action when no action is given. Every action works offline, makes no
network request and writes no file. `--strict` applies to `check` and makes a
warning return exit code `1`.

## What the check looks at

The check reads local software state only:

| Check | What it reports |
|---|---|
| Python interpreter | The running Python version and whether it meets the 3.9 or newer requirement. |
| Workspace folder | Whether the workspace folder exists and is readable and writable. |
| Workspace config | Whether `.offgrid.json`, `offgrid.json` or `config.json` contains a valid JSON object. A missing config file is optional. |
| Install files | When `install-manifest.json` is present, verifies the listed install files. A source checkout or wheel without a manifest is reported as optional, not failed. |
| Local model | Looks for a non-empty `.gguf` or `.safetensors` file in `models/`, the workspace root or the configured model path. It does not contact a model server. |
| Free disk space | Reports free space on the workspace disk. Below 1024 MB is a warning; below 128 MB is a failure. |
| Home Assistant devices | Reports whether a device registry exists and validates it when present. This step is optional, but a corrupt registry fails the check. |

The result has one of three states:

- `healthy`: no warnings or failed checks.
- `attention`: at least one warning, but no failed checks. `check` returns `0`
  unless `--strict` is used.
- `blocked`: at least one failed check. `check` returns `1`.

## First-boot checklist

`setup` prints the checklist in order and marks each step as done, todo or
optional from the local checks:

1. Prepare the OffGrid software: Python 3.9 or newer, a writable workspace, a
   valid workspace config when present and a verified install manifest when
   one is present.
2. Prepare a local model with `offgrid setup`, a model file in `models/` or a
   local model server in `.offgrid.json`.
3. Connect Home Assistant from the Studio Home panel (optional).
4. Pair the phone companion from Studio (optional).

The checklist points to the existing setup, Studio and companion commands. It
does not run them, install a model, connect to a server, pair a phone or change
a config file. The check validates a Home Assistant device registry when one is
present, using the same parser as the device tools; it does not contact a
device or Home Assistant.

## JSON output

`--json` prints one JSON object. The main fields are:

| Field | Meaning |
|---|---|
| `ok` | `true` when no check failed. |
| `status` | `healthy`, `attention` or `blocked`. |
| `software_only` | Always `true`. |
| `hardware_checked` | Always `false`. |
| `note` | The hardware limit in plain words. |
| `summary` | Counts of passed, warned, failed and optional checks. |
| `checks` | Each check with `id`, `label`, `status`, `required`, `detail` and `fix`. |
| `first_boot` | The ordered first-boot steps with `state`, `required`, `detail` and `command`. |
| `next_step` | The first pending required step, or `null`. |
| `writes` | Always an empty list. |
| `exit_code` | The process exit code. |

## Limits

This is a software check, not an appliance product. It does not test power
supplies, batteries, thermal limits, relays, sensors, radios, cooling, storage
wear or other hardware. It cannot prove a computer is safe to run unattended,
nor that power will stay on. Keep the computer's own protections and follow its
maker's instructions.

The check does not prove that a model server is running. Use `offgrid setup`,
`offgrid doctor` or `offgrid appliance setup` for that guidance.

The module is `offgrid/appliance.py`. Tests are in `tests/test_appliance.py`.
