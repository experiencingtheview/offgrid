#!/usr/bin/env python3
"""Loopback speech and wake-word bridge for OffGrid Studio on Termux.

The browser sends one 16 kHz mono WAV file for local speech-to-text, raw
16 kHz PCM chunks while listening for a local wake word, or a reply text for
local speech-to-text-to-speech. The models run in sherpa-onnx on the phone.
The helper binds to loopback only and never sends audio or text off the phone.
Run with --mock for UI work and tests.
"""

import argparse
import array
import importlib.util
import io
import json
import os
import re
import secrets
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid import local_tts  # noqa: E402

DEFAULT_PORT = 8100
MAX_BODY_BYTES = 25 * 1024 * 1024
MAX_TTS_BODY_BYTES = 64 * 1024
MAX_DRAIN_BYTES = 256 * 1024
SAMPLE_RATE = 16000
MOCK_TEXT = "what is two plus two"
MOCK_KEYWORD = "hey offgrid"
WAKE_IDLE_SECONDS = 30
MAX_WAKE_SESSIONS = 4

_recognizer = None
_recognizer_paths = None
_recognizer_lock = threading.Lock()

_wake_spotter = None
_wake_spotter_key = None
_wake_spotter_lock = threading.Lock()
_wake_sessions = {}
_wake_sessions_lock = threading.Lock()


def default_wake_dir():
    return str(Path.home() / ".offgrid" / "voice" / "wake")


def model_paths(model_dir):
    root = Path(model_dir).expanduser()
    if not root.is_dir():
        return None

    def first(*patterns):
        for pattern in patterns:
            matches = sorted(path for path in root.glob(pattern) if path.is_file())
            if matches:
                return matches[0]
        return None

    tokens = first("tokens.txt")
    encoder = first("encoder*.onnx")
    decoder = first("decoder*.onnx")
    joiner = first("joiner*.onnx")
    if not all((tokens, encoder, decoder, joiner)):
        return None
    return {
        "tokens": str(tokens),
        "encoder": str(encoder),
        "decoder": str(decoder),
        "joiner": str(joiner),
    }


def wake_health(model_dir, keywords_file, mock=False):
    if mock:
        return {
            "ok": True,
            "backend": "mock",
            "detail": "returns a fixed wake word; no model is loaded",
        }
    paths = model_paths(model_dir)
    if paths is None:
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": (
                "wake model files are missing; run "
                "termux_voice_setup.sh --wake-model or set "
                "OFFGRID_WAKE_MODEL_DIR"
            ),
            "model_dir": str(Path(model_dir).expanduser()),
        }
    if not Path(keywords_file).expanduser().is_file():
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": "keywords.txt is missing; run termux_voice_setup.sh --wake-model",
            "keywords": str(Path(keywords_file).expanduser()),
        }
    if importlib.util.find_spec("sherpa_onnx") is None:
        return {
            "ok": False,
            "backend": "unconfigured",
            "detail": "sherpa-onnx is not installed; run termux_voice_setup.sh --install",
            "model_dir": str(Path(model_dir).expanduser()),
        }
    return {
        "ok": True,
        "backend": "sherpa-onnx",
        "model_dir": str(Path(model_dir).expanduser()),
        "keywords": str(Path(keywords_file).expanduser()),
    }


def health(
    model_dir,
    mock=False,
    wake_model_dir=None,
    wake_keywords=None,
    tts_model_dir=None,
    tts_command=None,
    tts_mock=None,
    tts_model_dir_es=None,
):
    if mock:
        status = {
            "ok": True,
            "backend": "mock",
            "detail": "returns a fixed transcript; no model is loaded",
        }
    else:
        paths = model_paths(model_dir)
        if paths is None:
            status = {
                "ok": False,
                "backend": "unconfigured",
                "detail": (
                    "model files are missing; set OFFGRID_VOICE_MODEL_DIR to a "
                    "folder with tokens.txt, encoder*.onnx, decoder*.onnx and "
                    "joiner*.onnx"
                ),
                "model_dir": str(Path(model_dir).expanduser()),
            }
        elif importlib.util.find_spec("sherpa_onnx") is None:
            status = {
                "ok": False,
                "backend": "unconfigured",
                "detail": "sherpa-onnx is not installed; run termux_voice_setup.sh --install",
                "model_dir": str(Path(model_dir).expanduser()),
            }
        else:
            status = {
                "ok": True,
                "backend": "sherpa-onnx",
                "model_dir": str(Path(model_dir).expanduser()),
            }
    wake_model_dir = wake_model_dir or default_wake_dir()
    wake_keywords = wake_keywords or str(Path(wake_model_dir) / "keywords.txt")
    status["wake"] = wake_health(wake_model_dir, wake_keywords, mock)
    status["tts"] = local_tts.tts_health(
        tts_model_dir,
        mock=mock if tts_mock is None else bool(tts_mock),
        command=tts_command,
    )
    status["tts_es"] = local_tts.tts_health(
        tts_model_dir_es,
        mock=mock if tts_mock is None else bool(tts_mock),
        command=tts_command,
        lang="es",
    )
    return status


def load_recognizer(paths):
    global _recognizer, _recognizer_paths
    if _recognizer is not None and _recognizer_paths == paths:
        return _recognizer
    import sherpa_onnx

    with _recognizer_lock:
        if _recognizer is None or _recognizer_paths != paths:
            _recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
                tokens=paths["tokens"],
                encoder=paths["encoder"],
                decoder=paths["decoder"],
                joiner=paths["joiner"],
                num_threads=2,
                decoding_method="greedy_search",
            )
            _recognizer_paths = paths
    return _recognizer


def load_spotter(paths, keywords_file):
    global _wake_spotter, _wake_spotter_key
    key = (
        paths["tokens"],
        paths["encoder"],
        paths["decoder"],
        paths["joiner"],
        str(keywords_file),
    )
    if _wake_spotter is not None and _wake_spotter_key == key:
        return _wake_spotter
    import sherpa_onnx

    with _wake_spotter_lock:
        if _wake_spotter is None or _wake_spotter_key != key:
            _wake_spotter = sherpa_onnx.KeywordSpotter(
                tokens=paths["tokens"],
                encoder=paths["encoder"],
                decoder=paths["decoder"],
                joiner=paths["joiner"],
                keywords_file=str(keywords_file),
                num_threads=2,
                keywords_score=1.0,
                keywords_threshold=0.25,
                num_trailing_blanks=1,
                provider="cpu",
            )
            _wake_spotter_key = key
    return _wake_spotter


def wav_samples(data):
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            channels = source.getnchannels()
            width = source.getsampwidth()
            rate = source.getframerate()
            frames = source.readframes(source.getnframes())
    except (EOFError, wave.Error) as error:
        raise ValueError("the request body is not a readable WAV file") from error
    if channels != 1:
        raise ValueError("expected one audio channel")
    if width != 2:
        raise ValueError("expected 16-bit samples")
    if rate != SAMPLE_RATE:
        raise ValueError("expected %d Hz audio" % SAMPLE_RATE)
    samples = array.array("h")
    samples.frombytes(frames)
    if sys.byteorder == "big":
        samples.byteswap()
    return [value / 32768.0 for value in samples]


def pcm_samples(data):
    if not data:
        raise ValueError("empty audio chunk")
    if len(data) % 2:
        raise ValueError("expected 16-bit PCM samples")
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder == "big":
        samples.byteswap()
    return [value / 32768.0 for value in samples]


def transcribe(data, model_dir):
    paths = model_paths(model_dir)
    if paths is None:
        raise RuntimeError("local speech model is not configured")
    samples = wav_samples(data)
    if not samples:
        raise ValueError("the recording is empty")
    recognizer = load_recognizer(paths)
    with _recognizer_lock:
        stream = recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples)
        recognizer.decode_stream(stream)
        return stream.result.text.strip()


def _expire_wake_sessions(now):
    with _wake_sessions_lock:
        expired = [
            session_id
            for session_id, session in _wake_sessions.items()
            if now - session["last"] > WAKE_IDLE_SECONDS
        ]
        for session_id in expired:
            _wake_sessions.pop(session_id, None)
    return expired


def wake_start(model_dir, keywords_file, mock=False):
    _expire_wake_sessions(time.monotonic())
    session_id = secrets.token_urlsafe(12)
    if mock:
        session = {"mock": True, "last": time.monotonic()}
        backend = "mock"
    else:
        paths = model_paths(model_dir)
        if paths is None:
            raise RuntimeError("local wake model is not configured")
        keywords = Path(keywords_file).expanduser()
        if not keywords.is_file():
            raise RuntimeError("wake keywords file is missing: %s" % keywords)
        spotter = load_spotter(paths, keywords)
        session = {
            "mock": False,
            "stream": spotter.create_stream(),
            "last": time.monotonic(),
        }
        backend = "sherpa-onnx"
    with _wake_sessions_lock:
        while len(_wake_sessions) >= MAX_WAKE_SESSIONS:
            _wake_sessions.pop(next(iter(_wake_sessions)), None)
        _wake_sessions[session_id] = session
    return session_id, backend


def wake_chunk(session_id, data, model_dir, keywords_file):
    with _wake_sessions_lock:
        session = _wake_sessions.get(session_id)
    if session is None:
        raise KeyError(session_id)
    if session.get("mock"):
        with _wake_sessions_lock:
            _wake_sessions.pop(session_id, None)
        return MOCK_KEYWORD
    samples = pcm_samples(data)
    if not samples:
        raise ValueError("empty audio chunk")
    paths = model_paths(model_dir)
    if paths is None:
        raise RuntimeError("local wake model is not configured")
    spotter = load_spotter(paths, Path(keywords_file).expanduser())
    keyword = ""
    with _wake_spotter_lock:
        stream = session["stream"]
        stream.accept_waveform(SAMPLE_RATE, samples)
        while spotter.is_ready(stream):
            spotter.decode_stream(stream)
            result = spotter.get_result(stream)
            if result:
                keyword = result
                spotter.reset_stream(stream)
                break
    session["last"] = time.monotonic()
    if keyword:
        with _wake_sessions_lock:
            _wake_sessions.pop(session_id, None)
    return keyword


def wake_end(session_id):
    with _wake_sessions_lock:
        _wake_sessions.pop(session_id, None)


def tokenize_phrase(tokens_file, phrase):
    """Turn a short phrase into keyword-spotter tokens from tokens.txt.

    The small English model uses uppercase word pieces, with a leading
    ``▁`` on the first piece of each word. Longest-match segmentation gives the
    same pieces as the model's own keywords for the default salutation.
    """
    path = Path(tokens_file).expanduser()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError("cannot read tokens file: %s" % path) from error
    pieces = []
    for line in lines:
        token = line.split()[0] if line.split() else ""
        if not token or token.startswith("<") or token == "▁":
            continue
        pieces.append(token)
    pieces = sorted(set(pieces), key=lambda token: (len(token), token), reverse=True)
    words = re.split(r"\s+", phrase.strip().upper())
    if not words or not words[0]:
        raise ValueError("the wake phrase is empty")
    output = []
    for word in words:
        position = 0
        first = True
        while position < len(word):
            found = None
            for token in pieces:
                starts_word = token.startswith("▁")
                if first != starts_word:
                    continue
                text = token[1:] if starts_word else token
                if text and word.startswith(text, position):
                    found = (token, text)
                    break
            if found is None:
                raise ValueError(
                    "cannot build %r from %s; add the phrase to keywords.txt "
                    "with the model's text2token tool" % (phrase, path)
                )
            output.append(found[0])
            position += len(found[1])
            first = False
    return " ".join(output)


def write_wake_keywords(tokens_file, phrase, output_file):
    line = tokenize_phrase(tokens_file, phrase)
    output = Path(output_file).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(line + "\n", encoding="utf-8")
    try:
        output.chmod(0o600)
    except OSError:
        pass
    return line


class VoiceHandler(BaseHTTPRequestHandler):
    server_version = "OffGridVoice/1.1"

    def _allowed_origin(self):
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        host = (parsed.hostname or "").lower()
        return parsed.scheme in ("http", "https") and host in (
            "127.0.0.1",
            "localhost",
            "::1",
        )

    def _reject_bad_origin(self):
        if self._allowed_origin():
            return False
        self._json(403, {"error": "origin not allowed"})
        return True

    def _send_cors(self):
        origin = (self.headers.get("Origin") or "").strip()
        if origin and self._allowed_origin():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Offgrid-Wake")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors()
        self.end_headers()
        self.wfile.write(body)

    def _wav(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors()
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        if self._reject_bad_origin():
            return
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def _discard_body(self, length):
        """Read a small rejected body so closing the socket stays graceful."""
        remaining = min(max(int(length), 0), MAX_DRAIN_BYTES)
        if remaining <= 0:
            return
        try:
            self.connection.settimeout(1.0)
        except OSError:
            pass
        while remaining > 0:
            try:
                chunk = self.rfile.read(min(65536, remaining))
            except OSError:
                break
            if not chunk:
                break
            remaining -= len(chunk)

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "invalid Content-Length"})
            return None
        if length < 1:
            self._json(400, {"error": "empty request body"})
            return None
        if length > MAX_BODY_BYTES:
            self._discard_body(length)
            self._json(413, {"error": "recording is too large"})
            return None
        return self.rfile.read(length)

    def _wake_id(self):
        return (self.headers.get("X-Offgrid-Wake") or "").strip()

    def do_GET(self):
        if self._reject_bad_origin():
            return
        path = urlsplit(self.path).path
        if path == "/health":
            self._json(
                200,
                health(
                    self.server.model_dir,
                    self.server.mock,
                    self.server.wake_model_dir,
                    self.server.wake_keywords,
                    self.server.tts_model_dir,
                    self.server.tts_command,
                ),
            )
            return
        if path == "/":
            self._json(
                200,
                {
                    "name": "OffGrid local voice",
                    "endpoints": [
                        "/health",
                        "/transcribe",
                        "/tts",
                        "/wake/start",
                        "/wake/chunk",
                        "/wake/end",
                    ],
                },
            )
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self._reject_bad_origin():
            return
        path = urlsplit(self.path).path
        if path == "/wake/start":
            if not self.server.mock:
                status = wake_health(
                    self.server.wake_model_dir,
                    self.server.wake_keywords,
                    False,
                )
                if not status["ok"]:
                    self._json(503, status)
                    return
            try:
                session_id, backend = wake_start(
                    self.server.wake_model_dir,
                    self.server.wake_keywords,
                    self.server.mock,
                )
            except Exception as error:
                self._json(503, {"error": "local wake failed to start", "detail": str(error)})
                return
            self._json(200, {"id": session_id, "backend": backend})
            return

        if path == "/wake/end":
            session_id = self._wake_id()
            if not session_id:
                self._json(400, {"error": "missing X-Offgrid-Wake session"})
                return
            wake_end(session_id)
            self._json(200, {"ok": True})
            return

        if path == "/tts":
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "invalid Content-Length"})
                return
            if length < 1:
                self._json(400, {"error": "empty request body"})
                return
            if length > MAX_TTS_BODY_BYTES:
                self._discard_body(length)
                self._json(413, {"error": "speech text request is too large"})
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._json(400, {"error": "expected a JSON object with text"})
                return
            if not isinstance(payload, dict):
                self._json(400, {"error": "expected a JSON object with text"})
                return
            text = payload.get("text")
            if not isinstance(text, str):
                self._json(400, {"error": "text must be a string"})
                return
            if len(text) > local_tts.MAX_TTS_INPUT_CHARS:
                self._json(
                    400,
                    {
                        "error": "text is too long for local speech (limit %d characters)"
                        % local_tts.MAX_TTS_INPUT_CHARS
                    },
                )
                return
            voice = payload.get("voice") if isinstance(payload.get("voice"), str) else ""
            requested_lang = payload.get("lang") or payload.get("language") or "en"
            try:
                lang = local_tts.normalize_tts_lang(requested_lang)
            except local_tts.LocalTTSError as error:
                self._json(400, {"error": str(error), "detail": str(error)})
                return
            voice_dir = (
                self.server.tts_model_dir_es if lang == "es" else self.server.tts_model_dir
            )
            try:
                audio = local_tts.synthesize_wav(
                    text,
                    voice=voice,
                    mock=self.server.mock,
                    command=self.server.tts_command,
                    model_dir=voice_dir,
                    lang=lang,
                )
            except local_tts.LocalTTSError as error:
                self._json(
                    int(getattr(error, "status", 503) or 503),
                    {
                        "error": str(error),
                        "detail": str(error),
                        "tts": local_tts.tts_health(
                            voice_dir,
                            mock=self.server.mock,
                            command=self.server.tts_command,
                            lang=lang,
                        ),
                    },
                )
                return
            except Exception as error:
                self._json(
                    503,
                    {"error": "local speech failed", "detail": str(error)},
                )
                return
            self._wav(200, audio)
            return

        if path not in ("/transcribe", "/wake/chunk"):
            self._json(404, {"error": "not found"})
            return
        data = self._read_body()
        if data is None:
            return

        if path == "/wake/chunk":
            session_id = self._wake_id()
            if not session_id:
                self._json(400, {"error": "missing X-Offgrid-Wake session"})
                return
            try:
                keyword = wake_chunk(
                    session_id,
                    data,
                    self.server.wake_model_dir,
                    self.server.wake_keywords,
                )
            except KeyError:
                self._json(404, {"error": "wake session not found"})
                return
            except ValueError as error:
                self._json(400, {"error": str(error)})
                return
            except Exception as error:
                self._json(503, {"error": "local wake failed", "detail": str(error)})
                return
            self._json(
                200,
                {
                    "keyword": keyword,
                    "backend": "mock" if self.server.mock else "sherpa-onnx",
                },
            )
            return

        if self.server.mock:
            self._json(200, {"text": MOCK_TEXT, "backend": "mock"})
            return
        status = health(
            self.server.model_dir,
            False,
            self.server.wake_model_dir,
            self.server.wake_keywords,
            self.server.tts_model_dir,
            self.server.tts_command,
        )
        if not status["ok"]:
            self._json(503, status)
            return
        try:
            text = transcribe(data, self.server.model_dir)
        except ValueError as error:
            self._json(400, {"error": str(error)})
            return
        except Exception as error:
            self._json(503, {"error": "local speech failed", "detail": str(error)})
            return
        self._json(200, {"text": text, "backend": status["backend"]})

    def log_message(self, format, *args):
        return


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run a loopback local speech and wake-word helper for OffGrid Studio."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--model-dir",
        default=os.environ.get(
            "OFFGRID_VOICE_MODEL_DIR",
            str(Path.home() / ".offgrid" / "voice" / "model"),
        ),
    )
    parser.add_argument(
        "--wake-model-dir",
        default=os.environ.get("OFFGRID_WAKE_MODEL_DIR", default_wake_dir()),
    )
    parser.add_argument(
        "--wake-keywords",
        default=os.environ.get("OFFGRID_WAKE_KEYWORDS", ""),
    )
    parser.add_argument(
        "--tts-model-dir",
        default=local_tts.default_model_dir(),
        help="folder with the local reply speech model",
    )
    parser.add_argument(
        "--tts-model-dir-es",
        default=local_tts.default_model_dir("es"),
        help="folder with the optional local Spanish reply speech model",
    )
    parser.add_argument(
        "--tts-command",
        default=os.environ.get("OFFGRID_TTS_COMMAND", ""),
        help="local speech command template (text is sent on stdin; {out} gets a temp WAV path)",
    )
    parser.add_argument("--mock", action="store_true", help="fixed transcript, wake word and test tone")
    parser.add_argument("--check", action="store_true", help="print health and exit")
    parser.add_argument("--check-wake", action="store_true", help="print wake health and exit")
    parser.add_argument(
        "--check-tts", action="store_true", help="print local reply speech health and exit"
    )
    parser.add_argument(
        "--check-tts-es",
        action="store_true",
        help="print optional Spanish reply speech health and exit",
    )
    parser.add_argument(
        "--write-wake-keywords",
        metavar="PHRASE",
        help="write keywords.txt from tokens.txt for a phrase and exit",
    )
    return parser.parse_args(argv)


def wake_keywords_file(args):
    if args.wake_keywords:
        return str(Path(args.wake_keywords).expanduser())
    return str(Path(args.wake_model_dir).expanduser() / "keywords.txt")


def main(argv=None):
    args = parse_args(argv)
    keywords = wake_keywords_file(args)
    if args.write_wake_keywords:
        try:
            line = write_wake_keywords(
                Path(args.wake_model_dir).expanduser() / "tokens.txt",
                args.write_wake_keywords,
                keywords,
            )
        except (OSError, ValueError) as error:
            print("error: %s" % error, file=sys.stderr)
            return 1
        print("Wrote %s: %s" % (keywords, line))
        return 0
    if args.host not in ("127.0.0.1", "localhost"):
        print("error: the voice helper is loopback only; use 127.0.0.1", file=sys.stderr)
        return 2
    if args.check_wake:
        status = wake_health(args.wake_model_dir, keywords, args.mock)
        print(json.dumps(status, sort_keys=True))
        return 0 if status["ok"] else 1
    if args.check_tts:
        status = local_tts.tts_health(
            args.tts_model_dir, mock=args.mock, command=args.tts_command
        )
        print(json.dumps(status, sort_keys=True))
        return 0 if status["ok"] else 1
    if getattr(args, "check_tts_es", False):
        status = local_tts.tts_health(
            args.tts_model_dir_es,
            mock=args.mock,
            command=args.tts_command,
            lang="es",
        )
        print(json.dumps(status, sort_keys=True))
        return 0 if status["ok"] else 1
    if args.check:
        status = health(
            args.model_dir,
            args.mock,
            args.wake_model_dir,
            keywords,
            args.tts_model_dir,
            args.tts_command,
            tts_model_dir_es=args.tts_model_dir_es,
        )
        print(json.dumps(status, sort_keys=True))
        return 0 if status["ok"] else 1
    try:
        server = ThreadingHTTPServer((args.host, args.port), VoiceHandler)
    except OSError as error:
        print("error: cannot start the voice helper: %s" % error, file=sys.stderr)
        return 1
    server.daemon_threads = True
    server.model_dir = args.model_dir
    server.wake_model_dir = args.wake_model_dir
    server.wake_keywords = keywords
    server.tts_model_dir = args.tts_model_dir
    server.tts_model_dir_es = args.tts_model_dir_es
    server.tts_command = args.tts_command
    server.mock = args.mock
    url = "http://%s:%d" % (args.host, server.server_address[1])
    print("OffGrid local voice bridge: %s" % url, flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
