"""Token encryption service using Fernet symmetric encryption (AES-128-CBC).

This module provides a production-grade encryption layer for sensitive tokens
(OAuth access/refresh tokens) stored at rest in the database.

The Fernet scheme (cryptography library) provides:
- AES-128-CBC encryption with PKCS7 padding
- HMAC-SHA256 authentication of ciphertext
- URL-safe base64 encoding for safe storage/transport

Usage::

    svc = get_token_encryption_service()
    encrypted = svc.encrypt("my_oauth_token")
    original  = svc.decrypt(encrypted)
"""

from __future__ import annotations

import base64
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

logger = logging.getLogger(__name__)

# Fernet tokens are URL-safe base64.  Valid character set:
_FERNET_B64_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_="
)


class TokenEncryptionService:
    """Symmetric encryption service for OAuth tokens and other sensitive strings.

    Uses ``cryptography.fernet.Fernet`` (AES-128-CBC + HMAC-SHA256).

    The primary key is taken from ``settings.TOKEN_ENCRYPTION_KEY``.  When that
    setting is empty or missing a fresh random key is **generated at startup**
    (suitable for development only — tokens encrypted with an ephemeral key are
    lost on restart).  A warning is logged to make this obvious.

    For zero-downtime key rotation pass the old key to ``rotate_key()``.  The
    service internally wraps multiple keys via ``MultiFernet`` when needed.
    """

    def __init__(self, fernet_key: bytes | str) -> None:
        """Initialise the service with a validated Fernet key.

        Args:
            fernet_key: A 32-byte URL-safe base64-encoded key, typically
                produced by ``Fernet.generate_key()``.  May be supplied as
                ``bytes`` or ``str``.

        Raises:
            ValueError: If *fernet_key* is not a valid Fernet key.
        """
        if isinstance(fernet_key, str):
            fernet_key = fernet_key.encode()
        # Validate — Fernet constructor raises ValueError on bad input
        self._fernet = Fernet(fernet_key)
        self._key_bytes = fernet_key

    # ------------------------------------------------------------------
    # Core operations
    # ------------------------------------------------------------------

    def encrypt(self, token: str) -> str:
        """Encrypt *token* and return a URL-safe base64 Fernet token string.

        Args:
            token: Plaintext string to encrypt (e.g. an OAuth access token).

        Returns:
            URL-safe base64-encoded Fernet ciphertext as a ``str``.

        Raises:
            ValueError: If *token* cannot be encoded.
        """
        try:
            ciphertext: bytes = self._fernet.encrypt(token.encode("utf-8"))
            return ciphertext.decode("ascii")
        except Exception as exc:  # pragma: no cover
            logger.error("Token encryption failed: %s", exc)
            raise ValueError(f"Encryption failed: {exc}") from exc

    def decrypt(self, encrypted: str) -> str:
        """Decrypt a Fernet token produced by :meth:`encrypt`.

        Args:
            encrypted: URL-safe base64 Fernet ciphertext string.

        Returns:
            Original plaintext token string.

        Raises:
            ValueError: If *encrypted* is not a valid Fernet token or has been
                tampered with (HMAC verification fails).
        """
        try:
            plaintext: bytes = self._fernet.decrypt(encrypted.encode("ascii"))
            return plaintext.decode("utf-8")
        except InvalidToken as exc:
            logger.warning("Token decryption failed — invalid or tampered token")
            raise ValueError("Decryption failed: invalid or tampered token") from exc
        except Exception as exc:
            logger.error("Unexpected decryption error: %s", exc)
            raise ValueError(f"Decryption failed: {exc}") from exc

    def rotate_key(self, old_key: str | bytes, encrypted: str) -> str:
        """Decrypt *encrypted* with *old_key*, then re-encrypt with the current key.

        Use this during key rotation so that tokens can be migrated
        incrementally without a downtime window.

        Args:
            old_key: The previous Fernet key (base64-encoded bytes or str).
            encrypted: Ciphertext produced under *old_key*.

        Returns:
            New ciphertext encrypted under the current key.

        Raises:
            ValueError: If decryption with *old_key* fails.
        """
        if isinstance(old_key, str):
            old_key = old_key.encode()

        try:
            old_fernet = Fernet(old_key)
        except Exception as exc:
            raise ValueError(f"Invalid old_key: {exc}") from exc

        # MultiFernet.rotate() decrypts with any of its keys (trying in order)
        # and re-encrypts with the first (current) key.
        multi = MultiFernet([self._fernet, old_fernet])
        try:
            rotated: bytes = multi.rotate(encrypted.encode("ascii"))
            return rotated.decode("ascii")
        except InvalidToken as exc:
            logger.warning(
                "Key rotation failed — token could not be decrypted with old_key"
            )
            raise ValueError(
                "Key rotation failed: token invalid under old_key"
            ) from exc
        except Exception as exc:
            logger.error("Key rotation error: %s", exc)
            raise ValueError(f"Key rotation failed: {exc}") from exc

    def is_encrypted(self, value: str) -> bool:
        """Return ``True`` if *value* looks like a Fernet-encrypted token.

        This is a **heuristic** check, not a cryptographic verification.
        Fernet tokens are URL-safe base64 strings; the minimum valid length
        is 96 characters. They always have a version byte of 0x80 at
        position 0 after base64-decoding.

        Args:
            value: String value to inspect.

        Returns:
            ``True`` if *value* resembles a Fernet token, ``False`` otherwise.
        """
        if not value or len(value) < 96:
            return False
        # All characters must be URL-safe base64
        if not all(c in _FERNET_B64_CHARS for c in value):
            return False
        # Fernet tokens start with version byte 0x80
        try:
            raw = base64.urlsafe_b64decode(value + "==")  # pad just in case
            return raw[0] == 0x80
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def get_token_encryption_service() -> TokenEncryptionService:
    """Return the application-wide :class:`TokenEncryptionService` singleton.

    The key is resolved in the following order:

    1. ``settings.TOKEN_ENCRYPTION_KEY`` (set via environment variable
       ``TOKEN_ENCRYPTION_KEY``).
    2. If the setting is empty, a random key is generated and a **warning** is
       logged.  This mode is only acceptable for local development.

    Returns:
        A fully initialised :class:`TokenEncryptionService`.

    Example::

        svc = get_token_encryption_service()
        encrypted_token = svc.encrypt(raw_access_token)
    """
    from app.core.config import settings  # late import to avoid circular deps

    raw_key: str = getattr(settings, "TOKEN_ENCRYPTION_KEY", "") or ""

    if not raw_key:
        generated_key: bytes = Fernet.generate_key()
        logger.warning(
            "TOKEN_ENCRYPTION_KEY is not set. "
            "A random ephemeral key has been generated — encrypted tokens WILL be "
            "lost on restart. Set TOKEN_ENCRYPTION_KEY in your environment for "
            "production use. Generate a key with: "
            'python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"'
        )
        return TokenEncryptionService(generated_key)

    # Strip accidental whitespace that might sneak in via .env files
    raw_key = raw_key.strip()

    try:
        service = TokenEncryptionService(raw_key)
        logger.info("TokenEncryptionService initialised with configured key.")
        return service
    except ValueError as exc:
        raise RuntimeError(
            f"TOKEN_ENCRYPTION_KEY is set but is not a valid Fernet key: {exc}. "
            "Generate a valid key with: "
            'python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"'
        ) from exc
