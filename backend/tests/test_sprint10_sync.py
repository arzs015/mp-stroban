import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import Base, MarketplaceStore, Workspace
from app.utils import encrypt_token

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_s10.db"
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
    db = TestingSessionLocal()
    try:
        db.query(MarketplaceStore).delete(synchronize_session=False)
        db.query(Workspace).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

def _make_store(platform="tiktok", store_name="Stroban"):
    db = TestingSessionLocal()
    ws = Workspace(name=f"WS S10 {uuid.uuid4()}")
    db.add(ws)
    db.commit()
    db.refresh(ws)
    store = MarketplaceStore(
        workspace_id=ws.id,
        platform=platform,
        store_name=store_name,
        encrypted_access_token=encrypt_token("access-s10"),
        encrypted_refresh_token=encrypt_token("refresh-s10"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    ws_id, store_id = ws.id, store.id
    db.close()
    return ws_id, store_id

def test_sync_status_endpoint():
    res = client.get("/api/v1/sync/status")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "enabled" in data
    assert "interval_seconds" in data
    assert "running" in data

def test_tiktok_webhook_signature_and_idempotency(monkeypatch):
    secret = "s10-tiktok-secret"
    monkeypatch.setenv("TIKTOK_APP_SECRET", secret)
    payload = b'{"event_type":"ORDER_STATUS_CHANGE","event_id":"s10-evt-1","data":{"order_id":"ord-1"}}'
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()

    # Invalid signature -> 401
    r_bad = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": "invalid-sig"},
    )
    assert r_bad.status_code == 401

    # First valid call -> duplicate=False
    r_1 = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": sig},
    )
    assert r_1.status_code == 200
    assert r_1.json()["duplicate"] is False

    # Duplicate call -> duplicate=True
    r_2 = client.post(
        "/api/v1/webhooks/tiktok",
        content=payload,
        headers={"Content-Type": "application/json", "X-TikTok-Signature": sig},
    )
    assert r_2.status_code == 200
    assert r_2.json()["duplicate"] is True

def test_shopee_webhook_invalid_signature(monkeypatch):
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "shopee-key-test")
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    r = client.post(
        "/api/v1/webhooks/shopee",
        content=b'{"event_id":"shp-1"}',
        headers={"Content-Type": "application/json", "Authorization": "SHA256 12345.bad"},
    )
    assert r.status_code == 401



def test_shopee_push_webhook_verification_and_test_push(monkeypatch):
    import hmac
    import hashlib
    key = "push-secret-key"
    monkeypatch.setenv("SHOPEE_PUSH_PARTNER_KEY", key)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PUSH_CALLBACK_URL", "http://testserver/api/v1/webhooks/shopee")

    body = b'{"code":0,"msg":"success"}'
    callback_url = "http://testserver/api/v1/webhooks/shopee"
    base_string = f"{callback_url}|{{\"code\":0,\"msg\":\"success\"}}"
    sig = hmac.new(key.encode(), base_string.encode(), hashlib.sha256).hexdigest()

    # (a) Verifikasi Shopee test push dengan SHOPEE_PUSH_PARTNER_KEY -> 200
    r = client.post(
        "/api/v1/webhooks/shopee",
        content=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"SHA256 12345.{sig}",
            "Host": "testserver",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["signature_verified"] is True

    # (b) Signature invalid -> 401
    r_bad = client.post(
        "/api/v1/webhooks/shopee",
        content=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "SHA256 12345.invalid",
            "Host": "testserver",
        },
    )
    assert r_bad.status_code == 401

def test_tiktok_store_name_preservation(monkeypatch):
    ws_id, store_id = _make_store(platform="tiktok", store_name="Stroban")
    db = TestingSessionLocal()
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id).first()
    store.store_name = "Stroban"
    db.commit()
    db.close()

    import app.sync_router as sync_mod
    monkeypatch.setattr(sync_mod, "_get_tiktok_shops", lambda acc: {"shops": [{"cipher": "cipher-abc", "name": "TikTok Shop ROW_cipher-abc"}]})
    monkeypatch.setattr(sync_mod, "_tiktok_paginate", lambda cfg, path, access_token, cipher, payload, list_key: ([], 0))

    db = TestingSessionLocal()
    store = db.query(MarketplaceStore).filter(MarketplaceStore.id == store_id).first()
    sync_mod._fetch_tiktok(store, "token-val", full_history=False, days_back=1)
    db.commit()
    db.refresh(store)
    
    # Nama asli 'Stroban' tidak boleh tertimpa menjadi 'TikTok Shop ROW_...'
    assert store.store_name == "Stroban"
    db.close()
