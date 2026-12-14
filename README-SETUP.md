# Panduan Pasang & Pakai 4 Agent Cline + Dyad (Backend Python)

## 1. Pasang ke Folder Proyek
Ekstrak seluruh isi arsip ini ke root folder proyek VS Code kamu, lalu siapkan dua folder terpisah (`frontend/` untuk Dyad dan `backend/` untuk Python):

```text
nama-proyek/
├── AGENTS.md
├── .env.example
├── frontend/               # Dibuka/diedit bareng Dyad (React + TypeScript)
├── backend/                # Eksklusif Cline (Python FastAPI, SQL, OAuth, MCP)
├── .clinerules/
│   ├── 00-shared-marketplace-core.md
│   ├── 01-manajer-agent.md
│   ├── 02-backend-sql-agent.md
│   ├── 03-ui-prompt-agent.md
│   ├── 04-qa-tester-agent.md
│   └── workflows/
│       └── handoff-agent.md
└── memory-bank/
    ├── projectbrief.md
    └── activeContext.md
```

## 2. Siapkan API Key (Gemini, Groq, OpenRouter)
Masukkan kunci masing-masing provider di pengaturan **API Provider** pada Cline (dan di Dyad untuk membuat UI `frontend/`):
1. **Google Gemini**: dipakai utama bersama **Manajer Agent** (`Plan Mode`) untuk menyusun arsitektur, kontrak OpenAPI/MCP, dan audit lintas modul bersama **QA & TESTER**.
2. **OpenRouter**: dipakai utama bersama **Back End & SQL** (`Act Mode`) saat menulis migrasi SQL, adapter OAuth Shopee/TikTok, dan endpoint Python FastAPI.
3. **Groq**: dipakai utama bersama **UI & PROMPT** serta **QA & TESTER** (`Act Mode`) untuk iterasi cepat (integrasi UI, prompt routing JSON, validator Pydantic, dan `pytest`).

Untuk aplikasi Python yang kamu bangun, salin `.env.example` menjadi `.env` lalu isi `GEMINI_API_KEY`, `GROQ_API_KEY`, dan `OPENROUTER_API_KEY` secara lokal tanpa mengunggahnya ke Git.

## 3. Urutan Menjalankan Sesi Pertama
1. Di popover `.clinerules` (bawah kotak chat Cline), nyalakan `00-shared-marketplace-core.md` dan `01-manajer-agent.md` (matikan `02`, `03`, dan `04`).
2. Pilih mode **Plan** dan provider **Gemini**, lalu kirim:
   > Baca `AGENTS.md`, `memory-bank/projectbrief.md`, dan `memory-bank/activeContext.md`. Susun ERD awal PostgreSQL serta daftar endpoint FastAPI dan tool MCP untuk Shopee & TikTok Shop, lalu buat tiket pertama untuk Back End & SQL.
3. Ketik `/handoff-agent` setelah rencana disetujui.
4. Matikan `01`, nyalakan `02`, pilih mode **Act** dengan **OpenRouter** (atau **Groq**) untuk membangun `backend/` dengan Python.
5. Setelah commit Git, buat/rapikan tampilan React di `frontend/` lewat **Dyad**, sambungkan ke API Python serta susun prompt di `backend/prompts/` memakai `03`, lalu jalankan pengujian `pytest` memakai `04`.
