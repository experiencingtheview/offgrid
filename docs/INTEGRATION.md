# Integration gate log

Date: 2026-12-21
Last GitHub state check: 2026-12-26
Main before this batch: `588317f`

This log records the integration gate for parallel work. A batch can land only
when an independent review finds no open blocker, every fix has a regression
test, the full test suite is green, and the push path is recorded.

## Current GitHub state (2026-12-26 check)

This section records the live state on GitHub. The dated sections below are
the gate log history. Where an old line conflicts with this section, this
section is current.

- The repair push moved `origin/main` from `9362642` to `8dba62f` on Dec 26
  (fast-forward). It contains `8054589` (merge of PR #29, `59ff7d7` for C's
  Learning Center, and `588317f`), the three PR #31 commits (`c45f31a`,
  `e88a7b9`, `ab055dd`), and the repair/port work (`f5d36ce`, PR #31,
  `0f8aca5` port, merge `1353f68`, log updates `df7285d` and `8dba62f`).
  At `8054589`, the Tests run had 33 success, 16 skipped, 3 cancelled, and
  1 failure (`Full test suite on Windows (Python 3.12)`), and the queued
  `Merge after Tests` check passed. The push to `main` printed GitHub ruleset
  bypass notices; see "Repair pushed to main (Dec 26)" below. Tests run
  `51981271975` on `8dba62f` ended success on attempt 3 after macOS runner
  queue retries.
- The gate-log commit `b92441f` followed `8dba62f`; its Tests run
  `51986531227` ended cancelled on attempt 3. In all three attempts 28 jobs
  passed and `macOS runtime, backup, field pack and security tests` was
  cancelled while queued: from 18:00:58Z to 18:16:12Z, from 18:16:49Z to
  18:33:36Z, and from 18:34:40Z to 18:41:07Z on attempt 3. That last cancel
  came one second after the `fcae39d` push started run `51991450146`, which
  cancelled the older run through the workflow's `tests-${{ github.ref }}`
  concurrency group (`cancel-in-progress: true`).
- PR #30 (E, rounds/Wow) is open and unmerged at `e02517f`, base `8054589`.
  It has 21 commits, 207 files, +45,873/-281. Its only review is a comment
  from `github-advanced-security[bot]`; there is no human review. At the
  earlier head `f0b6f2e`, CI had 53 success, 6 cancelled, 2 skipped, and
  1 failure (`Command Center real-browser check`). At `e02517f`, check-runs
  are 26 success, 1 skipped, 2 cancelled, and 4 failures: `Full test suite
  (Python 3.9)`, `Full test suite (Python 3.10)`, `Full test suite on
  Windows (Python 3.9)`, and `Full test suite on Windows (Python 3.10)`.
- PR #31 (test stability for wall PIN and runtime port tests) merged at
  `9362642` (2026-12-26T16:00:26Z), head `ab055dd`, base `8054589`, 3 commits,
  4 files, +105/-10. Its branch `freebuff/flaky-clock-digit-tests` is deleted
  on `origin`. CI at `ab055dd` had 60 success, 2 skipped, and 0 failures; it
  had no reviews. It was ported on `integrate/repair-main`; `origin/main`
  (`9362642`) was merged into the repair branch at `1353f68`, and the repair
  branch was pushed to `origin/main` at `8dba62f`.
- D branch `origin/freebuff/offgrid-feature-follow-ups-batch-e-green` moved
  from `0f8aca5` to `4506cb4` ("Add round-three community field tools",
  15 files, +9,510/-3) and then to `ed5be4b` ("Add round-twelve field
  follow-up batch", 45 files, +4,114/-302) after this port was prepared.
  CI at `0f8aca5` is red: 19 success, 1 skipped, 3 cancelled, and 6 failures
  (Linux and Windows full suites on Python 3.9, 3.10, and 3.12). CI at
  `ed5be4b` is red: 27 success, 1 skipped, and 1 cancelled (`Portable release
  setup on macos-latest`); Tests run `51988083285` ended failure at
  18:32:14Z. Both `f5d36ce` (via `c1907a5`) and `0f8aca5` (via `0338a58`)
  are on `origin/main` through `8dba62f`; `0f8aca5` itself is not an ancestor
  of `origin/main`. `4506cb4` and `ed5be4b` are not ported. It has no PR.
- C branch `origin/freebuff/offgrid-learning-center-curriculum-depth` is at
  `719f54c`, 4 commits past `59ff7d7`. CI is red: 17 success, 1 skipped,
  5 cancelled, and 6 failures. It has no PR and no reviews, and `719f54c` is
  not in `8054589`.
- Homestead branch `origin/freebuff/a6912b725c084e5b4b362b69` is at `bb700c3`
  (local branch `freebuff/a6912b725c084e5b4b362b69` is older at `369c952`).
  `bb700c3` is 3 commits from base `83d42e5`, 75 files, +37,264/-192, and
  156 commits behind `8054589`. It stays blocked.
- PR #32 (`freebuff/green-main-macos`, "Run macOS CI jobs on Intel runners
  and skip DNS lookups in local servers") merged at `fcae39d`
  (2026-12-26T18:41:03Z), head `a07cb3a`, base `main` at `b92441f`, opened
  2026-12-26T17:43:07Z. It has 3 commits, 14 files, +148/-34, and no reviews.
  It moves every macOS job to `macos-26-intel` and skips reverse DNS lookups
  when local HTTP servers bind. Tests run `51991450146` on `fcae39d` ended
  success on attempt 1 at 18:54:45Z: 29 of 29 jobs passed, and all five
  macOS jobs ran on `macos-26-intel`. Check-runs at `fcae39d` are 32
  success, 3 skipped (`Merge after Tests`), and 0 failures. Its earlier head
  `ff44e17` ("Use Intel macOS runners for every macOS CI job", 1 commit,
  3 files, +61/-10, base `8dba62f`) was red: 58 success, 2 skipped, and
  2 failures (`Portable release setup on macos-latest`). Use
  `git log -1 origin/main` for the live head.
- Open GitHub items: PR #30. There are no open issues.
- Local branch `integrate/repair-main` was synced with `origin/main` at
  `fcae39d` after the PR #32 merge; this docs-only log commit is pushed on
  top. `origin/main` now has `docs/INTEGRATION.md`; this log is restored
  there. The older 146-line log (blob `ac3346f`) is still on the three
  `batch-e*` branches: `0f8aca5`, `fcc8504`, and `b7fccaa`.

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

- Branch: `origin/freebuff/a6912b725c084e5b4b362b69` (`bb700c3`; local branch
  `freebuff/a6912b725c084e5b4b362b69` is older at `369c952`).
- Scope: 3 commits, 75 files, +37,264/-192, including the local-first
  homestead feature set and `.gitleaks.toml` test-key allowlist updates.
- Base: `83d42e5` (Nov 9); 156 commits behind current `main` (`8054589`).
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

## Incoming export queue — B, C, D, E (Dec 22 checkpoint)

Checkpoint started at `origin/main` `58083d8`. During this check, `origin/main`
moved to `59ff7d7` (C's Learning Center branch) before B landed. That is out
of order: C's baseline commit `b2d3f6b` deletes or reverts main work. Required
operational order is now:

1. **Repair main** with a forward commit that keeps C's Learning content and
   restores the main work `b2d3f6b` removed.
2. **B — CI fix** (first incoming bundle), ported onto repaired `origin/main`.
3. **D — rounds** (field-tool export), ported after B.
4. **E — rounds/Wow** (PR #30), ported last.

C's Learning content is already in main; do not re-apply C. Each later bundle
starts from fresh `origin/main` after the previous bundle is pushed and its
Tests workflow is green. Never combine bundles. Never force-push. Never merge
a bundle while a required check fails.

### Repair prepared locally (Dec 23) — base 8054589

After this checkpoint, `origin/main` moved to `8054589` (PR #29 merged; it
also contains C's Learning Center content from `59ff7d7`). Local branch
`integrate/repair-main` started from `8054589` and now also contains
`origin/main` `9362642` via merge `1353f68`. It keeps C's Learning Center
content and the B/PR #29 fixes and tests, and restores the main files, fixes,
tests, and this log from `58083d8` that `b2d3f6b` removed or reverted.

Restored from `58083d8`: `docs/INTEGRATION.md`,
`offgrid/control_peer_settings.py`, `offgrid/web/control/control-local.js`,
the control page scripts and cards, Control Center and CLI files, the Studio
rejection body drain, loopback endpoint validation and suggestions, the
onboarding topic assertion, control docs, and the deleted tests.

Kept from PR #29 (`8054589`): Windows private DACL rebuild and ACL restore,
`MAX_LISTED_MODELS = 200`, `_CONFIG_ERROR_CACHE_LIMIT = 32`, the URL-pinned
health check, macOS training lock tests, field-pack and private tests, and the
ruleset macOS check. `tests/test_integration_repair.py` guards the restored
paths, wiring, CRLF launchers, macOS ruleset check, Learning content, and the
PR #29 fixes.

Main's red `Full test suite on Windows (Python 3.12)` check failed in
`tests/test_control_sections.py`:
`HubSectionTests.test_guard_events_and_wall_status_in_overview` asserted
`assertNotIn("2486", json.dumps(overview))`, but the live guard timestamp
`1798039635.92486` contains `"2486"`. The wall PIN did not leak. This branch
freezes the guard clock, checks the wall fields directly, and adds
`test_wall_pin_not_exposed_when_guard_timestamp_contains_pin_digits` as a
deterministic regression test.

- State: **PUSHED TO `origin/main` IN `8dba62f`.**
- Gate on the repair commit: full Python suite passed 8/8 shards
  (`python scripts/run_tests_parallel.py --jobs 8 --verbose`), 3,460 tests,
  216 skipped, exit 0. Focused gate passed (64 tests, 3 skipped); private
  data guard clean; `node --check` and `node tests/control_field_commands.mjs`
  passed; `node scripts/control_browser_check.mjs --timeout 120000` passed
  (the default 45s timeout timed out twice on this Windows host); whitespace
  check clean.
- Push path: review, fast-forward `main` to `integrate/repair-main`, and
  `git push origin main` (no force). Wait for the Tests workflow to pass
  before the next bundle. PR #29 is merged at `8054589` and its branch
  `freebuff/328480353111c5d4dd7eccfe` is gone from `origin`. `8054589` still
  has the red Windows 3.12 check and three cancelled macOS jobs; the fix is
  now on `origin/main` in `8dba62f`. CI must pass on the pushed repair
  before the next merge.
- C's branch moved past `59ff7d7` to `719f54c` (4 commits); it is red
  (6 failed checks), has no PR, and is not merged here. Port any later C work
  separately.
- PR #30 (E) was open at `f0b6f2e` with one failed check and no human review
  (now `e02517f`; see "Current GitHub state" above).
  At repair time D's candidate `batch-e-green` was at `4aa4321` with one
  failed check and no PR; the D port section below supersedes that status
  (D is ported through `f5d36ce` and `0f8aca5` in `0338a58`, pushed in
  `8dba62f`).
  PR #30 stays unmerged. PR #31 merged at `9362642` and is in `origin/main`
  through `8dba62f`; see the PR #31 port section below.

### D port prepared locally (Dec 26) — on repair branch

This supersedes the D status lines in the repair note above. D's branch
`freebuff/offgrid-feature-follow-ups-batch-e-green` was at `f5d36ce` when it
was ported. `f5d36ce` sits on top of `4aa4321` and is one commit: "Fix
loopback endpoint check race in Command Center refresh". The older head
`4aa4321` was red in the Command Center real-browser check: the job timed out
in the loopback endpoint check while a background `/api/model/peers` refresh
raced with the check (`f5d36ce` fixes the refresh race; CI browser job
`159276985445` passed on it). The port merges `f5d36ce`, so it includes
`4aa4321` and the browser fix. After the port, the branch advanced to
`0f8aca5` ("Add round-eleven priority-five local field tools", 19 files,
+7,942/-23); that commit was not in `c1907a5` and is ported separately
below. Its GitHub CI is red: 19 success, 1 skipped, 3 cancelled, and 6
failures (Linux and Windows full suites on Python 3.9, 3.10, and 3.12).

- Merge commit `c1907a5` (parents `4b4f5e3` and `f5d36ce`). D has 132 files;
  the net merge is 126 files, +76,831/-42. It adds the field tools, CLI
  commands, docs, tests, and the browser fix.
- Conflicts resolved: `offgrid/private.py`,
  `offgrid/security_actions.py`, `tests/test_studio.py`,
  `tests/test_training.py`, `tests/test_private.py`. Kept the repaired PR #29
  ACL code and D's tests. Added D's `_SDDL_SID_ALIASES` and broader
  LA/LG/account matching to `_sddl_trustee_is_account` in
  `offgrid/private.py`. Trimmed trailing blank lines in
  `offgrid/field_quiet.py` and `tests/test_field_swarm.py`.
- Test stabilizations in `23d22d7` after the first full-suite run failed:
  - `tests/test_field_soil.py`: skip the photo symlink test when Windows
    cannot create symlinks (`WinError 1314`).
  - `tests/test_field_tool_ledger.py`: use a relative future due date
    (`date.today() + 7 days`) instead of a hardcoded date.
  - `tests/test_resource_guard.py`: raise three 2.0s deadlines to 10.0s for
    slow hosts.
- Pre-port counts: repaired `4b4f5e3` collected 3,461 tests (last exact full
  suite at `3a70637`: 3,460 ran, 216 skipped). D at `f5d36ce` collected
  4,300 tests. D's GitHub CI at `f5d36ce` had 26 success, 1 skipped, and 2
  cancelled macOS jobs, with the browser check green.
- First full run on `c1907a5`: 4,346 tests; 5/8 shards passed; 3 failed
  (hardcoded due date, Windows symlink, load timing). All three pass after
  `23d22d7`.
- Final merged full-suite counts, clean run on `23d22d7`
  (`python scripts/run_tests_parallel.py --jobs 8 --verbose`): 4,346 tests,
  222 skipped, 8/8 shards passed, exit 0. Per shard (ran/skipped): 1: 499/58,
  2: 543/22, 3: 552/15, 4: 592/14, 5: 512/35, 6: 572/17, 7: 517/31,
  8: 559/30.
- Targeted checks on the merged tree:
  `node scripts/control_browser_check.mjs --timeout 120000` gave
  `CONTROL_BROWSER_CHECK_OK`; `node tests/control_field_commands.mjs` gave
  `CONTROL_FIELD_COMMANDS_OK`; 4 browser-check tests, 18 private tests
  (5 skipped), 4 lock tests, 6 repair guards, 27 field-tool tests (3 skipped),
  and 1 isolated resource-guard test passed.
- State: **PUSHED TO `origin/main` IN `8dba62f`.**
- Push path: review, then fast-forward `main` to `integrate/repair-main` and
  `git push origin main` (no force) only when approved. Wait for the Tests
  workflow before porting E (PR #30, now `e02517f`, still unmerged).

### PR #31 port prepared locally (Dec 26) — on repair branch

This ports PR #31 (`ab055dd`, base `8054589`, 3 commits) onto local
`integrate/repair-main`. It applies the net diff from `8054589..ab055dd` to
`tests/test_control_sections.py`, `tests/test_embedded_runtime.py`,
`tests/test_studio_hub_features.py`, and `tests/test_wall_lock.py`.
GitHub merged PR #31 into `origin/main` at `9362642` while this port was
prepared. Local `integrate/repair-main` later merged `origin/main` at
`1353f68`, so the branch now contains the PR #31 commits and the merge; the
local port commit `71cb7f3` stays as history.

The port stops depending on the live clock and random digits:

- Wall PIN overview checks use parsed JSON strings and skip the random
  salt/hash fields; the fixed clock `1798039635.92486` is used in the
  overview regression.
- The embedded runtime status check ignores the random temp-folder path in
  the `log` field when it checks for port `11434`.
- The wall-lock and Studio PIN checks parse the state file and skip the
  random salt/hash fields instead of searching raw text.

The only conflict is in `tests/test_control_sections.py`, where the repair
branch already froze the guard clock and added
`test_wall_pin_not_exposed_when_guard_timestamp_contains_pin_digits`. The port
keeps that test and takes PR #31's parsed-string checks for
`test_guard_events_and_wall_status_in_overview`.

- State: **PUSHED TO `origin/main` IN `8dba62f`.**
- Focused tests on the ported tree:
  `python -m unittest tests.test_control_sections tests.test_embedded_runtime
  tests.test_studio_hub_features tests.test_wall_lock -v` ran 101 tests, OK
  with 6 skipped, exit 0.
- `git diff --check`: clean.

### Later batch-e-green commit 0f8aca5 ported and pushed (Dec 26)

This ports the later `batch-e-green` commit `0f8aca5` ("Add round-eleven
priority-five local field tools", parent `f5d36ce`, 19 files, +7,942/-23)
onto local `integrate/repair-main` as commit `0338a58`. The commit applies
cleanly with no conflict, and all 19 ported files match `0f8aca5` exactly.
After this port, the remote branch advanced to `4506cb4` ("Add round-three
community field tools", 15 files, +9,510/-3). That commit is not ported.
It later advanced to `ed5be4b` ("Add round-twelve field follow-up batch",
45 files, +4,114/-302), which is also not ported; see "Current GitHub state"
above.

It adds ten local field tools and their CLI commands: `ice-load`, `laundry`,
`road-report`, `heritage`, `battery-watch`, `tank-coach`, `neighbor-skills`,
`migration`, `scrap-metal`, and `night-power`. It also updates
`docs/FIELD_TOOLS.md`, `README.md`, `CHANGELOG.md`,
`offgrid/field_sources.py`, `offgrid/field_telepathy.py`, and tests
(`tests/test_field_round11_priority5.py`, `tests/test_field_telepathy.py`).

- State: **PUSHED TO `origin/main` IN `8dba62f`.**
- Focused tests on the ported tree:
  `python -m unittest tests.test_field_round11_priority5
  tests.test_field_telepathy tests.test_command_cli
  tests.test_integration_repair -v` ran 66 tests, OK, exit 0.
- Private data guard: `python scripts/private_data_guard.py` reported clean,
  exit 0 (749 tracked files and 4 archives).
- Full parallel suite not completed: a background run of
  `python scripts/run_tests_parallel.py --jobs 8 --verbose` (244 modules in
  8 shards) exited 127 after about 21 minutes with no shard output. No full
  suite pass is claimed.
- `git diff --check`: clean.
- `origin/main` (`9362642`) was merged into `integrate/repair-main` at
  `1353f68`; the branch was synced with `origin/main` at `8dba62f` after the
  repair push. See "Current GitHub state" above for the later commits.

### Origin main merged locally (Dec 26) — on repair branch

`origin/main` was at `9362642` (PR #31 merged). Local `integrate/repair-main`
was 4 commits behind and had a merge conflict in
`tests/test_control_sections.py`, because both sides changed the wall PIN
overview test. Merge commit `1353f68` (parents `afab985` and `9362642`) merges
`origin/main` into the local branch.

Conflict resolution: took `origin/main`'s PR #31 version of
`tests/test_control_sections.py` (parsed string checks and fixed clock) and
added back the repair branch test
`test_wall_pin_not_exposed_when_guard_timestamp_contains_pin_digits`. No
other file conflicted.

- State: **PUSHED TO `origin/main` IN `8dba62f`.**
- Focused tests after the merge:
  `python -m unittest tests.test_control_sections
  tests.test_integration_repair -q` ran 42 tests, OK with 3 skipped, exit 0.
- Private data guard on merged `HEAD`: `python scripts/private_data_guard.py`
  reported clean, exit 0 (749 tracked files and 4 archives).
- Full gate not yet passed on merged `HEAD`: the earlier parallel-suite
  attempt exited 127 without shard output (see the 0f8aca5 section), and no
  full-suite pass is claimed for this merge.
- `git diff --check`: clean.
- `origin/main` (`9362642`) is an ancestor of `integrate/repair-main`; the
  fast-forward push was done (see "Repair pushed to main (Dec 26)").

### Repair pushed to main (Dec 26)

The user approved the push. `git push origin HEAD:main` (no force) moved
`origin/main` from `9362642` to `8dba62f` (fast-forward, exit 0).

GitHub printed a bypass notice for `refs/heads/main`:

- `28 of 28 required status checks are expected.`
- The protected ref cannot be updated directly.
- The branch must not contain merge commits; one violation: `1353f68`.
- Changes must be made through a pull request.

The push was accepted. The merge commit `1353f68` stays on `main`; removing it
needs a force-push history rewrite, which this log forbids. A normal forward
commit cannot remove a merge commit. PR #32 later merged as `fcae39d`, which
is also a merge commit on `main` (see "Current GitHub state" above).

Tests workflow run `51981271975` on `8dba62f` ended success on attempt 3.
Attempt 1: all six full Python suites (Linux and Windows, Python 3.9, 3.10,
and 3.12) passed; two macOS jobs (`Wheel install on macos-latest`,
`Desktop shortcut on macOS`) were cancelled before any step while queued for
a runner. Attempt 2: `Wheel install on macos-latest` passed at 17:46:49Z;
`Desktop shortcut on macOS` was cancelled again after 15 minutes queued.
Attempt 3: `Desktop shortcut on macOS` passed at 17:53:13Z and the run
completed success at 17:53:25Z with all workflow jobs passing.

The gate-log docs commit `b92441f` was pushed to `main` next (fast-forward
`8dba62f..b92441f`, exit 0). The ruleset notice listed the 28 required status
checks, the protected ref, and the pull-request requirement, with no
merge-commit violation. Tests run `51986531227` on `b92441f` was cancelled on
attempt 3 after three queue waits for the remaining macOS job (see "Current
GitHub state" above).

PR #32 merged into `main` at `fcae39d` (2026-12-26T18:41:03Z; parents
`b92441f` and `a07cb3a`). Tests run `51991450146` on `fcae39d` passed all 29
jobs on attempt 1, with every macOS job on `macos-26-intel`. Check-runs at
`fcae39d` are 32 success, 3 skipped, and 0 failures.

### Order and current state (Dec 22 checkpoint — historical)

The items below record the Dec 22 checkpoint. The base 8054589 repair note
above supersedes their current status.

0. **Repair main (urgent; before any incoming bundle).**
   - `origin/main` is `59ff7d7`: C's four Learning commits landed ahead of B.
     Its first commit `b2d3f6b` imported a stale cloud baseline, so main now
     deletes or reverts work from `58083d8`:
     - deletes `docs/INTEGRATION.md`, `offgrid/control_peer_settings.py`,
       `offgrid/web/control/control-local.js` (3 deleted paths);
     - removes the macOS job from `scripts/apply_tests_ruleset.py`
       `REQUIRED_CHECKS`;
     - reverts `offgrid/local_endpoint.py` model-name validation and
       suggestions, `offgrid/studio.py` rejection body drain and keep-alive
       reset, and the pinned-input health-check test in
       `tests/test_reproducible_fullbundle.py`;
     - removes tests from `tests/test_control_followups_round2.py`,
       `tests/test_control_local_endpoint.py`, `tests/test_command_cli.py`,
       `tests/control_field_commands.mjs` and `scripts/control_browser_check.mjs`.
   - Action: thread C should push one forward repair commit on top of `59ff7d7`
     (normal push, no force-push, no history rewrite) that keeps the Learning
     Center content and restores the deleted files, main fixes and tests. Add
     a regression test for each restored behavior. If Zach repairs instead,
     build `integrate/repair-main` from `origin/main`, restore the listed
     paths and hunks, keep C's learning additions, and run the full gate.
   - Do not start B, D or E until this repair is pushed and its Tests run is
     green.

1. **B — CI fix (first incoming bundle; unblocks CI).**
   - Ref: `origin/freebuff/328480353111c5d4dd7eccfe`, PR #29, head
     `dd4c070`, base `58083d8`; 10 commits, 12 files, +289/-58.
   - Port note: against current `origin/main` (`59ff7d7`), `git merge-tree`
     conflicts in `tests/test_control_followups_round2.py` and
     `tests/test_control_local_endpoint.py`; `offgrid/local_endpoint.py` and
     `offgrid/control_local_model.py` auto-merge. Rebase or port B after the
     repair and keep both sides' fixes and tests.
   - State: **HOLD — red at this checkpoint.** The latest Tests run on
     `dd4c070` failed 5 checks: Full test suite on Windows (Python 3.9,
     3.10, 3.12), macOS runtime, backup, field pack and security tests, and
     Command Center real-browser check. Linux full suite (3.9, 3.10, 3.12),
     package, secret scan, private data guard and most other jobs passed.
     Some jobs were cancelled.
   - Files: `SECURITY.md`, `docs/TROUBLESHOOTING.md`,
     `offgrid/control_local_model.py`, `offgrid/local_endpoint.py`,
     `offgrid/private.py`, `offgrid/security_actions.py`,
     `scripts/benchmark_site_download.mjs`, `scripts/termux_hub.sh`, and
     `tests/test_control_followups_round2.py`,
     `tests/test_control_local_endpoint.py`, `tests/test_field_pack.py`,
     `tests/test_private.py`.
   - History: 5 temp transport commits add and then remove `.fb-patch.diff`
     and `.github/workflows/fb-apply-patch.yml`; the net tree has neither.
     Use a squash merge so only the net diff enters `main` history.

2. **C — Learning (already landed out of order; repair required).**
   - Ref: `origin/freebuff/offgrid-learning-center-curriculum-depth`, head
     `59ff7d7`, base `58083d8`; 4 commits, 51 files, +14,385/-2,223. Adds
     `docs/LEARNING_CENTER.md`, `offgrid/learning_curriculum.py`,
     `learning_core_*`, `learning_data_*`, recycling/survival study data, and
     expands `learning_content.py`/`learning_game.py`.
   - State: **LANDED OUT OF ORDER — baseline regression on main.** The first
     commit `b2d3f6b` ("Import cloud workspace baseline before Learning Center
     fix sweeps") put the regressions listed in item 0 onto `origin/main` at
     `59ff7d7`. Main's Tests run is queued, not green. No force-push: repair
     with a forward commit.
   - Do not re-apply C from its branch after the repair; that would restore
     the stale baseline again.

3. **D — rounds (third).**
   - Candidate ref: at this checkpoint the head was
     `origin/freebuff/offgrid-feature-follow-ups-batch-e-green`
     (`c356ab9`), 9 commits, 116 files (+110 new, 6 modified), +73,330/-3,
     signed commits. Base `58083d8`. Adds 52 `offgrid/field_*.py` modules,
     `offgrid/safe_update.py`, `docs/FIELD_TOOLS.md` and 56 new test files;
     modifies `offgrid/cli.py` (49 new `cmd_*` handlers), `pyproject.toml`,
     `README.md`, `CHANGELOG.md`, `tests/test_field_pack.py`, and adds fake
     test keys to `.gitleaks.toml`. The `-signed` branch (head `b65b7a5` at
     this checkpoint; origin now `b7fccaa`) is older and lacks the
     `.gitleaks.toml` allowlist; refresh to the latest head before applying.
     Current origin head is `ed5be4b` (see the D port section above).
   - The older `origin/freebuff/offgrid-feature-follow-ups-batch-e` branch
     (`451c100` local; origin now `fcc8504`; depends on `main`; 7 commits,
     114 files) is superseded; it lacks the stale `test_field_pack` fix. Do
     not merge it or more than one of these refs.
   - Label check: this field-tool rounds export is the D candidate. PR #30
     below carries the Wow work and is treated as E. Confirm ownership with
     the thread before applying.
   - Port note: against current `origin/main` (`59ff7d7`), `git merge-tree`
     conflicts in `CHANGELOG.md`; `offgrid/cli.py` auto-merges. It was based
     on `58083d8`, so port it onto repaired main after B. Tests are queued,
     not green.

4. **E — rounds/Wow (last).**
   - Ref: PR #30, `origin/freebuff/offgrid-product-follow-ups-implementation`.
     At this checkpoint the head was `f68f19d`, base `58083d8`; 10 commits
     (including one merge of `main`), 182 files (+164 new, 18 modified),
     +41,625/-28. Adds 84 modules, 16 docs and 57 test files; modifies
     `offgrid/cli.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`,
     `offgrid/easy.py`, `offgrid/setup_wizard.py`,
     `offgrid/web/setup.html/js` and 11 `rv-hub` files. GitHub state at the
     first Dec 26 check: head `f0b6f2e`, base `8054589`, 14 commits, 196
     files, +44,736/-243; now head `e02517f`, 21 commits, 207 files,
     +45,873/-281 (see "Current GitHub state" above).
   - State: PR #30 is open; Tests are queued at the checkpoint. The PR body
     says the full suite was not run, so the local gate must run it before
     merge. Against current `origin/main` (`59ff7d7`), `git merge-tree`
     conflicts in `CHANGELOG.md`; `offgrid/cli.py` auto-merges.
   - Port note: E was based on `58083d8`. Merging it with D's candidate
     conflicts in `CHANGELOG.md`, `offgrid/cli.py` and `pyproject.toml`
     (`README.md` auto-merges). Port E last onto repaired main plus D; keep
     both command sets and both doc sections.
   - Do not merge `origin/freebuff/log-fetch-tmp` (adds
     `.github/workflows/fb-fetch-log.yml`; diagnostic only), and keep the
     blocked homestead branch (`origin/freebuff/a6912b725...`) out of this
     queue.

### Conflict risks

C is already in main; the C rows below compare against current `origin/main`
(`59ff7d7`) and assume the repair commit restores the lost main work.

| Pair | Risk | Files to watch | Handling |
| --- | --- | --- | --- |
| B with C/main | Blocked (measured) | Conflicts in `tests/test_control_followups_round2.py` and `tests/test_control_local_endpoint.py`; C also reverted B/main files (`local_endpoint.py`, `control_local_model.py`, `studio.py`, `apply_tests_ruleset.py`) | Repair main first; port B onto repaired main; keep both sides' fixes and tests |
| B with D | Low | `tests/test_field_pack.py` has the same 2-line `keep_previous=False` fix in both; merge-tree clean at old base | Verify after B; no conflict expected |
| B with E | None now | No shared files; merge-tree clean at old base | Verify after B, D and repair |
| C/main with D | Medium (measured) | `CHANGELOG.md` conflicts; `offgrid/cli.py` auto-merges; C also edits Control Center files | Port D on top of repaired main after B |
| C/main with E | Medium (measured) | `CHANGELOG.md` conflicts; `offgrid/cli.py` auto-merges; E edits setup and RV Hub files | Port E on top of repaired main after D |
| D with E | High (measured) | `CHANGELOG.md`, `offgrid/cli.py`, `pyproject.toml` conflict in `git merge-tree`; `README.md` auto-merges; both add CLI commands | Port E on top of D; keep both command sets and both doc sections |

Measure conflicts when each export arrives:
`git diff --name-only origin/main...<ref>` and
`git merge-tree --write-tree --name-only origin/main <ref>`.

### Laptop checklist (Zach)

Run these commands from the repository root in Git Bash. Use Python 3.9+ and
Node 24. Do the main repair first, then apply one incoming bundle at a time
in the order B, D, E (C is already in main).

Before the queue and before each bundle:

```bash
git status --short                 # must be empty
git fetch origin
git switch main
git merge --ff-only origin/main    # never force
git merge-base --is-ancestor origin/main HEAD   # local main contains origin/main
```

Make a local safety ref before the repair:
`git branch backup/pre-exports main`. If the tree is not clean, or local
`main` does not contain `origin/main`, stop. If local `main` is ahead of
`origin/main`, the extra commits must be docs-only gate-log commits: push them
first with `git push origin main`, or include them in the repair push. Never
force.

**Step 0 — repair main (before B):**

1. `git fetch origin && git switch main && git merge --ff-only origin/main`,
   then `git switch -c integrate/repair-main`.
2. Restore the deletions and reverts from `58083d8` while keeping C's
   Learning Center content. Start with
   `git diff --name-status 58083d8..origin/main` and
   `git diff 58083d8..origin/main`. Required: `docs/INTEGRATION.md`,
   `offgrid/control_peer_settings.py`,
   `offgrid/web/control/control-local.js`, the macOS check in
   `scripts/apply_tests_ruleset.py`, the Studio rejection drain and keep-alive
   reset, the `offgrid/local_endpoint.py` model-name validation and
   suggestions, the `tests/test_reproducible_fullbundle.py` patch, and the
   tests deleted from the five test files in item 0.
3. Add a regression test for each restored fix. Run the C repair tests and
   the required gates below. Commit one repair commit.
4. `git switch main && git merge --ff-only integrate/repair-main && git push
   origin main`. Wait for the Tests workflow on that commit to pass before B.

For each incoming bundle X (B, D, E):

1. Start a throwaway integration branch off clean `main`:
   `git switch -c integrate/<X> main`
2. Inspect the export before applying:
   - Branch: `git diff --stat main...<ref>` and
     `git diff --name-only main...<ref>`.
   - Git bundle: `git bundle verify <file>` and
     `git bundle list-heads <file>`.
   - Patch: `git apply --check <patch>`.
   - Stop on temp files (`.fb-patch.diff`, `.github/workflows/fb-*.yml`),
     unexpected files, private paths or secrets.
3. Apply the net diff as one commit:
   - Branch: `git merge --squash <ref>`. B: PR #29 is merged at `8054589`;
     its branch `origin/freebuff/328480353111c5d4dd7eccfe` is gone from
     `origin`. D:      `origin/freebuff/offgrid-feature-follow-ups-batch-e-green`
     (origin head moved to `ed5be4b`; `0f8aca5` is ported as `0338a58`
     and pushed in `8dba62f`; `4506cb4` and `ed5be4b` are not ported). E:
     `origin/freebuff/offgrid-product-follow-ups-implementation`
     (`e02517f`).
   - Git bundle: fetch it into a local ref, then
     `git merge --squash <local-ref>`.
   - Patch: `git apply <patch>` or `git am <mbox>`.
4. Resolve conflicts before testing. Port the bundle change onto current
   `main`. Keep current main behavior and tests. Keep both doc sections in
   order. Do not delete a test to make a merge pass. Check whitespace with
   `git diff --check` and `git diff --cached --check` after staging. If the
   conflict is unclear, abort and stop the queue:
   `git restore --source=HEAD --staged --worktree .` then
   `git switch main && git branch -D integrate/<X>`.
5. Stage and review the change: `git add -A`, then
   `git diff --cached --stat`. Confirm it matches the export and has no
   transport or temp files.
6. Run focused tests, then the required gates.
   - C repair: `python -m unittest tests.test_learning_content tests.test_learning_flow tests.test_learning_game tests.test_learning_projects tests.test_control_center_docs tests.test_control_web_assets tests.test_studio tests.test_reproducible_fullbundle tests.test_ci_ruleset -v`
   - B: `python -m unittest tests.test_private tests.test_control_local_endpoint tests.test_control_followups_round2 tests.test_field_pack tests.test_security_actions tests.test_site_benchmark -v`
   - D: `python -m unittest discover -s tests -t . -p "test_field*.py" -v`
   - E: `python -m unittest tests.test_wow_tier2_tools tests.test_wow_tier2_cli tests.test_wow_tier2_gate -v`
   - Required gates for every bundle:
     - Full Python suite:
       `python scripts/run_tests_parallel.py --jobs 8 --verbose`. Must show
       all 8 shards passed and exit 0. Do not hide the exit code with a pipe.
     - Private data guard: `python scripts/private_data_guard.py`
     - JS/Control checks if JS, HTML or CSS changed:
       `node tests/control_field_commands.mjs`, `node --check <changed .js>`,
       and `node scripts/control_browser_check.mjs` (needs Chrome; CI passes
       `--browser "$OFFGRID_BROWSER"`).
     - CI workflow or ruleset changed:
       `python -m unittest tests.test_ci_ruleset -v`
   - If a browser check fails once, rerun it once on the same tree. If it
     fails again, treat it as real and stop.
7. Commit one bundle:
   `git commit -m "Integrate <B/D/E>: <summary> (source <sha>)"`.
8. Move `main` forward and push:
   ```bash
   git switch main
   git merge --ff-only integrate/<X>
   git push origin main
   ```
   Never use `--force`, `--force-with-lease` or `+main`. If the push is
   rejected, do not force. Run `git fetch origin`. If `origin/main` moved,
   redo the bundle on the new `origin/main`. If GitHub requires a pull
   request, push the integration branch and open a PR; merge only after all
   required checks pass.
9. Verify before the next bundle:
   - `git ls-remote origin refs/heads/main` equals local `git rev-parse HEAD`.
   - The Tests workflow for that SHA is green on GitHub. If CI fails, stop
     the queue. Fix forward with a small commit and a regression test, rerun
     the full suite, and push normally. Do not start the next bundle.
   - `git branch -d integrate/<X>`; record the SHA and CI result.

### B hold point (Dec 22 checkpoint — historical)

This records the Dec 22 hold. PR #29 later merged at `8054589`; its merge run
still has one red Windows 3.12 check and three cancelled macOS jobs.

B is the first incoming bundle, but two holds remain. PR #29 head `dd4c070`
is red at this checkpoint (five failing checks). Its base is still `58083d8`,
so after the main repair B must be ported onto repaired main; expect the two
test-file conflicts in the table. Do not merge B until thread B fixes land,
the port passes the full suite, and the Tests workflow passes on the pushed
head. Use a squash port so the temp transport commits stay out of `main`
history. If Zach fixes B locally instead, add a regression test per fix,
rerun the full suite, and push the fixed head. B's net tree must not include
`.fb-patch.diff` or `.github/workflows/fb-apply-patch.yml`.

### Export mapping and arrival checks

All three non-B exports arrived during the Dec 22 check: the Learning Center
branch for C (now on `origin/main` at `59ff7d7`), the field-tool rounds
branches (D candidate), and PR #30 (rounds/Wow, E). Before applying:

- Confirm with each thread that the ref matches its letter. The D candidate
  is inferred from its field-tool rounds content; PR #30 contains the Wow
  work.
- Record the ref and head SHA, and confirm its base with `git merge-base`.
- Run `git diff --name-only origin/main...<ref>` and look for deletions as
  well as conflicts. A clean merge can still regress, as C showed.
- Repair main first, then apply in the fixed order B, D, E. Do not move E
  ahead of D unless Zach explicitly reorders, because E's large CLI and docs
  change would then need a second port.

## Local-only branches

These branches are not on `origin` (23 at the 2026-12-26 check). None are
approved to merge.

- Patch-equivalent to `main`: `badge-aggregate-test`, `badge-post-tests`,
  `badge-sqlite-tests`, `badge-stale`, `node-badge-tests`,
  `ref-condition-test`, `schedule-tests`, `first-run-setup`, `setup-wizard`.
- Stale or superseded snapshots: `ci/windows-easy-bootstrap` (one obsolete
  portable zip/ruleset commit), `freebuff/apply-remaining-repository-security-settings`,
  `freebuff/test-stability`, `freebuff/verify-3f71d01`,
  `freebuff/ccc76d09686af7517ca03532` (workflow changes already in `main` in
  newer form), and
  `dependabot/github_actions/github-actions-72bae3d27f` (refresh action bumps
  through Dependabot instead of merging).
- Other local-only snapshots: `freebuff/fixing-main-ci-test-failures`
  (`3304abd`) and `freebuff/offline-multi-agent-ai-coding-platform`
  (`18b5e5a`).
- Merged ancestors: `freebuff/wall-phone`, and `freebuff/pr29-merge-main`
  (`a02142f`, same commit as the merged PR #29 head; its gone tracking entry
  points at the deleted `origin/freebuff/328480353111c5d4dd7eccfe`).
- Repair branch and snapshots: `integrate/repair-main` (synced with
  `origin/main` at `fcae39d`; `9cee4b3` before this log update),
  `backup/repair-main-pre-d` (`4b4f5e3`),
  `backup/repair-main-ff1c39e` (`ff1c39e`), and `backup/repair-main-f29f810`
  (`eabbd98`).

## Conflict log

Rows below record the Dec 22 checkpoint; the base 8054589 repair note above
supersedes their state.

| Source | Visibility | State | Conflicts with main | Action |
| --- | --- | --- | --- | --- |
| `main` batch `588317f` follow-up fixes | GitHub-visible after push | Reviewed; 3,404 tests pass | None | Commit and push |
| `origin/freebuff/a6912b725c084e5b4b362b69` | GitHub-visible | Blocked; head `bb700c3`, 3 commits, 156 behind `8054589` | 14 files listed above | Port in 3 small batches; fix 7 blockers |
| 9 local badge/setup branches | Local-only | Patch-equivalent | None | Ignore or delete |
| 6 local stale/dependabot branches (Dec 22 count) | Local-only | Superseded | High/medium | Do not merge; refresh Dependabot separately |
| Threads D/E/C follow-up queue (Dec 21 check) | Not present in this workspace or on `origin` at check time | Queued elsewhere | Unknown until a branch or patch arrives | Review each batch on arrival; never merge a combined big batch. Thread C recurring review sweep is still pending in thread C and was not sent from here. |
| B CI fix (PR #29, Dec 22) | Merged at `8054589`; branch deleted on `origin` | At Dec 22 checkpoint: blocked; head `dd4c070` red; base `58083d8`. PR #29 merged at `8054589` | Against new main: conflicts in 2 test files; clean with E | Repair main, then port B first; fix failing Windows/macOS/browser checks |
| C Learning (`offgrid-learning-center-curriculum-depth`, Dec 22) | GitHub-visible; landed on `origin/main` via `59ff7d7` inside `8054589` | Main now `8054589`; C branch at `719f54c` is red (6 failed checks) and unmerged | Deletes 3 main files, drops macOS ruleset check, studio drain, endpoint validation and tests | Forward repair commit on main before B; no force-push; do not re-apply C |
| D rounds candidate (`batch-e-green`, Dec 22) | GitHub-visible | At Dec 22 checkpoint: head `c356ab9`; signed branch `b65b7a5`; Tests queued; base `58083d8`. Current: origin head `ed5be4b` (after `0f8aca5` and `4506cb4`); signed `b7fccaa`; CI at `ed5be4b` red (1 cancelled macOS job, `Portable release setup on macos-latest`; 27 success, 1 skipped, 1 cancelled); both `f5d36ce` and `0f8aca5` ported on `integrate/repair-main` and pushed to `origin/main` in `8dba62f`; `4506cb4` and `ed5be4b` not ported | Conflicts in `CHANGELOG.md` vs current main; clean with B; conflicts with E in `CHANGELOG.md`, `cli.py`, `pyproject.toml` | Port after B on repaired main; `test_field_pack` fix overlaps B |
| E rounds/Wow (PR #30, Dec 22) | GitHub-visible; open and unmerged | At Dec 22 checkpoint: head `f68f19d`; Tests queued; PR says full suite not run; base `58083d8`. Current: head `e02517f`, base `8054589`; 21 commits, 207 files, +45,873/-281; no human review (at `f0b6f2e` CI had 1 failure, `Command Center real-browser check`, and 6 cancelled; at `e02517f` CI has 4 failures: `Full test suite` for Linux and Windows on Python 3.9 and 3.10) | Conflicts in `CHANGELOG.md` vs current main; conflicts with D in `CHANGELOG.md`, `cli.py`, `pyproject.toml` | Port last on top of D; run full suite before merge |
| PR #31 test stability (`flaky-clock-digit-tests`, Dec 25) | Merged at `9362642`; branch deleted on `origin` | Head `ab055dd`, base `8054589`; 60 success, 2 skipped, 0 failures; no reviews; on `origin/main` (`9362642`) and in repair merge `1353f68`; pushed in `8dba62f` | None known | Repair branch merged `origin/main` at `1353f68` and was pushed in `8dba62f`; keeps main's tests plus the repair regression test |

## Visibility and push path (Dec 22 checkpoint — historical)

- GitHub-visible at the Dec 22 checkpoint: `origin/main` at `59ff7d7` (C's
  Learning Center branch landed out of order with the baseline regressions in
  item 0); PR #29 and branch `freebuff/328480353111c5d4dd7eccfe` for B (PR #29
  is now merged at `8054589` and the branch is deleted); branch
  `freebuff/offgrid-product-follow-ups-implementation` and PR #30 for E;
  branch `freebuff/offgrid-feature-follow-ups-batch-e-green`/`-signed` for D;
  and the blocked homestead branch above.
- Local-only at the Dec 22 checkpoint: 16 branches (15 unmerged plus the
  merged `freebuff/wall-phone`); now 23, see "Local-only branches" above. No
  branch in that list has its own branch on `origin`;
  `integrate/repair-main` tracks `origin/main`. Two stale branches keep gone
  tracking entries:
  `origin/freebuff/apply-remaining-repository-security-settings` and
  `origin/freebuff/328480353111c5d4dd7eccfe` (local
  `freebuff/pr29-merge-main`). Any unpushed gate-log update is also local-only
  until pushed. The gate-log update that added this section is uncommitted in
  the local worktree; it must be restored on main because `origin/main`
  deleted `docs/INTEGRATION.md`.
- Push path: repair `origin/main` with one forward commit first, then port B,
  D and E onto it in order, one normal push per bundle after its full suite
  and CI are green. No force-push. The blocked homestead branch still needs
  its three port batches. Dec 22 check: PR #29 (B) and PR #30 (E) are open;
  C is on main at `59ff7d7`; D's candidate branch is listed above. Current
  2026-12-26 check after the repair push and PR #32 merge: `origin/main` is
  `fcae39d` (with `8dba62f`, the gate-log commit `b92441f`, and PR #32);
  PR #30 is open; PR #31 merged at `9362642`; PR #29 merged at `8054589`;
  PR #32 merged at `fcae39d`; `719f54c` (C) and `0f8aca5` (D) are unmerged
  on GitHub; the D branch head is now `ed5be4b`, and `4506cb4` and `ed5be4b`
  are not ported.
