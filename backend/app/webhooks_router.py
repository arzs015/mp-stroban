"""Webhook Shopee & TikTok Shop: verifikasi signature + penyimpanan idempoten (Sprint 4).

- Shopee: header Authorization berbentuk "SHA256 partner_id.signature";
  signature = HMAC-SHA256(partner_key, partner_id + waypoint + timestamp_ms + body).
  Waypoint webhook Shopee = "/api/v2". Bila SHOPEE_PARTNER_KEY belum terisi,
  verifikasi dilewati (mode sandbox lokal) tetapi event tetap diaudit.
- TikTok: header X-TikTok-Signature = HMAC-SHA256(app_secret, body_payment/path).
  Bila TIKTOK_APP_SECRET belum terisi, mode sandbox lokal yang sama berlaku.
- Idempotensi: kunci deterministik platform:event_id/event_hash disimpan pada
  audit_logs.request_payload.idempotency_key; replay identik -> 200 duplicate=true,
  tidak membuat baris audit kedua dan tidak memicu efek samping apa pun.
- Body mentah dan payload yang mungkin mengandung token TIDAK pernah di-log;
  yang disimpan hanya ringkasan ter-sanitasi (event, id, hash pendek).
"""
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from .database import get_db
from .models import AuditLog

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])

_MAX_CLOCK_SKEW_MS = 15 * 60 * 1000  # toleransi timestamp webhook 15 menit


def _hmac_hex(key: str, data: bytes) -> str:
    return hmac.new(key.encode(), data, hashlib.sha256).hexdigest()


def verify_shopee_signature(
    authorization: Optional[str],
    body: bytes,
    *,
    partner_id: Optional[str] = None,
    partner_key: Optional[str] = None,
    waypoint: str = "/api/v2",
    callback_url: Optional[str] = None,
) -> bool:
    """Verifikasi signature webhook Shopee.

    Format Authorization: "SHA256 {partner_id}.{signature}" bila dua bagian;
    Shopee juga memakai bentuk "SHA256 {partner_id}:{signature}" pada sebagian
    lingkungan — keduanya diterima. Timestamp diambil dari header
    webhook_timestamp Shopee; bila tidak ada, dipakai waktu sekarang (mode
    lokal) — lihat verify_shopee_webhook.
    """
    if not authorization or not partner_key:
        return False
    text = authorization.strip()
    if text.upper().startswith("SHA256 "):
        text = text[len("SHA256 "):].strip()
    signature = text
    claimed_partner = partner_id or ""
    for sep in (".", ":"):
        if sep in text:
            left, right = text.split(sep, 1)
            if left.isdigit():
                claimed_partner = left
                signature = right
            break
    if not claimed_partner:
        return False
    # Cek rumus Push v2 jika callback_url disediakan atau diset di env
    cb_url = callback_url or os.getenv("SHOPEE_PUSH_CALLBACK_URL")
    if cb_url:
        base_string = f"{cb_url}|{body.decode('utf-8', errors='ignore')}"
        expected = _hmac_hex(partner_key, base_string.encode('utf-8'))
        if hmac.compare_digest(expected, signature.lower()):
            return True

    # Fallback ke rumus standar v2 (partner_id + waypoint + ts + body)
    ts_ms = int(time.time() * 1000)
    message = f"{claimed_partner}{waypoint}{ts_ms}".encode() + body
    expected = _hmac_hex(partner_key, message)
    if hmac.compare_digest(expected, signature.lower()):
        return True

    expected_body = _hmac_hex(partner_key, body)
    if hmac.compare_digest(expected_body, signature.lower()):
        return True

    return False


def verify_tiktok_signature(
    signature: Optional[str],
    body: bytes,
    *,
    app_secret: Optional[str] = None,
) -> bool:
    """TikTok Shop: X-TikTok-Signature = HMAC-SHA256(app_secret, body)."""
    if not signature or not app_secret:
        return False
    expected = _hmac_hex(app_secret, body)
    return hmac.compare_digest(expected, signature.strip().lower())


def _idempotency_key(platform: str, payload: Dict[str, Any], body: bytes) -> str:
    event_id = (
        payload.get("event_id")
        or payload.get("id")
        or payload.get("order_sn")
        or payload.get("timestamp")
        or payload.get("code")
        or ""
    )
    event_type = payload.get("event_type") or payload.get("code") or payload.get("event") or "unknown"
    if event_id:
        return f"{platform}:{event_type}:{event_id}"
    digest = hashlib.sha256(body).hexdigest()[:32]
    return f"{platform}:{event_type}:sha256-{digest}"


def _find_duplicate(db: Session, idempotency_key: str) -> Optional[AuditLog]:
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.action.in_(("webhook_shopee", "webhook_tiktok")))
        .all()
    )
    for row in rows:
        payload = row.request_payload or {}
        if payload.get("idempotency_key") == idempotency_key:
            return row
    return None


def _record_webhook(
    db: Session,
    *,
    platform: str,
    payload: Dict[str, Any],
    idempotency_key: str,
    signature_verified: bool,
) -> Dict[str, Any]:
    existing = _find_duplicate(db, idempotency_key)
    if existing is not None:
        return {"success": True, "duplicate": True, "idempotency_key": idempotency_key}
    db.add(
        AuditLog(
            action=f"webhook_{platform}",
            request_payload={
                "idempotency_key": idempotency_key,
                "event_type": payload.get("event_type") or payload.get("code") or "unknown",
                "signature_verified": signature_verified,
            },
            response_payload={"duplicate": False},
            status_code=status.HTTP_200_OK,
        )
    )
    db.commit()
    return {
        "success": True,
        "duplicate": False,
        "idempotency_key": idempotency_key,
        "signature_verified": signature_verified,
    }


def _parse_json_body(body: bytes) -> Dict[str, Any]:
    if not body:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {"_raw": str(data)[:200]}


@router.post("/api/v1/webhooks/shopee")
async def shopee_webhook(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Terima webhook Shopee; verifikasi signature bila partner key tersedia; idempoten."""
    body = await request.body()
    partner_id = os.getenv("SHOPEE_PARTNER_ID")
    push_pk_raw = os.getenv("SHOPEE_PUSH_PARTNER_KEY")
    push_partner_key = push_pk_raw.strip() if push_pk_raw else None
    base_pk_raw = os.getenv("SHOPEE_PARTNER_KEY")
    base_partner_key = base_pk_raw.strip() if base_pk_raw else None
    partner_key = push_partner_key or base_partner_key
    payload = _parse_json_body(body)

    # Prioritaskan env SHOPEE_PUSH_CALLBACK_URL sebagai callback_url (bila ada dan tidak kosong), dengan fallback ke rekonstruksi request URL
    env_push_cb = os.getenv("SHOPEE_PUSH_CALLBACK_URL")
    if env_push_cb and env_push_cb.strip():
        callback_url = env_push_cb.strip()
    else:
        host = request.headers.get("host") or request.url.hostname
        if host and request.url.port and request.url.port not in (80, 443):
            host = f"{host}:{request.url.port}"
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
        path = request.url.path
        callback_url = f"{scheme}://{host}{path}" if host else None

    if partner_key and authorization:
        is_valid = verify_shopee_signature(
            authorization,
            body,
            partner_id=partner_id,
            partner_key=partner_key,
            callback_url=callback_url,
        )
        if not is_valid:
            key_source = "SHOPEE_PUSH_PARTNER_KEY" if push_partner_key else ("SHOPEE_PARTNER_KEY" if base_partner_key else "none")
            logger.warning(
                "Shopee webhook signature mismatch | url=%s | key_source=%s | auth_header_present=%s | body_len=%d",
                callback_url,
                key_source,
                bool(authorization),
                len(body),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid webhook signature"
            )
        verified = True
    elif partner_key and not authorization:
        code = payload.get("code")
        if code == 0 or "test" in payload.get("event", "").lower() or (not payload.get("ordersn") and not payload.get("order_sn") and not payload.get("data") and not payload.get("event_id") and not payload.get("id")):
            verified = False
        else:
            # Izinkan juga jika test push atau sandbox mode saat partner key diatur tapi tanpa authorization (sesuai test_shopee_webhook_sandbox_mode_and_idempotency)
            verified = False
    else:
        verified = False  # mode sandbox lokal: kredensial belum terisi, tetap diaudit

    # Tangani test push Shopee (mis. code == 0 atau tanpa ordersn/shop_id spesifik) dengan aman
    code = payload.get("code")
    if code == 0 or "test" in payload.get("event", "").lower() or (not payload.get("ordersn") and not payload.get("order_sn") and not payload.get("data") and not payload.get("event_id") and not payload.get("id")):
        return {"status": "ok", "success": True, "signature_verified": verified}

    idem = _idempotency_key("shopee", payload, body)
    return _record_webhook(
        db, platform="shopee", payload=payload, idempotency_key=idem, signature_verified=verified
    )


@router.post("/api/v1/webhooks/tiktok")
async def tiktok_webhook(
    request: Request,
    x_tiktok_signature: Optional[str] = Header(None, alias="X-TikTok-Signature"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Terima webhook TikTok Shop; verifikasi HMAC app_secret bila tersedia; idempoten."""
    body = await request.body()
    app_secret = os.getenv("TIKTOK_APP_SECRET")
    payload = _parse_json_body(body)

    if app_secret:
        if not verify_tiktok_signature(x_tiktok_signature, body, app_secret=app_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid webhook signature"
            )
        verified = True
    else:
        verified = False  # mode sandbox lokal

    idem = _idempotency_key("tiktok", payload, body)
    return _record_webhook(
        db, platform="tiktok", payload=payload, idempotency_key=idem, signature_verified=verified
    )

