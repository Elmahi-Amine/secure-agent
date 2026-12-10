"""API key: generated at startup, printed once, only its SHA-256 kept, checked in constant time."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def generate_key() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


class ApiKeyCheck:
    """Stores only the hash: the key is not kept in any object the daemon holds after startup."""

    def __init__(self, key: str) -> None:
        self._digest = self._hash(key)

    @staticmethod
    def _hash(key: str) -> bytes:
        return hashlib.sha256(key.encode()).digest()

    def verify(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        # Comparing fixed-length digests: the time taken does not depend on how much of the key matched.
        return hmac.compare_digest(self._hash(candidate), self._digest)
