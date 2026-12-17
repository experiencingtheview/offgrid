# Troubleshooting

## `offgrid` says it cannot reach a model

Start one local OpenAI-compatible server, then run `offgrid doctor`:

```console
ollama serve
ollama pull qwen2.5-coder:7b

# or a downloaded llama.cpp build:
llama-server -m Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf --port 8080 --jinja
```

OffGrid probes ports 8080 (llama.cpp), 11434 (Ollama), 1234 (LM Studio), 8000
(vLLM), and 5000 (text-generation-webui) on loopback. A remote endpoint needs
`--allow-remote`.

## `offgrid demo` is the quickest check

It needs no model, downloads, account, or network:

```console
offgrid demo --no-color
```

If that succeeds, the package and orchestration work; a failure is about the
model server or your project.

## The installed wheel builds an incomplete USB bundle

This was a real defect before `0.1.0`: an installed wheel lacked `launch/`,
`scripts/`, `README.md`, and `LICENSE`, so `offgrid distribute --build`
succeeded with a zip that could not launch.

Reinstall the current wheel or run from a source checkout. The builder now
locates `share/offgrid` data files and fails with a clear list if any are
missing. To verify a build:

```console
mkdir -p /tmp/offgrid-work
cd /tmp/offgrid-work
offgrid distribute --build /tmp/offgrid-portable.zip
python3 - <<'PY'
import zipfile
names = set(zipfile.ZipFile("/tmp/offgrid-portable.zip").namelist())
for required in ("README.md", "LICENSE", "OffGrid.sh", "launch/offgrid.sh", "scripts/setup_usb.py"):
    assert any(name.endswith(required) for name in names), required
print("bundle looks complete")
PY
```

## The 35B model does not fit or is very slow

The 35B option is Qwen3.6-35B-A3B Q4_K_M, about 20.5 GB on disk. It is a
mixture-of-experts model with roughly 3B active parameters, but the full file
still has to be read and the machine should have about 32 GB of RAM. A 16 GB
machine should use `7b` or `14b`. CPU-only inference will be slow even when the
file fits; a fast disk and enough memory matter.

```console
python3 scripts/setup_usb.py --dry-run --model 35b
python3 scripts/setup_usb.py --target /media/USB/offgrid --model 35b
```

Model downloads are checked against a pinned SHA-256. A mismatch deletes the
partial download and reports the expected and actual hash.

## The 80B model does not fit or is very slow

The opt-in `80b` option is Qwen3-Next-80B-A3B-Instruct Q4_K_M, about 48.4 GB on
disk. It has 80B total parameters and roughly 3B active, but the full file
still has to be resident or readable. It needs at least 64 GB of RAM (96 GB is
recommended) and about 50 GB of free space. A 32 GB machine can only run it by
paging weights from disk, which is very slow and depends on a fast SSD; use
`35b` or smaller for that class of machine.

The wizard warns when the detected RAM is below 64 GB and checks free space
before starting the download. The direct builder does the same preflight; if
space is short, choose another target or free space and retry.

```console
python3 scripts/setup_usb.py --dry-run --model 80b
python3 scripts/setup_usb.py --target /media/USB/offgrid --model 80b
```

## The drive check says the USB stick is not exFAT

Large GGUF files cannot live on FAT32, which has a 4 GB per-file limit. Format
the drive as exFAT, then re-run the check:

```console
offgrid distribute --check-drive /media/USB --bundle dist/offgrid-portable.zip
```

The check also rejects a drive that is not writable or lacks space for the
bundle plus a 1 GB margin. For a full bundle directory, pass that directory as
`--bundle`; it checks every `.gguf` against the pinned model hash. A model with
no pinned hash cannot be verified and is rejected. The normal `--to` install
path performs the same check for mounted device roots and accepts the same
full-bundle directory, copying it after the check.

## A signed backup will not verify

A backup with `SHA256SUMS.sig` must be checked with the same key that signed it:

```console
offgrid protect --check --backup /media/USB --sign-key ~/.offgrid-backup.key
offgrid protect --restore /media/USB --sign-key ~/.offgrid-backup.key
```

If the key is lost, the signature cannot be verified. The key is deliberately
not stored in the backup. An unsigned backup still detects accidental change
through its hashes, but not deliberate rehashing.

## Restore refuses because files already exist

`protect --restore` is intentionally non-destructive. Move the old files, or
use `--force` only after you have checked what will be replaced:

```console
offgrid protect --restore /media/USB --workspace . --force
```

Use `--out` for a different kit path and `--model-out` for a different model
path.

## The local state directory has unexpected permissions

On POSIX, OffGrid creates `.offgrid` as `0700` and private files as `0600`. If
you created the directory yourself, fix it:

```console
chmod 700 .offgrid
find .offgrid -type f -exec chmod 600 {} +
```

Windows uses ACLs; POSIX mode bits are not the security boundary there.

## Fleet is on but peers do not answer

Fleet is off unless you pass `--fleet` or run `fleet serve`. Peers must be on a
private LAN, use the same shared token, and be reachable on port 8776 (with
8777 for discovery). Fleet traffic is cleartext HTTP, not TLS: do not expose it
to the internet.

## Fleet command execution is refused

Remote commands need `--fleet-exec` on the requesting run **and**
`--allow-exec` on the peer's `fleet serve`. If either side is missing, the
request is rejected rather than silently running locally. Commands also stay
inside the peer's workspace, require the shared token, and refuse destructive
operations such as recursive deletes, privilege escalation and publishing.

## Double-clicking `OffGrid.bat` opens nothing on Windows

The launcher now prints why it stopped and waits for a key press, but a window
that cannot start at all still closes quickly. Open a Command Prompt in the
bundle folder and run `OffGrid.bat` to read the message. The usual causes are:

- no Python 3.9+ installed, or only the Microsoft Store alias, which is not a
  working interpreter; install Python from python.org and tick "Add python.exe
  to PATH", or run `py -3 offgrid.pyz chat`;
- the `.bat` was run from inside the zip viewer, so `launch\offgrid.bat` was
  never extracted; extract the whole zip first;
- a stale `OFFGRID_PORT` points at a hung model server; unset it or run
  `offgrid doctor`.

The launcher prefers a bundled `runtime\python\python.exe`, then `py -3`, then
`python`, and only uses one that actually runs and is 3.9 or newer.

## Windows Smart App Control refuses the bundle

Files downloaded in a zip keep the Mark-of-the-Web, and Smart App Control only
trusts signed, reputable apps. Right-click the downloaded zip, open Properties
and tick Unblock before extracting. If it is already extracted, run this once in
the folder:

```powershell
powershell -Command "Get-ChildItem -Recurse | Unblock-File"
```

The portable zip runs your installed Python, so it needs no unsigned program.
The full USB bundle also ships `runtime/python/python.exe` and
`llama-server.exe`, which Smart App Control can refuse even after unblocking;
prefer the portable zip on those machines. Turning Smart App Control off is not
reversible without resetting Windows, so try unblocking first.

## `--speak` is silent

OffGrid uses a voice that is already installed; it does not bundle a TTS
engine. Check the engine directly:

```console
# macOS
say "hello"
say -v ?                    # list voice names

# Debian / Ubuntu Linux
sudo apt install espeak-ng
espeak-ng "hello"

# Windows PowerShell
Add-Type -AssemblyName System.Speech
(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices().VoiceInfo.Name
```

If `--voice` names a voice the engine does not have, the run continues and
prints one warning. Omit `--voice` to use the system default. `--speak` only
reads responses aloud; microphone input is not implemented there. See the next
section for the opt-in voice call.

## The voice call does not start or ignores the wake word

Voice mode is opt-in. Enable it with `offgrid voice call --enable-voice`, set
`"voice_call": true` in config, or set `OFFGRID_VOICE_CALL=1`. Check the
current state with `offgrid voice status`. The wake word defaults to
`hey offgrid`; set another phrase with `--wake-word`, `wake_word` in config, or
`OFFGRID_WAKE_WORD`. The simulated backend is deterministic and needs a script
(`--backend simulated --script FILE`, one utterance per line or a JSON list)
or `--utterance TEXT`; it uses no microphone. `--backend local` refuses because
real microphone capture needs microphone hardware, a local speech-to-text
engine and validation on real hardware, which this build does not provide.
If a dictated task says no local model is available, start your model server or
run `offgrid doctor`; `help` and `what can you do` work without a model. The
call uses the normal command policy; use `--no-shell` or an explicit `--auto`.
Calls are recorded in `.offgrid/voice/calls.jsonl` (mode 0600); read them with
`offgrid voice log`. See `docs/MISSION.md` for the hardware gap.

## A self-improvement request is waiting or broke the workspace

Nothing is applied until you approve it. List and inspect pending requests:

```console
offgrid improve
offgrid improve show ID
offgrid improve reject ID
```

If `approve` says the workspace changed after the proposal, the model tried to
overwrite a file you edited. Re-propose instead, or use `--force` only when you
intend to discard that later edit. If live verification fails, the request is
rolled back automatically. A successful application can be undone with:

```console
offgrid improve restore ID
offgrid improve undo
```

`restore` also refuses when those files changed after application; `--force`
discards those later edits. If a previous rollback was incomplete, inspect the
request under `.offgrid/self-improve/requests/ID/` and retry with
`offgrid improve restore ID --force`. These snapshots cover only the files in
that request, not the whole repository; keep using git or your own backup.

## A continuous maintenance pass reports FAIL

Run one pass with JSON output to see exactly which self-debug check failed:

```console
offgrid maintain --once --json
```

`workspace` or `state` failures are about local permissions or a missing
workspace. `requests` means a folder under `.offgrid/self-improve/requests`
cannot be read; inspect that request before deleting anything. `model` means the
local server is not answering or the configured model is unavailable. `disk`
means less than 1 GB is free. Maintenance still repairs state permissions and
prunes only old `rejected`, `restored`, or `rolled_back` requests; it never
removes pending or applied snapshots and never applies code. A failed `--improve`
pass leaves the workspace unchanged. With `--idle-only`, a skipped improvement
pass is not a FAIL; the health checks and housekeeping still ran.

## Maintenance skips the improvement pass

With `offgrid maintain --improve --idle-only`, the report can say
`not idle: ...` and skip the model pass while the machine is in use. Health
checks and housekeeping still ran. This is normal. Run without `--idle-only` or
wait for a quiet period; the gate looks at recent workspace activity and system
load.

## A command was refused

`ask` is the default and prompts for each shell command. `--auto` still refuses
destructive commands, and `--no-shell` disables the shell entirely. If a command
is blocked by a false positive, run the safe part yourself and report the rule
so it can be improved.

## The security review reports a secret

The finding masks the value, but the file still contains it. Remove it from the
file and, if it was a real credential, rotate it. Deleting the line is not
enough if it was committed or copied into a backup.

## A phone or laptop cannot pair

Check that the phone or laptop is on the same trusted local network, the
pairing server is running (`offgrid home pair serve`), and the address and port
printed by the server are the ones you opened. A pairing code expires (default
300 seconds) and works once; make a new one with `offgrid home pair code`.
`offgrid home pair status` shows pending codes and paired devices. If security
lockdown is active, the server refuses to start or stops, and returns 503:
check `offgrid security status`, then `offgrid security unlock` after you have
checked the machine. Key rotation clears all paired devices and codes, so pair
again. Pairing uses unencrypted HTTP on your local network: use only a network
you trust, check that your firewall allows the port on that LAN, and never
port-forward the port to the internet.

## Camera motion does not start

Run `offgrid home camera check` first. Motion capture needs a locally installed
`ffmpeg` and a local camera device. On Linux the device is usually
`/dev/video0`; pass another with `--device`. If capture fails repeatedly the
watch stops and records the errors in its summary. Close other programs that
may be using the camera. Motion is frame-to-frame brightness change only: it
does not recognize people, animals or threats, and lighting changes can trigger
false alarms. Frames and clips stay in the local evidence ledger; nothing is
uploaded.
