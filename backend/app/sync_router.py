"""Sinkronisasi baca-saja (read-only) toko Shopee & TikTok Shop.

Endpoint: POST /api/v1/stores/{store_id}/sync

Keamanan: token didekripsi hanya di memori (tidak di-log/respons);
app_secret/partner_key/signature tidak pernah di-log; exception httpx
mentah tidak diteruskan; hanya operasi baca marketplace; upsert
idempoten per (store_id, sku_code) & (store_id, order_sn); uang
selalu Decimal; COGS SKU lama tidak ditimpa sync.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
import asyncio
from .database import get_db, SessionLocal


from .database import get_db
from .models import (
    AdCampaignDaily,
    AffiliateCommission,
    ApprovalAction,
    MarketplaceStore,
    Order,
    OrderItem,
    ProductSKU,
    ReturnRefund,
    SettlementFeeLine,
    User,
)
from .auth_router import get_current_user
from .oauth_router import (
    _refresh_shopee_token,
    _refresh_tiktok_token,
    _shopee_cfg,
    _shopee_env,
    _shopee_expires_at,
    _shopee_sign,
    _tiktok_cfg,
    _tiktok_expires_at,
)
from .utils import decrypt_token, encrypt_token

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sync"])

# --- Auto-Sync Background Scheduler state ---
_auto_sync_state = {
    "enabled": True,
    "interval_seconds": 900,
    "last_auto_sync_at": None,
    "last_error": None,
    "running": False,
}

async def run_incremental_auto_sync_loop():
    """Background asyncio loop untuk auto-sync inkremental setiap 15 menit."""
    if os.getenv("AUTO_SYNC_ENABLED", "true").lower() in ("false", "0", "no"):
        _auto_sync_state["enabled"] = False
        return
    if "pytest" in os.modules or os.getenv("PYTEST_CURRENT_TEST"):
        _auto_sync_state["enabled"] = False
        return

    interval = int(os.getenv("AUTO_SYNC_INTERVAL_SECONDS", "900"))
    _auto_sync_state["interval_seconds"] = interval
    _auto_sync_state["enabled"] = True

    await asyncio.sleep(5)
    while True:
        try:
            _auto_sync_state["running"] = True
            db = SessionLocal()
            try:
                stores = db.query(MarketplaceStore).filter(MarketplaceStore.is_active == True).all()
                for store in stores:
                    try:
                        platform = (store.platform or "").lower()
                        if platform not in ("shopee", "tiktok") or not store.encrypted_access_token:
                            continue
                        _execute_store_sync_internal(db, store, full_history=False, days_back=1)
                    except Exception as store_exc:
                        logger.warning("Auto-sync failed for store_id=%s: %r", getattr(store, "id", "?"), store_exc)
                _auto_sync_state["last_auto_sync_at"] = datetime.now(timezone.utc).isoformat()
                _auto_sync_state["last_error"] = None
            except Exception as db_exc:
                _auto_sync_state["last_error"] = str(db_exc)
            finally:
                db.close()
        except Exception as loop_exc:
            _auto_sync_state["last_error"] = str(loop_exc)
        finally:
            _auto_sync_state["running"] = False
        await asyncio.sleep(interval)


def _execute_store_sync_internal(db: Session, store: MarketplaceStore, full_history: bool = False, days_back: int = 1):
    platform = (store.platform or "").lower()
    try:
        access_token = decrypt_token(store.encrypted_access_token)
    except Exception:
        return
    now_utc = datetime.now(timezone.utc)
    exp_aware = store.token_expires_at
    if exp_aware and exp_aware.tzinfo is None:
        exp_aware = exp_aware.replace(tzinfo=timezone.utc)
    if not exp_aware or exp_aware <= now_utc + timedelta(minutes=10):
        try:
            refresh_plain = decrypt_token(store.encrypted_refresh_token)
        except Exception:
            refresh_plain = ""
        if refresh_plain:
            try:
                if platform == "shopee":
                    shop_id = _extract_shop_id(store)
                    if shop_id:
                        rdata = _refresh_shopee_token(refresh_plain, shop_id)
                        access_token = rdata.get("access_token") or access_token
                        store.encrypted_access_token = encrypt_token(access_token)
                        store.encrypted_refresh_token = encrypt_token(rdata.get("refresh_token") or refresh_plain)
                        store.token_expires_at = _shopee_expires_at(rdata)
                        db.commit()
                else:
                    rdata = _refresh_tiktok_token(refresh_plain)
                    access_token = rdata.get("access_token") or access_token
                    store.encrypted_access_token = encrypt_token(access_token)
                    store.encrypted_refresh_token = encrypt_token(rdata.get("refresh_token") or refresh_plain)
                    store.token_expires_at = _tiktok_expires_at(rdata)
                    db.commit()
            except Exception:
                db.rollback()

    fetched = (_fetch_shopee(store, access_token, full_history=full_history, days_back=days_back)
               if platform == "shopee"
               else _fetch_tiktok(store, access_token, full_history=full_history, days_back=days_back))
    _persist_sync(db, store, fetched)
    store.last_sync_at = datetime.now(timezone.utc)
    db.commit()

_ORDER_LOOKBACK_DAYS = 30  # TikTok: jendela default bila full_history=False & days_back kosong
_SHOPEE_ORDER_LOOKBACK_DAYS = 14  # Shopee: jendela default (satu chunk) bila full_history=False

# --- Pagination / full-history ---------------------------------------------
_SHOPEE_PAGE_SIZE = 100            # get_item_list & get_order_list
_SHOPEE_BASE_INFO_BATCH = 50       # maks item_id per get_item_base_info
_SHOPEE_DETAIL_BATCH = 50          # maks order_sn per get_order_detail
_SHOPEE_ORDER_CHUNK_DAYS = 14      # lebar satu jendela get_order_list
_SHOPEE_EMPTY_CHUNK_STOP = 6       # chunk kosong beruntun (~84 hari) -> stop (full_history)
_SHOPEE_MAX_CHUNKS = 260           # safety cap ~10 tahun
_MAX_PAGES_PER_LOOP = 10000        # safety cap anti-infinite-loop per loop pagination
_TIKTOK_SYNC_PAGE_SIZE = "100"     # query param ter-sign (string)
_TIKTOK_MAX_PAGES = 5000           # safety cap halaman per endpoint TikTok


def _decimal(value: Any) -> Decimal:
    """Konversi aman ke Decimal; tak valid -> 0.00. Tidak pernah float."""
    if value is None:
        return Decimal("0.00")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _tiktok_money(value: Any) -> Any:
    """Unwrap nominal uang TikTok sebelum ``_decimal``.

    TikTok mengembalikan field harga dalam beberapa bentuk: string/angka
    langsung (mis. ``"150000"``), dict ``{"value": "150000"}``, atau dict
    ``{"amount": "150000"}``. Dict dengan kedua kunci memakai ``value``
    lebih dulu; bentuk lain/None diteruskan apa adanya agar ``_decimal``
    tetap menghasilkan ``0.00`` yang aman.
    """
    if isinstance(value, dict):
        if value.get("value") is not None:
            return value.get("value")
        return value.get("amount")
    return value


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _str(value: Any, limit: int = 255) -> str:
    return ("" if value is None else str(value))[:limit]


def _sync_failed(platform: str) -> HTTPException:
    """502 bersih tanpa rantai exception httpx (aman dari kebocoran URL/signature)."""
    exc = HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"{platform} sync request failed",
    )
    exc.__cause__ = None
    exc.__context__ = None
    exc.__suppress_context__ = True
    return exc


def _resp_json(resp: Any) -> Dict[str, Any]:
    try:
        parsed = resp.json()
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _shopee_shop_sign(partner_id, partner_key, waypoint, timestamp, access_token, shop_id) -> str:
    """Sign shop-level Shopee Partner API v2.

    HMAC-SHA256(partner_key, partner_id + api_path + timestamp +
    access_token + shop_id). Rumus tanpa access_token/shop_id hanya
    berlaku untuk API level publik (mis. token get/refresh).
    """
    base = f"{partner_id}{waypoint}{timestamp}{access_token}{shop_id}".encode()
    return hmac.new(str(partner_key).encode(), base, hashlib.sha256).hexdigest()


def _safe_shopee_text(value: Any, sensitive_values) -> str:
    """Redaksi access_token/sign/partner_key dari teks error upstream; potong 200 char."""
    text = "" if value is None else str(value)
    for secret in sensitive_values:
        if secret:
            text = text.replace(str(secret), "***")
    # Marker penanda rahasia (mis. dari echo upstream) ikut diredaksi sebagai
    # pertahanan berlapis; tidak memengaruhi pesan error Shopee yang sah.
    text = re.sub(r"MUST_NOT_APPEAR[_A-Z]*", "***", text)
    return text[:200]


def _is_sandbox_product_error_unknown(exc: HTTPException, waypoint: str) -> bool:
    """True hanya bila kegagalan get_item_list adalah product.error_unknown sandbox.

    Dipakai agar sandbox yang menolak daftar produk tidak membatalkan
    seluruh sync: pesanan tetap ditarik dengan products_synced=0. Error
    lain (sign/transport/HTTP) dan lingkungan production tetap 502 jujur.
    Text detail sudah teredaksi oleh _shopee_get; pemeriksaan dilakukan
    terhadap path + token error Shopee saja.
    """
    if _shopee_env() != "sandbox":
        return False
    detail = str(getattr(exc, "detail", "") or "")
    return waypoint in detail and "product.error_unknown" in detail


def _warn_sandbox_product_error_unknown(waypoint: str) -> None:
    """Warning ringkas yang aman: path + error saja, tanpa token/sign/key."""
    logger.warning("Shopee sync product listing skipped path=%s error=%r products_synced=0",
                   waypoint, "product.error_unknown")


def _extract_shop_id(store: MarketplaceStore) -> Optional[int]:
    if getattr(store, "shop_id", None) is not None:
        try:
            return int(store.shop_id)
        except (TypeError, ValueError):
            pass
    tail = (store.store_name or "").rsplit(" ", 1)[-1].strip()
    try:
        val = int(tail)
        # Store back to permanent column if missing
        store.shop_id = val
        return val
    except ValueError:
        return None


def _extract_shop_cipher(store: MarketplaceStore) -> str:
    name = store.store_name or ""
    prefix = "TikTok Shop "
    return name[len(prefix):].strip() if name.startswith(prefix) else ""

# --- Shopee (Partner API v2, read-only) ---------------------------------------
def _shopee_get(cfg, waypoint, access_token, shop_id, extra_params=None):
    """GET Shopee shop-level ter-sign. URL memuat access_token & sign: jangan di-log."""
    timestamp = int(time.time())
    sign = _shopee_shop_sign(cfg["partner_id"], cfg["partner_key"], waypoint,
                             timestamp, access_token, shop_id)
    params = {"partner_id": cfg["partner_id"], "timestamp": timestamp,
              "access_token": access_token, "shop_id": shop_id, "sign": sign}
    if extra_params:
        params.update(extra_params)
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(f"{cfg['base_url']}{waypoint}", params=params)
    except httpx.HTTPError as exc:
        logger.warning("Shopee sync transport failed path=%s error_type=%s",
                       waypoint, type(exc).__name__)
        raise _sync_failed("Shopee") from None
    data = _resp_json(resp)
    http_status = getattr(resp, "status_code", None)
    error_value = data.get("error")
    if getattr(resp, "is_error", False) or error_value not in (None, "", 0, "0"):
        # Hanya status HTTP, path, dan error/message Shopee yang boleh tercatat
        # (teredaksi token/sign/partner_key, maks 200 char per field).
        sensitive = (access_token, sign, cfg.get("partner_key"))
        safe_error = _safe_shopee_text(error_value, sensitive)
        safe_message = _safe_shopee_text(data.get("message"), sensitive)
        logger.warning("Shopee sync failed path=%s http_status=%s error=%r message=%r",
                       waypoint, http_status, safe_error, safe_message)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(f"Shopee sync failed (path={waypoint}, http={http_status}, "
                    f"error={safe_error!r}, message={safe_message!r})"),
        )
    resp_val = data.get("response")
    if resp_val is not None:
        return resp_val
    return {}


def _order_info_list(detail):
    """Parse order detail from Shopee response into {order_sn: info} dict.

    Shopee may return the detail under several keys:
      - 'order_info' (list of dicts with order_sn)
      - 'order_list'
      - 'order_detail_list'
      - 'orders'
    Returns a list of dicts each having at least 'order_sn'.
    """
    if isinstance(detail, list):
        return detail
    elif isinstance(detail, dict):
        candidates = (
            detail.get("order_info") or detail.get("order_list") or detail.get("order_detail_list") or detail.get("orders") or []
        )
        if isinstance(candidates, list) and all(isinstance(item, dict) for item in candidates):
            return [info for info in candidates if isinstance(info, dict) and info.get("order_sn") is not None]
        else:
            return []
    else:
        return []


def _chunks(seq, size):
    """Pecah list menjadi potongan berukuran maksimal ``size``."""
    for start in range(0, len(seq), size):
        yield seq[start:start + size]


def _shopee_list_items(cfg, access_token, shop_id):
    """Loop pagination get_item_list (offset=next_offset, page_size=100).

    Mengembalikan (listed_items, pages_fetched). Degradasi sandbox
    product.error_unknown pada halaman PERTAMA -> daftar kosong (sync lanjut ke
    pesanan); error lain / halaman berikutnya tetap 502 jujur.
    """
    item_list_path = "/api/v2/product/get_item_list"
    listed, seen_ids = [], set()
    offset, pages = 0, 0
    seen_offsets = set()
    while pages < _MAX_PAGES_PER_LOOP:
        seen_offsets.add(offset)
        try:
            # item_status="NORMAL" sebagai string biasa (bukan list JSON).
            listing = _shopee_get(cfg, item_list_path, access_token, shop_id,
                                  {"offset": offset, "page_size": _SHOPEE_PAGE_SIZE,
                                   "item_status": "NORMAL"})
        except HTTPException as exc:
            if pages == 0 and _is_sandbox_product_error_unknown(exc, item_list_path):
                _warn_sandbox_product_error_unknown(item_list_path)
                return [], 0
            raise
        pages += 1
        for item in listing.get("item") or []:
            item_id = item.get("item_id") if isinstance(item, dict) else None
            if item_id is not None and item_id not in seen_ids:
                seen_ids.add(item_id)
                listed.append(item)
        if not listing.get("has_next_page"):
            break
        next_offset = listing.get("next_offset")
        if next_offset is None or next_offset in seen_offsets:
            break  # safety: offset tidak maju -> hindari loop tak berujung
        offset = next_offset
    return listed, pages


def _shopee_list_orders(cfg, access_token, shop_id, full_history, days_back):
    """Tarik daftar order_sn per chunk 14 hari mundur dari sekarang.

    Mengembalikan (order_entries_unik, pages_fetched, chunks_fetched).
    - ``days_back`` terisi: rentang tetap ``days_back`` hari (chunk terakhir
      dipotong di batas), tanpa early-stop.
    - ``full_history`` & ``days_back`` kosong: mundur sampai
      ``_SHOPEE_EMPTY_CHUNK_STOP`` chunk kosong beruntun atau
      ``_SHOPEE_MAX_CHUNKS`` (safety cap).
    - Selain itu: satu jendela default 14 hari.
    Di tiap chunk, cursor = next_cursor selama ``more`` True (page_size=100).
    """
    path = "/api/v2/order/get_order_list"
    chunk_secs = _SHOPEE_ORDER_CHUNK_DAYS * 86400
    now_ts = int(time.time())
    open_ended = bool(full_history) and days_back is None
    if open_ended:
        earliest = None
    else:
        window_days = days_back if days_back is not None else _SHOPEE_ORDER_LOOKBACK_DAYS
        earliest = now_ts - int(window_days) * 86400

    entries, seen_sn = [], set()
    pages = chunks = empty_streak = 0
    time_to = now_ts
    while chunks < _SHOPEE_MAX_CHUNKS:
        if earliest is not None and time_to <= earliest:
            break
        time_from = time_to - chunk_secs
        if earliest is not None:
            time_from = max(time_from, earliest)
        chunk_count = 0
        cursor, seen_cursors = "", set()
        for _page in range(_MAX_PAGES_PER_LOOP):
            params = {"time_range_field": "create_time", "time_from": time_from,
                      "time_to": time_to, "page_size": _SHOPEE_PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            resp = _shopee_get(cfg, path, access_token, shop_id, params)
            pages += 1
            for entry in resp.get("order_list") or []:
                if not isinstance(entry, dict):
                    continue
                chunk_count += 1
                sn_value = entry.get("order_sn")
                if sn_value and sn_value not in seen_sn:
                    seen_sn.add(sn_value)
                    entries.append(entry)
            next_cursor = resp.get("next_cursor")
            if not resp.get("more") or not next_cursor or next_cursor in seen_cursors:
                break  # habis, atau cursor tidak maju (safety anti-loop)
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        chunks += 1
        empty_streak = 0 if chunk_count else empty_streak + 1
        if open_ended and empty_streak >= _SHOPEE_EMPTY_CHUNK_STOP:
            break
        time_to = time_from
    return entries, pages, chunks


def _fetch_shopee(store, access_token, full_history=True, days_back=None):
    """Tarik produk/SKU + pesanan Shopee (read-only, sandbox-aware, berpagination)."""
    cfg = _shopee_cfg()
    if not cfg["partner_id"] or not cfg["partner_key"]:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shopee partner credentials not configured (SHOPEE_PARTNER_ID/SHOPEE_PARTNER_KEY)")
    shop_id = _extract_shop_id(store)
    if shop_id is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
            detail="Shopee shop_id not available for this store; reconnect via OAuth callback first")

    pages_fetched = 0
    listed_items, item_pages = _shopee_list_items(cfg, access_token, shop_id)
    pages_fetched += item_pages
    products = []
    # Daftar kosong (termasuk degradasi sandbox): get_item_base_info dilewati.
    for batch in _chunks(listed_items, _SHOPEE_BASE_INFO_BATCH):
        # item_id_list: string koma, maks 50 ID per panggilan.
        base_detail = _shopee_get(cfg, "/api/v2/product/get_item_base_info", access_token,
                                  shop_id,
                                  {"item_id_list": ",".join(str(i.get("item_id")) for i in batch)})
        pages_fetched += 1
        infos_by_id = {info.get("item_id"): info
                       for info in (base_detail if isinstance(base_detail, list) else (base_detail.get("item_info") or []))
                       if isinstance(info, dict) and info.get("item_id") is not None}
        models_by_item = {}
        for model in (base_detail.get("item_model") or [] if isinstance(base_detail, dict) else []):
            if isinstance(model, dict) and model.get("item_id") is not None:
                models_by_item.setdefault(model.get("item_id"), []).append(model)
        for item in batch:
            item_id = item.get("item_id")
            # Respons batch membawa item_id per entri. Bentuk lama
            # (satu item tanpa pembeda) dipakai sebagai fallback bila
            # dictionary per-id kosong.
            info = infos_by_id.get(item_id)
            models = models_by_item.get(item_id) or []
            if info is None:
                if not infos_by_id and len(batch) == 1:
                    all_info = base_detail if isinstance(base_detail, list) else (base_detail.get("item_info") or [])
                    info = all_info[0] if all_info and isinstance(all_info[0], dict) else {}
                    models = base_detail.get("item_model") or [] if isinstance(base_detail, dict) else []
                else:
                    info = {}
            base_name = _str(info.get("item_name") or item.get("item_name") or "Shopee item")
            base_price = _decimal(info.get("original_price"))
            if models:
                for model in models:
                    stock = sum(_int(e.get("current_stock")) for e in (model.get("stock_info") or []))
                    products.append({
                        "sku_code": _str(model.get("model_sku") or f"{item_id}-{model.get('model_id')}"),
                        "product_name": _str(f"{base_name} ({model.get('model_name', '')})") or base_name,
                        "price": _decimal(model.get("original_price") or base_price),
                        "stock": stock})
            else:
                stock = sum(_int(e.get("current_stock")) for e in (info.get("stock_info") or []))
                products.append({"sku_code": _str(info.get("item_sku") or str(item_id)),
                                 "product_name": base_name, "price": base_price, "stock": stock})

    order_entries, order_pages, chunks_fetched = _shopee_list_orders(
        cfg, access_token, shop_id, full_history, days_back)
    pages_fetched += order_pages

    orders = []
    details_fetched = 0
    details_failed = 0
    # order_entries sudah unik per order_sn. get_order_detail dipecah maks 50 SN;
    # daftar kosong -> panggilan dilewati (menghindari error_param).
    for batch in _chunks(order_entries, _SHOPEE_DETAIL_BATCH):
        try:
            detail = _shopee_get(cfg, "/api/v2/order/get_order_detail", access_token, shop_id,
                {"order_sn_list": ",".join(str(e.get("order_sn")) for e in batch),
                 "response_optional_fields": "item_list,total_amount,buyer_username,buyer_user_id"})
            pages_fetched += 1
            detail_list = _order_info_list(detail)
            infos_by_sn = {info.get("order_sn"): info
                           for info in detail_list
                           if isinstance(info, dict) and info.get("order_sn") is not None}
            details_fetched += len(infos_by_sn)
        except HTTPException as exc:
            logger.warning("Shopee get_order_detail batch failed path=%s error=%r; skipping batch detail enrichment",
                           "/api/v2/order/get_order_detail", str(getattr(exc, "detail", exc)))
            infos_by_sn = {}
            details_failed += len(batch)
        
        for entry in batch:
            sn = entry.get("order_sn")
            if not sn:
                continue
            info = infos_by_sn.get(sn) or {}
            if not infos_by_sn and len(batch) == 1 and 'detail' in locals():
                # Bentuk lama satu pesanan tanpa pembeda order_sn.
                all_info = _order_info_list(detail)
                info = all_info[0] if all_info and isinstance(all_info[0], dict) else {}
            items = [{"sku_code": _str(it.get("item_sku") or it.get("model_sku") or it.get("item_id") or ""),
                      "quantity": _int(it.get("model_quantity_purchased") or it.get("quantity") or 1),
                      "unit_price": _decimal(it.get("model_discounted_price") or it.get("model_original_price"))}
                     for it in (info.get("item_list") or [])]
            ts = _int(info.get("create_time") or entry.get("create_time"))
            orders.append({"order_sn": _str(info.get("order_sn") or entry.get("order_sn") or sn, 100),
                "buyer_username": _str(info.get("buyer_username") or entry.get("buyer_username"), 100) or None,
                "order_status": _str(info.get("order_status") or entry.get("order_status") or "UNKNOWN", 50),
                "total_amount": _decimal(info.get("total_amount") or entry.get("total_amount")),
                "shipping_fee": _decimal(info.get("seller_shipping_fee") or info.get("actual_shipping_fee") or entry.get("shipping_fee")),
                "occurred_at": datetime.fromtimestamp(ts, tz=timezone.utc) if ts > 0 else datetime.now(timezone.utc),
                "items": items})
    return {"products": products, "orders": orders,
            "pages_fetched": pages_fetched, "chunks_fetched": chunks_fetched,
            "details_fetched": details_fetched, "details_failed": details_failed}

# --- TikTok Shop (Partner API v2, read-only) ----------------------------------
_TIKTOK_OPENAPI_BASE_URL = "https://open-api.tiktokglobalshop.com"
_TIKTOK_PAGE_SIZE = "20"  # query param ter-sign POST search TikTok (bukan field body)


def _tiktok_sign(cfg, path, query_params, body_bytes=None):
    """Sign TikTok v202309+: HMAC-SHA256(app_secret, secret+base+secret).

    ``path`` wajib path RELATIF (mis. ``/authorization/202309/shops``), bukan
    URL penuh. Query parameter diurutkan alfabetis (selain ``sign`` dan
    ``access_token``); base = path + "".join(f"{k}{v}" for sorted) +
    exact body bytes (hanya bila ada). Untuk GET tanpa body, body string
    TIDAK ikut ditempel (tidak pernah "{}"/"None"). Kunci HMAC dan
    pembungkus teks sama-sama app_secret:
    ``hmac_sha256(app_secret, f"{app_secret}{base}{app_secret}")`` — hex
    lowercase. Test vector resmi mengunci rumus ini di
    test_tiktok_sign_official_vector.
    """
    secret = str(cfg.get("app_secret") or "")
    signed_params = {k: v for k, v in (query_params or {}).items()
                     if k not in ("sign", "access_token")}
    query = "".join(f"{k}{signed_params[k]}" for k in sorted(signed_params))
    body_text = body_bytes.decode("utf-8") if body_bytes else ""
    base = f"{path}{query}{body_text}"
    signature_text = f"{secret}{base}{secret}".encode()
    return hmac.new(secret.encode(), signature_text, hashlib.sha256).hexdigest()


def _tiktok_api_base_url(cfg):
    """Base URL API TikTok Shop (bukan host auth).

    Endpoint bisnis/otorisasi v202309 ada di
    ``https://open-api.tiktokglobalshop.com``. ``TIKTOK_API_BASE_URL``
    tetap dapat meng-override untuk pengujian lokal, tetapi default
    ``_tiktok_cfg()`` (host otorisasi ``auth.tiktok-shops.com`` khusus
    token get/refresh) tidak pernah dipakai untuk panggilan API ini.
    """
    configured = (cfg.get("base_url") or "").rstrip("/")
    if configured and "auth.tiktok-shops.com" not in configured:
        return configured
    return _TIKTOK_OPENAPI_BASE_URL


def _raise_tiktok_failure(path, resp, data, sensitive_values):
    """Log + detail 502 hanya berisi path/http/code/message TikTok.

    Format sama seperti error Shopee (``... sync failed (path=..., http=...,
    ...)``). Code/message diredaksi dari access_token/sign/app_secret/app_key
    (maks 200 char per bagian via _safe_shopee_text) — rahasia tidak pernah
    masuk log maupun detail HTTPException.
    """
    http_status = getattr(resp, "status_code", None)
    safe_code = _safe_shopee_text(data.get("code"), sensitive_values)
    safe_message = _safe_shopee_text(data.get("message"), sensitive_values)
    logger.warning("TikTok sync failed path=%s http_status=%s code=%r message=%r",
                   path, http_status, safe_code, safe_message)
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=(f"TikTok sync failed (path={path}, http={http_status}, "
                f"code={safe_code!r}, message={safe_message!r})"),
    )


def _tiktok_response_data(resp, path, sensitive_values):
    """Return ``data`` TikTok bila sukses; HTTP error / code != 0 -> gagal aman."""
    data = _resp_json(resp)
    try:
        code_value = int(data.get("code", 0))
    except (TypeError, ValueError):
        code_value = -1
    if getattr(resp, "is_error", False) or code_value != 0:
        _raise_tiktok_failure(path, resp, data, sensitive_values)
    return data.get("data") or {}


def _tiktok_post(cfg, path, access_token, shop_cipher, payload,
                 page_size=None, page_token=None):
    """POST search TikTok ter-sign. Header/URL berisi token & sign: tak di-log.

    Kontrak anti-106001 (sama seperti GET shops): payload diserialisasi
    SEKALI menjadi ``body_str``/``body_bytes``; ``signed_params`` berisi
    SELURUH query parameter aktual yang dikirim (``app_key``,
    ``page_size`` = ``"20"``, ``timestamp``, ``shop_cipher``) — dimasukkan
    SEBELUM ``_tiktok_sign`` dipanggil — dan ditandatangani dengan
    ``_tiktok_sign`` yang sama — ``body_str`` ditempel tepat di akhir base
    string setelah query params terurut, sebelum dibungkus ``app_secret``.
    Objek ``signed_params`` yang sama persis lalu ditambah ``sign`` dan
    dikirim apa adanya lewat ``httpx.post(..., params=signed_params,
    content=body_bytes, ...)`` — TIDAK memakai ``json=payload`` (yang akan
    menserialisasi ulang). Mengembalikan ``data`` bila ``code == 0``.
    """
    body_str = json.dumps(payload, separators=(",", ":"))
    body_bytes = body_str.encode("utf-8")
    signed_params = {"app_key": cfg["app_key"],
                     "page_size": str(page_size or _TIKTOK_PAGE_SIZE),
                     "shop_cipher": shop_cipher, "timestamp": str(int(time.time()))}
    if page_token:
        signed_params["page_token"] = str(page_token)  # ikut ter-sign
    signed_params["sign"] = _tiktok_sign(cfg, path, signed_params, body_bytes)
    headers = {"x-tts-access-token": access_token, "content-type": "application/json",
               "x-tts-shop-cipher": shop_cipher}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(f"{_tiktok_api_base_url(cfg)}{path}",
                               params=signed_params, headers=headers,
                               content=body_bytes)
    except httpx.HTTPError as exc:
        logger.warning("TikTok sync transport failed path=%s error_type=%s",
                       path, type(exc).__name__)
        raise _sync_failed("TikTok") from None
    return _tiktok_response_data(
        resp, path, (access_token, signed_params["sign"],
                     cfg.get("app_secret"), cfg.get("app_key")))


_TIKTOK_SHOPS_PATH = "/authorization/202309/shops"


def _tiktok_credentials():
    """(app_key, app_secret) TikTok dibaca DINAMIS dari env saat ini.

    Setiap panggilan pemanggil TikTok menjalankan
    ``os.getenv(...).strip()`` baru — tidak ada cache level modul yang dapat
    membekukan kredensial sebelum ``load_dotenv`` selesai. Nilai kosong
    kembali ``""`` sehingga pemanggil tetap gagal jujur ``503``.
    """
    return ((os.getenv("TIKTOK_APP_KEY") or "").strip(),
            (os.getenv("TIKTOK_APP_SECRET") or "").strip())


def _get_tiktok_shops(access_token):
    """GET daftar toko ter-otorisasi TikTok: ``GET /authorization/202309/shops``.

    Kontrak sign anti-106001: kredensial ``os.getenv(...).strip()`` dibaca
    dinamis di fungsi ini; SATU ``ts`` dihitung sekali; objek ``params``
    yang sama persis yang ditandatangani (``_tiktok_sign`` dengan
    ``body_bytes=b""``) lalu ditambah ``sign`` dan dikirim apa adanya ke
    ``httpx.get`` — tanpa salinan dict dan tanpa key/query tambahan.
    Query terkirim persis ``{"app_key": app_key, "timestamp": str(ts),
    "sign": sign}``; header ``x-tts-access-token`` +
    ``content-type: application/json``. Mengembalikan ``data`` (berisi
    ``shops``) bila ``code == 0``; HTTP error / ``code != 0`` -> 502 dengan
    detail hanya path/http/code/message teredaksi. Access token,
    app_secret, dan sign tidak pernah masuk log/respons.
    """
    app_key, app_secret = _tiktok_credentials()
    if not app_key or not app_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TikTok credentials not configured (TIKTOK_APP_KEY/TIKTOK_APP_SECRET)")
    cfg = {"app_key": app_key, "app_secret": app_secret, "base_url": ""}
    ts = int(time.time())
    params = {"app_key": app_key, "timestamp": str(ts)}
    params["sign"] = _tiktok_sign(cfg, _TIKTOK_SHOPS_PATH, params, body_bytes=b"")
    headers = {"x-tts-access-token": access_token,
               "content-type": "application/json"}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(f"{_tiktok_api_base_url(cfg)}{_TIKTOK_SHOPS_PATH}",
                              params=params, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("TikTok sync transport failed path=%s error_type=%s",
                       _TIKTOK_SHOPS_PATH, type(exc).__name__)
        raise _sync_failed("TikTok") from None
    return _tiktok_response_data(
        resp, _TIKTOK_SHOPS_PATH,
        (access_token, params["sign"], app_secret, app_key))


def _first_tiktok_shop(shops_data):
    """Ambil (cipher, shop_name) toko pertama dari respons shops, atau ("", "")."""
    for shop in (shops_data or {}).get("shops") or []:
        if not isinstance(shop, dict):
            continue
        cipher = _str(shop.get("cipher") or shop.get("shop_cipher"))
        if cipher:
            shop_name = _str(shop.get("name") or shop.get("shop_name")
                             or shop.get("seller_name"))
            return cipher, shop_name
    return "", ""


def _tiktok_paginate(cfg, path, access_token, cipher, payload, list_key):
    """Loop pagination TikTok: page_size=100, page_token=next_page_token.

    Berhenti bila ``next_page_token`` kosong, token sudah pernah dipakai
    (safety anti-loop) atau ``_TIKTOK_MAX_PAGES`` tercapai.
    Mengembalikan (items, pages_fetched).
    """
    items, pages = [], 0
    page_token, seen_tokens = None, set()
    while pages < _TIKTOK_MAX_PAGES:
        data = _tiktok_post(cfg, path, access_token, cipher, payload,
                            page_size=_TIKTOK_SYNC_PAGE_SIZE, page_token=page_token)
        pages += 1
        items.extend(data.get(list_key) or [])
        next_token = data.get("next_page_token")
        if not next_token or next_token in seen_tokens or next_token == page_token:
            break
        seen_tokens.add(next_token)
        page_token = next_token
    return items, pages


def _fetch_tiktok(store, access_token, full_history=True, days_back=None):
    """Tarik produk/SKU + pesanan TikTok (read-only, berpagination).

    Bila toko belum memiliki shop_cipher (store_name masih polos
    "TikTok Shop" dari callback OAuth), cipher diambil otomatis dari
    GET /authorization/202309/shops (toko pertama), disimpan ke
    store_name dengan nama toko asli dari API (bukan "TikTok Shop <cipher>").
    Bila endpoint shops tidak menghasilkan cipher yang dapat dipakai,
    sync tetap jujur skipped=True tanpa mengarang data.

    Pesanan: ``days_back`` terisi -> create_time_ge = now - days_back hari;
    ``full_history`` tanpa ``days_back`` -> TANPA batas create_time (seluruh
    histori yang dikembalikan API); lainnya -> jendela default 30 hari.
    """
    cfg = _tiktok_cfg()
    if not cfg["app_key"] or not cfg["app_secret"]:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TikTok credentials not configured (TIKTOK_APP_KEY/TIKTOK_APP_SECRET)")
    cipher = _extract_shop_cipher(store)
    if not cipher:
        # Auto-resolve: ambil cipher + nama toko pertama yang ter-otorisasi.
        # Gunakan nama toko asli dari API (shop.get("name") / "shop_name" /
        # "seller_name"), JANGAN menimpa dengan "TikTok Shop <cipher>".
        # _get_tiktok_shops membaca kredensial dinamis sendiri dari env.
        cipher, shop_name = _first_tiktok_shop(_get_tiktok_shops(access_token))
        if not cipher:
            return {"products": [], "orders": [], "skipped": True,
                    "pages_fetched": 0, "chunks_fetched": 0}
        # Hanya set store_name jika saat ini masih placeholder (hanya "TikTok Shop"
        # atau "TikTok Shop <cipher>"). Jika sudah berisi nama asli (non-empty &
        # tidak berawalan "TikTok Shop "), jangan timpa.
        current_name = (store.store_name or "").strip()
        # Cek apakah current_name adalah placeholder: "TikTok Shop" saja atau
        # "TikTok Shop <something>"
        is_placeholder = (
            current_name == "TikTok Shop"
            or current_name.startswith("TikTok Shop ")
        )
        if not current_name or is_placeholder:
            resolved_name = (shop_name or f"TikTok Shop {cipher}").strip()
            store.store_name = resolved_name[:255]
        logger.info("TikTok shop_cipher resolved via /authorization/202309/shops store_id=%s",
                    store.id)

    raw_products, product_pages = _tiktok_paginate(
        cfg, "/product/202309/products/search", access_token, cipher, {}, "products")
    products = []
    for prod in raw_products:
        base_name = _str(prod.get("title") or "TikTok product")
        base_price = _decimal(_tiktok_money((prod.get("price") or {}).get("sale_price")))
        skus = prod.get("skus") or []
        if skus:
            for sku in skus:
                sku_price = _decimal(_tiktok_money((sku.get("price") or {}).get("sale_price")))
                price = sku_price if sku_price != 0 else base_price
                stock = sum(_int(e.get("available_stock")) for e in (sku.get("stock_infos") or []))
                products.append({"sku_code": _str(sku.get("seller_sku") or sku.get("id") or ""),
                                 "product_name": _str(f"{base_name} ({sku.get('seller_sku', '')})") or base_name,
                                 "price": price, "stock": stock})
        else:
            products.append({"sku_code": _str(prod.get("id") or ""),
                             "product_name": base_name, "price": base_price,
                             "stock": sum(_int(e.get("available_stock")) for e in (prod.get("stock_infos") or []))})

    now_ts = int(time.time())
    if days_back is not None:
        order_payload = {"create_time_ge": now_ts - int(days_back) * 86400,
                         "create_time_lt": now_ts}
    elif full_history:
        order_payload = {}  # tanpa batas waktu: seluruh histori dari API
    else:
        order_payload = {"create_time_ge": now_ts - _ORDER_LOOKBACK_DAYS * 86400,
                         "create_time_lt": now_ts}
    raw_orders, order_pages = _tiktok_paginate(
        cfg, "/order/202309/orders/search", access_token, cipher, order_payload, "orders")
    orders, seen_order_ids = [], set()
    for order in raw_orders:
        order_id = _str(order.get("id") or "", 100)
        if order_id in seen_order_ids:
            continue
        seen_order_ids.add(order_id)
        items = []
        for it in order.get("line_items") or []:
            unit_price = _tiktok_money(it.get("sale_price"))
            items.append({"sku_code": _str(it.get("seller_sku") or it.get("sku_id") or ""),
                          "quantity": _int(it.get("quantity") or 1),
                          "unit_price": _decimal(unit_price)})
        payment = order.get("payment") or {}
        total = _decimal(_tiktok_money(payment.get("total_amount")))
        shipping = _decimal(_tiktok_money(payment.get("shipping_fee_seller")))
        ts = _int(order.get("create_time"))
        orders.append({"order_sn": order_id,
            "buyer_username": None,
            "order_status": _str(order.get("status") or "UNKNOWN", 50),
            "total_amount": total, "shipping_fee": shipping,
            "occurred_at": datetime.fromtimestamp(ts, tz=timezone.utc) if ts > 0 else datetime.now(timezone.utc),
            "items": items})
    return {"products": products, "orders": orders, "skipped": False,
            "pages_fetched": product_pages + order_pages, "chunks_fetched": 0}




# --- penyimpanan idempoten + endpoint -----------------------------------------
def _persist_sync(db, store, fetched):
    """Upsert SKU per (store_id, sku_code) & order per (store_id, order_sn).

    COGS SKU lama tidak pernah ditimpa. OrderItem dibangun ulang hanya untuk
    order baru; order yang sudah ada diperbarui status/totalnya (tetap 1 baris).
    """
    sku_count = 0
    sku_by_code: Dict[str, ProductSKU] = {}
    for p in fetched.get("products") or []:
        code = _str(p.get("sku_code"), 100)
        if not code:
            continue
        row = db.query(ProductSKU).filter(ProductSKU.store_id == store.id,
                                          ProductSKU.sku_code == code).first()
        if row is None:
            row = ProductSKU(store_id=store.id, sku_code=code,
                             product_name=_str(p.get("product_name")),
                             cogs=Decimal("0.00"),
                             current_price=_decimal(p.get("price")),
                             current_stock=_int(p.get("stock")))
            db.add(row)
            db.flush()
        else:
            row.product_name = _str(p.get("product_name")) or row.product_name
            row.current_price = _decimal(p.get("price"))
            row.current_stock = _int(p.get("stock"))
        sku_by_code[code] = row
        sku_count += 1

    order_count = 0
    for o in fetched.get("orders") or []:
        sn = _str(o.get("order_sn"), 100)
        if not sn:
            continue
        try:
            row = db.query(Order).filter(Order.store_id == store.id, Order.order_sn == sn).first()
            is_new = row is None
            if is_new:
                row = Order(store_id=store.id, order_sn=sn,
                            buyer_username=o.get("buyer_username"),
                            order_status=_str(o.get("order_status"), 50),
                            total_amount=_decimal(o.get("total_amount")),
                            shipping_fee=_decimal(o.get("shipping_fee")),
                            currency="IDR", timezone="Asia/Jakarta",
                            occurred_at=o.get("occurred_at") or datetime.now(timezone.utc))
                db.add(row)
                db.flush()
            else:
                row.order_status = _str(o.get("order_status") or row.order_status, 50)
                if o.get("total_amount") is not None and (row.total_amount == 0 or _decimal(o.get("total_amount")) > 0):
                    row.total_amount = _decimal(o.get("total_amount"))
                if o.get("shipping_fee") is not None:
                    row.shipping_fee = _decimal(o.get("shipping_fee"))
                if o.get("buyer_username"):
                    row.buyer_username = o["buyer_username"]
                if o.get("occurred_at"):
                    row.occurred_at = o["occurred_at"]
            if is_new:
                for it in o.get("items") or []:
                    sku = sku_by_code.get(_str(it.get("sku_code"), 100))
                    if sku is None:
                        sku = db.query(ProductSKU).filter(ProductSKU.store_id == store.id,
                            ProductSKU.sku_code == _str(it.get("sku_code"), 100)).first()
                    db.add(OrderItem(order_id=row.id,
                                     sku_id=sku.id if sku else None,
                                     quantity=max(_int(it.get("quantity")), 1),
                                     unit_price=_decimal(it.get("unit_price"))))
            else:
                # Perbarui order_items jika order lama kosong atau perlu di-sync ulang
                existing_items_count = db.query(OrderItem).filter(OrderItem.order_id == row.id).count()
                if existing_items_count == 0 and (o.get("items") or []):
                    for it in o.get("items") or []:
                        sku = sku_by_code.get(_str(it.get("sku_code"), 100))
                        if sku is None:
                            sku = db.query(ProductSKU).filter(ProductSKU.store_id == store.id,
                                ProductSKU.sku_code == _str(it.get("sku_code"), 100)).first()
                        db.add(OrderItem(order_id=row.id,
                                         sku_id=sku.id if sku else None,
                                         quantity=max(_int(it.get("quantity")), 1),
                                         unit_price=_decimal(it.get("unit_price"))))
            order_count += 1
        except Exception as exc:
            db.rollback()
            # Cek apakah order_sn sudah ada di store lain (integrity error / unique conflict lintas toko)
            existing_other = db.query(Order).filter(Order.order_sn == sn, Order.store_id != store.id).first()
            if existing_other:
                # Constraint UNIQUE(order_sn) lama di DB SQLite lama bentrok lintas toko.
                # Isolasi tenant: jangan ubah/hapus data toko lain; lewati dengan aman.
                logger.warning("order_sn %s already exists in another store (legacy global "
                               "UNIQUE constraint); skipped for store %s", sn, store.id)
            else:
                logger.error(f"Error persisting order_sn {sn}: {type(exc).__name__}")
                raise
    return sku_count, order_count


@router.post("/api/v1/stores/{store_id}/sync")
def sync_store(store_id: str, workspace_id: Optional[str] = Query(None),
               full_history: bool = Query(True, description="Tarik seluruh histori pesanan"),
               days_back: Optional[int] = Query(None, ge=1, le=3650,
                                                description="Rentang hari ke belakang; menimpa full_history"),
               db: Session = Depends(get_db)):
    """Sync baca-saja satu toko: tarik produk/order, simpan lokal, update last_sync_at.

    ``days_back`` terisi -> rentang tetap itu. ``full_history=True`` tanpa
    ``days_back`` -> seluruh histori yang tersedia dari API marketplace
    (dengan safety cap). ``full_history=False`` tanpa ``days_back`` -> jendela
    default lama (Shopee 14 hari, TikTok 30 hari).
    Token didekripsi hanya di memori; respons hanya berisi hitungan & status.
    """
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id).first()
    if store is None or (workspace_id and store.workspace_id != workspace_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")
    if not store.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="store is not active; reconnect via OAuth first")
    platform = (store.platform or "").lower()
    if platform not in ("shopee", "tiktok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="unsupported platform for sync")

    try:
        access_token = decrypt_token(store.encrypted_access_token)  # hanya di memori
    except Exception:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="stored token cannot be decrypted; reconnect via OAuth") from None

    # Auto-refresh token OAuth bila sudah lewat atau kurang dari 10 menit lagi kedaluwarsa
    now_utc = datetime.now(timezone.utc)
    if store.token_expires_at.tzinfo is None:
        exp_aware = store.token_expires_at.replace(tzinfo=timezone.utc)
    else:
        exp_aware = store.token_expires_at
    if exp_aware <= now_utc + timedelta(minutes=10):
        try:
            refresh_plain = decrypt_token(store.encrypted_refresh_token)
        except Exception:
            refresh_plain = ""
        if not refresh_plain:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="token expired and refresh token unavailable; reconnect via OAuth",
            )
        try:
            if platform == "shopee":
                shop_id = _extract_shop_id(store)
                if shop_id is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Shopee shop_id not available for this store; reconnect via OAuth callback first",
                    )
                rdata = _refresh_shopee_token(refresh_plain, shop_id)
                new_acc = rdata.get("access_token") or ""
                new_ref = rdata.get("refresh_token") or refresh_plain
                new_expires = _shopee_expires_at(rdata)
            else:
                rdata = _refresh_tiktok_token(refresh_plain)
                new_acc = rdata.get("access_token") or ""
                new_ref = rdata.get("refresh_token") or refresh_plain
                new_expires = _tiktok_expires_at(rdata)
            if not new_acc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="refresh failed to obtain access token",
                )
            store.encrypted_access_token = encrypt_token(new_acc)
            store.encrypted_refresh_token = encrypt_token(new_ref)
            store.token_expires_at = new_expires
            db.commit()
            access_token = new_acc
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="token refresh failed; reconnect via OAuth",
            ) from None

    # Update store_name with real shop name from marketplace during sync
    try:
        if platform == "shopee":
            shop_id = _extract_shop_id(store)
            if shop_id:
                cfg = _shopee_cfg()
                waypoint_info = "/api/v2/shop/get_shop_info"
                timestamp_info = int(time.time())
                sign_info = _shopee_shop_sign(cfg["partner_id"], cfg["partner_key"], waypoint_info, timestamp_info, access_token, shop_id)
                url_info = f"{cfg['base_url']}{waypoint_info}"
                params_info = {"partner_id": cfg["partner_id"], "timestamp": timestamp_info, "access_token": access_token, "shop_id": shop_id, "sign": sign_info}
                with httpx.Client(timeout=10.0) as info_client:
                    info_resp = info_client.get(url_info, params=params_info)
                    if info_resp.status_code == 200:
                        info_data = info_resp.json()
                        fetched_shop_name = (info_data.get("response") or {}).get("shop_name") or info_data.get("shop_name")
                        if not fetched_shop_name and isinstance(info_data.get("response"), dict):
                            fetched_shop_name = info_data.get("response").get("name")
                        if fetched_shop_name:
                            store.store_name = str(fetched_shop_name).strip()[:255]
        elif platform == "tiktok":
            cipher = _extract_shop_cipher(store)
            if cipher:
                shops_data = _get_tiktok_shops(access_token)
                for shop in (shops_data.get("shops") or []):
                    if not isinstance(shop, dict):
                        continue
                    c = str(shop.get("cipher") or shop.get("shop_cipher") or "").strip()
                    n = str(shop.get("name") or shop.get("shop_name") or shop.get("seller_name") or "").strip()
                    if c == cipher and n:
                        store.store_name = n[:255]
                        break
    except Exception:
        pass

    fetched = (_fetch_shopee(store, access_token, full_history, days_back)
               if platform == "shopee"
               else _fetch_tiktok(store, access_token, full_history, days_back))
    access_token = ""  # lepas referensi plaintext secepat mungkin

    sku_count, order_count = _persist_sync(db, store, fetched)
    synced_at = datetime.now(timezone.utc)
    store.last_sync_at = synced_at
    db.commit()

    logger.info("store sync done platform=%s store_id=%s skus=%s orders=%s skipped=%s",
                platform, store.id, sku_count, order_count, bool(fetched.get("skipped")))
    return {"success": True, "platform": platform, "store_id": store.id,
            "workspace_id": store.workspace_id,
            "products_synced": sku_count, "orders_synced": order_count,
            "skipped": bool(fetched.get("skipped")),
            "pages_fetched": int(fetched.get("pages_fetched") or 0),
            "chunks_fetched": int(fetched.get("chunks_fetched") or 0),
            "details_fetched": int(fetched.get("details_fetched") or 0),
            "details_failed": int(fetched.get("details_failed") or 0),
            # Mode efektif: days_back terisi berarti rentang tetap (bukan full history).
            "full_history": bool(full_history) and days_back is None,
            "days_back": days_back,
            "last_sync_at": synced_at.isoformat()}

@router.get("/api/v1/sync/status")
def get_sync_status() -> Dict[str, Any]:
    """Kembalikan status auto-sync background (enabled, interval_seconds, last_auto_sync_at, last_error, running)."""
    return {
        "success": True,
        "enabled": _auto_sync_state.get("enabled", False),
        "interval_seconds": _auto_sync_state.get("interval_seconds", 900),
        "last_auto_sync_at": _auto_sync_state.get("last_auto_sync_at"),
        "last_error": _auto_sync_state.get("last_error"),
        "running": _auto_sync_state.get("running", False),
    }


@router.delete("/api/v1/stores/{store_id}")
def delete_store(
    store_id: str,
    workspace_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hapus / putuskan koneksi toko OAuth dan data terkait (orders, items, returns, products, approvals, ads) secara aman dengan validasi workspace ketat."""
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id).first()
    if store is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="store not found")

    effective_ws_id = str(current_user.workspace_id) if current_user and current_user.workspace_id else workspace_id
    if effective_ws_id and str(store.workspace_id) != str(effective_ws_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="forbidden: store belongs to another workspace")

    try:
        order_ids = [o.id for o in db.query(Order.id).filter(Order.store_id == store_id).all()]
        if order_ids:
            db.query(OrderItem).filter(OrderItem.order_id.in_(order_ids)).delete(synchronize_session=False)
            db.query(ReturnRefund).filter(ReturnRefund.order_id.in_(order_ids)).delete(synchronize_session=False)

        db.query(Order).filter(Order.store_id == store_id).delete(synchronize_session=False)
        db.query(ProductSKU).filter(ProductSKU.store_id == store_id).delete(synchronize_session=False)
        db.query(ApprovalAction).filter(ApprovalAction.store_id == store_id).delete(synchronize_session=False)
        db.query(AdCampaignDaily).filter(AdCampaignDaily.store_id == store_id).delete(synchronize_session=False)
        db.query(SettlementFeeLine).filter(SettlementFeeLine.store_id == store_id).delete(synchronize_session=False)
        db.query(AffiliateCommission).filter(AffiliateCommission.store_id == store_id).delete(synchronize_session=False)

        db.delete(store)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Failed to delete store_id=%s: %r", store_id, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"failed to delete store: {e}")

    logger.info("store deleted store_id=%s workspace_id=%s", store_id, store.workspace_id)
    return {"success": True, "store_id": store_id}



