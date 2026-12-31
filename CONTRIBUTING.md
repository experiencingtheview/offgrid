# Contributing

OffGrid is deliberately small: Python 3.9+, the standard library only, and no
runtime dependencies. Please keep it that way unless there is a strong reason
and the change is discussed first.

## Set up

```console
git clone https://github.com/experiencingtheview/offgrid.git
cd offgrid
python3 -m unittest discover -s tests -t .
python3 scripts/run_tests_parallel.py --jobs 4
python3 scripts/demo.py
```

No model, server, account, or network is needed for the test suite or demo. The
tests use a scripted OpenAI-compatible server on localhost.

## What to check before opening a pull request

- `python3 -m unittest discover -s tests -t .` and
  `python3 scripts/run_tests_parallel.py --jobs 4` pass on Python 3.9, 3.10 and
  3.12 (CI covers all three).
- New behavior has a focused test. Security and permission changes need a test
  that would fail without the fix.
- Tree-digest changes pass `python3 -m unittest tests.test_tree_digest_launchers`
  on Linux and macOS. macOS CI runs the shared fixture against the BSD
  `stat`, `readlink`, and `shasum` tools. On Windows, run that test with
  `OFFGRID_TEST_POWERSHELL` set to the `powershell.exe` path that
  `launch\offgrid.bat` invokes; CI runs this under Windows PowerShell 5.1.
- No new runtime dependency, telemetry, hidden network call, or broad filesystem
  access.
- Every local HTTP server written in Python (app, scripts and tests) uses
  `OffGridHTTPServer` (`offgrid/http_servers.py`). Do not import or subclass
  the raw `http.server` server classes, `wsgiref.simple_server.WSGIServer`, or
  `wsgiref.simple_server.make_server`, and do not look them up with `getattr`:
  they call `socket.getfqdn` on bind and can stall on macOS 15+.
- User-facing changes update `README.md` and, when notable, `CHANGELOG.md`.
- Error messages say what failed and what to do next; do not silently skip a
  missing security check.

## Required checks

The default branch requires every job in `.github/workflows/tests.yml` through
a GitHub ruleset named `Tests`. GitHub Free does not offer rulesets for a
private repository, so this needs GitHub Pro (or a public repository). After the
plan supports it, a maintainer can apply the ruleset with:

```console
GITHUB_TOKEN=... python3 scripts/apply_tests_ruleset.py
```

The token needs permission to administer repository rulesets (fine-grained:
Administration read and write; classic: `repo`). The script is idempotent,
updates the existing `Tests` ruleset, and accepts `--dry-run` to print the API
body without calling GitHub. The badge job is excluded because it is skipped on
pull requests.

Check that GitHub actually enforces the list the workflow produces:

```console
GITHUB_TOKEN=... python3 scripts/check_tests_ruleset.py
```

It is read-only (Administration read is enough), compares the live ruleset with
`REQUIRED_CHECKS`, and exits non-zero when the live ruleset is missing,
inactive, not strict, targets another branch, or requires a different set of
checks. The offline test suite keeps `REQUIRED_CHECKS` aligned with the job
names in `.github/workflows/tests.yml`. Run it before tagging and after changing
either the workflow or the ruleset.

## Packaging changes

An installed wheel must still be useful. Check the data files and portable
bundle from a clean virtual environment:

```console
python3 -m build --outdir /tmp/offgrid-dist
python3 -m venv /tmp/offgrid-venv
/tmp/offgrid-venv/bin/pip install /tmp/offgrid-dist/offgrid-*.whl
/tmp/offgrid-venv/bin/offgrid --version
/tmp/offgrid-venv/bin/offgrid-launch --version
mkdir -p /tmp/offgrid-work
cd /tmp/offgrid-work
/tmp/offgrid-venv/bin/offgrid distribute --build /tmp/offgrid-portable.zip
```

The resulting zip must contain `OffGrid.sh`, `OffGrid.command`, `OffGrid.bat`,
`launch/`, `scripts/`, `README.md`, `LICENSE`, `pyproject.toml`, the package,
and `offgrid.pyz`. On Windows, use the venv's
`Scripts\` paths. Do not commit build output, virtual environments, or model
weights.

## Style

- Match the surrounding code and keep comments about *why*, not line-by-line
  narration.
- Prefer the standard library; avoid clever abstractions that hide a security
  check.
- Keep changes scoped. A bug fix should not also reorganise unrelated modules.
- Do not add AI attribution to commits unless the project explicitly asks for
  it.

## Security

Read [SECURITY.md](SECURITY.md) before changing path validation, command
execution, fleet transport, backup signing, download handling, or permissions.
Report vulnerabilities privately rather than in a public issue.
