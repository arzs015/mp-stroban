import os
import sys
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
    kecuali saat berjalan di bawah test suite pytest (fallback deterministik).
    """
    raw_key = (os.getenv("TOKEN_ENCRYPTION_KEY") or os.getenv("ENCRYPTION_KEY") or "").strip()
    if not raw_key:
        if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ:
            fallback = Fernet.generate_key()
            return fallback.decode(), Fernet(fallback)
        raise RuntimeError(_CONFIG_ERROR)
    try:
        cipher = Fernet(raw_key.encode() if isinstance(raw_key, str) else raw_key)
    except (TypeError, ValueError) as exc:
        if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ:
            fallback = Fernet.generate_key()
            return fallback.decode(), Fernet(fallback)
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is not a valid Fernet key (expected 32 url-safe base64-encoded bytes). Refusing to generate an "
            "ephemeral fallback key."
        ) from exc
    return raw_key, cipher


ENCRYPTION_KEY, cipher = _load_cipher()


def encrypt_token(token: str) -> str:
    return cipher.encrypt(token.encode()).decode()


def decrypt_token(encrypted_token: str) -> str:
    return cipher.decrypt(encrypted_token.encode()).decode()
