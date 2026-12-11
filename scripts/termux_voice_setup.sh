#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENV="${HOME:-$ROOT}/.offgrid/voice/venv"
MODEL_DIR="${OFFGRID_VOICE_MODEL_DIR:-${HOME:-$ROOT}/.offgrid/voice/model}"
WAKE_DIR="${OFFGRID_WAKE_MODEL_DIR:-${HOME:-$ROOT}/.offgrid/voice/wake}"
WAKE_KEYWORDS="${OFFGRID_WAKE_KEYWORDS:-$WAKE_DIR/keywords.txt}"
WAKE_PHRASE="${OFFGRID_WAKE_PHRASE:-hey offgrid}"
WAKE_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2"
WAKE_SHA256="f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"
INSTALL=0
WAKE=0
TMP_DIR=""

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_voice_setup.sh [--install] [--wake-model] [--help]

Check the local voice helper. With --install, create a private Python
environment and install sherpa-onnx into it. With --wake-model, download the
small English sherpa-onnx keyword-spotting model and write a keywords.txt for
the phrase "hey offgrid".

The local speech-to-text model is not downloaded: put a sherpa-onnx transducer
model in the model folder yourself:
  tokens.txt
  encoder*.onnx
  decoder*.onnx
  joiner*.onnx

The wake model is about 17 MB and needs about 20 MB on disk. The model is
Apache-2.0 from k2-fsa/sherpa-onnx.

Set OFFGRID_VOICE_MODEL_DIR, OFFGRID_WAKE_MODEL_DIR, OFFGRID_WAKE_KEYWORDS or
OFFGRID_WAKE_PHRASE to use other paths or a phrase. A custom phrase must use
tokens that exist in the model's tokens.txt; the setup prints an error when it
cannot build the phrase.
EOF
}

cleanup() {
  [ -z "$TMP_DIR" ] || rm -rf "$TMP_DIR"
}
trap cleanup EXIT HUP INT TERM

for argument in "$@"; do
  case "$argument" in
    --install) INSTALL=1 ;;
    --wake-model) WAKE=1 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "unknown option: $argument (try --help)" >&2; exit 2 ;;
  esac
done

if [ "$INSTALL" -eq 1 ]; then
  python3 -m venv "$VENV" || {
    echo "Could not create $VENV." >&2
    echo "Install Python's venv support in Termux, then run this again." >&2
    exit 1
  }
  "$VENV/bin/python" -m pip install --upgrade pip sherpa-onnx || {
    echo "Could not install sherpa-onnx into $VENV." >&2
    exit 1
  }
  chmod 700 "$VENV" 2>/dev/null || true
fi

PY="${OFFGRID_VOICE_PYTHON:-$VENV/bin/python}"
[ -x "$PY" ] || PY=python3
. "$ROOT/scripts/termux_voice_env.sh"
offgrid_voice_library_path "$PY"

fetch() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --max-time 300 "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$2" "$1"
  else
    echo "Need curl or wget to download the wake model." >&2
    return 1
  fi
}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d' ' -f1
  elif command -v python3 >/dev/null 2>&1; then
    python3 - "$1" <<'PY'
import hashlib
import sys

with open(sys.argv[1], "rb") as handle:
    print(hashlib.sha256(handle.read()).hexdigest())
PY
  else
    echo "Need sha256sum, shasum or python3 to check the download." >&2
    return 1
  fi
}

install_wake_model() {
  mkdir -p "$WAKE_DIR"
  chmod 700 "$WAKE_DIR" 2>/dev/null || true
  TMP_DIR=$(mktemp -d) || {
    echo "Could not create a temporary folder." >&2
    exit 1
  }
  archive="$TMP_DIR/kws.tar.bz2"
  echo "Downloading the English keyword-spotting model..."
  fetch "$WAKE_URL" "$archive" || {
    echo "Could not download the wake model." >&2
    exit 1
  }
  actual=$(sha256 "$archive")
  if [ "$actual" != "$WAKE_SHA256" ]; then
    echo "Wake model checksum mismatch." >&2
    echo "expected $WAKE_SHA256" >&2
    echo "got      $actual" >&2
    exit 1
  fi
  "$PY" - "$archive" "$TMP_DIR" <<'PY' || {
import sys
import tarfile

with tarfile.open(sys.argv[1], "r:bz2") as archive:
    archive.extractall(sys.argv[2])
PY
    echo "Could not extract the wake model." >&2
    exit 1
  }
  tokens=$(find "$TMP_DIR" -type f -name tokens.txt -print | head -n 1)
  if [ -z "$tokens" ]; then
    echo "The wake model archive has no tokens.txt." >&2
    exit 1
  fi
  source_dir=$(dirname "$tokens")
  cp "$source_dir/tokens.txt" "$WAKE_DIR/"
  for pattern in 'encoder*.onnx' 'decoder*.onnx' 'joiner*.onnx'; do
    found=0
    for file in "$source_dir"/$pattern; do
      [ -f "$file" ] || continue
      cp "$file" "$WAKE_DIR/"
      found=1
    done
    if [ "$found" -eq 0 ]; then
      echo "The wake model is missing $pattern." >&2
      exit 1
    fi
  done
  echo "Writing $WAKE_KEYWORDS for \"$WAKE_PHRASE\"."
  "$PY" "$ROOT/scripts/termux_voice.py" \
    --write-wake-keywords "$WAKE_PHRASE" \
    --wake-model-dir "$WAKE_DIR" \
    --wake-keywords "$WAKE_KEYWORDS" || {
    echo "Could not build the wake phrase." >&2
    exit 1
  }
  chmod 600 "$WAKE_KEYWORDS" 2>/dev/null || true
}

if [ "$WAKE" -eq 1 ]; then
  install_wake_model
fi

mkdir -p "$MODEL_DIR"
chmod 700 "$MODEL_DIR" 2>/dev/null || true
if ! "$PY" -c 'import sherpa_onnx' >/dev/null 2>&1; then
  echo "sherpa-onnx is not installed for $PY."
  echo "Run: sh scripts/termux_voice_setup.sh --install"
fi

missing=0
for pattern in tokens.txt 'encoder*.onnx' 'decoder*.onnx' 'joiner*.onnx'; do
  if ! ls "$MODEL_DIR"/$pattern >/dev/null 2>&1; then
    echo "missing speech model file: $MODEL_DIR/$pattern"
    missing=1
  fi
done
if [ "$missing" -eq 1 ]; then
  echo "Put a sherpa-onnx transducer model in $MODEL_DIR."
  echo "Then start the helper: sh scripts/termux_voice.sh"
  if [ "$WAKE" -eq 1 ] && [ -f "$WAKE_KEYWORDS" ]; then
    echo "The wake model is installed, but Local wake still needs the speech model above."
    exit 0
  fi
  exit 1
fi

echo "Starting a health check with $PY."
"$ROOT/scripts/termux_voice.sh" --check
if [ "$WAKE" -eq 1 ] || [ -f "$WAKE_KEYWORDS" ]; then
  "$ROOT/scripts/termux_voice.sh" --check-wake || true
fi
