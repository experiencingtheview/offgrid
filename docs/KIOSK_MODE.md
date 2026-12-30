# Boot into OffGrid: kiosk mode

Kiosk mode makes OffGrid the screen a phone or home hub shows after it boots.
It has two tiers and one shared local state folder, `.offgrid/kiosk/`. It is
free, offline and local-only: no account, API key, telemetry, cloud call,
upload, price, checkout, hardware control claim, or silent delete. All state
stays on the device. The only HTTP use is loopback-only on `127.0.0.1`: the
`/health` check and the local `/api/kiosk/exit` route.

## Phone tier (DOOGEE, Termux)

The phone tier runs inside Termux. It does **not** root the phone, wipe the
phone, or unlock the bootloader. It starts OffGrid after boot, opens the
Command Center full screen, restarts it after a crash or hang, and lets the
owner leave kiosk mode only with the owner PIN or gesture.

### Guided setup

Start with the guide. It walks a beginner through each step in plain words.
An experienced user can skip ahead; the words stay direct and are never
toddler-talk.

```console
offgrid kiosk guide
offgrid kiosk guide --experience experienced
offgrid kiosk guide --experience experienced --from allowlist
sh scripts/termux_kiosk.sh guide --experience beginner
```

The guide covers these steps:

1. Check this phone in Termux.
2. Set the owner exit PIN or gesture.
3. Allow the companion apps: **Meshtastic**, **MeshCore** and **ATAK**.
4. Install the Termux:Boot hook for auto-start on boot.
5. Lock OffGrid to the screen with Android device-owner lock task, or screen
   pinning plus OffGrid as the home app when no device-owner admin is present,
   then record those steps with `confirm-lockdown`.
6. Open the Command Center full screen.
7. Check the 24/7 charging and heat guardrails.

Install Termux:Boot from F-Droid and open it once. Set Termux's battery use to
**Unrestricted**. Then run:

```console
OFFGRID_KIOSK_PIN=2468 sh scripts/termux_kiosk.sh install
sh scripts/termux_kiosk.sh lock-setup
sh scripts/termux_kiosk.sh confirm-lockdown
```

`install` saves kiosk settings, requires `OFFGRID_KIOSK_PIN` (4-8 digits) or
`OFFGRID_KIOSK_GESTURE` (for example `up,up,down,tap`), writes the allowlist
record, and creates one boot hook at `~/.termux/boot/offgrid-kiosk`. A
different existing hook is not overwritten unless `--force` is given; the
existing hook is then backed up and restored by uninstall. After install the
phone is **not** reported as locked down yet. Run `confirm-lockdown` only after
you finish the Android lock-task, home-app and escape-path steps. OffGrid
cannot verify Android lock task from Termux, so that command records the
owner's check, not an automatic test.

The default loopback URL is `http://127.0.0.1:8098/?kiosk=1`. The Command
Center page asks the browser for full screen and a screen wake lock when the
`kiosk=1` parameter is present. Non-loopback URLs are refused.

### Home launcher, device-owner lock task and the allowlist

The kiosk allowlist always contains OffGrid Command Center, **Meshtastic**,
**MeshCore** and **ATAK**. Removing a companion or adding Settings, a launcher,
System UI, the store, a browser, a phone or file app, Termux, or another phone
UI escape path is refused. Common names such as Google Chrome, Files by Google,
Phone by Google, and matching package names such as `com.android.chrome` or
`com.google.android.documentsui` are refused too.

On a phone with a device-owner admin app, run `sh scripts/termux_kiosk.sh
lock-setup`, set that admin, and allow OffGrid plus the three companion apps in
lock task mode. OffGrid prints the exact `adb shell dpm set-device-owner
COMPONENT` step when a component is saved with `--device-owner-component`.
Without a device-owner admin, Android lock task cannot be granted from Termux
alone; use Android's screen pinning and set OffGrid as the default home app.
The status command reports any missing escape-path control instead of claiming
the phone is locked.

`open` opens the Command Center full screen with `am start` or
`termux-open-url`. `status` prints the allowlist, exit gate, thermal report and
boot timing.

### Crash self-restart and boot loop

The boot hook runs `sh scripts/termux_kiosk.sh boot`. It starts the Command
Center with `--no-open`, waits for `/health` on the loopback address, records
the cold-boot time, opens the page, and watches the process. A crash restarts
it after 5 seconds. A hang, where health checks fail for 30 seconds by default,
stops and restarts it. The battery/thermal guard reuses
`scripts/termux_battery.py` while the Command Center is running: at 45 C or
above it stops the Command Center and waits until the phone cools to 38 C or
lower before starting it again, and it keeps the pause/resume hysteresis in
`.offgrid/kiosk/battery-pause`. Cold-boot timing uses `/proc/uptime` when the
phone exposes it, so the time starts at device boot; otherwise it starts when
the boot hook starts. The supervisor records its own PID and the child PID, so
owner exit and uninstall stop both.

### Exit only by owner PIN or gesture

`exit` accepts only the owner PIN or gesture. PINs and gestures are stored
only as salted PBKDF2 hashes, never as plaintext. Five wrong attempts cause a
30-second lockout; each later lockout doubles up to 15 minutes. A correct code
is refused while a lockout is active. The kiosk page also has a small **Owner
exit** corner control. It asks for the owner PIN or gesture and sends it to the
local loopback endpoint `/api/kiosk/exit`; the same lockout applies. On a
correct code the page asks the supervisor to stop, so the Command Center does
not restart. The Termux command works too:

```console
OFFGRID_KIOSK_PIN=2468 sh scripts/termux_kiosk.sh exit
```

`lock-setup` also lists the steps to exit and remove the device-owner admin.

### 24/7 charging and heat guardrails

A phone that stays plugged in all day should stay around 50-80% charge and
stay cool. The guardrails warn at the charge limit and throttle or pause heavy
work when the battery gets hot.

```console
offgrid kiosk guard --charge 85 --temp 41 --charging
offgrid kiosk guard --charge 80 --temp 46 --charging
offgrid kiosk thermal-report
```

- Keep the battery around 50-80%. Stop charging at the limit when a switch or
  smart plug can do it.
- An unrooted Android phone cannot stop its own charger. Use a smart socket, a
  charge switch, or unplug it at the limit.
- Charge and run the phone in a cool, shaded, ventilated spot. Do not cover
  it or rest it on bedding.
- At 40 C or above, the guard advises reducing heavy model work. At 45 C or
  above, pause heavy work and let the battery cool to 38 C or lower before
  resuming.

The 40 C throttle is advice from `offgrid kiosk guard`. The running phone
supervisor checks the same battery guard with `scripts/termux_battery.py` and
actively pauses the Command Center at 45 C and resumes it at 38 C. The thermal
report keeps the newest 50 readings, with no keys or chat text.

### Reversible uninstall

Uninstall turns kiosk mode off and removes only the OffGrid boot hook. Chats,
models, keys and backups stay in place.

```console
sh scripts/termux_kiosk.sh uninstall
offgrid kiosk uninstall-plan
```

Then set the normal home app again in Android Settings > Home app. If a
device-owner admin was set, remove it in Android Settings or with
`adb shell dpm remove-active-admin COMPONENT`. Termux:Boot, Meshtastic,
MeshCore and ATAK can be removed separately if wanted.

## Home hub tier

The home hub tier runs the Command Center as an autostart system service. It
starts straight to the Command Center with `--no-open` and no desktop, and can
open a full-screen browser display (`--display`) when a screen is attached.

```console
offgrid kiosk setup-home
offgrid kiosk home-install
offgrid kiosk home-install --apply
offgrid kiosk status
```

`home-install` writes service files under `.offgrid/kiosk/home-hub/` and saves
the current settings as the last-known-good config. `--apply` copies the
service file to the right autostart place and enables it:

- Linux: systemd user service `offgrid-command.service`; for boot before login,
  run `loginctl enable-linger USER`.
- macOS: LaunchAgent `com.offgrid.command.plist` with `RunAtLoad` and
  `KeepAlive`.
- Windows: startup command plus `schtasks` at logon. Use `ONSTART` from an
  elevated shell for boot before login.

The service runs `offgrid kiosk home-run`. It watches the Command Center
process and the loopback `/health` endpoint. A crash restarts it. A hang, where
health checks fail for the configured hang timeout, stops and restarts it. The
watchdog records the boot start and first healthy time. On Linux and Windows it
subtracts the system uptime so the timing starts at device boot; when uptime is
unknown it starts at service start. The result is reported as
`Cold boot to Command Center: N s (target 90 s).` The last-known-good snapshot
is updated when the service first becomes healthy, so a broken but readable
config does not replace the last config that actually ran.

If a service fails, status is plain and says what failed and what to do next:

```console
offgrid kiosk status
offgrid kiosk recover --boot-id CURRENT_BOOT_ID
offgrid kiosk rollback
```

A power loss is detected when the saved boot id differs from the current boot
id while the service was supposed to be running. OffGrid clears the stale PID,
starts again, and restores the last-known-good config if the saved config is
missing or broken. A failed start also tries this rollback once. The last-good
snapshot lives in `.offgrid/kiosk/last-good.json`; the first `setup-home` saves
one when none exists, and later snapshots come from healthy starts.

## Tests and limits

The focused tests cover cold-boot to Command Center timing from system uptime,
kill-process recovery, hang recovery, power-loss recovery and last-known-good
rollback, exit-PIN lockout on the CLI and the local exit endpoint, no phone-UI
escape paths, the companion allowlist, charge/thermal guardrails, guided setup
for beginners and experienced users, service files, and offline operation. On
POSIX systems a real supervisor process and loopback health server test boot,
kill recovery, owner exit and uninstall with fake Android tools. Tests use fake
processes, clocks, browsers and Android commands on the desktop. A real DOOGEE
phone still needs the real-device checks in
[REAL_DEVICE_PROOF.md](REAL_DEVICE_PROOF.md): Termux:Boot, device-owner lock
task or screen pinning, Chrome full screen, real battery temperature, and the
phone's own battery manager. OffGrid does not set up a device-owner admin app
and does not claim to control real charging hardware.
