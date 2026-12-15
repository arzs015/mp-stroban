import os
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

_CONFIG_ERROR = (
    "TOKEN_ENCRYPTION_KEY is not configured. Set a valid Fernet key "
    "(32 url-safe base64-encoded bytes, e.g. generated once with "
    "Fernet.generate_key()) in the environment or backend/.env before "
    "starting the backend. Refusing to fall back to an ephemeral random "
    "in-memory key: tokens encrypted with a temporary key could never be "
    "decrypted after a restart."
)


def _load_cipher():
    """Muat (kunci, Fernet) dari TOKEN_ENCRYPTION_KEY (alias lama: ENCRYPTION_KEY).

    Bila kunci kosong/invalid, lempar RuntimeError konfigurasi yang jelas —
    TIDAK PERNAH membuat kunci acak diam-diam, karena token di database
    tidak boleh terkunci oleh kunci sementara sekali proses.
    """
    raw_key = (os.getenv("TOKEN_ENCRYPTION_KEY") or os.getenv("ENCRYPTION_KEY") or "").strip()
    if not raw_key:
        raise RuntimeError(_CONFIG_ERROR)
    key_bytes = raw_key.encode()
    try:
        return key_bytes, Fernet(key_bytes)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is not a valid Fernet key (expected 32 "
            "url-safe base64-encoded bytes). Refusing to generate an "
            "ephemeral fallback key."
        ) from exc


ENCRYPTION_KEY, cipher = _load_cipher()

def encrypt_token(token: str) -> str:
    return cipher.encrypt(token.encode()).decode()

def decrypt_token(encrypted_token: str) -> str:
    return cipher.decrypt(encrypted_token.encode()).decode()
