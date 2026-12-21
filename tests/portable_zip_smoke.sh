#!/bin/sh
# Portable release smoke test (macOS and Linux).
#
# Take the actual offgrid-portable.zip built by CI, extract it the way a user
# would, verify the expected layout and executable bits, then hand the extracted
# folder to the platform first-run smoke test. That test hides Python, runs the
# top-level launcher, and stops at needs-model without downloading model weights.

set -eu

ZIP=${1:-}
PLATFORM=${2:-}
HERE=$(cd "$(dirname "$0")" && pwd)
WORK="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/offgrid-portable-smoke"

fail() {
    echo "Portable release smoke test failed: $*" >&2
    exit 1
}

case "$PLATFORM" in
    linux|macos) ;;
    *) fail "usage: $0 ZIP linux|macos" ;;
esac
[ -n "$ZIP" ] || fail "no portable zip was supplied"
[ -f "$ZIP" ] || fail "portable zip not found: $ZIP"
command -v unzip >/dev/null 2>&1 || fail "unzip is required to extract the release zip"

/bin/rm -rf "$WORK"
/bin/mkdir -p "$WORK"
unzip -q "$ZIP" -d "$WORK" || fail "could not extract $ZIP"

ROOT=""
TOP_COUNT=0
for entry in "$WORK"/*; do
    [ -e "$entry" ] || continue
    TOP_COUNT=$((TOP_COUNT + 1))
    if [ -d "$entry" ]; then
        ROOT="$entry"
    fi
done
[ "$TOP_COUNT" -eq 1 ] || fail "expected exactly one top-level entry in the zip, found $TOP_COUNT"
[ -n "$ROOT" ] || fail "the zip's single top-level entry is not a folder"

NAME=${ROOT##*/}
case "$NAME" in
    offgrid-*) ;;
    *) fail "unexpected top-level folder in the zip: $NAME" ;;
esac

# The release archive must be complete enough to launch on every platform and
# include the app assets used by the setup page.
for relative in \
    README-FIRST.txt \
    README.md \
    CHANGELOG.md \
    LICENSE \
    pyproject.toml \
    OffGrid.sh \
    OffGrid.command \
    OffGrid.bat \
    offgrid.pyz \
    offgrid/cli.py \
    offgrid/preflight.py \
    offgrid/web/setup.html \
    launch/offgrid.sh \
    launch/offgrid.command \
    launch/offgrid.bat \
    launch/bootstrap.sh \
    launch/bootstrap.ps1 \
    scripts/setup_usb.py \
    scripts/termux_setup.sh \
    scripts/termux_hub.sh \
    scripts/termux_battery.py \
    scripts/termux_charge.py \
    docs/TERMUX_HUB.md \
    docs/RUNTIME_UPDATE.md \
    docs/CODING_BENCHMARK.md \
    docs/WHATS_NEW.md \
    scripts/windows_diagnostics.bat \
    scripts/windows_diagnostics.ps1 \
    scripts/windows_fleet_peer.vbs \
    scripts/windows_fleet_startup.ps1
do
    [ -f "$ROOT/$relative" ] || fail "missing from extracted zip: $relative"
done

# Info-ZIP restores the Unix mode stored by zipfile.write. If the builder loses
# the execute bit, a double-click or ./OffGrid.sh fails on a real machine even
# though the file is present.
for relative in \
    OffGrid.sh \
    OffGrid.command \
    launch/offgrid.sh \
    launch/offgrid.command \
    scripts/termux_setup.sh \
    scripts/termux_hub.sh \
    scripts/termux_battery.py \
    scripts/termux_charge.py \
    offgrid.pyz
do
    [ -x "$ROOT/$relative" ] || fail "not executable after extraction: $relative"
done

# The portable download is deliberately small; the private runtime and model
# weights belong in the first-run download, not in the release archive.
[ ! -e "$ROOT/runtime/python" ] || fail "portable zip unexpectedly contains a Python runtime"
for model in "$ROOT"/models/*.gguf; do
    [ ! -e "$model" ] || fail "portable zip unexpectedly contains model weights: $model"
done

echo "Extracted portable release: $ROOT"
echo "Layout and executable bits verified."

case "$PLATFORM" in
    linux)
        SMOKE=linux_easy_smoke.sh
        ;;
    macos)
        SMOKE=macos_easy_smoke.sh
        ;;
esac
sh "$HERE/$SMOKE" "$ROOT"
