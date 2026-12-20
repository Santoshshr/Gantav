"""Authenticated encryption (Encrypt-then-MAC) and hashing for invitation tokens.

Uses Python standard library primitives (secrets, hashlib, hmac) with HKDF-style
domain-separated keys derived from Django SECRET_KEY so raw invitation tokens
are never persisted in plaintext in PostgreSQL, outbox payloads, or logs.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from django.conf import settings

_DOMAIN_ENC = b"gantav:employer-invitation-token:enc:v1"
_DOMAIN_MAC = b"gantav:employer-invitation-token:mac:v1"
_VERSION = b"\x01"
_NONCE_LEN = 16
_TAG_LEN = 32


def generate_invitation_token() -> str:
    """Generate a cryptographically secure 256-bit URL-safe invitation token."""
    return secrets.token_urlsafe(32)


def hash_invitation_token(raw_token: str) -> str:
    """Return the 64-char SHA-256 hex digest of a raw invitation token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _derive_keys() -> tuple[bytes, bytes]:
    secret = settings.SECRET_KEY.encode("utf-8")
    enc_key = hmac.new(secret, _DOMAIN_ENC, hashlib.sha256).digest()
    mac_key = hmac.new(secret, _DOMAIN_MAC, hashlib.sha256).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(
            enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_token_for_outbox(raw_token: str) -> str:
    """Encrypt a raw invitation token with Encrypt-then-MAC for transient outbox storage."""
    plaintext = raw_token.encode("utf-8")
    enc_key, mac_key = _derive_keys()
    nonce = secrets.token_bytes(_NONCE_LEN)
    stream = _keystream(enc_key, nonce, len(plaintext))
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
    body = _VERSION + nonce + ciphertext
    tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(body + tag).decode("ascii")


def decrypt_token_from_outbox(encoded: str) -> str:
    """Verify MAC in constant time and decrypt an outbox-encrypted invitation token."""
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except Exception as exc:
        raise ValueError("Invalid encrypted token encoding.") from exc

    min_len = len(_VERSION) + _NONCE_LEN + _TAG_LEN + 1
    if len(raw) < min_len or raw[:1] != _VERSION:
        raise ValueError("Invalid encrypted token format.")

    body = raw[:-_TAG_LEN]
    received_tag = raw[-_TAG_LEN:]
    enc_key, mac_key = _derive_keys()
    expected_tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    if not hmac.compare_digest(received_tag, expected_tag):
        raise ValueError("Encrypted token authentication failed.")

    nonce = body[1 : 1 + _NONCE_LEN]
    ciphertext = body[1 + _NONCE_LEN :]
    stream = _keystream(enc_key, nonce, len(ciphertext))
    plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream))
    return plaintext.decode("utf-8")

