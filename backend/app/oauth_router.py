"""OAuth callback Shopee & TikTok Shop (Sprint 4).

Keamanan wajib (00-shared-marketplace-core):
- Hanya alur OAuth resmi Partner API; TIDAK PERNAH menerima/menyimpan password penjual.
- Access/refresh token hanya disimpan setelah dienkripsi Fernet (TOKEN_ENCRYPTION_KEY /
  ENCRYPTION_KEY) via app.utils.encrypt_token.
- Semua kredensial partner dibaca dari environment variable; tidak pernah di-log.
- Bila kredensial sandbox/produksi belum terisi, endpoint membalas 503 jujur
  (tidak mengarang token). Tes memonkeypatch fungsi _exchange_* (mock, tanpa API asli).
"""
import hashlib
import hmac
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .database import get_db
from .models import AuditLog, MarketplaceStore, Workspace
from .utils import encrypt_token
from .auth_router import get_current_user
from .models import AuditLog, MarketplaceStore, User, Workspace


logger = logging.getLogger(__name__)

router = APIRouter(tags=["oauth"])


SHOPEE_SANDBOX_BASE_URL = "https://openplatform.sandbox.test-stable.shopee.sg"
SHOPEE_PRODUCTION_BASE_URL = "https://partner.shopeemobile.com"

# Host otorisasi resmi TikTok Shop untuk pertukaran/refresh token.
TIKTOK_AUTH_BASE_URL = "https://auth.tiktok-shops.com"


def _shopee_env() -> str:
    """Kembalikan environment Shopee yang aman: sandbox secara default.

    Hanya nilai ``production`` (case-insensitive) yang memilih host produksi;
    nilai kosong, tidak dikenal, atau sandbox selalu kembali ke sandbox agar
    kegagalan konfigurasi tidak secara tidak sengaja memanggil produksi.
    """
    env = (os.getenv("SHOPEE_ENV") or "sandbox").strip().lower()
    return "production" if env == "production" else "sandbox"


def _shopee_cfg() -> Dict[str, Optional[str]]:
    env = _shopee_env()
    configured_base_url = (os.getenv("SHOPEE_API_BASE_URL") or "").strip().rstrip("/")
    base_url = configured_base_url or (
        SHOPEE_PRODUCTION_BASE_URL if env == "production" else SHOPEE_SANDBOX_BASE_URL
    )
    return {
        "partner_id": os.getenv("SHOPEE_PARTNER_ID"),
        "partner_key": os.getenv("SHOPEE_PARTNER_KEY"),
        "env": env,
        "base_url": base_url,
    }


def _tiktok_cfg() -> Dict[str, Optional[str]]:
    """Baca kredensial TikTok DINAMIS dari env setiap panggilan.

    Tidak ada cache/variabel modul: setiap ``os.getenv`` di sini dijalankan
    saat fungsi pemanggil (exchange/refresh/sync) meminta cfg, sudah melewati
    ``load_dotenv(override=False)`` di ``main``/``database``/``utils``.
    ``.strip()`` membuang spasi/quote tersembunyi dari nilai ``.env`` yang
    dapat mengubah ``app_key`` terkirim sekaligus ``app_secret`` penanda
    tangan (penyebab klasik error 106001). Nilai kosong kembali ``""``.
    """
    return {
        "app_key": (os.getenv("TIKTOK_APP_KEY") or "").strip(),
        "app_secret": (os.getenv("TIKTOK_APP_SECRET") or "").strip(),
        # Host otorisasi resmi TikTok Shop; override hanya untuk pengujian lokal.
        "base_url": ((os.getenv("TIKTOK_API_BASE_URL") or "").strip()
                     or TIKTOK_AUTH_BASE_URL).rstrip("/"),
    }


def _tiktok_transport_exception(detail: str) -> HTTPException:
    """HTTPException 502 bersih tanpa rantai ke exception httpx mentah.

    Dibangun di luar blok ``except``: bila dibuat lalu dilempar dari dalam
    ``except``, interpreter mengisi ``__context__`` dengan exception httpx
    yang string-nya dapat memuat URL query berisi app_secret/auth_code.
    """
    exc = HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=detail,
    )
    exc.__cause__ = None
    exc.__context__ = None
    exc.__suppress_context__ = True
    return exc


def _safe_tiktok_error_detail(data: Dict[str, Any], sensitive_values: list) -> str:
    """Susun detail error TikTok dari JSON saja, dengan redaksi kredensial.

    Nilai ``app_secret``, ``auth_code`` dan token TIDAK PERNAH diteruskan —
    baik dari URL query pada exception httpx maupun dari field JSON upstream
    yang kebetulan menggemakannya. Setiap bagian dibatasi 200 karakter.
    """

    def _part(value: Any) -> str:
        text = "" if value is None else str(value)
        for sensitive in sensitive_values:
            text = text.replace(sensitive, "[REDACTED]")
        return text[:200]

    return f"{_part(data.get('code'))}: {_part(data.get('message') or data.get('error', ''))}"


def _tiktok_expires_at(token_data: Dict[str, Any]) -> datetime:
    """Hitung waktu kedaluwarsa access token TikTok secara akurat.

    TikTok mengembalikan ``access_token_expire_in`` sebagai Unix timestamp
    absolut dalam detik (mis. ``1750000000``). Nilai di atas
    ``1_000_000_000`` karena itu diperlakukan sebagai timestamp absolut via
    ``datetime.fromtimestamp(val, tz=timezone.utc)`` — bukan durasi sejak
    sekarang, yang akan menghasilkan tahun 2083. Nilai kecil diperlakukan
    sebagai durasi detik sejak sekarang; nilai kosong/invalid memakai
    default durasi 2592000 detik (30 hari).
    """
    raw = (token_data or {}).get("access_token_expire_in")
    try:
        val = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        val = 0
    if val > 1_000_000_000:
        return datetime.fromtimestamp(val, tz=timezone.utc)
    if val <= 0:
        val = 2592000
    return datetime.now(timezone.utc) + timedelta(seconds=val)


def _shopee_sign(partner_id: str, partner_key: str, waypoint: str, timestamp: int) -> str:
    """Shopee Partner API: HMAC-SHA256(partner_key, partner_id + waypoint + timestamp)."""
    base = f"{partner_id}{waypoint}{timestamp}".encode()
    return hmac.new(partner_key.encode(), base, hashlib.sha256).hexdigest()


def _shopee_shop_sign(partner_id: str, partner_key: str, waypoint: str, timestamp: int, access_token: str, shop_id: int) -> str:
    """Sign shop-level Shopee Partner API v2 (HMAC-SHA256).
    
    base = partner_id + waypoint + timestamp + access_token + shop_id
    """
    base = f"{partner_id}{waypoint}{timestamp}{access_token}{shop_id}".encode()
    return hmac.new(str(partner_key).encode(), base, hashlib.sha256).hexdigest()




def _store_oauth_tokens(
    db: Session,
    *,
    workspace_id: Optional[str],
    platform: str,
    store_name: str,
    access_token: str,
    refresh_token: str,
    expires_at: datetime,
    shop_id: Optional[int] = None,
) -> MarketplaceStore:
    """Simpan token TERENKRIPSI; update baris lama bila ditemukan, selain itu buat baru.

    Pencocokan update: (workspace_id bila diberikan, platform, store_name atau toko pertama platform tersebut di workspace).
    Skema tidak memiliki kolom password — password penjual memang tidak disimpan.
    """
    if not workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="workspace_id is required and cannot be empty",
        )
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid workspace_id '{workspace_id}'",
        )

    query = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id == workspace_id,
        MarketplaceStore.platform == platform,
    )
    
    # Coba cari berdasarkan shop_id jika ada
    store = None
    if shop_id is not None and platform == "shopee":
        store = query.filter(MarketplaceStore.shop_id == shop_id).first()
    else:
        if shop_id is not None:
            store = query.filter(MarketplaceStore.shop_id == shop_id).first()

        if store is None:
            # Coba cari berdasarkan store_name yang persis sama
            store = query.filter(MarketplaceStore.store_name == store_name).first()
        if store is None:
            # Atau ambil toko pertama di workspace dengan platform yang sama (untuk memperbarui nama toko lama atau placeholder)
            store = query.first()

    if store is None:
        store = MarketplaceStore(
            workspace_id=workspace_id,
            platform=platform,
            store_name=store_name,
            shop_id=shop_id,
            encrypted_access_token=encrypt_token(access_token),
            encrypted_refresh_token=encrypt_token(refresh_token or ""),
            token_expires_at=expires_at,
            is_active=True,
        )
        db.add(store)
    else:
        store.store_name = store_name
        if shop_id is not None:
            store.shop_id = shop_id
        store.encrypted_access_token = encrypt_token(access_token)
        store.encrypted_refresh_token = encrypt_token(refresh_token or "")
        store.token_expires_at = expires_at
        store.is_active = True
    db.commit()
    db.refresh(store)
    return store
def _check_frontend_redirect(request: Request, platform: str, store_id: str) -> Optional[RedirectResponse]:
    """Cek apakah request berasal dari browser dan kembalikan RedirectResponse bila ya."""
    accept = request.headers.get("accept", "")
    format_query = request.query_params.get("format", "")
    is_browser = "text/html" in accept and format_query.lower() != "json"
    if is_browser:
        frontend_url = (os.getenv("FRONTEND_URL") or "http://localhost:8080").strip().rstrip("/")
        redirect_url = f"{frontend_url}/?oauth=success&platform={platform}&store_id={store_id}"
        return RedirectResponse(url=redirect_url, status_code=303)
    return None



def _audit(db: Session, action: str, payload: Dict[str, Any], status_code: int) -> None:
    db.add(AuditLog(action=action, request_payload=payload, status_code=status_code))
    db.commit()


# --- pertukaran token (bisa dimonkeypatch di tes; tanpa kredensial -> 503) --
def _shopee_expires_at(token_data: Dict[str, Any]) -> datetime:
    """Hitung kedaluwarsa access token Shopee dari ``expire_in`` (detik dari sekarang).

    Shopee mengembalikan ``expire_in`` sebagai durasi detik (mis. 14400 = 4 jam).
    Nilai kosong/invalid/tidak positif memakai default 14400 detik, sama seperti
    callback OAuth. Mengikuti pola ``_tiktok_expires_at`` untuk TikTok.
    """
    raw = (token_data or {}).get("expire_in")
    try:
        seconds = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        seconds = 0
    if seconds <= 0:
        seconds = 14400
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


def _refresh_shopee_token(refresh_token: str, shop_id: int) -> Dict[str, Any]:
    """Refresh token Shopee Partner API v2: POST /api/v2/auth/access_token/get.

    Host dipilih dari SHOPEE_ENV (sandbox/production) via _shopee_cfg; sign
    mengikuti rumus publik partner_id+waypoint+timestamp. Body memuat
    refresh_token + partner_id + shop_id. Exception httpx mentah tidak diteruskan
    ke log/respons (URL memuat sign). Error upstream diredaksi dari partner_key,
    refresh token lama, dan token baru sebelum menjadi detail 400.
    """
    cfg = _shopee_cfg()
    if not cfg["partner_id"] or not cfg["partner_key"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shopee partner credentials not configured (SHOPEE_PARTNER_ID/SHOPEE_PARTNER_KEY)",
        )
    waypoint = "/api/v2/auth/access_token/get"
    timestamp = int(time.time())
    sign = _shopee_sign(cfg["partner_id"], cfg["partner_key"], waypoint, timestamp)
    url = f"{cfg['base_url']}{waypoint}"
    params = {"partner_id": cfg["partner_id"], "timestamp": timestamp, "sign": sign}
    body = {"refresh_token": refresh_token, "partner_id": int(cfg["partner_id"]), "shop_id": int(shop_id)}
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, params=params, json=body)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError:
        raise _tiktok_transport_exception("Shopee token refresh request failed") from None

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Shopee OAuth refresh error: invalid response",
        )
    err = data.get("error")
    if err not in (None, "", 0, "0"):
        sensitive_values = [
            str(value)
            for value in (
                cfg.get("partner_key"),
                refresh_token,
                data.get("access_token"),
                data.get("refresh_token"),
            )
            if value
        ]

        def _safe_part(value: Any) -> str:
            text = "" if value is None else str(value)
            for sensitive in sensitive_values:
                text = text.replace(sensitive, "[REDACTED]")
            return text[:200]

        raise HTTPException(
            status_code=400,
            detail=(
                f"Shopee OAuth refresh error: {_safe_part(err)} "
                f"({_safe_part(data.get('message', ''))})"
            ),
        )
    return data


def _exchange_shopee_token(code: str, shop_id: int) -> Dict[str, Any]:
    cfg = _shopee_cfg()
    if not cfg["partner_id"] or not cfg["partner_key"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shopee partner credentials not configured (SHOPEE_PARTNER_ID/SHOPEE_PARTNER_KEY)",
        )
    waypoint = "/api/v2/auth/token/get"
    timestamp = int(time.time())
    sign = _shopee_sign(cfg["partner_id"], cfg["partner_key"], waypoint, timestamp)
    url = f"{cfg['base_url']}{waypoint}"
    params = {"partner_id": cfg["partner_id"], "timestamp": timestamp, "sign": sign}
    body = {"code": code, "shop_id": shop_id}
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(url, params=params, json=body)
        resp.raise_for_status()
        data = resp.json()
    err = data.get("error")
    if err not in (None, "", 0, "0"):
        # Jangan pernah meneruskan kredensial/token ke log atau respons JSON.
        # Redaksi nilai sensitif yang mungkin ikut terbawa upstream, lalu
        # batasi panjang detail error agar tidak membocorkan payload mentah.
        sensitive_values = [
            str(value)
            for value in (
                cfg.get("partner_key"),
                code,
                data.get("access_token"),
                data.get("refresh_token"),
            )
            if value
        ]

        def _safe_detail_part(value: Any) -> str:
            text = "" if value is None else str(value)
            for sensitive in sensitive_values:
                text = text.replace(sensitive, "[REDACTED]")
            return text[:200]

        err_text = _safe_detail_part(err)
        message_text = _safe_detail_part(data.get("message", ""))
        raise HTTPException(
            status_code=400,
            detail=f"Shopee OAuth error: {err_text} ({message_text})",
        )
    return data


def _exchange_tiktok_token(code: str, state: Optional[str]) -> Dict[str, Any]:
    """Penukaran token TikTok Shop memakai grant_type=authorized_code (wajib).

    Endpoint: ``GET https://auth.tiktok-shops.com/api/v2/token/get``.
    Respons TikTok dianggap sukses hanya bila ``code == 0``.

    app_secret & auth_code berada di query string, sehingga exception httpx
    mentah (HTTPStatusError/ConnectError/dll.) dapat membocorkan keduanya
    lewat repr URL ke log. Karena itu semua jalur error di sini diubah
    menjadi HTTPException bersih: status HTTP dan pesan error/message
    diekstrak dari JSON TikTok saja, tanpa meneruskan exception mentah.
    """
    cfg = _tiktok_cfg()
    if not cfg["app_key"] or not cfg["app_secret"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TikTok credentials not configured (TIKTOK_APP_KEY/TIKTOK_APP_SECRET)",
        )
    url = f"{cfg['base_url']}/api/v2/token/get"
    params = {
        "app_key": cfg["app_key"],
        "app_secret": cfg["app_secret"],
        "auth_code": code,
        "grant_type": "authorized_code",
    }

    def _sensitive_values(data: Optional[Dict[str, Any]] = None) -> list:
        inner = (data or {}).get("data") or {}
        values = [
            str(value)
            for value in (
                cfg.get("app_key"),
                cfg.get("app_secret"),
                code,
                inner.get("access_token") if isinstance(inner, dict) else None,
                inner.get("refresh_token") if isinstance(inner, dict) else None,
                (data or {}).get("access_token"),
                (data or {}).get("refresh_token"),
            )
            if value
        ]
        return values

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, params=params)
    except httpx.HTTPError:
        # Jangan log/teruskan repr exception: pesan httpx dapat memuat URL
        # lengkap berisi app_secret & auth_code.
        raise _tiktok_transport_exception("TikTok token exchange request failed") from None

    def _resp_json() -> Dict[str, Any]:
        try:
            parsed = resp.json()
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    data = _resp_json()

    if resp.is_error:
        # Status HTTP non-2xx: detail HANYA dari JSON TikTok (code/message),
        # teredaksi; status respons dipertahankan.
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"TikTok OAuth error: {_safe_tiktok_error_detail(data, _sensitive_values(data))}",
        )

    try:
        code_value = int(data.get("code", 0))
    except (TypeError, ValueError):
        code_value = -1
    if code_value != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"TikTok OAuth error: {_safe_tiktok_error_detail(data, _sensitive_values(data))}",
        )
    return data.get("data") or {}


def _refresh_tiktok_token(refresh_token: str) -> Dict[str, Any]:
    """Refresh token TikTok Shop: ``GET .../api/v2/token/refresh``.

    ``grant_type=refresh_token``; sukses hanya bila ``code == 0``. Pola
    penanganan error identik dengan pertukaran token: exception httpx
    mentah tidak pernah diteruskan karena URL memuat app_secret &
    refresh_token.
    """
    cfg = _tiktok_cfg()
    if not cfg["app_key"] or not cfg["app_secret"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TikTok credentials not configured (TIKTOK_APP_KEY/TIKTOK_APP_SECRET)",
        )
    url = f"{cfg['base_url']}/api/v2/token/refresh"
    params = {
        "app_key": cfg["app_key"],
        "app_secret": cfg["app_secret"],
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    sensitive_values = [
        str(value)
        for value in (cfg.get("app_key"), cfg.get("app_secret"), refresh_token)
        if value
    ]
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, params=params)
    except httpx.HTTPError:
        # Sama seperti exchange: 502 bersih tanpa rantai exception httpx.
        raise _tiktok_transport_exception("TikTok token refresh request failed") from None

    def _resp_json() -> Dict[str, Any]:
        try:
            parsed = resp.json()
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    data = _resp_json()
    sensitive_values.extend(
        str(value)
        for value in (
            data.get("access_token"),
            data.get("refresh_token"),
            (data.get("data") or {}).get("access_token")
            if isinstance(data.get("data"), dict)
            else None,
            (data.get("data") or {}).get("refresh_token")
            if isinstance(data.get("data"), dict)
            else None,
        )
        if value
    )

    if resp.is_error:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"TikTok OAuth error: {_safe_tiktok_error_detail(data, sensitive_values)}",
        )
    try:
        code_value = int(data.get("code", 0))
    except (TypeError, ValueError):
        code_value = -1
    if code_value != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"TikTok OAuth error: {_safe_tiktok_error_detail(data, sensitive_values)}",
        )
    return data.get("data") or {}


# --- Otorisasi Authorize-URL Endpoints (Stroban) --------------------------
@router.get("/api/v1/oauth/shopee/authorize-url")
def get_shopee_authorize_url(
    workspace_id: str = Query(..., description="ID workspace tujuan otorisasi (wajib)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Buat URL OAuth resmi Shopee sesuai SHOPEE_ENV (sandbox vs live).

    Menggunakan partner_id, partner_key, redirect_url dari .env, timestamp,
    dan signature HMAC-SHA256 (waypoint: /api/v2/shop/auth_partner).
    Parameter state mencakup workspace_id agar callback mengetahui tujuan.
    """
    ws_id = workspace_id.strip()
    ws = db.query(Workspace).filter(Workspace.id == ws_id).first()
    if ws is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace with id '{ws_id}' not found",
        )

    cfg = _shopee_cfg()
    if not cfg["partner_id"] or not cfg["partner_key"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shopee partner credentials not configured (SHOPEE_PARTNER_ID/SHOPEE_PARTNER_KEY)",
        )

    shopee_redirect_env = (os.getenv("SHOPEE_REDIRECT_URI") or os.getenv("SHOPEE_REDIRECT_URL") or "").strip().strip('"').strip("'")
    if not shopee_redirect_env:
        env_mode = (os.getenv("ENVIRONMENT") or os.getenv("RAILWAY_ENVIRONMENT") or "").strip().lower()
        is_production = env_mode in ("production", "prod", "live")
        if is_production:
            logger.warning("Production environment detected but SHOPEE_REDIRECT_URI / SHOPEE_REDIRECT_URL is not configured! Falling back to localhost:8000.")
        logger.info("Using resolved Shopee redirect URL | env_var=%s | source=%s", "SHOPEE_REDIRECT_URI/SHOPEE_REDIRECT_URL", "fallback")
        redirect_url = "http://localhost:8000/api/v1/oauth/shopee/callback"
    else:
        logger.info("Using resolved Shopee redirect URL | env_var=%s | configured=yes", "SHOPEE_REDIRECT_URI or SHOPEE_REDIRECT_URL")
        redirect_url = shopee_redirect_env
    waypoint = "/api/v2/shop/auth_partner"
    timestamp = int(time.time())
    sign = _shopee_sign(cfg["partner_id"], cfg["partner_key"], waypoint, timestamp)
    base_url = cfg["base_url"]
    
    # Shopee partner authorization URL format
    import urllib.parse
    query_params = {
        "partner_id": cfg["partner_id"],
        "timestamp": timestamp,
        "sign": sign,
        "redirect": redirect_url,
        "state": ws_id,
    }
    encoded_query = urllib.parse.urlencode(query_params)
    authorize_url = f"{base_url}{waypoint}?{encoded_query}"

    return {
        "platform": "shopee",
        "env": cfg["env"],
        "authorize_url": authorize_url,
    }


@router.get("/api/v1/oauth/tiktok/authorize-url")
def get_tiktok_authorize_url(
    workspace_id: str = Query(..., description="ID workspace tujuan otorisasi (wajib)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Buat URL OAuth resmi TikTok Shop menggunakan service_id/app_key dari .env.

    Parameter state mencakup workspace_id agar callback mengetahui tujuan.
    """
    ws_id = workspace_id.strip()
    ws = db.query(Workspace).filter(Workspace.id == ws_id).first()
    if ws is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace with id '{ws_id}' not found",
        )

    tiktok_service_id = (os.getenv("TIKTOK_SERVICE_ID") or "").strip()
    tiktok_app_key = (os.getenv("TIKTOK_APP_KEY") or "").strip()
    service_id_to_use = tiktok_service_id or tiktok_app_key

    if not service_id_to_use:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TikTok credentials not configured (TIKTOK_APP_KEY/TIKTOK_SERVICE_ID)",
        )

    # TikTok authorize endpoint (service_id or app_key)
    # Standard TikTok Shop Partner center auth URL: https://services.tiktokshop.com/open/authorize or auth.tiktok-shops.com
    tiktok_auth_host = (os.getenv("TIKTOK_AUTH_HOST") or "https://services.tiktokshop.com").strip().rstrip("/")
    tiktok_redirect_env = (os.getenv("TIKTOK_REDIRECT_URI") or os.getenv("TIKTOK_REDIRECT_URL") or "").strip().strip('"').strip("'")
    if not tiktok_redirect_env:
        env_mode = (os.getenv("ENVIRONMENT") or os.getenv("RAILWAY_ENVIRONMENT") or "").strip().lower()
        is_production = env_mode in ("production", "prod", "live")
        if is_production:
            logger.warning("Production environment detected but TIKTOK_REDIRECT_URI / TIKTOK_REDIRECT_URL is not configured! Falling back to localhost:8000.")
        logger.info("Using resolved TikTok redirect URL | env_var=%s | source=%s", "TIKTOK_REDIRECT_URI/TIKTOK_REDIRECT_URL", "fallback")
        redirect_url = "http://localhost:8000/api/v1/oauth/tiktok/callback"
    else:
        logger.info("Using resolved TikTok redirect URL | env_var=%s | configured=yes", "TIKTOK_REDIRECT_URI or TIKTOK_REDIRECT_URL")
        redirect_url = tiktok_redirect_env

    import urllib.parse
    query_params = {
        "service_id": service_id_to_use,
        "state": ws_id,
    }
    if redirect_url:
        query_params["redirect_uri"] = redirect_url

    authorize_url = f"{tiktok_auth_host}/open/authorize?{urllib.parse.urlencode(query_params)}"

    return {
        "platform": "tiktok",
        "authorize_url": authorize_url,
    }

@router.get("/api/v1/oauth/shopee/callback")
def shopee_oauth_callback(
    request: Request,
    code: str = Query(..., description="Kode otorisasi dari sandbox Shopee (bukan password)"),
    shop_id: int = Query(..., description="ID toko Shopee hasil otorisasi"),
    workspace_id: Optional[str] = Query(None, description="Workspace pemilik toko (opsional)"),
    state: Optional[str] = Query(None, description="State anti-CSRF / workspace_id"),
    db: Session = Depends(get_db),
) -> Any:
    """Terima code + shop_id dari Shopee, tukar token, simpan TERENKRIPSI.

    Jika workspace_id kosong/None, ambil workspace_id dari parameter state (lakukan .strip()).
    Validasi bahwa workspace_id tersebut benar-benar ada di tabel Workspace.
    """
    cfg = _shopee_cfg()
    if not cfg["partner_id"] or not cfg["partner_key"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Shopee partner credentials not configured (SHOPEE_PARTNER_ID/SHOPEE_PARTNER_KEY)",
        )

    resolved_ws_id = workspace_id
    if not resolved_ws_id and state:
        resolved_ws_id = state.strip()
    if resolved_ws_id:
        resolved_ws_id = resolved_ws_id.strip()

    if not resolved_ws_id:
        frontend_url = (os.getenv("FRONTEND_URL") or "http://localhost:8080").strip().rstrip("/")
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            return RedirectResponse(url=f"{frontend_url}/?oauth=error&reason=invalid_workspace", status_code=303)
        raise HTTPException(status_code=400, detail="workspace_id or state is required")

    ws = db.query(Workspace).filter(Workspace.id == resolved_ws_id).first()
    if ws is None:
        frontend_url = (os.getenv("FRONTEND_URL") or "http://localhost:8080").strip().rstrip("/")
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            return RedirectResponse(url=f"{frontend_url}/?oauth=error&reason=invalid_workspace", status_code=303)
        raise HTTPException(status_code=400, detail=f"Invalid workspace_id '{resolved_ws_id}'")

    token_data = _exchange_shopee_token(code, shop_id)
    access_token = token_data.get("access_token") or ""
    refresh_token = token_data.get("refresh_token") or ""
    expire_in = int(token_data.get("expire_in") or 14400)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expire_in)

    shop_name = f"Shopee Shop {shop_id}"
    try:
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
                    shop_name = str(fetched_shop_name).strip()[:255]
    except Exception:
        pass

    store = _store_oauth_tokens(
        db,
        workspace_id=resolved_ws_id,
        platform="shopee",
        store_name=shop_name,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        shop_id=shop_id,
    )
    _audit(
        db,
        "oauth_shopee_callback",
        {"shop_id": shop_id, "store_id": store.id, "workspace_id": store.workspace_id},
        status.HTTP_200_OK,
    )
    redirect_resp = _check_frontend_redirect(request, "shopee", store.id)
    if redirect_resp is not None:
        return redirect_resp
    return {
        "success": True,
        "platform": "shopee",
        "shop_id": shop_id,
        "store_id": store.id,
        "workspace_id": store.workspace_id,
        "token_expires_at": expires_at.isoformat(),
    }


@router.get("/api/v1/oauth/tiktok/callback")
def tiktok_oauth_callback(
    request: Request,
    code: str = Query(..., description="Kode otorisasi dari sandbox TikTok Shop"),
    state: Optional[str] = Query(None, description="State anti-CSRF dari alur TikTok"),
    workspace_id: Optional[str] = Query(None, description="Workspace pemilik toko (opsional)"),
    db: Session = Depends(get_db),
) -> Any:
    """Terima code + state dari TikTok Shop; tukar token dengan grant_type=authorized_code.

    Jika workspace_id kosong/None, ambil workspace_id dari parameter state (lakukan .strip()).
    Validasi bahwa workspace_id tersebut benar-benar ada di tabel Workspace.
    """
    resolved_ws_id = workspace_id
    if not resolved_ws_id and state:
        resolved_ws_id = state.strip()
    if resolved_ws_id:
        resolved_ws_id = resolved_ws_id.strip()

    if not resolved_ws_id:
        frontend_url = (os.getenv("FRONTEND_URL") or "http://localhost:8080").strip().rstrip("/")
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            return RedirectResponse(url=f"{frontend_url}/?oauth=error&reason=invalid_workspace", status_code=303)
        raise HTTPException(status_code=400, detail="workspace_id or state is required")

    ws = db.query(Workspace).filter(Workspace.id == resolved_ws_id).first()
    if ws is None:
        frontend_url = (os.getenv("FRONTEND_URL") or "http://localhost:8080").strip().rstrip("/")
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            return RedirectResponse(url=f"{frontend_url}/?oauth=error&reason=invalid_workspace", status_code=303)
        raise HTTPException(status_code=400, detail=f"Invalid workspace_id '{resolved_ws_id}'")

    token_data = _exchange_tiktok_token(code, state)
    access_token = token_data.get("access_token") or ""
    refresh_token = token_data.get("refresh_token") or ""
    expires_at = _tiktok_expires_at(token_data)
    shop_cipher = str(token_data.get("shop_cipher") or "")
    store_name = f"TikTok Shop {shop_cipher}" if shop_cipher else "TikTok Shop"
    if access_token:
        try:
            from .sync_router import _get_tiktok_shops
            shops_resp = _get_tiktok_shops(access_token)
            for shop in (shops_resp.get("shops") or []):
                if not isinstance(shop, dict):
                    continue
                c = str(shop.get("cipher") or shop.get("shop_cipher") or "").strip()
                n = str(shop.get("name") or shop.get("shop_name") or shop.get("seller_name") or "").strip()
                if shop_cipher and c == shop_cipher and n:
                    store_name = n[:255]
                    break
                elif not shop_cipher and c and n:
                    shop_cipher = c
                    store_name = n[:255]
                    break
        except Exception:
            pass

    if resolved_ws_id is not None:
        existing_store = (
            db.query(MarketplaceStore)
            .filter(
                MarketplaceStore.workspace_id == resolved_ws_id,
                MarketplaceStore.platform == "tiktok",
            )
            .first()
        )
        if existing_store is not None:
            existing_name = (existing_store.store_name or "").strip()
            is_placeholder = (
                not existing_name
                or existing_name == "TikTok Shop"
                or existing_name.startswith("TikTok Shop ")
            )
            if not is_placeholder:
                store_name = existing_name

    store = _store_oauth_tokens(
        db,
        workspace_id=resolved_ws_id,
        platform="tiktok",
        store_name=store_name,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
    )
    _audit(
        db,
        "oauth_tiktok_callback",
        {"store_id": store.id, "workspace_id": store.workspace_id, "has_state": bool(state)},
        status.HTTP_200_OK,
    )
    redirect_resp = _check_frontend_redirect(request, "tiktok", store.id)
    if redirect_resp is not None:
        return redirect_resp
    return {
        "success": True,
        "platform": "tiktok",
        "store_id": store.id,
        "workspace_id": store.workspace_id,
        "token_expires_at": expires_at.isoformat(),
    }


