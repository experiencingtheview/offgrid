#!/bin/sh
# Keep the Android wheel's native libraries on the loader search path.
offgrid_voice_library_path() {
  python="${1:?python path is required}"
  if PY_LIB=$("$python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null); then
    if [ -n "$PY_LIB" ] && [ -d "$PY_LIB/sherpa_onnx/lib" ]; then
      LD_LIBRARY_PATH="$PY_LIB/sherpa_onnx/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      export LD_LIBRARY_PATH
    fi
  fi
}
