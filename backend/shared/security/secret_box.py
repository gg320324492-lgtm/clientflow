"""Application-level secret encryption (CF-105, extended by CF-032).

HMAC verification needs the original signing key, so unlike bearer tokens it
cannot be stored one-way. The lifecycle API therefore encrypts generated
signing secrets with AES-256-GCM before they reach the database. Only the
ciphertext is persisted; the plaintext leaves the process exactly once, in the
create/rotate response.

CF-032 reuses the same primitive for stored CRM connection tokens. Each purpose
derives a different HKDF key and AEAD associated data, so a webhook ciphertext
and an integration-token ciphertext are not interchangeable even when both use
the same application secret.

The encryption key is derived (HKDF-SHA256, domain-separated) from an
application key supplied through configuration. Local/test deployments may omit
the dedicated key and fall back to the session secret; protected environments
must set ``WEBHOOK_SECRET_ENCRYPTION_KEY``. KMS-backed envelope encryption is
the CF-032 boundary and does not change this module's contract.
"""

from __future__ import annotations

import base64
import binascii
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_BYTES = 12
KEY_BYTES = 32
_KDF_INFO = b"clientflow.webhook-secret.v1"
_AAD = b"clientflow.webhook-endpoint-secret"
SECRET_PREFIX_BEARER = "cf_whk_"
SECRET_PREFIX_HMAC = "cf_whs_"

# Each secret purpose gets its own HKDF info and AEAD associated data, so a
# ciphertext produced for one purpose can never be decrypted as another.
PURPOSE_WEBHOOK = "webhook"
PURPOSE_INTEGRATION_TOKEN = "integration-token"
_PURPOSES: dict[str, tuple[bytes, bytes]] = {
    PURPOSE_WEBHOOK: (_KDF_INFO, _AAD),
    PURPOSE_INTEGRATION_TOKEN: (
        b"clientflow.integration-token.v1",
        b"clientflow.crm-connection-token",
    ),
}


class SecretBoxError(ValueError):
    """A stored secret cannot be decrypted or the key is invalid."""


def generate_webhook_secret(*, auth_mode: str) -> str:
    """Return a new high-entropy secret for a webhook endpoint."""
    prefix = SECRET_PREFIX_HMAC if auth_mode == "hmac_sha256" else SECRET_PREFIX_BEARER
    return prefix + secrets.token_urlsafe(32)


class SecretBox:
    """AES-256-GCM encryption scoped to one secret purpose."""

    def __init__(self, key: bytes, *, purpose: str = PURPOSE_WEBHOOK) -> None:
        if len(key) != KEY_BYTES:
            raise SecretBoxError("The secret key must be 32 bytes.")
        try:
            _, self._aad = _PURPOSES[purpose]
        except KeyError as exc:
            raise SecretBoxError(f"Unknown secret purpose: {purpose!r}.") from exc
        self._cipher = AESGCM(key)

    @classmethod
    def from_application_secret(
        cls,
        application_secret: str,
        *,
        purpose: str = PURPOSE_WEBHOOK,
    ) -> SecretBox:
        """Derive a domain-separated key from an application secret."""
        if not application_secret:
            raise SecretBoxError("An application secret is required.")
        try:
            kdf_info, _ = _PURPOSES[purpose]
        except KeyError as exc:
            raise SecretBoxError(f"Unknown secret purpose: {purpose!r}.") from exc
        key = HKDF(
            algorithm=hashes.SHA256(),
            length=KEY_BYTES,
            salt=None,
            info=kdf_info,
        ).derive(application_secret.encode("utf-8"))
        return cls(key, purpose=purpose)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt ``plaintext`` into a URL-safe, nonce-prefixed token."""
        if not plaintext:
            raise SecretBoxError("Cannot encrypt an empty secret.")
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = self._cipher.encrypt(nonce, plaintext.encode("utf-8"), self._aad)
        return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")

    def decrypt(self, token: str) -> str:
        """Decrypt a token produced by :meth:`encrypt`."""
        try:
            raw = base64.urlsafe_b64decode(token.encode("ascii"))
        except (binascii.Error, UnicodeEncodeError) as exc:
            raise SecretBoxError("The stored secret is malformed.") from exc
        if len(raw) <= NONCE_BYTES:
            raise SecretBoxError("The stored secret is malformed.")
        nonce, ciphertext = raw[:NONCE_BYTES], raw[NONCE_BYTES:]
        try:
            plaintext = self._cipher.decrypt(nonce, ciphertext, self._aad)
        except InvalidTag as exc:
            raise SecretBoxError("The stored secret could not be decrypted.") from exc
        return plaintext.decode("utf-8")
