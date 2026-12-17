"""Small, dependency-free crypto for the OffGrid hub (Python stdlib only).

The hub must work with no third-party packages, so this module carries compact
implementations of four standard primitives:

- Ed25519 signatures (RFC 8032): proves an envelope came from the holder of a
  node's signing key;
- X25519 key agreement (RFC 7748): turns two nodes' keys into a shared secret;
- ChaCha20-Poly1305 authenticated encryption (RFC 8439): hides and protects
  message payloads;
- HKDF-SHA256 (RFC 5869): derives keys from a shared secret.

Every function here is checked against the official RFC test vectors in
``tests/test_meshcrypto.py``. The code is pure Python and is NOT written to be
constant-time against an attacker who can measure fine-grained timings on the
same machine. It is meant to protect mesh messages in transit and at rest from
other nodes and from network observers, not to replace a hardware keystore.

Key formats: raw bytes are 32 bytes for private keys/seeds/public keys and
64 bytes for signatures. On the wire they travel as unpadded base64url text.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
from typing import Any, Dict, Optional

_B64_ALPHABET = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
)
# Envelopes are capped at 1 MiB of JSON in the hub; a sealed 768 KiB lesson
# payload encodes past this comfortably while staying far below the cap.
MAX_B64_CHARS = 2 * 1024 * 1024


class CryptoError(Exception):
    """A key, signature or ciphertext was malformed or failed verification."""


# ---------------------------------------------------------------------------
# encoding helpers
# ---------------------------------------------------------------------------
def b64e(data: bytes) -> str:
    """Unpadded base64url text."""
    return base64.urlsafe_b64encode(bytes(data)).decode("ascii").rstrip("=")


def b64d(text: str) -> bytes:
    """Strict unpadded base64url decoding (rejects any other character)."""
    if not isinstance(text, str):
        raise CryptoError("expected base64url text")
    if not text or len(text) > MAX_B64_CHARS or any(ch not in _B64_ALPHABET for ch in text):
        raise CryptoError("invalid base64url text")
    if len(text) % 4 == 1:
        raise CryptoError("invalid base64url length")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except Exception:
        raise CryptoError("invalid base64url text") from None


def canonical_bytes(value: Any) -> bytes:
    """Deterministic JSON bytes used for signing and as associated data."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def derive_node_id(sign_pub: bytes) -> str:
    """A node id is a fingerprint of its Ed25519 public key (96 bits)."""
    if len(sign_pub) != 32:
        raise CryptoError("public key must be 32 bytes")
    return hashlib.sha256(b"offgrid-hub-node-v2|" + sign_pub).hexdigest()[:24]


# ---------------------------------------------------------------------------
# HKDF-SHA256 (RFC 5869)
# ---------------------------------------------------------------------------
def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    if length < 1 or length > 255 * 32:
        raise CryptoError("invalid HKDF length")
    prk = hmac.new(salt or b"\x00" * 32, ikm, hashlib.sha256).digest()
    output = b""
    block = b""
    counter = 1
    while len(output) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        output += block
        counter += 1
    return output[:length]


# ---------------------------------------------------------------------------
# ChaCha20-Poly1305 (RFC 8439)
# ---------------------------------------------------------------------------
def _rotl(value: int, shift: int) -> int:
    return ((value << shift) & 0xFFFFFFFF) | (value >> (32 - shift))


def _chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    constants = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
    state = list(constants) + list(struct.unpack("<8I", key))
    state += [counter & 0xFFFFFFFF] + list(struct.unpack("<3I", nonce))
    working = state[:]

    def quarter(a: int, b: int, c: int, d: int) -> None:
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl(working[d] ^ working[a], 16)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl(working[b] ^ working[c], 12)
        working[a] = (working[a] + working[b]) & 0xFFFFFFFF
        working[d] = _rotl(working[d] ^ working[a], 8)
        working[c] = (working[c] + working[d]) & 0xFFFFFFFF
        working[b] = _rotl(working[b] ^ working[c], 7)

    for _ in range(10):
        quarter(0, 4, 8, 12)
        quarter(1, 5, 9, 13)
        quarter(2, 6, 10, 14)
        quarter(3, 7, 11, 15)
        quarter(0, 5, 10, 15)
        quarter(1, 6, 11, 12)
        quarter(2, 7, 8, 13)
        quarter(3, 4, 9, 14)
    out = [(working[i] + state[i]) & 0xFFFFFFFF for i in range(16)]
    return struct.pack("<16I", *out)


def _chacha20_xor(key: bytes, nonce: bytes, data: bytes, counter: int = 1) -> bytes:
    out = bytearray()
    for offset in range(0, len(data), 64):
        block = _chacha20_block(key, counter, nonce)
        chunk = data[offset : offset + 64]
        out.extend(a ^ b for a, b in zip(chunk, block))
        counter += 1
    return bytes(out)


def _poly1305(key: bytes, message: bytes) -> bytes:
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    prime = (1 << 130) - 5
    acc = 0
    for offset in range(0, len(message), 16):
        block = message[offset : offset + 16]
        number = int.from_bytes(block + b"\x01", "little")
        acc = ((acc + number) * r) % prime
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(data: bytes) -> bytes:
    return b"\x00" * (-len(data) % 16)


def aead_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """ChaCha20-Poly1305: returns ciphertext followed by a 16-byte tag."""
    if len(key) != 32 or len(nonce) != 12:
        raise CryptoError("ChaCha20-Poly1305 needs a 32-byte key and 12-byte nonce")
    one_time = _chacha20_block(key, 0, nonce)[:32]
    ciphertext = _chacha20_xor(key, nonce, plaintext, counter=1)
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + len(aad).to_bytes(8, "little")
        + len(ciphertext).to_bytes(8, "little")
    )
    return ciphertext + _poly1305(one_time, mac_data)


def aead_decrypt(key: bytes, nonce: bytes, data: bytes, aad: bytes = b"") -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise CryptoError("ChaCha20-Poly1305 needs a 32-byte key and 12-byte nonce")
    if len(data) < 16:
        raise CryptoError("ciphertext is too short")
    ciphertext, tag = data[:-16], data[-16:]
    one_time = _chacha20_block(key, 0, nonce)[:32]
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + len(aad).to_bytes(8, "little")
        + len(ciphertext).to_bytes(8, "little")
    )
    expected = _poly1305(one_time, mac_data)
    if not hmac.compare_digest(tag, expected):
        raise CryptoError("message authentication failed")
    return _chacha20_xor(key, nonce, ciphertext, counter=1)


# ---------------------------------------------------------------------------
# X25519 (RFC 7748)
# ---------------------------------------------------------------------------
_P = 2**255 - 19
_A24 = 121665


def x25519(scalar: bytes, u_coordinate: bytes) -> bytes:
    """The RFC 7748 Montgomery ladder. Returns 32 raw bytes."""
    if len(scalar) != 32 or len(u_coordinate) != 32:
        raise CryptoError("X25519 needs 32-byte keys")
    k = bytearray(scalar)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    k_int = int.from_bytes(k, "little")
    u_int = int.from_bytes(u_coordinate, "little") & ((1 << 255) - 1)
    x1 = u_int
    x2, z2 = 1, 0
    x3, z3 = u_int, 1
    swap = 0
    for bit in range(254, -1, -1):
        k_t = (k_int >> bit) & 1
        swap ^= k_t
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = k_t
        a = (x2 + z2) % _P
        aa = (a * a) % _P
        b = (x2 - z2) % _P
        bb = (b * b) % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = (d * a) % _P
        cb = (c * b) % _P
        x3 = pow((da + cb) % _P, 2, _P)
        z3 = (x1 * pow((da - cb) % _P, 2, _P)) % _P
        x2 = (aa * bb) % _P
        z2 = (e * ((aa + _A24 * e) % _P)) % _P
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return ((x2 * pow(z2, _P - 2, _P)) % _P).to_bytes(32, "little")


def x25519_public(private_key: bytes) -> bytes:
    return x25519(private_key, bytes([9]) + b"\x00" * 31)


def x25519_shared(private_key: bytes, peer_public: bytes) -> bytes:
    shared = x25519(private_key, peer_public)
    if not any(shared):
        raise CryptoError("X25519 produced an all-zero shared secret")
    return shared


# ---------------------------------------------------------------------------
# Ed25519 (RFC 8032)
# ---------------------------------------------------------------------------
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)
_IDENTITY = (0, 1, 1, 0)


def _recover_x(y: int) -> Optional[int]:
    denom = (_D * y * y + 1) % _P
    if denom == 0:
        return None
    xx = (y * y - 1) * pow(denom, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _SQRT_M1) % _P
    if (x * x - xx) % _P != 0:
        return None
    if x % 2 != 0:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _recover_x(_BY)
if _BX is None:  # pragma: no cover - the Ed25519 base point is always valid
    raise RuntimeError("invalid Ed25519 base point")
_BASE = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)


def _point_add(p: tuple, q: tuple) -> tuple:
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(scalar: int, point: tuple) -> tuple:
    result = _IDENTITY
    addend = point
    while scalar > 0:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def _point_compress(point: tuple) -> bytes:
    x, y, z, _ = point
    zinv = pow(z, _P - 2, _P)
    x = (x * zinv) % _P
    y = (y * zinv) % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _point_decompress(data: bytes) -> Optional[tuple]:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little") & ((1 << 255) - 1)
    if y >= _P:
        return None
    sign = data[31] >> 7
    x = _recover_x(y)
    if x is None:
        return None
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def _point_equal(p: tuple, q: tuple) -> bool:
    x1, y1, z1, _ = p
    x2, y2, z2, _ = q
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


def _secret_expand(seed: bytes) -> tuple:
    if len(seed) != 32:
        raise CryptoError("Ed25519 seed must be 32 bytes")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 255) - 8
    scalar |= 1 << 254
    return scalar, digest[32:]


def ed25519_public(seed: bytes) -> bytes:
    scalar, _ = _secret_expand(seed)
    return _point_compress(_point_mul(scalar, _BASE))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    scalar, prefix = _secret_expand(seed)
    public = _point_compress(_point_mul(scalar, _BASE))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    big_r = _point_compress(_point_mul(r, _BASE))
    h = int.from_bytes(hashlib.sha512(big_r + public + message).digest(), "little") % _L
    s = (r + h * scalar) % _L
    return big_r + s.to_bytes(32, "little")


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    point_a = _point_decompress(public)
    if point_a is None:
        return False
    # Reject small-order public keys, which would allow trivial forgeries.
    if _point_equal(_point_mul(8, point_a), _IDENTITY):
        return False
    r_bytes = signature[:32]
    point_r = _point_decompress(r_bytes)
    if point_r is None:
        return False
    # Strict verification: reject non-canonical / small-order R too.
    if _point_equal(_point_mul(8, point_r), _IDENTITY):
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(r_bytes + public + message).digest(), "little") % _L
    return _point_equal(_point_mul(s, _BASE), _point_add(point_r, _point_mul(h, point_a)))


# ---------------------------------------------------------------------------
# random keys
# ---------------------------------------------------------------------------
def new_signing_seed() -> bytes:
    return secrets.token_bytes(32)


def new_box_private() -> bytes:
    return secrets.token_bytes(32)


def new_channel_key() -> bytes:
    return secrets.token_bytes(32)


# ---------------------------------------------------------------------------
# sealed payload helpers (JSON in, JSON envelope dict out)
# ---------------------------------------------------------------------------
def fine_print() -> str:
    """One-line description of the algorithms used on the wire."""
    return "ed25519 signatures; x25519 + chacha20-poly1305 for private payloads"


def _symmetric_key(box_private: bytes, peer_box_public: bytes) -> bytes:
    shared = x25519_shared(box_private, peer_box_public)
    return hkdf_sha256(shared, b"offgrid-hub-box-v2", b"x25519-chacha20poly1305", 32)


def seal_box(
    box_private: bytes,
    peer_box_public: bytes,
    plaintext: bytes,
    aad: bytes = b"",
) -> Dict[str, str]:
    """Encrypt to one node using static X25519 keys and a fresh nonce."""
    if len(peer_box_public) != 32 or len(box_private) != 32:
        raise CryptoError("X25519 keys must be 32 bytes")
    key = _symmetric_key(box_private, peer_box_public)
    nonce = secrets.token_bytes(12)
    ciphertext = aead_encrypt(key, nonce, plaintext, aad)
    return {
        "v": 1,
        "alg": "x25519-chacha20poly1305",
        "nonce": b64e(nonce),
        "ct": b64e(ciphertext),
    }


def open_box(
    box_private: bytes,
    peer_box_public: bytes,
    sealed: Dict[str, Any],
    aad: bytes = b"",
) -> bytes:
    if not isinstance(sealed, dict) or sealed.get("alg") != "x25519-chacha20poly1305":
        raise CryptoError("unsupported box format")
    if sealed.get("v") != 1:
        raise CryptoError("unsupported box version")
    nonce = b64d(sealed.get("nonce"))
    data = b64d(sealed.get("ct"))
    if len(nonce) != 12:
        raise CryptoError("invalid nonce")
    try:
        key = _symmetric_key(box_private, peer_box_public)
    except CryptoError:
        raise
    return aead_decrypt(key, nonce, data, aad)


def seal_sym(key: bytes, plaintext: bytes, aad: bytes = b"") -> Dict[str, str]:
    """Encrypt with a shared channel key and a fresh nonce."""
    if len(key) != 32:
        raise CryptoError("channel key must be 32 bytes")
    nonce = secrets.token_bytes(12)
    ciphertext = aead_encrypt(key, nonce, plaintext, aad)
    return {
        "v": 1,
        "alg": "chacha20poly1305",
        "nonce": b64e(nonce),
        "ct": b64e(ciphertext),
    }


def open_sym(key: bytes, sealed: Dict[str, Any], aad: bytes = b"") -> bytes:
    if not isinstance(sealed, dict) or sealed.get("alg") != "chacha20poly1305":
        raise CryptoError("unsupported sealed format")
    if sealed.get("v") != 1:
        raise CryptoError("unsupported sealed version")
    nonce = b64d(sealed.get("nonce"))
    data = b64d(sealed.get("ct"))
    if len(nonce) != 12:
        raise CryptoError("invalid nonce")
    return aead_decrypt(key, nonce, data, aad)
