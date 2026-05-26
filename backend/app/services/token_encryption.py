"""Token encryption service for securing external credentials at rest."""

import base64
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)


class TokenEncryptionService:
    """Service to encrypt and decrypt sensitive tokens (like OAuth tokens) using Fernet.
    
    Fernet provides AES-128-CBC encryption with HMAC-SHA256 authentication.
    """

    def __init__(self, key: bytes | str | None = None):
        """Initialize the encryption service.
        
        Args:
            key: Fernet key. If None, uses settings.fernet_key.
        """
        if key is None:
            key_bytes = settings.fernet_key
        else:
            key_bytes = key.encode() if isinstance(key, str) else key
            
        self._fernet = Fernet(key_bytes)

    def encrypt(self, token: str) -> str:
        """Encrypt a plaintext token.
        
        Args:
            token: Plaintext token string.
            
        Returns:
            URL-safe base64 encoded encrypted token.
        """
        if not token:
            return token
            
        return self._fernet.encrypt(token.encode()).decode()

    def decrypt(self, encrypted_token: str) -> str:
        """Decrypt an encrypted token.
        
        Args:
            encrypted_token: URL-safe base64 encoded encrypted token.
            
        Returns:
            Plaintext token string.
            
        Raises:
            ValueError: If the token is invalid or cannot be decrypted.
        """
        if not encrypted_token:
            return encrypted_token
            
        try:
            return self._fernet.decrypt(encrypted_token.encode()).decode()
        except InvalidToken as e:
            logger.error("Failed to decrypt token. Key mismatch or corrupted data.")
            raise ValueError(f"Failed to decrypt token: {e}") from e
        except Exception as e:
            logger.error(f"Unexpected error during decryption: {e}")
            raise ValueError(f"Decryption failed: {e}") from e

    def rotate_key(self, old_key: bytes | str, encrypted_token: str) -> str:
        """Decrypt with an old key and re-encrypt with the current key.
        
        Args:
            old_key: The old Fernet key used to encrypt the token.
            encrypted_token: The token encrypted with the old key.
            
        Returns:
            The token re-encrypted with the current key.
        """
        old_key_bytes = old_key.encode() if isinstance(old_key, str) else old_key
        old_fernet = Fernet(old_key_bytes)
        
        try:
            decrypted = old_fernet.decrypt(encrypted_token.encode()).decode()
            return self.encrypt(decrypted)
        except InvalidToken as e:
            raise ValueError(f"Failed to decrypt with old key: {e}") from e

    def is_encrypted(self, value: str) -> bool:
        """Check if a string looks like a valid Fernet token.
        
        Fernet tokens are base64 encoded and contain specific components.
        We can check by attempting to decode it and checking the version byte.
        
        Args:
            value: The string to check.
            
        Returns:
            True if it looks like a Fernet token, False otherwise.
        """
        if not value or not isinstance(value, str):
            return False
            
        try:
            # A valid Fernet token must be url-safe base64 decodeable
            decoded = base64.urlsafe_b64decode(value.encode())
            # First byte must be 0x80 (version)
            if decoded and decoded[0] == 0x80:
                # Can we actually decrypt it with our key?
                try:
                    self.decrypt(value)
                    return True
                except ValueError:
                    # Looks like Fernet but we can't decrypt it (wrong key)
                    # We still consider it "encrypted" for the purpose of not double-encrypting
                    return True
        except Exception:
            pass
            
        return False


@lru_cache()
def get_token_encryption_service() -> TokenEncryptionService:
    """Get or create a singleton instance of the TokenEncryptionService."""
    return TokenEncryptionService()
