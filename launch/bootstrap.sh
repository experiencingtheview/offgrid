#!/bin/sh
# Download a private Python runtime into this OffGrid folder on first launch.
#
# The portable app is tiny on purpose, but many people do not have Python
# installed. This script removes that cliff without asking the user to touch
# the system: the runtime lives in runtime/python inside OffGrid and is used
# only by these launchers. It needs curl or wget, tar and a SHA-256 tool, which
# macOS and desktop Linux already provide.
set -eu

LC_ALL=C
export LC_ALL

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
RUNTIME="$ROOT/runtime/python"
ARCHIVE="$ROOT/.downloads/python-runtime.tar.gz"
PART="$ARCHIVE.part"
TMP="$ROOT/runtime/python-bootstrap"
STAGING="$ROOT/runtime/python-staged"
OLD="$ROOT/runtime/python-old"

# The launcher uses this mode before it runs the private interpreter.  It must
# remain read-only and must never execute anything from the runtime tree.
VERIFY_ONLY=0
VERIFY_TARGET=""
case "${1:-}" in
  --verify-only)
    if [ "$#" -ne 2 ]; then
      echo "usage: $0 --verify-only RUNTIME" >&2
      exit 2
    fi
    VERIFY_ONLY=1
    VERIFY_TARGET=$2
    ;;
  *)
    if [ "$#" -ne 0 ]; then
      echo "usage: $0 [--verify-only RUNTIME]" >&2
      exit 2
    fi
    ;;
esac

case "$(uname -s 2>/dev/null || echo unknown)" in
  Darwin) OS="darwin" ;;
  Linux) OS="linux" ;;
  *) echo "OffGrid: automatic Python setup supports macOS and Linux only." >&2; exit 1 ;;
esac

case "$(uname -m 2>/dev/null || echo unknown)" in
  arm64|aarch64) ARCH="arm64" ;;
  x86_64|amd64) ARCH="x64" ;;
  *) echo "OffGrid: this CPU architecture is not supported by automatic setup." >&2; exit 1 ;;
esac

# The pinned python-build-standalone assets and their published SHA-256 values.
DIGEST_KEY="$OS-$ARCH"
case "$OS/$ARCH" in
  darwin/arm64)
    TRIPLE="aarch64-apple-darwin"
    PINNED_SHA256="e956e60bc9465d577ef8062059aa05cd3a2665b4b8678a2ed24e432368330b8f"
    ;;
  darwin/x64)
    TRIPLE="x86_64-apple-darwin"
    PINNED_SHA256="83f2922437e6d546d0fcdb8c11f150a8e52787e8d9ea8651b1974e20908eb1bc"
    ;;
  linux/arm64)
    TRIPLE="aarch64-unknown-linux-gnu"
    PINNED_SHA256="4792f81750282597fb2a3389fe18b945ed2ba6aad5e45ad406d122c58cb33081"
    ;;
  linux/x64)
    TRIPLE="x86_64-unknown-linux-gnu"
    PINNED_SHA256="c2f87d4b4e8db3abddb0f116c6ccfc503d0cbdbb9ee8faacddad1b679ec12e99"
    ;;
  *) echo "OffGrid: this computer is not supported by automatic setup." >&2; exit 1 ;;
esac

# A stable, immutable python-build-standalone release. Pinning it avoids the
# anonymous GitHub API limits and makes every platform use the same version.
URL="${OFFGRID_RUNTIME_URL:-https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16%2B20261110-${TRIPLE}-install_only.tar.gz}"
EXPECTED_SHA256="${OFFGRID_RUNTIME_SHA256:-$PINNED_SHA256}"

# Pick the SHA-256 tool once so the tree digest does not probe the PATH for
# every file. Keep the same preference order on every platform.
if command -v sha256sum >/dev/null 2>&1; then
  SHA256_TOOL=sha256sum
elif command -v shasum >/dev/null 2>&1; then
  SHA256_TOOL=shasum
elif [ -x /usr/bin/shasum ]; then
  SHA256_TOOL=/usr/bin/shasum
elif command -v openssl >/dev/null 2>&1; then
  SHA256_TOOL=openssl
elif [ -x /usr/bin/openssl ]; then
  SHA256_TOOL=/usr/bin/openssl
else
  echo "OffGrid: a SHA-256 tool is needed to verify the Python download." >&2
  echo "Install coreutils (sha256sum) or use a current macOS/Linux system." >&2
  exit 1
fi

# Set SHA256_HEX to the SHA-256 of one file without starting another
# subshell. Callers inside tree_digest use this to keep fork counts low.
sha256_hash() {
  case "$SHA256_TOOL" in
    sha256sum)
      line=$(sha256sum "$1" 2>/dev/null) || return 1
      SHA256_HEX=${line%% *}
      ;;
    shasum|/usr/bin/shasum)
      line=$("$SHA256_TOOL" -a 256 "$1" 2>/dev/null) || return 1
      SHA256_HEX=${line%% *}
      ;;
    openssl|/usr/bin/openssl)
      line=$("$SHA256_TOOL" dgst -sha256 "$1" 2>/dev/null) || return 1
      SHA256_HEX=${line##* }
      ;;
    *)
      return 1
      ;;
  esac
}

sha256_of() {
  sha256_hash "$1" || return 1
  printf '%s\n' "$SHA256_HEX"
}

# Print the one expected tree digest for this platform. Tests and release
# builds may override it without changing the shipped table. A full-bundle
# build flattens its runtime and rewrites the table to the digest it ships.
read_expected_tree_digest() {
  if [ -n "${OFFGRID_RUNTIME_TREE_DIGEST:-}" ]; then
    expected=$(printf '%s' "$OFFGRID_RUNTIME_TREE_DIGEST" | tr 'A-F' 'a-f')
    case "$expected" in
      *[!0-9a-f]*|'') echo "OffGrid: no valid Python runtime digest is available for $DIGEST_KEY." >&2; return 1 ;;
    esac
    if [ "${#expected}" -ne 64 ]; then
      echo "OffGrid: no valid Python runtime digest is available for $DIGEST_KEY." >&2
      return 1
    fi
    printf '%s\n' "$expected"
    return 0
  fi

  digest_file=$HERE/python-tree-digests.txt
  if [ ! -f "$digest_file" ]; then
    echo "OffGrid: the Python runtime digest file is missing: $digest_file" >&2
    return 1
  fi
  found=""
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*) continue ;;
    esac
    set -- $line
    if [ "${1:-}" != "$DIGEST_KEY" ]; then
      continue
    fi
    if [ "$#" -ne 2 ] || [ -n "$found" ]; then
      echo "OffGrid: the Python runtime digest file has a malformed entry for $DIGEST_KEY." >&2
      return 1
    fi
    expected=$(printf '%s' "$2" | tr 'A-F' 'a-f')
    case "$expected" in
      *[!0-9a-f]*|'')
        echo "OffGrid: the Python runtime digest file has a malformed entry for $DIGEST_KEY." >&2
        return 1
        ;;
    esac
    if [ "${#expected}" -ne 64 ]; then
      echo "OffGrid: the Python runtime digest file has a malformed entry for $DIGEST_KEY." >&2
      return 1
    fi
    found=$expected
  done <"$digest_file"
  if [ -z "$found" ]; then
    echo "OffGrid: no valid Python runtime digest is available for $DIGEST_KEY." >&2
    return 1
  fi
  printf '%s\n' "$found"
}

# Compute the offgrid-tree-v1 digest without starting the runtime's code.  The
# format and top-down traversal must stay byte-for-byte compatible with
# offgrid/runtime_identity.py:tree_digest().
tree_digest() {
  root=$1
  (
    set -eu
    fail() {
      printf 'offgrid-tree-v1: %s\n' "$*" >&2
      exit 1
    }
    [ -L "$root" ] && fail "root must not be a symlink: $root"
    [ -d "$root" ] || fail "root is not a directory: $root"
    root=$(cd "$root" && pwd -P) || fail "could not resolve root"
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/offgrid-tree-v1.XXXXXX") || fail "could not create temporary directory"
    body=$tmp/body
    trap 'rm -rf "$tmp"' EXIT HUP INT TERM
    printf 'offgrid-tree-v1\n' >"$body"

    tab=$(printf '\t')
    newline='
'

    check_name() {
      case "$1" in
        *"$tab"*|*"$newline"*) fail "path contains a tab or newline: $1" ;;
      esac
    }

    is_excluded_file() {
      case "$1" in
        .offgrid-runtime.json|*.pyc|*.pyo) return 0 ;;
      esac
      case "/$2/" in
        */__pycache__/*) return 0 ;;
      esac
      return 1
    }

    # Read the execute bits and byte size in one stat call. GNU stat uses
    # -c; BSD/macOS stat uses -f. Validate both fields before use.
    read_mode_and_size() {
      info=$(stat -c '%a %s' "$1" 2>/dev/null || stat -f '%Lp %z' "$1" 2>/dev/null) ||
        fail "cannot read mode: $1"
      mode=${info%% *}
      size=${info#* }
      case "$mode" in
        ''|*[!0-7]*) fail "cannot parse mode for: $1" ;;
      esac
      case "$size" in
        ''|*[!0-9]*) fail "could not read size: $1" ;;
      esac
    }

    write_file_record() {
      read_mode_and_size "$1"
      if [ $((0$mode & 0111)) -ne 0 ]; then executable=x; else executable=-; fi
      sha256_hash "$1" || fail "could not hash: $2"
      printf 'f\t%s\t%s\t%s\t%s\n' "$2" "$executable" "$size" "$SHA256_HEX" >>"$body"
    }

    write_symlink_record() {
      target=$(readlink "$1") || fail "could not read symlink: $2"
      [ -n "$target" ] || fail "symlink has an empty target: $2"
      case "$target" in
        /*|[A-Za-z]:*) fail "symlink has an absolute target: $2" ;;
        *"$tab"*|*"$newline"*) fail "symlink target contains a tab or newline: $2" ;;
      esac
      printf '%s' "$target" >>"$body"
    }

    walk() {
      local directory=$1
      local prefix=$2
      local files dirs sorted_files sorted_dirs path name relative
      files=$(mktemp "$tmp/files.XXXXXX") || fail "could not create temporary file"
      dirs=$(mktemp "$tmp/dirs.XXXXXX") || fail "could not create temporary file"
      sorted_files=$(mktemp "$tmp/sorted-files.XXXXXX") || fail "could not create temporary file"
      sorted_dirs=$(mktemp "$tmp/sorted-dirs.XXXXXX") || fail "could not create temporary file"
      for path in "$directory"/* "$directory"/.[!.]* "$directory"/..?*; do
        if [ ! -e "$path" ] && [ ! -L "$path" ]; then continue; fi
        name=${path##*/}
        relative=${prefix:+$prefix/}$name
        check_name "$name"
        if [ -L "$path" ]; then
          if [ -d "$path" ]; then fail "tree contains a symlinked directory: $relative"; fi
          printf '%s\n' "$name" >>"$files"
        elif [ -d "$path" ]; then
          [ "$name" = "__pycache__" ] && continue
          printf '%s\n' "$name" >>"$dirs"
        elif [ -f "$path" ]; then
          printf '%s\n' "$name" >>"$files"
        else
          fail "tree contains a non-regular entry: $relative"
        fi
      done
      sort "$files" >"$sorted_files"
      while IFS= read -r name; do
        path=$directory/$name
        relative=${prefix:+$prefix/}$name
        if is_excluded_file "$name" "$relative"; then continue; fi
        if [ -L "$path" ]; then write_symlink_record "$path" "$relative"; else write_file_record "$path" "$relative"; fi
      done <"$sorted_files"
      sort "$dirs" >"$sorted_dirs"
      while IFS= read -r name; do
        walk "$directory/$name" "${prefix:+$prefix/}$name"
      done <"$sorted_dirs"
    }

    walk "$root" ""
    sha256_hash "$body" || fail "could not hash canonical body"
    printf '%s\n' "$SHA256_HEX"
  )
}

EXPECTED_TREE_DIGEST=$(read_expected_tree_digest) || exit 1

verify_tree() {
  actual=$(tree_digest "$1") || return 1
  if [ "$actual" = "$EXPECTED_TREE_DIGEST" ]; then
    return 0
  fi
  echo "OffGrid: the Python runtime tree failed its integrity check." >&2
  echo "  expected: $EXPECTED_TREE_DIGEST" >&2
  echo "  actual:   $actual" >&2
  return 1
}

if [ "$VERIFY_ONLY" -eq 1 ]; then
  verify_tree "$VERIFY_TARGET"
  exit $?
fi

# A previous download may have been interrupted.  Verify the tree before
# executing even its version probe; a damaged private runtime is replaced.
if [ -e "$RUNTIME" ]; then
  if verify_tree "$RUNTIME"; then
    if [ -x "$RUNTIME/bin/python3" ] && "$RUNTIME/bin/python3" -c 'import sys' >/dev/null 2>&1; then
      exit 0
    fi
  else
    echo "OffGrid: the existing private Python runtime failed verification; replacing it." >&2
  fi
fi

checksum_ok() {
  [ -f "$1" ] || return 1
  actual=$(sha256_of "$1" 2>/dev/null || true)
  [ -n "$actual" ] && [ "$actual" = "$EXPECTED_SHA256" ]
}

check_free_space() {
  df_bin=""
  if command -v df >/dev/null 2>&1; then
    df_bin=df
  elif [ -x /bin/df ]; then
    df_bin=/bin/df
  elif [ -x /usr/bin/df ]; then
    df_bin=/usr/bin/df
  fi
  [ -n "$df_bin" ] || return 0
  line=$("$df_bin" -Pk "$ROOT" 2>/dev/null | tail -n 1 || true)
  [ -n "$line" ] || return 0
  # df's fourth column is the available space in 1024-byte blocks.  Parse it
  # with the shell so bootstrap keeps working when awk is not on PATH.
  set -- $line
  available=${4:-}
  case "$available" in
    ''|*[!0-9]*) ;;
    *)
      if [ "$available" -lt 524288 ]; then
        echo "OffGrid: not enough free disk space for the Python runtime." >&2
        echo "Free at least 512 MB and run OffGrid again. A partial download is kept." >&2
        return 1
      fi
      ;;
  esac
}

fetch_once() {
  if command -v curl >/dev/null 2>&1; then
    curl -fL -C - --connect-timeout 20 --max-time 900 --retry 2 --retry-delay 2 \
      -o "$PART" "$URL"
  elif command -v wget >/dev/null 2>&1; then
    wget -q --show-progress -c -O "$PART" "$URL"
  else
    echo "OffGrid: curl or wget is needed for the one-time Python download." >&2
    return 1
  fi
}

echo "  OffGrid: first run needs a small Python runtime."
echo "  It is stored inside this folder, not installed on the computer."

mkdir -p "$ROOT/.downloads" "$ROOT/runtime"
check_free_space

# Reuse an archive that was already verified and kept after a failed unpack.
if [ -f "$ARCHIVE" ]; then
  if checksum_ok "$ARCHIVE"; then
    echo "  Using the verified Python archive already downloaded."
  else
    rm -f "$ARCHIVE"
  fi
fi

if [ ! -f "$ARCHIVE" ]; then
  echo "  Downloading a private Python runtime (about 65 MB, one time)..."
  attempt=1
  while [ "$attempt" -le 3 ]; do
    set +e
    fetch_once
    status=$?
    set -e
    if checksum_ok "$PART"; then
      break
    fi
    if [ "$status" -eq 0 ]; then
      # A complete response with the wrong checksum must not be resumed.
      rm -f "$PART"
    elif [ "$status" -eq 33 ]; then
      # curl exit 33 means the server cannot resume this file. Start over.
      rm -f "$PART"
    fi
    if [ "$attempt" -eq 3 ]; then
      break
    fi
    attempt=$((attempt + 1))
    sleep "$attempt"
  done

  if ! checksum_ok "$PART"; then
    echo "OffGrid: the Python download was interrupted or damaged." >&2
    if [ -f "$PART" ]; then
      echo "A partial download is kept at $PART; run OffGrid again to resume." >&2
    fi
    echo "Check the internet connection (and free disk space) and try again." >&2
    exit 1
  fi
  mv -f "$PART" "$ARCHIVE"
fi

rm -rf "$TMP" "$STAGING" "$OLD"
mkdir -p "$TMP"
if ! tar -xzf "$ARCHIVE" -C "$TMP" 2>/dev/null; then
  echo "OffGrid: the downloaded Python archive could not be extracted." >&2
  echo "Free some disk space, then run OffGrid again; the verified archive is kept." >&2
  rm -rf "$TMP"
  exit 1
fi
if [ ! -d "$TMP/python" ]; then
  echo "OffGrid: the downloaded Python archive had an unexpected layout." >&2
  rm -rf "$TMP" "$ARCHIVE"
  exit 1
fi
mv "$TMP/python" "$STAGING"
rm -rf "$TMP"

# The extracted tree is untrusted until its canonical digest matches the
# shipped per-platform value.  Do not move or execute it before this check.
echo "  OffGrid: verifying the downloaded Python runtime..."
if ! verify_tree "$STAGING"; then
  echo "OffGrid: the extracted Python runtime did not match its shipped digest." >&2
  rm -rf "$STAGING"
  exit 1
fi

# Replace the runtime only after the staged tree is complete. If the move
# fails, put the previous tree back instead of leaving no runtime at all.
echo "  OffGrid: installing the Python runtime..."
if [ -d "$RUNTIME" ]; then
  mv "$RUNTIME" "$OLD"
fi
if ! mv "$STAGING" "$RUNTIME"; then
  if [ -d "$OLD" ] && [ ! -d "$RUNTIME" ]; then
    mv "$OLD" "$RUNTIME"
  fi
  rm -rf "$STAGING"
  echo "OffGrid: the Python runtime could not be installed." >&2
  echo "Free some disk space, then run OffGrid again; the verified archive is kept." >&2
  exit 1
fi
rm -rf "$OLD"

# Verify the installed tree again before the first version probe.  The move
# should preserve it, but the final location is what later launches execute.
echo "  OffGrid: verifying the installed Python runtime..."
if ! verify_tree "$RUNTIME"; then
  echo "OffGrid: the installed Python runtime failed its integrity check." >&2
  rm -rf "$RUNTIME"
  exit 1
fi

if ! "$RUNTIME/bin/python3" -c 'import sys' >/dev/null 2>&1; then
  echo "OffGrid: the private Python runtime did not start correctly." >&2
  rm -rf "$RUNTIME"
  exit 1
fi

rm -rf "$TMP" "$STAGING" "$OLD"
rm -f "$ARCHIVE" "$PART"
echo "  Python is ready. Starting OffGrid..."
exit 0
