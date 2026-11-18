"""Small, dependency-free Ed25519 signatures (RFC 8032).

This implementation is deliberately kept private to OffGrid's release tooling.
It uses only the standard library so a release can be signed and an unpacked
source tree can verify it without installing a crypto package.

The arithmetic follows the RFC 8032 reference implementation.  It is not
constant-time; use it for offline release signing and public verification, not
for protecting a long-lived secret on a shared machine.
"""

from __future__ import annotations

import hashlib
from typing import Optional, Tuple

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _inv(value: int) -> int:
    return pow(value, _P - 2, _P)


def _recover_x(y: int, sign: int) -> Optional[int]:
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


def _point_add(first: Tuple[int, int, int, int], second: Tuple[int, int, int, int]):
    x1, y1, z1, t1 = first
    x2, y2, z2, t2 = second
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * t1 * t2 * _D % _P
    d = 2 * z1 * z2 % _P
    e = b - a
    f = d - c
    g = d + c
    h = b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _point_double(point: Tuple[int, int, int, int]):
    x, y, z, _ = point
    a = x * x % _P
    b = y * y % _P
    c = 2 * z * z % _P
    d = -a
    e = (x + y) * (x + y) - a - b
    g = d + b
    f = g - c
    h = d - b
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _point_mul(scalar: int, point: Tuple[int, int, int, int]):
    result = (0, 1, 1, 0)
    addend = point
    while scalar:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_double(addend)
        scalar >>= 1
    return result


def _point_compress(point: Tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = point
    inverse = _inv(z)
    x = x * inverse % _P
    y = y * inverse % _P
    encoded = y | ((x & 1) << 255)
    return encoded.to_bytes(32, "little")


def _point_decompress(encoded: bytes) -> Optional[Tuple[int, int, int, int]]:
    if len(encoded) != 32:
        return None
    value = int.from_bytes(encoded, "little")
    sign = value >> 255
    y = value & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


def _point_equal(first: Tuple[int, int, int, int], second: Tuple[int, int, int, int]) -> bool:
    x1, y1, z1, _ = first
    x2, y2, z2, _ = second
    return (
        (x1 * z2 - x2 * z1) % _P == 0
        and (y1 * z2 - y2 * z1) % _P == 0
    )


def _secret_scalar(seed: bytes) -> Tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("an Ed25519 seed must be exactly 32 bytes")
    digest = _sha512(seed)
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return scalar, digest[32:]


_BASE_Y = 4 * _inv(5) % _P
_BASE_X = _recover_x(_BASE_Y, 0)
if _BASE_X is None:  # pragma: no cover - the curve constants are fixed
    raise RuntimeError("could not derive the Ed25519 base point")
BASE = (_BASE_X, _BASE_Y, 1, _BASE_X * _BASE_Y % _P)


def public_key(seed: bytes) -> bytes:
    """Return the 32-byte public key for a 32-byte private seed."""
    scalar, _ = _secret_scalar(seed)
    return _point_compress(_point_mul(scalar, BASE))


def sign(seed: bytes, message: bytes) -> bytes:
    """Return a 64-byte detached signature over *message*."""
    scalar, prefix = _secret_scalar(seed)
    public = _point_compress(_point_mul(scalar, BASE))
    nonce = int.from_bytes(_sha512(prefix + message), "little") % _L
    encoded_r = _point_compress(_point_mul(nonce, BASE))
    challenge = int.from_bytes(
        _sha512(encoded_r + public + message), "little"
    ) % _L
    encoded_s = (nonce + challenge * scalar) % _L
    return encoded_r + encoded_s.to_bytes(32, "little")


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    """Return whether *signature* is a valid Ed25519 signature for *message*."""
    if len(public) != 32 or len(signature) != 64:
        return False
    encoded_r = signature[:32]
    scalar_s = int.from_bytes(signature[32:], "little")
    if scalar_s >= _L:
        return False
    point_a = _point_decompress(public)
    point_r = _point_decompress(encoded_r)
    if point_a is None or point_r is None:
        return False
    challenge = int.from_bytes(
        _sha512(encoded_r + public + message), "little"
    ) % _L
    left = _point_mul(scalar_s, BASE)
    right = _point_add(point_r, _point_mul(challenge, point_a))
    return _point_equal(left, right)
