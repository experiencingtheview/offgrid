# Model proof and live limits

The Command Center uses a pinned local model.  A test with fake files can pass
while a real laptop fails because of a missing library, a small disk, a busy
port or a model that needs more memory than expected.  The model proof runs
one real check on the computer and saves the result.  The live resource guard
watches memory and disk while the model runs.

## Run one model proof

The proof uses the same runtime as the Command Center:

- it checks the saved system limits before anything starts;
- it downloads the pinned runtime and model only when the caller allows it
  (`allow_download=True`);
- without that permission, it writes an `unverified` card and changes nothing;
- it starts the model, sends one short prompt and reads the reply;
- it measures the start time, reply time, resident memory and disk space;
- it saves a private fit card at
  `.offgrid/command-center/model-proof.json`;
- it stops a model that the proof started, unless on-demand loading is off or
  the model was already running.

The Python entry point is
`offgrid.model_proof.run_model_proof(runtime, allow_download=False, ...)`.
`load_fit_card(root)` reads the saved card and `fit_card_summary(card)` returns
the short form for a "this model fits this laptop" panel.

The fit card has honest states:

| State | Meaning |
| --- | --- |
| `good` | The model answered and stayed under the saved RAM limit with room to spare. |
| `tight` | The model answered, but memory use is close to the limit. |
| `does_not_fit` | The model answered, but it used more memory than the limit. Pick a smaller model or raise the limit only if memory is free. |
| `unverified` | The proof did not run because the model is not installed and download was not allowed. |
| `not_proven` | The download, start or reply failed. The card keeps the reason and next step. |

A failed proof is never recorded as success.  Error text and previews are
short, cleaned and redacted.  The fit card is written atomically with owner-only
permissions where the operating system supports them.

## Live resource guard

After the embedded runtime starts, it starts a slow background guard.  The
guard checks the child process and the app folders every two seconds by
default.  It samples:

- resident memory (RSS) of the model process;
- disk space used by the OffGrid model, runtime and command-center folders;
- free disk space on the drive that holds the app;
- battery charge and temperature when Linux sysfs reports them easily.

If memory use is above the saved RAM limit, if app data is above the saved disk
limit, or if free disk space falls below 0.1 GB, the guard:

1. records one bounded event in
   `.offgrid/command-center/guard-events.jsonl` (at most 100 events and 64 KB);
2. stops the model process safely and closes its log;
3. sets the runtime state to `error` with a plain message;
4. shows the guard state and last metrics in `status()["guard"]`.

The event log holds only numeric metrics, allowed reason names and a short
redacted message.  It does not hold prompts, replies, tokens or keys.  A
normal stop does not add an event.  If the event cannot be written, the model
is still stopped and the status reports `log_error`.

The guard is best effort about hardware readings.  When a platform cannot
report a value, the value is `null`; the guard does not guess.  Memory and disk
checks use standard-library calls on Windows, Linux and macOS.

## Test hooks

`ResourceGuard` accepts injected samplers and a clock, and the embedded runtime
accepts the same samplers through keyword arguments.  Tests can feed exact
memory, disk, battery and temperature values and trigger a limit stop without
starting a real model.  A passing fake test does not prove the real engine;
run one real proof on each computer class you support.

## Limits of this feature

- The guard watches the model child process, not every tool or browser process.
- The disk check counts the managed model, runtime and command-center folders.
  It does not scan the whole workspace.
- This is a safety aid, not a replacement for the operating system's memory
  and disk controls.
- Model speed and memory use depend on the computer.  Use the saved fit card
  to choose a model that fits.
