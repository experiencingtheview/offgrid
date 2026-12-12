#!/usr/bin/env sh
# One-command OffGrid setup for Android in Termux.
#
# Android uses Bionic, not glibc, so the desktop Linux Python and llama.cpp
# downloads cannot run here. Termux packages both natively; this script installs
# them, then starts the normal OffGrid setup page, which downloads the model
# into this folder and uses Termux's llama-server.
set -eu

if [ -z "${TERMUX_VERSION:-}" ] && [ "${PREFIX:-}" != *com.termux* ]; then
  echo "OffGrid: run this inside Termux on Android, not in a desktop terminal." >&2
  exit 2
fi

if ! command -v pkg >/dev/null 2>&1; then
  echo "OffGrid: Termux's pkg command is missing; reinstall Termux from F-Droid." >&2
  exit 2
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "OffGrid: installing Python in Termux..."
  if ! pkg install -y python; then
    echo "OffGrid: Python could not be installed. Run 'pkg update' and try again." >&2
    exit 1
  fi
fi

if ! command -v llama-server >/dev/null 2>&1; then
  echo "OffGrid: installing the native Android llama.cpp engine..."
  if ! pkg install -y llama-cpp; then
    echo "OffGrid: the llama-cpp package is not available in this Termux repository." >&2
    echo "Run 'pkg update' and try again, or build llama.cpp for Android:" >&2
    echo "https://github.com/ggml-org/llama.cpp" >&2
    exit 1
  fi
fi

if ! command -v llama-server >/dev/null 2>&1; then
  echo "OffGrid: llama-server is still missing after installation." >&2
  echo "Run 'pkg install llama-cpp', then start this script again." >&2
  exit 1
fi

# A fresh F-Droid bootstrap can include an older libc++ than the current
# llama-cpp package was built against.  The engine then fails at startup with
# a missing C++ symbol even though its package is installed.  Upgrade the
# runtime explicitly before declaring the engine ready.
if ! llama-server --version >/dev/null 2>&1; then
  echo "OffGrid: upgrading Termux's C++ runtime for the native llama.cpp engine..."
  if ! pkg install -y libc++; then
    echo "OffGrid: the C++ runtime for llama.cpp could not be upgraded." >&2
    echo "Run 'pkg install -y libc++', then start this script again." >&2
    exit 1
  fi
fi

if ! llama-server --version >/dev/null 2>&1; then
  echo "OffGrid: the native llama.cpp engine cannot start on this phone." >&2
  echo "Run 'pkg install -y libc++', then start this script again." >&2
  exit 1
fi

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

echo "OffGrid: starting setup. Keep Termux open while the model downloads."
echo "If the browser does not open, use the http://127.0.0.1 address below."
exec sh "$ROOT/OffGrid.sh" "$@"
