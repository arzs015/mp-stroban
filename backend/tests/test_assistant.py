import pytest
from fastapi.testclient import TestClient
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Workspace, MarketplaceStore, ProductSKU, Order, OrderItem
from app.utils import encrypt_token

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tmp.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture(autouse=True, scope="function")
def setup_database():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)

client = TestClient(app)

def test_assistant_chat_endpoint():
    db = TestingSessionLocal()
    ws = Workspace(name="Test Workspace")
    db.add(ws)
    db.commit()
    ws_id = ws.id

    store = MarketplaceStore(
        id="store-test-123",
        workspace_id=ws_id,
        platform="shopee",
        store_name="Toko Mock",
        encrypted_access_token=encrypt_token("enc"),
        encrypted_refresh_token=encrypt_token("enc"),
        token_expires_at=datetime(2027, 1, 1, 0, 0, 0)
    )
    db.add(store)
    db.commit()

    sku = ProductSKU(
        sku_code="SKU-ABC",
        store_id="store-test-123",
        product_name="Produk A",
        current_price=50000,
        cogs=30000,
        current_stock=100
    )
    db.add(sku)
    db.commit()
    db.close()

    response = client.post('/api/v1/assistant/chat', json={
        'workspaceId': str(ws_id),
        'storeId': 'store-test-123',
        'messages': [{'role': 'user', 'content': 'Berapa profit SKU-ABC? Tolong naikkan harganya jadi 55000'}],
        'locale': 'id'
    })
    assert response.status_code == 200
    data = response.json()
def test_store_facts_builder_and_isolation():
    """Menguji build_store_facts secara unit: akurasi GMV, eksklusi CANCELLED, rasio batal %, AOV, out-of-stock, missing COGS, dan isolasi tenant workspace_id."""
    db = TestingSessionLocal()
    ws1 = Workspace(name="Workspace 1")
    ws2 = Workspace(name="Workspace 2")
    db.add_all([ws1, ws2])
    db.commit()

    store1 = MarketplaceStore(
        id="store-1",
        workspace_id=ws1.id,
        platform="shopee",
        store_name="STROBAN AUTO CARE",
        encrypted_access_token=encrypt_token("enc"),
        encrypted_refresh_token=encrypt_token("enc"),
        token_expires_at=datetime(2027, 1, 1, 0, 0, 0)
    )
    store2 = MarketplaceStore(
        id="store-2",
        workspace_id=ws2.id,
        platform="tiktok_shop",
        store_name="Other Store",
        encrypted_access_token=encrypt_token("enc"),
        encrypted_refresh_token=encrypt_token("enc"),
        token_expires_at=datetime(2027, 1, 1, 0, 0, 0)
    )
    db.add_all([store1, store2])
    db.commit()

    # SKU store 1: 1 normal, 1 stock 0, 1 cogs 0
    sku1 = ProductSKU(id="sku-1", store_id="store-1", sku_code="SKU-OK", product_name="Normal", current_price=100000, cogs=60000, current_stock=50)
    sku2 = ProductSKU(id="sku-2", store_id="store-1", sku_code="SKU-EMPTY", product_name="Habis", current_price=50000, cogs=30000, current_stock=0)
    sku3 = ProductSKU(id="sku-3", store_id="store-1", sku_code="SKU-NOCOGS", product_name="Tanpa HPP", current_price=75000, cogs=0, current_stock=10)
    db.add_all([sku1, sku2, sku3])
    db.commit()

    # Orders store 1: 2 valid orders, 1 cancelled order
    from app.models import Order, OrderItem
    ord1 = Order(id="ord-1", order_sn="SN-001", store_id="store-1", order_status="COMPLETED", total_amount=200000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    ord2 = Order(id="ord-2", order_sn="SN-002", store_id="store-1", order_status="PAID", total_amount=100000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    ord_cancel = Order(id="ord-3", order_sn="SN-003", store_id="store-1", order_status="CANCELLED", total_amount=150000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    db.add_all([ord1, ord2, ord_cancel])
    db.commit()

    item1 = OrderItem(order_id="ord-1", sku_id="sku-1", quantity=2, unit_price=100000)
    item2 = OrderItem(order_id="ord-2", sku_id="sku-1", quantity=1, unit_price=100000)
    item_cancel = OrderItem(order_id="ord-3", sku_id="sku-1", quantity=1, unit_price=150000)
    db.add_all([item1, item2, item_cancel])
    db.commit()

    # Call build_store_facts for workspace 1
    from app.assistant_router import build_store_facts
    facts, burn_facts, proposals, loss_skus, metrics = build_store_facts(db, str(ws1.id), None)
    db.close()

    # Verifikasi metrik
    assert metrics["total_valid_orders"] == 2
    assert metrics["total_valid_gmv"] == Decimal("300000.00")
    assert metrics["aov"] == Decimal("150000.00")
    assert metrics["total_valid_qty"] == 3
    assert metrics["total_cancelled_orders"] == 1
    assert metrics["cancel_ratio"].quantize(Decimal("0.01")) == Decimal("33.33")  # 1 / 3 * 100
    assert metrics["out_of_stock_count"] == 1
    assert metrics["missing_cogs_count"] == 1
    assert len(metrics["top_skus"]) == 1
    assert metrics["top_skus"][0]["sku"] == "SKU-OK"
    assert metrics["top_skus"][0]["qty"] == 3
    print("Store facts verification passed successfully:", metrics)


def test_two_stores_different_metrics_in_one_workspace():
    """Memastikan 2 toko berbeda dalam 1 workspace menghasilkan angka stok_habis, hpp_kosong, gmv, dan rasio_batal yang berbeda sesuai data masing-masing toko."""
    db = TestingSessionLocal()
    ws = Workspace(name="Multi-Store Workspace")
    db.add(ws)
    db.commit()

    storeA = MarketplaceStore(
        id="store-A",
        workspace_id=ws.id,
        platform="shopee",
        store_name="Toko A Shopee",
        encrypted_access_token=encrypt_token("enc"),
        encrypted_refresh_token=encrypt_token("enc"),
        token_expires_at=datetime(2027, 1, 1, 0, 0, 0)
    )
    storeB = MarketplaceStore(
        id="store-B",
        workspace_id=ws.id,
        platform="tiktok_shop",
        store_name="Toko B TikTok",
        encrypted_access_token=encrypt_token("enc"),
        encrypted_refresh_token=encrypt_token("enc"),
        token_expires_at=datetime(2027, 1, 1, 0, 0, 0)
    )
    db.add_all([storeA, storeB])
    db.commit()

    # Store A SKUs: 1 out of stock, 0 missing cogs
    skuA1 = ProductSKU(id="sku-A1", store_id="store-A", sku_code="SKU-A-OK", product_name="Prod A1", current_price=100000, cogs=50000, current_stock=10)
    skuA2 = ProductSKU(id="sku-A2", store_id="store-A", sku_code="SKU-A-EMPTY", product_name="Prod A2", current_price=50000, cogs=25000, current_stock=0)
    
    # Store B SKUs: 0 out of stock, 2 missing cogs
    skuB1 = ProductSKU(id="sku-B1", store_id="store-B", sku_code="", product_name="Fallback Name Product B1 Without SKU Code", current_price=200000, cogs=0, current_stock=5)
    skuB2 = ProductSKU(id="sku-B2", store_id="store-B", sku_code="SKU-B-NOCOGS", product_name="Prod B2", current_price=150000, cogs=0, current_stock=20)
    db.add_all([skuA1, skuA2, skuB1, skuB2])
    db.commit()

    # Store A Orders: 1 valid, 0 cancelled (GMV 100,000, cancel ratio 0%)
    ordA = Order(id="ord-A1", order_sn="SNA1", store_id="store-A", order_status="COMPLETED", total_amount=100000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    itemA = OrderItem(order_id="ord-A1", sku_id="sku-A1", quantity=1, unit_price=100000)

    # Store B Orders: 1 valid, 1 cancelled (GMV 200,000, cancel ratio 50%)
    ordB1 = Order(id="ord-B1", order_sn="SNB1", store_id="store-B", order_status="COMPLETED", total_amount=200000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    ordB2 = Order(id="ord-B2", order_sn="SNB2", store_id="store-B", order_status="CANCELLED", total_amount=100000, currency="IDR", timezone="Asia/Jakarta", occurred_at=datetime.now(timezone.utc))
    itemB1 = OrderItem(order_id="ord-B1", sku_id="sku-B1", quantity=1, unit_price=200000)

    db.add_all([ordA, itemA, ordB1, ordB2, itemB1])
    db.commit()

    from app.assistant_router import build_store_facts
    facts, burn_facts, proposals, loss_skus, metrics = build_store_facts(db, str(ws.id), None)
    db.close()

    store_metrics = metrics["store_metrics_list"]
    assert len(store_metrics) == 2

    # Find store A and store B metrics
    smA = next(m for m in store_metrics if m["store"].id == "store-A")
    smB = next(m for m in store_metrics if m["store"].id == "store-B")

    # Verify store A specific metrics
    assert smA["out_of_stock"] == 1
    assert smA["missing_cogs"] == 0
    assert smA["valid_gmv"] == Decimal("100000.00")
    assert smA["cancel_ratio"] == Decimal("0.00")

    # Verify store B specific metrics
    assert smB["out_of_stock"] == 0
    assert smB["missing_cogs"] == 2
    assert smB["valid_gmv"] == Decimal("200000.00")
    assert smB["cancel_ratio"] == Decimal("50.00")

    # Verify that store A and store B metrics are distinct
    assert smA["out_of_stock"] != smB["out_of_stock"]
    assert smA["missing_cogs"] != smB["missing_cogs"]
    assert smA["valid_gmv"] != smB["valid_gmv"]
    assert smA["cancel_ratio"] != smB["cancel_ratio"]

    # Verify fallback for empty sku_code uses product_name (max 40 chars)
    top_skus = metrics["top_skus"]
    fallback_sku_entry = next((s for s in top_skus if "Fallback Name" in s["sku"]), None)
    assert fallback_sku_entry is not None
    assert len(fallback_sku_entry["sku"]) <= 40
    print("Two stores distinct metrics test passed successfully.")


