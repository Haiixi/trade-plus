"""AES-GCM open/seal compatible with Java ``SecretCrypto``.

Wire format: ``base64(iv || ciphertext || tag)``
- IV: 12 bytes
- GCM tag: 128 bits (appended to ciphertext by AES-GCM)
- Key: ``TRADEPULSE_SECRETS_AES_KEY`` as UTF-8 16/32 bytes, or base64 of 16/32 bytes
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

GCM_IV_LENGTH = 12
GCM_TAG_BITS = 128


class CryptoError(ValueError):
    """Failed to seal or open a secret."""


def decode_key(raw: str | None = None) -> bytes:
    if raw is None:
        raw = os.environ.get("TRADEPULSE_SECRETS_AES_KEY", "")
    if raw is None or not str(raw).strip():
        raise CryptoError("TRADEPULSE_SECRETS_AES_KEY is required")
    text = str(raw)
    utf8 = text.encode("utf-8")
    if len(utf8) in (16, 32):
        return utf8
    try:
        decoded = base64.b64decode(text.strip(), validate=False)
    except Exception as ex:  # noqa: BLE001
        raise CryptoError(
            "TRADEPULSE_SECRETS_AES_KEY must be 16 or 32 bytes (raw UTF-8 or base64)"
        ) from ex
    if len(decoded) in (16, 32):
        return decoded
    raise CryptoError(
        "TRADEPULSE_SECRETS_AES_KEY must be 16 or 32 bytes (raw UTF-8 or base64)"
    )


def seal(plaintext: str, key: bytes | None = None) -> str:
    if plaintext is None:
        raise CryptoError("plaintext is required")
    aes_key = key if key is not None else decode_key()
    iv = os.urandom(GCM_IV_LENGTH)
    packed = iv + AESGCM(aes_key).encrypt(iv, plaintext.encode("utf-8"), None)
    return base64.b64encode(packed).decode("ascii")


def open(sealed: str, key: bytes | None = None) -> str:
    if sealed is None or not str(sealed).strip():
        raise CryptoError("sealed value is required")
    aes_key = key if key is not None else decode_key()
    try:
        packed = base64.b64decode(sealed, validate=False)
    except Exception as ex:  # noqa: BLE001
        raise CryptoError("Failed to open secret") from ex
    if len(packed) <= GCM_IV_LENGTH:
        raise CryptoError("sealed value is truncated")
    iv = packed[:GCM_IV_LENGTH]
    ciphertext_and_tag = packed[GCM_IV_LENGTH:]
    try:
        return AESGCM(aes_key).decrypt(iv, ciphertext_and_tag, None).decode("utf-8")
    except Exception as ex:  # noqa: BLE001
        raise CryptoError("Failed to open secret") from ex
