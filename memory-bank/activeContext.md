# Active Context (Papan Serah Terima Agent)

- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: UI & PROMPT / Groq & Gemini (bersama Dyad)
- **Selesai Dikerjakan**:
  - `backend/.venv`: Virtual environment aktif dan dependensi lengkap (`pytest`, `httpx`, `fastapi`, `sqlalchemy`, `cryptography`, dll.).
  - `backend/tests/`: Rangkaian pengujian otomatis (`pytest`) komprehensif menggunakan data tiruan (mock & SQLite in-memory):
    1. `test_token_encryption.py`: Uji keamanan enkripsi/dekripsi token OAuth Partner API (Shopee & TikTok) dengan Fernet.
    2. `test_profit_calculation.py`: Uji kalkulasi laba bersih per SKU berbasis `decimal.Decimal` (mendukung diskon, retur/refund sebagian, biaya marketplace, ongkir, komisi afiliasi, iklan, pembulatan `ROUND_HALF_UP`, dan larangan mutlak tipe `float`).
    3. `test_approval_flow.py`: Uji state machine gerbang persetujuan (Approval Gate) yang menahan mutasi pada status `pending_approval`, melarang eksekusi langsung, dan memvalidasi kedaluwarsa (`expires_at`).
    4. `test_store_permissions.py`: Uji endpoint FastAPI `POST /api/v1/approvals/propose` dengan validasi isolasi tenant antar-workspace, idempotensi unik (`409 Conflict`), dan validasi tipe aksi yang didukung (`422`).
  - Status tes: **20 dari 20 pengujian otomatis (`100% passed`)** sukses tervalidasi via `pytest` di dalam virtual environment backend.
- **Kontrak Aktif**:
  - Tabel: `approval_actions` (`id` UUID, `workspace_id` UUID, `store_id` UUID, `action_type` VARCHAR, `payload_before` JSON, `payload_after` JSON, `status` VARCHAR default `pending_approval`, `idempotency_key` VARCHAR UNIQUE, `created_at` TIMESTAMPTZ, `executed_at` TIMESTAMPTZ).
  - Endpoint `POST /api/v1/approvals/propose`:
    - Request: `{"workspace_id": str, "store_id": str, "action_type": str, "payload_before": dict, "payload_after": dict, "idempotency_key": str}`
    - Response (201): objek `ApprovalActionResponse` berstatus `pending_approval`.
    - Error: `409` (idempotency key konflik), `404` (store tidak ditemukan / salah tenant), `422` (action_type tidak didukung).
- **Tugas Berikutnya**:
  - 1. Lanjutkan ke Agent 3 (UI & PROMPT) untuk menyambungkan komponen UI Approval Queue (`frontend/`) ke endpoint `POST /api/v1/approvals/propose` menggunakan `idempotency_key` UUID v4.
  - 2. Render kartu konfirmasi perbandingan dampak finansial (`payload_before` vs `payload_after`) dan pastikan tombol eksekusi langsung ke marketplace dinonaktifkan sebelum persetujuan pengguna selesai.
  - 3. Susun modul prompt AI multibahasa (`id`, `en`, `zh`) di `backend/prompts/` untuk analisis laporan toko dan rekomendasi operasional.
- **Risiko / Approval Gate**:
  - Semua mutasi marketplace (harga, stok, anggaran iklan, target ROAS) dilarang langsung dieksekusi; wajib melalui rekam jejak `pending_approval` -> `approved` -> `executed`.
  - Token OAuth Shopee/TikTok wajib terenkripsi di database dan tidak boleh tercatat di log atau prompt LLM.
  - Nilai moneter wajib konsisten menggunakan `Decimal` / `NUMERIC(18,2)`.
