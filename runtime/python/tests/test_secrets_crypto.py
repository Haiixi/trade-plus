"""AES-GCM roundtrip compatible with Java SecretCrypto."""

import base64

import pytest

from tradepulse_runtime.execution_engine import secrets_crypto


UTF8_32 = "tradepulse-dev-aes-key-32bytes!!"
UTF8_16 = "aes-key-16bytes!"


def test_roundtrip_utf8_32_byte_key():
    key = secrets_crypto.decode_key(UTF8_32)
    assert len(key) == 32
    sealed = secrets_crypto.seal("plain-api-secret", key=key)
    assert "plain-api-secret" not in sealed
    assert secrets_crypto.open(sealed, key=key) == "plain-api-secret"
    assert secrets_crypto.open(secrets_crypto.seal("", key=key), key=key) == ""


def test_roundtrip_utf8_16_byte_key():
    key = secrets_crypto.decode_key(UTF8_16)
    assert len(key) == 16
    sealed = secrets_crypto.seal("hello", key=key)
    assert secrets_crypto.open(sealed, key=key) == "hello"


def test_roundtrip_base64_key():
    raw = b"0123456789abcdef"
    encoded = base64.b64encode(raw).decode("ascii")
    key = secrets_crypto.decode_key(encoded)
    assert key == raw
    sealed = secrets_crypto.seal("binance-secret", key=key)
    assert secrets_crypto.open(sealed, key=key) == "binance-secret"


def test_open_uses_env_key(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_SECRETS_AES_KEY", UTF8_32)
    sealed = secrets_crypto.seal("env-secret")
    assert secrets_crypto.open(sealed) == "env-secret"


def test_open_rejects_tampered():
    key = secrets_crypto.decode_key(UTF8_32)
    sealed = secrets_crypto.seal("secret-value", key=key)
    tampered = sealed[:-2] + "AA"
    with pytest.raises(secrets_crypto.CryptoError):
        secrets_crypto.open(tampered, key=key)


def test_decode_key_rejects_bad_length():
    with pytest.raises(secrets_crypto.CryptoError):
        secrets_crypto.decode_key("too-short")
