- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan**:
  - Memperbarui filter periode dan tampilan grafik di `frontend/stroban-ui/src/components/dashboard/dashboard-summary-view.tsx` serta `src/lib/api.ts` dan i18n (`id`, `en`, `zh`):
    1. **Opsi Filter Periode Baru**: Menambahkan opsi **Hari Ini** (`today`), **7 Hari Terakhir** (`last7`), **30 Hari Terakhir** (`last30`), **Bulan** (`month_pick` dengan `<input type="month">`), **Tahun** (`year_pick` dengan dropdown pilihan tahun), dan **Custom** (`custom`).
    2. **Grafik Tren Adaptif & Kolom Pesanan Toko**:
       - Mengarahkan parameter periode dan rentang tanggal ke backend dengan akurat.
       - Memperbaiki pemetaan kolom **Pesanan** pada tabel **Performa per Toko** (`byStore`) agar membaca field `total_orders` / `totalOrders` / `orders` dari response backend dengan benar (tanpa nilai `0`).
    3. **Lokalisasi i18n (`id`, `en`, `zh`)**: Menambahkan key `periods` (`today`, `last7`, `last30`, `month_pick`, `year_pick`, `custom`) di semua file i18n.
    4. **Verifikasi Build**: Berhasil memverifikasi dengan `npx tsc --noEmit` dan `npm run build` di `frontend/stroban-ui` tanpa error.
- **Kontrak Aktif**:
  - Filter periode dan tampilan ringkasan dashboard frontend terhubung secara mulus dengan endpoint agregasi backend `GET /api/v1/dashboard/summary`.
- **Tugas Berikutnya**:
  - Menyerahkan hasil verifikasi kepada QA & Tester.
- **Risiko / Approval Gate**:
  - Perubahan frontend berdiri di atas API backend yang sudah stabil.


- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini
- **Selesai Dikerjakan**:
  - Menyelesaikan 4 penyempurnaan UI di `frontend/stroban-ui` (branding: Stroban, i18n `id`, `en`, `zh`, tanpa menyentuh backend):
    1. **Tombol "Sinkronkan Semua" (`StoreConnections`)**:
       - Menambahkan tombol **"Sinkronkan Semua"** (atau "Sync All") di sebelah tombol tambah toko (aktif jika ada >= 1 toko terhubung).
       - Saat diklik, menjalankan `syncStore` secara berurutan untuk semua toko aktif, menampilkan progres real-time (`Menyinkronkan X/Y...`), disable tombol selama proses, invalidate seluruh query kunci (`store-connections`, `dashboard-summary`, `profit-sku`, `product-skus`, `ads-burn`), dan memunculkan toast ringkasan sukses/gagal.
    2. **Catatan Status Pesanan (`DashboardSummaryView`)**:
       - Menambahkan catatan teks kecil yang bersih di bawah kartu KPI Omset/Pesanan/Qty yang menjelaskan bahwa angka menghitung pesanan aktif & selesai (`COMPLETED`, `DELIVERED`, `TO_CONFIRM_RECEIVE`, `SHIPPED`, `PROCESSED`) dan mengecualikan pesanan `CANCELLED` & `IN_CANCEL` (mendukung i18n `id`, `en`, `zh`).
    3. **Pengelompokan Sumbu X Grafik Tren Adaptif (`DashboardSummaryView`)**:
       - Saat `period === "year"`: agregasi array `series` harian menjadi **per Bulan & Tahun** (mis. `Des 2025`, `Jan 2026`, dll).
       - Saat `period === "month"`: agregasi array `series` harian menjadi **per Minggu** (mis. `Mgg 1 Des`, `Mgg 2 Des`, dll).
       - Saat `period === "week"`, `"day"`, atau `"custom"`: tetap menampilkan tanggal harian yang rapi.
    4. **Perbaikan 2 Bug Kecil**:
       - Kolom **Pesanan** pada tabel **Performa per Toko** (`by_store`) kini membaca field yang benar dari response API (`total_orders` / `totalOrders` / `orders`) dengan fallback aman tanpa nilai `0`.
       - Menyamakan label **"Select Stores: All Stores"** menjadi **"Pilih Toko: Semua Toko"** (atau terjemahan i18n yang konsisten) saat bahasa aktif `id`.
    5. **Verifikasi Build**: Berhasil memverifikasi dengan `npx tsc --noEmit` dan `npm run build` di `frontend/stroban-ui` tanpa error.
- **Kontrak Aktif**:
  - UI Stroban Commerce AI di `frontend/stroban-ui` diperkaya dengan fitur Sinkronkan Semua, catatan status pesanan, grafik tren adaptif, dan perbaikan label/tabel performa per toko.
- **Tugas Berikutnya**:
  - Menyerahkan hasil pengerjaan kepada QA & Tester atau Manajer Agent untuk verifikasi akhir.
- **Risiko / Approval Gate**:
  - Semua perubahan UI berdiri di atas API frontend/backend yang sudah ada dan telah lulus unit test Python serta TypeScript check / build production.


- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter & Groq
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter & Groq
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Selesai Dikerjakan**:
  - Memperbaiki SyntaxError pada `backend/app/assistant_router.py` (duplikasi definisi `_SYSTEM_PROMPT` yang menyebabkan kesalahan sintaksis).
  - Memastikan `backend/app/assistant_router.py` lolos `python -m py_compile`.
  - Menjalankan suite test `backend/.venv/Scripts/python.exe -m pytest -q` dan seluruh 103 unit test berhasil lulus (**103 passed**).
- **Kontrak Aktif**:
  - File `backend/app/assistant_router.py` bersih dari duplikasi string prompt.
- **Tugas Berikutnya**:
  - Melanjutkan pengembangan / verifikasi berikutnya.
- **Risiko / Approval Gate**:
  - Semua unit test lulus dengan sukses.


- **Selesai Dikerjakan**:
  - Memperbaiki penanganan `shop_id` Shopee pada OAuth callback dan endpoint sync:
    1. **Model `MarketplaceStore`**: Menambahkan kolom permanen `shop_id = Column(Integer, nullable=True)`.
    2. **OAuth Callback Shopee (`backend/app/oauth_router.py`)**: `_store_oauth_tokens` kini menerima `shop_id` dan menyimpannya secara eksplisit ke kolom permanen `shop_id` pada tabel `marketplace_stores`.
    3. **Sync Router (`backend/app/sync_router.py`)**: `_extract_shop_id` membaca `shop_id` langsung dari kolom permanen `store.shop_id`. Jika kosong (baris lama), mengambil ID dari suffix `store_name` ("Shopee Shop <id>") dan langsung menyimpannya balik ke kolom `store.shop_id`.
    4. **Database Migration & Backfill**: Menambahkan kolom `shop_id` pada database SQLite dev `backend/stroban_dev.db` dan melakukan backfill `shop_id = 1573685361` untuk toko `f1adb4a2-9310-4587-9103-843bb392d8a6` dengan aman tanpa merusak token OAuth.
    5. **Unit Test Pytest**: Menambahkan pengujian di `backend/tests/test_sprint4_routers.py` yang memverifikasi bahwa toko Shopee dengan nama toko asli (mis. "Toko Resmi ABC") tetap berhasil sinkronisasi dan token refresh karena membaca dari kolom permanen `shop_id` yang terpisah.
  - Menjalankan `pytest -q`: **88 passed**.
  - Melakukan commit dan push ke `origin/main` dengan pesan: `fix(shopee): persist shop_id on marketplace_stores to prevent 409 sync errors with real store names`.
  - Memastikan file sensitif (`.env`), database dev (`backend/stroban_dev.db`, `test_db_tmp.db`), dan kredensial tidak ikut ter-stage.
- **Kontrak Aktif**:
  - Kolom `shop_id` pada tabel `marketplace_stores` menyimpan shop ID permanen marketplace Shopee.
  - Fungsi `_extract_shop_id` memprioritaskan kolom `store.shop_id`, mencegah error 409 saat sinkronisasi toko Shopee dengan nama toko asli.
- **Tugas Berikutnya**:
  - Melanjutkan iterasi berikutnya bersama Manajer Agent untuk verifikasi operasional dan monitoring sync toko riil.
- **Risiko / Approval Gate**:
  - Seluruh 88 unit test lulus tanpa regresi. Database dev dan kredensial tetap aman di lokal dan tidak terunggah ke repositori.



- **Agent Pengirim & Provider**: Back End & SQL / OpenRouter & Groq
- **Agent Penerima & Provider Berikutnya**: Manajer Agent / Gemini
- **Selesai Dikerjakan**:
  - Menyelesaikan Sprint 8 Ticket S8-01 di backend FastAPI Stroban:
    1. **Nama toko asli dari marketplace** (bukan `Shopee Shop <id>` atau `TikTok Shop ROW_<cipher>`):
       - Shopee: OAuth callback dan `POST /api/v1/stores/{store_id}/sync` memanggil `GET /api/v2/shop/get_shop_info` (signed partner_id + path + timestamp + access_token + shop_id) dan menyimpan `shop_name` ke `store_name`. Jika gagal/kosong, nama asli yang ada tidak ditimpa.
       - TikTok Shop: dari response `GET /authorization/202309/shops`, ambil field `name` toko yang cocok dengan `cipher` dan simpan ke `store_name`. Diperbarui baik di OAuth callback maupun saat sync berjalan.
    2. **Endpoint agregasi dashboard** `GET /api/v1/dashboard/summary?workspace_id=...&store_id=...&period=day|week|month|year|custom&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD`:
       - Isolasi ketat berdasarkan `workspace_id`, filter `store_id` jika diisi.
       - Hitung dengan `decimal.Decimal` (`NUMERIC(18,2)`) dari tabel `orders` dan `order_items` (hindari double counting): `gmv`, `total_orders`, `total_qty_sold`, `series` (array harian), `by_store` (ringkasan per toko), `period`, `start_date`, `end_date`, `currency`.
       - Tidak membocorkan token OAuth, refresh token, cipher, atau secret apa pun.
    3. **Order sync menyimpan tanggal order aktual dan kuantitas item**: order_created_at / timestamp dari marketplace dan qty item sudah tersimpan agar filter day/week/month/year/custom akurat.
    4. **Unit test** di `backend/tests/test_sprint4_routers.py` (`test_sprint8_features_and_dashboard_summary`): mencakup nama toko asli Shopee & TikTok, agregasi GMV/order/qty, filter `store_id`, dan filter `day|week|month|year|custom`.
    5. Menjalankan `pytest -q` di `backend/`: **88 passed** (87 original + 1 baru).
- **Kontrak Aktif**:
  - Endpoint baru: `GET /api/v1/dashboard/summary`.
  - `POST /api/v1/stores/{store_id}/sync` memperbarui `store_name` dari marketplace.
  - OAuth callback memperbarui `store_name` dengan nama toko asli dari marketplace.
- **Tugas Berikutnya**:
  - Commit dan push semua perubahan ke `origin/main`.
- **Risiko / Approval Gate**:
  - Semua perubahan telah lulus `pytest -q` (88 passed). Tidak ada commit/push yang dilakukan.


- **Agent Pengirim & Provider**: QA & TESTER / Groq & Gemini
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


- **Agent Pengirim & Provider**: UI & PROMPT / Groq & Gemini
- **Agent Penerima & Provider Berikutnya**: QA & TESTER / Groq & Gemini (atau Manajer Agent)
- **Selesai Dikerjakan**:
  - Menyelesaikan Sprint 8 Ticket S8-02 di `frontend/stroban-ui` (branding: Stroban, i18n `id`, `en`, `zh`):
    1. **Helper API**: Menambahkan fungsi `getDashboardSummary(...)` di `frontend/stroban-ui/src/lib/api.ts` yang terhubung ke endpoint backend `GET /api/v1/dashboard/summary`.
    2. **Filter Global & Tampilan Dashboard (`DashboardSummaryView` & `Index.tsx`)**:
       - Bar Filter Global yang elegan dan responsif memuat: Dropdown Pilih Toko (Semua Toko + daftar nama toko asli lengkap dengan badge Shopee/TikTok) dan Selector Periode (Hari Ini, Minggu Ini, Bulan Ini, Tahun Ini, Custom dengan date picker `start_date` & `end_date`).
       - Tiga kartu KPI utama: Omset (GMV) dalam format Rupiah (`Rp`), Total Pesanan, dan Kuantitas Terjual.
       - Grafik tren omset harian (`series`) menggunakan Recharts AreaChart serta tabel ringkas performa per toko (`by_store`) dengan nama toko asli.
       - Clean empty state saat data kosong pada rentang waktu/toko yang dipilih.
    3. **Query Invalidation Otomatis (`StoreConnections`)**:
       - Setelah klik **Sinkronkan Sekarang** sukses, frontend otomatis memicu `invalidateQueries` untuk `dashboardSummary`, `storeConnections`, `skuProfit`, `productSkus`, dan `burningAds`, sehingga nama toko asli dan angka ringkasan langsung ter-update tanpa perlu reload halaman.
    4. **Verifikasi Build**: Berhasil memverifikasi dengan `npx tsc --noEmit` dan `npm run build` di `frontend/stroban-ui` tanpa error.
    5. **Aturan Repositori**: Tidak menyentuh file backend dan tidak melakukan `git push`.
- **Kontrak Aktif**:
  - Dashboard utama menampilkan ringkasan data dari endpoint `/api/v1/dashboard/summary` dengan filter global toko dan periode.
  - Sinkronisasi toko otomatis memperbarui seluruh query key terkait di React Query.
- **Tugas Berikutnya**:
  - Menjalankan QA dan tes akhir oleh Agent QA & Tester.
- **Risiko / Approval Gate**:
  - Frontend berhasil di-build tanpa error. Tidak ada file backend yang disentuh dan tidak ada push Git yang dilakukan.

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
