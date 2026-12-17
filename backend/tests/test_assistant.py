import pytest
from fastapi.testclient import TestClient
import sqlite3
import json
import os
from backend.app.main import app
from backend.app.database import engine, Base
from backend.app.models import Workspace, MarketplaceStore, ProductSKU

client = TestClient(app)
DB_PATH = r'd:\project\mp-stroban\backend\stroban_dev.db'

def test_assistant_chat_endpoint():
    Base.metadata.create_all(bind=engine)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("INSERT OR IGNORE INTO workspaces (id, name) VALUES ('ws-test-123', 'Test Workspace');")
    cursor.execute("INSERT OR IGNORE INTO marketplace_stores (id, workspace_id, platform, store_name, encrypted_access_token, encrypted_refresh_token, token_expires_at) VALUES ('store-test-123', 'ws-test-123', 'shopee', 'Toko Mock', 'enc', 'enc', '2027-01-01 00:00:00');")
    cursor.execute("INSERT OR IGNORE INTO products_sku (sku_code, store_id, product_name, current_price, cogs, current_stock) VALUES ('SKU-ABC', 'store-test-123', 'Produk A', 50000, 30000, 100);")
    conn.commit()
    conn.close()
    response = client.post('/api/v1/assistant/chat', json={
        'workspaceId': 'ws-test-123',
        'storeId': 'store-test-123',
        'messages': [{'role': 'user', 'content': 'Berapa profit SKU-ABC? Tolong naikkan harganya jadi 55000'}],
        'locale': 'id'
    })
    assert response.status_code == 200
    data = response.json()
    assert 'reply' in data or 'message' in data
    print('Test Assistant Response:', data)
