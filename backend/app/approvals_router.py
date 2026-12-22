"""Router approval (Sprint 1-4): list, propose (lama), approve, cancel.

State machine wajib: pending_approval -> approved -> executed.
- propose HANYA membuat pending_approval (tidak pernah mengeksekusi).
- approve: pending_approval -> approved saja; TIDAK PERNAH langsung executed.
- cancel dari pending_approval/approved -> rejected.
- executed hanya boleh diterbitkan eksekusi marketplace sesungguhnya di masa
  depan (setelah approved); router ini tidak pernah menulis executed.
Skema ApprovalActionResponse dipertahankan persis (dijaga tes kredensial QA).
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .database import get_db
from .auth_router import get_current_user
from .models import ApprovalAction, AuditLog, MarketplaceStore, User, Workspace

# Schema & konstanta lama tetap didefinisikan di main.py (kontrak tes Sprint 2);
# modul ini hanya mereferensikannya ulang agar tidak ada duplikasi definisi.
from .main import (  # noqa: E402
    ALLOWED_ACTION_TYPES,
    ApprovalActionCreate,
    ApprovalActionResponse,
    _to_response,
)

router = APIRouter(tags=["approvals"])

APPROVAL_TTL_HOURS = 72


def _audit(db: Session, workspace_id: Any, action: str, payload: Dict[str, Any], code: int) -> None:
    db.add(
        AuditLog(
            workspace_id=str(workspace_id) if workspace_id is not None else None,
            action=action,
            request_payload=payload,
            status_code=code,
        )
    )


def _display_value(payload: Dict[str, Any]) -> str:
    for key in ("value", "price", "stock", "budget", "daily_budget", "status", "target_value"):
        if payload.get(key) is not None:
            return str(payload[key])
    return ""


def _serialize_ui(record: ApprovalAction, store_name: str, platform: str) -> Dict[str, Any]:
    """Bentuk ramah UI (camelCase) di samping snake_case backend.

    Frontend mapApprovalRecord menerima keduanya; field snake_case mentah
    juga disertakan agar kontrak backend lama tidak berubah.
    """
    payload_before = record.payload_before or {}
    payload_after = record.payload_after or {}
    return {
        "id": record.id,
        "workspace_id": record.workspace_id,
        "store_id": record.store_id,
        "action_type": record.action_type,
        "payload_before": payload_before,
        "payload_after": payload_after,
        "status": record.status,
        "idempotency_key": record.idempotency_key,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "executed_at": record.executed_at.isoformat() if record.executed_at else None,
        "workspaceId": record.workspace_id,
        "storeId": record.store_id,
        "shop": store_name,
        "platform": platform,
        "target": str(
            payload_after.get("target")
            or payload_after.get("sku")
            or payload_after.get("sku_code")
            or payload_after.get("campaign")
            or payload_after.get("campaign_name")
            or ""
        ),
        "actionType": record.action_type,
        "oldValue": _display_value(payload_before),
        "newValue": _display_value(payload_after),
        "expiresAt": None,
        "aiReason": str(payload_after.get("reason") or payload_before.get("reason") or ""),
        "idempotencyKey": record.idempotency_key,
        "executedAt": record.executed_at.isoformat() if record.executed_at else None,
        "isDemo": False,
    }


@router.post(
    "/api/v1/approvals/propose",
    response_model=ApprovalActionResponse,
    status_code=status.HTTP_201_CREATED,
)
def propose_action(action: ApprovalActionCreate, db: Session = Depends(get_db)):
    """Endpoint lama Sprint 2 — dipertahankan persis agar tes lama tetap lulus."""
    existing = db.query(ApprovalAction).filter(
        ApprovalAction.idempotency_key == action.idempotency_key
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="idempotency_key already used",
        )
    workspace = db.query(Workspace).filter(Workspace.id == action.workspace_id).first()
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="workspace not found"
        )
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == action.store_id).first()
    if store is None or store.workspace_id != workspace.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="store not found"
        )
    if action.action_type not in ALLOWED_ACTION_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="unsupported action_type",
        )
    record = ApprovalAction(
        workspace_id=action.workspace_id,
        store_id=action.store_id,
        action_type=action.action_type,
        payload_before=action.payload_before,
        payload_after=action.payload_after,
        status="pending_approval",
        idempotency_key=action.idempotency_key,
    )
    db.add(record)
    db.flush()
    _audit(
        db,
        action.workspace_id,
        "propose_approval",
        {"idempotency_key": action.idempotency_key, "action_type": action.action_type},
        status.HTTP_201_CREATED,
    )
    db.commit()
    db.refresh(record)
    return _to_response(record)


@router.get("/api/v1/approvals")
def list_approvals(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Daftar usulan untuk UI (paling baru dulu). Wajib memfilter ketat berdasarkan current_user.workspace_id."""
    effective_ws_id = current_user.workspace_id
    if workspace_id and str(workspace_id) != str(effective_ws_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: workspace_id mismatch with current user workspace"
        )

    query = db.query(ApprovalAction).order_by(ApprovalAction.created_at.desc())
    query = query.filter(ApprovalAction.workspace_id == str(effective_ws_id))

    if store_id:
        store_check = db.query(MarketplaceStore).filter(
            MarketplaceStore.id == store_id,
            MarketplaceStore.workspace_id == str(effective_ws_id)
        ).first()
        if not store_check:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: store does not belong to current user workspace"
            )
        query = query.filter(ApprovalAction.store_id == store_id)

    if status_filter:
        query = query.filter(ApprovalAction.status == status_filter)

    records = query.limit(limit).all()
    out: List[Dict[str, Any]] = []
    for rec in records:
        store = db.query(MarketplaceStore).filter(MarketplaceStore.id == rec.store_id).first()
        out.append(
            _serialize_ui(
                rec,
                store.store_name if store else "",
                store.platform if store else "shopee",
            )
        )
    return out


def _get_or_404(db: Session, approval_id: str) -> ApprovalAction:
    record = db.query(ApprovalAction).filter(ApprovalAction.id == approval_id).first()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval not found")
    return record


@router.post("/api/v1/approvals/{approval_id}/approve")
def approve_action(approval_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Setujui usulan: pending_approval -> approved. TIDAK PERNAH langsung executed."""
    record = _get_or_404(db, approval_id)
    now = datetime.now(timezone.utc)
    created = record.created_at
    if created is not None:
        created_aware = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
        if now > created_aware + timedelta(hours=APPROVAL_TTL_HOURS):
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="approval expired")
    if record.status != "pending_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"cannot approve approval in status {record.status}",
        )
    record.status = "approved"
    _audit(
        db,
        record.workspace_id,
        "approve_approval",
        {"approval_id": record.id, "idempotency_key": record.idempotency_key},
        status.HTTP_200_OK,
    )
    db.commit()
    db.refresh(record)
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == record.store_id).first()
    return _serialize_ui(record, store.store_name if store else "", store.platform if store else "shopee")


@router.post("/api/v1/approvals/{approval_id}/cancel")
def cancel_action(approval_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Batalkan/tolak usulan: pending_approval|approved -> rejected."""
    record = _get_or_404(db, approval_id)
    if record.status not in ("pending_approval", "approved"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"cannot cancel approval in status {record.status}",
        )
    record.status = "rejected"
    _audit(
        db,
        record.workspace_id,
        "cancel_approval",
        {"approval_id": record.id, "idempotency_key": record.idempotency_key},
        status.HTTP_200_OK,
    )
    db.commit()
    db.refresh(record)
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == record.store_id).first()
    return _serialize_ui(record, store.store_name if store else "", store.platform if store else "shopee")


