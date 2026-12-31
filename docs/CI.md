# Continuous integration

The `Tests` workflow is the gate for every change. The default branch is
expected to receive changes through a pull request with verified commits.

## Run the checks locally

Run the Python suite from the repository root:

```console
python3 -m unittest discover -s tests -t .
python3 scripts/run_tests_parallel.py --jobs 4   # balanced parallel shards
```

The parallel runner uses the same unittest loader with no extra dependency and
stops with a non-zero status when any shard fails. CI runs it on Python 3.9,
3.10 and 3.12 on Ubuntu and Windows.

The `macos_followups` job runs a focused set of runtime update, backup and
restore drill, field pack and Studio security tests on `macos-26-intel` (macOS
26 on Intel) with Python 3.12. It exercises the POSIX paths and BSD tools that
the Ubuntu and Windows jobs do not fully cover.

Every macOS job in the `Tests` workflow uses the Intel runner label
`macos-26-intel`. GitHub's hosted arm64 macOS runners (`macos-latest`) often
stay queued when capacity is short, and a queued job is cancelled after about
15 minutes. The Intel image is the same macOS release. Existing check names
stay the same so the `Tests` ruleset does not change.

The weekly `macOS deep tests` workflow (`.github/workflows/macos-deep.yml`)
adds coverage that is too slow or capacity-sensitive for every pull request.
It runs the first-run launcher smoke test on the arm64 `macos-latest` pool and
the full Python test suite on `macos-26-intel`. Both jobs can also be started
by hand from the Actions tab. They are separate from the required `Tests`
checks, so an arm64 capacity cancel cannot block a pull request.

The `package` job uploads the verified wheel, and the wheel install and
desktop shortcut jobs install that artifact with `--no-index` instead of
building from the network again. The `windows_runtime_archive` job keeps its
existing check name, and it also verifies every pinned Python runtime archive
and tree digest (including the arm64 entries) and gives the verified macOS
Intel archive to the portable setup job. The macOS smoke test still checks the
archive SHA-256 and tree digest before launch. Long network steps have their
own timeouts so a stall fails with logs instead of cancelling the whole job.

The test suite scans `offgrid/`, `scripts/` and `tests/` for raw `http.server`
server classes, `wsgiref`'s `WSGIServer` and `make_server`, and constant-string
`getattr` lookups of those names. Local servers written in Python must use
`OffGridHTTPServer` so binding never waits on a reverse DNS lookup.

Check private data before a push:

```console
python3 scripts/private_data_guard.py
```

The guard scans tracked text files and public ZIP archives for local account
paths. Set `OFFGRID_PRIVATE_TERMS` (or `OFFGRID_PRIVATE_TERMS_FILE`) to add a
private deny-list; matched values are never printed.

Run the badge worker tests with Node 24:

```console
node --test ci-badge/worker.test.js
```

Run the Studio peer panel renderer test with Node 24:

```console
node tests/offgrid_peers_panel.mjs
```

Run the Studio browser tests with Node 24 and Chrome or Edge:

```console
node --test tests/studio_recall_browser.test.mjs
node --test tests/studio_guides_browser.test.mjs
```

These tests skip when no browser or WebSocket support is available. CI fails
instead of skipping. Set `RV_HUB_BROWSER` to a browser path when the browser is
not in a standard location.

Run the RV hub suite. The browser tests start real Chrome processes:

```console
cd rv-hub
node --experimental-websocket --test \
  --test-concurrency=1 \
  --test-skip-pattern="documented nginx server block"
```

The documented nginx TLS proxy test is a separate step. It needs nginx,
OpenSSL and Chrome:

```console
cd rv-hub
RV_HUB_NGINX="$(command -v nginx)" \
RV_HUB_BROWSER="$(command -v google-chrome || command -v chromium)" \
node --experimental-websocket --test tests/nginx-proxy.test.mjs
```

Check shell changes for syntax:

```console
sh -n scripts/termux_hub.sh
```

Some launcher and Termux tests are POSIX-only. They skip on Windows. A skip is
not a pass; CI runs them on Ubuntu.

## Pull requests and signed commits

1. Create a feature branch from the current default branch.
2. Make one focused change. Add or update a test for new behavior.
3. Sign the commit. For SSH signing, register the public key on GitHub as a
   signing key, then run:

   ```console
   git config gpg.format ssh
   git config user.signingkey ~/.ssh/id_ed25519.pub
   git commit -S
   ```

   GPG signing works too. `git log --show-signature -1` checks the local
   signature; GitHub shows `Verified` when it accepts the key.
4. Push the branch and open a pull request. The pull request is the normal
   review and CI route.
5. Wait for every required check. Keep the branch up to date with the base
   branch; the ruleset requires the branch to be current before merge.
6. Merge through the pull request. Do not force-push the base branch.

The repository ruleset requires a pull request, verified signatures and a
linear history for protected branches. An administrator can bypass a rule with
a direct or force push. That bypass is for emergencies, not for normal work. A
bypassed push can still run CI, but it skips the review and signature gate. Do
not use a bypass to land a feature or a test fix.

## Pinned actions and build tools

Every third-party action in `.github/workflows/` is pinned to a full 40-character
commit SHA with a `# vN` comment. A moved tag must not change the code that CI
runs. Change a pin only after reviewing the new commit.

`requirements/build.txt` pins the exact build tools used by the package job and
`scripts/reproducible_wheel.py`. Keep the pins in sync with that script and its
tests. The pinned `setuptools` 84.1.0 needs Python 3.10 or newer, so the
packaging job runs on Python 3.12; the runtime tests still cover Python 3.9.

## Concurrency

The workflow has one concurrency group per ref:

```yaml
concurrency:
  group: tests-${{ github.ref }}
  cancel-in-progress: true
```

A new push to the same branch or pull request cancels the older run for that
ref. This frees shared runners for the newest commit and keeps the queue short.
The cancellation does not affect other branches or other pull requests.

A cancelled run is not a pass. Check the newest run for the ref. If a check
failed for a clear infrastructure reason, rerun that job once. Do not rerun
until it turns green, and do not hide a real failure.

The RV hub suite runs with `--test-concurrency=1`. One browser test file runs at
a time. Each file starts a full Chrome instance; parallel starts can fail to
open a DevTools port on a loaded shared runner, so the suite is serial. The
documented nginx TLS proxy test stays in its own step and is unchanged.
