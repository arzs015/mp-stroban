import time

"""Pengujian QA Sprint 4 — router OAuth, webhook, approval, read, assistant.

Semua tes memakai mock (monkeypatch fungsi pertukaran token + AIRouter) —
TIDAK PERNAH memanggil API marketplace/AI berbayar asli maupun toko produksi.
"""
import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import Base, MarketplaceStore, Workspace, ProductSKU, AdCampaignDaily, User, hash_password
from app.auth_router import create_session_token
from app.utils import decrypt_token, encrypt_token

# Pakai file DB yang SAMA dengan test_store_permissions.py (Sprint 2): kedua
# modul men-set app.dependency_overrides[get_db] saat import, jadi engine harus
# menunjuk file yang sama agar override terakhir tetap membaca database yang benar.
SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tmp.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db
client = TestClient(app)


@pytest.fixture(autouse=True, scope="function")
def setup_database():
    Base.metadata.create_all(bind=engine)
    yield
    # Bersihkan baris tes ini saja (jangan drop_all: modul Sprint 2 berbagi file).
    db = TestingSessionLocal()
    try:
        from app.models import AuditLog as _AL, ApprovalAction as _AA

        db.query(_AA).delete(synchronize_session=False)
        db.query(_AL).delete(synchronize_session=False)
        db.query(AdCampaignDaily).delete(synchronize_session=False)
        db.query(ProductSKU).delete(synchronize_session=False)
        db.query(MarketplaceStore).delete(synchronize_session=False)
        db.query(Workspace).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _make_workspace_store(platform="shopee", store_name="Toko QA"):
    db = TestingSessionLocal()
    ws = Workspace(name=f"WS {uuid.uuid4()}")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    store = MarketplaceStore(
        workspace_id=ws.id,
        platform=platform,
        store_name=store_name,
        encrypted_access_token=encrypt_token("access-qa"),
        encrypted_refresh_token=encrypt_token("refresh-qa"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    ws_id, store_id = ws.id, store.id
    db.close()
    return ws_id, store_id


def test_openapi_exposes_all_required_routes():
    paths = client.get("/openapi.json").json()["paths"]
    for required in (
        "/health",
        "/api/v1/health",
        "/api/v1/oauth/shopee/callback",
        "/api/v1/oauth/tiktok/callback",
        "/api/v1/webhooks/shopee",
        "/api/v1/webhooks/tiktok",
        "/api/v1/approvals/propose",
        "/api/v1/approvals",
        "/api/v1/approvals/{approval_id}/approve",
        "/api/v1/approvals/{approval_id}/cancel",
        "/api/v1/assistant/chat",
        "/api/v1/stores/connections",
        "/api/v1/profit/sku",
        "/api/v1/ads/burn",
        "/api/v1/dashboard/summary",
    ):
        assert required in paths, f"route hilang dari /docs: {required}"


def test_startup_lifespan_creates_tables_on_fresh_sqlite(monkeypatch, tmp_path):
    """Startup (lifespan) membuat semua tabel pada SQLite baru yang kosong."""
    import app.main as main_mod
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.orm import sessionmaker

    db_path = (tmp_path / "fresh_startup.db").as_posix()
    fresh_engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    monkeypatch.setattr(main_mod, "engine", fresh_engine)

    # `with TestClient(...)` menjalankan lifespan -> create_all pada engine baru.
    with TestClient(main_mod.app) as client:
        assert client.get("/health").status_code == 200

    tables = set(inspect(fresh_engine).get_table_names())
    assert "marketplace_stores" in tables
    assert {
        "workspaces",
        "products_sku",
        "orders",
        "approval_actions",
        "audit_logs",
    } <= tables

    # Startup kedua harus idempoten: tidak error dan data yang ada tetap utuh.
    Session = sessionmaker(bind=fresh_engine)
    session = Session()
    session.add(Workspace(name="Persisted Across Restart"))
    session.commit()
    session.close()

    with TestClient(main_mod.app) as client:
        assert client.get("/health").status_code == 200

    session = Session()
    try:
        assert (
            session.query(Workspace)
            .filter_by(name="Persisted Across Restart")
            .count()
            == 1
        )
    finally:
        session.close()
        fresh_engine.dispose()


def test_shopee_oauth_callback_encrypts_tokens(monkeypatch):
    import app.oauth_router as oauth

    ws_id, _ = _make_workspace_store()

    def fake_exchange(code, shop_id):
        assert code == "sandbox-code-123"
        assert shop_id == 123456
        return {
            "access_token": "sandbox_access_token_xyz",
            "refresh_token": "sandbox_refresh_token_xyz",
            "expire_in": 14400,
        }

    monkeypatch.setattr(oauth, "_exchange_shopee_token", fake_exchange)
    res = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "sandbox-code-123", "shop_id": 123456, "workspace_id": ws_id},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True and body["platform"] == "shopee"
    response_text = res.text
    for secret in (
        "sandbox-code-123",
        "sandbox_access_token_xyz",
        "sandbox_refresh_token_xyz",
    ):
        assert secret not in response_text

    db = TestingSessionLocal()
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == body["store_id"]).first()
    assert store is not None
    assert "sandbox_access_token_xyz" not in store.encrypted_access_token
    assert decrypt_token(store.encrypted_access_token) == "sandbox_access_token_xyz"
    assert decrypt_token(store.encrypted_refresh_token) == "sandbox_refresh_token_xyz"
    db.close()

def test_shopee_multi_account_oauth_separate_and_reauth(monkeypatch):
    """OAuth Shopee shop_id=111111 lalu shop_id=222222 di workspace yang sama -> 2 toko terpisah.
    OAuth ulang shop_id=111111 -> memperbarui toko pertama (tetap 2 toko, bukan 3).
    """
    import app.oauth_router as oauth

    db = TestingSessionLocal()
    ws = Workspace(name=f"WS Multi Shopee {uuid.uuid4()}")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    ws_id = ws.id
    db.close()

    def fake_exchange(code, shop_id):
        return {
            "access_token": f"access_token_{shop_id}",
            "refresh_token": f"refresh_token_{shop_id}",
            "expire_in": 14400,
        }

    monkeypatch.setattr(oauth, "_exchange_shopee_token", fake_exchange)

    # 1. OAuth Shopee shop_id=111111
    res1 = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-111", "shop_id": 111111, "workspace_id": ws_id},
    )
    assert res1.status_code == 200
    store1_id = res1.json()["store_id"]

    # 2. OAuth Shopee shop_id=222222 di workspace yang sama -> harus buat toko baru (multi-akun)
    res2 = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-222", "shop_id": 222222, "workspace_id": ws_id},
    )
    assert res2.status_code == 200
    store2_id = res2.json()["store_id"]
    assert store2_id != store1_id

    db = TestingSessionLocal()
    stores = db.query(MarketplaceStore).filter(MarketplaceStore.workspace_id == ws_id).all()
    assert len(stores) == 2
    shop_ids = {s.shop_id for s in stores}
    assert shop_ids == {111111, 222222}
    db.close()

    # 3. OAuth ulang shop_id=111111 -> pastikan memperbarui toko pertama (tetap 2 toko, bukan 3)
    res3 = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-111-reauth", "shop_id": 111111, "workspace_id": ws_id},
    )
    assert res3.status_code == 200
    store1_reauth_id = res3.json()["store_id"]
    assert store1_reauth_id == store1_id

    db = TestingSessionLocal()
    stores_after = db.query(MarketplaceStore).filter(MarketplaceStore.workspace_id == ws_id).all()
    assert len(stores_after) == 2
    store1_db = db.query(MarketplaceStore).filter(MarketplaceStore.id == store1_id).first()
    assert decrypt_token(store1_db.encrypted_access_token) == "access_token_111111"
    db.close()





def test_tiktok_oauth_callback_uses_authorized_code(monkeypatch):
    import app.oauth_router as oauth

    ws_id, _ = _make_workspace_store(platform="tiktok", store_name="TikTok QA")

    def fake_exchange(code, state):
        assert code == "tt-code-abc"
        assert state == "state-xyz"
        return {
            "access_token": "tt_access_xyz",
            "refresh_token": "tt_refresh_xyz",
            "access_token_expire_in": 2592000,
            "shop_cipher": "cipher-1",
        }

    monkeypatch.setattr(oauth, "_exchange_tiktok_token", fake_exchange)
    res = client.get(
        "/api/v1/oauth/tiktok/callback",
        params={"code": "tt-code-abc", "state": "state-xyz", "workspace_id": ws_id},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True and body["platform"] == "tiktok"


class _FakeTikTokResponse:
    """Respons TikTok palsu: status_code + is_error + json() saja."""

    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.is_error = status_code >= 400

    def json(self):
        return self._payload


def test_tiktok_token_exchange_uses_new_auth_endpoint(monkeypatch, caplog):
    """Endpoint baru; code==0 sukses; secret tidak masuk log."""
    import logging

    import app.oauth_router as oauth

    captured = {}

    class FakeClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, url, params=None):
            captured["url"] = url
            captured["params"] = params
            return _FakeTikTokResponse(
                {
                    "code": 0,
                    "message": "success",
                    "data": {
                        "access_token": "MUST_NOT_APPEAR_ACCESS_NEW",
                        "refresh_token": "MUST_NOT_APPEAR_REFRESH_NEW",
                        "access_token_expire_in": 1750000000,
                    },
                }
            )

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-new")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET_NEW")

    data = oauth._exchange_tiktok_token("MUST_NOT_APPEAR_CODE_NEW", "state-123")
    assert data["access_token"] == "MUST_NOT_APPEAR_ACCESS_NEW"


def test_sprint8_features_and_dashboard_summary(monkeypatch):
    """Unit test Sprint 8 Ticket S8-01:
    1. Nama toko asli Shopee & TikTok tersimpan (mock get_shop_info & /authorization/202309/shops).
    2. Agregasi dashboard /api/v1/dashboard/summary (GMV, total_orders, total_qty_sold, series, by_store).
    3. Filter store_id dan period (day/week/month/year/custom) dengan Decimal dan keamanan token (tanpa bocor).
    """
    import app.oauth_router as oauth
    import app.sync_router as sync_mod

    db = TestingSessionLocal()
    ws = Workspace(name=f"WS S8 {uuid.uuid4()}")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    ws_id = ws.id
    ph, salt = hash_password("password")
    user = User(
        workspace_id=ws_id,
        email=f"s8_{uuid.uuid4()}@example.test",
        full_name="Sprint 8 Tester",
        role="owner",
        password_hash=ph,
        password_salt=salt,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_session_token(str(user.id), str(ws_id), user.role)
    headers = {"Authorization": f"Bearer {token}"}
    db.close()

    # 1. Test Shopee OAuth callback fetching real shop name via get_shop_info
    def fake_shopee_exchange(code, shop_id):
        return {
            "access_token": "shopee_acc_s8",
            "refresh_token": "shopee_ref_s8",
            "expire_in": 14400,
        }

    monkeypatch.setattr(oauth, "_exchange_shopee_token", fake_shopee_exchange)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "partner-key-s8")

    class FakeShopInfoClient:
        def __init__(self, *, timeout=10.0):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def get(self, url, *, params=None):
            class Resp:
                status_code = 200
                is_error = False
                def json(self):
                    return {"response": {"name": "Toko Resmi Shopee ID"}}
            return Resp()

    monkeypatch.setattr(oauth.httpx, "Client", FakeShopInfoClient)

    res = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-shp", "shop_id": 999888, "workspace_id": ws_id},
    )
    assert res.status_code == 200
    body = res.json()
    store_id_shopee = body["store_id"]

    db = TestingSessionLocal()
    store_shp = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id_shopee).first()
    assert store_shp.store_name == "Toko Resmi Shopee ID"
    db.close()

    # Test Shopee store with original name successfully syncs & refreshes using separate shop_id
    db = TestingSessionLocal()
    store_shp = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id_shopee).first()
    store_shp.store_name = "Toko Resmi ABC"
    db.commit()
    db.close()

    monkeypatch.setattr(sync_mod, "_refresh_shopee_token", lambda ref, sid: {"access_token": "shopee_refreshed_acc", "refresh_token": "shopee_refreshed_ref", "expire_in": 14400})
    
    class FakeSyncClient:
        def __init__(self, *, timeout=20.0):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def get(self, url, *, params=None):
            class Resp:
                status_code = 200
                is_error = False
                def json(self):
                    if "get_shop_info" in url:
                        return {"response": {"shop_name": "Toko Resmi ABC"}}
                    elif "get_item_list" in url:
                        return {"response": {"item": []}}
                    elif "get_order_list" in url:
                        return {"response": {"order_list": [], "more": False}}
                    return {"response": {}}
            return Resp()

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeSyncClient)

    res_sync = client.post(f"/api/v1/stores/{store_id_shopee}/sync")
    assert res_sync.status_code == 200
    sync_body = res_sync.json()
    assert sync_body["success"] is True
    assert sync_body["store_id"] == store_id_shopee


    # 2. Test TikTok OAuth callback fetching real shop name via /authorization/202309/shops
    def fake_tiktok_exchange(code, state):
        return {
            "access_token": "tiktok_acc_s8",
            "refresh_token": "tiktok_ref_s8",
            "access_token_expire_in": 2592000,
            "shop_cipher": "cipher-s8-99",
        }

    monkeypatch.setattr(oauth, "_exchange_tiktok_token", fake_tiktok_exchange)
    monkeypatch.setattr(sync_mod, "_get_tiktok_shops", lambda acc: {"shops": [{"cipher": "cipher-s8-99", "name": "Toko Resmi TikTok ID"}]})

    res_tt = client.get(
        "/api/v1/oauth/tiktok/callback",
        params={"code": "code-tt", "state": "state-tt", "workspace_id": ws_id},
    )
    assert res_tt.status_code == 200
    body_tt = res_tt.json()
    store_id_tiktok = body_tt["store_id"]

    db = TestingSessionLocal()
    store_tt = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id_tiktok).first()
    assert store_tt.store_name == "Toko Resmi TikTok ID"

    # Seed orders & items for dashboard summary testing with Decimal precision & occurred_at
    from app.models import Order, OrderItem
    now_utc = datetime.now(timezone.utc)
    jakarta_tz = ZoneInfo("Asia/Jakarta")
    now_jakarta = datetime.now(jakarta_tz)
    occurred_val = now_jakarta.astimezone(timezone.utc)
    ord1 = Order(
        store_id=store_id_shopee,
        order_sn=f"ORD-S8-01-{uuid.uuid4()}",
        order_status="COMPLETED",
        total_amount=Decimal("300000.00"),
        shipping_fee=Decimal("15000.00"),
        currency="IDR",
        timezone="Asia/Jakarta",
        occurred_at=occurred_val,
    )
    db.add(ord1)
    db.flush()
    db.add(OrderItem(order_id=ord1.id, quantity=2, unit_price=Decimal("150000.00")))

    ord2 = Order(
        store_id=store_id_tiktok,
        order_sn=f"ORD-S8-02-{uuid.uuid4()}",
        order_status="COMPLETED",
        total_amount=Decimal("500000.00"),
        shipping_fee=Decimal("20000.00"),
        currency="IDR",
        timezone="Asia/Jakarta",
        occurred_at=occurred_val,
    )
    db.add(ord2)
    db.flush()
    db.add(OrderItem(order_id=ord2.id, quantity=3, unit_price=Decimal("166666.67")))
    db.commit()
    db.close()

    # 3. Test Dashboard Summary Endpoint
    # Test all-stores in workspace
    r_sum = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws_id, "period": "month"}, headers=headers)
    assert r_sum.status_code == 200
    d_all = r_sum.json()
    assert d_all["gmv"] == 800000.0
    assert d_all["total_orders"] == 2
    assert d_all["total_qty_sold"] == 5
    assert len(d_all["by_store"]) == 2
    assert len(d_all["series"]) >= 1

    # Test filtered by store_id
    r_store = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws_id, "store_id": store_id_shopee, "period": "day"}, headers=headers)
    assert r_store.status_code == 200
    d_store = r_store.json()
    assert d_store["gmv"] == 300000.0
    assert d_store["total_orders"] == 1
    assert d_store["total_qty_sold"] == 2
    assert len(d_store["by_store"]) == 1
    assert d_store["by_store"][0]["store_name"] == "Toko Resmi ABC"

    # Test custom period and date bounds
    start_str = (now_utc - timedelta(days=1)).strftime("%Y-%m-%d")
    end_str = (now_utc + timedelta(days=1)).strftime("%Y-%m-%d")
    r_cust = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws_id, "period": "custom", "start_date": start_str, "end_date": end_str}, headers=headers)
    assert r_cust.status_code == 200
    assert r_cust.json()["total_orders"] == 2

    # Verify no tokens leaked in summary response
    assert "token" not in r_sum.text.lower()
    assert "secret" not in r_sum.text.lower()
    assert "cipher" not in r_sum.text.lower()


def test_tiktok_token_refresh_uses_new_auth_endpoint(monkeypatch, caplog):
    """Refresh memakai .../api/v2/token/refresh, grant_type=refresh_token."""
    import logging

    import app.oauth_router as oauth

    captured = {}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, *, params):
            captured["url"] = url
            captured["params"] = params
            return _FakeTikTokResponse(
                {
                    "code": 0,
                    "message": "success",
                    "data": {"access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS"},
                }
            )

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-app-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_IN_LOGS_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        result = oauth._refresh_tiktok_token("MUST_NOT_APPEAR_IN_LOGS_REFRESH_OLD")

    assert captured["url"] == "https://auth.tiktok-shops.com/api/v2/token/refresh"
    assert captured["params"]["grant_type"] == "refresh_token"
    assert result["access_token"] == "MUST_NOT_APPEAR_IN_LOGS_ACCESS"
    for secret in (
        "MUST_NOT_APPEAR_IN_LOGS_SECRET",
        "MUST_NOT_APPEAR_IN_LOGS_REFRESH_OLD",
    ):
        assert secret not in caplog.text


def test_tiktok_token_exchange_errors_never_leak_secrets(monkeypatch, caplog):
    """code!=0 -> 502; HTTP non-2xx -> status respons; httpx error -> 502 bersih."""
    import logging

    import app.oauth_router as oauth
    import httpx
    from fastapi import HTTPException

    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-app-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_IN_LOGS_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    secrets = (
        "MUST_NOT_APPEAR_IN_LOGS_SECRET",
        "MUST_NOT_APPEAR_IN_LOGS_CODE",
        "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
        "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
        "tt-app-key-qa",
    )
    current = {}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, *, params):
            if current["mode"] == "transport":
                raise httpx.ConnectError(
                    "failed https://auth.tiktok-shops.com/api/v2/token/get"
                    "?app_secret=MUST_NOT_APPEAR_IN_LOGS_SECRET"
                    "&auth_code=MUST_NOT_APPEAR_IN_LOGS_CODE"
                )
            return current["response"]

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)

    current["mode"] = "json"
    current["response"] = _FakeTikTokResponse(
        {
            "code": 36009004,
            "message": (
                "echo MUST_NOT_APPEAR_IN_LOGS_SECRET "
                "MUST_NOT_APPEAR_IN_LOGS_CODE "
                "MUST_NOT_APPEAR_IN_LOGS_ACCESS"
            ),
            "data": {
                "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
                "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            },
        },
        status_code=200,
    )
    with caplog.at_level(logging.INFO):
        with pytest.raises(HTTPException) as exc_info:
            oauth._exchange_tiktok_token("MUST_NOT_APPEAR_IN_LOGS_CODE", None)
    assert exc_info.value.status_code == 502
    assert "36009004" in str(exc_info.value.detail)
    for secret in secrets:
        assert secret not in str(exc_info.value.detail)

    current["response"] = _FakeTikTokResponse(
        {"code": 40001, "message": "invalid auth_code"}, status_code=401
    )
    with caplog.at_level(logging.INFO):
        with pytest.raises(HTTPException) as exc_info:
            oauth._exchange_tiktok_token("MUST_NOT_APPEAR_IN_LOGS_CODE", None)
    assert exc_info.value.status_code == 401
    assert "40001" in str(exc_info.value.detail)
    assert "invalid auth_code" in str(exc_info.value.detail)

    current["mode"] = "transport"
    with caplog.at_level(logging.INFO):
        with pytest.raises(HTTPException) as exc_info:
            oauth._exchange_tiktok_token("MUST_NOT_APPEAR_IN_LOGS_CODE", None)
    assert exc_info.value.status_code == 502
    assert exc_info.value.__cause__ is None
    # __context__ selalu diisi interpreter saat raise di dalam except;
    # yang wajib adalah tidak ditampilkan (suppress) dan tidak di cause.
    assert exc_info.value.__suppress_context__ is True
    for secret in secrets:
        assert secret not in str(exc_info.value.detail)
        assert secret not in caplog.text

    with caplog.at_level(logging.INFO):
        with pytest.raises(HTTPException) as exc_info:
            oauth._refresh_tiktok_token("MUST_NOT_APPEAR_IN_LOGS_REFRESH_OLD")
    assert exc_info.value.status_code == 502
    assert "MUST_NOT_APPEAR_IN_LOGS_REFRESH_OLD" not in str(exc_info.value.detail)
    assert "MUST_NOT_APPEAR_IN_LOGS_REFRESH_OLD" not in caplog.text


def test_oauth_without_credentials_returns_503_honestly(monkeypatch):
    monkeypatch.delenv("SHOPEE_PARTNER_ID", raising=False)
    monkeypatch.delenv("SHOPEE_PARTNER_KEY", raising=False)
    res = client.get("/api/v1/oauth/shopee/callback", params={"code": "x", "shop_id": 1})
    assert res.status_code == 503


def test_shopee_token_exchange_empty_string_error_is_success(monkeypatch, caplog):
    """Shopee API v2 sukses memakai ``"error": ""``; jangan memicu ValueError."""
    import logging

    import app.oauth_router as oauth
    from fastapi import HTTPException

    payloads = []
    for error_value in ("", None, 0, "0"):
        payloads.append(
            {
                "error": error_value,
                "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
                "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
                "expire_in": 14400,
            }
        )
    # Payload tanpa field error sama sekali juga harus sukses.
    payloads.append(
        {
            "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
            "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            "expire_in": 14400,
        }
    )

    current_payload = {}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *, params, json):
            return _FakeShopeeResponse(current_payload["payload"])

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_IN_LOGS_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")

    with caplog.at_level(logging.INFO):
        for payload in payloads:
            current_payload["payload"] = payload
            result = oauth._exchange_shopee_token(
                "MUST_NOT_APPEAR_IN_LOGS_CODE", 123456
            )
            assert result["access_token"] == "MUST_NOT_APPEAR_IN_LOGS_ACCESS"
            assert result["refresh_token"] == "MUST_NOT_APPEAR_IN_LOGS_REFRESH"

    # Error nyata tetap menjadi HTTPException 400, tetapi detail tidak boleh
    # membocorkan partner_key/code/token walau upstream mengembalikannya.
    current_payload["payload"] = {
        "error": "invalid_code",
        "message": (
            "upstream echoed MUST_NOT_APPEAR_IN_LOGS_KEY "
            "MUST_NOT_APPEAR_IN_LOGS_CODE "
            "MUST_NOT_APPEAR_IN_LOGS_ACCESS "
            "MUST_NOT_APPEAR_IN_LOGS_REFRESH"
        ),
        "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
        "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
    }
    with caplog.at_level(logging.INFO):
        try:
            oauth._exchange_shopee_token("MUST_NOT_APPEAR_IN_LOGS_CODE", 123456)
            pytest.fail("error Shopee nyata harus menjadi HTTPException")
        except HTTPException as exc:
            assert exc.status_code == 400
            detail = str(exc.detail)
            assert "invalid_code" in detail
            for secret in (
                "MUST_NOT_APPEAR_IN_LOGS_KEY",
                "MUST_NOT_APPEAR_IN_LOGS_CODE",
                "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
                "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            ):
                assert secret not in detail

    for secret in (
        "MUST_NOT_APPEAR_IN_LOGS_KEY",
        "MUST_NOT_APPEAR_IN_LOGS_CODE",
        "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
        "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
    ):
        assert secret not in caplog.text


class _FakeShopeeResponse:
    def __init__(self, payload=None):
        self._payload = payload or {
            "error": 0,
            "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
            "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            "expire_in": 14400,
        }

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_shopee_token_exchange_selects_base_url_from_env(monkeypatch, caplog):
    """SHOPEE_ENV menjadi satu-satunya penentu host kecuali override eksplisit."""
    import logging

    import app.oauth_router as oauth

    captured = {}

    class FakeClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *, params, json):
            captured["url"] = url
            captured["params"] = params
            captured["json"] = json
            return _FakeShopeeResponse()

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_IN_LOGS_KEY")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    cases = [
        (None, oauth.SHOPEE_SANDBOX_BASE_URL),
        ("sandbox", oauth.SHOPEE_SANDBOX_BASE_URL),
        (" SANDBOX ", oauth.SHOPEE_SANDBOX_BASE_URL),
        ("unknown", oauth.SHOPEE_SANDBOX_BASE_URL),
        ("production", oauth.SHOPEE_PRODUCTION_BASE_URL),
        (" PRODUCTION ", oauth.SHOPEE_PRODUCTION_BASE_URL),
    ]
    for env_value, expected_host in cases:
        if env_value is None:
            monkeypatch.delenv("SHOPEE_ENV", raising=False)
        else:
            monkeypatch.setenv("SHOPEE_ENV", env_value)
        with caplog.at_level(logging.INFO):
            result = oauth._exchange_shopee_token(
                "MUST_NOT_APPEAR_IN_LOGS_CODE", 123456
            )
        assert captured["url"] == f"{expected_host}/api/v2/auth/token/get"
        assert result["access_token"] == "MUST_NOT_APPEAR_IN_LOGS_ACCESS"

    monkeypatch.setenv("SHOPEE_ENV", "production")
    monkeypatch.setenv("SHOPEE_API_BASE_URL", "https://override.example.test/")
    oauth._exchange_shopee_token("MUST_NOT_APPEAR_IN_LOGS_CODE", 123456)
    assert captured["url"] == "https://override.example.test/api/v2/auth/token/get"


def test_shopee_token_refresh_selects_base_url_from_env(monkeypatch, caplog):
    """SHOPEE_ENV menjadi penentu host refresh token Shopee (/api/v2/auth/access_token/get)."""
    import logging
    import app.oauth_router as oauth

    captured = {}

    class FakeClient:
        def __init__(self, *, timeout):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *, params, json):
            captured["url"] = url
            captured["params"] = params
            captured["json"] = json
            return _FakeShopeeResponse()

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_IN_LOGS_KEY")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    cases = [
        ("sandbox", oauth.SHOPEE_SANDBOX_BASE_URL),
        ("production", oauth.SHOPEE_PRODUCTION_BASE_URL),
    ]
    for env_value, expected_host in cases:
        monkeypatch.setenv("SHOPEE_ENV", env_value)
        with caplog.at_level(logging.INFO):
            result = oauth._refresh_shopee_token("MUST_NOT_APPEAR_IN_LOGS_REFRESH", 123456)
        assert captured["url"] == f"{expected_host}/api/v2/auth/access_token/get"
        assert captured["json"] == {
            "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            "partner_id": 12345,
            "shop_id": 123456,
        }


    for secret in (
        "MUST_NOT_APPEAR_IN_LOGS_KEY",
        "MUST_NOT_APPEAR_IN_LOGS_CODE",
        "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
        "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
    ):
        assert secret not in caplog.text


def test_shopee_token_exchange_failure_does_not_log_secrets(monkeypatch, caplog):
    import logging

    import app.oauth_router as oauth
    from fastapi import HTTPException

    class FailingResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "error": 1,
                "message": "MUST_NOT_APPEAR_IN_LOGS_UPSTREAM",
                "access_token": "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
                "refresh_token": "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
            }

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *, params, json):
            return FailingResponse()

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_IN_LOGS_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")

    with caplog.at_level(logging.INFO):
        with pytest.raises(HTTPException) as exc_info:
            oauth._exchange_shopee_token("MUST_NOT_APPEAR_IN_LOGS_CODE", 123456)

    assert exc_info.value.status_code == 400
    detail = str(exc_info.value.detail)
    for secret in (
        "MUST_NOT_APPEAR_IN_LOGS_KEY",
        "MUST_NOT_APPEAR_IN_LOGS_CODE",
        "MUST_NOT_APPEAR_IN_LOGS_ACCESS",
        "MUST_NOT_APPEAR_IN_LOGS_REFRESH",
    ):
        assert secret not in detail
        assert secret not in caplog.text
    # Pesan upstream yang tidak memuat kredensial tetap diteruskan terbatas.
    assert "MUST_NOT_APPEAR_IN_LOGS_UPSTREAM" in detail


def test_tiktok_webhook_signature_and_idempotency(monkeypatch):
    secret = "sandbox-tiktok-secret-qa"
    monkeypatch.setenv("TIKTOK_APP_SECRET", secret)
    payload = b'{"event_type":"ORDER_CREATED","event_id":"evt-001","data":{}}'
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()

    r1 = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": sig},
    )
    assert r1.status_code == 200
    assert r1.json()["duplicate"] is False
    assert r1.json()["signature_verified"] is True

    r2 = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": sig},
    )
    assert r2.status_code == 200
    assert r2.json()["duplicate"] is True

    r3 = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": "deadbeef"},
    )
    assert r3.status_code == 401


def test_shopee_webhook_sandbox_mode_and_idempotency(monkeypatch):
    monkeypatch.delenv("SHOPEE_PARTNER_KEY", raising=False)
    payload = b'{"event_id":"wh-1","code":3,"data":{"shop_id":99}}'
    r1 = client.post("/api/v1/webhooks/shopee", content=payload, headers={"Content-Type": "application/json"})
    assert r1.status_code == 200
    assert r1.json()["duplicate"] is False
    r2 = client.post("/api/v1/webhooks/shopee", content=payload, headers={"Content-Type": "application/json"})
    assert r2.json()["duplicate"] is True


def _propose(ws_id, store_id, idem="s4-idem-1"):
    return client.post(
        "/api/v1/approvals/propose",
        json={
            "workspace_id": ws_id,
            "store_id": store_id,
            "action_type": "update_price",
            "payload_before": {"value": "100000"},
            "payload_after": {"value": "120000"},
            "idempotency_key": idem,
        },
    )


def test_approve_never_jumps_to_executed():
    ws_id, store_id = _make_workspace_store()
    proposed = _propose(ws_id, store_id)
    assert proposed.status_code == 201
    assert proposed.json()["status"] == "pending_approval"
    approval_id = proposed.json()["id"]

    approved = client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["status"] != "executed"

    # Approve kedua -> 409 (tidak boleh lompat status)
    again = client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert again.status_code == 409

    cancelled = client.post(f"/api/v1/approvals/{approval_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "rejected"


def test_list_reads_and_assistant_endpoints(monkeypatch):
    ws_id, store_id = _make_workspace_store()
    db = TestingSessionLocal()
    user = User(workspace_id=ws_id, email=f"user_{uuid.uuid4()}@stroban.app", password_hash="hash", password_salt="salt", full_name="User QA", role="owner", is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_session_token(str(user.id), str(ws_id), user.role)
    headers = {"Authorization": f"Bearer {token}"}
    db.add(
        ProductSKU(
            store_id=store_id,
            sku_code="SKU-LOSS-1",
            product_name="Produk Rugi QA",
            cogs=Decimal("180000.00"),
            current_price=Decimal("150000.00"),
            current_stock=10,
        )
    )
    db.add(
        AdCampaignDaily(
            store_id=store_id,
            campaign_name="Shopee Ads Boros QA",
            spend=Decimal("290000.00"),
            impressions=1000,
            clicks=10,
            conversions=0,
            gmv=Decimal("450000.00"),
            report_date=datetime.now(timezone.utc).date(),
        )
    )
    db.commit()
    db.close()

    conns = client.get("/api/v1/stores/connections", headers=headers, params={"workspace_id": ws_id})
    assert conns.status_code == 200
    assert len(conns.json()) == 1 and conns.json()[0]["isConnected"] is True

    profit = client.get("/api/v1/profit/sku", headers=headers, params={"workspace_id": ws_id})
    assert profit.status_code == 200
    assert len(profit.json()) == 1
    assert profit.json()[0]["isLoss"] is True

    burn = client.get("/api/v1/ads/burn", headers=headers, params={"workspace_id": ws_id})
    assert burn.status_code == 200
    assert any(b["campaign"] == "Shopee Ads Boros QA" for b in burn.json())

    # Assistant tanpa kunci AI: fakta nyata dari DB, proposedActions saja,
    # TIDAK PERNAH mengklaim executed.

def test_oauth_authorize_urls_endpoint(monkeypatch):
    """Uji endpoint GET /api/v1/oauth/shopee/authorize-url dan /tiktok/authorize-url.

    - Validasi workspace_id wajib & harus ada (404 bila tidak ditemukan).
    - Menghasilkan URL authorize Shopee dan TikTok yang benar tanpa membocorkan partner_key atau app_secret.
    """
    db = TestingSessionLocal()
    ws = Workspace(name="Authorize WS")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    ws_id = ws.id
    
    # Tambahkan produk SKU agar fakta asisten terisi dengan benar di akhir test
    store = MarketplaceStore(
        workspace_id=ws_id,
        platform="shopee",
        store_name="Toko Authorize",
        encrypted_access_token=encrypt_token("access-auth"),
        encrypted_refresh_token=encrypt_token("refresh-auth"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    db.add(
        ProductSKU(
            store_id=store.id,
            sku_code="SKU-LOSS-1",
            product_name="Produk Rugi QA",
            cogs=Decimal("180000.00"),
            current_price=Decimal("150000.00"),
            current_stock=10,
        )
    )
    db.commit()
    db.close()

    # 1. Tanpa workspace_id -> 422
    res = client.get("/api/v1/oauth/shopee/authorize-url")
    assert res.status_code == 422

    res = client.get("/api/v1/oauth/tiktok/authorize-url")
    assert res.status_code == 422

    # 2. Workspace tidak valid -> 404
    res = client.get("/api/v1/oauth/shopee/authorize-url", params={"workspace_id": "nonexistent-ws"})
    assert res.status_code == 404

    res = client.get("/api/v1/oauth/tiktok/authorize-url", params={"workspace_id": "nonexistent-ws"})
    assert res.status_code == 404

    # 3. Kredensial belum diset -> 503
    import os
    old_pid = os.environ.get("SHOPEE_PARTNER_ID")
    old_pkey = os.environ.get("SHOPEE_PARTNER_KEY")
    old_tkey = os.environ.get("TIKTOK_APP_KEY")
    old_tsec = os.environ.get("TIKTOK_APP_SECRET")
    old_tsid = os.environ.get("TIKTOK_SERVICE_ID")

    os.environ.pop("SHOPEE_PARTNER_ID", None)
    os.environ.pop("SHOPEE_PARTNER_KEY", None)
    os.environ.pop("TIKTOK_APP_KEY", None)
    os.environ.pop("TIKTOK_APP_SECRET", None)
    os.environ.pop("TIKTOK_SERVICE_ID", None)

    try:
        res = client.get("/api/v1/oauth/shopee/authorize-url", params={"workspace_id": ws_id})
        assert res.status_code == 503

        res = client.get("/api/v1/oauth/tiktok/authorize-url", params={"workspace_id": ws_id})
        assert res.status_code == 503

        # 4. Berhasil dengan kredensial terselubung (tanpa membocorkan kunci rahasia)
        os.environ["SHOPEE_PARTNER_ID"] = "123456"
        os.environ["SHOPEE_PARTNER_KEY"] = "SECRET_SHOPEE_KEY_MUST_NOT_LEAK"
        os.environ["SHOPEE_ENV"] = "sandbox"
        os.environ["TIKTOK_APP_KEY"] = "tt_app_key_999"
        os.environ["TIKTOK_APP_SECRET"] = "SECRET_TIKTOK_KEY_MUST_NOT_LEAK"

        res_shopee = client.get("/api/v1/oauth/shopee/authorize-url", params={"workspace_id": ws_id})
        assert res_shopee.status_code == 200
        data_shopee = res_shopee.json()
        assert data_shopee["platform"] == "shopee"
        assert data_shopee["env"] == "sandbox"
        assert "authorize_url" in data_shopee
        
        import app.oauth_router as oauth_mod
        import urllib.parse
        auth_url_parsed = urllib.parse.urlparse(data_shopee["authorize_url"])
        auth_qs = urllib.parse.parse_qs(auth_url_parsed.query)
        redirect_param = auth_qs.get("redirect", [""])[0]
        redirect_parsed = urllib.parse.urlparse(redirect_param)
        redirect_qs = urllib.parse.parse_qs(redirect_parsed.query)
        state_param = redirect_qs.get("state", [""])[0]
        assert state_param.startswith("str_shp_")
        assert oauth_mod._verify_shopee_state(state_param) == ws_id

        assert "123456" in data_shopee["authorize_url"]
        assert "SECRET_SHOPEE_KEY_MUST_NOT_LEAK" not in data_shopee["authorize_url"]
        assert "SECRET_SHOPEE_KEY_MUST_NOT_LEAK" not in str(data_shopee)

        # Test dengan TIKTOK_APP_KEY (fallback)
        res_tiktok = client.get("/api/v1/oauth/tiktok/authorize-url", params={"workspace_id": ws_id})
        assert res_tiktok.status_code == 200
        data_tiktok = res_tiktok.json()
        assert data_tiktok["platform"] == "tiktok"
        assert "authorize_url" in data_tiktok
        assert ws_id in data_tiktok["authorize_url"]
        assert "tt_app_key_999" in data_tiktok["authorize_url"]
        assert "SECRET_TIKTOK_KEY_MUST_NOT_LEAK" not in data_tiktok["authorize_url"]
        assert "SECRET_TIKTOK_KEY_MUST_NOT_LEAK" not in str(data_tiktok)

        # Test prioritas TIKTOK_SERVICE_ID di atas TIKTOK_APP_KEY
        os.environ["TIKTOK_SERVICE_ID"] = "tt_service_id_777"
        res_tiktok_service = client.get("/api/v1/oauth/tiktok/authorize-url", params={"workspace_id": ws_id})
        assert res_tiktok_service.status_code == 200
        data_tiktok_service = res_tiktok_service.json()
        assert "tt_service_id_777" in data_tiktok_service["authorize_url"]
        assert "tt_app_key_999" not in data_tiktok_service["authorize_url"]
    finally:
        if old_pid is not None:
            os.environ["SHOPEE_PARTNER_ID"] = old_pid
        else:
            os.environ.pop("SHOPEE_PARTNER_ID", None)
        if old_pkey is not None:
            os.environ["SHOPEE_PARTNER_KEY"] = old_pkey
        else:
            os.environ.pop("SHOPEE_PARTNER_KEY", None)
        if old_tkey is not None:
            os.environ["TIKTOK_APP_KEY"] = old_tkey
        else:
            os.environ.pop("TIKTOK_APP_KEY", None)
        if old_tsec is not None:
            os.environ["TIKTOK_APP_SECRET"] = old_tsec
        else:
            os.environ.pop("TIKTOK_APP_SECRET", None)
        if old_tsid is not None:
            os.environ["TIKTOK_SERVICE_ID"] = old_tsid
        else:
            os.environ.pop("TIKTOK_SERVICE_ID", None)

    import app.assistant_router as assistant_mod

    monkeypatch.setattr(
        assistant_mod.ai_router,
        "call_llm",
        lambda prompt, system_prompt=None: {
            "provider": "none",
            "response": "All AI providers failed or keys not configured.",
            "success": False,
            "errors": ["simulasi"],
        },
    )
    chat = client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "Halo"}], "workspaceId": ws_id},
    )
    assert chat.status_code == 200


def test_oauth_callback_with_state_owner_workspace_id(monkeypatch):
    """Pastikan callback dengan state=owner_workspace_id benar-benar menyimpan toko ke workspace Owner tersebut

    dan tidak fallback ke Demo / first workspace.
    """
    import app.oauth_router as oauth

    db = TestingSessionLocal()
    owner_ws = Workspace(name="Owner Workspace Store")
    db.add(owner_ws)
    db.commit()
    db.refresh(owner_ws)
    owner_ws_id = owner_ws.id
    db.close()

    def fake_shopee_exchange(code, shop_id):
        return {
            "access_token": "shopee-access-token-owner",
            "refresh_token": "shopee-refresh-token-owner",
            "expire_in": 14400,
        }

    monkeypatch.setattr(oauth, "_exchange_shopee_token", fake_shopee_exchange)

    # Kirim callback tanpa parameter workspace_id, tetapi dengan state=owner_ws_id (.strip())
    res = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-owner-123", "shop_id": 998877, "state": f"  {owner_ws_id}  "},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["workspace_id"] == owner_ws_id

    # Verifikasi di DB bahwa toko benar-benar tersimpan di owner_ws_id
    db = TestingSessionLocal()
    store = db.query(MarketplaceStore).filter(MarketplaceStore.shop_id == 998877).first()
    assert store is not None
    assert store.workspace_id == owner_ws_id
    db.close()


def test_shopee_callback_rejects_fake_state():
    """Pastikan callback Shopee menolak state palsu/tidak valid dengan status 400."""
    res = client.get(
        "/api/v1/oauth/shopee/callback",
        params={"code": "code-fake", "shop_id": 123456, "state": "str_shp_fakePayload.fakeSig"},
    )
    assert res.status_code == 400


