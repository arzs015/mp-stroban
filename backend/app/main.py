from pathlib import Path

from dotenv import load_dotenv

# Muat backend/.env SEBELUM import router/database apa pun membakar nilai
# dari os.environ (database.py membaca DATABASE_URL, utils.py membaca kunci
# enkripsi token, router membaca kredensial partner). override=False agar
# nilai yang sudah disetel shell/CI SELALU menang atas file .env.
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .database import Base, engine

# Import modul models mendaftarkan SELURUH tabel SQLAlchemy ke
# Base.metadata (termasuk marketplace_stores) sebelum startup berjalan.
from .models import ApprovalAction


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: buat tabel yang belum ada pada database yang dipakai.

    `create_all` bersifat idempotent — tabel yang sudah ada dibiarkan,
    sehingga database SQLite lokal baru (mis. stroban_dev.db) langsung
    siap dipakai tanpa langkah pembuatan tabel manual.
    """
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Shopee & TikTok Shop Management API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Frontend (Dyad/Vite) berjalan di origin berbeda saat pengembangan lokal.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

ALLOWED_ACTION_TYPES = {
    "update_price",
    "update_stock",
    "update_ad_budget",
    "pause_ads",
    "resume_ads",
}


class ApprovalActionCreate(BaseModel):
    workspace_id: str
    store_id: str
    action_type: str
    payload_before: Dict[str, Any]
    payload_after: Dict[str, Any]
    idempotency_key: str


class ApprovalActionResponse(BaseModel):
    id: str
    workspace_id: str
    store_id: str
    action_type: str
    payload_before: Dict[str, Any]
    payload_after: Dict[str, Any]
    status: str
    idempotency_key: str
    created_at: datetime

    class Config:
        from_attributes = True


def _to_response(record: ApprovalAction) -> ApprovalActionResponse:
    return ApprovalActionResponse(
        id=record.id,
        workspace_id=record.workspace_id,
        store_id=record.store_id,
        action_type=record.action_type,
        payload_before=record.payload_before,
        payload_after=record.payload_after,
        status=record.status,
        idempotency_key=record.idempotency_key,
        created_at=record.created_at,
    )


@app.get("/health")
@app.get("/api/v1/health")
def health_check():
    # /api/v1/health: alias kompatibilitas untuk modal konfigurasi frontend.
    return {"status": "healthy", "service": "backend-api"}


# --- Router Sprint 1-4 (didaftarkan di akhir agar imports tidak sirkuler) -----
from .approvals_router import router as approvals_router  # noqa: E402
from .assistant_router import router as assistant_router  # noqa: E402
from .oauth_router import router as oauth_router  # noqa: E402
from .reads_router import router as reads_router  # noqa: E402
from .sync_router import router as sync_router  # noqa: E402
from .webhooks_router import router as webhooks_router  # noqa: E402
from .mcp.router import router as mcp_router  # noqa: E402
from .products_router import router as products_router  # noqa: E402

app.include_router(oauth_router)
app.include_router(webhooks_router)
app.include_router(approvals_router)
app.include_router(reads_router)
app.include_router(sync_router)
app.include_router(assistant_router)
app.include_router(mcp_router)
app.include_router(products_router)