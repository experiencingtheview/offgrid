# Wall-phone mode and local voice

This is the companion to [TERMUX_HUB.md](TERMUX_HUB.md). Start the hub first.
All commands run inside Termux on the phone.

## Wall mode

1. Open `http://127.0.0.1:8099` on the phone and sign in with the Studio key.
2. In the Studio badge, tap **Wall**. Studio goes fullscreen and asks for a
   screen wake lock.
3. Tap **Exit wall** to leave. Android may still hide the status bars until the
   page leaves fullscreen; tap once more if the browser asks.

The wake lock is best effort. Android can still stop Termux when the battery is
low or the vendor battery manager is aggressive. Set Termux's battery use to
**Unrestricted** and keep its notification visible. See the battery and thermal
guard in [TERMUX_HUB.md](TERMUX_HUB.md).

The page links `offgrid.webmanifest`, so Chrome can install it with **Add to
Home screen**. The shortcut opens Studio standalone. The manifest uses the
existing `offgrid.svg` icon; some Android versions want a PNG icon for a full
install, but the shortcut and fullscreen mode still work.

### Helper commands

```console
sh scripts/termux_wall.sh status
sh scripts/termux_wall.sh open
sh scripts/termux_wall.sh restart
sh scripts/termux_wall.sh doctor
```

- `status` runs the hub's status report.
- `open` opens `http://127.0.0.1:8099/` with `termux-open-url`, then `am`.
- `restart` stops the hub and starts it again in the background with a log.
- `doctor` checks the hub, boot hook, open tools, key mode, disk and Python.

`restart` starts a new supervisor in the background. If Android later stops
Termux, use the watchpet or start the hub again by hand.

### Open the page after a reboot

Termux:Boot can run a small hook that waits for the hub and opens Chrome:

```console
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/offgrid-open <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
exec sh "$HOME/offgrid-0.1.0/scripts/termux_boot_open.sh"
EOF
chmod 700 ~/.termux/boot/offgrid-open
```

`termux_boot_open.sh` waits up to 60 seconds for `http://127.0.0.1:8099/health`,
then opens the page. It exits safely when the hub or the browser tool is
missing. Set `OFFGRID_BOOT_WAIT_SECONDS` to change the wait.

## Local voice and wake word

Studio has three local paths on the phone:

- **Local wake** listens for **“Hey OffGrid”** with a small sherpa-onnx
  keyword-spotting model. It streams 16 kHz audio to the loopback helper and
  starts a local recording when it hears the phrase.
- **Local talk** records one message and sends it to the same helper for local
  speech-to-text.
- **Local spoken replies** use a small English Piper voice on the helper. When
  it is not installed or not running, Studio shows a short note and falls back
  to browser speech.

Audio, transcripts and reply WAV files stay on the phone. Chrome's speech
recognition remains the fallback for **Start listening**; the local paths do
not need Google's speech service.

### Install the helper, wake model and reply voice

```console
pkg install python
sh scripts/termux_voice_setup.sh --install --wake-model --tts-model
```

The setup creates a private environment at `~/.offgrid/voice/venv` and installs
`sherpa-onnx`. `--wake-model` downloads the English
`sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` model (about 17 MB;
about 20 MB on disk) into `~/.offgrid/voice/wake`, checks its SHA-256, and
writes `keywords.txt` for **“Hey OffGrid”**. The model is Apache-2.0.
`--tts-model` downloads the small Piper voice and pronunciation lexicon into
`~/.offgrid/voice/tts`, checks their pinned SHA-256 values, and refuses a
mismatch. Omit `--tts-model` if you only want wake and speech-to-text; the
helper then keeps the browser speech fallback.

The setup does not download the speech-to-text model. Put a small sherpa-onnx
transducer model in `~/.offgrid/voice/model`:

- `tokens.txt`
- `encoder*.onnx`
- `decoder*.onnx`
- `joiner*.onnx`

Check what is installed:

```console
sh scripts/termux_voice_setup.sh
sh scripts/termux_voice.sh --check
sh scripts/termux_voice.sh --check-wake
```

`--check` prints speech and wake health as JSON; `--check-wake` prints only
the wake status; `--check-tts` prints only reply-voice status. They return
nonzero when a model or `sherpa-onnx` is missing. The wake model has its own
tokens, so you can install it without a speech model; the setup prints a
warning and still exits successfully when only the wake model is present.
**Local wake** needs the speech model to transcribe the command after the wake
word.

### Run it

The hub starts the helper with Studio when `scripts/termux_voice.sh` is
present and `OFFGRID_HUB_VOICE_AUTOSTART` is not set to `0` (or false/no/off).
To run or manage it yourself:

```console
sh scripts/termux_voice.sh --start
sh scripts/termux_voice.sh --status
sh scripts/termux_voice.sh --stop
```

A foreground helper still works with `sh scripts/termux_voice.sh`. It listens
only on `127.0.0.1:8100`. In Studio, tap **Voice**, then **Local wake**, and
allow the microphone. Say **“Hey OffGrid”**; when the helper hears it, the wake
stream stops and **Local talk** starts recording. Speak your message and tap
**Stop and send**. With the Piper voice ready, Studio plays the local WAV
reply; otherwise a short note says local speech is unavailable and the reply
uses browser speech unless **Speak replies** is off. Local wake asks the
browser to keep the screen awake while it listens; if Chrome hides the page,
it stops and you tap **Local wake** again.

You can also use **Local talk** directly without the wake word. To use Chrome
speech instead, tap **Start listening**; it keeps the original **“Hey OffGrid”**
and **“Hey Studio”** browser paths.

If the helper is not running, or the wake model is missing, Studio shows a
clear error and keeps the typed chat and Chrome fallback working. The helper
records nothing to disk.

For UI work without a model, run:

```console
sh scripts/termux_voice.sh --mock
```

`--mock` returns a fixed transcript and wake word and never loads a model.

### Wake phrase and privacy

The local spotter looks for the phrase in `~/.offgrid/voice/wake/keywords.txt`
while **Local wake** is on; it keeps no audio and writes no transcript. To use a
different phrase that the model's tokens can build, set
`OFFGRID_WAKE_PHRASE` and run `sh scripts/termux_voice_setup.sh --wake-model`
again. The setup prints an error when the phrase needs a token that the model
does not have. Do not edit `keywords.txt` with words that are not tokens from
this model; the spotter will not match them.

The browser sends raw 16 kHz PCM to the loopback helper in short chunks while
**Local wake** is on. The helper keeps the audio in memory and does not write
it to disk. Stop the helper with Ctrl+C when you do not need it.

### Why it is loopback only

The helper refuses any bind address except `127.0.0.1` or `localhost`. It also
sets CORS headers so the Studio page can call it from the same phone. Any web
page on the phone could call the loopback port while the helper is running, so
start it only when you use it and stop it with Ctrl+C. It does not expose the
model or the audio to another device.

## Phone-only hub

By default the hub listens on the LAN. To keep Studio on the phone:

```console
OFFGRID_HUB_LOCAL_ONLY=1 sh scripts/termux_hub.sh
```

The hub then binds `127.0.0.1`, prints the loopback address, and does not start
the LAN watcher. The key is still required, and `--status` warns when the key
file is not mode `0600`:

```console
sh scripts/termux_hub.sh --status
```

Other devices cannot reach the hub in this mode. That is the point. Do not use
it when a laptop needs the phone.

## Measure the phone

```console
python3 scripts/termux_bench.py
python3 scripts/termux_bench.py --json
```

The benchmark reports:

- available and total memory from `/proc/meminfo`;
- battery percentage, status and temperature from Termux:API or the readable
  power_supply files;
- the hottest readable CPU or SOC thermal zone from `/sys/class/thermal`;
- RSS for the supervisor, Studio and model PIDs in the hub state directory;
- one short, non-streaming chat request to Studio, with total latency.

Use `--no-chat` to skip the model request, `--pid NAME=PID` to add a process,
and `--state-dir` or `--key-file` when the defaults do not match. The latency is
the whole reply time, not first-token time. Run it on a cool phone with the
screen on, then again after ten minutes of use, to see heat and memory pressure.

## Offline translation and Spanish Field

The Phone Field page can show Spanish with its language selector. Studio,
Phone Home, AR Field and Command Center core navigation also have an offline
**English / Español** selector (`?lang=es` works too); long help text and
some live messages can stay English. Studio's **Translate** panel translates
short English and Spanish text with the local model, has a 200-byte mesh text
mode and can speak the result through the local voice helper. The local helper
`/tts` accepts `lang: "es"` when the optional Spanish voice is installed with
`sh scripts/termux_voice_setup.sh --install --tts-model-es`. No cloud service,
account or telemetry is used. Model translation, Spanish voice and
voice-to-voice translation are **roadmap** items and **not verified on phone
hardware** until a saved proof passes there; the UI shows a draft warning and
the status API marks them as roadmap. See [TRANSLATION.md](TRANSLATION.md).

## Repair check

```console
sh scripts/termux_repair.sh
```

The check is read-only for chats, models, keys and logs. It checks the repo,
Python, the hub syntax, `python3 -m offgrid doctor --json`, the hub status, the
key file mode, free disk, the hub log and the optional helpers. It prints next
steps. The full recovery steps are in
[PHONE_RECOVERY.md](PHONE_RECOVERY.md).

A model that fails to load is usually a missing or partial file. Re-run
`sh scripts/termux_setup.sh`, then check `python3 -m offgrid doctor`. Do not
delete the chat database or the Studio key while repairing the model.

## What is still device-only

Desktop tests cover the bridge in `--mock` mode, the keyword-spotter API with a
stub, the keyword builder, the scripts' syntax and the browser wiring. These
need the phone:

- installing `sherpa-onnx`, a real transducer model and the small wake model;
- the first real transcription, wake detection and their CPU and battery cost;
- fullscreen and the wake lock in the phone's Chrome;
- opening the page after a reboot with Termux:Boot;
- the vendor's battery manager and thermals during a long wall session.
