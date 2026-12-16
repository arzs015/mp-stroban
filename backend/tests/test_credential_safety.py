"""
Pengujian QA Sprint 3 — Keamanan Kredensial & Kontrak.

1. Tidak ada API key provider (Groq / Gemini / OpenRouter) maupun token OAuth
   plaintext yang tertulis di kode sumber backend, prompt, atau memory-bank.
2. Kredensial hanya boleh dibaca dari environment variable.
3. Skema respons API tidak boleh membocorkan kolom token.
4. Tripwire auth: server MCP & bearer token per workspace belum diimplementasikan
   di Sprint 3 — tes memastikan tidak ada route yang diam-diam membaca
   header/Security tanpa audit QA terlebih dahulu.
"""
import inspect
import pathlib
import re

import pytest
from fastapi.routing import APIRoute

BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent

# Pola literal kredensial yang TIDAK boleh ada di kode sumber / prompt / memory-bank.
RAW_KEY_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),          # kunci Groq
    re.compile(r"sk-or-v1-[A-Za-z0-9]{16,}"),    # kunci OpenRouter
    re.compile(r"AIza[A-Za-z0-9_-]{16,}"),       # kunci Google/Gemini
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}"), # bearer token mentah
]


def _source_files():
    app_files = sorted((BACKEND_DIR / "app").rglob("*.py"))
    prompt_files = sorted((BACKEND_DIR / "prompts").rglob("*.md"))
    prompt_files += sorted((BACKEND_DIR / "prompts").glob("*.json"))
    return [p for p in app_files + prompt_files if "__pycache__" not in p.parts]


def test_no_raw_provider_keys_in_backend_and_prompts():
    files = _source_files()
    assert files, "file sumber backend tidak ditemukan — jalur tes salah"
    for path in files:
        content = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in RAW_KEY_PATTERNS:
            assert pattern.search(content) is None, (
                f"Kredensial mentah terdeteksi di {path} (pola {pattern.pattern})"
            )


def test_memory_bank_handoff_has_no_raw_credentials():
    """Papan serah terima tidak boleh memuat kredensial mentah (workflow /handoff-agent langkah 3)."""
    active = REPO_DIR / "memory-bank" / "activeContext.md"
    assert active.exists()
    content = active.read_text(encoding="utf-8")
    for pattern in RAW_KEY_PATTERNS:
        assert pattern.search(content) is None


def test_oauth_tokens_stored_encrypted_in_seed():
    """seed.py hanya boleh menulis kolom token lewat encrypt_token(), bukan plaintext."""
    content = (BACKEND_DIR / "app" / "seed.py").read_text(encoding="utf-8")
    assert "encrypted_access_token=encrypt_token(" in content
    assert "encrypted_refresh_token=encrypt_token(" in content
    # Tidak ada plaintext langsung pada kolom token (assignment tanpa prefiks encrypted_).
    plain = re.compile(r'(?<!encrypted_)(access_token|refresh_token)\s*=\s*["\'][^"\']+["\']')
    assert plain.search(content) is None


def test_approval_response_schema_excludes_secret_fields():
    """ApprovalActionResponse hanya memuat field aman; kolom token OAuth tidak ikut terekspos ke klien."""
    from app.main import ApprovalActionResponse

    fields = set(ApprovalActionResponse.model_fields.keys())
    assert fields == {
        "id",
        "workspace_id",
        "store_id",
        "action_type",
        "payload_before",
        "payload_after",
        "status",
        "idempotency_key",
        "created_at",
    }
    assert not any("token" in f for f in fields)


def test_ai_router_source_reads_keys_from_env_only():
    content = (BACKEND_DIR / "app" / "ai_router.py").read_text(encoding="utf-8")
    for env_name in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        assert f'os.getenv("{env_name}")' in content
    # Tidak ada literal kunci langsung pada atribut router.
    literal = re.compile(r"(groq|gemini|openrouter)_key\s*=\s*[\"'][A-Za-z0-9]")
    assert literal.search(content) is None


def test_no_unaudited_auth_surface_in_current_routes():
    """
    S5-01: MCP server & bearer token per workspace kini diimplementasikan.
    Tes ini memvalidasi bahwa semua route MCP wajib dilindungi dependensi
    Bearer workspace, dan tidak ada route lain yang diam-diam membaca Header/
    memakai Security tanpa audit isolasi auth QA.
    """
    from app.main import app

    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith(("/api/", "/health")):
            continue
        sig = inspect.signature(route.endpoint)
        if route.path.startswith("/api/v1/mcp/"):
            has_auth = any(
                "Header" in str(param.annotation)
                or "verify_workspace_bearer" in str(param.default)
                for param in sig.parameters.values()
            )
            assert has_auth, (
                f"Route MCP {route.path} tidak dilindungi dependensi Bearer workspace"
            )
            continue
        for param in sig.parameters.values():
            annotation = str(param.annotation)
            assert "Header" not in annotation, (
                f"Route {route.path} membaca Header tanpa audit isolasi auth QA"
            )
            assert "Security" not in annotation, (
                f"Route {route.path} memakai Security tanpa audit isolasi auth QA"
            )


def test_load_cipher_raises_runtime_error_in_normal_runtime_when_key_missing(monkeypatch):
    """Di lingkungan server normal (bukan pytest), _load_cipher wajib raise RuntimeError jika kunci kosong."""
    from app.utils import _load_cipher

    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    import sys
    orig_modules = sys.modules.copy()
    fake_modules = {k: v for k, v in orig_modules.items() if "pytest" not in k}
    monkeypatch.setattr(sys, "modules", fake_modules)

    with pytest.raises(RuntimeError, match="TOKEN_ENCRYPTION_KEY is not configured"):
        _load_cipher()


def test_load_cipher_raises_runtime_error_in_normal_runtime_when_key_invalid(monkeypatch):
    """Di lingkungan server normal, _load_cipher wajib menolak kunci tidak valid tanpa fallback diam-diam."""
    from app.utils import _load_cipher

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "not-a-valid-fernet-key")
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    import sys
    orig_modules = sys.modules.copy()
    fake_modules = {k: v for k, v in orig_modules.items() if "pytest" not in k}
    monkeypatch.setattr(sys, "modules", fake_modules)

    with pytest.raises(RuntimeError, match="TOKEN_ENCRYPTION_KEY is not a valid Fernet key"):
        _load_cipher()


def test_load_cipher_allows_fallback_under_pytest(monkeypatch):
    """Saat dijalankan di bawah pytest, _load_cipher menyediakan fallback Fernet yang valid."""
    from app.utils import _load_cipher
    from cryptography.fernet import Fernet

    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_load_cipher_allows_fallback_under_pytest")

    key, cipher = _load_cipher()
    assert isinstance(cipher, Fernet)
    assert len(key) == 44

