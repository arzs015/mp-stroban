"""Router baca (read_*) untuk dashboard: koneksi toko, profit SKU, iklan boros.

- Hanya membaca data milik workspace/store yang diminta (isolasi tenant).
- Uang di DB adalah NUMERIC(18,2)/Decimal; konversi ke angka JSON hanya di
  tepi serialisasi untuk kompatibilitas UI. Perhitungan profit tetap memakai
  app.profit.calculate_sku_net_profit (Decimal).
- Tidak ada kolom token OAuth yang terekspos di respons mana pun di sini.
"""
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .database import get_db
from .models import (
    AdCampaignDaily,
    MarketplaceStore,
    OrderItem,
    ProductSKU,
    ReturnRefund,
    SettlementFeeLine,
)
from .profit import calculate_sku_net_profit

router = APIRouter(tags=["reads"])


def _num(value: Any) -> float:
    """Serialisasi tepi JSON saja (bukan untuk aritmetika uang)."""
    if value is None:
        return 0.0
    return float(Decimal(str(value)))


def _stores_query(db: Session, workspace_id: Optional[str], store_id: Optional[str]):
    query = db.query(MarketplaceStore)
    if workspace_id:
        query = query.filter(MarketplaceStore.workspace_id == workspace_id)
    if store_id:
        query = query.filter(MarketplaceStore.id == store_id)
    return query.all()


@router.get("/api/v1/stores/connections")
def list_store_connections(
    workspace_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Status koneksi OAuth tiap toko (tanpa token/password)."""
    stores = _stores_query(db, workspace_id, None)
    return [
        {
            "id": s.id,
            "platform": s.platform,
            "storeName": s.store_name,
            "store_name": s.store_name,
            "isConnected": bool(s.is_active),
            "is_connected": bool(s.is_active),
            "tokenExpiresAt": s.token_expires_at.isoformat() if s.token_expires_at else "",
            "token_expires_at": s.token_expires_at.isoformat() if s.token_expires_at else "",
            "lastSyncAt": s.last_sync_at.isoformat() if getattr(s, "last_sync_at", None) else "",
            "last_sync_at": s.last_sync_at.isoformat() if getattr(s, "last_sync_at", None) else "",
            "workspace_id": s.workspace_id,
        }
        for s in stores
    ]


def _sku_profit_row(db: Session, sku: ProductSKU, store: Optional[MarketplaceStore]) -> Dict[str, Any]:
    items = db.query(OrderItem).filter(OrderItem.sku_id == sku.id).all()
    qty = sum(int(i.quantity or 0) for i in items)
    revenue = sum(
        (Decimal(str(i.unit_price or 0)) * Decimal(int(i.quantity or 0)) for i in items),
        Decimal("0.00"),
    )
    marketplace_fee = sum(
        (Decimal(str(i.commission_fee or 0)) + Decimal(str(i.service_fee or 0)) for i in items),
        Decimal("0.00"),
    )
    affiliate_fee = sum(
        (Decimal(str(i.affiliate_commission or 0)) for i in items), Decimal("0.00")
    )
    refunds = (
        db.query(ReturnRefund)
        .join(OrderItem, ReturnRefund.order_id == OrderItem.order_id)
        .filter(OrderItem.sku_id == sku.id)
        .all()
    )
    refund_amount = sum((Decimal(str(r.refund_amount or 0)) for r in refunds), Decimal("0.00"))
    settlements = db.query(SettlementFeeLine).filter(SettlementFeeLine.store_id == sku.store_id).all()
    seller_shipping = sum(
        (Decimal(str(s.amount or 0)) for s in settlements if "ship" in (s.fee_type or "").lower()),
        Decimal("0.00"),
    )
    ads = db.query(AdCampaignDaily).filter(AdCampaignDaily.store_id == sku.store_id).all()
    ads_spend = sum((Decimal(str(a.spend or 0)) for a in ads), Decimal("0.00"))

    unit_price = Decimal(str(sku.current_price or 0))
    units = max(qty, 1)
    display_revenue = revenue if items else unit_price * Decimal(units)
    cogs_total = Decimal(str(sku.cogs or 0)) * Decimal(units)
    result = calculate_sku_net_profit(
        price=display_revenue,
        cogs=cogs_total,
        admin_fee=marketplace_fee,
        shipping_fee=seller_shipping,
        affiliate_commission=affiliate_fee,
        ads_allocated=ads_spend,
        refund_amount=refund_amount,
    )
    net_profit = result["net_profit"]
    return {
        "sku": sku.sku_code,
        "platform": store.platform if store else "shopee",
        "shop": store.store_name if store else "",
        "cogs": _num(cogs_total),
        "marketplaceFee": _num(marketplace_fee),
        "sellerShipping": _num(seller_shipping),
        "affiliateFee": _num(affiliate_fee),
        "adsSpend": _num(ads_spend),
        "revenue": _num(display_revenue),
        "netProfit": _num(net_profit),
        "margin": _num(result["net_margin_percent"]),
        "isLoss": bool(net_profit < 0),
        "currency": "IDR",
    }


@router.get("/api/v1/profit/sku")
def sku_profit(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Profit bersih per SKU (Decimal) untuk semua toko yang terlihat."""
    stores = _stores_query(db, workspace_id, store_id)
    out: List[Dict[str, Any]] = []
    for store in stores:
        for sku in db.query(ProductSKU).filter(ProductSKU.store_id == store.id).all():
            out.append(_sku_profit_row(db, sku, store))
    return out


@router.get("/api/v1/ads/burn")
def burning_ads(
    workspace_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Kampanye dengan CIR>40% atau ROAS<2 (ambang burn UI), terurut spend tertinggi."""
    stores = _stores_query(db, workspace_id, store_id)
    store_map = {s.id: s for s in stores}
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
        if cir <= Decimal("40") and roas >= Decimal("2"):
            continue
        store = store_map.get(ad.store_id)
        out.append(
            {
                "id": ad.id,
                "campaign": ad.campaign_name,
                "platform": store.platform if store else "shopee",
                "shop": store.store_name if store else "",
                "dailyBudget": 0,
                "spend": _num(spend),
                "gmv": _num(gmv),
                "roas": _num(roas),
                "cir": _num(cir),
                "diagnosis": "CIR tinggi / ROAS rendah - tinjau anggaran atau jeda kampanye (menunggu approval).",
            }
        )
    return out


