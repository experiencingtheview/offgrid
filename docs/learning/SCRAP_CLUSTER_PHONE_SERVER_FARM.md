# Scrap cluster and phone server farm reuse

Status box for this guide (30 December 2026):

- **Shipped in OffGrid:** one Android phone can run OffGrid as a small local
  hub with Termux (`docs/TERMUX_HUB.md`, `scripts/termux_hub.sh`, Studio and a
  local model). A second computer can act as a fleet peer with a larger model
  (`offgrid fleet serve`, `offgrid fleet scan`; the phone falls back to the
  peer when configured). `offgrid run/chat --endpoints` is a simple
  client-side round-robin over OpenAI-compatible local endpoints
  (`docs/LOAD_BALANCER.md`). `offgrid mesh-internet` stores local relay plans
  and has no gateway or radio driver. Device reads and safe writes go through
  `offgrid devices` (`docs/DEVICES.md`).
- **Partial:** these pieces are separate tools. The fleet fallback wakes and
  uses one peer; the load balancer rotates across endpoints in memory; none of
  them forms a cluster.
- **Roadmap - not shipped:** "scrap cluster" and "phone server farm". There is
  no cluster scheduler, no multi-phone orchestration, no automatic node join,
  no GPU pooling, no distributed model training, no container orchestration
  and no job queue spread over reused phones. Do not expect one.

This guide teaches how to reuse old phones and small computers safely and
honestly as local OffGrid nodes, and where the real product stops today.

## Who this is for and what you can do after

For a person with old Android phones, a mini PC or a laptop who wants an
offline local AI hub or field server without buying new hardware. After this
guide you can:

- Decide whether a phone is safe and powerful enough to reuse.
- Wipe and prepare a phone, install Termux and run the OffGrid hub.
- Add a second machine as a fleet peer and test the fallback.
- Use the local load balancer across two local endpoints, with its limits.
- State the safety, electrical, battery and privacy stop lines.
- Tell what is shipped from what is roadmap only.

## Key terms in plain words

- **Node**: one device that runs a service, such as a phone running the hub
  or a laptop acting as a fleet peer.
- **Phone hub**: OffGrid running in Termux on an Android phone, serving the
  Studio page and a local model on the local network.
- **Fleet peer**: another computer on the same trusted local network that
  serves a model to OffGrid (`offgrid fleet serve`). A shared token protects
  it.
- **Endpoint**: one OpenAI-compatible local model server address, usually on
  loopback such as `http://127.0.0.1:8080/v1`.
- **Load balancer**: OffGrid's client-side round-robin that tries endpoints in
  turn and fails over to the next endpoint if one is down. It is not a cluster
  scheduler.
- **Scrap cluster / phone server farm**: the idea of many reused devices acting
  as one pool of compute. OffGrid does not build this. The honest shipped
  version is a small number of separate local nodes with manual setup.

## Beginner path (Level 0 and Level 1)

### Level 0: the safe first decision about an old phone

1. **Inspect the phone for battery damage first.** Look for a swollen back,
   lifted screen, bent frame, smell, heat or a frayed charge port. If the
   battery is swollen, cracked, leaking or hot: stop. Do not charge it, do not
   press it, do not put it in a drawer with good batteries. Isolate it in a
   non-flammable container away from anything that burns and take it to a
   household hazardous waste or battery recycler.
2. Check that the phone is yours to reuse: remove the old account (Google or
   other), SIM and memory card. Back up anything you want first.
3. Check the basics: Android version supported by Termux, enough storage for a
   small model (models can be gigabytes; keep free space), and a working
   charger and cable.
4. Plan the network: keep the phone on your own trusted local Wi-Fi, never
   forward a port from the router, and stop the hub when you do not need it.
5. Decide the job. One phone can be a small local hub or a field page server.
   It is not a cluster. Set expectations low and honest.

### Level 1: turn one phone into an OffGrid hub

1. **Wipe and secure.** Factory reset the phone, sign out and remove old
   accounts, then set a screen lock. Install Termux from F-Droid as described
   in `docs/TERMUX_HUB.md`. Do not install Termux from an unknown APK site.
2. **Set up OffGrid in Termux.** Follow the current
   [TERMUX_HUB.md](../TERMUX_HUB.md) steps: unpack or clone OffGrid, run the
   setup script, and let it create the private state folder under the phone's
   home directory. Keep the Studio key private.
3. **Keep the screen and battery cool.** Use a stand with air behind the
   phone. Do not charge it under a pillow, blanket, in a closed box or on a hot
   dashboard. Do not stack devices. A charging phone running a model gets
   warm.
4. **Start the hub.** Run the hub script from the docs and open the LAN
   address from another device on the same Wi-Fi. Pair devices with one-time
   codes. Revoke any device you do not recognise.
5. **Test the limits.** Stop the hub and confirm it stops. Check the status
   line and battery notice. The hub is one node with one model. It does not
   control devices by itself and its writes follow your device registry
   policy.
6. **Optional HTTPS.** For an encrypted link on Wi-Fi, use the hub's HTTPS
   mode as described in the docs, and compare the certificate fingerprint on
   the phone and the laptop before you trust it.
7. **Clean shut-down.** Stop the hub, close the model server, unplug the
   charger if the phone is hot, and keep the phone in a cool, dry place.

### Level 1: add one fleet peer on a laptop or mini PC

1. On the laptop, follow `docs/TERMUX_HUB.md` to run `offgrid fleet serve`.
   It prints a LAN address and a shared token. Keep the token private.
2. On the phone hub, use the fleet scan and add commands described in the
   docs; set the peer as a fallback only if you want the phone to start its
   own model when the peer is not available, or to use the peer when it is.
3. Wake-on-LAN is optional and needs the saved MAC address. Only use it on
   your own hardware.
4. Test with the peer on, then peer off. Read the status so you know which
   machine answered. Never leave a public or untrusted endpoint configured.

## Experienced skip-ahead (Level 2 and Level 3)

- **Network layout.** Put reused phones and the peer on an isolated trusted
  LAN or a dedicated guest network with client isolation off only for the
  nodes that must talk. Bind services to local addresses where the app allows.
  Do not expose the phone hub, Studio port or fleet token to the internet.
- **Two endpoints, one client.** Run two local OpenAI-compatible servers (for
  example on loopback ports 8080 and 8081) and pass
  `--endpoints http://127.0.0.1:8080/v1,http://127.0.0.1:8081/v1` to
  `offgrid run` or `offgrid chat`. The balancer rotates per call and retries
  the next endpoint if one fails. It is round-robin only: no queue depth, no
  GPU load, no token throughput, no session affinity and no persistence
  across restarts.
- **No cluster claims.** You have separate services. There is no shared model
  state, no split model across phones, no shared job queue and no automatic
  failover that keeps a session on the same node. Document it as "two local
  endpoints" or "a phone hub with one peer", not as a cluster.
- **Power and heat budget.** Add up charger ratings and a small UPS or power
  bank where needed. Leave ventilation gaps. Use the devices' own battery
  protection and temperature limits; OffGrid is not a battery management
  system. Stop using a battery that gets hot, swells or loses runtime fast.
- **Data and update hygiene.** Update each node from a verified release or
  field pack. Keep one backup of the phone hub state and the peer config on
  encrypted storage. Remove old accounts, SIMs, memory cards and phone data
  before recycling or reselling.
- **Level 3 design exercise.** Write a one-page node sheet per device: model,
  Android or OS version, battery condition, charger, storage, IP address,
  served role, key location (not the key), owner and retirement date. This is
  a manual inventory today; OffGrid has no cluster inventory screen.

## Recall check (answers below)

1. What should you do with a swollen phone battery?
2. Can OffGrid run a load-balanced pair of local endpoints today?
3. Does the load balancer measure GPU load or keep a session on one node?
4. Is there an OffGrid "phone server farm" feature?
5. What is the safe way to expose the phone hub on Wi-Fi?

**Answers**

1. Do not charge, press or pack it with good batteries. Isolate it in
   non-flammable material away from other batteries and take it to a
   household hazardous waste or battery recycler. If it is hot, smoking or on
   fire, move away and call emergency services.
2. Yes, with two OpenAI-compatible local servers and `--endpoints`. It is
   simple round-robin with retry to the next endpoint.
3. No. It does not measure load and does not keep session affinity.
4. No. That is a roadmap idea only. The shipped pieces are the phone hub, one
   fleet peer and the simple load balancer.
5. On a trusted local network, with the hub's key, one-time pairing codes,
   optional HTTPS and a certificate fingerprint check. Never forward a port
   from the router.

## Field task

1. Inspect one old phone for battery and physical damage and write down pass
   or fail.
2. If it passes, factory reset it, set it up with Termux and run one OffGrid
   hub session, or write the exact setup checklist from `TERMUX_HUB.md` if you
   do not have a spare phone.
3. Measure how warm the phone gets during a short local chat and note the room
   temperature and ventilation.
4. On a computer, start two local fake or real OpenAI-compatible endpoints and
   run one chat with both in `--endpoints`. Stop one endpoint and run again to
   see the failover.
5. Write a 5-line limit list: what this setup cannot do.

## Teach-back

In one minute, explain why two reused phones and a laptop are not a cluster,
what the load balancer actually does, how you would wipe and reuse a phone,
and one battery stop line.

## Spaced-review prompts

1. In two days: list the steps to prepare an old phone for reuse.
2. In seven days: explain the difference between the phone hub, a fleet peer
   and the load balancer.

## Common mistakes

- Charging a swollen or leaking phone battery to "see if it still works".
- Calling two endpoints a cluster or promising GPU pooling.
- Leaving the hub reachable from the internet or using a weak key.
- Charging phones in a closed box, on a bed or in direct sun.
- Reusing a phone without removing the old account, SIM or memory card.
- Expecting one shared model across devices. Each server runs its own model.

## Safety block

- **Hazard.** Lithium batteries can catch fire or vent hot gas if swollen,
  damaged, overheated or overcharged. Mains chargers and damaged cables can
  shock or start a fire. Stacked or covered devices overheat. Reused devices
  may hold old accounts and personal data. Exposed local servers can be
  reached by anyone on the network.
- **Recognize.** Swollen back or lifted screen, smell, heat, smoke, hissing,
  a frayed cable or cracked charger, a device too hot to hold, a hub asking
  for the owner key on an unknown device, strange paired devices, a public IP
  or router port forward.
- **Procedure.** Inspect before reuse, keep batteries at room temperature on
  a hard surface, use the original or certified charger, leave air gaps, plug
  into a surge-protected outlet, run the hub only on a trusted network, use
  HTTPS and verify the fingerprint when on Wi-Fi, remove old accounts and wipe
  devices, and stop using any device that gets hot, smells or swells.
- **Stop line.** Stop and unplug at once if a battery swells, smokes, hisses
  or gets hot. Move away from a smoking or burning battery, keep clear of
  smoke, and call local emergency services for fire; never touch a swollen or
  burning lithium battery and never put it in household trash. Stop using any
  device with a cracked charger or damaged cable. Stop and revoke access if
  you see an unknown paired device. Take old batteries to a household
  hazardous waste or battery recycler.

## Privacy line

A reused phone carries a previous life: accounts, photos, messages and
location history. Wipe it completely, remove SIM and memory cards, and check
local data before you hand it on or recycle it. The phone hub holds a Studio
key, paired device records and chat history locally. Keep its key and pairing
codes private, pair only devices you know, revoke lost devices, and never
forward the hub port from the router. OffGrid collects no telemetry.

## Not built yet: roadmap notes

All of the following are plans only. None exists in OffGrid today.

- **Node inventory sheet.** A local list of reused devices, their roles and
  retirement dates, with no cluster control. Gate: plain text, no claim of
  orchestration.
- **Health probe for local endpoints.** A small check of each configured
  endpoint and free disk space, with honest unknown states. Gate: loopback or
  private LAN only, no auto-remediation.
- **Guided second-node setup.** A checklist that walks through the existing
  phone hub and fleet peer steps and records the result. Gate: no automatic
  node join, no port forwarding, clear "not a cluster" wording.
- **Cluster scheduler.** Not planned for this round. A true scheduler needs
  strong isolation, job queues, model packing and security review. Until then
  the shipped story stays: one phone hub, one fleet peer, simple round-robin
  over local endpoints.

## Sources (offline metadata; checked 2026-12-30, review 2027-06-30)

- OffGrid docs: [TERMUX_HUB.md](../TERMUX_HUB.md) (phone hub setup, fleet
  peer), [TERMUX_FEATURES.md](../TERMUX_FEATURES.md) (pairing, backup, HTTPS,
  guard pauses), [LOAD_BALANCER.md](../LOAD_BALANCER.md) (round-robin
  endpoints), [DEVICES.md](../DEVICES.md) (device registry policy),
  [FIELD_TOOLS.md](../FIELD_TOOLS.md) section 45 (Mesh Internet, no gateway or
  radio driver), [PHONE_RECOVERY.md](../PHONE_RECOVERY.md),
  [REAL_DEVICE_PROOF.md](../REAL_DEVICE_PROOF.md).
- Termux, *Termux*, https://termux.dev/. Android terminal environment; install
  from F-Droid as OffGrid's docs direct.
- postmarketOS, *postmarketOS*, https://postmarketos.org/. Community Linux
  for reused phones; use only with a device that is supported and after a full
  backup and wipe plan.
- U.S. Environmental Protection Agency, *Electronics Donation and Recycling*,
  https://www.epa.gov/recycle/electronics-donation-and-recycling. Reuse first,
  then certified recycling; delete personal data before donating or recycling.
  Check local e-waste options.
- OffGrid source: endpoint selection through `open_provider` and
  `tests/test_balancer.py`; `offgrid/field_convoy.py` (local transport, no
  tested radio bridge).
