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
import hashlib
import hmac
import json
import logging
import time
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


def test_tiktok_money_unwraps_string_number_and_dict_forms():
    """_tiktok_money: string/angka langsung, dict value, dan dict amount."""
    from app.sync_router import _decimal, _tiktok_money

    assert _decimal(_tiktok_money("150000")) == Decimal("150000")
    assert _decimal(_tiktok_money(150000)) == Decimal("150000")
    assert _decimal(_tiktok_money({"value": "150000"})) == Decimal("150000")
    assert _decimal(_tiktok_money({"amount": "150000"})) == Decimal("150000")
    # value didahulukan bila kedua kunci ada; bentuk kosong/invalid -> 0.00.
    assert _decimal(_tiktok_money({"value": "1", "amount": "2"})) == Decimal("1")
    assert _decimal(_tiktok_money(None)) == Decimal("0.00")
    assert _decimal(_tiktok_money({})) == Decimal("0.00")
    assert _decimal(_tiktok_money("bukan-angka")) == Decimal("0.00")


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
    from app.models import Workspace

    client, factory = sync_client
    db = factory()
    ws = Workspace(name="WS Test")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    ws_id = ws.id
    db.close()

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
        res = client.get("/api/v1/oauth/tiktok/callback", params={"code": "c1", "state": str(ws_id)})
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
                # Order hanya ada di chunk pertama; chunk berikutnya kosong
                # sehingga full_history berhenti setelah 6 chunk kosong beruntun.
                if abs(int(time.time()) - params["time_to"]) > 60:
                    return _FakeResp({"error": "", "response": {"order_list": []}})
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
    # get_item_list wajib offset=0, page_size=100, item_status="NORMAL" (string biasa).
    item_list_params = [p for u, p in calls if "get_item_list" in u]
    assert item_list_params and all(
        p.get("offset") == 0 and p.get("page_size") == 100 and p.get("item_status") == "NORMAL"
        and isinstance(p.get("item_status"), str)
        for p in item_list_params
    ), item_list_params
    # get_item_base_info: satu panggilan batch per sync (test memanggil sync 2x)
    # dengan item_id_list string koma.
    base_info_calls = [p for u, p in calls if "get_item_base_info" in u]
    assert len(base_info_calls) == 2, base_info_calls
    assert all(
        p.get("item_id_list") == "555"
        and isinstance(p.get("item_id_list"), str)
        and "item_id" not in p
        for p in base_info_calls
    ), base_info_calls
    # Penarikan pesanan full_history: 1 chunk berisi + 6 chunk kosong beruntun
    # = 7 get_order_list per sync (2 sync = 14), masing-masing create_time/14 hari/100,
    # + satu get_order_detail batch per sync.
    order_list_calls = [p for u, p in calls if "get_order_list" in u]
    assert len(order_list_calls) == 14, order_list_calls
    assert all(
        p.get("time_range_field") == "create_time"
        and "time_range_type" not in p
        and p.get("page_size") == 100
        and isinstance(p.get("time_from"), int)
        and isinstance(p.get("time_to"), int)
        and p["time_to"] - p["time_from"] == 14 * 86400
        for p in order_list_calls
    ), order_list_calls
    order_detail_calls = [p for u, p in calls if "get_order_detail" in u]
    assert len(order_detail_calls) == 2, order_detail_calls
    assert all(
        p.get("order_sn_list") == "250101ABC"
        and isinstance(p.get("order_sn_list"), str)
        and "order_sn" not in p
        and p.get("response_optional_fields") == "item_list,total_amount,buyer_username,buyer_user_id"
        for p in order_detail_calls
    ), order_detail_calls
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


def _expected_tiktok_sign(secret, path, params, body_bytes=b""):
    """Rumus sign TikTok v202309+: hmac_sha256(secret, secret+base+secret).

    base = path + "".join(f"{k}{params[k]}" for k sorted) + body;
    parameter ``sign`` dan ``access_token`` selalu dikecualikan.
    """
    signed = {k: v for k, v in params.items() if k not in ("sign", "access_token")}
    query = "".join(f"{k}{signed[k]}" for k in sorted(signed))
    base = f"{path}{query}{body_bytes.decode('utf-8') if body_bytes else ''}"
    return hmac.new(str(secret).encode(), f"{secret}{base}{secret}".encode(),
                    hashlib.sha256).hexdigest()


def test_tiktok_sign_official_vector():
    """Unit test vector resmi TikTok Shop untuk GET shops tanpa body.

    Mengunci sekaligus: hanya path relatif "/authorization/202309/shops"
    yang masuk base (bukan URL penuh); body string GET tidak ditempel
    (tidak pernah "{}"/"None"); parameter terurut alfabetis tanpa "sign"/
    "access_token"; dibungkus app_secret + base + app_secret; HMAC-SHA256
    app_secret dengan hasil hex lowercase persis.
    """
    from app.sync_router import _tiktok_sign

    cfg = {"app_key": "29a39d", "app_secret": "e59af819cc"}
    params = {"app_key": "29a39d", "timestamp": "1623812664"}
    expected = "b596b73e0cc6de07ac26f036364178ab16b0a907af13d43f0a0cd2345f582dc8"

    # Tanpa body_bytes (default None), body kosong b"", dan params yang
    # dicampur sign/access_token harus menghasilkan sign resmi yang sama.
    assert _tiktok_sign(cfg, "/authorization/202309/shops", params) == expected
    assert _tiktok_sign(cfg, "/authorization/202309/shops", params,
                        body_bytes=b"") == expected
    noisy_params = dict(params, sign="will-be-excluded",
                        access_token="will-be-excluded")
    assert _tiktok_sign(cfg, "/authorization/202309/shops", noisy_params) == expected
    assert _expected_tiktok_sign("e59af819cc", "/authorization/202309/shops",
                                 params) == expected
    assert expected == expected.lower() and len(expected) == 64


def test_tiktok_shops_request_signed_params_equal_sent_params(monkeypatch, caplog):
    """Inspeksi LANGSUNG httpx mock: yang di-sign = yang dikirim, apa adanya.

    Mengunci kontrak anti-106001 pada fungsi pemanggil
    ``_get_tiktok_shops``: kredensial dibaca dinamis ``os.getenv(...).strip()``
    (env dengan spasi di sekitar nilai harus ter-strip sebelum terkirim),
    satu ``ts``, params persis ``{"app_key", "timestamp", "sign"}`` tanpa key
    tambahan, ``sign`` adalah ``_tiktok_sign`` atas dict yang sama dengan
    ``body_bytes=b""`` (formula resmi, path relatif), dict terkirim adalah
    objek yang sama dengan yang ditandatangani (``is``), URL & header persis,
    dan kredensial dinamis: menimpa env lalu memanggil lagi memakai nilai baru.
    """
    import app.sync_router as sync_mod

    calls = []

    class FakeResp:
        is_error = False
        status_code = 200

        def json(self):
            return {"code": 0, "message": "ok",
                    "data": {"shops": [{"cipher": "cipher-x", "name": "Toko X"}]}}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            calls.append((url, params, dict(headers)))
            return FakeResp()

    signed_calls = []
    original_sign = sync_mod._tiktok_sign

    def capturing_sign(cfg, path, query_params, body_bytes=None):
        signed_calls.append((dict(cfg), path, query_params, body_bytes))
        return original_sign(cfg, path, query_params, body_bytes)

    monkeypatch.setattr(sync_mod, "_tiktok_sign", capturing_sign)
    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "  tt-key-live  ")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "  secret-live  ")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        data = sync_mod._get_tiktok_shops("MUST_NOT_APPEAR_ACCESS")
        # Dinamis: nilai env BARU dipakai pada panggilan berikutnya.
        monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-live-2")
        monkeypatch.setenv("TIKTOK_APP_SECRET", "secret-live-2")
        sync_mod._get_tiktok_shops("MUST_NOT_APPEAR_ACCESS")

    assert data == {"shops": [{"cipher": "cipher-x", "name": "Toko X"}]}, data
    assert len(calls) == 2, calls
    assert len(signed_calls) == 2, signed_calls
    now = int(time.time())
    for idx, (url, params, headers) in enumerate(calls):
        app_key = ("tt-key-live" if idx == 0 else "tt-key-live-2")
        app_secret = ("secret-live" if idx == 0 else "secret-live-2")
        assert url == ("https://open-api.tiktokglobalshop.com"
                       "/authorization/202309/shops"), url
        assert headers == {"x-tts-access-token": "MUST_NOT_APPEAR_ACCESS",
                           "content-type": "application/json"}, headers
        # Dict yang ditandatangani adalah objek yang sama dengan yang dikirim.
        signed_cfg, signed_path, signed_params, signed_body = signed_calls[idx]
        assert signed_params is params
        assert signed_path == "/authorization/202309/shops", signed_path
        assert signed_body == b"", signed_body
        assert signed_cfg["app_secret"] == app_secret, signed_cfg
        # Query terkirim persis tiga key, tanpa key tambahan apa pun.
        assert set(params) == {"app_key", "timestamp", "sign"}, params
        assert params["app_key"] == app_key, params
        assert isinstance(params["timestamp"], str), params
        assert abs(now - int(params["timestamp"])) <= 5, params
        cfg = {"app_key": app_key, "app_secret": app_secret}
        expected = sync_mod._tiktok_sign(
            cfg, "/authorization/202309/shops", params, body_bytes=b"")
        assert params["sign"] == expected, params
        assert params["sign"] == _expected_tiktok_sign(
            app_secret, "/authorization/202309/shops", params), params

    for secret in ("MUST_NOT_APPEAR_ACCESS", "secret-live", "secret-live-2",
                   "tt-key-live", "tt-key-live-2", calls[0][1]["sign"],
                   calls[1][1]["sign"]):
        assert secret not in caplog.text


def test_tiktok_post_signed_params_and_body_equal_sent(monkeypatch, caplog):
    """POST TikTok: yang di-sign = yang dikirim (params + body), tanpa json=.

    Mengunci kontrak anti-106001 jalur POST (products/orders search):
    payload diserialisasi SEKALI (``separators=(",", ":")``); ``sign``
    dihitung dengan ``_tiktok_sign`` yang sama atas ``signed_params``
    berisi seluruh query parameter aktual (``app_key``, ``timestamp``,
    ``shop_cipher``) dengan ``body_str`` ditempel di akhir base string;
    request dikirim via ``content=body_bytes`` (bukan ``json=payload``)
    dengan objek params yang sama persis yang ditandatangani (``is``) dan
    byte body terkirim identik dengan body yang di-sign.
    """
    import app.sync_router as sync_mod

    calls = []
    signed_calls = []
    original_sign = sync_mod._tiktok_sign

    def capturing_sign(cfg, path, query_params, body_bytes=None):
        signed_calls.append((dict(cfg), path, query_params, body_bytes))
        return original_sign(cfg, path, query_params, body_bytes)

    class FakeResp:
        is_error = False
        status_code = 200

        def json(self):
            return {"code": 0, "message": "ok", "data": {"ok": True}}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, *, params, headers, content):
            calls.append((url, params, dict(headers), bytes(content)))
            return FakeResp()

    monkeypatch.setattr(sync_mod, "_tiktok_sign", capturing_sign)
    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    cfg = {"app_key": "tt-key-post", "app_secret": "MUST_NOT_APPEAR_SECRET",
           "base_url": ""}
    payload = {"create_time_ge": 1700000000, "create_time_lt": 1700086400}

    with caplog.at_level(logging.INFO):
        data = sync_mod._tiktok_post(
            cfg, "/product/202309/products/search", "MUST_NOT_APPEAR_ACCESS",
            "cipher-post-1", payload)
        sync_mod._tiktok_post(
            cfg, "/order/202309/orders/search", "MUST_NOT_APPEAR_ACCESS",
            "cipher-post-1", payload)

    assert data == {"ok": True}, data
    assert len(calls) == 2 and len(signed_calls) == 2, (calls, signed_calls)
    now = int(time.time())
    paths = ["/product/202309/products/search", "/order/202309/orders/search"]
    expected_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    for idx, (url, params, headers, content) in enumerate(calls):
        assert url == f"https://open-api.tiktokglobalshop.com{paths[idx]}", url
        assert headers == {"x-tts-access-token": "MUST_NOT_APPEAR_ACCESS",
                           "content-type": "application/json",
                           "x-tts-shop-cipher": "cipher-post-1"}, headers
        # Objek yang ditandatangani adalah objek yang sama dengan yang dikirim.
        signed_cfg, signed_path, signed_params, signed_body = signed_calls[idx]
        assert signed_params is params
        assert signed_path == paths[idx], signed_path
        assert signed_cfg["app_secret"] == "MUST_NOT_APPEAR_SECRET", signed_cfg
        # Body yang di-sign dan body yang dikirim identik (serialisasi tunggal).
        assert bytes(signed_body) == expected_body
        assert content == expected_body
        assert json.loads(content.decode("utf-8")) == payload, content
        # page_size BUKAN field body — hanya query param ter-sign "20".
        assert "page_size" not in json.loads(content.decode("utf-8")), content
        # Query terkirim persis seluruh parameter aktual + sign, tanpa tambahan.
        assert set(params) == {"app_key", "page_size", "timestamp",
                               "shop_cipher", "sign"}, params
        assert params["page_size"] == "20" and isinstance(params["page_size"], str), params
        assert params["app_key"] == "tt-key-post", params
        assert params["shop_cipher"] == "cipher-post-1", params
        assert "access_token" not in params, params
        assert isinstance(params["timestamp"], str), params
        assert abs(now - int(params["timestamp"])) <= 5, params
        assert params["sign"] == original_sign(
            cfg, paths[idx], params, expected_body), params
        assert params["sign"] == _expected_tiktok_sign(
            "MUST_NOT_APPEAR_SECRET", paths[idx], params, expected_body), params

    for secret in ("MUST_NOT_APPEAR_ACCESS", "MUST_NOT_APPEAR_SECRET",
                   "tt-key-post", calls[0][1]["sign"], calls[1][1]["sign"]):
        assert secret not in caplog.text


def test_tiktok_sync_without_cipher_resolves_via_authorized_shops(
    sync_client, monkeypatch, caplog
):
    """Tanpa cipher: auto-resolve via GET /authorization/202309/shops, simpan, lanjut sync.

    Mengunci: URL + header (x-tts-access-token, Content-Type) + query
    (app_key/timestamp/sign saja, tanpa shop_cipher) pada panggilan GET;
    rumus sign v202309+ secret-wrapped; cipher toko pertama tersimpan ke
    store_name format "TikTok Shop <cipher>"; produk/pesanan tetap
    ter-sync; tidak ada kebocoran token/secret/sign ke log/respons.
    """
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop")
    get_calls = []
    post_calls = []

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            get_calls.append((url, dict(params), dict(headers)))
            if "/authorization/202309/shops" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"shops": [
                    {"cipher": "cipher-auto-9", "name": "Toko Auto"}]}})
            raise AssertionError(url)

        def post(self, url, *, params, headers, content):
            post_calls.append((url, dict(params), dict(headers), bytes(content)))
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
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["skipped"] is False, body
    assert body["products_synced"] == 1 and body["orders_synced"] == 1, body

    # --- Panggilan GET shops: URL, header, query, dan sign v202309+ ----------
    assert len(get_calls) == 1, get_calls
    url, params, headers = get_calls[0]
    assert url == "https://open-api.tiktokglobalshop.com/authorization/202309/shops", url
    assert headers.get("x-tts-access-token") == "MUST_NOT_APPEAR_ACCESS", headers
    assert headers.get("content-type") == "application/json", headers
    assert set(params) == {"app_key", "timestamp", "sign"}, params
    assert "shop_cipher" not in params and "access_token" not in params, params
    assert params.get("app_key") == "tt-key-qa", params
    expected_sign = _expected_tiktok_sign(
        "MUST_NOT_APPEAR_SECRET", "/authorization/202309/shops", params)
    assert params.get("sign") == expected_sign, params

    # --- Produk/pesanan tetap ditarik memakai cipher hasil resolve ----------
    assert post_calls and all(
        h.get("x-tts-shop-cipher") == "cipher-auto-9" for _, _, h, _ in post_calls
    ), post_calls
    for url_p, params_p, headers_p, content_p in post_calls:
        path_p = url_p.replace("https://open-api.tiktokglobalshop.com", "")
        assert headers_p.get("content-type") == "application/json", headers_p
        payload_p = json.loads(bytes(content_p).decode("utf-8"))
        # Byte terkirim adalah serialisasi tunggal separators (",", ":") —
        # byte yang sama inilah yang masuk rumus sign di bawah.
        assert bytes(content_p) == json.dumps(
            payload_p, separators=(",", ":")).encode("utf-8"), content_p
        # shop_cipher adalah query parameter AKTUAL yang dikirim sekaligus
        # ikut ter-sign (bukan hanya di header) — yang di-sign = yang dikirim.
        assert params_p.get("shop_cipher") == "cipher-auto-9", params_p
        assert params_p.get("page_size") == "100", params_p
        assert set(params_p) == {"app_key", "page_size", "timestamp",
                                 "shop_cipher", "sign"}, params_p
        assert "page_size" not in payload_p, payload_p
        expected_p = _expected_tiktok_sign(
            "MUST_NOT_APPEAR_SECRET", path_p, params_p, bytes(content_p))
        assert params_p.get("sign") == expected_p, (url_p, params_p)

    # --- Cipher tersimpan ke store_name format aman (dari nama toko asli API) ---
    from app.models import MarketplaceStore, Order, ProductSKU

    db = factory()
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    # Setelah fix: store_name harus berisi nama toko asli dari API (seperti "Toko Auto")
    # BUKAN "TikTok Shop <cipher>", dan jangan menimpa nama jika sudah ada.
    assert store.store_name == "Toko Auto", store.store_name
    assert store.last_sync_at is not None
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 1
    assert db.query(Order).filter_by(store_id=store_id, order_sn="TT-ORDER-1").count() == 1
    db.close()

    for secret in SENSITIVE + (expected_sign,):
        assert secret not in r.text
        assert secret not in caplog.text


def test_tiktok_sync_preserves_real_name_and_handles_empty_name(sync_client, monkeypatch):
    """Pastikan sync TikTok menyimpan 'Stroban' dan tidak menimpa nama asli saat field name kosong."""
    client, factory = sync_client
    # Toko sudah memiliki nama asli "Stroban"
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="Stroban")

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            if "/authorization/202309/shops" in url:
                # API mengembalikan name kosong atau ROW_ (meskipun seharusnya asli)
                return _FakeResp({"code": 0, "message": "ok", "data": {"shops": [
                    {"cipher": "cipher-empty-name", "name": ""}]}})
            raise AssertionError(url)

        def post(self, url, *, params, headers, content):
            if "products/search" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"products": []}})
            return _FakeResp({"code": 0, "message": "ok", "data": {"orders": []}})

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "secret")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
    assert r.status_code == 200, r.text

    from app.models import MarketplaceStore
    db = factory()
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    # Nama asli "Stroban" TIDAK boleh tertimpa meskipun API mengembalikan name kosong
    assert store.store_name == "Stroban", store.store_name
    db.close()


def test_tiktok_sync_money_string_and_amount_forms(sync_client, monkeypatch, caplog):
    """Payload TikTok asli: uang berupa string langsung + dict amount/value.

    payment.total_amount string "150000" (bukan dict) harus tersimpan
    Decimal("150000") — bukan 0.00 — bersama shipping_fee_seller dict
    amount, sale_price produk/SKU dict amount, dan line item dict value.
    """
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop cipher-tt-money")

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, *, params, headers, content):
            if "products/search" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"products": [{
                    "id": "p-money", "title": "Sepatu Uang", 
                    "price": {"sale_price": {"amount": "175000"}},
                    "skus": [{"id": "s-money", "seller_sku": "SKU-TT-MONEY",
                              "price": {"sale_price": {"amount": "175000"}},
                              "stock_infos": [{"available_stock": 3}]}]}]}})
            return _FakeResp({"code": 0, "message": "ok", "data": {"orders": [{
                "id": "TT-ORDER-MONEY", "status": "AWAITING_SHIPMENT", "create_time": 1767225600,
                "payment": {"total_amount": "150000",
                            "shipping_fee_seller": {"amount": "10000"}},
                "line_items": [{"seller_sku": "SKU-TT-MONEY", "quantity": 2,
                                "sale_price": {"value": "75000"}}]}]}})

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 200, r.text
    assert r.json()["products_synced"] == 1 and r.json()["orders_synced"] == 1

    from app.models import Order, OrderItem, ProductSKU

    db = factory()
    sku = db.query(ProductSKU).filter_by(store_id=store_id, sku_code="SKU-TT-MONEY").first()
    assert sku is not None
    assert isinstance(sku.current_price, Decimal)
    assert Decimal(str(sku.current_price)) == Decimal("175000")

    order = db.query(Order).filter_by(store_id=store_id, order_sn="TT-ORDER-MONEY").first()
    assert order is not None
    assert Decimal(str(order.total_amount)) == Decimal("150000"), order.total_amount
    assert Decimal(str(order.shipping_fee)) == Decimal("10000"), order.shipping_fee
    item = db.query(OrderItem).filter_by(order_id=order.id).first()
    assert item is not None
    assert Decimal(str(item.unit_price)) == Decimal("75000"), item.unit_price
    db.close()

    for secret in SENSITIVE:
        assert secret not in r.text
        assert secret not in caplog.text


def test_sync_unknown_store_404_and_tiktok_without_cipher_skips(sync_client, monkeypatch):
    client, factory = sync_client
    r = client.post("/api/v1/stores/does-not-exist/sync")
    assert r.status_code == 404

    # Tanpa cipher: auto-resolve dicoba, shops kosong -> tetap skipped jujur
    # tanpa panggilan produk/pesanan (tanpa mengarang data).
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop")

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            if "/authorization/202309/shops" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"shops": []}})
            raise AssertionError(url)

        def post(self, url, *, params, headers, content):
            raise AssertionError("no product/order call without a resolved cipher")

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] is True
    assert "MUST_NOT_APPEAR_SECRET" not in r.text and "MUST_NOT_APPEAR_ACCESS" not in r.text


@pytest.mark.parametrize("http_error", [False, True])
def test_tiktok_error_logged_safely(sync_client, monkeypatch, caplog, http_error):
    """Error TikTok: log+detail hanya path/http/code/message; rahasia tak bocor."""
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="tiktok", store_name="TikTok Shop cipher-tt-1")
    sign_seen = {}

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, *, params, headers, content):
            sign_seen["sign"] = params.get("sign")
            resp = _FakeResp({
                "code": 36004001,
                "message": (
                    "invalid sign MUST_NOT_APPEAR_SIGN MUST_NOT_APPEAR_ACCESS "
                    "MUST_NOT_APPEAR_SECRET " + str(params.get("sign"))
                ),
            })
            resp.is_error = http_error
            resp.status_code = 401 if http_error else 200
            return resp

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-qa")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 502, r.text
    detail = r.json()["detail"]
    assert "/product/202309/products/search" in detail, detail
    assert f"http={401 if http_error else 200}" in detail, detail
    assert "36004001" in detail, detail
    assert "invalid sign" in detail, detail
    for secret in SENSITIVE + ("tt-key-qa", str(sign_seen.get("sign"))):
        assert secret not in detail
        assert secret not in r.text
        assert secret not in caplog.text
    assert "36004001" in caplog.text
    assert "/product/202309/products/search" in caplog.text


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



def _expected_shopee_shop_sign(partner_id, partner_key, waypoint, timestamp, access_token, shop_id):
    base = f"{partner_id}{waypoint}{timestamp}{access_token}{shop_id}".encode()
    return hmac.new(str(partner_key).encode(), base, hashlib.sha256).hexdigest()


def test_shopee_shop_level_sign_and_order_window_params(sync_client, monkeypatch, caplog):
    """Sign shop-level + host sandbox + parameter get_order_list (create_time/14 hari/50).

    Sekaligus mengunci short-circuit: order_list kosong -> get_order_detail
    tidak dipanggil sama sekali (menghindari error_param).
    """
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="shopee", store_name="Shopee Shop 123456")
    calls = []
    order_list_calls = []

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
                return _FakeResp({"error": "", "response": {"item": []}})
            if "get_order_list" in url:
                order_list_calls.append(dict(params))
                return _FakeResp({"error": "", "response": {"order_list": []}})
            if "get_order_detail" in url:
                raise AssertionError("get_order_detail must not be called for empty order_list")
            raise AssertionError(url)

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})
    assert r.status_code == 200, r.text

    assert calls and all(
        u.startswith("https://openplatform.sandbox.test-stable.shopee.sg/api/v2/")
        for u, _ in calls
    ), calls

    for url, params in calls:
        waypoint = url.replace("https://openplatform.sandbox.test-stable.shopee.sg", "")
        expected = _expected_shopee_shop_sign(
            params["partner_id"], "MUST_NOT_APPEAR_PARTNER_KEY", waypoint,
            params["timestamp"], "MUST_NOT_APPEAR_ACCESS", params["shop_id"],
        )
        assert params["sign"] == expected, (url, params)
        assert params["partner_id"] == "12345"
        assert params["shop_id"] == 123456

    # full_history: order_list selalu kosong -> berhenti setelah 6 chunk kosong
    # beruntun (6 panggilan). Chunk pertama: time_range_field=create_time,
    # time_from=now-14 hari, time_to=now (int detik), page_size=100.
    assert len(order_list_calls) == 6, order_list_calls
    params = order_list_calls[0]
    assert params.get("time_range_field") == "create_time", params
    assert "time_range_type" not in params, params
    assert params.get("page_size") == 100, params
    assert isinstance(params.get("time_from"), int) and isinstance(params.get("time_to"), int), params
    assert params["time_to"] - params["time_from"] == 14 * 86400, params
    assert abs(int(time.time()) - params["time_to"]) <= 5, params
    # order_list kosong -> get_order_detail tidak dipanggil sama sekali.
    assert not any("get_order_detail" in u for u, _ in calls), calls

    for secret in SENSITIVE:
        assert secret not in r.text
        assert secret not in caplog.text


@pytest.mark.parametrize("http_error", [False, True])
def test_shopee_error_logged_safely(sync_client, monkeypatch, caplog, http_error):
    """Error Shopee: hanya status/path/error/message; token/sign/key tak bocor."""
    client, factory = sync_client
    store_id, _ws = _make_store(factory, platform="shopee", store_name="Shopee Shop 123456")
    sign_seen = {}

    class ErrResp(_FakeResp):
        pass

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params):
            sign_seen["sign"] = params.get("sign")
            resp = _FakeResp({
                "error": "error_sign",
                "message": (
                    "invalid sign MUST_NOT_APPEAR_SIGN MUST_NOT_APPEAR_ACCESS "
                    "MUST_NOT_APPEAR_PARTNER_KEY " + str(params.get("sign"))
                ),
            })
            resp.is_error = http_error
            resp.status_code = 401 if http_error else 200
            return resp

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 502, r.text
    detail = r.json()["detail"]
    assert "/api/v2/product/get_item_list" in detail
    assert f"http={401 if http_error else 200}" in detail
    assert "error_sign" in detail
    assert "invalid sign" in detail
    for secret in SENSITIVE + (str(sign_seen.get("sign")),):
        assert secret not in detail
        assert secret not in r.text
        assert secret not in caplog.text
    assert "error_sign" in caplog.text


def test_shopee_sandbox_product_error_unknown_continues_to_orders(
    sync_client, monkeypatch, caplog
):
    """Sandbox product.error_unknown: sync lanjut ke pesanan, products_synced=0."""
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
                return _FakeResp({"error": "product.error_unknown",
                                  "message": "sandbox product listing unavailable"})
            if "get_order_list" in url:
                if abs(int(time.time()) - params["time_to"]) > 60:
                    return _FakeResp({"error": "", "response": {"order_list": []}})
                return _FakeResp({"error": "", "response": {"order_list": [{"order_sn": "SBX-ORDER-1"}]}})
            if "get_order_detail" in url:
                return _FakeResp({"error": "", "response": {"order_info": [{
                    "order_sn": "SBX-ORDER-1", "order_status": "READY_TO_SHIP",
                    "total_amount": 99000, "buyer_username": "buyer-sbx",
                    "create_time": 1767225600,
                    "item_list": [{"item_sku": "SBX-SKU", "model_quantity_purchased": 1,
                                   "model_discounted_price": 99000}]}]}})
            raise AssertionError(url)

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["products_synced"] == 0, body
    assert body["orders_synced"] == 1, body
    assert body["last_sync_at"]

    # Parameter wajib get_item_list tetap terkirim dengan benar.
    item_list_params = [p for u, p in calls if "get_item_list" in u]
    assert item_list_params and all(
        p.get("offset") == 0 and p.get("page_size") == 100
        and p.get("item_status") == "NORMAL"
        and isinstance(p.get("item_status"), str)
        for p in item_list_params
    ), item_list_params

    # Penarikan pesanan tetap terjadi setelah kegagalan daftar produk.
    assert any("get_order_list" in u for u, _ in calls), calls
    assert any("get_order_detail" in u for u, _ in calls), calls

    # get_order_list wajib create_time/14 hari/page_size=100; detail batch via order_sn_list.
    order_list_calls = [p for u, p in calls if "get_order_list" in u]
    assert order_list_calls and all(
        p.get("time_range_field") == "create_time"
        and "time_range_type" not in p
        and p.get("page_size") == 100
        and isinstance(p.get("time_from"), int)
        and isinstance(p.get("time_to"), int)
        and p["time_to"] - p["time_from"] == 14 * 86400
        for p in order_list_calls
    ), order_list_calls
    order_detail_calls = [p for u, p in calls if "get_order_detail" in u]
    assert order_detail_calls and all(
        p.get("order_sn_list") == "SBX-ORDER-1"
        and isinstance(p.get("order_sn_list"), str)
        and "order_sn" not in p
        and p.get("response_optional_fields") == "item_list,total_amount,buyer_username,buyer_user_id"
        for p in order_detail_calls
    ), order_detail_calls

    # Daftar item kosong -> get_item_base_info tidak pernah dipanggil.
    assert not any("get_item_base_info" in u for u, _ in calls), calls

    # Warning ringkas tercatat, tanpa kebocoran rahasia ke log/respons.
    assert "product.error_unknown" in caplog.text
    assert "/api/v2/product/get_item_list" in caplog.text
    for secret in SENSITIVE:
        assert secret not in r.text
        assert secret not in caplog.text

    from app.models import Order, ProductSKU

    db = factory()
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 0
    assert db.query(Order).filter_by(store_id=store_id, order_sn="SBX-ORDER-1").count() == 1
    db.close()


def test_shopee_zero_products_skips_get_item_base_info(
    sync_client, monkeypatch, caplog
):
    """Toko Shopee 0 produk: get_item_base_info tak dipanggil, sync tetap sukses."""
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
                # Jalur sukses normal dengan 0 produk (bukan error).
                return _FakeResp({"error": "", "response": {"item": []}})
            if "get_item_base_info" in url:
                raise AssertionError("get_item_base_info must not be called for empty item list")
            if "get_order_list" in url:
                if abs(int(time.time()) - params["time_to"]) > 60:
                    return _FakeResp({"error": "", "response": {"order_list": []}})
                return _FakeResp({"error": "", "response": {"order_list": [{"order_sn": "ZERO-ORDER-1"}]}})
            if "get_order_detail" in url:
                return _FakeResp({"error": "", "response": {"order_info": [{
                    "order_sn": "ZERO-ORDER-1", "order_status": "READY_TO_SHIP",
                    "total_amount": 12000, "buyer_username": "buyer-zero",
                    "create_time": 1767225600,
                    "item_list": [{"item_sku": "ZERO-SKU", "model_quantity_purchased": 2,
                                   "model_discounted_price": 6000}]}]}})
            raise AssertionError(url)

    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    with caplog.at_level(logging.INFO):
        r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": _ws})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["products_synced"] == 0, body
    assert body["orders_synced"] == 1, body
    assert body["last_sync_at"]

    # get_item_base_info tidak dipanggil sama sekali; pesanan tetap ditarik.
    assert not any("get_item_base_info" in u for u, _ in calls), calls
    assert any("get_item_list" in u for u, _ in calls), calls
    assert any("get_order_list" in u for u, _ in calls), calls
    assert any("get_order_detail" in u for u, _ in calls), calls

    # Parameter pesanan wajib (create_time/14 hari/100 + order_sn_list batch).
    order_list_calls = [p for u, p in calls if "get_order_list" in u]
    assert order_list_calls and all(
        p.get("time_range_field") == "create_time"
        and "time_range_type" not in p
        and p.get("page_size") == 100
        and isinstance(p.get("time_from"), int)
        and isinstance(p.get("time_to"), int)
        and p["time_to"] - p["time_from"] == 14 * 86400
        for p in order_list_calls
    ), order_list_calls
    order_detail_calls = [p for u, p in calls if "get_order_detail" in u]
    assert order_detail_calls and all(
        p.get("order_sn_list") == "ZERO-ORDER-1"
        and isinstance(p.get("order_sn_list"), str)
        and "order_sn" not in p
        and p.get("response_optional_fields") == "item_list,total_amount,buyer_username,buyer_user_id"
        for p in order_detail_calls
    ), order_detail_calls

    for secret in SENSITIVE:
        assert secret not in r.text
        assert secret not in caplog.text

    from app.models import MarketplaceStore, Order, ProductSKU

    db = factory()
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 0
    assert db.query(Order).filter_by(store_id=store_id, order_sn="ZERO-ORDER-1").count() == 1
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    assert store.last_sync_at is not None
    db.close()


def test_delete_store_with_relations_cascades_properly() -> None:
    """DELETE /api/v1/stores/{store_id} menghapus toko beserta produk, order, dan approval terkait via cascade."""
    from app.database import get_db, Base
    from app.main import app
    from app.models import Workspace, MarketplaceStore, ProductSKU, Order, ApprovalAction
    from app.utils import encrypt_token

    engine = create_engine(
        "sqlite:///:memory:?cache=shared", connect_args={"check_same_thread": False}, poolclass=StaticPool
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
    local_client = TestClient(app)

    db = TestingSessionLocal()
    try:
        ws = Workspace(name="WS Delete Test")
        db.add(ws)
        db.commit()
        db.refresh(ws)

        store = MarketplaceStore(
            workspace_id=ws.id,
            platform="shopee",
            store_name="Store to Delete",
            encrypted_access_token=encrypt_token("acc"),
            encrypted_refresh_token=encrypt_token("ref"),
            token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            is_active=True,
        )
        db.add(store)
        db.commit()
        db.refresh(store)

        sku = ProductSKU(store_id=store.id, sku_code="SKU-DEL", product_name="Prod Del", cogs=1000)
        db.add(sku)
        order = Order(store_id=store.id, order_sn="ORD-DEL-1", order_status="completed", currency="IDR", occurred_at=datetime.now(timezone.utc))
        db.add(order)
        action = ApprovalAction(
            workspace_id=ws.id,
            store_id=store.id,
            action_type="update_price",
            payload_before={"price": 10},
            payload_after={"price": 12},
            status="pending_approval",
            idempotency_key="idem-del-1",
        )
        db.add(action)
        db.commit()
        store_id = store.id
        ws_id = ws.id
    finally:
        db.close()

    # Hapus toko dengan workspace_id yang benar
    r = local_client.delete(f"/api/v1/stores/{store_id}", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    assert r.json()["success"] is True

    # Verifikasi bahwa store dan relasinya (cascade) sudah terhapus dari DB
    db2 = TestingSessionLocal()
    try:
        assert db2.query(MarketplaceStore).filter_by(id=store_id).first() is None
        assert db2.query(ProductSKU).filter_by(store_id=store_id).count() == 0
        assert db2.query(Order).filter_by(store_id=store_id).count() == 0
        assert db2.query(ApprovalAction).filter_by(store_id=store_id).count() == 0
    finally:
        db2.close()
    app.dependency_overrides.clear()


def test_shopee_sync_order_duplicate_and_detail_fields(monkeypatch) -> None:
    """Uji sinkronisasi pesanan Shopee:
    1. Deduplikasi order_sn dalam satu batch.
    2. order_sn yang sama di toko lain tidak menyebabkan IntegrityError 500 (ditangani secara aman).
    3. Detail pesanan mengisi order_status dan total_amount aktual (Decimal, bukan 0.0).
    """
    from app.database import Base, get_db
    from app.main import app
    from app.models import Workspace, MarketplaceStore, Order, ProductSKU
    from app.utils import encrypt_token
    import app.sync_router as sync_mod

    engine = create_engine(
        "sqlite:///:memory:?cache=shared", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    ws = Workspace(name="WS Duplicate Test")
    db.add(ws)
    db.commit()
    db.refresh(ws)

    store1 = MarketplaceStore(
        workspace_id=ws.id, platform="shopee", store_name="Store 1", shop_id=111,
        encrypted_access_token=encrypt_token("acc1"), encrypted_refresh_token=encrypt_token("ref1"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1), is_active=True
    )
    store2 = MarketplaceStore(
        workspace_id=ws.id, platform="shopee", store_name="STROBAN", shop_id=222,
        encrypted_access_token=encrypt_token("acc2"), encrypted_refresh_token=encrypt_token("ref2"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1), is_active=True
    )
    db.add_all([store1, store2])
    db.commit()
    db.refresh(store1)
    db.refresh(store2)

    # Insert conflicting order_sn for store1 first
    existing_order = Order(
        store_id=store1.id, order_sn="261218821Q5VAU", order_status="COMPLETED",
        total_amount=Decimal("100000.00"), currency="IDR", timezone="Asia/Jakarta",
        occurred_at=datetime.now(timezone.utc)
    )
    db.add(existing_order)
    db.commit()
    store1_id = str(store1.id)
    store2_id = str(store2.id)
    db.close()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    local_client = TestClient(app)

    # Mock shopee get
    detail_params = []

    # _shopee_get asli mengembalikan isi "response" saja (bukan envelope).
    def fake_shopee_get(cfg, waypoint, access_token, shop_id, params):
        if "get_order_list" in waypoint:
            # Batch containing duplicate order_sn
            return {"order_list": [
                {"order_sn": "261218821Q5VAU", "order_status": "READY_TO_SHIP"},
                {"order_sn": "261218821Q5VAU", "order_status": "READY_TO_SHIP"}
            ]}
        if "get_order_detail" in waypoint:
            detail_params.append(dict(params))
            return {"order_info": [{
                "order_sn": "261218821Q5VAU", "order_status": "READY_TO_SHIP",
                "total_amount": 250000, "buyer_username": "stroban_buyer",
                "create_time": int(time.time()),
                "item_list": [{"item_sku": "SKU-2", "model_quantity_purchased": 1, "model_discounted_price": 250000}]
            }]}
        return {}

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_shopee_get)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "test-partner-key")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")

    # Sync store2 (STROBAN) which receives the order_sn already existing in store1
    r = local_client.post(f"/api/v1/stores/{store2_id}/sync")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    assert data["orders_synced"] == 1

    # Verify database state for store2
    db3 = TestingSessionLocal()
    try:
        orders_store2 = db3.query(Order).filter_by(store_id=store2_id).all()
        assert len(orders_store2) == 1
        ord2 = orders_store2[0]
        assert ord2.order_sn == "261218821Q5VAU"
        assert ord2.order_status == "READY_TO_SHIP"
        assert ord2.total_amount == Decimal("250000.00")
        assert isinstance(ord2.total_amount, Decimal)
        assert ord2.buyer_username == "stroban_buyer"
        # Order milik toko pertama tidak tersentuh.
        ord1 = db3.query(Order).filter_by(store_id=store1_id).one()
        assert ord1.order_status == "COMPLETED"
    finally:
        db3.close()
    app.dependency_overrides.clear()



    app.dependency_overrides.clear()


def test_delete_store_cross_workspace_returns_404() -> None:
    """DELETE /api/v1/stores/{store_id} menolak dengan 404 jika workspace_id tidak cocok (isolasi tenant)."""
    from app.database import get_db, Base
    from app.main import app
    from app.models import Workspace, MarketplaceStore
    from app.utils import encrypt_token

    engine = create_engine(
        "sqlite:///:memory:?cache=shared", connect_args={"check_same_thread": False}, poolclass=StaticPool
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
    local_client = TestClient(app)

    db = TestingSessionLocal()
    try:
        ws1 = Workspace(name="WS 1 Delete")
        ws2 = Workspace(name="WS 2 Delete")
        db.add_all([ws1, ws2])
        db.commit()
        db.refresh(ws1)
        db.refresh(ws2)

        store = MarketplaceStore(
            workspace_id=ws1.id,
            platform="shopee",
            store_name="Store WS1",
            encrypted_access_token=encrypt_token("acc"),
            encrypted_refresh_token=encrypt_token("ref"),
            token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            is_active=True,
        )
        db.add(store)
        db.commit()
        db.refresh(store)
        store_id = store.id
        ws2_id = ws2.id
    finally:
        db.close()

    # WS2 mencoba menghapus toko milik WS1 -> harus 404
    r = local_client.delete(f"/api/v1/stores/{store_id}", params={"workspace_id": ws2_id})
    assert r.status_code == 404, r.text
    app.dependency_overrides.clear()



