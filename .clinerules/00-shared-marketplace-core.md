# Core Rules — Aplikasi Manajemen Shopee & TikTok Shop (Always On)

Rule ini wajib aktif bersama agent mana pun yang sedang dipilih.

## Domain Produk
Aplikasi ini mengelola toko **Shopee** dan **TikTok Shop** (termasuk antarmuka web dan endpoint MCP server untuk klien AI eksternal) dengan cakupan utama:
- Pembacaan data toko: pesanan, retur/refund, produk, stok, harga, promosi, ulasan, afiliasi, Shopee Ads, dan kampanye TikTok GMV Max.
- Analisis **profit bersih per SKU** setelah dikurangi HPP (COGS), biaya admin/komisi marketplace, biaya layanan/ongkir penjual, komisi afiliasi, dan belanja iklan.
- Perubahan operasional berisiko (ubah harga, ubah stok, ubah anggaran iklan, ubah target ROAS, pause/resume kampanye).

## Prinsip Keamanan & Akurasi Wajib
1. **OAuth Resmi, Tanpa Password Seller**: Koneksi ke Shopee dan TikTok Shop wajib memakai alur OAuth Partner API resmi. Token akses dan refresh token wajib dienkripsi saat disimpan di database dan tidak pernah dicatat ke log.
2. **Approval Wajib Sebelum Aksi Tulis**: Tidak boleh ada endpoint, job, atau tool MCP yang langsung mengubah harga, stok, atau iklan di marketplace tanpa record persetujuan eksplisit dari pengguna (`pending_approval` -> `approved` -> `executed`).
3. **Presisi Keuangan**: Nilai uang wajib memakai tipe numerik presisi (`NUMERIC(18,2)` atau integer satuan terkecil sesuai mata uang), bukan `FLOAT`. Sertakan `currency` dan `timezone` toko pada setiap transaksi dan laporan profit.
4. **Idempotensi & Batas Rate API**: Setiap eksekusi aksi tulis ke marketplace wajib membawa `idempotency_key` dan mencatat request/response ter-sanitasi pada tabel audit.
5. **Kesiapan Multi-Bahasa**: Teks yang tampil ke pengguna dan template respons AI harus mendukung pemisahan locale (`id`, `en`, `zh`) sejak awal.
6. **Kerahasiaan Kredensial**: API key **Gemini**, **Groq**, **OpenRouter**, serta kredensial Partner API Shopee/TikTok hanya dibaca dari environment variable (`process.env` / `os.environ`). Jangan pernah menulis kunci asli ke kode, test, atau file Markdown.
