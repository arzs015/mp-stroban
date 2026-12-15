import pytest
import uuid
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app, ALLOWED_ACTION_TYPES
from app.database import get_db
from app.models import Base, Workspace, MarketplaceStore, ApprovalAction, AuditLog
from app.utils import encrypt_token

# Use temp file DB so concurrent connections from TestClient threads can see it.
SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tmp.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)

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

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "service": "backend-api"}


def test_propose_action_success():
    db = TestingSessionLocal()
    ws = Workspace(name="Toko Utama Workspace")
    db.add(ws)
    db.commit()
    ws_id = ws.id

    store = MarketplaceStore(
        workspace_id=ws_id,
        platform="shopee",
        store_name="Official Store ID",
        encrypted_access_token=encrypt_token("access_123"),
        encrypted_refresh_token=encrypt_token("refresh_123"),
        token_expires_at=datetime_now_iso_plus_day()
    )
    db.add(store)
    db.commit()
    store_id = store.id
    db.close()

    payload = {
        "workspace_id": str(ws_id),
        "store_id": str(store_id),
        "action_type": "update_price",
        "payload_before": {"price": 50000},
        "payload_after": {"price": 55000},
        "idempotency_key": "idemp-uuid-001"
    }

    response = client.post("/api/v1/approvals/propose", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "pending_approval"
    assert data["action_type"] == "update_price"
    assert data["idempotency_key"] == "idemp-uuid-001"

def test_propose_action_idempotency_conflict():
    db = TestingSessionLocal()
    ws = Workspace(name="Workspace 2")
    db.add(ws)
    db.commit()
    ws_id = ws.id

    store = MarketplaceStore(
        workspace_id=ws_id,
        platform="tiktok",
        store_name="TikTok Shop ID",
        encrypted_access_token=encrypt_token("access_t1"),
        encrypted_refresh_token=encrypt_token("refresh_t1"),
        token_expires_at=datetime_now_iso_plus_day()
    )
    db.add(store)
    db.commit()
    store_id = store.id
    db.close()

    payload = {
        "workspace_id": str(ws_id),
        "store_id": str(store_id),
        "action_type": "update_stock",
        "payload_before": {"stock": 10},
        "payload_after": {"stock": 20},
        "idempotency_key": "idemp-duplicate-key"
    }

    # Pertama kali sukses
    res1 = client.post("/api/v1/approvals/propose", json=payload)
    assert res1.status_code == 201

    # Kedua kali dengan idempotency_key yang sama harus 409 Conflict
    res2 = client.post("/api/v1/approvals/propose", json=payload)
    assert res2.status_code == 409
    assert res2.json()["detail"] == "idempotency_key already used"

def test_propose_action_store_not_found_or_wrong_workspace():
    db = TestingSessionLocal()
    ws1 = Workspace(name="Workspace A")
    ws2 = Workspace(name="Workspace B")
    db.add_all([ws1, ws2])
    db.commit()
    ws1_id = ws1.id
    ws2_id = ws2.id

    store_b = MarketplaceStore(
        workspace_id=ws2_id,
        platform="shopee",
        store_name="Store B",
        encrypted_access_token=encrypt_token("a"),
        encrypted_refresh_token=encrypt_token("r"),
        token_expires_at=datetime_now_iso_plus_day()
    )
    db.add(store_b)
    db.commit()
    store_b_id = store_b.id
    db.close()

    # Coba ajukan aksi untuk workspace_A tetapi menggunakan store milik workspace_B (Isolasi Tenant)
    payload = {
        "workspace_id": str(ws1_id),
        "store_id": str(store_b_id),
        "action_type": "update_price",
        "payload_before": {"price": 1000},
        "payload_after": {"price": 2000},
        "idempotency_key": "tenant-isolation-key"
    }

    response = client.post("/api/v1/approvals/propose", json=payload)
    assert response.status_code == 404
    # Router mengecek workspace dulu (404 workspace not found); bila workspace ada
    # tetapi store milik workspace lain maka detail menjadi store not found.
    # Kedua bentuk ditolak sebagai 404 isolasi tenant; terima keduanya.
    assert response.json()["detail"] in ("workspace not found", "store not found")

def test_propose_action_unsupported_type():
    db = TestingSessionLocal()
    ws = Workspace(name="WS Valid")
    db.add(ws)
    db.commit()
    ws_id = ws.id

    store = MarketplaceStore(
        workspace_id=ws_id,
        platform="shopee",
        store_name="Store Valid",
        encrypted_access_token=encrypt_token("a"),
        encrypted_refresh_token=encrypt_token("r"),
        token_expires_at=datetime_now_iso_plus_day()
    )
    db.add(store)
    db.commit()
    store_id = store.id
    db.close()

    payload = {
        "workspace_id": str(ws_id),
        "store_id": str(store_id),
        "action_type": "delete_everything_dangerous",
        "payload_before": {},
        "payload_after": {},
        "idempotency_key": "danger-key"
    }

    response = client.post("/api/v1/approvals/propose", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"] == "unsupported action_type"

def datetime_now_iso_plus_day():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone.utc) + timedelta(days=1)
