import pytest
from backend.app.utils import encrypt_token, decrypt_token

def test_oauth_token_encryption_roundtrip():
    raw_token = "shopee_partner_oauth_live_live_token_secret_987654321"
    encrypted = encrypt_token(raw_token)
    
    # Keamanan: Token terenkripsi tidak boleh berisi plaintext token mentah
    assert raw_token not in encrypted
    assert isinstance(encrypted, str)
    
    decrypted = decrypt_token(encrypted)
    assert decrypted == raw_token

def test_oauth_token_different_ciphertexts():
    raw_token = "same_token_value"
    enc1 = encrypt_token(raw_token)
    enc2 = encrypt_token(raw_token)
    
    # Fernet menggunakan timestamp & IV acak, sehingga ciphertext berbeda untuk string yang sama
    assert enc1 != enc2
    assert decrypt_token(enc1) == raw_token
    assert decrypt_token(enc2) == raw_token

def test_decrypt_invalid_token_raises():
    with pytest.raises(Exception):
        decrypt_token("invalid_encrypted_string_payload")
