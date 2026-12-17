from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timezone, timedelta

from app.database import Base, get_db
from app.main import app
from app.models import Workspace, MarketplaceStore, ProductSKU, AuditLog, Order, OrderItem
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

def test_sprint7_hpp_management_and_profit(client):
    db = TestingSessionLocal()
    
    ws1 = Workspace(name="Workspace Alpha")
    ws2 = Workspace(name="Workspace Beta")
    db.add_all([ws1, ws2])
    db.commit()

    ws1_id = ws1.id
    ws2_id = ws2.id

    store1 = MarketplaceStore(
        workspace_id=ws1_id,
        platform="shopee",
        store_name="Store Alpha 12345",
        encrypted_access_token=encrypt_token("acc_token_1"),
        encrypted_refresh_token=encrypt_token("ref_token_1"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1)
    )
    store2 = MarketplaceStore(
        workspace_id=ws2_id,
        platform="tiktok",
        store_name="TikTok Shop cipher999",
        encrypted_access_token=encrypt_token("acc_token_2"),
        encrypted_refresh_token=encrypt_token("ref_token_2"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1)
    )
    db.add_all([store1, store2])
    db.commit()

    store_id_1 = store1.id
    store_id_2 = store2.id

    sku1 = ProductSKU(
        store_id=store_id_1,
        sku_code="SKU-ALPHA-01",
        product_name="Sepatu Alpha",
        cogs=Decimal("50000.00"),
        current_price=Decimal("150000.00"),
        current_stock=10
    )
    sku2 = ProductSKU(
        store_id=store_id_2,
        sku_code="SKU-BETA-02",
        product_name="Kemeja Beta",
        cogs=Decimal("40000.00"),
        current_price=Decimal("100000.00"),
        current_stock=20
    )
    db.add_all([sku1, sku2])
    db.commit()
    db.refresh(sku1)
    db.refresh(sku2)
    sku1_id = sku1.id
    db.close()

    resp = client.get(f"/api/v1/products/skus?workspace_id={ws1_id}")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["sku_code"] == "SKU-ALPHA-01"
    assert Decimal(str(data[0]["cogs"])) == Decimal("50000.00")
    assert "encrypted_access_token" not in data[0]

    resp = client.patch(
        f"/api/v1/products/skus/{sku1_id}/cogs",
        json={"workspace_id": ws1_id, "cogs": "55000.50"}
    )
    assert resp.status_code == 200
    assert Decimal(str(resp.json()["cogs"])) == Decimal("55000.50")

    db = TestingSessionLocal()
    audit = db.query(AuditLog).filter(AuditLog.action == "update_sku_cogs").first()
    assert audit is not None
    assert audit.workspace_id == ws1_id
    db.close()

    resp = client.patch(
        f"/api/v1/products/skus/{sku1_id}/cogs",
        json={"workspace_id": ws1_id, "cogs": "-1000.00"}
    )
    assert resp.status_code == 422

    resp = client.patch(
        f"/api/v1/products/skus/{sku1_id}/cogs",
        json={"workspace_id": ws2_id, "cogs": "60000.00"}
    )
    assert resp.status_code == 404

    resp = client.post(
        "/api/v1/products/skus/cogs/bulk",
        json={
            "workspace_id": ws1_id,
            "items": [
                {"sku_id": sku1_id, "cogs": "58000.00"}
            ]
        }
    )
    assert resp.status_code == 200
    assert resp.json()["updated_count"] == 1

    db = TestingSessionLocal()
    ord_rec = Order(
        order_sn="ORD-TEST-777",
        store_id=store_id_1,
        order_status="COMPLETED",
        total_amount=Decimal("150000.00"),
        occurred_at=datetime.now(timezone.utc)
    )
    db.add(ord_rec)
    db.flush()
    db.add(OrderItem(order_id=ord_rec.id, sku_id=sku1_id, quantity=1, unit_price=Decimal("150000.00")))
    db.commit()
    db.close()

    resp = client.get(f"/api/v1/profit/sku?workspace_id={ws1_id}")
    assert resp.status_code == 200
    profit_data = resp.json()
    assert len(profit_data) == 1
    assert Decimal(str(profit_data[0]["cogs"])) == Decimal("58000.00")
    assert Decimal(str(profit_data[0]["netProfit"])) == Decimal("92000.00")

    db = TestingSessionLocal()
    from app.sync_router import _persist_sync
    store_obj = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id_1).first()
    _persist_sync(db, store_obj, {
        "products": [{"sku_code": "SKU-ALPHA-01", "product_name": "Sepatu Alpha Updated", "price": "160000.00", "stock": 15}],
        "orders": []
    })
    db.commit()

    sku_after_sync = db.query(ProductSKU).filter(ProductSKU.id == sku1_id).first()
    assert Decimal(str(sku_after_sync.cogs)) == Decimal("58000.00")
    assert Decimal(str(sku_after_sync.current_price)) == Decimal("160000.00")
    assert sku_after_sync.current_stock == 15
    db.close()

@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)

@pytest.fixture
def client():
    return TestClient(app)
