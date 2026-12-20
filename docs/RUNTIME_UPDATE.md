# Runtime update and rollback

OffGrid can inspect, replace and roll back the private `llama` and `python`
runtime trees without downloading anything. A candidate folder must already
contain a version-2 runtime fingerprint (`.offgrid-runtime.json`) whose tree
digest, binary path and binary hash match its files.

## Commands

```console
offgrid runtime status [KIND] [--workspace DIR] [--root APP] [--json]
offgrid runtime check KIND CANDIDATE [--allow-downgrade] [--allow-prerelease] [--json]
offgrid runtime install KIND CANDIDATE --apply [--allow-downgrade] [--allow-prerelease] [--json]
offgrid runtime rollback KIND [--workspace DIR] [--root APP] [--json]
```

`KIND` is `llama` or `python`. Without `--apply`, `install` is a dry run. The
command reports the current identity, candidate identity, blocked reasons and
the next action. `status` exits `1` when the current runtime is present but
unverified, when an install transaction journal is unresolved, or when a
pending runtime swap needs recovery.

## Safety checks

- The planner and installer refuse an active local Studio, Control Center or
  model server. The command checks loopback model endpoints and the default
  Studio and Control Center ports (`8099` and `8098`). A checker error blocks
  the change.
- The runtime update takes the easy setup lock (`offgrid.easy.install_lock_path`)
  and the shared install transaction lock. Easy setup and runtime updates
  cannot replace `runtime/llama` at the same time.
- The candidate is copied to a bounded staging folder, verified against its
  fingerprint, and passes a short `--version` health check before the current
  tree is moved.
- The current verified tree becomes `runtime/<kind>.previous`. One previous
  generation is kept. The final path is verified and health-checked again while
  the previous tree is still in place; a failure restores it and keeps the
  failed candidate at `runtime/<kind>.failed` for diagnosis.
- `rollback` fully verifies and health-checks the previous tree before swapping
  it back. An invalid or missing previous tree is refused. Models,
  `config.json`, `.offgrid/` and user sessions are never touched.
- A durable marker in `runtime/` records each swap. If an update stops before
  the final checks pass, even after the candidate folder reached the current
  path, the next runtime update or rollback restores the previous tree, keeps
  the uncommitted candidate in the failed slot, and removes orphan staging
  folders. The marker is marked committed only after the final verification
  and health check pass. `runtime status` warns about a pending marker.

## Limits

- Runtime updates do not download a runtime and do not change a model.
- App and runtime updates are not yet one combined transactional identity; an
  app install and a runtime update are separate actions.
- The bootstrap scripts still use their own startup checks. Run
  `offgrid runtime` for an explicit runtime update or rollback.
- A health check runs the candidate binary with `--version`. It does not run a
  model prompt or prove that every feature of the runtime works.
