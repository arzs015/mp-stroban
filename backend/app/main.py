from app.diagnostics.router import router as diagnostics_router
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Muat backend/.env SEBELUM import router/database apa pun membakar nilai
# dari os.environ (database.py membaca DATABASE_URL, utils.py membaca kunci
# enkripsi token, router membaca kredensial partner). override=False agar
# nilai yang sudah disetel shell/CI SELALU menang atas file .env.
load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

import asyncio

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .database import Base, engine, SessionLocal
from .seed import ensure_reviewer_demo_workspace, ensure_default_users

# Import modul models mendaftarkan SELURUH tabel SQLAlchemy ke
# Base.metadata (termasuk marketplace_stores) sebelum startup berjalan.
from .models import ApprovalAction, User, ProductSKU, Order, OrderItem, ReturnRefund, SettlementFeeLine, AdCampaignDaily, AffiliateCommission, WorkspaceToken, AuditLog


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: buat tabel yang belum ada pada database, serta pastikan demo workspace dan jalankan background auto-sync loop."""
    Base.metadata.create_all(bind=engine)
    
    # Pastikan reviewer demo workspace tersedia secara idempoten saat startup (aman untuk Railway/Production)
    try:
        db = SessionLocal()
        try:
            ensure_reviewer_demo_workspace(db)
            ensure_default_users(db)
            cleanup_real_stores_from_demo_workspace(db)
        finally:
            db.close()
    except Exception as e:
        # Jangan gagalkan startup jika tabel belum siap atau terjadi error koneksi awal
        pass

    # Jalankan background auto-sync task
    sync_task = None
    if os.getenv("AUTO_SYNC_ENABLED", "true").lower() not in ("false", "0", "no") and not ("pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST")):
        try:
            sync_task = asyncio.create_task(run_incremental_auto_sync_loop())
        except Exception as e:
            pass

    yield

    if sync_task is not None:
        sync_task.cancel()
        try:
            await sync_task
        except asyncio.CancelledError:
            pass



app = FastAPI(
    title="Shopee & TikTok Shop Management API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Frontend (Dyad/Vite) berjalan di origin berbeda saat pengembangan lokal.
# Mengambil allowed origins dari env CORS_ORIGINS dan ALLOWED_ORIGINS (dipisah koma) dan FRONTEND_URL,
# serta menyertakan https://stroban-ui.vercel.app dan http://localhost:8080 secara default.
raw_cors_origins = os.getenv("CORS_ORIGINS", "")
raw_allowed_origins = os.getenv("ALLOWED_ORIGINS", "")
frontend_env_url = os.getenv("FRONTEND_URL", "")

default_origins = [
    "https://stroban-ui.vercel.app",
    "http://localhost:8080",
    "http://localhost:3000",
    "http://127.0.0.1:8080",
    "http://127.0.0.1:3000",
]

origins_set = set(default_origins)

def _clean_origin(o: str) -> str:
    cleaned = o.strip().strip("'\"").rstrip("/")
    return cleaned

if frontend_env_url:
    clean_fe = _clean_origin(frontend_env_url)
    if clean_fe:
        origins_set.add(clean_fe)

for raw_val in [raw_cors_origins, raw_allowed_origins]:
    if raw_val:
        for origin in raw_val.split(","):
            clean_origin = _clean_origin(origin)
            if clean_origin:
                origins_set.add(clean_origin)

# Pastikan "https://stroban-ui.vercel.app" selalu ada dan bersih
origins_set.add("https://stroban-ui.vercel.app")

allowed_origins_list = list(origins_set)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins_list,
    allow_credentials=True,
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
from .auth_router import router as auth_router  # noqa: E402
from .reads_router import router as reads_router  # noqa: E402
from .sync_router import router as sync_router, run_incremental_auto_sync_loop  # noqa: E402
from .webhooks_router import router as webhooks_router  # noqa: E402
from .mcp.router import router as mcp_router  # noqa: E402
from .products_router import router as products_router  # noqa: E402

app.include_router(oauth_router)
app.include_router(auth_router)
app.include_router(webhooks_router)
app.include_router(approvals_router)
app.include_router(reads_router)
app.include_router(sync_router)
app.include_router(assistant_router)
app.include_router(mcp_router)
app.include_router(products_router)

app.include_router(diagnostics_router)

app.include_router(diagnostics_router)
