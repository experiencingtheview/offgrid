# RV Hub

A local-first control surface and small API for an RV's house systems: power,
water, climate, entry security, communications, coach devices, vehicle status
and an audit log. It works with or without shore power and has explicit
boondock and generator profiles.

The current build is **simulated telemetry** unless a hardware adapter is
configured. No RV controller, relay board, or communications terminal was
supplied, so the default build cannot operate real hardware. The server-side
adapter is the integration boundary; see [Hardware integration](#hardware-integration).

## Screenshots

![RV Hub desktop at 1440 px](screenshots/rv-hub-desktop-1440.png)

![RV Hub phone at 390 px](screenshots/rv-hub-phone-390.png)

## Run it

Requires Node 20.10 or newer. There are no npm dependencies and no build step.
The real-browser auth test also needs an installed Edge or Chrome; it skips
when no supported browser is found.

```console
cd rv-hub
node server.mjs
```

Open <http://127.0.0.1:8787>. The server serves the page and the state/action
API. It binds to loopback only; this build has no TLS.

Options:

```console
RV_HUB_PORT=8788 RV_HUB_DATA=/var/lib/rv-hub RV_HUB_TOKEN='long-random-token' node server.mjs
```

- `RV_HUB_PORT` defaults to `8787`.
- `RV_HUB_DATA` is the directory containing `state.json` and `history.json`;
  it defaults to `rv-hub/data`.
- `RV_HUB_HOST` accepts `127.0.0.1`, `localhost` or `::1`. A non-loopback bind
  is refused; add TLS and an authenticated reverse proxy first. Loopback
  `Host` headers are accepted on any local port, so an SSH forward such as
  `ssh -L 9000:127.0.0.1:8787` works without rewriting the browser URL.
- `RV_HUB_TOKEN` optionally locks `/api/health`, `/api/state` and
  `/api/action`. The browser asks for the credential and keeps it in
  `sessionStorage` for that tab only, with an in-memory fallback when storage
  is disabled. Liveness checks must send the credential.
- `RV_HUB_PIN` optionally locks the same API routes with a 4-12 digit PIN
  instead of a token. Configure a token or a PIN, not both; startup refuses
  both so a short PIN cannot weaken a long token. A PIN is convenient for a
  trusted local browser, but a long token is preferable when access is
  forwarded or shared.
- Repeated wrong credentials are throttled: after five failures in a minute
  from one client the API returns `429` with `Retry-After` for 30 seconds.
- Use the Lock control to clear this tab's credential, cached state and polling.
  An authenticated tab also locks after five minutes without input.
- `RV_HUB_TRUST_PROXY=1` uses the first `X-Forwarded-For` value only when it is
  a valid IP address. A missing or malformed value uses the socket address.
  Enable this only when a trusted reverse proxy overwrites that header;
  otherwise clients could choose their own throttle bucket.
- `RV_HUB_PUBLIC_ORIGIN` optionally trusts one public host and port, for example
  `https://hub.example.com:8443`, when a TLS reverse proxy preserves that public
  `Host`; browser writes sent through that public host must also send that exact
  `Origin`. It requires a token or PIN and is refused without one. Leave it
  unset for direct loopback or SSH-forwarded access.
- With neither variable set, the loopback demo remains unauthenticated. The
  HTML/CSS/JS shell and its unlock prompt stay public so the browser can ask
  for a credential; every API route is protected once one is configured.
- `RV_HUB_ADAPTER_URL` points at a hardware adapter that implements the
  telemetry contract. `RV_HUB_ADAPTER_TOKEN` is sent as a Bearer token to that
  adapter. `RV_HUB_ADAPTER_MODULE` can instead point at a local ES module that
  exports `createAdapter()` or a default factory. Relative module paths resolve
  from `rv-hub/`. Use the URL path for an HTTP bridge; use the module path for
  local serial, CAN or GPIO code. See `examples/controller-adapter.mjs` for a
  complete, small in-process example. Without either setting the demo adapter
  leaves the simulator active.
- `RV_HUB_ADAPTER_TIMEOUT_MS` bounds each adapter read/write/close call
  (default `5000`).

The browser uses the server as the source of truth and falls back to local
browser state only if the server is unavailable. State is persisted to
`rv-hub/data/state.json`; history is persisted to `history.json`. The browser
can also be used as a standalone demo.

## Sensor simulator (zero hardware)

The default build uses the built-in sensor simulator. It makes fake
**temperatures** (outside, living area, bedroom, garage, battery), **water and
tank levels** (fresh, grey, black, propane, fuel), **battery and solar** data,
and **motion** data. Every value is labelled **SIMULATED**: the header badge,
the alert panel note, the event log, the state, and the history.

Teaching scenarios can be loaded without hardware:

```console
curl http://127.0.0.1:8787/api/simulator/scenarios
curl -X POST http://127.0.0.1:8787/api/simulator/scenario \
  -H 'content-type: application/json' -d '{"id":"low-battery"}'
```

Scenarios are `typical-day`, `low-battery`, `tanks-full`, `night-motion`, and
`cold-night`. Each logs a `SIMULATED scenario loaded` event so a demo is
honest in the record.

Simulated data never mixes with real data:

- Saved state and history carry `simulated: true`, and the history API returns
  `simulated: true`.
- A hardware adapter with `simulated: false` never loads simulated state or
  history. A simulated hub ignores real records.
- With a hardware adapter active, the simulator endpoints return no scenarios
  and refuse scenario changes with `409`.
- Simulated alerts are marked SIMULATED in the page. They are not real safety
  alerts and must not be used as one.

## What is here

- **Power:** battery state of charge, solar, load with a base/climate/outlets
  breakdown, net flow and runtime; shore,
  generator and inverter controls; auto, shore, boondock and generator profiles
  (auto manages generator starts/stops around the battery thresholds; manual
  generator control remains available in auto, boondock or generator mode, but
  auto can stop a manual start at its threshold); low-battery generator
  start/stop; battery, fuel
  and charge limits; automatic load shedding that keeps the single-zone all-off
  behavior, sheds lower-priority climate zones first when multiple are active,
  and drops all HVAC and AC outlets on a low battery.
- **Water:** fresh, grey and black tank levels and gallons; individual fresh,
  city, grey and black valves; pump, water heater and simulated dump controls;
  an emergency shutoff that closes the pump and all valves and blocks dumps;
  fresh draw and grey fill; city-water as an alternate heater supply; propane
  and generator fuel. Closing the last supply stops the heater instead of
  letting it run dry.
- **Climate:** independent living-area (cabin), bedroom and garage zones with
  their own inside temperature and relative humidity, target,
  auto/heat/cool/fan/off mode and load priority; outside temperature and
  humidity; AC-power availability; a zone summary and zone tabs. The default
  leaves only the living area active. With one active zone,
  the original all-off overload behavior is preserved. With multiple zones,
  overload shedding drops lower-priority climate zones first, then drops the AC
  outlets before the last remaining zone, keeping the highest-priority zone
  whenever its load plus base load fits the supply. A low battery ignores
  priority and sheds every active zone. Changing a zone's rank swaps it with the
  displaced zone. Heating is inhibited below 5% propane instead of running a dry
  furnace.
- **Vehicle:** engine start/stop with parking-brake, leveling-jack and
  slide-out interlocks, coolant
  temperature, chassis fuel, odometer, 12 V battery and alternator contribution.
- **Security:** disarmed, perimeter and night modes; entry, interior and storage
  zones with their own sensor state; entry, lock, motion and storage status;
  latched alarm, siren silence, lock control and demo sensor checks. Zone
  changes require explicit confirmation.
- **Communications:** Starlink, LTE, camp Wi-Fi and VHF status; primary-link
  selection; local check-in log; a local outbox for drafting messages. Drafts
  are stored in the hub state and are never transmitted.
- **Coach:** leveling jacks, slide-out, parking-brake interlock, tire pressures,
  cabin and porch lights, vent fan and awning.
- **Safety:** independent smoke, carbon-monoxide, propane-leak and water-leak
  status. The hub only reports these sensors; it cannot silence or reset them.
  Until a sensor feed marks a sensor connected, the panel says `Not connected`
  and raises a warning rather than claiming an all-clear. A feed that stops
  refreshing for two minutes fails closed.
- **History:** battery charge, solar, load, fresh, grey and black tanks and
  inside, outside and battery temperatures are sampled once a minute and kept
  locally for seven days. The History panel draws 24-hour and 7-day charts. Old
  points are pruned at load and save, so `history.json` stays bounded, and the
  data is not sent anywhere. Hardware mode records a point only after a fresh,
  complete adapter read, and chart lines break across missing samples. The file
  is flushed at most every five minutes and on shutdown.
- **Audit:** recent events, active alerts and a settings dialog for battery
  capacity, tank and fuel capacity, charge limits, inverter limit and load
  shedding.

## Safety boundaries

This is a monitoring and convenience layer, not a safety-rated controller. Keep
physical smoke, CO, propane and fire alarms independent of this hub. Do not use
it as the only way to call for help. The demo interlocks prevent obviously bad
combinations (shore plus generator, a dry water heater, a depleted inverter),
but they are not a substitute for fuses, breakers, transfer switches, and
hardware interlocks.

The server rejects unrecognized `Host` headers as well as cross-origin API
writes, and serves only an explicit static file list. A non-loopback host is
accepted only when `RV_HUB_PUBLIC_ORIGIN` names that exact host, effective port
and origin. Default ports are normalized: `:443` matches an `https` origin
without an explicit port, and `:80` does not. This blocks DNS-rebinding
requests. The listener itself remains loopback-only. Do not put
it on an untrusted network until you add TLS and a reviewed reverse proxy; an
access credential alone is not a substitute for transport encryption.

## Read-only security check

The hub includes a small configuration check. It reads environment variables
and local file permissions only; it does not open a port, scan the network,
change settings, or test the adapter. Run it from `rv-hub/`:

```console
node security-check.mjs
node security-check.mjs --json
```

It checks the bind address, token/PIN choice and length, public origin, adapter
transport and the state-file permissions. It exits `2` when it finds a critical
or high item. This is a first-pass check, not a security certification or a
substitute for a reviewed TLS reverse proxy. See the limits in the script and
in the sections above.

## TLS reverse proxy

The hub itself stays on loopback and speaks plain HTTP. Terminate TLS at a
trusted local reverse proxy, preserve the public host, and overwrite the
forwarded client address. For example, with the browser at
`https://hub.example.test:8443`:

```console
RV_HUB_TOKEN='long-random-token' \
RV_HUB_PUBLIC_ORIGIN='https://hub.example.test:8443' \
RV_HUB_TRUST_PROXY=1 \
node server.mjs
```

Use this nginx server block on the same machine:

```nginx
server {
    listen 127.0.0.1:8443 ssl;
    server_name hub.example.test;

    ssl_certificate     /etc/ssl/certs/hub.example.test.pem;
    ssl_certificate_key /etc/ssl/private/hub.example.test.key;

    location / {
        proxy_pass http://127.0.0.1:8787;
        proxy_http_version 1.1;
        proxy_set_header Host $host:$server_port;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

`RV_HUB_PUBLIC_ORIGIN` must be the exact browser origin: scheme, host and
non-default port, with no path. Open only that origin. Do not open the hub port
on a non-loopback address. For a browser on the same machine, map
`hub.example.test` to `127.0.0.1` in the hosts file. The certificate must match
that host.

`proxy_set_header Host $host:$server_port` forwards the public host and port that
the browser used. nginx derives `$host` from the request `Host`; the hub accepts
it only when `RV_HUB_PUBLIC_ORIGIN` names that exact host and port. Set
`X-Forwarded-For` to `$remote_addr`; it overwrites the header. Do not use
`$proxy_add_x_forwarded_for`, because a client can add its own address and
choose its authentication-throttle bucket. A malformed forwarded value is
ignored and the socket address is used. Enable `RV_HUB_TRUST_PROXY=1` only
when the proxy is trusted and sets this header this way. The example listens on
loopback only (`127.0.0.1:8443`). For remote clients, use a public listener only
after a firewall and access review.

The local smoke test checks this path with a self-signed certificate and a Node
TLS proxy. It maps `hub.example.test` to `127.0.0.1` in the browser, unlocks
through the proxy, clicks the shore-power control, verifies the action through
the proxy, and checks that a wrong `Origin` or `Host` gets `403`. It also uses
two forwarded client addresses to prove that a lockout applies to only the
first client. The fixture proxy keeps the browser `Host` unchanged, sets
`X-Forwarded-For` to one address (a test-only header simulates two clients),
and sets `X-Forwarded-Proto: https`. Run it with:

```console
node --experimental-websocket --test tests/tls-proxy.test.mjs
```

The nginx test reads the server block above from this README and replaces only
the two certificate paths with a temporary certificate. It first checks the
forwarded `Host`, `X-Forwarded-For` and `X-Forwarded-Proto` headers with an echo
upstream. It then switches the same nginx process to the hub and runs the
browser unlock and shore action. It also checks the documented `server_name`,
a wrong `Origin`, and a spoofed `X-Forwarded-For`. Run it with:

```console
RV_HUB_NGINX=/usr/sbin/nginx node --experimental-websocket --test tests/nginx-proxy.test.mjs
```

Both tests need `openssl` to create the test certificate. Set `RV_HUB_BROWSER`
if the browser lookup fails. Set `RV_HUB_NGINX` to the nginx executable; the
nginx test skips when nginx is absent. Its documented ports 8443 and 8787 must
be free. The Ubuntu CI job installs nginx and OpenSSL, selects Chrome, and runs
the documented nginx TLS proxy test with a generated certificate. The CI step
fails if a dependency is missing instead of skipping.

## Hardware integration
The browser never talks to a relay. To connect the hub:

1. Implement a server-side adapter that matches the interface in
   `js/adapter.js`: `{ name, read(): Promise<TelemetrySnapshot|null>,
   write(action, state), close?() }`. Start from
   `examples/controller-adapter.mjs`; it maps every telemetry group and a few
   commands from one small controller object. Run it with
   `RV_HUB_ADAPTER_MODULE=examples/controller-adapter.mjs node server.mjs`.
   The example maps `toggleShore`, `togglePump`, `toggleWaterHeater`,
   `setWaterValve`, `setJacks` and `setSlideOut`. Add the other actions your
   controller supports to `COMMANDS`; an unmapped action is rejected with
   `502` instead of doing nothing. A hardware adapter must return an object;
   only the demo adapter returns `null` and sets `simulated: true`.
   Leave `simulated` unset on a hardware adapter. `read()` may return only
   readings and
   actuator feedback listed in `TELEMETRY_KEYS` and the top-level `propanePct`
   reading. It cannot change settings, capacities, security alarm state, the
   event log, commands or user choices. For climate, it accepts `outsideF` and
   optional `outsideHumidity`, plus each zone's `insideF` and optional
   `humidity`; zone modes, targets and priorities stay with the hub. Humidity
   is 0-100 and is optional, so an adapter that reports only temperatures still
   has a complete climate group. When the adapter omits humidity or its climate
   feed is not live, the readout says `not reported`; simulated values are
   marked `est.`. When the adapter reports outside and all three zone
   humidities, the simulator leaves them unchanged.
   Reading values must use the same JSON types as the hub state: finite numbers,
   booleans, the enum strings below, and objects with known fields. Numeric
   strings, unknown keys and malformed nested values are ignored. A lone safety
   alarm is still displayed, but the safety group needs all four boolean alarm
   values before it is live and can unlock commands.
   - `security.door`: `closed` or `open`; `coach.jacks`: `retracted` or
     `extended`; `coach.slideOut`: `in` or `out`.
   - `water.valves`: boolean fields `fresh`, `city`, `grey`, `black`.
   - `coach.tires`: numeric fields `frontLeft`, `frontRight`, `rearLeft`,
     `rearRight`.
   - `comms.links`: keys `starlink`, `cellular`, `wifi`, `radio`; each value can
     contain `online` (boolean), `quality` (number 0-4) and `dataGb` (number).
   - `climate.zones`: keys `cabin`, `bedroom`, `garage`; only
     `{ insideF: number, humidity?: number }` is read.
   A group is complete only when every required reading for that group is
   present and valid. Optional humidity does not count against completeness. A
   group with only some required readings is partial and keeps commands locked.
   The complete snapshot must include every group and `propanePct`.
2. Point `RV_HUB_ADAPTER_URL` at the adapter's HTTP endpoint,
   `RV_HUB_ADAPTER_MODULE` at a local module exporting `createAdapter()` or a
   default factory, or pass a custom adapter object to
   `createHub({ adapter })` in your own server entry point. The server validates
   that the adapter has a non-empty name, `read()`, `write()`, an optional
   `close()`, and an optional boolean `simulated` marker before starting.
   The built-in HTTP adapter sends `POST { action }` to the same URL for
   commands, so the endpoint must implement both `GET` telemetry and `POST`
   commands. A custom adapter can provide its own write path.
   The HTTP adapter sends only the action by default; set `includeState: true`
   when constructing it if the controller needs the reduced state argument. An
   optional `close()` is called when the hub shuts down so serial ports and
   sockets can be released.
3. Map each `reduce()` action to an allow-listed command on the controller. Do
   not expose arbitrary register or URL writes through the HTTP action API.
4. Enforce source interlocks and safe defaults in the adapter/server, not only
   in the UI. In particular, never energize shore and generator inputs together,
   never run a water heater without water, and fail safe on stale telemetry.
   Safety feeds carry actual boolean alarm values, never a timestamp alone. The
   server stamps receipt time for each reported value; reports expire after two
   minutes without a fresh value, returning to `Not connected` and raising the
   warning again.
5. Keep a local physical emergency stop independent of the hub. With an adapter
   configured, the hub reads telemetry instead of running the simulated
   `tick()`, and the UI marks the adapter live from the health response.

When an adapter is active, a failed or empty read leaves the last state in place
but still ages safety feeds and latched alarms; it never silently substitutes
simulated telemetry for a live controller. The UI shows `ADAPTER STALE` until a
reading arrives. The UI still sends the command, and the server rejects it with
HTTP 503 while telemetry is missing or older than 15 seconds. Each refusal adds a
warning event to the audit log with the refused action and code
`command-blocked-stale` or `command-blocked-incomplete`. An empty `{}` response
does not count as fresh.
The UI marks panels whose groups are not reporting as `no live data` and the
server keeps all commands locked until every telemetry group, including
`propanePct`, reports. The safety group unlocks only when all four alarm values
are present. If `/api/health` fails, the UI treats telemetry as unavailable and
keeps commands locked. The demo sensor buttons are disabled in adapter mode.

The API is intentionally small:

- `GET /api/health` — liveness, schema and one `telemetry` object with
  `simulated`, `adapter`, `lastReadAt`, `error`, `stale`, `groups` and
  `complete`; protected when a credential is configured.
- `GET /api/state` — canonical state; protected when a credential is configured.
- `POST /api/action` — one validated action, JSON body, same-origin.

Send a configured token or PIN as `Authorization: Bearer <credential>` or as
the `x-rv-hub-token` header. A missing or wrong credential returns `401` with a
Bearer challenge; repeated failures return `429` with `Retry-After`. A
loopback `Host` on any port is accepted. A public proxy `Host` is accepted only
when its hostname matches `RV_HUB_PUBLIC_ORIGIN`; browser writes sent through
that public `Host` must send that exact public `Origin`. Direct loopback writes
use the normal same-origin check. A request with no `Origin` header, such as
curl, is accepted after authentication. All other non-loopback hosts are
rejected before authentication. Only one credential type can be configured at a
time.

Actions are defined by `ACTION_TYPES` in `js/model/core.js` and re-exported by
`js/state.js`. `confirmationFor` in the same module returns the phrase each
action needs, including the conditional phrases for disarm, generator mode,
engine start and the water shutoff. The server gate and the browser dispatch
both call it, so the two sides cannot drift. State is stored server-side and
written atomically; the data file is mode `0600` where the OS supports it. Actions that move jacks or a slide,
dump a tank, change a demo safety sensor, disarm security, toggle the entry lock,
start the vehicle engine or generator, apply the emergency water shutoff, set the parking
brake or a water valve, clear the event history, or reset the hub require an explicit
confirmation field in addition to the same-origin check. `POST /api/action` accepts
an optional `requestId`; the browser sends a new one for every command. A repeated ID
returns the current state without re-applying the action. If the adapter write
fails or times out, the outcome is marked unknown and the same ID is refused
with HTTP 502 instead of being delivered again; the audit log records a
`command-failed-adapter` critical event. A ledger write failure after the
command was sent also adds this event and returns HTTP 500. Adapters should treat
`action.requestId` as an idempotency key as well. Outcomes are persisted to
`data/commands.json`; an interrupted `pending` command is treated as unknown on
restart, and `hub.close()` returns `false` if adapter teardown fails.
A command that omits or sends the wrong confirmation is refused with HTTP 400
and a `command-blocked-confirmation` warning event in the audit log. A
successful clear writes an `events-cleared` warning event after it removes the
old events, so the trail records the clear. These are demo controls, not a
substitute for physical switches and interlocks.

## Verify it

```console
cd rv-hub
node --experimental-websocket --test
```

Node's test runner finds every `*.test.mjs` file in `tests/`.

The tests cover persistence, source interlocks, battery depletion, tank limits,
climate zones, vehicle/engine limits, water valves and emergency shutoff, load
shedding, security zones, communications drafts, coach parking-brake interlocks,
independent safety alerts, safety-value timestamping and stale feeds, tire and battery limits, malformed
API requests, cross-origin and non-loopback Host rejection, request idempotency,
optional token/PIN auth, read-only telemetry merging, provenance, telemetry-state validation, the example adapter mapping, the real-browser auth dialog, the TLS reverse-proxy paths for the Node test proxy and the documented nginx server block, CSS/DOM wiring, and
static-file isolation.
The browser test uses an installed Edge or Chrome. Set `RV_HUB_BROWSER` to its
path if automatic lookup fails; the test skips when no supported browser is found.
Node 22 and newer accept `--experimental-websocket` and expose `WebSocket` by
default; Node 20.10–21 needs the flag shown above.

## Layout

```console
rv-hub/
  index.html         utilitarian control surface
  styles.css         responsive instrument-panel styling
  js/state.js        public control-model facade
  js/model/core.js   constants, defaults, helpers, events, safety refresh
  js/model/normalize.js  persisted-state normalization and migration
  js/model/alerts.js derived power/HVAC/alerts/security state
  js/model/tick.js   simulated thermal, water, power and vehicle dynamics
  js/model/actions.js validated reducers for every action
  js/model/format.js watt/runtime/gallon formatting
  js/adapter.js      server-side hardware adapter contract and HTTP adapter
  js/adapter-loader.js local module loader for in-process controllers
  examples/controller-adapter.mjs  small complete in-process adapter example
  js/dom.js          shared DOM lookup helper
  js/telemetry.js    browser telemetry validation and provenance state
  js/app.js          browser entry point
  js/app/            runtime state, HTTP client, commands and event wiring
  js/render.js       browser render facade
  js/render/         panel renderers and shared DOM helpers
  server.mjs         loopback HTTP server, persistence, auth and API
  tests/             node:test suites and the browser/CDP helper
  data/              generated state, ignored by git
```
