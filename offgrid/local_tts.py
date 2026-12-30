"""Local reply speech for OffGrid Studio on Termux.

The phone hub already listens for speech with sherpa-onnx.  This module adds
the other half of the loop: spoken replies made on the phone, with no browser
speech service and no network.  It prefers a small checked Piper voice model
loaded through sherpa-onnx's offline TTS API, accepts a local command engine
for other phones, and has a deterministic mock mode for tests.

Nothing optional is imported when this module loads.  Every error says what is
missing and how to fix it.  Audio is always written atomically and download
helpers refuse to install a file without a matching SHA-256 pin.
"""

from __future__ import annotations

import array
import hashlib
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .path_safety import is_link_like
from .private import ensure_private_dir, write_private_text
from .voice import clean_for_speech

MAX_TTS_INPUT_CHARS = 8000
MAX_TTS_CHARS = 1200
MAX_AUDIO_BYTES = 16 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 5000
DEFAULT_TIMEOUT_SECONDS = 120
DEFAULT_MODEL_ID = "piper-amy-low-int8"


class LocalTTSError(Exception):
    """A local speech request failed with a message a person can act on."""

    def __init__(self, message: str, *, status: int = 503) -> None:
        super().__init__(message)
        self.status = int(status or 503)


@dataclass(frozen=True)
class TTSModel:
    """One pinned local speech model package."""

    id: str
    archive_url: str
    archive_sha256: str
    archive_size: int
    lexicon_url: str
    lexicon_sha256: str
    lexicon_size: int
    model_file: str
    tokens_file: str
    lexicon_file: str
    data_dir: str = "espeak-ng-data"
    license: str = "Piper voice model; see MODEL_CARD in the archive"
    description: str = "Small English Piper voice (int8)"
    lang: str = "en"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "archive_url": self.archive_url,
            "archive_sha256": self.archive_sha256,
            "archive_size": self.archive_size,
            "lexicon_url": self.lexicon_url,
            "lexicon_sha256": self.lexicon_sha256,
            "lexicon_size": self.lexicon_size,
            "model_file": self.model_file,
            "tokens_file": self.tokens_file,
            "lexicon_file": self.lexicon_file,
            "data_dir": self.data_dir,
            "license": self.license,
            "description": self.description,
            "lang": self.lang,
            "model_id": self.id,
        }


# SHA-256 values come from GitHub's asset digest field for the
# k2-fsa/sherpa-onnx "tts-models" release.  Keep scripts/termux_voice_setup.sh
# in sync when this catalog changes.
TTS_MODELS: Dict[str, TTSModel] = {
    DEFAULT_MODEL_ID: TTSModel(
        id=DEFAULT_MODEL_ID,
        archive_url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
            "tts-models/vits-piper-en_US-amy-low-int8.tar.bz2"
        ),
        archive_sha256="93070ac9fadf512e56c46bdd0c5d2ce96b424fdc4e683d560167410bd2c4df7d",
        archive_size=21099246,
        lexicon_url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
            "tts-models/lexicon-en-us.txt"
        ),
        lexicon_sha256="8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a",
        lexicon_size=6305773,
        model_file="en_US-amy-low.onnx",
        tokens_file="tokens.txt",
        lexicon_file="lexicon-en-us.txt",
    ),
    "piper-es-es-davefx-medium-int8": TTSModel(
        id="piper-es-es-davefx-medium-int8",
        archive_url=(
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
            "tts-models/vits-piper-es_ES-davefx-medium-int8.tar.bz2"
        ),
        archive_sha256="8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125",
        archive_size=21171632,
        lexicon_url="",
        lexicon_sha256="",
        lexicon_size=0,
        model_file="es_ES-davefx-medium.onnx",
        tokens_file="tokens.txt",
        lexicon_file="",
        data_dir="espeak-ng-data",
        description="Small Spanish (Spain) Piper voice (int8); uses espeak-ng-data, no lexicon file",
        lang="es",
    ),
}

# Language code to default local speech model.  Spanish is optional and must
# be installed with --tts-model-es; it is not claimed as verified until a
# device check runs.
MODEL_IDS_BY_LANG: Dict[str, str] = {
    "en": DEFAULT_MODEL_ID,
    "es": "piper-es-es-davefx-medium-int8",
}


def normalize_tts_lang(lang: Any) -> str:
    code = str(lang or "en").strip().lower().replace("_", "-").split("-", 1)[0]
    if code not in MODEL_IDS_BY_LANG:
        raise LocalTTSError(
            "unknown speech language %r; choose en or es" % (lang,), status=400
        )
    return code


def model_id_for_lang(lang: str = "en") -> str:
    return MODEL_IDS_BY_LANG[normalize_tts_lang(lang)]


def default_model_dir(lang: str = "en") -> str:
    if normalize_tts_lang(lang) == "es":
        return os.environ.get(
            "OFFGRID_TTS_MODEL_DIR_ES",
            str(Path.home() / ".offgrid" / "voice" / "tts-es"),
        )
    return os.environ.get(
        "OFFGRID_TTS_MODEL_DIR", str(Path.home() / ".offgrid" / "voice" / "tts")
    )


def catalog(model_id: str = DEFAULT_MODEL_ID) -> TTSModel:
    key = (model_id or DEFAULT_MODEL_ID).strip()
    model = TTS_MODELS.get(key)
    if model is None:
        raise LocalTTSError(
            "unknown local speech model %r; choose one of: %s"
            % (key, ", ".join(sorted(TTS_MODELS))),
            status=400,
        )
    return model


def normalize_sha256(value: Any) -> str:
    """Validate a hex SHA-256 pin and return lowercase hex, or refuse it."""
    text = str(value or "").strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:") :].strip()
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise LocalTTSError(
            "a 64-character SHA-256 pin is required before downloading a speech model",
            status=400,
        )
    return text


def sha256_file(path: Any) -> str:
    digest = hashlib.sha256()
    with open(Path(path).expanduser(), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: Any, expected_sha256: Any) -> str:
    """Check *path* against *expected_sha256*; return the actual digest."""
    expected = normalize_sha256(expected_sha256)
    actual = sha256_file(path)
    if actual != expected:
        raise LocalTTSError(
            "speech model checksum mismatch: expected %s, got %s" % (expected, actual)
        )
    return actual


def model_paths(model_dir: Any = None, lang: str = "en") -> Optional[Dict[str, str]]:
    """Return local TTS model paths, or None when the core files are missing."""
    root = Path(model_dir or default_model_dir(lang)).expanduser()
    if not root.is_dir() or is_link_like(root):
        return None
    tokens = root / "tokens.txt"
    models = sorted(
        path for path in root.glob("*.onnx") if path.is_file() and not is_link_like(path)
    )
    if not tokens.is_file() or is_link_like(tokens) or not models:
        return None

    def first(*patterns: str) -> Optional[Path]:
        for pattern in patterns:
            matches = sorted(
                path
                for path in root.glob(pattern)
                if path.is_file() and not is_link_like(path)
            )
            if matches:
                return matches[0]
        return None

    preferred = (
        ("es_ES-davefx-medium.onnx", "*.onnx")
        if normalize_tts_lang(lang) == "es"
        else ("en_US-amy-low.onnx", "*.onnx")
    )
    model = first(*preferred) or models[0]
    lexicon = first("lexicon-en-us.txt", "lexicon*.txt")
    data_dir = root / "espeak-ng-data"
    if is_link_like(data_dir) or not data_dir.is_dir():
        data_path = ""
    else:
        data_path = str(data_dir)
    return {
        "root": str(root),
        "model": str(model),
        "tokens": str(tokens),
        "lexicon": str(lexicon) if lexicon else "",
        "data_dir": data_path,
    }


def _engine_mock_requested(mock: bool) -> bool:
    if mock:
        return True
    return os.environ.get("OFFGRID_TTS_ENGINE", "").strip().lower() == "mock"


def _configured_command(command: Optional[str]) -> str:
    if command is not None:
        return str(command).strip()
    return os.environ.get("OFFGRID_TTS_COMMAND", "").strip()


def _command_parts(template: str, *, out_path: str = "{out}", voice: str = "") -> List[str]:
    if not template:
        raise LocalTTSError("no local speech command is configured", status=503)
    if "{text}" in template:
        raise LocalTTSError(
            "the speech command must read text from stdin; {text} is not allowed in the command",
            status=400,
        )
    try:
        parts = shlex.split(template)
    except ValueError as exc:
        raise LocalTTSError("the local speech command is not valid: %s" % exc, status=400) from exc
    if not parts:
        raise LocalTTSError("no local speech command is configured", status=503)
    selected = (voice or "").strip()
    argv: List[str] = []
    for part in parts:
        if "{out}" in part:
            part = part.replace("{out}", out_path)
        if "{voice}" in part:
            part = part.replace("{voice}", selected)
        argv.append(part)
    return argv


def tts_health(
    model_dir: Any = None,
    *,
    mock: bool = False,
    command: Optional[str] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
    lang: str = "en",
) -> Dict[str, Any]:
    """Report whether local reply speech can run, without loading the model."""
    code = normalize_tts_lang(lang)
    setup_flag = "--tts-model-es" if code == "es" else "--tts-model"
    if _engine_mock_requested(mock):
        return {
            "ok": True,
            "backend": "mock",
            "detail": "returns a fixed test tone; no model is loaded",
        }
    template = _configured_command(command)
    if template:
        try:
            parts = _command_parts(template)
        except LocalTTSError as exc:
            return {"ok": False, "backend": "unconfigured", "detail": str(exc)}
        finder = which or shutil.which
        executable = finder(parts[0])
        if not executable:
            return {
                "ok": False,
                "backend": "unconfigured",
                "detail": "local speech command executable not found: %s" % parts[0],
            }
        return {
            "ok": True,
            "backend": "command",
            "executable": executable,
            "detail": "runs a local speech command; text is sent on stdin",
        }
    root = Path(model_dir or default_model_dir(code)).expanduser()
    paths = model_paths(root, code)
    if paths is None:
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": (
                "local speech model is missing; run "
                f"sh scripts/termux_voice_setup.sh {setup_flag}"
            ),
            "lang": code,
            "model_dir": str(root),
        }
    if not paths.get("lexicon") and not paths.get("data_dir"):
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": (
                "local speech model needs lexicon-en-us.txt or espeak-ng-data; run "
                f"sh scripts/termux_voice_setup.sh {setup_flag}"
            ),
            "lang": code,
            "model_dir": str(root),
        }
    try:
        spec = importlib.util.find_spec("sherpa_onnx")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": "sherpa-onnx is not installed; run sh scripts/termux_voice_setup.sh --install",
            "lang": code,
            "model_dir": str(root),
        }
    return {
        "ok": True,
        "backend": "sherpa-onnx",
        "lang": code,
        "model_dir": str(root),
        "detail": "uses the local sherpa-onnx speech model",
    }


def _pcm_wav(samples: Iterable[float], sample_rate: int) -> bytes:
    rate = int(sample_rate or 0)
    if rate < 8000 or rate > 192000:
        raise LocalTTSError("the local speech model returned an invalid sample rate")
    buffer = array.array("h")
    for value in samples:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number != number:  # NaN
            number = 0.0
        number = max(-1.0, min(1.0, number))
        buffer.append(int(round(number * 32767.0)))
    if not buffer:
        raise LocalTTSError("the local speech model returned no audio")
    if sys.byteorder == "big":
        buffer.byteswap()
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(buffer.tobytes())
    data = output.getvalue()
    if len(data) > MAX_AUDIO_BYTES:
        raise LocalTTSError("the local speech audio is too large")
    return data


def _mock_wav(spoken: str) -> bytes:
    """A short deterministic 440 Hz tone; enough for tests and UI checks."""
    rate = 16000
    frames = max(1, min(1600, len(spoken) * 20))
    samples = [
        0.18 * (1.0 if index % 80 < 40 else -1.0) for index in range(frames)
    ]
    return _pcm_wav(samples, rate)


def _validate_text(text: Any) -> str:
    if not isinstance(text, str):
        raise LocalTTSError("text must be a string", status=400)
    if len(text) > MAX_TTS_INPUT_CHARS:
        raise LocalTTSError(
            "text is too long for local speech (limit %d characters)" % MAX_TTS_INPUT_CHARS,
            status=400,
        )
    spoken = clean_for_speech(text, max_chars=MAX_TTS_CHARS)
    if not spoken.strip():
        raise LocalTTSError("there is no speakable text in the reply", status=400)
    return spoken


def _is_wav(data: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            channels = source.getnchannels()
            width = source.getsampwidth()
            rate = source.getframerate()
            frames = source.getnframes()
    except (EOFError, wave.Error, ValueError):
        return False
    return channels in (1, 2) and width in (1, 2, 3, 4) and rate > 0 and frames > 0


def _drain_stream(
    stream: Any,
    limit: int,
    *,
    keep_tail: bool,
    overflow: Optional[threading.Event] = None,
    process: Optional[subprocess.Popen] = None,
) -> tuple[bytes, int]:
    kept = bytearray()
    total = 0
    while True:
        try:
            chunk = stream.read(65536)
        except (OSError, ValueError):
            break
        if not chunk:
            break
        total += len(chunk)
        if keep_tail:
            kept.extend(chunk)
            if len(kept) > limit:
                del kept[: len(kept) - limit]
        elif len(kept) < limit:
            kept.extend(chunk[: limit - len(kept)])
        if (
            overflow is not None
            and process is not None
            and not keep_tail
            and total > limit
            and not overflow.is_set()
        ):
            overflow.set()
            try:
                process.kill()
            except OSError:
                pass
    return bytes(kept), total


def _run_bounded_subprocess(
    argv: List[str],
    input_bytes: bytes,
    timeout: float,
    env: Dict[str, str],
) -> tuple[int, bytes, bytes, bool]:
    try:
        process = subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
    except FileNotFoundError as exc:
        raise LocalTTSError("local speech command not found: %s" % argv[0]) from exc
    except OSError as exc:
        raise LocalTTSError("local speech command could not run: %s" % exc) from exc
    overflow = threading.Event()
    results: Dict[str, tuple[bytes, int]] = {}

    def read_out() -> None:
        if process.stdout is not None:
            results["stdout"] = _drain_stream(
                process.stdout,
                MAX_AUDIO_BYTES + 1,
                keep_tail=False,
                overflow=overflow,
                process=process,
            )
            try:
                process.stdout.close()
            except OSError:
                pass

    def read_err() -> None:
        if process.stderr is not None:
            results["stderr"] = _drain_stream(
                process.stderr, 4096, keep_tail=True
            )
            try:
                process.stderr.close()
            except OSError:
                pass

    def write_in() -> None:
        if process.stdin is not None:
            try:
                process.stdin.write(input_bytes)
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                try:
                    process.stdin.close()
                except (OSError, ValueError):
                    pass

    threads = [
        threading.Thread(target=write_in, daemon=True),
        threading.Thread(target=read_out, daemon=True),
        threading.Thread(target=read_err, daemon=True),
    ]
    for thread in threads:
        thread.start()
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=2.0)
        except (subprocess.TimeoutExpired, OSError):
            pass
        raise LocalTTSError("local speech command took too long") from exc
    for thread in threads:
        thread.join(timeout=2.0)
    stdout = results.get("stdout", (b"", 0))[0]
    stderr = results.get("stderr", (b"", 0))[0]
    return returncode, stdout, stderr, overflow.is_set()


def _run_command(
    spoken: str,
    *,
    template: str,
    voice: str,
    out_path: Optional[Path],
    timeout: float,
    runner: Optional[Callable[..., Any]],
) -> bytes:
    with tempfile.TemporaryDirectory(prefix="offgrid-tts-cmd-") as tmp:
        produced = Path(tmp) / "reply.wav"
        template_has_out = "{out}" in template
        argv = _command_parts(
            template, out_path=str(produced) if template_has_out else "", voice=voice
        )
        env = os.environ.copy()
        env["OFFGRID_TTS_VOICE"] = (voice or "").strip()
        seconds = max(1.0, float(timeout))
        kwargs = {
            "input": spoken.encode("utf-8"),
            "capture_output": True,
            "timeout": seconds,
            "env": env,
            "check": False,
        }
        try:
            if runner is None:
                returncode, stdout, stderr, too_large = _run_bounded_subprocess(
                    argv, kwargs["input"], seconds, env
                )
            else:
                completed = runner(argv, shell=False, **kwargs)
                returncode = int(completed.returncode)
                stdout = completed.stdout or b""
                stderr = completed.stderr or b""
                if isinstance(stdout, str):
                    stdout = stdout.encode("utf-8", errors="replace")
                if isinstance(stderr, str):
                    stderr = stderr.encode("utf-8", errors="replace")
                too_large = False
        except FileNotFoundError as exc:
            raise LocalTTSError("local speech command not found: %s" % argv[0]) from exc
        except subprocess.TimeoutExpired as exc:
            raise LocalTTSError("local speech command took too long") from exc
        except OSError as exc:
            raise LocalTTSError("local speech command could not run: %s" % exc) from exc
        if too_large:
            raise LocalTTSError("local speech command returned too much audio")
        if returncode != 0:
            lines = stderr.decode("utf-8", errors="replace").strip().splitlines()
            reason = lines[-1][:300] if lines else "exit code %d" % returncode
            raise LocalTTSError("local speech command failed: %s" % reason)
        if template_has_out:
            if not produced.is_file() or is_link_like(produced):
                raise LocalTTSError("local speech command did not write the WAV file")
            size = produced.stat().st_size
            if size < 44 or size > MAX_AUDIO_BYTES:
                raise LocalTTSError("local speech command returned an invalid WAV file")
            data = produced.read_bytes()
        else:
            data = stdout or b""
            if len(data) > MAX_AUDIO_BYTES:
                raise LocalTTSError("local speech command returned too much audio")
    if not _is_wav(data):
        raise LocalTTSError("local speech command did not return a valid WAV file")
    return data


_sherpa_lock = threading.Lock()
_sherpa_cache: Dict[Tuple[str, str, str, str], Any] = {}


def _load_sherpa_tts(paths: Dict[str, str]) -> Any:
    key = (
        paths["model"],
        paths["tokens"],
        paths.get("lexicon", ""),
        paths.get("data_dir", ""),
    )
    with _sherpa_lock:
        cached = _sherpa_cache.get(key)
        if cached is not None:
            return cached
    import sherpa_onnx

    vits_kwargs: Dict[str, str] = {
        "model": paths["model"],
        "tokens": paths["tokens"],
    }
    if paths.get("lexicon"):
        vits_kwargs["lexicon"] = paths["lexicon"]
    if paths.get("data_dir"):
        vits_kwargs["data_dir"] = paths["data_dir"]
    try:
        vits = sherpa_onnx.OfflineTtsVitsModelConfig(**vits_kwargs)
    except TypeError:
        # Older wheels do not know the lexicon argument; they use data_dir.
        vits_kwargs.pop("lexicon", None)
        vits = sherpa_onnx.OfflineTtsVitsModelConfig(**vits_kwargs)
    model_config = sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=2)
    config = sherpa_onnx.OfflineTtsConfig(model=model_config)
    validate = getattr(config, "validate", None)
    if callable(validate) and not validate():
        raise LocalTTSError("the local speech model configuration is not valid")
    tts = sherpa_onnx.OfflineTts(config)
    with _sherpa_lock:
        _sherpa_cache[key] = tts
    return tts


def _synthesize_sherpa(spoken: str, model_dir: Any, lang: str = "en") -> bytes:
    code = normalize_tts_lang(lang)
    setup_flag = "--tts-model-es" if code == "es" else "--tts-model"
    paths = model_paths(model_dir, code)
    if paths is None:
        raise LocalTTSError(
            f"local speech model is missing; run sh scripts/termux_voice_setup.sh {setup_flag}"
        )
    if not paths.get("lexicon") and not paths.get("data_dir"):
        raise LocalTTSError(
            "local speech model needs lexicon-en-us.txt or espeak-ng-data; "
            f"run sh scripts/termux_voice_setup.sh {setup_flag}"
        )
    try:
        tts = _load_sherpa_tts(paths)
    except LocalTTSError:
        raise
    except Exception as exc:
        raise LocalTTSError("local speech model could not load: %s" % exc) from exc
    try:
        try:
            audio = tts.generate(spoken, sid=0, speed=1.0)
        except TypeError:
            audio = tts.generate(spoken)
    except Exception as exc:
        raise LocalTTSError("local speech could not make audio: %s" % exc) from exc
    samples = getattr(audio, "samples", None)
    rate = getattr(audio, "sample_rate", None)
    if samples is None or not rate:
        raise LocalTTSError("local speech model returned no audio")
    return _pcm_wav(samples, int(rate))


def _write_atomic(out_path: Any, data: bytes) -> Path:
    target = Path(out_path).expanduser()
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".offgrid-tts-", suffix=".wav", dir=str(parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target


def synthesize_wav(
    text: Any,
    out_path: Any = None,
    *,
    voice: str = "",
    mock: bool = False,
    command: Optional[str] = None,
    model_dir: Any = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    runner: Optional[Callable[..., Any]] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
    lang: str = "en",
) -> bytes:
    """Make mono WAV speech locally and return its bytes.

    ``out_path`` writes the same bytes atomically.  The command engine receives
    cleaned text on stdin and never in its command line.  ``{out}`` in the
    command template receives a temporary WAV path; without it, stdout must be
    a WAV file.  ``lang`` selects the English or Spanish voice folder.
    """
    code = normalize_tts_lang(lang)
    if model_dir is None or not str(model_dir).strip():
        model_dir = default_model_dir(code)
    spoken = _validate_text(text)
    if _engine_mock_requested(mock):
        data = _mock_wav(spoken)
    else:
        template = _configured_command(command)
        if template:
            target = Path(out_path).expanduser() if out_path is not None else None
            if template and "{out}" not in template and which is not None:
                parts = _command_parts(template)
                if not which(parts[0]):
                    raise LocalTTSError(
                        "local speech command executable not found: %s" % parts[0]
                    )
            data = _run_command(
                spoken,
                template=template,
                voice=voice,
                out_path=target,
                timeout=timeout,
                runner=runner,
            )
        else:
            status = tts_health(model_dir, command=None, which=which, lang=code)
            if not status.get("ok"):
                raise LocalTTSError(
                    str(status.get("detail") or "local speech is not configured")
                )
            data = _synthesize_sherpa(spoken, model_dir, code)
    if out_path is not None:
        _write_atomic(out_path, data)
    return data


# ---------------------------------------------------------------------------
# Checked model downloads
# ---------------------------------------------------------------------------


def _default_fetch(url: str, destination: Path, max_bytes: int) -> None:
    if not str(url).startswith("https://"):
        raise LocalTTSError("refusing to download a speech model over a non-HTTPS URL")
    request = urllib.request.Request(
        str(url), headers={"User-Agent": "OffGrid-local-tts/1.0"}
    )
    baseline = destination.stat().st_size if destination.exists() else 0
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            length = response.headers.get("Content-Length")
            if length:
                try:
                    total = int(length)
                except ValueError:
                    total = 0
                if total and baseline + total > max_bytes:
                    raise LocalTTSError("speech model download is too large")
            with open(destination, "ab") as handle:
                written = baseline
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise LocalTTSError("speech model download is too large")
                    handle.write(chunk)
    except LocalTTSError:
        raise
    except Exception as exc:
        raise LocalTTSError("could not download speech model: %s" % exc) from exc


def download_verified(
    url: str,
    destination: Any,
    expected_sha256: Any,
    *,
    fetch: Optional[Callable[[str, Path, int], None]] = None,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> Path:
    """Download *url* to *destination* only after checking the SHA-256 pin."""
    pin = normalize_sha256(expected_sha256)
    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".offgrid-download-", suffix=".part", dir=str(target.parent)
    )
    os.close(descriptor)
    temporary_path = Path(temporary)
    try:
        # The fetch callback may append; start from an empty file.
        temporary_path.write_bytes(b"")
        downloader = fetch or _default_fetch
        downloader(str(url), temporary_path, int(max_bytes))
        actual = sha256_file(temporary_path)
        if actual != pin:
            raise LocalTTSError(
                "speech model checksum mismatch: expected %s, got %s" % (pin, actual)
            )
        try:
            os.chmod(temporary_path, 0o600)
        except OSError:
            pass
        os.replace(temporary_path, target)
    except BaseException:
        try:
            temporary_path.unlink()
        except OSError:
            pass
        raise
    return target


def safe_extract_archive(archive_path: Any, destination: Any) -> Path:
    """Extract a tar archive after refusing links, devices, and path escapes."""
    source = Path(archive_path).expanduser()
    target = Path(destination).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    root = target.resolve()
    try:
        with tarfile.open(source, "r:*") as archive:
            members = archive.getmembers()
            if len(members) > MAX_ARCHIVE_MEMBERS:
                raise LocalTTSError("speech model archive has too many files")
            total = 0
            for member in members:
                name = member.name.replace("\\", "/")
                if not name or name.startswith("/") or name.startswith("~"):
                    raise LocalTTSError("speech model archive has an unsafe path")
                parts = [part for part in name.split("/") if part not in ("", ".")]
                if any(part == ".." for part in parts):
                    raise LocalTTSError("speech model archive has an unsafe path")
                if member.issym() or member.islnk() or member.ischr() or member.isblk() or member.isfifo():
                    raise LocalTTSError("speech model archive contains a link or device")
                candidate = (target / "/".join(parts)).resolve()
                if candidate != root and root not in candidate.parents:
                    raise LocalTTSError("speech model archive has an unsafe path")
                total += int(member.size or 0)
                if total > MAX_DOWNLOAD_BYTES:
                    raise LocalTTSError("speech model archive is too large")
            for member in members:
                name = member.name.replace("\\", "/")
                parts = [part for part in name.split("/") if part not in ("", ".")]
                if not parts:
                    continue
                destination_path = target.joinpath(*parts)
                if member.isdir():
                    destination_path.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    continue
                destination_path.parent.mkdir(parents=True, exist_ok=True)
                source_file = archive.extractfile(member)
                if source_file is None:
                    raise LocalTTSError("speech model archive could not be read")
                with source_file, open(destination_path, "wb") as output:
                    shutil.copyfileobj(source_file, output, length=1024 * 1024)
                try:
                    os.chmod(destination_path, 0o600)
                except OSError:
                    pass
    except tarfile.TarError as exc:
        raise LocalTTSError("speech model archive is not readable: %s" % exc) from exc
    return target


def install_model(
    model_id: str = DEFAULT_MODEL_ID,
    dest_dir: Any = None,
    *,
    archive_path: Any = None,
    lexicon_path: Any = None,
    fetch: Optional[Callable[[str, Path, int], None]] = None,
) -> Dict[str, Any]:
    """Install a pinned model archive and lexicon into a private folder."""
    model = catalog(model_id)
    root = Path(dest_dir or default_model_dir()).expanduser()
    if is_link_like(root):
        raise LocalTTSError("the local speech model folder is a link or junction; remove it")
    if root.exists() and not root.is_dir():
        raise LocalTTSError("the local speech model path is not a folder")
    parent = root.parent
    if any(part.name == ".offgrid" for part in (parent, *parent.parents)):
        ensure_private_dir(parent)
    else:
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    pin = normalize_sha256(model.archive_sha256)
    has_lexicon = bool(model.lexicon_url and model.lexicon_file and model.lexicon_sha256)
    lexicon_pin = normalize_sha256(model.lexicon_sha256) if has_lexicon else ""
    with tempfile.TemporaryDirectory(prefix="offgrid-tts-install-") as tmp:
        work = Path(tmp)
        archive = Path(archive_path).expanduser() if archive_path else work / "model.tar.bz2"
        if archive_path:
            verify_sha256(archive, pin)
        else:
            download_verified(
                model.archive_url,
                archive,
                pin,
                fetch=fetch,
                max_bytes=max(model.archive_size * 2, MAX_DOWNLOAD_BYTES),
            )
        extracted = safe_extract_archive(archive, work / "extracted")
        candidates = sorted(
            path for path in extracted.rglob("*.onnx") if path.is_file()
        )
        if not candidates:
            raise LocalTTSError("speech model archive has no .onnx model file")
        source_model = next(
            (path for path in candidates if path.name == model.model_file),
            candidates[0],
        )
        source_dir = source_model.parent
        tokens = source_dir / "tokens.txt"
        if not tokens.is_file():
            raise LocalTTSError("speech model archive has no tokens.txt")
        lexicon: Optional[Path] = None
        if has_lexicon:
            if lexicon_path:
                lexicon = Path(lexicon_path).expanduser()
                verify_sha256(lexicon, lexicon_pin)
            else:
                lexicon = work / (model.lexicon_file or "lexicon.txt")
                download_verified(
                    model.lexicon_url,
                    lexicon,
                    lexicon_pin,
                    fetch=fetch,
                    max_bytes=max(model.lexicon_size * 2, MAX_DOWNLOAD_BYTES),
                )
        staging = Path(
            tempfile.mkdtemp(prefix=".%s.install-" % root.name, dir=str(root.parent))
        )
        try:
            ensure_private_dir(staging)
            try:
                os.chmod(staging, 0o700)
            except OSError:
                pass
            files = [
                (source_model, staging / model.model_file),
                (tokens, staging / model.tokens_file),
            ]
            if lexicon is not None and model.lexicon_file:
                files.append((lexicon, staging / model.lexicon_file))
                # A shipped lexicon inside the archive is not required; the
                # model's data folder is what the Spanish voice needs.
            for extra in sorted(source_dir.glob("*.onnx.json")) + sorted(source_dir.glob("MODEL_CARD")):
                if extra.is_file():
                    files.append((extra, staging / extra.name))
            for source_file, target_file in files:
                shutil.copyfile(source_file, target_file)
                try:
                    os.chmod(target_file, 0o600)
                except OSError:
                    pass
            source_data = source_dir / model.data_dir
            target_data = staging / model.data_dir
            if source_data.is_dir():
                if is_link_like(target_data) or target_data.is_file():
                    raise LocalTTSError("the speech model data folder is not a directory")
                shutil.copytree(source_data, target_data)
                for folder, dirs, names in os.walk(target_data):
                    del dirs
                    try:
                        os.chmod(folder, 0o700)
                    except OSError:
                        pass
                    for name in names:
                        try:
                            os.chmod(os.path.join(folder, name), 0o600)
                        except OSError:
                            pass
            write_private_text(
                staging / "model.json",
                json.dumps(
                    {
                        "id": model.id,
                        "lang": model.lang,
                        "archive_sha256": pin,
                        "lexicon_sha256": lexicon_pin,
                        "license": model.license,
                    },
                    indent=2,
                )
                + "\n",
            )
            if root.exists():
                backup = Path(
                    tempfile.mkdtemp(prefix=".%s.backup-" % root.name, dir=str(root.parent))
                )
                backup.rmdir()
                os.replace(root, backup)
                try:
                    os.replace(staging, root)
                except BaseException:
                    os.replace(backup, root)
                    raise
                shutil.rmtree(backup, ignore_errors=True)
            else:
                os.replace(staging, root)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    status = tts_health(root)
    return {
        "ok": bool(status.get("ok")),
        "installed": True,
        "model_id": model.id,
        "model_dir": str(root),
        "health": status,
    }


__all__ = [
    "DEFAULT_MODEL_ID",
    "MAX_TTS_CHARS",
    "MAX_TTS_INPUT_CHARS",
    "MODEL_IDS_BY_LANG",
    "LocalTTSError",
    "TTS_MODELS",
    "TTSModel",
    "catalog",
    "default_model_dir",
    "download_verified",
    "install_model",
    "model_id_for_lang",
    "model_paths",
    "normalize_sha256",
    "normalize_tts_lang",
    "safe_extract_archive",
    "sha256_file",
    "synthesize_wav",
    "tts_health",
    "verify_sha256",
]
