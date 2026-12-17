import pytest
from fastapi.testclient import TestClient
import json
import os
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Workspace, MarketplaceStore, ProductSKU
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
    assert 'message' in data
    assert 'facts' in data
    assert 'proposedActions' in data
    print('Test Assistant Response:', data)
