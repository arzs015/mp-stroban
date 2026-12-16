"""MCP Server & Bearer Token per Workspace (Backend/SQL Agent S5-01).

- Header Authorization: Bearer <token> diverifikasi terhadap hash SHA-256 di
  tabel workspace_tokens; token mentah TIDAK PERNAH disimpan/dicatat log.
- Tool read_* hanya membaca data milik workspace terautentikasi (isolasi tenant).
- propose_write_action HANYA membuat record pending_approval + ringkasan dampak.
- execute_approved_action wajib status approved dan belum kedaluwarsa
  (TTL mengikuti APPROVAL_TTL_HOURS = 72 jam, sama seperti approvals_router).
- Field uang sensitif tidak pernah masuk log; respons hanya berisi hasil aman.
"""
import hashlib
import hmac
import logging
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from ..approvals_router import APPROVAL_TTL_HOURS
from ..database import get_db
from ..models import (
    AdCampaignDaily,
    ApprovalAction,
    MarketplaceStore,
    ProductSKU,
    Workspace,
    WorkspaceToken,
)
from ..reads_router import _num, _sku_profit_row

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])


def verify_workspace_bearer(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Workspace:
    """Verifikasi Bearer token workspace dari hash SHA-256 di database dengan constant-time comparison."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer token",
        )
    raw_token = authorization[len("Bearer "):].strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Empty Bearer token"
        )
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    all_tokens = db.query(WorkspaceToken).all()
    matched_record = None
    for record in all_tokens:
        if record.token_hash and hmac.compare_digest(record.token_hash, token_hash):
            matched_record = record
            break
    if matched_record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid workspace token",
        )
    workspace = (
        db.query(Workspace).filter(Workspace.id == matched_record.workspace_id).first()
    )
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Associated workspace not found",
        )
    return workspace


@router.get("/read_sku_profit")
def mcp_read_sku_profit(
    store_id: Optional[str] = None,
    workspace: Workspace = Depends(verify_workspace_bearer),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Tool MCP read_sku_profit: profit bersih per SKU milik workspace caller."""
    stores = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id == workspace.id
    )
    if store_id:
        stores = stores.filter(MarketplaceStore.id == store_id)
    out: List[Dict[str, Any]] = []
    for store in stores.all():
        for sku in db.query(ProductSKU).filter(
            ProductSKU.store_id == store.id
        ).all():
            out.append(_sku_profit_row(db, sku, store))
    return out


@router.get("/read_ad_burn")
def mcp_read_ad_burn(
    store_id: Optional[str] = None,
    workspace: Workspace = Depends(verify_workspace_bearer),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Tool MCP read_ad_burn: pengeluaran iklan harian milik workspace caller."""
    stores = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id == workspace.id
    )
    if store_id:
        stores = stores.filter(MarketplaceStore.id == store_id)
    store_map = {s.id: s for s in stores.all()}
    if not store_map:
        return []
    rows = (
        db.query(AdCampaignDaily)
        .filter(AdCampaignDaily.store_id.in_(list(store_map.keys())))
        .order_by(AdCampaignDaily.spend.desc())
        .all()
    )
    out: List[Dict[str, Any]] = []
    for ad in rows:
        spend = Decimal(str(ad.spend or 0))
        gmv = Decimal(str(ad.gmv or 0))
        roas = (gmv / spend) if spend > 0 else Decimal("0")
        cir = ((spend / gmv) * Decimal("100")) if gmv > 0 else Decimal("0")
        store = store_map.get(ad.store_id)
        out.append({
            "id": ad.id,
            "campaign": ad.campaign_name,
            "platform": store.platform if store else "shopee",
            "shop": store.store_name if store else "",
            "spend": _num(spend),
            "gmv": _num(gmv),
            "roas": _num(roas),
            "cir": _num(cir),
        })
    return out


@router.post("/propose_write_action")
def mcp_propose_write_action(
    payload: Dict[str, Any],
    workspace: Workspace = Depends(verify_workspace_bearer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    store_id = payload.get("store_id")
    action_type = payload.get("action_type")
    payload_before = payload.get("payload_before") or {}
    payload_after = payload.get("payload_after") or {}
    idempotency_key = payload.get("idempotency_key")
    if not store_id or not action_type or not idempotency_key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Missing store_id, action_type, or idempotency_key",
        )
    store = db.query(MarketplaceStore).filter(
        MarketplaceStore.id == store_id,
        MarketplaceStore.workspace_id == workspace.id,
    ).first()
    if store is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found in workspace")
    existing = db.query(ApprovalAction).filter(ApprovalAction.idempotency_key == idempotency_key).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="idempotency_key already used")
    record = ApprovalAction(
        workspace_id=workspace.id,
        store_id=store.id,
        action_type=action_type,
        payload_before=payload_before,
        payload_after=payload_after,
        status="pending_approval",
        idempotency_key=idempotency_key,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return {
        "id": record.id,
        "status": record.status,
        "action_type": record.action_type,
        "impact_summary": {"before": payload_before, "after": payload_after},
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


@router.post("/execute_approved_action/{action_id}")
def mcp_execute_approved_action(
    action_id: str,
    workspace: Workspace = Depends(verify_workspace_bearer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    record = db.query(ApprovalAction).filter(
        ApprovalAction.id == action_id,
        ApprovalAction.workspace_id == workspace.id,
    ).first()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval action not found")
    if record.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot execute approval in status '{record.status}'; must be 'approved'",
        )
    now = datetime.now(timezone.utc)
    created = record.created_at
    if created is not None:
        created_aware = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
        if now > created_aware + timedelta(hours=APPROVAL_TTL_HOURS):
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="approval expired")
    record.status = "executed"
    record.executed_at = now
    db.commit()
    db.refresh(record)
    return {
        "success": True,
        "id": record.id,
        "status": record.status,
        "executed_at": record.executed_at.isoformat(),
        "action_type": record.action_type,
    }

