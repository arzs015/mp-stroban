- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Selesai Dikerjakan**:
  - Menjalankan QA singkat dan verifikasi kode OAuth & UI:
    - Menjalankan unit test `backend/`: **87 passed**.
    - Memverifikasi build frontend (`npx tsc --noEmit` & `npm run build` di `frontend/stroban-ui`) sukses tanpa error.
    - Memeriksa `git status` — memastikan file sensitif (`.env`, `stroban_dev.db`) tidak ikut ter-stage.
    - Melakukan commit dan push ke `origin/main` dengan pesan `fix(oauth): prioritize TIKTOK_SERVICE_ID, redirect callback to frontend, and restore syncingStoreId state`.
- **Kontrak Aktif**:
  - Perbaikan prioritas konfigurasi TikTok Service ID, pengalihan redirect callback OAuth ke frontend, serta pemulihan state `syncingStoreId` telah sukses ter-push ke `origin/main`.
- **Tugas Berikutnya**:
  - Melanjutkan pengembangan atau pemeliharaan fitur berikutnya di bawah arahan Manajer Agent.
- **Risiko / Approval Gate**:
  - Semua perubahan telah lulus unit test `pytest` dan TypeScript check / build production.


- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter & Groq
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini (atau QA & TESTER)
- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Selesai Dikerjakan**:
  - Menyelesaikan QA akhir untuk fitur tombol OAuth multi-akun (`+ Tambah Toko Shopee` & `+ Tambah Toko TikTok`).
  - Memverifikasi endpoint `backend/app/oauth_router.py`: TikTok menggunakan `TIKTOK_SERVICE_ID` dan Shopee sesuai `SHOPEE_ENV`.
  - Menjalankan tes `pytest -q` di `backend/`: **87 passed**.
  - Menjalankan `npx tsc --noEmit` dan `npm run build` di `frontend/stroban-ui`: sukses tanpa error.
  - Memastikan `.env`, `stroban_dev.db`, dan token tidak ikut ter-stage (`git status` bersih dari kredensial).
  - Melakukan commit dan push ke `origin/main` dengan hash commit `e9af1d399e2d754659baa10e6479439318067de6`.
- **Kontrak Aktif**:
  - Fitur multi-akun OAuth Shopee & TikTok siap digunakan di produksi dengan pengujian unit & build lengkap.
- **Tugas Berikutnya**:
  - 1. Memulai iterasi fitur berikutnya di bawah arahan Manajer Agent.

- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan**:
  - Menambahkan tombol auth untuk menghubungkan akun baru Shopee dan TikTok Shop pada komponen Status Koneksi OAuth Toko (`StoreConnections`) di `frontend/stroban-ui` dengan branding **Stroban**:
    - Menambahkan helper API di `frontend/stroban-ui/src/lib/api.ts` untuk mengambil URL otorisasi (`getShopeeAuthorizeUrl` & `getTiktokAuthorizeUrl`) dari endpoint `GET /api/v1/oauth/shopee/authorize-url` dan `GET /api/v1/oauth/tiktok/authorize-url`.
    - Menambahkan 2 tombol rapi di header kartu "Status Koneksi OAuth Toko": `+ Tambah Toko Shopee` dan `+ Tambah Toko TikTok`.
    - Menerapkan penanganan interaksi klik: loading state, pemanggilan API authorize-url, pengalihan browser ke `authorize_url` (`window.location.href = authorize_url`), serta toast error yang jelas apabila konfigurasi env belum lengkap atau backend offline.
    - Menambahkan label i18n untuk 3 bahasa (`id`, `en`, `zh`) yang konsisten dengan brand "Stroban".
    - Verifikasi build sukses tanpa error dengan `npx tsc --noEmit` dan `npm run build` di `frontend/stroban-ui`.
- **Kontrak Aktif**:
  - Tombol auth OAuth di UI Status Koneksi OAuth Toko (`StoreConnections`) terhubung ke endpoint backend `GET /api/v1/oauth/shopee/authorize-url` dan `GET /api/v1/oauth/tiktok/authorize-url`.
- **Tugas Berikutnya**:
  - 1. Menjalankan pengujian integrasi akhir oleh QA & TESTER.
- **Risiko / Approval Gate**:
  - Pengalihan ke URL otorisasi resmi partner API dilakukan setelah parameter `workspace_id` terverifikasi; tidak ada password penjual yang disimpan di frontend maupun backend.


- **Selesai Dikerjakan**:
  - Menambahkan endpoint pembuat URL otorisasi OAuth resmi (multi-akun) di backend FastAPI dengan branding **Stroban**:
    - `GET /api/v1/oauth/shopee/authorize-url?workspace_id=...` (menghasilkan URL otorisasi partner Shopee aman berdasarkan `SHOPEE_ENV` sandbox/production, `partner_id`, signature HMAC-SHA256, dan parameter `state` terikat ke `workspace_id`).
    - `GET /api/v1/oauth/tiktok/authorize-url?workspace_id=...` (menghasilkan URL otorisasi TikTok Shop menggunakan `service_id` dari env dan parameter `state` terikat ke `workspace_id`).
  - Validasi ketat `workspace_id` wajib dan penanganan 404/503 yang jujur tanpa membocorkan kunci rahasia (`partner_key` / `app_secret`).
  - Menambahkan unit test komprehensif di `backend/tests/test_sprint4_routers.py` dan menjalankan pytest hingga seluruh test lulus (**87 passed**).
- **Kontrak Aktif**:
  - Endpoint otorisasi OAuth: `GET /api/v1/oauth/shopee/authorize-url` dan `GET /api/v1/oauth/tiktok/authorize-url`.
- **Tugas Berikutnya**:
  - 1. Menyiapkan rilis penuh fitur otorisasi OAuth multi-akun dan manajemen HPP.
- **Risiko / Approval Gate**:
  - Kredensial rahasia (`partner_key`, `app_secret`) hanya dibaca dari env dan tidak pernah dicatat ke log maupun dikembalikan ke respons API.


- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan**:
  - Menyelesaikan Sprint 7 Ticket S7-02 (UI Manajemen HPP / COGS per SKU di `frontend/stroban-ui/`):
    - Menambahkan helper API di `frontend/stroban-ui/src/lib/api.ts` untuk `getProductSkus`, `updateSkuCogs`, dan `bulkUpdateSkuCogs`.
    - Menambahkan kolom input HPP / COGS interaktif per baris beserta tombol "Simpan" satuan dan opsi "Simpan Semua Perubahan HPP" (bulk) di `frontend/stroban-ui/src/components/dashboard/sku-profit-table.tsx`.
    - Validasi UI lengkap: angka `>= 0`, pencegahan nilai kosong/negatif dengan notifikasi toast, indikator loading saat menyimpan, serta pembaruan kueri Profit per SKU secara otomatis agar kalkulasi margin dan profit bersih ter-refresh instan.
    - Lokalisasi i18n 3 bahasa (`id`, `en`, `zh`) yang konsisten dengan brand "Stroban".
    - Verifikasi build sukses dengan `npx tsc --noEmit` dan `npm run build`.
- **Kontrak Aktif**:
  - Integrasi UI frontend dengan endpoint HPP backend: `GET /api/v1/products/skus`, `PATCH /api/v1/products/skus/{sku_id}/cogs`, dan `POST /api/v1/products/skus/cogs/bulk`.
- **Tugas Berikutnya**:
  - 1. Menjalankan pengujian integrasi dan QA akhir oleh QA & TESTER (`backend/tests/` dan pengujian end-to-end UI).
  - 2. Menyiapkan rilis penuh Sprint 7.
- **Risiko / Approval Gate**:
  - Validasi desimal HPP `>= 0` di sisi UI dan backend berjalan konsisten; mutasi HPP memperbarui audit logs dan kalkulasi profit bersih secara instan tanpa mengorbankan isolasi tenant.


- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter & Groq
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini (atau QA & TESTER / Groq)
- **Selesai Dikerjakan**:
  - Menyelesaikan Sprint 7 Ticket S7-01 (Manajemen HPP / COGS per SKU di `backend/`):
    - `GET /api/v1/products/skus?workspace_id=...&store_id=...` (daftar SKU dengan `cogs` presisi `Decimal` / `NUMERIC(18,2)` dan tanpa token OAuth).
    - `PATCH /api/v1/products/skus/{sku_id}/cogs` (`cogs >= 0`, isolasi tenant `404` jika SKU bukan milik workspace, mencatat ke `audit_logs`).
    - `POST /api/v1/products/skus/cogs/bulk` (update HPP massal dalam satu transaksi DB dengan isolasi workspace).
    - Menyesuaikan `GET /api/v1/profit/sku` agar menghitung profit bersih menggunakan kolom `cogs` terbaru dari database.
    - Menjaga agar `POST /api/v1/stores/{store_id}/sync` tidak menimpa/mereset `cogs` yang sudah diatur pengguna.
    - Menambahkan unit test komprehensif di `backend/tests/test_sprint7_hpp.py` (86/86 test lulus 100%).
- **Kontrak Aktif**:
  - Endpoint manajemen HPP: `GET /api/v1/products/skus`, `PATCH /api/v1/products/skus/{sku_id}/cogs`, `POST /api/v1/products/skus/cogs/bulk`.
  - Kalkulasi profit per SKU `GET /api/v1/profit/sku` menggunakan `cogs` dari tabel `products_sku`.
  - Sync toko tidak menimpa `cogs`.
- **Tugas Berikutnya**:
  - 1. Menjalankan verifikasi akhir QA / Handoff ke QA & TESTER.
  - 2. Menyiapkan rilis fitur Sprint 7.
- **Risiko / Approval Gate**:
  - HPP/COGS wajib bertipe presisi desimal (`NUMERIC(18,2)` / `Decimal`), penolakan nilai negatif dengan kode 422, dan isolasi ketat per workspace.


- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Selesai Dikerjakan**:
  - Menjalankan seluruh rangkaian tes QA akhir Sprint 6 di `backend/` menggunakan `backend/.venv` (`pytest`):
    - **85/85 tests passed (100% lulus)** termasuk `test_assistant.py`, `test_ai_router.py`, `test_approval_flow.py`, `test_store_permissions.py`, dan `test_credential_safety.py`.
    - Memverifikasi endpoint `POST /api/v1/assistant/chat` merespons dengan benar (`facts`, `burn_facts`, dan usulan `pending_approval`).
    - Memastikan keamanan token OAuth (tidak ada `encrypted_access_token` / `refresh_token` / rahasia yang bocor ke respons LLM atau log).
    - Menguji isolasi multi-tenant (`workspace_A` tidak dapat mengakses atau menyetujui usulan `workspace_B`).
    - Menguji rantai fallback `ai_router.py` (Groq -> Gemini -> OpenRouter -> respons jujur dengan fakta SQL utuh bila semua kunci kosong/gagal).
    - Memverifikasi alur approval (`pending_approval` -> `approved` via `/approve` atau `rejected` via `/cancel`).
- **Kontrak Aktif**:
  - Seluruh endpoint REST API backend dan MCP tool telah teruji stabil dan patuh pada aturan keamanan penulisan/persetujuan mutasi marketplace.
- **Tugas Berikutnya**:
  - 1. Melakukan peninjauan akhir rilis Sprint 6 bersama Manajer Agent.
  - 2. Menyiapkan dokumentasi rilis dan siap untuk transisi ke Sprint berikutnya.
- **Risiko / Approval Gate**:
  - Semua aksi tulis ke marketplace tetap terkunci di balik tabel `approval_actions` dengan verifikasi workspace.



- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter
- **Agent Penerima & Provider Berikutnya**: UI & PROMPT / Groq
- **Selesai Dikerjakan**:
  - Menyusun kerangka Sprint 6: ackend/app/ai_router.py (multi-model dengan fallback), ackend/app/assistant.py (POST /api/v1/assistant/chat), modul prompt multi-bahasa (ackend/prompts/), dan tes integrasi ackend/tests/test_assistant.py.
- **Kontrak Aktif**:
  - Endpoint POST /api/v1/assistant/chat menerima {workspace_id, store_id, message, locale} dan mengembalikan {reply, detected_action, status}.
  - Tabel pproval_actions mencatat usulan aksi tulis dengan status pending_approval tanpa mutasi langsung ke marketplace.
- **Tugas Berikutnya**:
  - 1. Menyusun komponen UI React/TypeScript di rontend/ (bersama Dyad) untuk chat asisten dan kartu konfirmasi approval.
  - 2. Menyempurnakan modul prompt multi-bahasa (id, en, zh).
  - 3. Menghubungkan tombol konfirmasi persetujuan di frontend dengan endpoint approval backend.
- **Risiko / Approval Gate**: 
  - Token OAuth dan kredensial sensitif disensor sebelum dikirim ke LLM.
  - Aksi tulis wajib melalui pproval_actions (pending_approval -> pproved -> executed) dengan verifikasi workspace.
