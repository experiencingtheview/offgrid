# Runtime update, download, and rollback

OffGrid can inspect, download with a required checksum, replace and roll back
the private `llama` and `python` runtime trees. A local candidate folder must
already contain a version-2 runtime fingerprint (`.offgrid-runtime.json`) whose
tree digest, binary path and binary hash match its files. A combined update can
also replace the app and one or both runtimes as one reversible identity.

## Commands

```console
offgrid runtime status [KIND] [--workspace DIR] [--root APP] [--json]
offgrid runtime check KIND CANDIDATE [--allow-downgrade] [--allow-prerelease] [--json]
offgrid runtime install KIND CANDIDATE --apply [--allow-downgrade] [--allow-prerelease] [--json]
offgrid runtime rollback KIND [--workspace DIR] [--root APP] [--json]
offgrid runtime download KIND URL --sha256 HEX --destination DIR --version VERSION [--archive-name NAME] [--platform KEY] [--apply] [--allow-downgrade] [--allow-prerelease] [--json]
offgrid runtime combined APP_CANDIDATE [--runtime KIND=CANDIDATE] [--apply] [--dry-run] [--allow-downgrade] [--allow-prerelease] [--json]
```

`KIND` is `llama` or `python`. Without `--apply`, `install` and `combined`
are dry runs. `--dry-run` cannot be combined with `--apply`. The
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
  cannot replace `runtime/llama` at the same time. The easy setup lock now sits
  beside the app folder (`.<app-name>.offgrid-install.lock`) on desktop
  systems, so a combined update can replace the app folder while holding it.
  Termux keeps the lock in private home storage.
- The candidate is copied to a bounded staging folder, verified against its
  fingerprint, and passes a short `--version` health check before the current
  tree is moved.
- The current verified tree becomes `runtime/<kind>.previous`. One previous
  generation is kept. The final path is verified and health-checked again while
  the previous tree is still in place; a failure restores it and keeps the
  failed candidate at `runtime/<kind>.failed` for diagnosis.
- A successful standalone runtime install or rollback updates the runtime
  entries, totals and runtime hashes in `install-manifest.json` to match the
  disk. If that manifest update fails, the runtime change is rolled back.
- Runtime commands and `offgrid doctor` use the app folder found by
  `runtime_identity.inspect_app` or `find_app_root`. Set `OFFGRID_APP_ROOT` to
  an app folder to select it explicitly when the workspace is in another
  folder. Doctor exits `1` when the resolved app folder has a failed runtime
  update health check.
- `rollback` fully verifies and health-checks the previous tree before swapping
  it back. An invalid or missing previous tree is refused. Models,
  `config.json`, `.offgrid/` and user sessions are never touched.
- A durable marker in `runtime/` records each swap. If an update stops before
  the final checks pass, even after the candidate folder reached the current
  path, the next runtime update or rollback restores the previous tree, keeps
  the uncommitted candidate in the failed slot, and removes orphan staging
  folders. The marker is marked committed only after the final verification
  and health check pass. `runtime status` warns about a pending marker.
- `offgrid/replacement.py` holds the shared transactional replacement helper
  used by the runtime updater, easy setup and the full-bundle builder. It never
  follows links when a tree is removed or replaced.

## Verified runtime downloads

`offgrid runtime download` downloads an archive, checks its SHA-256, extracts
it with the shared safe extractor, writes a version-2 runtime fingerprint and
verifies the candidate tree. A SHA-256 is required; an empty or malformed value
is refused. Only `http` and `https` URLs are accepted, and the URL must name a
`.zip`, `.tar.gz` or `.tgz` archive (or pass `--archive-name`). Unsafe archive
members, links that leave the runtime tree, and archives without the expected
binary fail closed without creating the destination folder.

```python
from pathlib import Path
from offgrid.runtime_update import download_runtime_candidate

report = download_runtime_candidate(
    "llama",
    "https://example.invalid/llama-linux-x64.zip",
    Path("/tmp/llama-candidate"),
    "<required SHA-256>",
    version="b4600",
    apply=True,
    root=Path("/path/to/offgrid"),
    workspace=Path("/path/to/workspace"),
)
```

The report names the verified candidate, fingerprint and archive checksum. With
`apply=True` the candidate is passed to the same transactional installer; if
the install is blocked or fails, the downloaded candidate is kept so the user
can inspect or retry it. Without `apply=True` only the candidate folder is
created. Use `archive_name` when the URL path has no archive suffix.

## Combined app and runtime update

`offgrid runtime combined` updates an existing managed app install and one or
both runtimes as one reversible identity. The app candidate must be a complete
bundle directory with a valid install manifest; the target app must have a
committed `install-state.json`. With `--apply` (and without `--dry-run`), it:

1. verifies the app candidate and plans every runtime candidate without writing;
2. creates an app-only source that excludes the candidate's runtime and model
   trees, keeps the current `config.json` bytes, and builds a manifest for the
   app files while preserving the installed model entries and the runtime
   entries that this update does not replace. A runtime kind that has a
   verified replacement candidate is checked again after that runtime install;
3. installs the app through the install transaction, which first captures a
   recovery archive of the old app;
4. installs each changed runtime through the verified runtime transaction,
   keeping its previous tree;
5. verifies the final app manifest with checksums and runtime identities and
   checks that `config.json` is unchanged; then
6. reports the previous and new combined identity.

If the app install fails, its own transaction restores the old app and no
runtime is changed. If a runtime install or final check fails, every runtime
that already changed is restored and the previous app is restored from the
recovery archive. The old `config.json` bytes are put back exactly. Models and
`.offgrid/` state are never changed. A combined update refuses to change
models: a candidate that adds, removes or changes a model is blocked with
`model_change_blocked`; use a field pack or a separate model step for that.

```python
from pathlib import Path
from offgrid.runtime_update import install_combined_update

report = install_combined_update(
    Path("/path/to/offgrid"),
    Path("/media/USB/offgrid-next"),
    runtimes={
        "llama": Path("/tmp/llama-candidate"),
        "python": Path("/tmp/python-candidate"),
    },
    dry_run=True,
)
```

Dry-run reports include the app decision, each runtime plan, blocked codes and
the identity before the update. The app manifest produced by a combined update
lists app files, user state, and the preserved runtime and model entries;
runtime entries are refreshed to match the installed runtime trees and
verified by their version-2 fingerprints. `install_combined_update` also has
the alias `update_identity`.

## Limits

- A runtime download needs a SHA-256 that the caller already trusts. OffGrid
  does not fetch a checksum for you.
- Runtime updates do not change a model.
- A combined update needs an existing managed app install and does not change
  models. It keeps the previous runtime trees for per-runtime rollback and
  reports the app recovery archive created before the app swap.
- After a successful combined update, runtime rollback is available per kind
  with `offgrid runtime rollback`. Restoring the previous app after a successful
  update uses the reported recovery archive with `offgrid protect --recover`;
  the combined update restores both automatically only on failure.
- The bootstrap scripts still use their own startup checks. Run
  `offgrid runtime` for an explicit runtime update, download or rollback.
- A health check runs the candidate binary with `--version`. It does not run a
  model prompt or prove that every feature of the runtime works.
