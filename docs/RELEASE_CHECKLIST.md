# Release checklist

Nothing here authorises a tag, a GitHub release, or a package upload by itself.
Those are separate decisions for the maintainer.

## Before tagging

- [ ] Set the version in `offgrid/__init__.py` (the single source of truth).
- [ ] Update `CHANGELOG.md` and the test count/commands in `README.md`.
- [ ] `python3 -m unittest discover -s tests -t .` passes on Python 3.9, 3.10
  and 3.12.
- [ ] Use Python 3.10 or newer for the build tools (`requirements/build.txt`
  pins `setuptools` 84.1.0, which needs it). The wheel is built twice with
  those tools, deterministically repacked, byte-identical, and installed
  offline in a clean virtual environment.
- [ ] The full-bundle reproducibility gate uses `fullbundle-inputs.json` and
  the tiny checked-in fixtures; it must not query GitHub latest releases or
  download real runtimes or model weights in CI.
- [ ] The required Tests checks and the `Tests` ruleset are in place (see
  [Required Tests checks and branch protection](#required-tests-checks-and-branch-protection)).
- [ ] `python3 -m offgrid demo --no-color` succeeds.
- [ ] `python3 -m offgrid security review` has no unreviewed critical finding.
- [ ] `git status` contains only intended files; no models, virtualenvs, build
  output, keys, `.env`, or generated bundles.

## Clean install and bundle

Use Python 3.10 or newer and a separate output directory:

```console
python3 -m pip install -r requirements/build.txt
python3 scripts/reproducible_wheel.py --repo . --outdir /tmp/offgrid-dist --install
python3 -m venv /tmp/offgrid-venv
/tmp/offgrid-venv/bin/pip install /tmp/offgrid-dist/offgrid-*.whl
/tmp/offgrid-venv/bin/offgrid --version
/tmp/offgrid-venv/bin/offgrid-launch --version
mkdir -p /tmp/offgrid-work && cd /tmp/offgrid-work
/tmp/offgrid-venv/bin/offgrid demo --no-color
/tmp/offgrid-venv/bin/offgrid distribute --build /tmp/offgrid-portable.zip --with-tests
```

- [ ] The wheel installs without network access beyond the package index.
- [ ] `offgrid --version`, `offgrid-launch --version`, and `offgrid demo` work
  from the wheel.
- [ ] The portable zip contains `OffGrid.sh`, `OffGrid.command`, `OffGrid.bat`,
  `launch/`, `scripts/`, `README.md`, `LICENSE`, `pyproject.toml`, `offgrid/`,
  `offgrid.pyz`, and `tests/` when requested.
- [ ] The zip extracts and `offgrid.pyz --version` runs.
- [ ] A `distribute --to` install to a temporary mounted directory works.

## Real-model smoke tests

These need actual hardware and downloaded weights. Record the machine, model,
and result; do not mark a model tested because its dry-run planned correctly.

- [ ] 3B: `offgrid doctor`, one small `run`, and a failing-test repair.
- [ ] 7B: `offgrid doctor`, a multi-file `run`, tool calling, and verification.
- [ ] 14B: `offgrid doctor`, plan/review quality check, and verification.
- [ ] 35B: machine has about 32 GB RAM and enough free disk; `doctor` identifies
  the model, a small `run` completes, and the model file's SHA-256 matches the
  pinned value.
- [ ] Ollama, llama.cpp, and at least one other OpenAI-compatible server path
  where the platform supports it.
- [ ] A CPU-only machine reports honest timings rather than claiming GPU speed.

## Cross-platform

- [ ] Ubuntu (Python 3.9, 3.10 and 3.12) full suite.
- [ ] Windows wheel install and `offgrid demo` or `offgrid --version`.
- [ ] macOS wheel install and `offgrid --version`; Apple Silicon launcher check.
- [ ] Portable bundle built on each target platform; do not reuse an x86-64
  Linux runtime on Apple Silicon.
- [ ] `offgrid protect --kit`, `--backup`, `--restore`, a signed restore,
  `--verify` on a recovery archive, and `--recover` over an existing destination.

## Security and integrity

- [ ] Model SHA-256 values in `offgrid/fullbundle.py` match the upstream files.
- [ ] `offgrid protect --check --backup ... --sign-key ...` passes; a modified
  copy fails.
- [ ] Fleet `serve` prints the cleartext-HTTP warning.
- [ ] A wheel install built bundle is tested; no missing data files.
- [ ] No secrets in the diff or artifacts. Check `git diff` and the built zip.
- [ ] `python3 scripts/private_data_guard.py` is clean, with
  `OFFGRID_PRIVATE_TERMS` set from the private deny-list when available.

## Required Tests checks and branch protection

The default branch must require every Tests job before a release is tagged. The
repository script creates or updates a ruleset named `Tests` for
`~DEFAULT_BRANCH`:

```console
python3 scripts/apply_tests_ruleset.py --dry-run   # show the API body only
GITHUB_TOKEN=... python3 scripts/apply_tests_ruleset.py
GITHUB_TOKEN=... python3 scripts/check_tests_ruleset.py   # live drift check
```

The token needs permission to administer repository rulesets (fine-grained:
Administration read and write; classic: `repo`). GitHub Free does not offer
rulesets for a private repository, so this needs GitHub Pro or a public
repository. The script is idempotent: re-running it after a job name changes
updates the same ruleset instead of creating a duplicate. It prints the ruleset
URL and required contexts on success.

The read-only check compares the ruleset GitHub actually enforces with
`REQUIRED_CHECKS` in the apply script. It exits non-zero when a required check
is missing or unexpected, or the ruleset is inactive, not strict, or no longer
targets the default branch. The offline test suite keeps `REQUIRED_CHECKS`
aligned with the job names in `.github/workflows/tests.yml`. Administration read
access to repository rulesets is enough for the check; write access is only
needed to apply a change.

The required contexts are:

- `Full test suite (Python 3.9)`
- `Full test suite (Python 3.10)`
- `Full test suite (Python 3.12)`
- `Full test suite on Windows (Python 3.9)`
- `Full test suite on Windows (Python 3.10)`
- `Full test suite on Windows (Python 3.12)`
- `RV hub tests, browser auth and nginx TLS proxy`
- `Installed wheel and portable bundle`
- `Portable release setup on ubuntu-latest`
- `Portable release setup on macos-latest`
- `Portable release setup on windows-latest`
- `Wheel install on windows-latest`
- `Wheel install on macos-latest`
- `macOS BSD tree digest parity`
- `Windows PowerShell tree digest parity`
- `Windows process-time recovery`
- `Desktop shortcut on Windows`
- `Desktop shortcut on macOS`
- `Desktop shortcut on Linux`
- `Windows launcher messages`
- `Windows launcher without Python`
- `Windows one-click setup without Python`
- `Pinned Windows runtime archive`
- `Portable download CPU benchmark`
- `Secret scanning`
- `Private data guard`

`Publish public CI status` is deliberately excluded: it is skipped on pull
requests, so it cannot report a useful pull-request result. The ruleset also
requires the branch to be up to date (`strict_required_status_checks_policy`).
Administrators and deploy keys may bypass it, so the owner can still push a
release commit directly while the checks gate pull request merges.

Verify before tagging:

- [ ] Settings -> Rules -> Rulesets shows an active `Tests` ruleset targeting
  the default branch.
- [ ] `GITHUB_TOKEN=... python3 scripts/check_tests_ruleset.py` reports that
  the live ruleset matches the workflow, including its strict policy and
  default-branch target.
- [ ] The ruleset lists the required contexts above and no badge job.
- [ ] A pull request shows the Tests checks; a failing or missing check blocks
  merging, and the merge stays disabled until the branch is up to date.
- [ ] If the GitHub plan still refuses rulesets, record that branch protection
  could not be applied instead of treating the release as protected.

## Tag and publish (maintainer only)

Release tags are annotated and **signed**. The workflow refuses a lightweight or
unsigned tag, asks GitHub to verify the signature, and requires the tagged
commit to be the checked-out commit and an ancestor of the default branch. Use
the SSH signing key registered with your GitHub account (GPG works too if that
is what GitHub verifies):

```console
git config gpg.format ssh
git config user.signingkey ~/.ssh/id_ed25519
```

For SSH-signed tags, a local `git tag -v` also needs
`gpg.ssh.allowedSignersFile`; GitHub is the authoritative verifier in the
workflow.

Before the first signed release, generate an Ed25519 seed offline, keep it at
mode `0600` outside the repository, and add it as the `OFFGRID_RELEASE_KEY`
GitHub Actions secret. Replace the placeholder public key in
`offgrid/release_keys.py` with the matching public half; never put the seed in
the source tree. `python3 scripts/sign_release.py ZIP --key SEED --print-public-key`
prints the key ID and public key for that file. The workflow refuses to publish
when the secret is absent or does not match the pinned key.

Once `__version__` in `offgrid/__init__.py` is bumped and merged to `main`, the
tag is the whole release step:

```console
TAG="v$(python3 -c 'import offgrid; print(offgrid.__version__)')"
git tag -s "$TAG" -m "OffGrid release"
git tag -v "$TAG"   # local sanity check; GitHub verifies authoritatively
git push origin "$TAG"
```

- [ ] Tag only after the checks above, and only from a committed annotated
  signed tag on `main`.
- [ ] The pushed tag triggers `.github/workflows/release.yml`. It first verifies
  that the tag is annotated and signed, that GitHub verifies the signature, that
  HEAD is the tagged commit, and that the commit is on the default branch. It
  then checks that the tag matches `offgrid/__init__.py` and fails instead of
  publishing a bundle labelled with a different version.
- [ ] The workflow derives `SOURCE_DATE_EPOCH` from the commit and builds the
  portable ZIP and `.pyz` twice in isolated directories; both SHA-256 pairs
  and the release artifacts must match before signing.
- [ ] The workflow builds `offgrid-portable.zip`, checks it, signs
  `offgrid-release.json` into `offgrid-release.json.sig`, verifies the signature,
  writes `SHA256SUMS`, and attaches all four files to the release; it does not
  publish to PyPI and does not upload a wheel or sdist.
- [ ] The workflow stages `build/site-release` from the same signed `dist/`
  artifact, verifies the copied ZIP, manifest, signature and `SHA256SUMS`,
  stores the ZIP under its digest as `public/offgrid-portable-<sha256>.zip`,
  and writes `public/deployment.json` with the commit, artifact digest, ZIP
  size, deploy ID and timestamp. It uploads the bundle
  as the `offgrid-site-release` artifact.
  It does **not** run a production site deploy.
- [ ] Re-running the workflow with an existing tag replaces the asset in place
  and refreshes the notes on the release.
- [ ] `CHANGELOG.md` has a `## [<version>] - <date>` section; the workflow
  publishes it as the release notes and fails rather than publishing a release
  with no notes.

## Deploy the site bundle (maintainer, after the release)

The workflow stops before production. It uploads the verified bundle, but it does
not deploy the site; that remains a separate review decision.

1. Download the `offgrid-site-release` artifact from the successful workflow
   run.
2. Confirm the digest-named `public/offgrid-portable-<sha256>.zip` and
   `public/SHA256SUMS` describe the GitHub release just published. The bundle
   has no copy under the stable download name: `/offgrid-portable.zip` is a
   Worker redirect. The stage script already re-verified the manifest and
   signature after copying.
3. Before deploying, run the portable-download CPU benchmark on the target
   platform and keep its PASS output with the release evidence:

   ```console
   node scripts/benchmark_release_download.mjs \
     --output build/portable-download-benchmark.json
   ```

   The helper reads `public/SHA256SUMS`, passes the digest-named ZIP with
   `--archive`, uses the 10 ms budget and 2 ms reserve, and exits with the
   benchmark status. It writes the JSON and prints `archive_bytes` and
   `measured_cpu_ms`; keep both with the release evidence. The benchmark takes
   15 individual requests and gates on the median, so one noisy sample does not
   fail the release. It exits non-zero when the median loses the 2 ms reserve
   under the 10 ms Workers Free budget. Run it on hardware
   representative of the Worker target; a slower development laptop is not
   release evidence. The 2026-12-08 edge sample was 7.85 ms, only 0.15 ms below
   the 8 ms ceiling. The Tests workflow runs the
   same gate in the `Portable download CPU benchmark` job and uploads its JSON
   when it exists as `offgrid-portable-download-benchmark-<run>-<attempt>`.
   Keep that artifact
   with the release evidence. Set the repository variable
   `OFFGRID_BENCHMARK_RUNNER` to a single representative runner label; the
   target runner keeps the blocking gate. The fallback hosted runner is
   advisory: its slowness (the benchmark step stops after 12 minutes), or a
   missing result file, does not fail the branch, and it is not proof of the
   target margin.
4. Deploy the bundle's `deploy.json` with the Freebuff Sites production flow.
5. Dispatch the `Post-deploy site health` workflow from the deploy process.
   Send a `repository_dispatch` event named `site-deployed` with the deployed
   URL in `client_payload.url`, or let a successful GitHub deployment status
   start it. A failed page, stable, or validator check fails that CI job. Do
   not mark the deploy complete until it passes. If the deploy process cannot
   dispatch it, run the same probe locally as a fallback:

   ```console
   python3 scripts/alert_site_health.py --require-validator --json --output build/site-health.json
   ```

   The workflow uses the production origin, records the page and stable GET/HEAD
   statuses, page/stable 503 counts, and validator match/mismatch, including the
   artifact HEAD size and ZIP content type when the release publishes them. It
   exits non-zero for a 503, an unexpected status, or a page, page-link,
   stable-target, checksum, size, or content-type mismatch. It also exits
   non-zero when `validator_match` is not true, so a partial check such as an
   edge HEAD without `Content-Length` cannot pass. The probe and the signed
   checker share the page digest, checksum, redirect, and size rules. Neither
   uses an ETag as a byte proof. This is one probe; it does not add multi-region
   monitoring. The signed checker in the next step remains the byte-level gate.
6. Run the post-deploy check against production:

   ```console
   python3 scripts/check_site_deployment.py \
     --url https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page \
     --bundle build/site-release
   ```

   The checker first verifies `public/offgrid-release.json` and its detached
   `public/offgrid-release.json.sig` against the pinned Ed25519 key, verifies
   the staged ZIP's bytes and install manifest against that signed record, and
   requires the deployment record from the bundle's verified assets directory
   (`public/deployment.json` in the normal layout) to carry the signed
   manifest's artifact digest. A bundle that is internally consistent but was
   not signed by the release key fails before production is contacted. The
   checker then fetches the uncached `/version` endpoint, compares the commit,
   artifact SHA-256, size, deploy ID and timestamp with that verified
   deployment record. The checker fetches the uncached page and `SHA256SUMS`,
   requires the page digest
   and every marked download link to name the signed artifact, requests
   `/offgrid-portable.zip`, requires an uncached redirect to the same
   `/offgrid-portable-<sha256>.zip`, and checks that the file's cache is
   bounded. It requires the stable and artifact HEAD responses to succeed.
   HEAD is an availability check: the checker then always downloads and hashes
   the 5.3 MiB ZIP against the signed digest and size. A size mismatch fails. A
   staged bundle missing `artifact_size` is rejected before production is
   contacted. It exits non-zero on the first mismatch.

   The signature covers the ZIP bytes and install manifest, not `commit`,
   `deploy_id` or `deployed_at`. Those fields are compared with the bundle's
   deployment record, so a different valid signed release would also pass;
   keep the bundle from the release run you actually deployed.
7. Confirm the page's digest-bound ZIP and the stable `/offgrid-portable.zip`
   redirect both resolve to the same artifact attached to GitHub. The checker's
   digest check proves the bytes; the release attachment remains the signed
   publisher record.

The workflow writes `deploy_id` as `<run_id>-<run_attempt>` and `deployed_at` as
the UTC time the verified bundle was staged. Both values are part of
`public/deployment.json`; production must serve those exact values.
