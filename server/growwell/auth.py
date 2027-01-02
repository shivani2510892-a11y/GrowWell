from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Each of these takes 16 MB, which the thread then holds on to. A few threads of their own
# keep a school that signs in together from filling an old laptop's memory.
_workers = ThreadPoolExecutor(min(4, os.cpu_count() or 2), "scrypt")


def _scrypt(secret: str, salt: bytes) -> str:
    return _workers.submit(hashlib.scrypt, secret.encode(), salt=salt, n=2**14, r=8, p=1).result().hex()


def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + _scrypt(secret, salt)


def check_secret(secret: str, stored: str) -> bool:
    try:
        salt, digest = stored.split(":")
        got = _scrypt(secret, bytes.fromhex(salt))
    except ValueError:
        return False
    return hmac.compare_digest(got, digest)


class Throttle:
    """Slows down PIN and passcode guessing: five misses, then a one-minute wait."""

    def __init__(self, limit: int = 5, window: float = 60):
        self.limit, self.window = limit, window
        self._misses: dict[str, list[float]] = defaultdict(list)

    def blocked(self, key: str) -> bool:
        cutoff = time.monotonic() - self.window
        self._misses[key] = [t for t in self._misses[key] if t > cutoff]
        return len(self._misses[key]) >= self.limit

    def miss(self, key: str) -> None:
        self._misses[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        self._misses.pop(key, None)
