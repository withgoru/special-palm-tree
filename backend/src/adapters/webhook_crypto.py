"""AES-256-GCM for stored webhook addresses (docs/design.md section 4).

The user id is the associated data, so a value copied to another row does not open.
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE = 12


def _aad(user_id: int) -> bytes:
    return str(user_id).encode()


def encrypt(key: bytes, user_id: int, url: str) -> str:
    """base64 of a new random nonce followed by the ciphertext and tag."""
    nonce = os.urandom(_NONCE)
    sealed = AESGCM(key).encrypt(nonce, url.encode(), _aad(user_id))
    return base64.b64encode(nonce + sealed).decode("ascii")


def decrypt(key: bytes, user_id: int, value: str) -> str | None:
    """None without the key, with another key or user, or for a damaged value."""
    if not key:
        return None
    try:
        data = base64.b64decode(value, validate=True)
        nonce, sealed = data[:_NONCE], data[_NONCE:]
        return AESGCM(key).decrypt(nonce, sealed, _aad(user_id)).decode()
    except InvalidTag, ValueError:
        return None
