# Integration gate log

Date: 2026-12-21
Main before this batch: `588317f`

This log records the integration gate for parallel work. A batch can land only
when an independent review finds no open blocker, every fix has a regression
test, the full test suite is green, and the push path is recorded.

## Active batch — review fixes on main

Base: `588317f`
State: reviewed and full suite green; lands in this batch's commit on `main`.
Independent review: `bb304e9..588317f` plus the pending branch below.

Fixed with regression tests:

1. **Control refresh updates the Chat route card.** Refresh now reloads
   `/api/model/peers`, and opening Control reloads it too. Regression test in
   `tests/control_field_commands.mjs` clicks Refresh on Control after an
   external settings change and checks the route card, note, and chat note.
2. **Bounded, terminal-safe endpoint model names.** `GET /v1/models` results
   accept only names that pass the 160-character, no-whitespace, no-control
   rule, and duplicates are dropped. CLI human output strips terminal controls
   and bounds untrusted text. Regression tests in
   `tests/test_control_local_endpoint.py` and `tests/test_command_cli.py`.
3. **Lazy model picker buttons.** Hidden model-picker buttons are built only
   while the list is open and cleared when it closes. Regression test in
   `tests/control_field_commands.mjs`.
4. **Private-data guard fixture.** An earlier test wrote a literal Windows
   user-profile path, which the private-data guard flags. The test now builds
   the path from parts; `tests/test_private_data_guard.py` covers the rule.
5. **CI ruleset drift.** The `macOS runtime, backup, field pack and security
   tests` workflow job was missing from `REQUIRED_CHECKS`. Added it to
   `scripts/apply_tests_ruleset.py`; the drift test in `tests/test_ci_ruleset.py`
   covers it. The live GitHub ruleset still needs an owner run of
   `scripts/apply_tests_ruleset.py` with an administration token.
6. **Pinned full-bundle fixture health check.** Fixture builds ran the runtime
   startup check on pinned, hash-verified inputs, which fails on Windows for
   the synthetic Python fixture. Pinned inputs now skip the startup check, as
   the pinned llama input already did. The fixture build test in
   `tests/test_reproducible_fullbundle.py` now fails if the health check is
   called for pinned inputs.
7. **Studio rejection drain.** Error responses that close the socket now drain
   a bounded unread request body first. Closing with unread data can send TCP
   RST on Windows and hide the 403/415 response from the client. The drain is
   bounded by `MAX_BODY`, reads only data already waiting for up to 0.1s, and
   resets its body-read state on each HTTP/1.1 keep-alive request. Regression
   test in `tests/test_studio.py` sends an accepted JSON POST and then a
   rejected plain-text POST over one connection.

Checks for this batch:

- Focused Python tests: 68 passed for the review fixes; 32 passed for the CI
  ruleset, full-bundle, and private-data guard tests; 9 passed for the
  private-data guard and model-health fixture tests; 2 Studio tests passed and
  `tests.test_studio` ran 101 tests, OK with 1 skipped, after the keep-alive
  drain fix.
- `node tests/control_field_commands.mjs`: `CONTROL_FIELD_COMMANDS_OK`.
- `node scripts/control_browser_check.mjs`: `CONTROL_BROWSER_CHECK_OK`.
- Full Python suite: `python scripts/run_tests_parallel.py --jobs 8 --verbose`
  ran 3,404 tests in 8/8 passing shards, OK with 216 skipped, exit 0.
- `python -m py_compile`, `node --check`, and `git diff --check`: passed.

## Pending GitHub-visible branch

- Branch: `origin/freebuff/a6912b725c084e5b4b362b69` (`369c952`, local branch
  has the same commit).
- Scope: 1 commit, 74 files, +37,233/-189, including 17 new modules and 19 new
  test files for the local-first homestead feature set.
- Base: `83d42e5` (Nov 9); 133 commits behind current `main`.
- Conflict files against current `main` (14): `CHANGELOG.md`, `MANIFEST.in`,
  `README.md`, `SECURITY.md`, `docs/TROUBLESHOOTING.md`, `offgrid/agents.py`,
  `offgrid/cli.py`, `offgrid/config.py`, `offgrid/fleet.py`,
  `offgrid/library.py`, `offgrid/memory.py`, `offgrid/prompt.py`,
  `offgrid/voice.py`, `pyproject.toml`.
- Gate decision: **BLOCKED — do not merge as one batch.** Port unique features
  onto current `main` in small batches. Fix each blocker before its batch
  lands, with a regression test per fix:
  1. High: `offgrid/hub.py` HTTP client keeps the default `ProxyHandler`, so
     bearer tokens and envelopes can leave through proxy environment variables.
     Use `ProxyHandler({})` and test with a proxy trap.
  2. High: `offgrid/keyrotation.py` changes credentials before saving the new
     generation; a mid-rotation failure can leave partial state. Preflight or
     stage writes, fail closed, and test an injected failure.
  3. High/Medium: `offgrid/pairing.py` has no connection cap or socket timeout.
     Add a bounded connection limit and timeout, then test idle connections.
  4. Medium: `offgrid/evidence.py` re-share deletes the whole export folder,
     including unrelated files added later. Delete only recorded files or
     refuse extra files, and test the extra-file case.
  5. Medium: unauthenticated `/pair/info` exposes hostname, device count, and
     footage-sharing state. Return minimal pre-auth data and test it.
  6. Medium: `offgrid/hub.py` relay fan-out can create one worker executor per
     concurrent receive. Use a shared bounded delivery path and test thread
     bounds on low-power hardware.
  7. Low/docs: `offgrid/meshcrypto.py` says "in transit and at rest" while
     stored hub payloads are decrypted in `hub.db`. Correct that wording and
     list all opt-in network paths in `SECURITY.md` and `README.md`.

Suggested port batches (full suite green after each):

1. Standalone local tools and docs: `greenhouse`, `road_survey`, `meshcrypto`,
   `notices`, `quickstart`, `welcome`, starter guides.
2. Local evidence and field tools: `evidence`, `camera`, `voice_call`, `idle`,
   `homestead`, `home_cli`, and CLI wiring.
3. Learning and network features: `lesson_scan`, `lesson_research`, `memory`
   and `library` integration, `hub`, `pairing`, `keyrotation`, and their docs.

## Local-only branches

These branches are not on `origin`. None are approved to merge.

- Patch-equivalent to `main`: `badge-aggregate-test`, `badge-post-tests`,
  `badge-sqlite-tests`, `badge-stale`, `node-badge-tests`,
  `ref-condition-test`, `schedule-tests`, `first-run-setup`, `setup-wizard`.
- Stale or superseded snapshots: `ci/windows-easy-bootstrap` (one obsolete
  portable zip/ruleset commit), `freebuff/apply-remaining-repository-security-settings`,
  `freebuff/test-stability`, `freebuff/verify-3f71d01`,
  `freebuff/ccc76d09686af7517ca03532` (workflow changes already in `main` in
  newer form), and `dependabot/github_actions/github-actions-72bae3d27f`
  (refresh action bumps through Dependabot instead of merging).
- Merged ancestor: `freebuff/wall-phone`.

## Conflict log

| Source | Visibility | State | Conflicts with main | Action |
| --- | --- | --- | --- | --- |
| `main` batch `588317f` follow-up fixes | GitHub-visible after push | Reviewed; 3,404 tests pass | None | Commit and push |
| `origin/freebuff/a6912b725c084e5b4b362b69` | GitHub-visible | Blocked; 1 commit, 133 behind | 14 files listed above | Port in 3 small batches; fix 7 blockers |
| 9 local badge/setup branches | Local-only | Patch-equivalent | None | Ignore or delete |
| 6 local stale/dependabot branches | Local-only | Superseded | High/medium | Do not merge; refresh Dependabot separately |
| Threads D/E/C follow-up queue | Not present in this workspace or on `origin` at check time | Queued elsewhere | Unknown until a branch or patch arrives | Review each batch on arrival; never merge a combined big batch. Thread C recurring review sweep is still pending in thread C and was not sent from here. |

## Visibility and push path

- GitHub-visible: `origin/main` at `588317f`, the follow-up fix commit from
  this batch, and the blocked homestead branch above.
- Local-only: 16 branches are listed under local-only (15 unmerged plus the
  merged `freebuff/wall-phone`); none has a live upstream branch on `origin`.
  One stale branch keeps a gone tracking entry for
  `origin/freebuff/apply-remaining-repository-security-settings`.
- Push path: this small main batch passed the full suite (3,404 tests, exit 0)
  and is pushed directly to `origin/main`. The pending branch follows the three
  port batches, each with its own review, fixes, regression tests, full suite
  pass, and then a normal commit and push. No open GitHub issues or pull
  requests were present at the time of this check.
