# Build guides from a tutorial

`offgrid guide` turns a tutorial transcript into a draft Markdown checklist.
It extracts likely steps, parts, tools and warnings. It adds safety checks for
work it recognizes: electrical, battery, propane, generator, solar, roof and
water.

It runs locally with no model, no network and no account. The same transcript
always gives the same guide. It does not download video or audio, but it reads
saved SRT/VTT captions and plain text: a transcript, captions or your own
notes.

## Use it

```console
python3 -m offgrid guide --file tutorial.txt --name "Roof solar"
python3 -m offgrid guide --file captions.srt --name "Roof solar"
python3 -m offgrid guide --text "1. Turn off shore power. 2. Mount the panel."
python3 -m offgrid guide list
python3 -m offgrid guide plan --file tutorial.txt --json
```

Input options:

- `--file PATH` reads a text, SRT or VTT file inside the workspace.
- `--text TEXT` uses text directly.
- With neither, `guide` reads piped input from stdin.
- `--name NAME` sets the title. Without it, a file name is used, then
  `Build guide`.
- `--out PATH` writes somewhere else inside the workspace. The default is
  `.offgrid/guides/<slug>.md`, which is private and out of git.
- `--force` replaces an existing guide. Without it, an existing file is left
  alone and the command fails.
- `--json` prints the guide and its path as JSON.

`guide list` shows saved guides. The command exits `2` for a usage problem and
`1` when extraction or writing fails.

## In OffGrid Studio

Open **Guides** in OffGrid Studio, enter a transcript path inside the workspace,
choose an optional name, and select **Build checklist**. The panel lists saved
drafts and shows the same checklist beside the form. Click a saved draft to
open it. Check marks save in a small `<guide>.progress.json` file beside the
Markdown, for example `roof-solar.progress.json`. They survive a browser reset
and travel with the guide when you copy both files to another device. A
pending save finishes when you close or hide the page. If two tabs or devices
change marks, Studio applies only your added and removed checks to the latest
file, so both sides' new checks are kept. If both change the same item, the
later save decides that item and the panel shows a merge note. The
sidecar is private, stays out of git, and stores item indexes and a fingerprint
of the checklist, not the guide text. It is tied to the checklist items, not
the file name, so a renamed copy and line-ending changes keep their marks. If
the checklist changes, old marks are ignored. Replacing a guide starts a new
checklist, so its old marks are cleared. Studio calls the same local parser as
`offgrid guide`: no model or network is used, and an existing guide is not
replaced unless you tick the replace box.

## What it looks for

- Headings such as `Steps`, `Parts`, `Materials`, `Tools`, `Warnings` and
  `Safety`.
- Numbered steps, including `Step 1.` lines, bullet lists and sentences that
  start with a build verb such as install, remove, connect or check.
- Warning lines with words such as `warning`, `caution`, `danger`, `do not`,
  `never` or `always`.
- Parts and tools listed under their own headings.

Steps, parts and tools are capped at 40, 40 and 20. Warnings are
deduplicated and, like unsafe instructions, are not truncated. Each item is
trimmed to 320 characters. Input is capped at 400,000 characters. Narration,
sponsor reads and first-person asides are skipped instead of becoming steps or
tools.

Unsafe instructions are listed separately and are **not** checklist items.
The checks look for backfeeding, missing transfer switches, a circuit without
a fuse or breaker, suicide or male-to-male cords, a generator plugged into a
dryer or range outlet, run inside the RV, or tied to a house panel without a
transfer switch, reversed battery polarity, a penny in a fuse box, bypassed
protection, undersized wire, a flame leak check, removed grounds and larger or
higher-rated breakers. This is a short list, not a complete hazard scanner.

## The output

The guide has a title and source, a safety section, the warnings it found, any
unsafe instructions, the parts, the tools and a checklist of steps. The safety
section is always shown as checks, even when no hazard word is found.

## Limits and safety

A transcript is not a manual, and a draft is not a safety certification. A
video can skip a fuse, a torque value, a shutoff or a warning. Treat every item
as something to confirm.

Before you act on wiring, propane, batteries, a generator or roof work, check
the official manual and ask a qualified person. Do not work alone on a roof or
on live electrical equipment. Turn off and verify power first. The guide is
text only; it cannot see your equipment, test a circuit or know whether a step
is correct for your model.
