"""Test full-history pagination sync + multi-select store filter (semua mock, tanpa API live).

- Shopee: loop get_item_list (offset/next_offset), get_item_base_info per batch 50,
  get_order_list per chunk 14 hari mundur + cursor, stop setelah 6 chunk kosong
  beruntun / safety cap 260 chunk, get_order_detail dedupe + batch 50.
- TikTok: products/orders search berpagination (page_size=100, page_token),
  pesanan tanpa create_time_ge pada full_history, safety anti token berulang.
- GET /api/v1/dashboard/summary?store_ids=id1,id2 (comma-separated & repeated).
"""
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

CHUNK = 14 * 86400


@pytest.fixture()
def env():
    """Client + session factory SQLite in-memory; override get_db dipulihkan sesudahnya."""
    from app.database import Base, get_db
    from app.main import app

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app), factory
    if previous is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = previous


def _make_store(factory, platform, store_name, workspace_id=None, name="WS FH"):
    from app.models import MarketplaceStore, Workspace
    from app.utils import encrypt_token

    db = factory()
    if workspace_id is None:
        ws = Workspace(name=name)
        db.add(ws)
        db.commit()
        db.refresh(ws)
        workspace_id = ws.id
    store = MarketplaceStore(
        workspace_id=workspace_id, platform=platform, store_name=store_name,
        encrypted_access_token=encrypt_token("acc-token"),
        encrypted_refresh_token=encrypt_token("ref-token"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1), is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    sid = store.id
    db.close()
    return sid, workspace_id


class _Resp:
    is_error = False
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class _NoLiveHttp:
    """httpx.Client pengganti untuk panggilan non-paginasi (get_shop_info / shops): tanpa jaringan."""

    def __init__(self, *, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, *, params=None, headers=None):
        return _Resp({"error": "forbidden"}) if "shopee" in url else _Resp(
            {"code": 0, "message": "ok", "data": {"shops": []}})


def _shopee_env(monkeypatch):
    import app.sync_router as sync_mod

    monkeypatch.setattr(sync_mod.httpx, "Client", _NoLiveHttp)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "test-partner-key")
    monkeypatch.setenv("SHOPEE_ENV", "sandbox")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)
    return sync_mod


def _detail_for(order_sn_list):
    return {"order_info": [{
        "order_sn": sn, "order_status": "COMPLETED", "total_amount": 10000,
        "buyer_username": "b", "create_time": int(time.time()) - 86400,
        "item_list": [{"item_sku": f"SKU-{sn}", "model_quantity_purchased": 1,
                       "model_discounted_price": 10000}]} for sn in order_sn_list.split(",")]}


# --------------------------------------------------------------------------
# Shopee
# --------------------------------------------------------------------------
def test_shopee_full_history_pagination_chunks_and_batches(env, monkeypatch):
    client, factory = env
    store_id, ws_id = _make_store(factory, "shopee", "Shopee Shop 123456")
    sync_mod = _shopee_env(monkeypatch)
    start = int(time.time())
    calls = {"item_list": [], "base_info": [], "order_list": [], "detail": []}

    def chunk_index(params):
        return round((start - params["time_to"]) / CHUNK)

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        params = dict(params or {})
        if waypoint.endswith("get_item_list"):
            calls["item_list"].append(params)
            offset = params["offset"]
            # 220 item: halaman 100 + 100 + 20.
            size = {0: 100, 100: 100, 200: 20}[offset]
            items = [{"item_id": 1000 + offset + i} for i in range(size)]
            if offset < 200:
                return {"item": items, "has_next_page": True, "next_offset": offset + 100}
            return {"item": items, "has_next_page": False}
        if waypoint.endswith("get_item_base_info"):
            calls["base_info"].append(params)
            ids = [int(x) for x in params["item_id_list"].split(",")]
            return {"item_info": [{"item_id": i, "item_name": f"P{i}", "item_sku": f"SKU-{i}",
                                   "original_price": 5000, "stock_info": [{"current_stock": 3}]}
                                  for i in ids]}
        if waypoint.endswith("get_order_list"):
            calls["order_list"].append(params)
            idx = chunk_index(params)
            if idx == 0 and "cursor" not in params:
                return {"order_list": [{"order_sn": f"SN-{i}"} for i in range(100)],
                        "more": True, "next_cursor": "cur-1"}
            if idx == 0:
                assert params["cursor"] == "cur-1"
                # 20 baru + 1 duplikat dari halaman sebelumnya.
                return {"order_list": [{"order_sn": f"SN-{i}"} for i in range(100, 120)]
                        + [{"order_sn": "SN-0"}], "more": False}
            if idx == 2:  # chunk 1 kosong, chunk 2 berisi 1 baru + 1 duplikat lintas chunk
                return {"order_list": [{"order_sn": "SN-OLD"}, {"order_sn": "SN-5"}], "more": False}
            return {"order_list": [], "more": False}
        if waypoint.endswith("get_order_detail"):
            calls["detail"].append(params)
            return _detail_for(params["order_sn_list"])
        raise AssertionError(waypoint)

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    body = r.json()

    # --- produk: 3 halaman get_item_list, 5 batch get_item_base_info (<=50) ---
    assert [p["offset"] for p in calls["item_list"]] == [0, 100, 200]
    assert all(p["page_size"] == 100 and p["item_status"] == "NORMAL" for p in calls["item_list"])
    sizes = [len(p["item_id_list"].split(",")) for p in calls["base_info"]]
    assert sizes == [50, 50, 50, 50, 20] and sum(sizes) == 220
    assert body["products_synced"] == 220

    # --- pesanan: chunk 0..8 (chunk 2 berisi, lalu 6 kosong beruntun: 3..8) ---
    chunk_ids = [chunk_index(p) for p in calls["order_list"]]
    assert chunk_ids == [0, 0, 1, 2, 3, 4, 5, 6, 7, 8], chunk_ids
    assert all(p["time_range_field"] == "create_time" and p["page_size"] == 100
               for p in calls["order_list"])
    assert all(p["time_to"] - p["time_from"] == CHUNK for p in calls["order_list"])
    assert "cursor" not in calls["order_list"][0] and calls["order_list"][1]["cursor"] == "cur-1"
    # chunk berurutan mundur tanpa celah: time_to chunk n+1 == time_from chunk n.
    firsts = [p for p in calls["order_list"] if "cursor" not in p]
    for prev, nxt in zip(firsts, firsts[1:]):
        assert nxt["time_to"] == prev["time_from"]

    # --- detail: order_sn unik (121), batch maks 50, optional fields lengkap ---
    batch_sns = [p["order_sn_list"].split(",") for p in calls["detail"]]
    assert [len(b) for b in batch_sns] == [50, 50, 21]
    flat = [sn for b in batch_sns for sn in b]
    assert len(flat) == len(set(flat)) == 121
    assert all(p["response_optional_fields"] == "item_list,total_amount,buyer_username,buyer_user_id"
               for p in calls["detail"])
    assert body["orders_synced"] == 121
    assert body["details_fetched"] == 121
    assert body["details_fetched"] > 0
    assert body["details_failed"] == 0

    assert body["chunks_fetched"] == 9
    assert body["pages_fetched"] == 3 + 5 + 10 + 3
    assert body["full_history"] is True

    from app.models import Order, ProductSKU

    db = factory()
    assert db.query(Order).filter_by(store_id=store_id).count() == 121
    assert db.query(ProductSKU).filter_by(store_id=store_id).count() == 220
    db.close()


def test_shopee_full_history_keeps_cogs_store_name_and_no_duplicates(env, monkeypatch):
    """Sync ulang: COGS kustom tetap, order_sn tidak ganda, nama toko asli dipertahankan."""
    client, factory = env
    store_id, ws_id = _make_store(factory, "shopee", "Shopee Shop 123456")
    sync_mod = _shopee_env(monkeypatch)
    start = int(time.time())

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        if waypoint.endswith("get_item_list"):
            return {"item": [{"item_id": 1}], "has_next_page": False}
        if waypoint.endswith("get_item_base_info"):
            return {"item_info": [{"item_id": 1, "item_name": "Kaos", "item_sku": "KAOS",
                                   "original_price": 5000}]}
        if waypoint.endswith("get_order_list"):
            first = abs(start - params["time_to"]) < 60
            return {"order_list": [{"order_sn": "ONLY-1"}] if first else [], "more": False}
        if waypoint.endswith("get_order_detail"):
            return _detail_for(params["order_sn_list"])
        raise AssertionError(waypoint)

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)
    assert client.post(f"/api/v1/stores/{store_id}/sync").status_code == 200

    from app.models import MarketplaceStore, Order, ProductSKU

    db = factory()
    db.query(ProductSKU).filter_by(store_id=store_id, sku_code="KAOS").one().cogs = Decimal("1234.00")
    db.query(MarketplaceStore).filter_by(id=store_id).one().store_name = "Toko Asli Shopee"
    db.commit()
    db.close()

    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    db = factory()
    assert db.query(ProductSKU).filter_by(store_id=store_id, sku_code="KAOS").one().cogs == Decimal("1234.00")
    assert db.query(Order).filter_by(store_id=store_id, order_sn="ONLY-1").count() == 1
    store = db.query(MarketplaceStore).filter_by(id=store_id).one()
    assert store.store_name == "Toko Asli Shopee" and store.workspace_id == ws_id
    db.close()


def test_shopee_days_back_and_non_full_history_windows(env, monkeypatch):
    client, factory = env
    store_id, ws_id = _make_store(factory, "shopee", "Shopee Shop 123456")
    sync_mod = _shopee_env(monkeypatch)
    order_calls = []

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        if waypoint.endswith("get_item_list"):
            return {"item": [], "has_next_page": False}
        if waypoint.endswith("get_order_list"):
            order_calls.append(dict(params))
            return {"order_list": [], "more": False}
        raise AssertionError(waypoint)

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)

    # days_back=30 -> rentang tetap 14+14+2 hari, tanpa early-stop, walau kosong.
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"days_back": 30})
    assert r.status_code == 200, r.text
    widths = [p["time_to"] - p["time_from"] for p in order_calls]
    assert widths == [CHUNK, CHUNK, 2 * 86400], widths
    assert r.json()["chunks_fetched"] == 3 and r.json()["full_history"] is False
    assert r.json()["days_back"] == 30

    # full_history=false tanpa days_back -> satu jendela 14 hari.
    order_calls.clear()
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"full_history": "false"})
    assert r.status_code == 200, r.text
    assert [p["time_to"] - p["time_from"] for p in order_calls] == [CHUNK]
    assert r.json()["chunks_fetched"] == 1 and r.json()["full_history"] is False

    # days_back tidak valid ditolak validasi.
    assert client.post(f"/api/v1/stores/{store_id}/sync", params={"days_back": 0}).status_code == 422


def test_shopee_full_history_safety_cap_stops_infinite_history(env, monkeypatch):
    client, factory = env
    store_id, _ws = _make_store(factory, "shopee", "Shopee Shop 123456")
    sync_mod = _shopee_env(monkeypatch)
    n_calls = {"order_list": 0}

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        if waypoint.endswith("get_item_list"):
            return {"item": [], "has_next_page": False}
        if waypoint.endswith("get_order_list"):
            n_calls["order_list"] += 1  # selalu berisi order -> tak pernah ada chunk kosong
            return {"order_list": [{"order_sn": "SAME"}], "more": True, "next_cursor": "same-cursor"}
        if waypoint.endswith("get_order_detail"):
            return _detail_for(params["order_sn_list"])
        raise AssertionError(waypoint)

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)
    r = client.post(f"/api/v1/stores/{store_id}/sync")
    assert r.status_code == 200, r.text
    # Cap 260 chunk; cursor berulang dihentikan -> maksimal 2 halaman per chunk.
    assert r.json()["chunks_fetched"] == 260
    assert n_calls["order_list"] <= 260 * 2
    assert r.json()["orders_synced"] == 1


# --------------------------------------------------------------------------
# TikTok
# --------------------------------------------------------------------------
def _tiktok_client(monkeypatch, handler):
    import app.sync_router as sync_mod

    posts = []

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            return _Resp({"code": 0, "message": "ok", "data": {"shops": [
                {"cipher": "cipher-fh", "name": "Toko TikTok Asli"}]}})

        def post(self, url, *, params, headers, content):
            body = json.loads(bytes(content).decode("utf-8"))
            posts.append((url, dict(params), body))
            return _Resp({"code": 0, "message": "ok", "data": handler(url, dict(params), body)})

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "tt-secret")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)
    return posts


def _tt_product(i):
    return {"id": f"p{i}", "title": f"Produk {i}", "price": {"sale_price": "1000"},
            "skus": [{"id": f"s{i}", "seller_sku": f"TT-SKU-{i}", "price": {"sale_price": "1000"},
                      "stock_infos": [{"available_stock": 2}]}]}


def _tt_order(i):
    return {"id": f"TT-{i}", "status": "COMPLETED", "create_time": 1700000000 + i,
            "payment": {"total_amount": "2000", "shipping_fee_seller": "0"},
            "line_items": [{"seller_sku": f"TT-SKU-{i % 5}", "quantity": 1, "sale_price": "2000"}]}


def test_tiktok_full_history_multipage_products_and_orders_without_time_limit(env, monkeypatch):
    client, factory = env
    store_id, ws_id = _make_store(factory, "tiktok", "TikTok Shop cipher-fh")

    def handler(url, params, body):
        token = params.get("page_token")
        if "products/search" in url:
            pages = {None: ([_tt_product(1), _tt_product(2)], "pt-2"),
                     "pt-2": ([_tt_product(3), _tt_product(4)], "pt-3"),
                     "pt-3": ([_tt_product(5)], "")}
            items, nxt = pages[token]
            return {"products": items, "next_page_token": nxt}
        pages = {None: ([_tt_order(1), _tt_order(2)], "ot-2"),
                 "ot-2": ([_tt_order(3), _tt_order(2)], "ot-3"),  # TT-2 duplikat antar halaman
                 "ot-3": ([_tt_order(4)], "")}
        items, nxt = pages[token]
        return {"orders": items, "next_page_token": nxt}

    posts = _tiktok_client(monkeypatch, handler)
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["products_synced"] == 5 and body["orders_synced"] == 4, body
    assert body["pages_fetched"] == 6 and body["chunks_fetched"] == 0 and body["full_history"] is True

    product_posts = [p for p in posts if "products/search" in p[0]]
    order_posts = [p for p in posts if "orders/search" in p[0]]
    assert [p[1].get("page_token") for p in product_posts] == [None, "pt-2", "pt-3"]
    assert [p[1].get("page_token") for p in order_posts] == [None, "ot-2", "ot-3"]
    assert all(p[1]["page_size"] == "100" for p in posts)
    # Mode full_history: body pesanan TANPA batas create_time.
    assert all(p[2] == {} for p in order_posts), [p[2] for p in order_posts]
    # page_token ikut ter-sign: sign halaman berbeda.
    assert len({p[1]["sign"] for p in order_posts}) == 3

    from app.models import Order

    db = factory()
    assert db.query(Order).filter_by(store_id=store_id).count() == 4  # tanpa duplikat order_sn
    db.close()


def test_tiktok_days_back_sets_window_and_repeated_token_stops(env, monkeypatch):
    client, factory = env
    store_id, _ws = _make_store(factory, "tiktok", "TikTok Shop cipher-fh")

    def handler(url, params, body):
        if "products/search" in url:
            return {"products": [], "next_page_token": ""}
        return {"orders": [_tt_order(1)], "next_page_token": "stuck"}  # token tak pernah maju

    posts = _tiktok_client(monkeypatch, handler)
    now = int(time.time())
    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"days_back": 7})
    assert r.status_code == 200, r.text
    order_posts = [p for p in posts if "orders/search" in p[0]]
    # Token "stuck" muncul lagi di halaman ke-2 -> berhenti (bukan loop tak berujung).
    assert len(order_posts) == 2, order_posts
    for _url, _params, body in order_posts:
        assert abs(body["create_time_ge"] - (now - 7 * 86400)) <= 5
        assert abs(body["create_time_lt"] - now) <= 5
    assert r.json()["orders_synced"] == 1 and r.json()["full_history"] is False


# --------------------------------------------------------------------------
# Dashboard multi-select
# --------------------------------------------------------------------------
def _seed_order(factory, store_id, sn, amount, qty, occurred_at=None):
    from app.models import Order, OrderItem

    db = factory()
    occ = occurred_at or datetime.now(timezone.utc)
    o = Order(store_id=store_id, order_sn=sn, order_status="COMPLETED",
              total_amount=Decimal(amount), shipping_fee=Decimal("0.00"), currency="IDR",
              timezone="Asia/Jakarta", occurred_at=occ)
    db.add(o)
    db.flush()
    db.add(OrderItem(order_id=o.id, quantity=qty, unit_price=Decimal(amount)))
    db.commit()
    db.close()


def test_dashboard_summary_store_ids_multi_select(env):
    client, factory = env
    s1, ws = _make_store(factory, "shopee", "Toko Satu")
    s2, _ = _make_store(factory, "tiktok", "Toko Dua", workspace_id=ws)
    s3, _ = _make_store(factory, "shopee", "Toko Tiga", workspace_id=ws)
    other_store, other_ws = _make_store(factory, "shopee", "Toko Asing", name="WS Lain")
    _seed_order(factory, s1, "O1", "100000.00", 1)
    _seed_order(factory, s2, "O2", "250000.00", 2)
    _seed_order(factory, s3, "O3", "400000.00", 4)
    _seed_order(factory, other_store, "O4", "999999.00", 9)

    url = "/api/v1/dashboard/summary"
    # comma-separated -> hanya 2 toko tsb.
    r = client.get(url, params={"workspace_id": ws, "store_ids": f"{s1},{s2}"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["gmv"] == 350000.0 and d["total_orders"] == 2 and d["total_qty_sold"] == 3
    assert {b["store_id"] for b in d["by_store"]} == {s1, s2}

    # repeated query param -> hasil sama.
    r2 = client.get(url, params=[("workspace_id", ws), ("store_ids", s1), ("store_ids", s2)])
    assert r2.status_code == 200 and r2.json()["gmv"] == 350000.0
    assert {b["store_id"] for b in r2.json()["by_store"]} == {s1, s2}

    # store_ids tidak dikirim / kosong -> semua toko workspace (tanpa toko workspace lain).
    for params in ({"workspace_id": ws}, {"workspace_id": ws, "store_ids": ""}):
        r3 = client.get(url, params=params)
        assert r3.status_code == 200
        assert r3.json()["gmv"] == 750000.0 and len(r3.json()["by_store"]) == 3

    # store_id tunggal tetap backward-compatible.
    r4 = client.get(url, params={"workspace_id": ws, "store_id": s3})
    assert r4.status_code == 200 and r4.json()["gmv"] == 400000.0
    assert [b["store_id"] for b in r4.json()["by_store"]] == [s3]

    # ID milik workspace lain -> 404, data tenant lain tidak bocor.
    r5 = client.get(url, params={"workspace_id": ws, "store_ids": f"{s1},{other_store}"})
    assert r5.status_code == 404
    assert "999999" not in r5.text
    r6 = client.get(url, params={"workspace_id": ws, "store_ids": "tidak-ada"})
    assert r6.status_code == 404


def test_dashboard_summary_period_day_jakarta(env):
    """Memastikan period=day menghitung berdasarkan zona waktu Asia/Jakarta (WIB) tanpa mundur 1 hari."""
    from zoneinfo import ZoneInfo
    client, factory = env
    s1, ws = _make_store(factory, "shopee", "Toko WIB")
    
    jakarta_tz = ZoneInfo("Asia/Jakarta")
    now_jakarta = datetime.now(jakarta_tz)
    order_wib = now_jakarta.replace(hour=10, minute=0, second=0, microsecond=0)
    order_utc = order_wib.astimezone(timezone.utc)
    
    _seed_order(factory, s1, "ORD-WIB-1", "150000.00", 1, occurred_at=order_utc)
    
    # Kirim start_date dan end_date agar mencakup hari ini di WIB
    date_str = order_wib.strftime("%Y-%m-%d")
    r = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws, "period": "custom", "start_date": date_str, "end_date": date_str})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total_orders"] == 1
    assert d["gmv"] == 150000.0
    assert len(d["series"]) == 1
    assert d["series"][0]["date"] == date_str


def test_sync_updates_unknown_or_zero_orders(env, monkeypatch):
    """Memastikan re-sync order lama yang UNKNOWN / total_amount=0 / item kosong diperbarui status, total, tanggal, dan item-nya."""
    client, factory = env
    store_id, ws_id = _make_store(factory, "shopee", "Shopee Shop Test 2")
    sync_mod = _shopee_env(monkeypatch)

    db = factory()
    from app.models import Order
    old_ord = Order(
        store_id=store_id,
        order_sn="SN-OLD-002",
        order_status="UNKNOWN",
        total_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        currency="IDR",
        timezone="Asia/Jakarta",
        occurred_at=datetime.now(timezone.utc) - timedelta(days=5)
    )
    db.add(old_ord)
    db.commit()
    db.close()

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        params = dict(params or {})
        if waypoint.endswith("get_item_list"):
            return {"item": [], "has_next_page": False}
        if waypoint.endswith("get_order_list"):
            return {"order_list": [{"order_sn": "SN-OLD-002", "order_status": "READY_TO_SHIP", "create_time": int(time.time())}], "more": False}
        if waypoint.endswith("get_order_detail"):
            return {
                "order_info": [{
                    "order_sn": "SN-OLD-002",
                    "order_status": "COMPLETED",
                    "total_amount": 250000,
                    "buyer_username": "buyer_updated",
                    "create_time": int(time.time()),
                    "item_list": [{
                        "item_sku": "SKU-TEST-1",
                        "model_quantity_purchased": 2,
                        "model_discounted_price": 125000
                    }]
                }]
            }
        return {}

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)

    res = client.post(f"/api/v1/stores/{store_id}/sync")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["orders_synced"] == 1

    db = factory()
    updated_order = db.query(Order).filter(Order.store_id == store_id, Order.order_sn == "SN-OLD-002").first()
    assert updated_order.order_status == "COMPLETED"
    assert updated_order.total_amount == Decimal("250000.00")
    assert updated_order.buyer_username == "buyer_updated"
    
    from app.models import OrderItem
    items = db.query(OrderItem).filter(OrderItem.order_id == updated_order.id).all()
    assert len(items) == 1
    assert items[0].quantity == 2
    assert items[0].unit_price == Decimal("125000.00")
    db.close()


def test_shopee_get_order_detail_batch_failure_continues(env, monkeypatch):
    """Uji bahwa kegagalan satu batch get_order_detail tidak menggagalkan sinkronisasi toko Shopee."""
    client, factory = env
    store_id, ws_id = _make_store(factory, "shopee", "Shopee Fail Batch 12345")
    sync_mod = _shopee_env(monkeypatch)

    def fake_get(cfg, waypoint, access_token, shop_id, params=None):
        if waypoint.endswith("get_item_list"):
            return {"item": [], "has_next_page": False}
        if waypoint.endswith("get_order_list"):
            return {"order_list": [{"order_sn": "SN-FAIL-BATCH", "order_status": "READY_TO_SHIP", "create_time": int(time.time())}], "more": False}
        if waypoint.endswith("get_order_detail"):
            from fastapi import HTTPException
            from starlette import status
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="error_not_found")
        return {}

    monkeypatch.setattr(sync_mod, "_shopee_get", fake_get)
    res = client.post(f"/api/v1/stores/{store_id}/sync")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is True
    assert body["orders_synced"] == 1
    assert body["details_failed"] == 1
    assert body["details_fetched"] == 0


def test_dashboard_summary_excludes_cancelled_orders(env):
    """Memastikan pesanan CANCELLED dan IN_CANCEL dikecualikan dari GMV, total_orders, total_qty_sold, serta tercatat di cancelled_orders."""
    client, factory = env
    s1, ws = _make_store(factory, "shopee", "Shopee Cancel Test")

    now_utc = datetime.now(timezone.utc)
    _seed_order(factory, s1, "ORD-COMP", "100000.00", 1, occurred_at=now_utc)

    # Seed cancelled orders with status CANCELLED and IN_CANCEL
    db = factory()
    from app.models import Order, OrderItem
    ord_cancel = Order(
        store_id=s1, order_sn="ORD-CANC-1", order_status="CANCELLED",
        total_amount=Decimal("50000.00"), shipping_fee=Decimal("0.00"),
        currency="IDR", timezone="Asia/Jakarta", occurred_at=now_utc
    )
    ord_in_cancel = Order(
        store_id=s1, order_sn="ORD-CANC-2", order_status="IN_CANCEL",
        total_amount=Decimal("75000.00"), shipping_fee=Decimal("0.00"),
        currency="IDR", timezone="Asia/Jakarta", occurred_at=now_utc
    )
    db.add(ord_cancel)
    db.add(ord_in_cancel)
    db.commit()
    db.close()

    r = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws, "period": "month"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total_orders"] == 1
    assert d["cancelled_orders"] == 2
    assert d["gmv"] == 100000.0
    assert d["total_qty_sold"] == 1

def test_dashboard_summary_period_year_12_buckets(env):
    """Memastikan period=year menghasilkan tepat 12 bucket series YYYY-01 sampai YYYY-12."""
    client, factory = env
    s1, ws = _make_store(factory, "shopee", "Shopee Year Test")
    
    jakarta_tz = ZoneInfo("Asia/Jakarta")
    order_wib = datetime(2026, 5, 15, 12, 0, 0, tzinfo=jakarta_tz)
    _seed_order(factory, s1, "ORD-YEAR-1", "300000.00", 2, occurred_at=order_wib.astimezone(timezone.utc))

    r = client.get("/api/v1/dashboard/summary", params={"workspace_id": ws, "period": "year", "year": 2026})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["period"] == "year"
    series = d["series"]
    assert len(series) == 12
    assert series[0]["date"] == "2026-01"
    assert series[4]["date"] == "2026-05"
    assert series[4]["gmv"] == 300000.0
    assert series[4]["total_orders"] == 1
    assert series[11]["date"] == "2026-12"


def test_dashboard_summary_by_store_cancelled_and_month(env):
    """Memastikan filter period=month dengan start_date/end_date dan by_store mencakup cancelled_orders."""
    client, factory = env
    s1, ws = _make_store(factory, "shopee", "Store A")
    s2, _ = _make_store(factory, "tiktok", "Store B", workspace_id=ws)

    jakarta_tz = ZoneInfo("Asia/Jakarta")
    dt = datetime(2026, 11, 10, 10, 0, 0, tzinfo=jakarta_tz).astimezone(timezone.utc)

    _seed_order(factory, s1, "ORD-A1", "100000.00", 1, occurred_at=dt)
    
    db = factory()
    from app.models import Order
    canc = Order(
        store_id=s2, order_sn="ORD-B-CANC", order_status="CANCELLED",
        total_amount=Decimal("50000.00"), shipping_fee=Decimal("0.00"),
        currency="IDR", timezone="Asia/Jakarta", occurred_at=dt
    )
    db.add(canc)
    db.commit()
    db.close()

    r = client.get("/api/v1/dashboard/summary", params={
        "workspace_id": ws,
        "period": "month",
        "start_date": "2026-11-01",
        "end_date": "2026-11-30"
    })
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total_orders"] == 1
    assert d["cancelled_orders"] == 1
    assert d["gmv"] == 100000.0
    
    by_store = {b["store_id"]: b for b in d["by_store"]}
    assert s1 in by_store
    assert by_store[s1]["total_orders"] == 1
    assert by_store[s1]["cancelled_orders"] == 0
    assert by_store[s1]["gmv"] == 100000.0

    assert s2 in by_store
    assert by_store[s2]["total_orders"] == 0
    assert by_store[s2]["cancelled_orders"] == 1
    assert by_store[s2]["gmv"] == 0.0

