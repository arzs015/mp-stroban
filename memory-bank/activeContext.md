- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan**:
  - Menyelesaikan Sprint 6 Ticket 3 di `frontend/stroban-ui`:
    - Memperbarui `assistant-chat.tsx` untuk menampilkan ringkasan fakta SQL dari backend (`facts` untuk profit SKU dan `burn_facts` / fakta iklan boros) secara rapi dan terstruktur, beserta indikator jujur (`isDemo` / `provider` status) bila AI sedang fallback atau menggunakan mode simulasi.
    - Menambahkan kartu konfirmasi `pending_approval` otomatis di bawah pesan asisten ketika respons memuat usulan aksi tulis (`proposedActions` dengan `approval_id` / `actionType`), memuat nama toko, platform, target SKU/kampanye, nilai lama vs nilai baru, masa berlaku (`expiresAt`), serta tombol **Setujui & Terapkan** (`POST /api/v1/approvals/{id}/approve`) dan **Batalkan** (`POST /api/v1/approvals/{id}/cancel`).
    - Memastikan tidak ada mutasi marketplace langsung dan status `executed` tidak dipalsukan dalam mode demo.
    - Menambahkan seluruh label teks baru ke dalam kamus i18n (`id.ts`, `en.ts`, `zh.ts`, dan `types.ts`).
    - Memverifikasi `npx tsc --noEmit` dan `npm run build` sukses tanpa error.
- **Kontrak Aktif**:
  - `POST /api/v1/assistant/chat` merespons dengan `{ message, dateRange, currency, facts, burn_facts, assumptions, proposedActions, isDemo, provider }`.
  - Endpoint persetujuan `/api/v1/approvals/{id}/approve` dan `/api/v1/approvals/{id}/cancel` mengelola transisi status `pending_approval` -> `approved` / `rejected`.
- **Tugas Berikutnya**:
  - 1. Mengaktifkan `04-qa-tester-agent.md` (`Act Mode`, Groq / Gemini) untuk menjalankan pengujian end-to-end (`pytest`) terhadap seluruh komponen backend dan integrasi AI router.
  - 2. Memastikan pengujian mock Shopee, TikTok Shop, Gemini, Groq, dan OpenRouter berjalan stabil.
  - 3. Meninjau kesiapan rilis Sprint 6.
- **Risiko / Approval Gate**:
  - Kredensial OAuth dan API key dijaga ketat di backend melalui environment variable.
  - Aksi tulis wajib melalui antrean approval eksplisit pengguna.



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
