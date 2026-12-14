import uuid
from datetime import datetime
from typing import Any, Dict
from fastapi import FastAPI, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from .database import get_db
from .models import ApprovalAction, Workspace, MarketplaceStore, AuditLog
from .models import ApprovalAction, Workspace, MarketplaceStore, AuditLog, ProductSKU, OrderItem, ReturnRefund, SettlementFeeLine, AdCampaignDaily, AffiliateCommission
from .profit import calculate_sku_net_profit
from decimal import Decimal


app = FastAPI(
    title="Shopee & TikTok Shop Management API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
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
def health_check():
    return {"status": "healthy", "service": "backend-api"}


@app.post(
    "/api/v1/approvals/propose",
    response_model=ApprovalActionResponse,
    status_code=status.HTTP_201_CREATED,
)
def propose_action(action: ApprovalActionCreate, db: Session = Depends(get_db)):
    # Idempotency check
    existing = db.query(ApprovalAction).filter(
        ApprovalAction.idempotency_key == action.idempotency_key
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="idempotency_key already used",
        )
    # Validate workspace exists
    workspace = db.query(Workspace).filter(Workspace.id == action.workspace_id).first()
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="workspace not found"
        )
    # Validate store exists and belongs to workspace
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == action.store_id).first()
    if store is None or store.workspace_id != workspace.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="store not found"
        )
    # Validate action_type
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
    db.add(
        AuditLog(
            workspace_id=action.workspace_id,
            action="propose_approval",
            request_payload={
                "idempotency_key": action.idempotency_key,
                "action_type": action.action_type,
            },
            status_code=status.HTTP_201_CREATED,
        )
    )
    db.commit()
    db.refresh(record)
    return _to_response(record)