# Roadmap: install integrity and runtime identity

This roadmap covers portable installs, full USB bundles, first-run runtimes and
updates. I0–I3 and R0–R3 are implemented, with R4 partly complete. The
remaining work is listed in the phases below. See
[docs/RUNTIME_UPDATE.md](RUNTIME_UPDATE.md) for the runtime command.

The work is deliberately ordered. A runtime update is only reversible if the
install layer can prove what is installed and restore a previous tree, so the
install workstream comes first.

## Workstream ranking

1. **Install integrity and recovery** — foundation.
   Every later update needs a verified manifest, a transaction journal, a lock,
   and a recovery snapshot. I0 and I1 provide the manifest and staged
   replacement; I2 now supplies the recovery snapshot, with its CLI
   follow-up still to come.
2. **Runtime identity and reversible updates** — depends on #1.
   Fingerprints make the Python and llama.cpp trees identifiable; the update
   gate and rollback then build on the install transaction rather than adding a
   second, competing replacement path.

Do not ship the runtime update command before the install transaction and
journal contract in Workstream 1 is in place.

## 1. Install integrity and recovery

**Why first:** it makes every install a known state and gives all later updates
one place to verify, commit and roll back. It also fixes the existing bootstrap
paths that can discard a working runtime before proving the replacement works.

### Contract

- **`install-manifest.json`** is immutable and ships with the artifact.
  It records:
  - schema and generator version; artifact kind, version, platform, build time
    and optional source digest;
  - entrypoints;
  - immutable files with relative path, kind, size, SHA-256, executable flag,
    required flag and hash/presence check mode;
  - mutable user state such as `config.json`, captured but not treated as an
    integrity failure;
  - runtime and model entries with pinned hashes and on-demand verification;
  - excluded paths and totals.
- **`install-state.json`** is local and mutable. It records install and
  transaction IDs, status, destination, manifest digest, previous install,
  recovery bundle and generation, quarantine paths and reason, timestamps, the
  last error and the health result.
- Paths are POSIX-relative. Reject absolute paths, drive paths, `..`, duplicate
  paths and case-folded collisions.
- The manifest is written last and atomically. It never lists itself; its
  digest is stored in install state and the recovery bundle.

### Phases

1. **I0 — manifest library and build output. Implemented.**
   `offgrid/install_manifest.py` defines schema `offgrid.install-manifest/1`
   and validates, writes and verifies the manifest. Portable and full-bundle
   builds emit and self-check it; the portable manifest is the final zip entry.
   Release and installed-wheel package checks run `verify_zip` before publishing
   or uploading. I0 added no transactional install behavior.
2. **I1 — transactional install. Implemented.**
   `offgrid/install_transaction.py` now provides a per-destination lock, crash
   journal, sibling staging directory, manifest verification, launch smoke
   check, atomic directory swap and automatic rollback. Replacements retain
   `models/`, `runtime/` and `.offgrid/`; unchanged models and runtime trees are
   hard-linked where the old and new manifests agree. Every installed tree gets
   `install-state.json`, including full bundles built in place; a `.pyz` keeps
   its state and manifest sidecar under `.offgrid-install/`. First-install
   failures leave no destination; failed replacements restore the previous
   tree and state. Portable zip, full-bundle directory and `.pyz` installs all
   use the transaction. `tests/test_install_transaction.py` covers first-install
   cleanup, lock exclusion, forced replacement, pre/post-health rollback, crash
   recovery, state propagation and large-asset reuse. I2 recovery-archive
   capture and the verify/recover CLI are now implemented.
3. **I2 — recovery bundle and commands.**
   The install transaction captures a verified recovery archive of the
   previous committed install before activation; recovery-bundle failure aborts
   the transaction while the destination is still intact. Archives use
   per-destination generations, and the newest three are retained after commit
   while the committed and active-journal snapshots are protected from pruning.
   A corrupt current install is quarantined instead of deleted. `protect
   --verify` checks an archive and `protect --recover` restores it
   transactionally while preserving models and runtimes.
4. **I3 — runtime-tree replacement hardening. Implemented.**
   Make Python bootstrap, `easy._ensure_runtime()` and
   `fullbundle._replace_tree()` keep the previous tree until the new tree
   passes its health check. This is the hand-off point to Workstream 2.
5. **I4 — cross-platform proof.**
   Failure-injection tests on Python 3.9, 3.10 and 3.12, plus Windows and macOS
   rename/lock coverage.

### Recovery bundle captures

- `RECOVERY.json` with schema, reason, install/previous IDs, versions,
  destinations, transaction ID, manifest digest and restore command.
- Previous `install-manifest.json` and `install-state.json`.
- Previous app files: `offgrid/`, `launch/`, `scripts/`, top-level launchers,
  `README-FIRST.txt`, `offgrid.pyz` when applicable and `config.json`.
- `SHA256SUMS` over the recovery contents and a short `RECOVER.md`.
- Hashes and relative paths for runtimes/models, but **not** their bytes.

It deliberately excludes `models/*.gguf`, `runtime/**`, `.offgrid/`,
`.downloads/`, workspace files, sessions, access keys and other secrets.

### Exit gate

- No existing install is removed before its replacement is staged and verified.
- Every committed install has a valid manifest and state file.
- An injected failure at any pre-commit phase leaves the previous install
  runnable.
- Recovery contents are deterministic, secret-free and independently verifiable.

## 2. Runtime identity and reversible updates

**Why second:** it depends on the manifest, journal, lock and recovery snapshot
from Workstream 1. Its job is to answer “what runtime is this, may it change,
and can the exact previous identity be restored?”

### Contract

- Store a versioned `offgrid.runtime-identity/2` fingerprint at:
  - `runtime/python/.offgrid-runtime.json`
  - `runtime/llama/.offgrid-runtime.json`
- Each fingerprint records:
  - schema, runtime kind, platform and exact version;
  - source release/asset and archive SHA-256;
  - primary binary path, size and SHA-256;
  - deterministic tree digest (`offgrid-tree-v1`);
  - capabilities, including the supported Python range or llama API contract;
  - installer version and creation time.
- Distinguish three identities:
  - `runtime_id`: deterministic hash of the runtime artifact fields;
  - `installation_id`: random local install ID;
  - `identity_id`: deterministic hash of app version, app manifest digest and
    both runtime IDs.
- Verification levels:
  - **quick** on launch: schema, platform, binary hash and recorded runtime ID;
  - **full** on install/update/doctor: tree digest and all immutable entries;
  - **compat** on update: app-required Python range and llama API capability.

### Update gate

Allowed by default:

- fresh install;
- same-identity no-op;
- forward app/runtime patch or minor updates when capabilities match;
- app-only, runtime-only or combined updates that preserve compatibility;
- explicit repair of a missing or invalid runtime, with the old tree
  quarantined.

Blocked by default:

- downgrade or prerelease (explicit opt-in required);
- platform/architecture mismatch;
- missing, malformed or failed fingerprint;
- failed candidate health check;
- incompatible app/runtime capability range;
- active Studio/phone/model server, install lock or unresolved transaction;
- insufficient space for staging and the retained previous tree.

Updates never switch models automatically and never modify `.offgrid` state or
user sessions.

### Phases

1. **R0 — identity library (implemented).**
   Canonical IDs, tree digest and v2 fingerprints for both runtimes are in
   `runtime_identity` and exposed through the runtime command.
2. **R1 — update planner (implemented).**
   `offgrid runtime status|check` reports identity, repair and compatibility
   decisions with dry runs, active-server blocks and stable exit codes.
3. **R2 — shared transactional replacement. Implemented.**
   The installer holds the easy setup lock and the install transaction lock,
   stages, fully verifies and health-checks the candidate, and keeps one
   previous runtime.
4. **R3 — rollback and integration. Implemented.**
   `runtime rollback`, interrupted-rename recovery, easy/full-bundle Python
   replacement checks, the shared `replacement` helper and combined app/runtime
   updates are implemented. Bootstrap scripts still use their own startup
   checks.
5. **R4 — proof and documentation (partial).**
   `docs/RUNTIME_UPDATE.md` and `tests/test_runtime_update.py` cover the
   command, verified downloads, the shared replacement helper and the combined
   app/runtime update with failure rollback. Failure injection on more
   platforms remains.

### Rollback

- Keep one previous complete app/runtime identity by default.
- Failure before commit restores the previous runtime automatically.
- `runtime rollback` verifies the previous fingerprint fully before swapping.
- Preserve `models/`, `config.json`, `.offgrid/` and sessions.
- Retain the failed tree for diagnosis; never silently delete both trees.
- If the previous tree is invalid or missing, refuse and report what must be
  reinstalled. Do not guess at a replacement runtime.
- An app/runtime update is one identity: both change and both roll back
  together.

### Exit gate

- No unverified runtime can be used to start the app.
- An update either commits a complete app/runtime identity or leaves the
  previous identity runnable.
- A failed Python or llama install can never leave neither runtime available.
- Runtime identity is deterministic and independent of install path or time.
- Rollback restores the exact previous identity without touching models or user
  state.

## Phase dependencies

- `I0–I3` and `R0–R3` are complete. `I2` recovery capture and its CLI are
  implemented; `I1` and `I2` also gate `R2` and `R3`.
- `R3` has rollback, recovery and the combined app/runtime update; bootstrap
  scripts still use their own startup checks.
- `R4` has runtime-command, download and combined-update tests and
  documentation; more platform failure injection remains.

## Shared delivery rules

- Build the manifest and transaction primitives once in Workstream 1; do not
  duplicate them in runtime code.
- Land each phase with its tests and failure-injection coverage.
- Keep the launcher and bootstrap checks fail-closed when an install or runtime
  transaction is unresolved.
- Release verification must cover both the artifact manifest and the runtime
  fingerprints.
- Signing is optional and separate from local SHA-256 integrity; do not imply
  that an unsigned manifest proves publisher authenticity.
