"""Pairing: the PC with the game shows a key, typed once in the app that draws. Each side proves to the other that it
knows the key, for the certificate it sees on this connection, without sending the key: a machine in between has another
certificate, and its proofs do not match. The key is short (40 bits), and anyone on the network can ask for a proof: the
proofs are made with what scrypt draws from the key, slow enough that trying every key against one takes years."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from functools import lru_cache

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without I, O, 0 and 1, read one for the other
LENGTH = 8
REMOTE, APP = "remote", "app"  # whose proof it is
_SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 2**20, "dklen": 32}  # 32 MB, about 0.1 s
_one = threading.Lock()  # proofs asked for at once draw the secret once, not each with its own 32 MB


def new_key() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def shown(key: str) -> str:
    return "-".join(key[i : i + 4] for i in range(0, len(key), 4))


def typed(text: str) -> str:
    """The key as typed, spaces and dashes or not, in small letters or not; ValueError when it cannot be one."""
    key = "".join(c for c in str(text).upper() if c.isalnum())
    if len(key) != LENGTH or any(c not in ALPHABET for c in key):
        raise ValueError(f"the key has {LENGTH} letters and digits, as the other PC shows it")
    return key


@lru_cache(maxsize=4)
def _drawn(key: str, fingerprint: str) -> bytes:
    return hashlib.scrypt(key.encode(), salt=f"acrmg-pair-2|{fingerprint}".encode(), **_SCRYPT)


def proof(key: str, who: str, fingerprint: str, app_nonce: str, remote_nonce: str) -> str:
    text = "|".join(("acrmg-pair-2", who, fingerprint, app_nonce, remote_nonce))
    with _one:
        secret = _drawn(key, fingerprint)
    return hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()


def same(a, b: str) -> bool:
    return isinstance(a, str) and hmac.compare_digest(a.encode(), b.encode())
