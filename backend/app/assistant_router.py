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
from .reads_router import _sku_profit_row, _stores_query
from .models import AdCampaignDaily, MarketplaceStore, ProductSKU
from decimal import Decimal

logger = logging.getLogger(__name__)

router = APIRouter(tags=["assistant"])

_SYSTEM_PROMPT = (
    "Anda adalah Stroban AI Assistant untuk manajemen Shopee & TikTok Shop. "
    "Jawab dalam Bahasa Indonesia yang ringkas, jujur, dan faktual berdasarkan data riil database yang diberikan. "
    "Selalu sebutkan angka riil dari fakta toko (seperti GMV 30 & 365 hari, tingkat pembatalan, SKU habis stok, "
    "SKU menipis 1-5, dan SKU tanpa HPP/COGS) saat menganalisis kelebihan, kelemahan, dan solusi konkret. "
    "Jangan pernah mengklaim telah mengeksekusi perubahan harga/stok/iklan; "
    "perubahan hanya boleh diusulkan sebagai proposal pending_approval untuk persetujuan manusia. "
    "Jangan pernah mengarang angka atau membocorkan token/secret/cipher."
)


class AssistantChatMessage(BaseModel):
    role: str = Field(description="user | assistant")
    content: str


class AssistantChatRequest(BaseModel):
    messages: List[AssistantChatMessage]
    workspace_id: Optional[str] = None
    store_id: Optional[str] = None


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
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=13)
    return f"{start.strftime('%d %b %Y')} - {end.strftime('%d %b %Y')}"


def _collect_facts(db: Session, workspace_id: Optional[str], store_id: Optional[str]):
    stores = _stores_query(db, workspace_id, store_id)
    facts: List[str] = []
    loss_skus: List[Dict[str, Any]] = []
    proposals: List[AssistantProposedAction] = []
    expires_at = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    for store in stores:
        skus = db.query(ProductSKU).filter(ProductSKU.store_id == store.id).all()
        for sku in skus:
            row = _sku_profit_row(db, sku, store)
            if row["isLoss"]:
                loss_skus.append(row)
                facts.append(
                    f"{row['sku']} ({row['shop']} / {row['platform']}): "
                    f"Rugi bersih Rp {row['netProfit']:,.0f} (Margin {row['margin']:.1f}%)"
                )
                proposals.append(
                    AssistantProposedAction(
                        shop=row["shop"],
                        platform=row["platform"],
                        target=f"{row['sku']} - Harga Jual",
                        actionType="update_price",
                        oldValue=f"Rp {row['revenue']:,.0f}",
                        newValue=f"Rp {row['revenue'] * 1.17:,.0f}",
                        reason="Menutup kerugian bersih akibat biaya marketplace/iklan (perlu approval).",
                        expiresAt=expires_at,
                    )
                )
    # Iklan boros: CIR > 40% atau ROAS < 2
    burn_facts: List[str] = []
    for store in stores:
        ads = db.query(AdCampaignDaily).filter(AdCampaignDaily.store_id == store.id).all()
        for ad in ads:
            spend = Decimal(str(ad.spend or 0))
            gmv = Decimal(str(ad.gmv or 0))
            roas = (gmv / spend) if spend > 0 else Decimal("0")
            cir = ((spend / gmv) * Decimal("100")) if gmv > 0 else Decimal("0")
            if cir > Decimal("40") or roas < Decimal("2"):
                burn_facts.append(
                    f"{ad.campaign_name}: Spend Rp {float(spend):,.0f}, "
                    f"GMV Rp {float(gmv):,.0f} (ROAS {float(roas):.1f}, CIR {float(cir):.1f}%)"
                )
                proposals.append(
                    AssistantProposedAction(
                        shop=store.store_name,
                        platform=store.platform,
                        target=ad.campaign_name,
                        actionType="pause_ads",
                        oldValue="Aktif",
                        newValue="Dijeda",
                        reason="CIR tinggi merugikan profit bersih; usulan jeda menunggu approval.",
                        expiresAt=expires_at,
                    )
                )
    return facts, burn_facts, proposals, loss_skus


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

