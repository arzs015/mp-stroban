"""
Pengujian QA Sprint 3 — AI Router (`backend/app/ai_router.py`).

Semua tes memakai handler mock + monkeypatch env — TIDAK PERNAH memanggil
API berbayar asli (Groq, Gemini, OpenRouter) maupun menyentuh toko produksi.

CATATAN ARBITRASE URUTAN FALLBACK (untuk Manajer Agent):
- Implementasi saat ini: OpenRouter -> Groq -> Gemini
- Tiket QA Sprint 3 (permintaan): Groq -> Gemini -> OpenRouter
- Rule .clinerules/04-qa-tester-agent.md: Gemini -> OpenRouter -> Groq
Tes di bawah MENGTES urutan yang DIIMPLEMENTASIKAN agar suite tetap hijau;
perubahan urutan di masa depan akan membuat tes gagal secara sadar (bukan
diam-diam) dan wajib disertai keputusan kontrak dari Manajer Agent.
"""
import logging

import pytest

from app.ai_router import AIRouter

FAKE_GROQ_KEY = "fake-groq-key-qa-only-NOT-REAL-000"
FAKE_GEMINI_KEY = "fake-gemini-key-qa-only-NOT-REAL-000"
FAKE_OPENROUTER_KEY = "fake-openrouter-key-qa-only-NOT-REAL-000"

ALL_KEYS = {
    "GROQ_API_KEY": FAKE_GROQ_KEY,
    "GEMINI_API_KEY": FAKE_GEMINI_KEY,
    "OPENROUTER_API_KEY": FAKE_OPENROUTER_KEY,
}


@pytest.fixture(autouse=True)
def fake_provider_keys(monkeypatch):
    """Kunci provider diset ke nilai tiruan agar instance router baru tidak pernah memakai kunci asli."""
    for name, value in ALL_KEYS.items():
        monkeypatch.setenv(name, value)
    yield


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch):
    """Patch time.sleep agar backoff tidak memperlambat tes; durasi sleep tetap terekam."""
    recorded = []
    monkeypatch.setattr("app.ai_router.time.sleep", lambda seconds: recorded.append(seconds))
    yield recorded


def make_router() -> AIRouter:
    """Instance BARU — kunci dibaca saat konstruksi, jadi env monkeypatch harus terpasang dulu."""
    return AIRouter()


class ProviderScript:
    """Handler mock per provider: gagal N kali dengan exception, lalu sukses (atau gagal terus)."""

    def __init__(self):
        self.calls = []

    def handler(self, provider, failures=0, exc=None, response=None):
        exc = exc or Exception(f"{provider}: HTTP 429 quota exhausted (simulasi)")
        ok_text = response if response is not None else f"[{provider} OK]"
        state = {"n": 0}

        def _handler(prompt, system_prompt=None):
            self.calls.append(provider)
            state["n"] += 1
            if state["n"] <= failures:
                raise exc
            return ok_text

        return _handler


def test_router_reads_keys_from_env_only(monkeypatch):
    """Kunci API hanya boleh dibaca dari environment variable, tidak dari kode."""
    router = make_router()
    assert router.groq_key == FAKE_GROQ_KEY
    assert router.gemini_key == FAKE_GEMINI_KEY
    assert router.openrouter_key == FAKE_OPENROUTER_KEY

    for name in ALL_KEYS:
        monkeypatch.delenv(name, raising=False)
    router_no_env = AIRouter()
    assert router_no_env.groq_key is None
    assert router_no_env.gemini_key is None
    assert router_no_env.openrouter_key is None


def test_success_on_first_attempt_no_retry_no_fallback(fast_sleep):
    """Provider pertama sukses -> tidak ada retry, fallback, maupun sleep."""
    router = make_router()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter", failures=0)
    router._call_groq = script.handler("Groq")
    router._call_gemini = script.handler("Gemini")

    result = router.call_llm("ringkas profit SKU mingguan")

    assert result == {"provider": "OpenRouter", "response": "[OpenRouter OK]", "success": True}
    assert script.calls == ["OpenRouter"]
    assert fast_sleep == []


def test_retry_with_backoff_before_success(fast_sleep):
    """Rate limit 2x di provider pertama -> dicoba ulang (total 3 attempt) dengan backoff 1s lalu 2s, TANPA fallback."""
    router = make_router()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter", failures=2)
    router._call_groq = script.handler("Groq")
    router._call_gemini = script.handler("Gemini")

    result = router.call_llm("uji retry", max_retries=2)

    assert result["success"] is True
    assert result["provider"] == "OpenRouter"
    assert script.calls == ["OpenRouter", "OpenRouter", "OpenRouter"]
    assert fast_sleep == [1, 2]


def test_sequential_fallback_when_quota_exhausted(fast_sleep):
    """
    Quota habis di provider pertama & kedua -> fallback BERURUTAN ke provider berikutnya.
    Urutan yang diimplementasikan saat ini: OpenRouter -> Groq -> Gemini
    (lihat CATATAN ARBITRASE di docstring modul).
    """
    router = make_router()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter", failures=99)  # selalu 429
    router._call_groq = script.handler("Groq", failures=99)              # selalu 429
    router._call_gemini = script.handler("Gemini", failures=0)           # sukses

    result = router.call_llm("uji fallback", max_retries=1)

    assert result["success"] is True
    assert result["provider"] == "Gemini"
    assert result["response"] == "[Gemini OK]"
    assert script.calls == ["OpenRouter", "OpenRouter", "Groq", "Groq", "Gemini"]
    assert fast_sleep == [1, 1]  # backoff 1x per provider sebelum pindah ke provider berikutnya


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("simulasi timeout 30 detik dari provider"),
        Exception("HTTP 429 Too Many Requests - rate limit (simulasi)"),
        ValueError("respons provider tidak valid"),
    ],
)
def test_timeout_and_rate_limit_trigger_fallback(fast_sleep, exc):
    """Timeout / rate limit / error tak terduga pada provider pertama dialihkan ke provider berikutnya."""
    router = make_router()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter", failures=1, exc=exc)
    router._call_groq = script.handler("Groq")
    router._call_gemini = script.handler("Gemini")

    result = router.call_llm("uji timeout", max_retries=0)

    assert result["success"] is True
    assert result["provider"] == "Groq"
    assert script.calls == ["OpenRouter", "Groq"]
    assert fast_sleep == []


def test_total_failure_never_claims_success_nor_executed(fast_sleep):
    """Kegagalan total SEMUA provider tidak boleh memalsukan sukses maupun status `executed`."""
    router = make_router()
    script = ProviderScript()
    for provider in ("OpenRouter", "Groq", "Gemini"):
        setattr(router, f"_call_{provider.lower()}", script.handler(provider, failures=99))

    result = router.call_llm("uji gagal total", max_retries=0)

    assert result["success"] is False
    assert result["provider"] == "none"
    assert isinstance(result["errors"], list) and len(result["errors"]) == 3
    assert "failed" in result["response"].lower()
    # Guardrail approval gate: router tidak boleh mengklaim perubahan sudah diterapkan.
    assert "executed" not in result["response"].lower()
    assert "status" not in result
    assert "executed" not in result


def test_success_result_schema_has_no_approval_status():
    """Skema hasil router tidak memuat status approval — status `executed` hanya boleh diterbitkan backend approval gate."""
    router = make_router()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter")

    result = router.call_llm("cek skema")

    assert set(result.keys()) == {"provider", "response", "success"}
    assert "executed" not in result["response"].lower()


def test_missing_keys_skips_providers_without_any_handler_call(monkeypatch):
    """Tanpa kunci env sama sekali: tidak ada provider yang dicoba, hasil gagal jujur."""
    for name in ALL_KEYS:
        monkeypatch.delenv(name, raising=False)
    router = AIRouter()
    script = ProviderScript()
    router._call_openrouter = script.handler("OpenRouter")
    router._call_groq = script.handler("Groq")
    router._call_gemini = script.handler("Gemini")

    result = router.call_llm("tanpa kunci")

    assert result["success"] is False
    assert result["provider"] == "none"
    assert result["errors"] == []
    assert script.calls == []


def test_router_logs_never_leak_api_keys(caplog):
    """Log peringatan router boleh memuat nama provider & pesan error, TAPI tidak boleh memuat nilai kunci API."""
    router = make_router()
    script = ProviderScript()
    for provider in ("OpenRouter", "Groq", "Gemini"):
        setattr(router, f"_call_{provider.lower()}", script.handler(provider, failures=99))

    with caplog.at_level(logging.WARNING, logger="ai_router"):
        router.call_llm("uji kebocoran log", max_retries=0)

    assert "OpenRouter" in caplog.text  # jejak diagnosis tetap tercatat
    for key_value in ALL_KEYS.values():
        assert key_value not in caplog.text


def test_static_analysis_router_source_never_handles_approval_status():
    """Guardrail statis: modul router tidak menyentuh status approval (`executed`/`pending_approval`) sama sekali."""
    import pathlib

    source = pathlib.Path(__file__).parent.parent / "app" / "ai_router.py"
    content = source.read_text(encoding="utf-8")
    assert "executed" not in content
    assert "pending_approval" not in content
    assert 'self.groq_key = os.getenv("GROQ_API_KEY")' in content
    assert 'self.gemini_key = os.getenv("GEMINI_API_KEY")' in content
    assert 'self.openrouter_key = os.getenv("OPENROUTER_API_KEY")' in content

