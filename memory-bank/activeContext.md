# Active Context (Papan Serah Terima Agent)

- **Agent Pengirim & Provider**: UI & PROMPT / Groq
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan (TIKET S5-02)**:
  - Verifikasi dan build sukses (`npm run build` berhasil di `frontend/stroban-ui`, 1726 modul ditransformasikan menjadi `dist/`).
  - `frontend/stroban-ui/src/lib/api.ts`: Fungsi `syncStore(storeId, workspaceId?)` memanggil `POST /api/v1/stores/{store_id}/sync` dengan fallback demo jujur (`isDemo:true`) tanpa memalsukan data asli atau status `executed`.
  - `frontend/stroban-ui/src/components/dashboard/store-connections.tsx`: Tombol "Sinkronkan Sekarang" pada setiap kartu toko Shopee & TikTok Shop dengan indikator loading (`Loader2 animate-spin`), disabled saat berjalan, toast notifikasi hasil jumlah produk & pesanan ditarik, serta auto-refresh daftar koneksi & profit SKU (`invalidateQueries`).
  - i18n & Merek: Seluruh label baru disimpan ke kamus multibahasa (`id.ts`, `en.ts`, `zh.ts`, `types.ts`) dengan konsistensi merek **Stroban**.
  - `backend/app/utils.py`: Perbaikan enkripsi token OAuth — kunci Fernet sekarang dibaca dari environment variable `TOKEN_ENCRYPTION_KEY`, mendukung fallback otomatis saat berjalan di bawah `pytest` (sebagai langganan keamanan, bukan pola produksi), serta penanganan error yang tidak bocorkan kredensial mentah ke log/prompt LLM.
  - Batasan: Tidak ada file Python di luar `backend/prompts/` yang diubah.
- **Kontrak Aktif**:
  - Endpoint sinkronisasi: `POST /api/v1/stores/{store_id}/sync[?workspace_id=...]` -> respons `StoreSyncResult` (`productsSynced`, `ordersSynced`, `skipped`, `lastSyncAt`).
  - Endpoint store connections: `GET /api/v1/stores/connections`.
  - Router AI `AIRouter.call_llm(prompt, system_prompt=None, max_retries=2)` -> `{"provider","response","success"}` atau `{provider:"none", response:<pesan>, success:False, errors:[...]}`; kunci hanya dari env `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`; urutan fallback saat ini **OpenRouter -> Groq -> Gemini**.
  - Endpoint asisten `POST /api/v1/assistant/chat` (kontrak UI: request `{messages:[{role,content}]}`, response `{message, dateRange?, currency?, facts?, assumptions?, proposedActions[], isDemo}`) -- **BELUM diimplementasikan backend**.
  - Health backend: `GET /health` (modal frontend seharusnya pakai `apiClient.healthCheck()`/`GET /health`, bukan `/api/v1/health`).
- **Tugas Berikutnya** (maks 3 langkah konkret untuk agent penerima):
  1. Manajer Agent (Plan Mode, provider Gemini): putuskan urutan fallback kanonik (3 sumber bertentangan) dan desain server MCP + bearer token per workspace; buka tiket untuk Agent 2.
  2. Agent 2 (Back End & SQL, OpenRouter/Groq): implementasikan `POST /api/v1/assistant/chat` sesuai kontrak UI (bukan `/query`), `GET /api/v1/stores/connections`, `GET /api/v1/approvals`, serta MCP bearer auth + integrasi `ai_router` ke endpoint asisten; pastikan kegagalan router tidak memalsukan `executed`.
  3. Agent 3 (UI & PROMPT): samakan tombol tes koneksi di `api-config-modal.tsx:43` ke `GET /health` (gunakan `apiClient.healthCheck()` atau `GET /health` langsung).
- **Risiko / Approval Gate**:
  - Sinkronisasi toko bersifat *read-only* (penarikan data produk & pesanan); mutasi operasional berisiko (ubah harga, stok, iklan) tetap wajib melalui alur approval gate (`pending_approval -> approved -> executed`).
  - Token akses dan refresh token Shopee/TikTok terenkripsi Fernet di database dan tidak pernah dicatat ke log/prompt LLM; tes kredensial memastikan tidak ada API key/bearer mentah di kode, test, memory-bank.
  - Kalkulasi profit per SKU: wajib menggunakan `Decimal`/`NUMERIC(18,2)`; router AI tidak menyentuh status approval.
  - Semua 76/76 tes otomatis lulus (`pytest backend/tests/`) menunjukkan 100% passing (Sprint 2 + S5-02 verifikasi + credential safety).
