# AGENTS.md — Orkestrasi Multi-Agent Cline + Dyad (Python Backend + React UI)

Dokumen ini menjadi peta kerja utama untuk membangun aplikasi manajemen marketplace bergaya SanasiniAI (konektor MCP dan dashboard operasional untuk **Shopee** serta **TikTok Shop**) menggunakan **Cline di VS Code** dan **Dyad** dalam satu repositori monorepo.

## Pembagian Folder (Anti-Bentrok Cline vs Dyad)

Karena **Dyad** menghasilkan antarmuka **React / TypeScript**, sedangkan backend dan logika bisnis ditulis memakai **Python**, pisahkan folder sejak awal:

```text
nama-proyek/
├── frontend/          # Dikelola bareng Dyad + Agent 3 (React / TypeScript)
├── backend/           # Eksklusif Cline: Python (FastAPI), SQL, OAuth, MCP, router AI
├── .clinerules/       # Rule 4 agent Cline + workflow /handoff-agent
├── memory-bank/       # Catatan proyek & papan serah terima bersama
├── AGENTS.md
└── .env.example
```

Aturan emas: **jangan pernah membuka atau meminta Dyad mengedit folder `backend/`**, dan jangan mengedit file di `frontend/` secara bersamaan di Dyad dan Cline sebelum commit Git selesai.

## Daftar Agent (Toggle di Panel Rules Cline)

Aktifkan `00-shared-marketplace-core.md` setiap saat, lalu aktifkan **satu** file peran sesuai tahap pengerjaan:

| No | Agent | File Rule | Mode Cline Utama | Provider API Utama | Area Folder & Fokus |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Manajer Agent** | `.clinerules/01-manajer-agent.md` | `Plan` (utama), `Act` (update spec) | **Gemini** | Seluruh repo: arsitektur, kontrak OpenAPI/MCP, pemecahan tiket |
| 2 | **Back End & SQL** | `.clinerules/02-backend-sql-agent.md` | `Act` | **OpenRouter** & **Groq** | `backend/`: Python (FastAPI), PostgreSQL, OAuth Shopee/TikTok, profit per SKU, approval queue, MCP server |
| 3 | **UI & PROMPT** | `.clinerules/03-ui-prompt-agent.md` | `Act` | **Groq** & **Gemini** | `frontend/` (bareng Dyad) & `backend/prompts/`: UI dashboard, kartu konfirmasi, prompt AI ID/EN/ZH |
| 4 | **QA & TESTER** | `.clinerules/04-qa-tester-agent.md` | `Act` | **Groq** & **Gemini** | `backend/tests/`: `pytest`, mock API, uji isolasi tenant, audit approval gate & profit per SKU |

## Alur Serah Terima Antar-Agent

1. Mulai di **Manajer Agent** (`Plan Mode`, provider **Gemini**) untuk memecah fitur menjadi kontrak REST/OpenAPI dan MCP tool di `memory-bank/activeContext.md`.
2. Aktifkan `02-backend-sql-agent.md` (`Act Mode`, **OpenRouter** atau **Groq**) untuk membangun skema SQL dan endpoint Python di `backend/`.
3. Jalankan `/handoff-agent` lalu commit Git.
4. Bangun/rapikan tampilan React di `frontend/` lewat **Dyad** (atau aktifkan `03-ui-prompt-agent.md` di Cline untuk menyambungkan endpoint API dan menyusun modul prompt Python di `backend/prompts/`).
5. Jalankan `/handoff-agent`, aktifkan `04-qa-tester-agent.md` (`Act Mode`, **Groq** atau **Gemini**) untuk menjalankan `pytest` dengan mock Shopee, TikTok Shop, Gemini, Groq, dan OpenRouter.
6. Kembali ke **Manajer Agent** untuk meninjau hasil QA sebelum lanjut ke fitur berikutnya.
