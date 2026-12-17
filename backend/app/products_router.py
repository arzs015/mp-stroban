from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status, Body
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .database import get_db
from .models import MarketplaceStore, ProductSKU, AuditLog
from .reads_router import _num, _stores_query

router = APIRouter(tags=["products"])


def _decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0.00")
    try:
        d = Decimal(str(value))
        if d.is_nan() or d.is_infinite():
            return Decimal("0.00")
        return d
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


class COGSUpdateRequest(BaseModel):
    workspace_id: str
    cogs: Decimal = Field(..., ge=0, description="COGS sebagai Decimal >= 0")


class COGSBulkItem(BaseModel):
    sku_id: str
    cogs: Decimal = Field(..., ge=0, description="COGS sebagai Decimal >= 0")


class COGSBulkUpdateRequest(BaseModel):
    workspace_id: str
    items: List[COGSBulkItem]


@router.get("/api/v1/products/skus")
def list_product_skus(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Daftar SKU produk lengkap dengan COGS, harga jual, stok, dan info toko (tanpa token OAuth)."""
    stores = _stores_query(db, workspace_id, store_id)
    store_map = {s.id: s for s in stores}
    if not store_map:
        return []

    skus = db.query(ProductSKU).filter(ProductSKU.store_id.in_(list(store_map.keys()))).all()
    out = []
    for sku in skus:
        store = store_map.get(sku.store_id)
        if not store:
            continue
        out.append({
            "id": sku.id,
            "store_id": store.id,
            "platform": store.platform,
            "store_name": store.store_name,
            "sku_code": sku.sku_code,
            "product_name": sku.product_name,
            "selling_price": _num(sku.current_price),
            "cogs": _num(sku.cogs),
            "stock": int(sku.current_stock or 0),
            "currency": "IDR",
        })
    return out


@router.patch("/api/v1/products/skus/{sku_id}/cogs")
def update_sku_cogs(
    sku_id: str,
    body: COGSUpdateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Update HPP / COGS per SKU dengan validasi isolasi tenant dan pencatatan audit_logs."""
    sku = db.query(ProductSKU).filter(ProductSKU.id == sku_id).first()
    if not sku:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SKU not found")

    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == sku.store_id).first()
    if not store or store.workspace_id != body.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SKU not found in workspace")

    new_cogs = _decimal(body.cogs)
    if new_cogs < 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="COGS cannot be negative")

    old_cogs = sku.cogs
    sku.cogs = new_cogs

    audit = AuditLog(
        workspace_id=body.workspace_id,
        action="update_sku_cogs",
        request_payload={"sku_id": sku_id, "store_id": store.id, "cogs_before": str(old_cogs), "cogs_after": str(new_cogs)},
        response_payload={"success": True},
        status_code=200,
    )
    db.add(audit)
    db.commit()
    db.refresh(sku)

    return {
        "success": True,
        "sku_id": sku.id,
        "sku_code": sku.sku_code,
        "store_id": store.id,
        "cogs": _num(sku.cogs),
    }


@router.post("/api/v1/products/skus/cogs/bulk")
def bulk_update_sku_cogs(
    body: COGSBulkUpdateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Update beberapa SKU sekaligus dalam satu transaksi DB dengan isolasi per workspace."""
    updated_count = 0
    for item in body.items:
        sku = db.query(ProductSKU).filter(ProductSKU.id == item.sku_id).first()
        if not sku:
            continue
        store = db.query(MarketplaceStore).filter(MarketplaceStore.id == sku.store_id).first()
        if not store or store.workspace_id != body.workspace_id:
            continue
        cogs_val = _decimal(item.cogs)
        if cogs_val < 0:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"COGS cannot be negative for SKU {item.sku_id}")
        
        old_cogs = sku.cogs
        sku.cogs = cogs_val
        updated_count += 1

        audit = AuditLog(
            workspace_id=body.workspace_id,
            action="bulk_update_sku_cogs",
            request_payload={"sku_id": item.sku_id, "store_id": store.id, "cogs_before": str(old_cogs), "cogs_after": str(cogs_val)},
            response_payload={"success": True},
            status_code=200,
        )
        db.add(audit)

    db.commit()
    return {"success": True, "updated_count": updated_count}
