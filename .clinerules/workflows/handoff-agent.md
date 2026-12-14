# Workflow: Handoff Antar-Agent (`/handoff-agent`)

Jalankan workflow ini sebelum mengganti toggle agent di Cline atau sebelum mengganti provider API (**Gemini**, **Groq**, **OpenRouter**).

1. Baca `memory-bank/activeContext.md` dan periksa daftar file yang baru diubah pada sesi ini.
2. Perbarui `memory-bank/activeContext.md` secara ringkas dengan bagian berikut:
   - **Agent Pengirim & Provider**: (contoh: `Back End & SQL` / `OpenRouter`)
   - **Agent Penerima & Provider Berikutnya**: (contoh: `UI & PROMPT` / `Groq`)
   - **Selesai Dikerjakan**: daftar file, migrasi SQL, endpoint, atau prompt yang sudah selesai beserta status tesnya.
   - **Kontrak Aktif**: nama tabel/kolom, endpoint API, atau MCP tool beserta skema input/output yang harus dipakai agent berikutnya.
   - **Tugas Berikutnya**: maksimal 3 langkah konkret untuk agent penerima.
   - **Risiko / Approval Gate**: catatan khusus terkait keamanan OAuth, kalkulasi profit per SKU, atau konfirmasi aksi tulis.
3. Pastikan tidak ada API key, token OAuth, atau kredensial mentah yang tertulis di `memory-bank/activeContext.md`.
4. Berikan ringkasan 3 baris kepada pengguna dan sarankan toggle rule mana yang perlu diaktifkan berikutnya.
