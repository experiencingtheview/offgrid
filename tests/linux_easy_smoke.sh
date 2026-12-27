#!/bin/sh
# Linux first-run smoke test.
#
# Run the public OffGrid.sh with no Python on PATH. The launcher must bootstrap
# its private runtime, start the browser setup page, and stop at the
# "needs model" state. Nothing clicks the install button, so the starter model
# weights are never downloaded.

set -eu

MAIN_PID=$$
HERE=$(cd "$(dirname "$0")" && pwd)
# No argument runs against this checkout. The portable-release CI passes the
# extracted offgrid-* folder instead.
ROOT=$(cd "${1:-$HERE/..}" && pwd)
WORK="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/offgrid-linux-smoke"
BIN="$WORK/bin"
STDOUT="$WORK/stdout.log"
STDERR="$WORK/stderr.log"
PID=""
WATCHDOG_PID=""
STATUS=0

cleanup() {
    if [ -n "${PID:-}" ]; then
        if kill -0 "$PID" 2>/dev/null; then
            kill "$PID" 2>/dev/null || true
            tries=0
            while kill -0 "$PID" 2>/dev/null && [ "$tries" -lt 10 ]; do
                sleep 1
                tries=$((tries + 1))
            done
            kill -9 "$PID" 2>/dev/null || true
        fi
        wait "$PID" 2>/dev/null || true
    fi
    if [ -n "${WATCHDOG_PID:-}" ]; then
        kill "$WATCHDOG_PID" 2>/dev/null || true
        wait "$WATCHDOG_PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM

fail() {
    echo "Linux one-click setup smoke test failed: $*" >&2
    if [ -f "$STDOUT" ]; then
        echo "--- stdout ---" >&2
        tail -n 120 "$STDOUT" >&2 || true
    fi
    if [ -f "$STDERR" ]; then
        echo "--- stderr ---" >&2
        tail -n 120 "$STDERR" >&2 || true
    fi
    exit 1
}

/bin/rm -rf "$WORK"
/bin/mkdir -p "$BIN"

# Keep only the tools the launcher, bootstrap and this test need.  In
# particular, do not put /usr/bin or /bin on PATH: both contain the runner's
# Python (and /bin is often a symlink to /usr/bin on Linux).  The private
# runtime is the only Python the test should find.
TOOLS="curl tar gzip uname dirname grep tail sed true mkdir rm mv sleep df sha256sum kill mktemp sort stat readlink wc tr date"
missing=""
for tool in $TOOLS; do
    found=""
    for dir in /usr/bin /bin; do
        if [ -x "$dir/$tool" ]; then
            found="$dir/$tool"
            break
        fi
    done
    if [ -z "$found" ]; then
        missing="$missing $tool"
    else
        /bin/ln -sf "$found" "$BIN/$tool"
    fi
done
if [ -n "$missing" ]; then
    echo "Linux one-click setup smoke test cannot find required tools:$missing" >&2
    exit 1
fi
if [ ! -x /bin/sh ]; then
    echo "Linux one-click setup smoke test cannot find /bin/sh" >&2
    exit 1
fi
/bin/ln -sf /bin/sh "$BIN/sh"

PATH="$BIN"
export PATH

# Keep the browser helper from opening a GUI during the test.
BROWSER="$BIN/true"
export BROWSER

unset PYTHONHOME PYTHONPATH PYTHONSTARTUP VIRTUAL_ENV
export OFFGRID_ENDPOINT="http://127.0.0.1:1/v1"
export OFFGRID_NO_SERVER="1"

for name in python python3 py; do
    if command -v "$name" >/dev/null 2>&1; then
        fail "$name is still on PATH: $(command -v "$name")"
    fi
done

if [ -e "$ROOT/runtime/python/bin/python3" ]; then
    fail "a private Python runtime already exists; run from a clean checkout"
fi
for model in "$ROOT"/models/*.gguf; do
    if [ -e "$model" ]; then
        fail "a model already exists at $model; run from a clean checkout"
    fi
done
if [ ! -x "$ROOT/OffGrid.sh" ]; then
    fail "OffGrid.sh is missing or not executable at $ROOT/OffGrid.sh"
fi

# Bound the whole smoke test below the CI job timeout. A stuck command must
# fail with logs instead of cancelling the job with no output.
SETUP_TIMEOUT=300
HARD_TIMEOUT=$((SETUP_TIMEOUT + 300))

echo "Python is hidden from PATH; launching OffGrid.sh."
# exec replaces the background subshell, so PID is the setup server itself and
# cleanup stops it instead of leaving an orphaned python process behind.
(
    cd "$ROOT"
    exec ./OffGrid.sh
) >"$STDOUT" 2>"$STDERR" &
PID=$!

# The watchdog prints the logs and stops the script if a command hangs. It
# sends TERM first so the cleanup trap can run, then KILL if that stalls.
# The trap also stops its current sleep child so no orphan is left behind.
(
    SLEEP_PID=""
    trap 'if [ -n "${SLEEP_PID:-}" ]; then kill "$SLEEP_PID" 2>/dev/null || true; fi; exit 0' HUP INT TERM
    sleep "$HARD_TIMEOUT" </dev/null >/dev/null 2>&1 &
    SLEEP_PID=$!
    wait "$SLEEP_PID" || exit 0
    echo "Linux one-click setup smoke test failed: still running after $HARD_TIMEOUT seconds." >&2
    if [ -f "$STDOUT" ]; then
        echo "--- stdout ---" >&2
        tail -n 120 "$STDOUT" >&2 || true
    fi
    if [ -f "$STDERR" ]; then
        echo "--- stderr ---" >&2
        tail -n 120 "$STDERR" >&2 || true
    fi
    kill -TERM "$MAIN_PID" 2>/dev/null || true
    # The main cleanup may wait up to 10 seconds for the setup server. Give it
    # a safe margin above that before the forced kill.
    sleep 15 </dev/null >/dev/null 2>&1 &
    SLEEP_PID=$!
    wait "$SLEEP_PID" || true
    kill -KILL "$MAIN_PID" 2>/dev/null || true
) &
WATCHDOG_PID=$!

# The setup URL is printed after the private runtime is ready. Read it from
# stdout rather than assuming the friendly port was free.
SETUP_URL=""
START_TIME=$(date +%s)
attempt=0
next_notice=30
while :; do
    now=$(date +%s)
    attempt=$((now - START_TIME))
    if [ "$attempt" -ge "$SETUP_TIMEOUT" ]; then
        break
    fi
    if ! kill -0 "$PID" 2>/dev/null; then
        wait "$PID" 2>/dev/null || STATUS=$?
        fail "OffGrid.sh exited before the setup page opened (status $STATUS)"
    fi
    if [ -s "$STDOUT" ]; then
        SETUP_URL=$(sed -n 's/.*If it did not open: \(http:\/\/127\.0\.0\.1:[0-9][0-9]*\/\).*/\1/p' "$STDOUT" | tail -n 1)
    fi
    if [ -n "$SETUP_URL" ] && curl -fsS --max-time 3 "$SETUP_URL" 2>/dev/null | grep -q "OffGrid setup"; then
        break
    fi
    now=$(date +%s)
    attempt=$((now - START_TIME))
    if [ "$attempt" -ge "$next_notice" ]; then
        next_notice=$((attempt + 30))
        stage=""
        if [ -s "$STDOUT" ]; then
            stage=$(grep -E 'OffGrid|Python is ready' "$STDOUT" 2>/dev/null | tail -n 1 | sed 's/^[[:space:]]*//')
        fi
        if [ -n "$stage" ]; then
            echo "Still waiting for the setup page (${attempt}s elapsed): $stage"
        else
            echo "Still waiting for the setup page (${attempt}s elapsed)..."
        fi
    fi
    sleep 1
done
if [ -z "$SETUP_URL" ]; then
    fail "the setup page did not open within $SETUP_TIMEOUT seconds"
fi

BASE="${SETUP_URL%/}"
curl -fsS --max-time 5 "$BASE/setup.js" >/dev/null \
    || fail "the setup page script did not load"

STATUS_JSON=$(curl -fsS --max-time 5 "$BASE/api/status") \
    || fail "the setup status endpoint did not answer"
printf '%s' "$STATUS_JSON" | grep -q '"stage": *"needs-model"' \
    || fail "the setup page did not stop at needs-model: $STATUS_JSON"
printf '%s' "$STATUS_JSON" | grep -q '"error": *""' \
    || fail "the setup page reported an error: $STATUS_JSON"

if [ ! -x "$ROOT/runtime/python/bin/python3" ]; then
    fail "the private Python runtime was not created"
fi
for name in python python3 py; do
    if command -v "$name" >/dev/null 2>&1; then
        fail "$name became reachable on PATH: $(command -v "$name")"
    fi
done
for model in "$ROOT"/models/*.gguf; do
    if [ -e "$model" ]; then
        fail "the smoke test downloaded model weights: $model"
    fi
done

echo ""
echo "Linux one-click setup smoke test passed."
echo "  setup page: $SETUP_URL"
echo "  setup state: needs-model"
echo "  private runtime: $ROOT/runtime/python/bin/python3"
