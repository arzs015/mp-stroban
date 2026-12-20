"""Asisten analitik Stroban (POST /api/v1/assistant/chat) — kontrak UI frontend.

Alur: baca data nyata dari DB (profit per SKU + iklan boros memakai Decimal),
lalu panggil AIRouter.call_llm (env-only keys, retry/fallback berurutan).
- Bila semua provider gagal/tanpa kunci: respons jujur success=false di sisi
  router diterjemahkan ke message penjelasan + proposedActions kosong.
  TIDAK PERNAH memalsukan status approval dan TIDAK PERNAH mengeksekusi apa pun.
- proposedActions adalah USULAN (belum menjadi approval_actions); pengguna
  harus mengklik propose/approve di UI sebelum dieksekusi di masa depan.
- isDemo=False selalu untuk jalur backend nyata (frontend menandai fallback
  lokal sebagai isDemo=True sendiri).
- Token OAuth toko tidak pernah dimasukkan ke prompt LLM.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .ai_router import ai_router
from .database import get_db
from .reads_router import _sku_profit_row, _stores_query, _num
from .models import AdCampaignDaily, MarketplaceStore, ProductSKU, Order, OrderItem, ReturnRefund
from decimal import Decimal
import pytz



logger = logging.getLogger(__name__)

router = APIRouter(tags=["assistant"])

_SYSTEM_PROMPT = (
    "Anda adalah Stroban AI Assistant untuk manajemen Shopee & TikTok Shop. "
    "Jawab dalam Bahasa Indonesia, English, atau 中文 yang ringkas, jujur, dan faktual berdasarkan data riil database yang diberikan. "
    "Selalu sebutkan angka riil dari fakta toko (seperti GMV valid, AOV, rasio batal, SKU habis stok, "
    "SKU tanpa HPP/COGS, serta profit bersih) saat menganalisis kelebihan, kelemahan, dan solusi konkret. "
    "Jangan pernah mengklaim telah mengeksekusi perubahan harga/stok/iklan; "
    "perubahan hanya boleh diusulkan sebagai proposal pending_approval untuk persetujuan manusia. "
    "Jangan pernah mengarang angka atau membocorkan token/secret/cipher."
)


class AssistantChatMessage(BaseModel):
    role: str = Field(description="user | assistant")
    content: str


class AssistantChatRequest(BaseModel):
    messages: List[AssistantChatMessage]
    workspace_id: Optional[str] = Field(None, alias="workspaceId")
    store_id: Optional[str] = Field(None, alias="storeId")
    locale: Optional[str] = Field("id", description="id, en, or zh")

    class Config:
        populate_by_name = True



class AssistantProposedAction(BaseModel):
    shop: str = ""
    platform: str = "shopee"
    target: str = ""
    actionType: str = "update_price"
    oldValue: str = ""
    newValue: str = ""
    reason: str = ""
    expiresAt: str = ""


class AssistantChatResponse(BaseModel):
    message: str
    dateRange: Optional[str] = None
    currency: Optional[str] = None
    facts: List[str] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
    proposedActions: List[AssistantProposedAction] = Field(default_factory=list)
    isDemo: bool = False
    provider: Optional[str] = None


def _date_range() -> str:
    tz = pytz.timezone("Asia/Jakarta")
    end = datetime.now(tz).date()
    start = end - timedelta(days=13)
    return f"{start.strftime('%d %b %Y')} - {end.strftime('%d %b %Y')}"



def build_store_facts(db: Session, workspace_id: Optional[str], store_id: Optional[str]):
    stores = _stores_query(db, workspace_id, store_id)
    facts: List[str] = []
    loss_skus: List[Dict[str, Any]] = []
    proposals: List[AssistantProposedAction] = []
    expires_at = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    total_valid_orders = 0
    total_valid_gmv = Decimal("0.00")
    total_valid_qty = 0
    total_cancelled_orders = 0
    total_cancelled_amount = Decimal("0.00")
    total_all_orders = 0
    out_of_stock_count = 0
    missing_cogs_count = 0
    top_skus_map: Dict[str, Dict[str, Any]] = {}

    store_metrics_list = []

    for store in stores:
        store_out_of_stock = 0
        store_missing_cogs = 0
        store_valid_orders = 0
        store_valid_gmv = Decimal("0.00")
        store_valid_qty = 0
        store_cancelled_orders = 0
        store_cancelled_amount = Decimal("0.00")
        store_all_orders = 0

        skus = db.query(ProductSKU).filter(ProductSKU.store_id == store.id).all()
        for sku in skus:
            if int(sku.current_stock or 0) == 0:
                store_out_of_stock += 1
                out_of_stock_count += 1
            if Decimal(str(sku.cogs or 0)) <= Decimal("0"):
                store_missing_cogs += 1
                missing_cogs_count += 1
            row = _sku_profit_row(db, sku, store)
            if row["isLoss"]:
                loss_skus.append(row)
                facts.append(f"[Rugi SKU] {row['sku']} ({row['shop']} / {row['platform']}): Rugi bersih Rp {row['netProfit']:,.0f} (Margin {row['margin']:.1f}%)")
                proposals.append(AssistantProposedAction(shop=row["shop"], platform=row["platform"], target=f"{row['sku']} - Harga Jual", actionType="update_price", oldValue=f"Rp {row['revenue']:,.0f}", newValue=f"Rp {row['revenue'] * 1.17:,.0f}", reason="Menutup kerugian bersih akibat biaya marketplace/iklan (perlu approval).", expiresAt=expires_at))

        orders = db.query(Order).filter(Order.store_id == store.id).all()
        for o in orders:
            store_all_orders += 1
            total_all_orders += 1
            status = (o.order_status or "").upper()
            amt = Decimal(str(o.total_amount or 0))
            if status in ("CANCELLED", "IN_CANCEL"):
                store_cancelled_orders += 1
                store_cancelled_amount += amt
                total_cancelled_orders += 1
                total_cancelled_amount += amt
            else:
                store_valid_orders += 1
                store_valid_gmv += amt
                total_valid_orders += 1
                total_valid_gmv += amt
                items = db.query(OrderItem).filter(OrderItem.order_id == o.id).all()
                for it in items:
                    q = int(it.quantity or 1)
                    store_valid_qty += q
                    total_valid_qty += q
                    sku_obj = db.query(ProductSKU).filter(ProductSKU.id == it.sku_id).first() if it.sku_id else None
                    raw_code = (sku_obj.sku_code if sku_obj else "") or ""
                    if not raw_code or raw_code == "SKU-UNKNOWN":
                        prod_name = (sku_obj.product_name if sku_obj else "") or "Produk Tanpa Nama"
                        code = prod_name[:40].strip()
                    else:
                        code = raw_code
                    rev_item = Decimal(str(it.unit_price or 0)) * Decimal(q)
                    if code not in top_skus_map:
                        top_skus_map[code] = {"sku": code, "shop": store.store_name, "platform": store.platform, "qty": 0, "revenue": Decimal("0.00")}
                    top_skus_map[code]["qty"] += q
                    top_skus_map[code]["revenue"] += rev_item

        store_aov = (store_valid_gmv / Decimal(store_valid_orders)) if store_valid_orders > 0 else Decimal("0.00")
        store_cancel_ratio = ((Decimal(store_cancelled_orders) / Decimal(store_all_orders)) * Decimal("100")) if store_all_orders > 0 else Decimal("0.00")

        store_metrics_list.append({
            "store": store,
            "out_of_stock": store_out_of_stock,
            "missing_cogs": store_missing_cogs,
            "valid_orders": store_valid_orders,
            "valid_gmv": store_valid_gmv,
            "aov": store_aov,
            "valid_qty": store_valid_qty,
            "cancelled_orders": store_cancelled_orders,
            "cancelled_amount": store_cancelled_amount,
            "cancel_ratio": store_cancel_ratio,
        })

    aov = (total_valid_gmv / Decimal(total_valid_orders)) if total_valid_orders > 0 else Decimal("0.00")
    cancel_ratio = ((Decimal(total_cancelled_orders) / Decimal(total_all_orders)) * Decimal("100")) if total_all_orders > 0 else Decimal("0.00")

    for sm in store_metrics_list:
        st = sm["store"]
        facts.append(
            f"[Profil Toko] {st.store_name} ({st.platform}): "
            f"Pesanan Valid: {sm['valid_orders']}, GMV Valid: Rp {float(sm['valid_gmv']):,.0f}, "
            f"AOV: Rp {float(sm['aov']):,.0f}, Qty Terjual: {sm['valid_qty']}, "
            f"Pesanan Batal: {sm['cancelled_orders']} + Rasio Batal ({float(sm['cancel_ratio']):.2f}%), "
            f"Stok habis (stock == 0): {sm['out_of_stock']}, HPP kosong (cogs == 0 atau NULL): {sm['missing_cogs']}."
        )

    facts.append(f"[Agregat Penjualan] Total Pesanan Valid: {total_valid_orders}, GMV Valid: Rp {float(total_valid_gmv):,.0f}, AOV: Rp {float(aov):,.0f}, Qty Terjual: {total_valid_qty}, Pesanan Batal: {total_cancelled_orders} (Rp {float(total_cancelled_amount):,.0f}, Rasio Batal: {float(cancel_ratio):.2f}%).")

    sorted_top_skus = sorted(top_skus_map.values(), key=lambda x: x["qty"], reverse=True)[:5]
    if sorted_top_skus:
        top_str = ", ".join(f"{s['sku']} ({s['qty']} pcs, Rp {float(s['revenue']):,.0f})" for s in sorted_top_skus)
        facts.append(f"[Top 5 SKU Terlaris] {top_str}")

    burn_facts: List[str] = []
    for store in stores:
        ads = db.query(AdCampaignDaily).filter(AdCampaignDaily.store_id == store.id).all()
        for ad in ads:
            spend = Decimal(str(ad.spend or 0))
            gmv = Decimal(str(ad.gmv or 0))
            roas = (gmv / spend) if spend > 0 else Decimal("0")
            cir = ((spend / gmv) * Decimal("100")) if gmv > 0 else Decimal("0")
            if cir > Decimal("40") or roas < Decimal("2"):
                burn_facts.append(f"[Iklan Boros] {ad.campaign_name} ({store.store_name}): Spend Rp {float(spend):,.0f}, GMV Rp {float(gmv):,.0f} (ROAS {float(roas):.1f}, CIR {float(cir):.1f}%)")
                proposals.append(AssistantProposedAction(shop=store.store_name, platform=store.platform, target=ad.campaign_name, actionType="pause_ads", oldValue="Aktif", newValue="Dijeda", reason="CIR tinggi merugikan profit bersih; usulan jeda menunggu approval.", expiresAt=expires_at))

    summary_metrics = {
        "total_valid_orders": total_valid_orders,
        "total_valid_gmv": total_valid_gmv,
        "aov": aov,
        "total_valid_qty": total_valid_qty,
        "total_cancelled_orders": total_cancelled_orders,
        "total_cancelled_amount": total_cancelled_amount,
        "cancel_ratio": cancel_ratio,
        "out_of_stock_count": out_of_stock_count,
        "missing_cogs_count": missing_cogs_count,
        "top_skus": sorted_top_skus,
        "store_metrics_list": store_metrics_list,
    }
    return facts, burn_facts, proposals, loss_skus, summary_metrics


def _collect_facts(db: Session, workspace_id: Optional[str], store_id: Optional[str]):
    res = build_store_facts(db, workspace_id, store_id)
    return res[0], res[1], res[2], res[3]






@router.post("/api/v1/assistant/chat", response_model=AssistantChatResponse)
def assistant_chat(
    req: AssistantChatRequest, db: Session = Depends(get_db)
) -> AssistantChatResponse:
    """Chat asisten: fakta dari DB + (bila tersedia) narasi LLM via AIRouter.

    Kegagalan router TIDAK memalsukan sukses maupun status executed; usulan
    aksi tetap berupa proposedActions yang menunggu confirm manusia di UI.
    """
    last_user = ""
    for m in reversed(req.messages):
        if m.role == "user":
            last_user = m.content or ""
            break
    facts, burn_facts, proposals, _loss = _collect_facts(db, req.workspace_id, req.store_id)
    lowered = last_user.lower()
    wants_ads = any(k in lowered for k in ("iklan", "ads", "burn", "广告"))
    wants_loss = any(k in lowered for k in ("rugi", "loss", "亏损"))

    if wants_loss and facts:
        chosen_facts = facts
        chosen_proposals = [p for p in proposals if p.actionType == "update_price"]
        base_message = (
            "Berdasarkan pembacaan data profit per SKU (periode "
            f"{_date_range()}, mata uang IDR), berikut SKU yang merugi bersih."
        )
    elif wants_ads and burn_facts:
        chosen_facts = burn_facts
        chosen_proposals = [p for p in proposals if p.actionType == "pause_ads"]
        base_message = (
            "Berdasarkan pembacaan data iklan (periode "
            f"{_date_range()}, mata uang IDR), berikut kampanye dengan CIR/ROAS bermasalah."
        )
    elif facts or burn_facts:
        chosen_facts = facts + burn_facts
        chosen_proposals = proposals
        base_message = "Berikut ringkasan profit dan iklan dari data toko yang terhubung."
    else:
        chosen_facts = []
        chosen_proposals = []
        base_message = (
            "Halo! Saya Stroban AI Assistant. Saya siap membantu menganalisis "
            "profit bersih per SKU atau mengaudit iklan boros secara aman."
        )

    # Narasi LLM (opsional): hanya bila ada kunci provider; kegagalan = jujur.
    prompt = (
        f"Pertanyaan pengguna: {last_user}\n"
        f"Fakta terverifikasi dari database:\n"
        + ("\n".join(f"- {f}" for f in chosen_facts) or "- (tidak ada fakta)")
        + f"\nInstruksi: jawab ringkas 2-4 kalimat berdasarkan fakta di atas. "
        "Jangan mengklaim telah mengeksekusi perubahan apa pun."
    )
    result = ai_router.call_llm(prompt, system_prompt=_SYSTEM_PROMPT)
    if result.get("success"):
        message = (result.get("response") or "").strip() or base_message
        provider = result.get("provider")
    else:
        message = (
            base_message
            + " Catatan: layanan AI saat ini tidak tersedia (semua provider gagal "
            "atau kunci belum dikonfigurasi); fakta di bawah tetap berasal dari database."
        )
        provider = None

    return AssistantChatResponse(
        message=message,
        dateRange=_date_range(),
        currency="IDR",
        facts=chosen_facts,
        assumptions=(
            ["Usulan aksi di bawah memerlukan persetujuan manusia sebelum dieksekusi."]
            if chosen_proposals
            else []
        ),
        proposedActions=chosen_proposals,
        isDemo=False,
        provider=provider,
    )

