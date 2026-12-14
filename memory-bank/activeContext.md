# Active Context (Papan Serah Terima Agent)

- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini (Plan Mode) atau UI & PROMPT / Groq & Gemini (bersama Dyad)
- **Selesai Dikerjakan**:
  - `backend/.venv`: Virtual environment Python aktif dan seluruh dependensi (`pytest`, `httpx`, `fastapi`, `sqlalchemy`, `cryptography`, dll.) terinstal serta tervalidasi.
  - Audit QA Akhir Sprint 2:
    1. **Validasi Branding & Direktori**: Tidak ada sisa string atau path bernuansa `sanasini` di seluruh repositori (`frontend/`, `backend/prompts/`, dll.); seluruh penamaan merek konsisten menggunakan **"Stroban"** ("Stroban Commerce AI").
    2. **Pencocokan Kontrak Endpoint Frontend vs Backend**:
       - Endpoint yang aktif di backend: `GET /health`, `POST /api/v1/approvals/propose`.
       - Endpoint list yang dipanggil `frontend/stroban-ui/src/lib/api.ts` (`GET /api/v1/stores/connections`, `GET /api/v1/approvals`, `POST /api/v1/approvals/{id}/approve`, `POST /api/v1/approvals/{id}/cancel`) diatasi dengan mekanisme `isDemoMode()` / fallback di client dan siap diimplementasikan di backend pada Sprint berikutnya.
    3. **Audit Keamanan OAuth Token & Prompt**:
       - Token OAuth (Shopee & TikTok) terenkripsi Fernet di database, tidak pernah bocor ke plaintext log atau respons API.
       - Modul prompt di `backend/prompts/` secara tegas melarang model AI mengeklaim perubahan berhasil sebelum backend mengembalikan status `executed`.
    4. **Status Tes Otomatis**: **20 dari 20 pengujian otomatis (`100% passed`)** sukses dijalankan via `pytest` di dalam `backend/.venv` dengan mock database & SQLite in-memory (tanpa menyentuh toko produksi).
- **Kontrak Aktif**:
  - Tabel: `approval_actions` (`id` UUID, `workspace_id` UUID, `store_id` UUID, `action_type` VARCHAR, `payload_before` JSON, `payload_after` JSON, `status` VARCHAR default `pending_approval`, `idempotency_key` VARCHAR UNIQUE, `created_at` TIMESTAMPTZ, `executed_at` TIMESTAMPTZ).
  - Endpoint `POST /api/v1/approvals/propose`:
    - Request: `{"workspace_id": str, "store_id": str, "action_type": str, "payload_before": dict, "payload_after": dict, "idempotency_key": str}`
    - Response (201): objek `ApprovalActionResponse` berstatus `pending_approval`.
    - Error: `409` (idempotency key konflik), `404` (store tidak ditemukan / salah tenant), `422` (action_type tidak didukung).
- **Tugas Berikutnya**:
  - 1. Aktifkan **Manajer Agent** (`Plan Mode`, provider **Gemini**) untuk meninjau hasil QA Sprint 2 dan merencanakan implementasi endpoint list backend (`GET /api/v1/stores/connections`, `GET /api/v1/approvals`).
  - 2. Lanjutkan pengembangan antarmuka React di `frontend/stroban-ui/` bersama Dyad / Agent 3.
  - 3. Lakukan pengujian end-to-end integrasi frontend dan backend FastAPI secara lokal di port 8000.
- **Risiko / Approval Gate**:
  - Semua mutasi marketplace (harga, stok, anggaran iklan, target ROAS) dilarang langsung dieksekusi; wajib melalui rekam jejak `pending_approval` -> `approved` -> `executed`.
  - Token OAuth Shopee/TikTok wajib terenkripsi di database dan tidak boleh tercatat di log atau prompt LLM.
  - Nilai moneter wajib konsisten menggunakan `Decimal` / `NUMERIC(18,2)`.
