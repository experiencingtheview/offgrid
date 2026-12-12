"""Pinned Ed25519 public keys for portable release verification.

Only public keys belong here.  The matching private seeds stay offline and are
provided to the release workflow as secrets.  A verifier must never fetch a key
from a release manifest, a website, or a key server.

The entry below is a fail-closed placeholder for the v1 implementation: no
matching private seed is kept in this repository.  Before publishing a signed
release, generate or load the maintainer's offline Ed25519 key, replace this
public half and key ID, and put the seed in the release secret store.  Never
put the seed in the source tree.

"""

from __future__ import annotations

from typing import Dict

# Key ID: ed25519-<first 32 hex characters of SHA-256(public key)>
PINNED_PUBLIC_KEYS: Dict[str, str] = {
    "ed25519-d443a54acf5a3c10f15462ef64dffe0a": (
        "59417fc864a0379160e0e7e2ada3f65205f04faf3a89f22316a0633d3e88302a"
    ),
}
