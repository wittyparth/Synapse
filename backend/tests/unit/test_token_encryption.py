import pytest
from cryptography.fernet import Fernet
from app.services.token_encryption import TokenEncryptionService, get_token_encryption_service

def test_encrypt_decrypt_roundtrip():
    key = Fernet.generate_key()
    service = TokenEncryptionService(key)
    token = "secret-oauth-token-1234"
    
    encrypted = service.encrypt(token)
    assert encrypted != token
    assert service.is_encrypted(encrypted) is True
    
    decrypted = service.decrypt(encrypted)
    assert decrypted == token

def test_decrypt_invalid_key_raises():
    key1 = Fernet.generate_key()
    key2 = Fernet.generate_key()
    
    service1 = TokenEncryptionService(key1)
    service2 = TokenEncryptionService(key2)
    
    token = "my-secret-token"
    encrypted = service1.encrypt(token)
    
    with pytest.raises(ValueError, match="Decryption failed"):
        service2.decrypt(encrypted)

def test_is_encrypted_heuristic():
    key = Fernet.generate_key()
    service = TokenEncryptionService(key)
    
    assert service.is_encrypted("not-encrypted-short-string") is False
    
    # Generate a long random string that is not a Fernet token
    long_plain = "a" * 100
    assert service.is_encrypted(long_plain) is False
    
    encrypted = service.encrypt("test")
    assert service.is_encrypted(encrypted) is True

def test_rotate_key():
    old_key = Fernet.generate_key()
    new_key = Fernet.generate_key()
    
    service_old = TokenEncryptionService(old_key)
    service_new = TokenEncryptionService(new_key)
    
    token = "rotating-secret-data"
    encrypted_old = service_old.encrypt(token)
    
    rotated = service_new.rotate_key(old_key, encrypted_old)
    assert service_new.is_encrypted(rotated) is True
    assert service_new.decrypt(rotated) == token

def test_encryption_is_non_deterministic():
    key = Fernet.generate_key()
    service = TokenEncryptionService(key)
    token = "same-token"
    
    encrypted1 = service.encrypt(token)
    encrypted2 = service.encrypt(token)
    
    # Fernet uses a random IV so same plaintext produces different ciphertexts
    assert encrypted1 != encrypted2
    assert service.decrypt(encrypted1) == token
    assert service.decrypt(encrypted2) == token

def test_singleton_get_token_encryption_service():
    service = get_token_encryption_service()
    assert isinstance(service, TokenEncryptionService)
