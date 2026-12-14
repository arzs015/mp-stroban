# Project Brief

## Visi Produk
Membangun aplikasi manajemen marketplace **Shopee** dan **TikTok Shop** (terinspirasi alur kerja konektor MCP dan analitik seller seperti SanasiniAI) dengan fitur inti:
- Koneksi multi-toko melalui OAuth resmi Shopee dan TikTok Shop (tanpa menyimpan password seller).
- Pembacaan pesanan, retur, produk, stok, harga, promosi, ulasan, afiliasi, Shopee Ads, dan TikTok GMV Max.
- Perhitungan profit bersih per SKU setelah biaya marketplace, ongkir penjual, afiliasi, dan iklan.
- Langkah persetujuan (approval) eksplisit sebelum setiap perubahan harga, stok, budget iklan, target ROAS, atau status kampanye.
- Antarmuka multi-bahasa (`id`, `en`, `zh`) serta orkestrasi AI internal berbasis **Gemini**, **Groq**, dan **OpenRouter**.

## Keputusan Stack (Terkunci)
- Alat Coding & UI: **Cline di VS Code** (4 agent) + **Dyad** (khusus folder `frontend/`)
- Bahasa & Framework Backend: **Python** (**FastAPI** + Pydantic untuk validasi kontrak) di folder `backend/`
- Database SQL: **PostgreSQL** (migrasi SQL bernomor + tipe `Decimal` / `NUMERIC(18,2)` untuk uang)
- Framework Frontend: **React + TypeScript** (dihasilkan/diedit bersama Dyad di folder `frontend/`, memanggil REST API Python)
- Pengujian Otomatis: **`pytest`** di `backend/tests/` dengan mock API (tanpa menyentuh toko produksi)
