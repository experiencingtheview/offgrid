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
TTS_DIR="${OFFGRID_TTS_MODEL_DIR:-${HOME:-$ROOT}/.offgrid/voice/tts}"
export OFFGRID_TTS_MODEL_DIR="$TTS_DIR"
TTS_DIR_ES="${OFFGRID_TTS_MODEL_DIR_ES:-${HOME:-$ROOT}/.offgrid/voice/tts-es}"
export OFFGRID_TTS_MODEL_DIR_ES="$TTS_DIR_ES"
TTS_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-amy-low-int8.tar.bz2"
TTS_SHA256="93070ac9fadf512e56c46bdd0c5d2ce96b424fdc4e683d560167410bd2c4df7d"
TTS_LEXICON_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/lexicon-en-us.txt"
TTS_LEXICON_SHA256="8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a"
TTS_URL_ES="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-es_ES-davefx-medium-int8.tar.bz2"
TTS_SHA256_ES="8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125"
INSTALL=0
WAKE=0
TTS=0
TTS_ES=0
TMP_DIR=""

usage() {
  cat <<'EOF'
Usage: sh scripts/termux_voice_setup.sh [--install] [--wake-model] [--tts-model] [--tts-model-es] [--help]

Check the local voice helper. With --install, create a private Python
environment and install sherpa-onnx into it. With --wake-model, download the
small English sherpa-onnx keyword-spotting model and write a keywords.txt for
the phrase "hey offgrid". With --tts-model, download the small English Piper
voice (about 20 MB) and its pronunciation lexicon (about 6 MB) for local
spoken replies with no browser speech service and no network. With
--tts-model-es, download the optional small Spanish (Spain) Piper voice
(about 21 MB) into its own folder for Spanish reply speech. Spanish speech
is optional and is not claimed as verified on a phone until a device check
runs.

The local speech-to-text model is not downloaded: put a sherpa-onnx transducer
model in the model folder yourself:
  tokens.txt
  encoder*.onnx
  decoder*.onnx
  joiner*.onnx

The wake model is about 17 MB and needs about 20 MB on disk. The model is
Apache-2.0 from k2-fsa/sherpa-onnx. The reply voice and lexicon are pinned by
SHA-256 and installed into the private TTS model folder.

Set OFFGRID_VOICE_MODEL_DIR, OFFGRID_WAKE_MODEL_DIR, OFFGRID_WAKE_KEYWORDS,
OFFGRID_WAKE_PHRASE, OFFGRID_TTS_MODEL_DIR or OFFGRID_TTS_MODEL_DIR_ES to use
other paths or a phrase.
A custom phrase must use tokens that exist in the model's tokens.txt; the setup
prints an error when it cannot build the phrase.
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
    --tts-model|--tts) TTS=1 ;;
    --tts-model-es|--tts-es) TTS_ES=1 ;;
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
    echo "Need curl or wget to download the voice model." >&2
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
  rm -rf "$TMP_DIR"
  TMP_DIR=""
}

install_tts_model() {
  tts_lang="${1:-en}"
  if [ "$tts_lang" = "es" ]; then
    tts_dir="$TTS_DIR_ES"
    tts_url="$TTS_URL_ES"
    tts_sha="$TTS_SHA256_ES"
    tts_check_flag="--check-tts-es"
    tts_label="Spanish"
  else
    tts_lang="en"
    tts_dir="$TTS_DIR"
    tts_url="$TTS_URL"
    tts_sha="$TTS_SHA256"
    tts_check_flag="--check-tts"
    tts_label="English"
  fi
  if [ -L "$tts_dir" ]; then
    echo "The reply speech model folder is a symbolic link: $tts_dir" >&2
    exit 1
  fi
  mkdir -p "$tts_dir"
  chmod 700 "$tts_dir" 2>/dev/null || true
  if [ -n "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
  TMP_DIR=$(mktemp -d) || {
    echo "Could not create a temporary folder." >&2
    exit 1
  }
  archive="$TMP_DIR/tts.tar.bz2"
  lexicon=""
  echo "Downloading the local $tts_label reply speech model..."
  fetch "$tts_url" "$archive" || {
    echo "Could not download the reply speech model." >&2
    exit 1
  }
  actual=$(sha256 "$archive")
  if [ "$actual" != "$tts_sha" ]; then
    echo "Reply speech model checksum mismatch." >&2
    echo "expected $tts_sha" >&2
    echo "got      $actual" >&2
    exit 1
  fi
  if [ "$tts_lang" = "en" ]; then
    lexicon="$TMP_DIR/lexicon-en-us.txt"
    echo "Downloading the English pronunciation lexicon (about 6 MB)..."
    fetch "$TTS_LEXICON_URL" "$lexicon" || {
      echo "Could not download the reply speech lexicon." >&2
      exit 1
    }
    actual=$(sha256 "$lexicon")
    if [ "$actual" != "$TTS_LEXICON_SHA256" ]; then
      echo "Reply speech lexicon checksum mismatch." >&2
      echo "expected $TTS_LEXICON_SHA256" >&2
      echo "got      $actual" >&2
      exit 1
    fi
  fi
  mkdir -p "$TMP_DIR/extract"
  "$PY" - "$archive" "$TMP_DIR/extract" <<'PY' || {
import os
import sys
import tarfile

source, destination = sys.argv[1], sys.argv[2]
root = os.path.realpath(destination)
with tarfile.open(source, "r:bz2") as archive:
    members = archive.getmembers()
    if len(members) > 5000:
        raise SystemExit("too many files in archive")
    for member in members:
        name = member.name.replace("\\", "/")
        parts = [part for part in name.split("/") if part not in ("", ".")]
        if not parts or name.startswith("/") or any(part == ".." for part in parts):
            raise SystemExit("unsafe path in archive")
        if member.issym() or member.islnk() or member.ischr() or member.isblk() or member.isfifo():
            raise SystemExit("link or device in archive")
        target = os.path.realpath(os.path.join(root, *parts))
        if target != root and not target.startswith(root + os.sep):
            raise SystemExit("unsafe path in archive")
    for member in members:
        name = member.name.replace("\\", "/")
        parts = [part for part in name.split("/") if part not in ("", ".")]
        if not parts:
            continue
        target = os.path.join(root, *parts)
        if member.isdir():
            os.makedirs(target, exist_ok=True)
        elif member.isfile():
            os.makedirs(os.path.dirname(target), exist_ok=True)
            handle = archive.extractfile(member)
            if handle is None:
                raise SystemExit("unreadable archive member")
            with handle, open(target, "wb") as output:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
PY
    echo "Could not extract the reply speech model." >&2
    exit 1
  }
  model_file=$(find "$TMP_DIR/extract" -type f -name '*.onnx' -print | head -n 1)
  if [ -z "$model_file" ]; then
    echo "The reply speech model archive has no .onnx model file." >&2
    exit 1
  fi
  source_dir=$(dirname "$model_file")
  if [ ! -f "$source_dir/tokens.txt" ]; then
    echo "The reply speech model archive has no tokens.txt." >&2
    exit 1
  fi
  cp "$source_dir/tokens.txt" "$tts_dir/"
  if [ -f "$source_dir/MODEL_CARD" ]; then
    cp "$source_dir/MODEL_CARD" "$tts_dir/"
  fi
  for file in "$source_dir"/*.onnx; do
    [ -f "$file" ] || continue
    cp "$file" "$tts_dir/"
  done
  for file in "$source_dir"/*.onnx.json; do
    [ -f "$file" ] || continue
    cp "$file" "$tts_dir/"
  done
  if [ -d "$source_dir/espeak-ng-data" ]; then
    if [ -L "$tts_dir/espeak-ng-data" ] || [ -f "$tts_dir/espeak-ng-data" ]; then
      echo "The reply speech data folder is not a directory: $tts_dir/espeak-ng-data" >&2
      exit 1
    fi
    rm -rf "$tts_dir/espeak-ng-data"
    cp -R "$source_dir/espeak-ng-data" "$tts_dir/espeak-ng-data"
  fi
  if [ -n "$lexicon" ]; then
    cp "$lexicon" "$tts_dir/lexicon-en-us.txt"
  fi
  chmod 700 "$tts_dir" 2>/dev/null || true
  find "$tts_dir" -type d -exec chmod 700 {} + 2>/dev/null || true
  find "$tts_dir" -type f -exec chmod 600 {} + 2>/dev/null || true
  rm -rf "$TMP_DIR"
  TMP_DIR=""
  echo "Installed the local $tts_label reply speech model in $tts_dir."
  if "$ROOT/scripts/termux_voice.sh" "$tts_check_flag"; then
    echo "Local $tts_label reply speech is ready."
  else
    echo "Model files are installed. Run: sh scripts/termux_voice_setup.sh --install"
  fi
}

if [ "$WAKE" -eq 1 ]; then
  install_wake_model
fi
if [ "$TTS" -eq 1 ]; then
  install_tts_model en
fi
if [ "$TTS_ES" -eq 1 ]; then
  install_tts_model es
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
  if [ "$TTS" -eq 1 ] && "$ROOT/scripts/termux_voice.sh" --check-tts >/dev/null 2>&1; then
    echo "Local reply speech is installed, but Local talk still needs the speech model above."
    exit 0
  fi
  if [ "$WAKE" -eq 1 ] && [ -f "$WAKE_KEYWORDS" ]; then
    echo "The wake model is installed, but Local wake still needs the speech model above."
    exit 0
  fi
  exit 1
fi

echo "Starting a health check with $PY."
"$ROOT/scripts/termux_voice.sh" --check
if [ "$TTS" -eq 1 ]; then
  "$ROOT/scripts/termux_voice.sh" --check-tts || true
fi
if [ "$WAKE" -eq 1 ] || [ -f "$WAKE_KEYWORDS" ]; then
  "$ROOT/scripts/termux_voice.sh" --check-wake || true
fi
