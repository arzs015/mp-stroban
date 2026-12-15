# Active Context (Papan Serah Terima Agent)

- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter (sesi ini; model OAuth berjalan di Groq)
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq (audit S5-01)

- **Selesai Dikerjakan (TIKET S5-01, Agent 2)**:
  - **Auto-refresh token OAuth** (`backend/app/oauth_router.py`, `backend/app/sync_router.py`): sebelum `POST /api/v1/stores/{store_id}/sync` memanggil API, `sync_store` memeriksa `token_expires_at`; bila sudah lewat atau <= 10 menit lagi kedaluwarsa, token direfresh otomatis — Shopee `POST /api/v2/auth/access_token/get` (host mengikuti `SHOPEE_ENV` via `_shopee_cfg()`, sign publik `partner_id+waypoint+timestamp`, body `refresh_token` + `partner_id`) dan TikTok `GET https://auth.tiktok-shops.com/api/v2/token/refresh` dengan `grant_type=refresh_token` (`_refresh_tiktok_token` yang sudah ada). Access token + refresh token baru dienkripsi ulang (Fernet via `encrypt_token`) dan disimpan bersama `token_expires_at` baru (`_shopee_expires_at` mengikuti pola `_tiktok_expires_at`; TikTok memakai `_tiktok_expires_at`) lalu `db.commit()`. Gagal refresh (refresh token kosong/tidak terdekripsi, HTTPException refresh, atau access token kosong) -> `db.rollback()` + error bersih 401/502 "reconnect via OAuth" tanpa membocorkan token/sign ke log/respons.
  - **MCP Server & Bearer Token per Workspace** (`backend/app/mcp/__init__.py`, `backend/app/mcp/router.py`, didaftarkan di `backend/app/main.py`): `verify_workspace_bearer` memvalidasi header `Authorization: Bearer <token>` terhadap hash SHA-256 di tabel `workspace_tokens` (token mentah TIDAK PERNAH disimpan; hanya digest hex 64 char). Router MCP prefix `/api/v1/mcp` mengeskpos: `GET read_sku_profit` (profit bersih per SKU milik workspace caller via `_sku_profit_row` Decimal), `GET read_ad_burn` (spend/GMV/ROAS/CIR harian), `POST propose_write_action` (HANYA membuat record `pending_approval` + ringkasan dampak, idempotensi via `idempotency_key`, isolasi store per workspace), `POST execute_approved_action/{action_id}` (wajib status `approved` dan belum kedaluwarsa TTL 72 jam mengikuti `APPROVAL_TTL_HOURS`, lalu set `executed` + `executed_at`).
  - **Skema & migrasi**: model `WorkspaceToken` di `backend/app/models.py` (`id`, `workspace_id` FK CASCADE, `token_hash` VARCHAR(64) UNIQUE, `name`, `created_at`) + migrasi idempoten `backend/app/migrations/003_workspace_tokens.sql`.
  - **Test**: `backend/tests/test_mcp_and_refresh.py` (baru, 3 kasus mock): auto-refresh tersimpan terenkripsi (round-trip Fernet), Bearer wajib + isolasi tenant, propose hanya `pending_approval` dan execute diblokir 409 bila belum `approved` lalu sukses `executed` setelah disetujui. `backend/tests/test_credential_safety.py`: tripwire lama diganti verifikasi semua route MCP terproteksi Bearer + route lain tetap tanpa Header/Security tak teraudit. `backend/tests/test_store_permissions.py`: assertion detail 404 isolasi tenant kini menerima `workspace not found` maupun `store not found`. Suite penuh **76 passed** di `backend/.venv` (dari folder `backend/`, kunci Fernet segar di env proses). Catatan: menjalankan subset file tertentu dapat bocor `dependency_overrides[get_db]` in-memory dari `test_store_sync.py` — gunakan urutan suite penuh standar.
  - `frontend/` TIDAK disentuh sesi ini.

- **Kontrak Aktif**:
  - Tabel `workspace_tokens` (`id` UUID, `workspace_id` FK, `token_hash` VARCHAR(64) UNIQUE = SHA-256 hex, `name`, `created_at`). Provisioning token mentah dilakukan di luar repo; hanya hash yang masuk DB.
  - `GET /api/v1/mcp/read_sku_profit[?store_id]` dan `GET /api/v1/mcp/read_ad_burn[?store_id]`: wajib header `Authorization: Bearer <token>`; 401 bila hilang/salah; data hanya milik workspace pemilik token.
  - `POST /api/v1/mcp/propose_write_action` body `{store_id, action_type, payload_before, payload_after, idempotency_key}` -> `{id, status: "pending_approval", action_type, impact_summary: {before, after}, created_at}`; 404 bila store bukan milik workspace, 409 bila idempotency_key dipakai. TIDAK PERNAH mengeksekusi.
  - `POST /api/v1/mcp/execute_approved_action/{action_id}` -> `{success, id, status: "executed", executed_at, action_type}`; 409 bila status bukan `approved`, 410 bila melewati TTL 72 jam sejak `created_at`, 404 bila bukan milik workspace.
  - `POST /api/v1/stores/{store_id}/sync`: auto-refresh token (ambang 10 menit) sebelum fetch; gagal refresh -> 401/502 reconnect via OAuth.

- **Tugas Berikutnya** (maks 3 langkah):
  1. **QA & TESTER** (Act, Groq/Gemini): audit isolasi tenant MCP (token workspace lain -> 401/404/`[]`), TTL execute 410, dan non-kebocoran token/sign/hash ke log/respons pada jalur refresh gagal.
  2. **Manajer Agent** (Plan, Gemini): putuskan urutan fallback AI kanonik (OpenRouter -> Groq -> Gemini saat ini vs. tiket lama Groq -> Gemini -> OpenRouter) dan provisioning token workspace MCP produksi.
  3. **UI & PROMPT** (Act, Groq): tombol tes koneksi frontend memakai `GET /api/v1/health` alias (sudah tersedia backend); wiring UI untuk status auto-refresh bila diperlukan.

- **Risiko / Approval Gate**:
  - Semua mutasi marketplace tetap `pending_approval -> approved -> executed`; MCP `propose_write_action` tidak pernah mengeksekusi langsung.
  - Token OAuth terenkripsi Fernet di DB; bearer workspace hanya SHA-256; tidak ada token/secret/sign/hash yang dicetak ke log maupun respons JSON (tes kredensial + test S5-01 mengunci).
  - Uang tetap `Decimal`/`NUMERIC(18,2)`; `token_expires_at` naif dari SQLite dinormalisasi ke UTC sebelum perbandingan ambang 10 menit.
  - Artefak `backend/test_db_tmp.db`, `backend/stroban_dev.db`, dan submodule `frontend/stroban-ui` berubah di luar sesi ini dan TIDAK ikut di-commit.
