# Recover the OffGrid phone hub

Use this when the hub, Studio, the model or the phone stops working. These
steps keep your chats, models, logs and key. The full hub guide is in
[TERMUX_HUB.md](TERMUX_HUB.md).

In Termux, go to the OffGrid folder and run the read-only check:

```console
cd ~/offgrid-0.1.0
sh scripts/termux_repair.sh
```

## 1. Check the hub

```console
sh scripts/termux_hub.sh --status
```

Look for the hub process, Studio health, the URL, the mode, the battery state
and the saved limits. Start the hub if it is not running:

```console
sh scripts/termux_hub.sh
```

Keep Termux open. Do not swipe it away.

## 2. Open Studio

On the phone, open `http://127.0.0.1:8099`. From another device on the same
Wi-Fi, use the `http://192.168...:8099` address from `--status`.

Read the key with `cat "$HOME/.offgrid/termux-hub/studio-key"`. Keep it private.
The hub uses plain HTTP on the local network; use trusted Wi-Fi and do not
forward the port from the router.

## 3. Restart the wall phone

```console
sh scripts/termux_wall.sh restart
```

If that script is missing, run `sh scripts/termux_hub.sh --stop` and then
`sh scripts/termux_hub.sh`. If the browser tab is closed, run
`sh scripts/termux_wall.sh open`.

## 4. Sign out every device

After a lost device or a shared key:

```console
sh scripts/termux_hub.sh --sign-out-all --yes
```

This stops the hub, removes every saved session and writes a new key. Start the
hub again. Do not delete the key by hand.

## 5. Recover after a reboot or Wi-Fi loss

1. Keep Wi-Fi on. Android 10 and later cannot let a normal app turn it on.
2. Disable battery optimization for Termux. Check the Termux wake lock and the
   Termux:Boot hook.
3. Run `sh scripts/termux_hub.sh --status`.
4. Wait for `LAN ready: http://...`. Use the new address if it changed.
5. If the Studio tab closed, run `sh scripts/termux_wall.sh open`.

The hub starts before Wi-Fi. The LAN watcher reports the address when the
network returns.

## 6. Repair the model

```console
sh scripts/termux_setup.sh
python3 -m offgrid doctor
```

Follow the setup page if it opens. Keep the screen on while the model downloads.
Do not delete the `models` folder or the private state folder.

## 7. Read the hub log

```console
tail -n 100 "$HOME/.offgrid/termux-hub/studio-hub.log"
```

Look at the last lines first. The log shows hub starts, model starts, LAN
changes, battery pauses and restarts. Do not delete it.

## 8. Local voice and wall mode

Install the local voice helper and the small wake model:

```console
sh scripts/termux_voice_setup.sh --install --wake-model
```

Then start the helper in a second Termux session:

```console
sh scripts/termux_voice.sh
sh scripts/termux_voice.sh --check
sh scripts/termux_voice.sh --check-wake
```

In Studio's Voice panel, tap **Local wake** and say **“Hey OffGrid”**. When it
hears the phrase, it starts a local recording; speak your message and tap **Stop
and send**. **Local talk** records one message directly. The browser speech
service remains the fallback for **Start listening**, and the typed chat works
without either.

For wall mode, open Studio and tap **Wall**, or run
`sh scripts/termux_wall.sh open`. Tap **Wall** again to leave fullscreen. The
screen wake lock is released when wall mode ends.

## What not to do

- Do not delete the `.offgrid` state folder or the `models` folder to "reset".
- Do not edit or replace `studio-key` by hand. Use `--sign-out-all`.
- Do not expose the hub through the router or run it as root.
