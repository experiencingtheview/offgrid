"""Pinned Ed25519 public keys for portable release verification.

Only public keys belong here.  The matching private seeds stay offline and are
provided to the release workflow as secrets.  A verifier must never fetch a key
from a release manifest, a website, or a key server.

The entry below is the maintainer release key for v0.1.0.  Its private seed is
kept offline at mode 0600 outside the repository and supplied to the release
workflow as the ``OFFGRID_RELEASE_KEY`` secret.  Never put the seed in the
source tree.

"""

from __future__ import annotations

from typing import Dict

# Key ID: ed25519-<first 32 hex characters of SHA-256(public key)>
PINNED_PUBLIC_KEYS: Dict[str, str] = {
    "ed25519-7391240b49710a6e03aa9aa8f675c59b": (
        "048afeafe0e6ed4907296bbe6f2ec9d5f4cf4c7f554d5e81f9c88b0f85d49f87"
    ),
}
