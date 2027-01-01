# Run OffGrid as a phone hub with Termux

This path turns an Android phone into a small OffGrid server for other devices
on the same private network. It is the no-root, no-wipe path: it is for a phone
that has been factory reset, has no Google account, and should not be rooted,
unlocked, flashed, or wiped again.

Termux is a normal Android app. Installing it does not modify the system
partition. OffGrid stays inside the Termux home or the extracted portable
folder. No Google account, Play Store, Play Services, or Google API key is
needed.

> The hub is keyed Studio over plain HTTP on the local network. The key protects
> the sign-in and API, but it does **not** encrypt traffic. Use a trusted Wi-Fi
> network, do not forward the port from your router, and stop the hub when you
> are finished.

## What you need

- A 64-bit Android phone. OffGrid's local engine does not support 32-bit
  Android.
- The 0.5B starter model is the practical choice with 2–4 GB of RAM. On a
  6 GB phone, the tested phone-hub model is **Qwen3.5-2B** (Q4_K_M, 1.27 GB
  download, Apache 2.0) at 2k context. The 3B model needs roughly 6 GB and is
  a tight fit. See [Phone-hub tier](MODEL_KITS.md#phone-hub-tier-qwen35-2b-tested-december-28-2026).
- Termux installed from **F-Droid**, not the outdated Play Store build.
- The OffGrid portable ZIP, or a source checkout, on the phone.
- The phone and the device you will use to reach it on the same Wi-Fi, or the
  other device connected to the phone's hotspot.

### Phone-hub model tier (measured on a real phone)

| Phone RAM | Model | Download | Notes |
|---|---|---|---|
| 2–4 GB | Qwen2.5-Coder-0.5B starter (Q4_K_M) | ~0.4 GB | fastest and lightest |
| 6 GB (5.62 GiB visible) | **Qwen3.5-2B** (Q4_K_M) | 1.27 GB, SHA-256 `0bfe35af…26cc` | 2k context, 13.7 s load, 3.7–4.4 tokens/s, 2.4 GiB peak RSS |
| 8 GB+ | 3B models | ~2 GB | only after a test on the exact phone |

A December 28, 2026 test on a DOOGEE S41 Max (Android 14, Unisoc T606, Termux
0.118.3, Termux `llama-cpp` 1.1.1-1) loaded Qwen3.5-2B directly in
`llama-server` (port 8080) in 13.7 s on 8 threads with
`-c 2048 -ngl 0 --jinja --reasoning off`. A 113-token status question was
answered correctly in 13.3 s (7.9 s to first token); generation ran at
3.7–4.4 tokens/s. The model stayed in about 2.4 GiB of real RAM and swap use
did not grow. This test drove `llama-server` directly; the keyed hub and Studio
were not part of it.

Heat is the limit: 282 s of continuous generation took the skin to 53.5 °C, the
SoC to 76.4 °C and Android thermal status to 2 (moderate), while draining
59.1 mAh on a 2.5 W USB port. Keep hub answers short, use a wall charger for
long use, and do not promise continuous generation on this tier. Full numbers,
the exact command and the known misses are in
[MODEL_KITS.md](MODEL_KITS.md#phone-hub-tier-qwen35-2b-tested-december-28-2026).

## 1. Install Termux without Google services

1. On another computer, download the F-Droid APK from <https://f-droid.org/>.
   Copy it to the phone with a USB cable or an SD card.
2. On the phone, open the APK from Files. If Android asks, allow that file
   manager to install unknown apps. This is a per-app Android permission; it
   does not require a Google account.
3. Open F-Droid, let it refresh, and install **Termux**. F-Droid may also offer
   **Termux:Boot**; install it only if you want the hub to start after a reboot.
4. Open Termux once so Android finishes setting up its private home directory.

If the phone has no browser and no file manager, install the APKs from a
computer over USB with Android's `adb install` command. Developer options and
USB debugging are local Android settings; they do not require Google either.

You do **not** need Termux:API for the wake lock. `termux-wake-lock` and
`termux-wake-unlock` are part of Termux's normal tools.

## 2. Put OffGrid on the phone

Copy the portable ZIP to the phone, then in Termux:

```console
termux-setup-storage
cd ~/storage/downloads
unzip offgrid-0.1.0-portable.zip
cd offgrid-0.1.0
```

The extracted folder name depends on the release. If `unzip` is missing, run
`pkg install unzip`.

Install OffGrid's Android dependencies and download a model:

```console
sh scripts/termux_setup.sh
```

This installs Termux's `python` and `llama-cpp` packages, then opens the normal
setup page. The page uses Termux's native `llama-server`; it deliberately does
not download the glibc desktop engine. The model is stored in the OffGrid
folder and works offline afterwards.

Keep Termux open during the first model download. If the browser does not open
automatically, copy the printed `http://127.0.0.1:...` address into the phone's
browser.

## 3. Start the always-on hub

```console
cd ~/storage/downloads/offgrid-0.1.0
sh scripts/termux_hub.sh
```

On the first start the script:

- creates a private state directory at `$HOME/.offgrid/termux-hub`, with the
  Studio key at `$HOME/.offgrid/termux-hub/studio-key` and mode `0600`;
- binds Studio to `0.0.0.0:8099` instead of loopback;
- starts Studio in chat-only mode, so the phone runs only the hub and the AI;
- starts the model server with `--reasoning off` when the engine supports it
  (set `OFFGRID_REASONING=auto` to keep thinking), so thinking models such as
  Qwen3.5-2B give short direct answers instead of spending the reply budget on
  hidden reasoning;
- starts Studio with `--access-key-file`, so every remote client must sign in;
- asks Termux for a wake lock, and warns if Android refuses it;
- supervises Studio and restarts it after an unexpected exit;
- tracks the Studio child and the model server it starts when no peer answers,
  so `--stop` can end all of them;
- writes `studio-hub.log`, `supervisor.pid`, `studio.pid` and, when it started
  a model server, `llama.pid` in that private state directory. PID files carry
  a boot ID and process start time, so a stale PID from before a reboot is
  ignored rather than killed.

The launcher starts Studio at once on all interfaces and runs a small watcher.
It checks every 10 seconds. When the phone's Wi-Fi address appears, the
watcher prints `LAN ready: http://...` and posts a Termux notification with
the URL. If Termux:API is not ready yet, the watcher retries the notification.
It reports a changed address, and it reports the URL again after the network
goes away and returns. If the address is missing for 60 seconds, it replaces
the LAN URL notification with one that says the hub is on the phone only and
asks you to turn on Wi-Fi. Each notification call has a 10-second timeout, so
a stuck Termux:API call cannot stop the watcher. Android 10 and later do not
let a normal app turn Wi-Fi on, so keep Wi-Fi on and let the phone reconnect.
After a reboot the hub starts before the phone joins Wi-Fi; the watcher reports
the LAN URL when the network is up, even if the address is the same.

### The hub phone runs only the hub and AI

By default Studio starts in chat-only mode. The phone signs clients in, shows
the chat page and calls the local model. It does not start the planner, coder,
reviewer, tester or lead, and it does not run tools, edit files, run shell
commands, control Home devices, run training or open the Phone gateway. Use a
laptop or desktop for code changes.

### Put the model on a stronger machine

The phone can stay the hub while a mini PC or another computer runs a larger
model. OffGrid calls the other computer a **fleet peer**. The phone keeps the
page, key, sign-ins and battery guard. The peer does the model work. The phone
starts its own model only when no peer answers; while a peer answers, the
phone model stays off to save RAM and battery. If every peer stops answering,
the hub starts the phone model in the background, so the next chat can fall
back to it.

On the stronger computer, start its model and share it on the private LAN:

```console
./OffGrid.sh fleet serve
```

On Windows, use `OffGrid.bat fleet serve`. It prints the LAN address and a
shared token. That computer can use any local model server OffGrid supports,
such as llama.cpp, Ollama or LM Studio, so it can run a much larger model than
the phone.

On Windows, run this once in an elevated PowerShell in the OffGrid folder to
start the peer when the PC starts:

```console
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows_fleet_startup.ps1 -Install
```

The elevated installer registers an at-startup scheduled task that runs the
hidden wrapper as SYSTEM, so the peer is available before sign-in. Without admin
rights, `-SignIn` writes a per-user Startup shortcut instead. Both keep the
existing `.offgrid/fleet-token` and the saved port (`-Port <port>` for a custom
port), so the phone's saved peer and token keep working. The installer refuses
to run if the token file is missing, and it never makes a new token. It starts
`OffGrid.bat fleet serve` and starts it again if it exits. Use `-Status` or
`-Remove` to check or undo it; the log is `logs\fleet-peer.log`. The log does not
contain the token. Keep the PC's LAN address stable (for example with a DHCP
reservation) so the phone's saved peer address keeps working.

On the phone, in the same OffGrid folder, find and register the peer once:

```console
python3 -m offgrid fleet scan
```

Choose the peer and enter the shared token. The token is saved in
`.offgrid/fleet.json` with mode `0600`. If the scan finds nothing (guest Wi-Fi
and some VLANs block broadcast), add the peer by hand with the address that
`fleet serve` printed:

```console
python3 -m offgrid fleet add desk http://192.168.1.20:8776 --token <shared-token>
```

Then start the hub with fleet mode on:

```console
OFFGRID_HUB_FLEET=1 sh scripts/termux_hub.sh
```

`--status` then reports `compute: fleet mode`, checks each registered peer,
for example `peers: ok desk http://192.168.1.20:8776 191 ms`, and says whether
the phone model is off while a peer answers. The Studio page uses the peer
model for chat. Each chat reply ends with a line
that says which computer ran it, such as `Computed on desk (LAN peer)`. If a
registered peer does not answer, the reply says `Computed on this phone; desk
did not answer`. If no peer is registered, it says `Computed on this phone`.
The hub page says when fleet mode is on but no peer is registered. It shows
each registered peer as awake, asleep, or reachable with no model, and
refreshes that state every ten seconds. The hub reads the peer list when it
starts, so restart it after you add or remove a peer. A peer that fails a chat is skipped for 30 seconds, so a model server
that stopped does not slow every message. The hub checks the peers while it
runs, every `OFFGRID_HUB_FLEET_INTERVAL` seconds (default 10). While a peer
answers, the phone model stays off. When no peer answers, the hub starts the
phone model in the background for the next fallback. At the first hub start
the check runs before Studio opens, so a phone with no awake peer loads its
model before the first chat. When a peer returns, the hub stops the phone
model after an in-flight local chat finishes. To return to the phone model, stop
the hub and start it again
without `OFFGRID_HUB_FLEET=1`. For a boot start, add
`export OFFGRID_HUB_FLEET=1` before the `exec` line in the boot hook below.
Fleet traffic uses plain HTTP with a bearer token, so use it only on a trusted
private network. Public peer addresses are refused.

To let the phone run the full team again, start it with
`OFFGRID_HUB_CHAT_ONLY=0`:

```console
OFFGRID_HUB_CHAT_ONLY=0 sh scripts/termux_hub.sh
```

It prints an address like:

```text
  open: http://192.168.1.23:8099
  key:  /data/data/com.termux/files/home/.offgrid/termux-hub/studio-key
```

On the phone itself, open `http://127.0.0.1:8099`. From another device on the
same network, open the printed LAN address. Enter the key from:

```console
cat "$HOME/.offgrid/termux-hub/studio-key"
```

The key is never placed in the URL. Keep it private and do not paste it into a
browser address bar or a chat message.

Useful commands:

```console
sh scripts/termux_hub.sh --status
sh scripts/termux_hub.sh --stop
sh scripts/termux_hub.sh --sign-out-all
sh scripts/termux_hub.sh --help
```

`--status` prints the current address without starting anything, probes
Studio's `/health` endpoint on the loopback address, reports the mode recorded
when the hub started, shows the compute mode, asks each registered fleet peer
for its status, shows the saved sign-in limits, the defaults, or a warning
when the saved file is invalid, and reports leftover Studio/model processes if
the supervisor was killed. A running
supervisor with no health response is labeled as starting-or-failed, not as
reachable.
`--stop` stops the supervisor, its Studio child, the model server it started,
and releases only the wake lock this hub recorded. `--sign-out-all` asks you to
type `sign out all`, then stops the hub, clears every saved sign-in, and writes
a new access key; start the hub again after it. To use another port:

```console
OFFGRID_HUB_PORT=8100 sh scripts/termux_hub.sh
```

Then use `http://<phone-ip>:8100` on the other device.

### Add a home-screen shortcut on the phone

The shortcut uses the loopback address, so it works only on the phone itself.
In Termux, copy the key without printing it:

```console
termux-clipboard-set < "$HOME/.offgrid/termux-hub/studio-key"
```

1. Open Chrome on the phone and go to `http://127.0.0.1:8099`. The first visit
   asks for the key on the sign-in page, `http://127.0.0.1:8099/login`. Paste
   the key into the Access key field and tap **Open Studio**. Do not put the
   key in the address bar.
2. In Chrome's menu, tap **Install app** or **Add to Home screen**. Name the
   shortcut **OffGrid Studio** and tap **Add**.

The shortcut points to `http://127.0.0.1:8099` when you make it from the Studio
page. A shortcut made from the sign-in page also works: after sign-in, the
server sends the browser to Studio. The manifest and its PNG icons load
without sign-in. Update the hub first if the browser shows no install item,
then reload the signed-in page. This still needs a check on the real phone
browser.

The hub keeps the sign-in across a restart, including a battery pause. By
default a sign-in ends after 7 days without use, or after 30 days in total. To
keep this phone signed in, start the hub once with:

```console
sh scripts/termux_hub.sh --stay-signed-in
```

It saves ten-year limits in a private `session-limits` file under
`$HOME/.offgrid/termux-hub`. Every later start reads that file, including a
manual start from a new Termux session and the boot hook, so the sign-in does
not fall back to 30 days. The flag wins over the environment, the environment
wins over the file, and the file wins over the defaults. If the hub is already
running, the flag saves the limits and exits; stop the hub, then start it again.
Check the saved values from a new Termux session with
`sh scripts/termux_hub.sh --status`.

The browser cookie is renewed each time Studio opens, so the browser's 400-day
cookie limit does not end a session that is used. If a session does end, open
the shortcut and enter the key once. Studio keeps only hashed session tokens in
`$HOME/.offgrid/termux-hub/studio-sessions.json`.

To sign out every device and make a new access key, run this from a new Termux
session:

```console
sh scripts/termux_hub.sh --sign-out-all
```

It prints a warning and asks you to type:

```
sign out all
```

Nothing changes until you type that phrase. Press Enter with no text, or type
anything else, to cancel. To skip the question in a script, add `--yes`:

```console
sh scripts/termux_hub.sh --sign-out-all --yes
```

After you confirm, it stops the hub, removes every saved sign-in, and writes a
new key to `$HOME/.offgrid/termux-hub/studio-key`. Start the hub again. Every
device must enter the new key. The old key and the old sessions no longer work.

Anyone who can open the unlocked phone can use the signed-in Studio. Lock the phone, and tap **Log out**, then confirm, before you lend it to another person.

### Voice chat

In the Studio badge, tap **Voice**, then **Start listening**. Say **“Hey
OffGrid”** or **“Hey Studio”** and your message; Studio sends it to the local
chat and reads the reply aloud. The page keeps the screen awake while voice is
on, so the phone can stay on the wall. Tap **Stop** to release the microphone
and let the screen sleep.

Voice uses Chrome's speech recognition and speech synthesis by default. It may
need a network connection and a speech service; a de-Googled Chrome without one
shows that voice is unavailable. The typed chat works without either.

For a local wake word, push-to-talk and local spoken replies on the phone,
install the helper, the small wake model and the small reply voice:

```console
sh scripts/termux_voice_setup.sh --install --wake-model --tts-model
```

`--tts-model` downloads the pinned English Piper voice and its pronunciation
lexicon and checks their SHA-256 before use. The hub starts the loopback voice
helper with Studio when `scripts/termux_voice.sh` is present (set
`OFFGRID_HUB_VOICE_AUTOSTART=0` to turn this off), or you can run
`sh scripts/termux_voice.sh --start`, `--status` or `--stop` yourself. The
helper serves local speech-to-text, wake and `POST /tts` WAV replies on
`127.0.0.1:8100`. Studio plays local WAV replies when ready and shows a short
note while falling back to browser speech. Tap **Local wake** in the Voice
panel to listen for **“Hey OffGrid”**. Chrome speech remains the fallback for
**Start listening**. See [WALL_PHONE.md](WALL_PHONE.md) and
[TERMUX_FEATURES.md](TERMUX_FEATURES.md#3-local-spoken-replies).

## 4. Keep it running

Android may stop background apps even when a wake lock is held. For a phone
used as a hub:

- Leave Termux open and keep its notification visible. Do not swipe Termux away
  from the recent-apps screen.
- Disable battery optimization for Termux: open Android Settings → Apps →
  Termux → Battery and choose **Unrestricted** (the exact wording varies by
  vendor). Also disable any vendor "deep sleep" or "app cleanup" rule.
- You can run the hub on the phone's internal battery for a while. It is not a
  hard real-time server: the battery guard pauses Studio at 20% and resumes at
  30%, so the phone can ride out a short power cut without a UPS or spare
  battery. For a long session, keep a charger connected; phone inference is
  CPU-only and warms the device.
- If the phone sleeps and the hub stops responding, check the battery setting
  first, then `~/offgrid-0.1.0/logs/boot.log` for a boot start and
  `$HOME/.offgrid/termux-hub/studio-hub.log` for Studio output.

### Battery and thermal guard

The hub reads Android battery state and pauses Studio instead of running the
battery flat or hot. Defaults:

- pause at or below 20% and resume at or above 30%;
- pause at or above 45 C battery temperature and resume after it cools to 40 C;
- pause when Android reports battery health `OVERHEAT`, `COLD`, `DEAD`, or
  `OVER_VOLTAGE`; those are unsafe states, not healthy readings;
- while charging at 80% or more, post a high-priority Termux notification and
  print a reminder to unplug near 80% unless a charge switch is configured
  (see below).

The unplug reminder needs `termux-notification` from **Termux:API**. It posts
once for each charge cycle, retries on the next check if delivery fails, and is
removed after the phone is unplugged. It also posts while the battery guard has
paused the hub for heat.

It tries `termux-battery-status` first. That needs both the **Termux:API** app
from F-Droid and the matching package in Termux:

```console
pkg install termux-api
```

If Termux:API is absent, fails or returns an unusable value, the guard falls
back to Android's `/sys/class/power_supply` files when the phone exposes them.
A vendor build that puts them elsewhere can set `OFFGRID_POWER_SUPPLY_PATH` to
that directory. `probe` and `check` print a clear `termux-api fallback:` line
when this happens so the failed primary source is visible. If neither source
is readable, the hub warns once and keeps running without the guard rather
than pretending a missing reading is healthy. If the battery source exposes no
temperature sensor at all, the low-battery guard still works; a temperature
that is present but empty, null or unreadable is treated as unsafe.

A pause, resume or unavailable guard posts a Termux notification with the
reason when `termux-notification` is available. The last event is saved in
`guard-events.json` in the private state folder and shown by `--status` as
`last event: ...`; the watchdog treats a pause marker as paused, not a crash,
and Studio shows the reason in its guard banner. Run
`python3 scripts/termux_battery.py defaults --json` to print the shared guard
defaults, rules and state file paths. See
[TERMUX_FEATURES.md](TERMUX_FEATURES.md#8-visible-guard-pauses-and-chat-load-protection).

`--status` shows the battery and whether the hub would pause. It also reports a
pause already in progress.

To check the real phone before you rely on the guard, run the read-only probe:

```console
python3 scripts/termux_battery.py probe
```

It does not start the hub, write files, send notifications, or change charging.
It prints the selected source and raw value, percentage, temperature, charging
state, active policy, and guard decision (`ALLOW`, `WOULD PAUSE`, or
`UNAVAILABLE`). If the hub has a pause marker, the probe reads it and applies
the resume thresholds. Add `--paused` to test the resume thresholds by hand.
If Termux:API is missing, fails or returns an unusable reading, the probe
prints a `termux-api fallback:` note and names the `power_supply` source it
used instead. The probe
reads the same `OFFGRID_HUB_*` variables and `OFFGRID_POWER_SUPPLY_PATH` as the
hub, so you can compare a threshold change before you start the hub:

```console
OFFGRID_HUB_BATTERY_MIN=15 python3 scripts/termux_battery.py probe
```

Its exit status is 0 when the guard allows or is disabled, 10 when it would
pause, and 12 when the policy is invalid or an enabled guard has no battery
reading.

### Charge limit with a switched socket or relay

No unrooted app can stop this phone's own charging at a chosen level. This
DOOGEE S41 Max is a `user` build with no root shell. It does contain a hidden
Unisoc charger limiter, but the framework resource is disabled:
`com.unisoc:bool/config_limitChargerEnable` is `false`, with stop 60% and
restart 40%. Its configured control file is
`/sys/class/power_supply/battery/charger.0/stop_charge`, and adb is denied
access to `/sys/class/power_supply/battery`; no app-facing charge control is
exposed. Changing the resource needs a root resource overlay, which is not
available here; do not try to enable it by guessing. No usable vendor charge
limit is exposed in Settings.
Do not use `adb shell cmd battery unplug` or `dumpsys battery set ac 0`: they
only change the reported state and leave the charger on.

The hub can keep the phone plugged in when the charger is on a switched socket,
USB relay, or other controllable port. Give it two trusted commands:

```console
OFFGRID_HUB_CHARGE_OFF='curl -fsS "http://192.168.1.50/relay?state=off"' \
OFFGRID_HUB_CHARGE_ON='curl -fsS "http://192.168.1.50/relay?state=on"' \
sh scripts/termux_hub.sh
```

The hub saves both commands in a private `charge-config.json` with mode 0600
under `$HOME/.offgrid/termux-hub`. `--status` and `--stop` read that file, so
they work from a new Termux session or after a reboot. Start the hub again with
new commands to replace the saved ones. To disable switching, set
`OFFGRID_HUB_CHARGE_STOP=0` and start once, or delete the config file. The
switch also works when `OFFGRID_HUB_BATTERY_GUARD=0`; it reads the battery
separately from the pause guard.

The hub runs the off command at 80% while charging, and the on command at 75%.
It uses 80 and 75 by default:

```console
OFFGRID_HUB_CHARGE_STOP=80 \
OFFGRID_HUB_CHARGE_RESUME=75 \
sh scripts/termux_hub.sh
```

Both commands are required, or neither is used. They run with `sh -c` as the
Termux user, so use only commands you trust. `--status` shows the switch state,
the stop level and the resume level. The private state, config and switch log are
`charge-state`, `charge-config.json` and `charge-switch.log` under
`$HOME/.offgrid/termux-hub`.

When the hub stops, it tries to turn the charger back on. If Termux is killed
very hard, power may stay off; the next start restores it. If a command fails,
the hub warns and keeps running. If the phone still reports `CHARGING` after a
successful off command, the switch probably does not control that charger.
`--status` shows the same warning when Android still reports `CHARGING` or
`FULL` while the saved switch state is off.

On a rooted phone, the commands can write a vendor or kernel charging file
instead of a socket. File names and values differ by phone; check the vendor
documentation before you use them. A wrong write can stop charging until the
next reboot.

```console
OFFGRID_HUB_CHARGE_OFF='su -c "echo 0 > /sys/class/power_supply/battery/charging_enabled"' \
OFFGRID_HUB_CHARGE_ON='su -c "echo 1 > /sys/class/power_supply/battery/charging_enabled"' \
sh scripts/termux_hub.sh
```

A normal computer USB port cannot be switched by Android. Use a hub or relay
that can cut the port's power, or a smart socket on the charger. The phone
stays plugged in; the switch cuts power to the charger.

Thresholds can be changed for the phone or the session:

```console
OFFGRID_HUB_BATTERY_MIN=15 \
OFFGRID_HUB_BATTERY_RESUME=25 \
OFFGRID_HUB_MAX_TEMP_C=43 \
sh scripts/termux_hub.sh
```

`OFFGRID_HUB_BATTERY_MAX=0` disables the 80% reminder, and
`OFFGRID_HUB_CHARGE_STOP=0` disables charge switching while still restoring
power when the hub stops. The switch state and config live in
`charge-state` and `charge-config.json`; the config is readable only by your
Termux user. `OFFGRID_HUB_BATTERY_INTERVAL` sets the seconds
between checks (default 60).
Set `OFFGRID_HUB_BATTERY_GUARD=0` only if you deliberately want the old
unprotected behavior; the default is protected. A guard pause stops Studio and
the model server, releases the Termux wake lock so the phone can sleep, and
leaves the supervisor alive. It reacquires the wake lock and resumes when the
battery is charged or the phone is cooler. If Android suspends Termux during a
long pause, start the hub again after plugging in; automatic resume is best
effort because an unrooted app cannot wake itself from deep sleep. `--stop`
still stops a paused hub.

### Start after a reboot (optional)

Install **Termux:Boot** from F-Droid and open it once. Opening it clears
Android's stopped state so the boot receiver can run. Then create the boot hook:

```console
mkdir -p ~/.termux/boot
cat > ~/.termux/boot/offgrid-hub <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
set -u
cd "$HOME/offgrid-0.1.0" || exit 1
mkdir -p "$HOME/offgrid-0.1.0/logs" || exit 1
exec sh scripts/termux_hub.sh >> "$HOME/offgrid-0.1.0/logs/boot.log" 2>&1
EOF
chmod 700 ~/.termux/boot/offgrid-hub
```

The hook keeps the supervisor output in `~/offgrid-0.1.0/logs/boot.log`, so
the log stays with the install if the state directory moves. By default,
Studio's own output goes to `$HOME/.offgrid/termux-hub/studio-hub.log`;
`OFFGRID_HUB_LOG` or a custom `OFFGRID_HUB_STATE_DIR` moves it.

The hook reads the saved `session-limits` file, so after `--stay-signed-in` it
does not need any session variables. To change the limits for every start,
start the hub again with `--stay-signed-in` or edit that private file.

The hook does not call `termux-wake-lock`. `termux_hub.sh` takes the wake lock
after its first battery and thermal check, records it in the state directory at
`$HOME/.offgrid/termux-hub/wakelock` by default, and releases it when it pauses
or stops.
A lock taken by the boot hook would not have that record, so the battery guard
could pause the hub but leave the phone awake.

On the tested Android 14 phone, this hook started the hub after a reboot
without opening Termux.

The launcher starts at once and its watcher writes
`LAN ready: http://...` to `~/offgrid-0.1.0/logs/boot.log` when Android
reconnects, and posts a Termux notification with the same URL. If Termux:API
is not ready at boot, the watcher retries the notification. If Wi-Fi stays off
for 60 seconds, the watcher posts a "hub is on the phone only" notification
and asks you to turn Wi-Fi on. The boot hook does not wait for Wi-Fi; the hub
binds all interfaces and reports the LAN URL when the network is up.

The example assumes you copied the OffGrid folder into Termux's private home
(`~/offgrid-0.1.0`). That is more reliable at boot than `~/storage/downloads`,
because Android may not have mounted shared storage yet. To move it:

```console
cp -a ~/storage/downloads/offgrid-0.1.0 ~/offgrid-0.1.0
```

Termux:Boot is optional. Without it, start the hub manually after each reboot.
Android may delay boot scripts, and a vendor battery manager can still stop
them; this is not a guaranteed always-on service.

### Health check and automatic restart

The hub cannot report its own death, and Android can stop Termux. Run the
watchpet to check the hub from outside its process:

```console
sh scripts/termux_watchpet.sh --install
```

It schedules a Termux:API job about every 15 minutes. The job probes
`http://127.0.0.1:8099/health`. When the hub does not answer, it posts a
high-priority Termux notification and starts the hub again. If Termux was
killed, Android starts it for the job. It starts the hub in the last mode you
used: chat only or full team. The check does nothing while the hub is healthy
or paused by the battery guard. It also does nothing after you run
`--stop` or press Ctrl+C, because those write a `user-stopped` marker. Start
the hub yourself to clear that marker. A failed restart posts another alert
with the command to run by hand.

The job survives reboots. Android may delay it in Doze, so a stopped hub can be
down for up to about 30 minutes before the check runs. Force-stopping
Termux:API can cancel the job; if the checks stop, install the watchpet again.
This needs Termux:API.

Check, run, or remove the watchpet with:

```console
sh scripts/termux_watchpet.sh --status
sh scripts/termux_watchpet.sh --check
sh scripts/termux_watchpet.sh --remove
```

### Update from a signed release

Put the release ZIP and its two detached files in one folder on the phone, for
example `~/storage/downloads`:

- `offgrid-portable.zip`
- `offgrid-release.json`
- `offgrid-release.json.sig`

Then run the update from the current OffGrid folder:

```console
cd ~/offgrid-0.1.0
sh scripts/termux_hub.sh --update ~/storage/downloads/offgrid-portable.zip
```

The update checks the signature with the release key built into OffGrid. It
also checks the size and SHA-256 of the ZIP and every file in the install
manifest before it stops the hub. A bad or modified ZIP is refused with no
downtime. Use only a ZIP and release files from the same download; do not edit
or rename the signature files.

The update keeps the private state folder `$HOME/.offgrid`, the `models`
folder, logs, runtimes, `config.json`, `MODEL.txt` and other top-level files and
folders that are not part of the release. Files inside app folders from the
release, such as `offgrid/`, `scripts/` and `docs/`, are replaced by the new
release. It stops the old hub, puts the new app files in place, and starts the
hub again in the background. It waits for Studio's `/health` check. The saved
chat-only or full-team mode and the phone or fleet mode are used again. If you
use a non-default port, local-only mode, battery settings, charge switch, state
directory, key file, log file or session limits, set the same `OFFGRID_HUB_*`
variables as for a normal start.

If the battery guard pauses the new hub before Studio answers, the update is
kept and the hub stays paused until the phone is safe. If the new hub fails to
start, the update stops it, restores the previous app files and state, and
starts the previous hub again. The command exits with a non-zero status. If the
previous hub was stopped before the update, a failed update leaves it stopped.
If an unexpected error prevents automatic rollback, the output prints the
backup folder path; keep that folder and do not delete it. The update command
needs `scripts/termux_update.py` in the release.

Check the result with:

```console
sh scripts/termux_hub.sh --status
```

### Devices, HTTPS, shared chats, lock and backup

The hub has more controls than one section can hold. The full commands and
limits are in [TERMUX_FEATURES.md](TERMUX_FEATURES.md). Quick versions:

- **Pair another device without the owner key:** open **Hub → Devices** in
  Studio, or run `sh scripts/termux_hub.sh --pair "Kitchen tablet"`. List or
  revoke devices with `--devices`, `--revoke <ID>` or `--revoke-all`.
- **Optional HTTPS:** start with `sh scripts/termux_hub.sh --https` (also
  `OFFGRID_HUB_HTTPS=1`). Studio prints the certificate SHA-256 fingerprint;
  compare it in the browser warning. `OFFGRID_HUB_TLS_ADDRESS` chooses the
  private IP on the certificate, and `OFFGRID_HUB_HTTPS=0` turns the saved mode
  off. HTTPS is still LAN-only.
- **Shared chats:** **Hub → Chats** lists chats saved on the hub, lets another
  signed-in device continue one, and provides JSON export plus confirmed delete
  paths for chats and memory.
- **Wall lock:** **Hub → Wall lock** sets a quick PIN, auto-lock and a
  full-screen lock overlay with access-key fallback. It does not sign out other
  LAN devices.
- **Encrypted backup:** `sh scripts/termux_hub.sh --backup FILE` saves chats,
  settings, memory, peers, guides and battery settings in one encrypted file;
  `--restore FILE` restores it on a new phone. Details and exclusions are in
  [TERMUX_FEATURES.md](TERMUX_FEATURES.md#6-encrypted-backup-restore-and-phone-migration).
- **Read-only self-test:** `sh scripts/termux_hub.sh --self-test` or
  `python3 scripts/termux_selftest.py --json` prints a shareable report with no
  keys or tokens.
- **Phone peering:** `offgrid fleet add NAME URL [TOKEN] --mac MAC`,
  `offgrid fleet wake NAME`, and `offgrid fleet --fleet doctor` wake a sleeping
  PC and check firewall, token, model and a small chat. Peers reload live.
- **Chat load guard:** chats run one at a time with a queue, cancel and a
  cool-down after heavy jobs. See
  [TERMUX_FEATURES.md](TERMUX_FEATURES.md#8-visible-guard-pauses-and-chat-load-protection).

## 5. Network and security boundaries

- The hub listens on all interfaces (`0.0.0.0`) so other devices on the LAN can
  reach it. Studio refuses non-loopback clients unless an access key is set;
  the launcher always sets one.
- The connection is HTTP by default, so the access key, session cookie and
  chat text are not encrypted in transit. Use `--https` or
  `OFFGRID_HUB_HTTPS=1` to serve Studio over a local self-signed certificate;
  the browser shows a warning, and you compare the printed certificate
  fingerprint. Plain HTTP is still for trusted private networks only.
- Do not port-forward `8099` on your router and do not expose it through a
  tunnel. The hub is for the LAN, not the public internet.
- Guest Wi-Fi and router "AP isolation" block device-to-device traffic. Use the
  main Wi-Fi network or the phone's own hotspot.
- `$HOME/.offgrid/termux-hub/studio-key` must stay mode `0600`. If Studio says
  the key is not private, run
  `chmod 600 "$HOME/.offgrid/termux-hub/studio-key"` and start again. Keep the
  state directory out of `~/storage` shared storage, where Unix modes do not
  apply.
- The separate **Phone** page is optional. It uses its own one-time pairing code
  and never forwards the Studio access key. Starting it is a separate action in
  Studio.

### Remote access over an outbound tunnel (opt-in)

`offgrid.remote_access` adds an opt-in remote-access path that needs no inbound
port and no router change, so it works behind Starlink CGNAT. It does not open
Studio port `8099` to the internet, and it does not forward every path to the
hub: only the path prefixes you allow are forwarded.

Use it from the command line (run from the hub workspace):

```
offgrid remote setup --channel home-hub --relay-url https://relay.example.com
offgrid remote setup --local-base-url http://127.0.0.1:8775 --allowed-path /phone/api/status
offgrid remote serve-tunnel
```

`offgrid remote setup` prints the hub and phone tokens for you to copy to the
phone by hand; `offgrid remote status` never shows them. `offgrid remote alert`
(send a tiny text alert), `offgrid remote video FILE --explicit` (send one
video chunk on purpose) and `offgrid remote flush` (retry waiting alerts) use
the same settings. Tokens stay in the private state file.

Remote status and tiny alerts are also on the hub HTTP routes and the Phone
page. Studio (owner or paired-device sign-in) serves `GET /v1/offgrid/phone/remote` and
`POST /v1/offgrid/phone/remote/alert` with a JSON body `{"title", "text",
"level"}`. The Phone server serves `GET /phone/api/remote` and
`POST /phone/api/remote/alert`; a paired phone cookie or a loopback client
(such as the hub's tunnel worker) may use them. The Phone page shows the
tunnel state, the data budget and a tiny text alert form. To reach the Phone
server through the tunnel, set `--local-base-url http://127.0.0.1:<phone
port>`; the default allowlist includes `/phone/api/remote` for this.

The Phone page (`/phone/`) uses a bright-first theme that follows the system
light/dark setting. Its dashboard has owner-arranged tiles (defaults: battery
%, water gallons, indoor temp, armed state), a **Customize** mode to move,
remove and add widgets from the tray, and saves the order in the phone's
`localStorage`. Readings show real units only; temperature and propane stay
separate, and missing readings show `—`. Arm and disarm from the phone writes
`.offgrid/house-state.json` through `POST /phone/api/armed`; Command Center
uses the same file through `GET /api/house` and `POST /api/house/armed` and
shows matching Arm/Disarm controls on the Control and Security views. Command
Center rereads the shared state when you open those views, refresh, focus or
return to the window, and every 15 seconds while the page is visible. Optional
Scout companion images are read from `files/scout-assets/` (image files only)
through `GET /phone/api/scout` and `GET /phone/scout/<name>`; when the folder is
missing, the companion text still shows without an image.

- **Outbound tunnel:** the hub dials out to a relay and long-polls it over
  HTTPS, waiting 20 seconds per poll by default. The relay forwards `GET` and
  `POST` requests to the private local hub address you set and returns the
  answer; the hub never listens for the phone. `TunnelRelay` is a loopback-first
  reference relay; put a public relay behind HTTPS. Non-loopback relay URLs must
  be `https://`; plain `http://` is allowed only on loopback for tests. Hub and
  phone use separate bearer tokens, which `snapshot()` never shows
  (`setup_info()` and `remote setup` are for the owner only). The relay refuses
  unknown methods, `..`, `//` or query paths, answers over 64 KiB, bodies over
  their small caps and wrong tokens. `RemoteAccess.start_tunnel()` runs the
  outbound worker with 1, 2, 4 ... up to 60 second backoff while the relay is
  down. When the budget cannot cover the next poll, the tunnel state becomes
  `paused_budget` and the worker stops; run `offgrid remote serve-tunnel` again
  after the limit resets or you raise the plan.
- **Path allowlist (loopback safety):** only paths matching `allowed_paths` are
  forwarded. A new workspace allows only `/phone/api/status`,
  `/phone/api/home` and `/phone/api/remote`. Pairing and sign-in routes (`/phone/pair*`,
  `/phone/field-pair*`, `/phone/secure*`, `/phone/api/field-pair*`,
  `/phone/api/secure*`) are always refused, and the whole-server prefix `/` is
  rejected. Set each prefix on purpose with `--allowed-path`; for example, Studio
  on port `8099` is reachable only if you add its paths and set
  `--local-base-url http://127.0.0.1:8099`. The allowlist is not a login: anyone
  with the phone token can use the allowed paths from anywhere through the
  relay.
- **Tiny text alerts by default:** `send_alert(title, text, level)` builds a
  text-only alert of at most 512 bytes on the wire (60-character title,
  160-character text; longer text is trimmed and reported with
  `truncated: true`). Delivery tries the local network endpoint first (no WAN
  data), then the tunnel. When the tunnel is down it uses the opt-in Meshtastic
  convoy radio queue (`offgrid convoy share alerts on`), and if that is not
  ready it saves the alert in a small local outbox. `flush_pending_alerts()`
  retries the LAN and tunnel later and keeps alerts added while it runs.
- **Video only on explicit request:** `send_video(data, name=..., explicit=True)`
  (or `offgrid remote video FILE --explicit`) is refused unless the caller
  passes `explicit=True`. The chunk limit is 64 KiB on the metered plan and
  256 KiB on the unlimited plan (hard maximum 256 KiB). Video never enters the
  alert queue and never falls back to the radio. The relay holds at most one
  waiting chunk per channel; a second chunk is refused (`409` / `TunnelError`)
  until the phone pulls the waiting one.
- **Hard data-budget guardrails:** `DataBudget` stores daily and monthly limits
  in `.offgrid/remote-access/budget.json` with private permissions. The
  unlimited plan allows 20 MB/day and 400 MB/month; the metered plan allows
  5 MB/day and 40 MB/month. Hard ceilings are 50 MB/day and 1 GB/month. Every
  tunnel step is charged a conservative byte estimate before it is sent:
  256 bytes per poll, the alert, video or reply payload plus a 160-byte header
  allowance, and the request method, path and body plus a 96-byte allowance.
  Over-budget traffic is refused with `BudgetExceeded` (or an HTTP 429 tunnel
  reply) before a request reaches the local hub, and blocked attempts are
  counted. Local-network and Meshtastic paths do not use the budget. A failed
  tunnel attempt still counts, because the bytes may have left the device.
  Tunnel steps in one process share a budget lock, and separate processes that
  use the same workspace also share the lock file
  `.offgrid/remote-access/budget.lock` around every read, charge and save, so
  two hub processes cannot overshoot the limit together. File locks need a
  local filesystem; not every network share honours them. Phone pull requests
  (checking alerts and video) use the phone's data, not the hub budget.
- **Hardening and limits:** hub and phone tokens must be 16 to 128 characters,
  are compared in constant time, and an odd or non-ASCII sign-in header gets a
  plain 401. Relay hosts must be plain IP addresses or DNS names. The relay
  keeps at most 8 waiting requests per channel, removes a request whose caller
  stopped waiting when the hub has not taken it yet, answers a late reply with
  a quiet 200 so the tunnel stays up, and refuses to read unread bodies over
  64 KiB when a token is wrong. The relay and the phone client both
  re-check alert frames (known fields only, 60/160-character text, unknown
  levels fall back to `notice`), and the client refuses a reply status outside
  100-599. These changes have loopback tests, including an end-to-end child
  process that runs `offgrid remote serve-tunnel` while a phone client reaches
  the allowlisted `/phone/api/remote` route; they are not an independent
  security audit. Accepted limits: the relay still reads the traffic it
  forwards (use HTTPS and a relay you trust), tokens shorter than 16 characters
  are refused by the relay, the client and `configure()`, and a request already
  taken by the hub just before its caller stopped waiting can still be
  forwarded and charged.
- **Not repeated here:** QR pairing and WireGuard config generation are on the
  companion branch. This module does not install apps, run WireGuard, prove a
  real Starlink or Meshtastic radio path, or encrypt beyond TLS: the relay can
  read the requests it forwards, so use a relay you trust over HTTPS. Its
  pure-Python relay and tokens have not been independently audited.

## 6. Troubleshooting

**"run this inside Termux"** — the launcher is for Termux on Android, not a
desktop terminal.

**Python is missing** — run `sh scripts/termux_setup.sh`, or
`pkg install python` if setup was already completed.

**The address does not open from the laptop** — confirm both devices are on the
same network, the laptop is not on a guest network, the phone's VPN is off, and
you used the phone's Wi-Fi address rather than `127.0.0.1`. If the laptop is
connected to the phone's hotspot, use the hotspot address printed by the
launcher.

**The boot log has no LAN address** — Android may not have reconnected to
Wi-Fi yet. The hub starts at once on all interfaces; its watcher checks every
10 seconds and reports the LAN URL when the address appears. The watcher
retries the notification if Termux:API is not ready, and it reports the URL
again after Wi-Fi drops and returns, even if the address is the same. After 60
seconds without Wi-Fi, it posts a "hub is on the phone only" notification and
asks you to turn Wi-Fi on. Keep Wi-Fi on in Android settings; Termux cannot
switch it on in Android 10 and later. Run `--status` after Wi-Fi connects to
see the current address.

**The port is already in use** — stop the other process or choose another port
with `OFFGRID_HUB_PORT`.

**Studio says the access key file is not private** — run
`chmod 600 "$HOME/.offgrid/termux-hub/studio-key"`. Do not use a symlink for
the key file, and do not put the state directory under `~/storage`; shared
storage ignores Unix modes.

**The hub stops when the screen turns off** — keep Termux in the foreground,
check that startup did not warn about the wake lock, and set Termux's battery
use to Unrestricted. If Termux is killed only during long inference on Android 12+,
check whether the phone's OEM treats it as a phantom process; the workaround
varies by Android version and vendor, so verify it for this phone rather than
assuming the Android 12 setting applies.

**The llama.cpp engine fails with `cannot locate symbol`** — a fresh Termux
bootstrap can include an older C++ runtime than the current `llama-cpp` package
needs. `scripts/termux_setup.sh` now upgrades `libc++` automatically. If the
error remains, run `pkg install -y libc++` and start the setup again.

**Studio says it cannot reach port 8080 while the model is on 8089** — the
shell launchers now pass the live model endpoint to Studio. Re-extract the
current portable ZIP, or start the hub with the updated `launch/offgrid.sh`.

**The model is slow or the phone gets hot** — use the 0.5B model or the tested
Qwen3.5-2B phone-hub model, keep the phone charged, and avoid long 3B or long
2B sessions on a small phone. In the December 28, 2026 DOOGEE S41 Max test,
282 s of continuous Qwen3.5-2B generation took the skin to 53.5 °C, the SoC to
76.4 °C and Android thermal status to 2 (moderate), so keep hub answers short
and expect throttling on long runs. This is CPU inference, not a desktop GPU.
See [MODEL_KITS.md](MODEL_KITS.md#phone-hub-tier-qwen35-2b-tested-december-28-2026).

## 7. What still has to be tested on the actual phone

These are device checks, not things the desktop test suite can prove:

- [ ] Install F-Droid and Termux from APKs with no Google account or Play
  Services, then open Termux successfully.
- [ ] Run `termux_setup.sh` and complete the model download with the screen
  locked and unlocked.
- [ ] Start the hub, confirm `--status` reports the process and a healthy
  Studio, confirm the key at `$HOME/.offgrid/termux-hub/studio-key` is mode
  `0600`, and confirm a browser on another device reaches Studio on port 8099.
- [ ] Check `~/offgrid-0.1.0/logs/boot.log` for a wake-lock warning after a
  boot start, or the startup output for a manual start; if Android refuses the
  lock, battery/always-on behavior is not guaranteed.
- [ ] From a laptop on the same Wi-Fi, load the LAN URL, reject a wrong key, and
  sign in with the correct key.
- [ ] From the phone browser, load `http://127.0.0.1:8099` and use Studio.
- [ ] Send a prompt and receive a complete model response from the laptop while
  the phone screen is off for at least 10–30 minutes.
- [ ] Reboot the phone: test manual start, then Termux:Boot if installed.
  Confirm the hub comes back and `~/offgrid-0.1.0/logs/boot.log` shows the
  start and `LAN ready: http://...`. Confirm stale PID files from before the
  reboot do not stop startup and do not target an unrelated process.
- [ ] Reconnect Wi-Fi after a router restart, confirm the printed address still
  works, and confirm a changed phone IP is reflected by `--status`.
- [ ] Test `--stop`, `--status`, a second start while already running, a stale
  PID file after a forced kill, and `--stop` when no hub is running.
- [ ] Confirm a remote device without the key cannot read Studio, and that the
  key does not appear in URLs, `~/offgrid-0.1.0/logs/boot.log` or
  `$HOME/.offgrid/termux-hub/studio-hub.log`.
- [ ] Run `python3 scripts/termux_battery.py probe` and confirm the source, raw
  value, percentage, temperature, charging state and guard decision match the
  phone's battery screen; repeat with a changed threshold. Then check
  `--status` reports battery percentage, charging state and temperature; run on
  battery below the resume threshold and confirm the hub pauses Studio, then
  charge above the resume threshold and confirm it starts again, or start it
  manually if Android suspended Termux during the pause.
- [ ] Check the 80% charging notification and the thermal pause with the real
  phone; battery temperature sensors are device-specific.
- [ ] Check battery drain, phone temperature, and whether the vendor battery
  manager kills Termux overnight; inspect `~/offgrid-0.1.0/logs/boot.log` for a
  boot start and `$HOME/.offgrid/termux-hub/studio-hub.log` for Studio output.
- [ ] Test a phone with **no browser and no Chrome** after the reset: install a
  browser APK over USB/adb, or confirm the phone's built-in browser opens the
  local page without a Google account.
- [ ] Test the hotspot case: connect the laptop to the phone's hotspot, then
  open the hotspot address printed by the launcher (`--status` after a restart
  should show the changed address).
- [ ] On Android 12+, test whether Android's phantom-process killer stops
  Termux during long inference. If it does, verify the workaround for this
  Android version and OEM (the setting changed across releases) before relying
  on it, then repeat the long-running test.
- [ ] If the Phone page is used, pair a second phone and verify the one-time
  code expires and the Studio key is not exposed there.
- [ ] Run `python3 scripts/termux_selftest.py` and check every PASS/WARN/FAIL
  line on the real device; share the report only after checking it has no
  secrets. Also test `--backup` and `--restore` across two phones, HTTPS
  certificate trust, wall PIN lock, local Piper replies, Wake-on-LAN and fleet
  doctor as listed in
  [TERMUX_FEATURES.md](TERMUX_FEATURES.md#what-still-needs-the-actual-phone).

## 8. Wall helpers and local voice

The companion guide [WALL_PHONE.md](WALL_PHONE.md) covers wall mode, local
push-to-talk speech, the phone-only hub and the measurement and repair tools.
For the short version:

- `sh scripts/termux_wall.sh` opens, restarts or checks the wall setup.
- `sh scripts/termux_voice.sh --start` runs the loopback local speech helper
  (or the hub starts it), after
  `sh scripts/termux_voice_setup.sh --install --wake-model --tts-model` and a
  speech-model download. The wake-model flag fetches the small English keyword
  spotter; `--tts-model` fetches the checked local reply voice. Use `--status`
  and `--stop` to check or stop it, and `--check-tts` to check reply speech.
- `OFFGRID_HUB_LOCAL_ONLY=1 sh scripts/termux_hub.sh` binds Studio to
  `127.0.0.1` and skips the LAN address.
- `python3 scripts/termux_bench.py` measures memory, battery, process RSS and
  chat latency.
- `sh scripts/termux_repair.sh` checks the hub and prints recovery steps.

**Local wake** listens for **“Hey OffGrid”** with the local keyword-spotting
model and starts a local push-to-talk recording. **Local talk** records one
message directly. When the local reply voice is installed, replies play from
local WAV audio; otherwise Studio shows a note and falls back to Chrome speech.
Chrome's speech service remains the fallback for **Start listening**, and the
typed chat works without either path. More detail is in
[TERMUX_FEATURES.md](TERMUX_FEATURES.md).

For one complete manual proof run on one real Android phone, follow
[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md). Start with
`sh scripts/termux_real_check.sh` for a read-only summary that writes no files.
## 9. Tier stacking from the phone

The phone is the always-on ears and mouth. Adding a laptop, Pi, mini PC, scrap
cluster or server as a LAN peer adds a thinking layer; it never replaces the
phone, which keeps alerts and voice.

- `offgrid tiers show` lists this phone's layer and each registered peer
  (`offgrid fleet add NAME --url http://LAN-IP:8776`).
- `offgrid tiers route "plan a refactor"` keeps alerts, status, reminders and
  short questions on the phone and hands hard or long questions to the next
  online layer on the local network. Add `--to pi` (or `scrap_cluster`,
  `mini_pc`, `server`) to ask for a layer kind.
- `offgrid tiers route "plan a refactor" --hand-down-from rack1 --reason "timed out"`
  moves a failed or busy question to the next lower online layer and finally
  back to the phone. Offline, overloaded, busy, hot (40 C or more) or low-battery
  (20% or less, not charging) peers are skipped. Alerts and voice commands never
  leave the phone.
- No higher layer online: the question stays on the phone and says so.
- Studio chat runs the router on every chat turn for the default model when
  fleet is on (chat-only and full team runner). Hard questions hand up to the
  chosen LAN layer; if that peer fails, the turn hands down to the next lower
  online layer and finally the phone. Named models stay local.
- No cloud, no account, no telemetry. Peers must be private LAN addresses.

`offgrid models pick` names the phone model (Qwen3.5-2B on 6 GB real RAM, 1.5B
fallback on 4-5 GB, 0.5B below that). Virtual RAM (zram) is never counted. Pass
measured numbers to apply the speed and heat guardrails, for example
`offgrid models pick --tokens-per-sec 3.2 --temperature-c 33`. The 1.5B fallback
is not bundled and has no pinned download: install a 1.5B Q4_K_M GGUF file by
hand. 3B is blocked on phones.

Studio chat scaling on the hub:

- **Context and memory:** `StudioChatRunner` keeps the newest turns, writes a
  deterministic local summary of older turns, retrieves the few older lines that
  match the question, and adds matching local memory notes when
  `.offgrid/memory.db` already exists (the Studio chat runner closes that
  database on server shutdown). The full team runner compacts the earlier
  messages from the hub request the same way and puts them in the planner
  briefing. `OFFGRID_CONTEXT=N` caps the context budget (phone hub default 5000
  characters).
- **Upgrade state:** the default model comes from the promoted model in
  `.offgrid/model-upgrades.json` when one is active; rollback switches the next
  turn back. Explicit model names win. OffGrid does not restart the model
  server or swap model files itself.
- **Burst queue:** `/v1/offgrid/guard` reports `backpressure` (idle, busy,
  cooling, full, queue depth and a retry estimate). A full queue returns HTTP
  429 with a dynamic `Retry-After` header. The full team runner also has its own
  queue guard, re-checks the throttle after it owns the slot, and raises
  `StudioBusy` on a full queue or wait timeout; the server returns that as the
  same 429 shape. With the full team runner, the hub and the runner share one
  throttle and one queue guard. Non-stream replies and the final streaming
  chunk include `meta` (`tier` and `model_selection`).
- **Thermal/battery throttle:** battery at or below 20% (not charging) or 40 C   or more pauses heavy chat with HTTP 503 and a plain message; below 30% battery
  (not charging) or above 35 C caps replies at 96 tokens. The throttle is
  checked again when a queued chat gets the active slot, so a burst cannot run
  through a pause that started while it waited. The message says alerts and
  voice stay on. Throttling is automatic on Termux/Android;
  `OFFGRID_THROTTLE=0` turns it off and `OFFGRID_THROTTLE=1` forces it on.
  `/v1/offgrid/guard` includes the plain `throttle` status. Thresholds are
  OffGrid defaults, not a battery maker's limits.
- **Measured limit:** context compaction is wired into both Studio runners,
  but in the full team runner the compacted context reaches the planner
  briefing only; the default summary is extractive and retrieval is word
  overlap, not embeddings. The chat-only runner called directly (without the
  Studio server) is not throttled or queued by itself, and chat errors do not
  auto-revert a promoted model. A streaming reply that has already started
  reports a late pause or busy error as stream text with HTTP 200; a pause
  caught before streaming starts is HTTP 503.
