"""Router baca (read_*) untuk dashboard: koneksi toko, profit SKU, iklan boros.

- Hanya membaca data milik workspace/store yang diminta (isolasi tenant).
- Uang di DB adalah NUMERIC(18,2)/Decimal; konversi ke angka JSON hanya di
  tepi serialisasi untuk kompatibilitas UI. Perhitungan profit tetap memakai
  app.profit.calculate_sku_net_profit (Decimal).
- Tidak ada kolom token OAuth yang terekspos di respons mana pun di sini.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .database import get_db
from .auth_router import get_current_user
from .models import (
    AdCampaignDaily,
    MarketplaceStore,
    Order,
    OrderItem,
    ProductSKU,
    ReturnRefund,
    SettlementFeeLine,
    User,
    Workspace,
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
        # Konversi workspace_id ke string atau objek UUID jika diperlukan, atau bandingkan dengan cast/string representation
        try:
            uuid_obj = uuid.UUID(str(workspace_id))
            query = query.filter((MarketplaceStore.workspace_id == workspace_id) | (MarketplaceStore.workspace_id == uuid_obj))
        except ValueError:
            query = query.filter(MarketplaceStore.workspace_id == workspace_id)
    if store_id:
        try:
            store_uuid_obj = uuid.UUID(str(store_id))
            query = query.filter((MarketplaceStore.id == store_id) | (MarketplaceStore.id == store_uuid_obj))
        except ValueError:
            query = query.filter(MarketplaceStore.id == store_id)
    return query.all()


def _parse_store_ids(raw: Optional[List[str]]) -> List[str]:
    """Normalisasi ``store_ids``: repeated param + comma-separated, trim, buang kosong, dedupe berurutan."""
    out: List[str] = []
    for chunk in raw or []:
        for part in str(chunk).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


@router.get("/api/v1/stores/connections")
def list_store_connections(
    workspace_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Status koneksi OAuth tiap toko (tanpa token/password).

    workspace_id wajib sama dengan workspace milik user yang login;
    bila dikosongkan, dipaksa ke workspace milik user tersebut.
    """
    ws_id = workspace_id or str(current_user.workspace_id)
    if ws_id != str(current_user.workspace_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="workspace_id tidak boleh berbeda dari workspace user login")
    stores = _stores_query(db, ws_id, None)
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Profit bersih per SKU (Decimal) untuk semua toko yang terlihat."""
    ws_id = workspace_id or str(current_user.workspace_id)
    if ws_id != str(current_user.workspace_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="workspace_id tidak boleh berbeda dari workspace user login")
    stores = _stores_query(db, ws_id, store_id)
    out: List[Dict[str, Any]] = []
    for store in stores:
        for sku in db.query(ProductSKU).filter(ProductSKU.store_id == store.id).all():
            out.append(_sku_profit_row(db, sku, store))
    return out


@router.get("/api/v1/dashboard/summary")
def dashboard_summary(
    workspace_id: str = Query(..., description="ID workspace wajib"),
    store_id: Optional[str] = Query(None, description="Filter store ID tunggal (backward-compatible)"),
    store_ids: Optional[List[str]] = Query(
        None, description="Multi-select toko: comma-separated (id1,id2) atau repeated param"),
    period: str = Query("month", description="today|day|week|last7|last30|month|year|custom"),
    year: Optional[int] = Query(None, description="Tahun pilihan jika period=year"),
    granularity: Optional[str] = Query(None, description="day|month"),
    start_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Endpoint agregasi dashboard: GMV, total orders, total qty sold, series, by_store (Decimal NUMERIC(18,2)).

    Filter toko: ``store_ids`` (multi) digabung dengan ``store_id`` (tunggal).
    Tanpa keduanya -> semua toko dalam workspace. Semua ``store_ids`` wajib
    milik workspace aktif; ID asing -> 404 (tanpa membocorkan toko tenant lain).
    """
    if str(workspace_id) != str(current_user.workspace_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="workspace_id tidak boleh berbeda dari workspace user login")

    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Workspace '{workspace_id}' not found")

    requested_ids = _parse_store_ids(store_ids)
    if requested_ids:
        stores = (
            db.query(MarketplaceStore)
            .filter(MarketplaceStore.workspace_id == workspace_id,
                    MarketplaceStore.id.in_(requested_ids))
            .all()
        )
        missing = set(requested_ids) - {s.id for s in stores}
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="store_ids not found in workspace: " + ",".join(sorted(missing)),
            )
        if store_id and store_id not in {s.id for s in stores}:
            # store_id tunggal ikut digabung bila milik workspace (lenient seperti dulu).
            stores += _stores_query(db, workspace_id, store_id)
    else:
        stores = _stores_query(db, workspace_id, store_id)
    visible_ids = [s.id for s in stores]
    store_map = {s.id: s for s in stores}

    jakarta_tz = ZoneInfo("Asia/Jakarta")
    now_jakarta = datetime.now(jakarta_tz)
    p = (period or "month").strip().lower()
    
    parsed_start: Optional[datetime] = None
    parsed_end: Optional[datetime] = None

    # Handle explicit start_date / end_date or period logic in Asia/Jakarta (WIB)
    if start_date:
        try:
            parsed_start = datetime.strptime(start_date.strip(), "%Y-%m-%d").replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=jakarta_tz)
        except ValueError:
            pass
    if end_date:
        try:
            parsed_end = datetime.strptime(end_date.strip(), "%Y-%m-%d").replace(hour=23, minute=59, second=59, microsecond=999999, tzinfo=jakarta_tz)
        except ValueError:
            pass

    # Period rules in WIB
    if p in ("today", "day"):
        if not parsed_start:
            parsed_start = now_jakarta.replace(hour=0, minute=0, second=0, microsecond=0)
        if not parsed_end:
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)
    elif p in ("last7", "week"):
        if not parsed_start:
            parsed_start = (now_jakarta - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        if not parsed_end:
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)
    elif p == "last30":
        if not parsed_start:
            parsed_start = (now_jakarta - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        if not parsed_end:
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)
    elif p == "year":
        target_year = year or now_jakarta.year
        if start_date and len(start_date.strip()) == 4:
            try:
                target_year = int(start_date.strip())
            except ValueError:
                pass
        elif start_date and len(start_date.strip()) >= 4:
            try:
                target_year = int(start_date.strip()[:4])
            except ValueError:
                pass
        if not parsed_start:
            parsed_start = datetime(target_year, 1, 1, 0, 0, 0, tzinfo=jakarta_tz)
        if not parsed_end:
            parsed_end = datetime(target_year, 12, 31, 23, 59, 59, 999999, tzinfo=jakarta_tz)
    elif p == "month":
        if not parsed_start and not parsed_end:
            # current month start and end in WIB
            parsed_start = now_jakarta.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            # last day of current month
            if now_jakarta.month == 12:
                next_month = datetime(now_jakarta.year + 1, 1, 1, tzinfo=jakarta_tz)
            else:
                next_month = datetime(now_jakarta.year, now_jakarta.month + 1, 1, tzinfo=jakarta_tz)
            parsed_end = next_month - timedelta(microseconds=1)
        elif parsed_start and not parsed_end:
            # if start_date given for month, use entire month or up to end of that month
            if not end_date:
                if parsed_start.month == 12:
                    next_month = datetime(parsed_start.year + 1, 1, 1, tzinfo=jakarta_tz)
                else:
                    next_month = datetime(parsed_start.year, parsed_start.month + 1, 1, tzinfo=jakarta_tz)
                parsed_end = next_month - timedelta(microseconds=1)
            else:
                parsed_end = parsed_start.replace(hour=23, minute=59, second=59, microsecond=999999)
        elif parsed_end and not parsed_start:
            parsed_start = parsed_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif p == "custom":
        if parsed_start and not parsed_end:
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)
        elif parsed_end and not parsed_start:
            parsed_start = parsed_end - timedelta(days=30)
        elif not parsed_start and not parsed_end:
            parsed_start = (now_jakarta - timedelta(days=30)).replace(hour=0, minute=0, second=0, microsecond=0)
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)
    else:
        if not parsed_start:
            parsed_start = (now_jakarta - timedelta(days=30)).replace(hour=0, minute=0, second=0, microsecond=0)
        if not parsed_end:
            parsed_end = now_jakarta.replace(hour=23, minute=59, second=59, microsecond=999999)

    orders_query = db.query(Order)
    if visible_ids:
        orders_query = orders_query.filter(Order.store_id.in_(visible_ids))
    else:
        orders_query = orders_query.filter(False)

    if parsed_start:
        orders_query = orders_query.filter(Order.occurred_at >= parsed_start.astimezone(timezone.utc))
    if parsed_end:
        orders_query = orders_query.filter(Order.occurred_at <= parsed_end.astimezone(timezone.utc))

    orders = orders_query.all()
    valid_orders = []
    cancelled_orders_count = 0
    for o in orders:
        st_upper = (o.order_status or "").upper()
        if st_upper in ("CANCELLED", "IN_CANCEL"):
            cancelled_orders_count += 1
        else:
            valid_orders.append(o)

    order_ids = [o.id for o in valid_orders]

    items = []
    if order_ids:
        items = db.query(OrderItem).filter(OrderItem.order_id.in_(order_ids)).all()

    qty_by_order: Dict[str, int] = {}
    for it in items:
        oid = str(it.order_id)
        qty_by_order[oid] = qty_by_order.get(oid, 0) + max(int(it.quantity or 0), 1)

    total_gmv = Decimal("0.00")
    total_orders_count = len(valid_orders)
    total_qty_sold = 0

    store_stats: Dict[str, Dict[str, Any]] = {
        sid: {
            "store_id": sid,
            "store_name": store_map[sid].store_name,
            "platform": store_map[sid].platform,
            "gmv": Decimal("0.00"),
            "total_orders": 0,
            "cancelled_orders": 0,
            "total_qty_sold": 0,
        }
        for sid in visible_ids
    }

    # Count cancelled orders per store as well
    for o in orders:
        st_upper = (o.order_status or "").upper()
        sid = str(o.store_id)
        if st_upper in ("CANCELLED", "IN_CANCEL"):
            if sid in store_stats:
                store_stats[sid]["cancelled_orders"] += 1

    series_map: Dict[str, Dict[str, Any]] = {}

    # Group by month (YYYY-MM) when period=year or granularity=month; else by date (YYYY-MM-DD)
    is_year_period = (p == "year")
    is_month_granularity = is_year_period or (granularity is not None and str(granularity).strip().lower() == "month")

    # If period == year, pre-populate series map with all 12 months (YYYY-01 to YYYY-12)
    if is_year_period and parsed_start:
        target_year = parsed_start.year
        for m in range(1, 13):
            month_key = f"{target_year}-{m:02d}"
            series_map[month_key] = {"date": month_key, "gmv": Decimal("0.00"), "total_orders": 0, "total_qty_sold": 0}

    for o in valid_orders:
        amt = Decimal(str(o.total_amount or 0))
        total_gmv += amt
        oid = str(o.id)
        q = qty_by_order.get(oid, 1)
        total_qty_sold += q

        sid = str(o.store_id)
        if sid in store_stats:
            store_stats[sid]["gmv"] += amt
            store_stats[sid]["total_orders"] += 1
            store_stats[sid]["total_qty_sold"] += q

        occurred = o.occurred_at
        if occurred:
            # Konversi occurred_at (UTC/aware) ke tanggal WIB (Asia/Jakarta)
            occurred_wib = occurred.astimezone(jakarta_tz)
            if is_month_granularity:
                series_key = occurred_wib.strftime("%Y-%m")
            else:
                series_key = occurred_wib.strftime("%Y-%m-%d")
        else:
            if is_month_granularity:
                series_key = now_jakarta.strftime("%Y-%m")
            else:
                series_key = now_jakarta.strftime("%Y-%m-%d")

        if series_key not in series_map:
            series_map[series_key] = {"date": series_key, "gmv": Decimal("0.00"), "total_orders": 0, "total_qty_sold": 0}
        series_map[series_key]["gmv"] += amt
        series_map[series_key]["total_orders"] += 1
        series_map[series_key]["total_qty_sold"] += q

    sorted_series = [{"date": k, "gmv": _num(v["gmv"]), "total_orders": v["total_orders"], "total_qty_sold": v["total_qty_sold"]} for k, v in sorted(series_map.items())]
    by_store_list = [
        {
            "store_id": v["store_id"],
            "store_name": v["store_name"],
            "platform": v["platform"],
            "gmv": _num(v["gmv"]),
            "total_orders": v["total_orders"],
            "cancelled_orders": v["cancelled_orders"],
            "total_qty_sold": v["total_qty_sold"],
        }
        for v in store_stats.values()
    ]

    return {
        "gmv": _num(total_gmv),
        "total_orders": total_orders_count,
        "cancelled_orders": cancelled_orders_count,
        "total_qty_sold": total_qty_sold,
        "series": sorted_series,
        "by_store": by_store_list,
        "period": p,
        "start_date": parsed_start.strftime("%Y-%m-%d") if parsed_start else "",
        "end_date": parsed_end.strftime("%Y-%m-%d") if parsed_end else "",
        "currency": "IDR",
    }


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


