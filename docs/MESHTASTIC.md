# Meshtastic alert bridge

`offgrid meshtastic` hands real RV Hub sensor alerts to a local Meshtastic
gateway on your own radio nodes. It is in **test mode by default**: `test`
prints exactly what would be sent and sends nothing.

```console
offgrid meshtastic status
offgrid meshtastic setup-channel --channel-name alerts --key-file ~/alerts-key.txt
offgrid meshtastic test --message "Tank low"
offgrid meshtastic test --from-hub --hub-url http://127.0.0.1:8787
offgrid meshtastic send --from-hub --gateway http://127.0.0.1:8788/send
```

## Private channel and public LongFast

- Put the channel key in a private file (16 or 32 bytes, hex or base64). The
  channel is saved under `.offgrid/meshtastic/channel.json` with private
  permissions. The key is never printed; only a short fingerprint is shown.
- Public LongFast is a **bonus only** and requires `--public-longfast` and no
  key file. The saved status reports it as PUBLIC and prints a warning that
  nearby Meshtastic users can read the alerts. A private channel still needs
  `--key-file`.
- A private channel is still a radio signal. It is not a guarantee of secrecy
  against someone who has the key or a receiver and patience.

## Coverage: your own nodes only

Coverage depends only on the nodes you own and place. OffGrid does not promise
coverage from other people's nodes. Kits work with the customer's own nodes;
range depends on terrain, antennas, power, and node placement. A radio alert is
not a substitute for emergency services. For a critical alert, call local
emergency services and get to safety first.

## Gateway contract

`--gateway` must be a local loopback URL (`127.0.0.1`, `localhost`, or `::1`)
so the alert stays on your own bridge. OffGrid POSTs JSON:

```json
{"channel": "alerts", "public": false, "text": "OFFGRID ALERT ...", "key": "..."}
```

The gateway returns JSON if it can. Remote gateway URLs are refused.

## Simulation guard

The bridge reads `/api/state` from the local RV Hub (loopback only; optional
`--hub-token-env NAME`). If the hub state says `simulated: true`, the bridge
**refuses** to send. Simulated demo alerts never reach the mesh. Use
`--message` only for a manual test of your own equipment.

## Local test

The test suite starts a loopback HTTP server as a fake gateway and checks the
payload, private channel handling, test mode, remote refusal, and simulated
state refusal. It does not transmit on a radio.
