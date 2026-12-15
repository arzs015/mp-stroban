"""Test sinkronisasi baca-saja + expiry TikTok (semua mock, tanpa API asli).

- test_tiktok_expires_at_*: access_token_expire_in sebagai Unix timestamp
  absolut (>1e9) harus menjadi tanggal absolut yang sama, bukan now+~55
  tahun (2083). Nilai durasi kecil tetap now+duration.
- test_tiktok_oauth_callback_timestamp_expiry: callback TikTok menyimpan
  token_expires_at absolut tersebut.
- test_shopee_sync_*: endpoint POST /stores/{id}/sync memakai host sandbox
  saat SHOPEE_ENV=sandbox, menarik produk + order, meng-upsert SKU/order
  secara idempoten, menyimpan Decimal, memperbarui last_sync_at, dan tidak
  membocorkan token/sign/partner_key ke log maupun respons JSON.
- test_tiktok_sync_*: jalur TikTok ter-sign (mock httpx) meng-upsert data dan
  tidak membocorkan access_token/app_secret/sign.
"""
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

SENSITIVE = (
    "MUST_NOT_APPEAR_ACCESS",
    "MUST_NOT_APPEAR_REFRESH",
    "MUST_NOT_APPEAR_SECRET",
    "MUST_NOT_APPEAR_PARTNER_KEY",
    "MUST_NOT_APPEAR_SIGN",
)


def _fresh_client():
    from app.database import Base, get_db
    from app.main import app

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def _make_store(session_factory, platform="shopee", store_name="Shopee Shop 123456"):
    from app.models import MarketplaceStore, Workspace
    from app.utils import encrypt_token

    db = session_factory()
    ws = Workspace(name="WS Sync")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    store = MarketplaceStore(
        workspace_id=ws.id,
        platform=platform,
        store_name=store_name,
        encrypted_access_token=encrypt_token("MUST_NOT_APPEAR_ACCESS"),
        encrypted_refresh_token=encrypt_token("MUST_NOT_APPEAR_REFRESH"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    store_id, ws_id = store.id, ws.id
    db.close()
    return store_id, ws_id


@pytest.fixture()
def sync_client():
    tc, factory = _fresh_client()
    yield tc, factory
    tc.app.dependency_overrides.pop(getattr(tc.app, "_orig", None), None)


def test_tiktok_expires_at_absolute_timestamp():
    from app.oauth_router import _tiktok_expires_at

    ts = 1767225600  # 2026-01-01T00:00:00Z
    result = _tiktok_expires_at({"access_token_expire_in": ts})
    assert result == datetime.fromtimestamp(ts, tz=timezone.utc)
    assert result.year == 2026  # bukan tahun 2083
    # string numerik juga diperlakukan sebagai timestamp absolut
    assert _tiktok_expires_at({"access_token_expire_in": str(ts)}) == result


def test_tiktok_expires_at_relative_duration():
    from app.oauth_router import _tiktok_expires_at

    before = datetime.now(timezone.utc)
    result = _tiktok_expires_at({"access_token_expire_in": 86400})
    assert before + timedelta(seconds=86400) <= result <= before + timedelta(seconds=86401 + 60)
    # kosong/invalid -> default 30 hari (2592000), tetap masuk akal
    default = _tiktok_expires_at({})
    assert default.year <= before.year + 1


def test_tiktok_oauth_callback_timestamp_expiry(sync_client):
    import app.oauth_router as oauth

    client, factory = sync_client

    def fake_exchange(code, state):
        return {
            "access_token": "MUST_NOT_APPEAR_ACCESS",
            "refresh_token": "MUST_NOT_APPEAR_REFRESH",
            "access_token_expire_in": 1767225600,
            "shop_cipher": "cipher-tt-1",
        }

    original = oauth._exchange_tiktok_token
    oauth._exchange_tiktok_token = fake_exchange
    try:
        res = client.get("/api/v1/oauth/tiktok/callback", params={"code": "c1", "state": "s1"})
    finally:
        oauth._exchange_tiktok_token = original
    assert res.status_code == 200, res.text
    assert "MUST_NOT_APPEAR_ACCESS" not in res.text

    from app.models import MarketplaceStore

    db = factory()
    store = db.query(MarketplaceStore).filter_by(platform="tiktok").first()
    assert store is not None
    expected = datetime.fromtimestamp(1767225600, tz=timezone.utc)
    actual = store.token_expires_at
    if actual.tzinfo is None:
        actual = actual.replace(tzinfo=timezone.utc)
    assert actual == expected
    assert actual.year == 2026
    db.close()

class _FakeResp:
    def __init__(self, payload):
        self._payload = payload
        self.is_error = False
        self.status_code = 200

    def json(self):
        return self._payload


def test_shopee_sync_sandbox_idempotent_and_secret_safe(sync_client, monkeypatch, caplog):
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="shopee", store_name="Shopee Shop 123456")
    calls = []

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params):
            calls.append((url, dict(params)))
            if "get_item_list" in url:
                return _FakeResp({"error": "", "response": {"item": [{"item_id": 555}]}})
            if "get_item_base_info" in url:
                return _FakeResp({"error": "", "response": {
                    "item_info": [{"item_name": "Kaos Polos", "original_price": 75000,
                                   "stock_info": [{"current_stock": 9}]}],
                    "item_model": [{"model_id": 1, "model_sku": "KAOS-M",
                                    "original_price": 75000,
                                    "stock_info": [{"current_stock": 9}]}]}})
            if "get_order_list" in url:
                return _FakeResp({"error": "", "response": {"order_list": [{"order_sn": "250101ABC"}]}})
            if "get_order_detail" in url:
                return _LeaseResp()
            raise AssertionError(url)

    def _LeaseResp():
        return _FakeResp({"error": "", "response": {"order_info": [{
            "order_sn": "250101ABC", "order_status": "READY_TO_SHIP",
            "total_amount": 75000, "buyer_username": "buyer1", "create_time": 1767225600,
            "item_list": [{"item_sku": "KAOS-M", "model_quantity_purchased": 1,
                           "model_discounted_price": 75000}]}]}})

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r1 = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
        r2 = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r1.status_code == 200 and r2.status_code == 200, r1.text + r2.text
    assert r1.json()["products_synced"] == 1 and r1.json()["orders_synced"] == 1
    assert r1.json()["last_sync_at"]
    assert calls and all(
        u.startswith("https://openplatform.sandbox.test-stable.shopee.sg") for u, _ in calls
    ), calls
    for secret in SENSITIVE:
        assert secret not in r1.text and secret not in r2.text
        assert secret not in caplog.text

    from app.models import MarketplaceStore, Order, ProductSKU

    db = factory()
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 1
    sku = db.query(ProductSKU).filter_by(store_id=store_id, sku_code="KAOS-M").first()
    assert isinstance(sku.current_price, Decimal)
    assert Decimal(str(sku.current_price)) == Decimal("75000")
    assert db.query(Order).filter_by(store_id=store_id, order_sn="250101ABC").count() == 1
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    assert store.last_sync_at is not None
    db.close()

def test_tiktok_sync_idempotent_and_secret_safe(sync_client, monkeypatch, caplog):
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop cipher-tt-1")
    seen = []

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, *, params, headers, content):
            seen.append((url, dict(params), dict(headers)))
            if "products/search" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"products": [{
                    "id": "p1", "title": "Sepatu Lari", "price": {"sale_price": "250000"},
                    "skus": [{"id": "s1", "seller_sku": "SKU-TT-1",
                              "price": {"sale_price": "250000"},
                              "stock_infos": [{"available_stock": 4}]}]}]}})
            return _FakeResp({"code": 0, "message": "ok", "data": {"orders": [{
                "id": "TT-ORDER-1", "status": "AWAITING_SHIPMENT", "create_time": 1767225600,
                "payment": {"total_amount": {"value": "250000"},
                            "shipping_fee_seller": {"value": "0"}},
                "line_items": [{"seller_sku": "SKU-TT-1", "quantity": 1,
                                "sale_price": "250000"}]}]}})

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r1 = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
        r2 = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r1.status_code == 200 and r2.status_code == 200, r1.text + r2.text
    assert r1.json()["products_synced"] == 1 and r1.json()["orders_synced"] == 1
    assert seen and all(h.get("x-tts-access-token") == "MUST_NOT_APPEAR_ACCESS" for _, _, h in seen)
    for secret in SENSITIVE:
        assert secret not in r1.text and secret not in r2.text
        assert secret not in caplog.text

    from app.models import MarketplaceStore, Order, ProductSKU

    db = factory()
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 1
    sku = db.query(ProductSKU).filter_by(store_id=store_id, sku_code="SKU-TT-1").first()
    assert Decimal(str(sku.current_price)) == Decimal("250000")
    assert db.query(Order).filter_by(store_id=store_id, order_sn="TT-ORDER-1").count() == 1
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    assert store.last_sync_at is not None
    db.close()


def test_sync_unknown_store_404_and_tiktok_without_cipher_skips(sync_client, monkeypatch):
    client, factory = sync_client
    r = client.post("/api/v1/stores/does-not-exist/sync")
    assert r.status_code == 404

    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop")
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] is True
    assert "MUST_NOT_APPEAR_SECRET" not in r.text and "MUST_NOT_APPEAR_ACCESS" not in r.text


def test_tiktok_refresh_expiry_absolute_timestamp(monkeypatch, caplog):
    """Alur refresh: data _refresh_tiktok_token -> _tiktok_expires_at absolut."""
    import app.oauth_router as oauth

    captured = {}

    class FakeResp:
        is_error = False
        status_code = 200

        def json(self):
            return {"code": 0, "message": "ok", "data": {
                "access_token": "MUST_NOT_APPEAR_ACCESS",
                "refresh_token": "MUST_NOT_APPEAR_REFRESH",
                "access_token_expire_in": 1767225600,
                "shop_cipher": "cipher-tt-1",
            }}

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
            return FakeResp()

    monkeypatch.setattr(oauth.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        token_data = oauth._refresh_tiktok_token("MUST_NOT_APPEAR_REFRESH_OLD")

    assert captured["url"] == "https://auth.tiktok-shops.com/api/v2/token/refresh"
    assert captured["params"]["grant_type"] == "refresh_token"

    expires_at = oauth._tiktok_expires_at(token_data)
    assert expires_at == datetime.fromtimestamp(1767225600, tz=timezone.utc)
    assert expires_at.year == 2026  # bukan tahun 2083 hasil now+durasi

    for secret in SENSITIVE + ("MUST_NOT_APPEAR_REFRESH_OLD",):
        assert secret not in caplog.text


