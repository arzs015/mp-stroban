import pytest
import os
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Workspace, MarketplaceStore, User, Order, OrderItem, ReturnRefund, SettlementFeeLine, AdCampaignDaily, AffiliateCommission, ApprovalAction, AuditLog
from app.seed import ensure_reviewer_demo_workspace

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_auth_strict.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture(autouse=True, scope="function")
def setup_database():
    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()

client = TestClient(app)



def test_auth_login_success(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "testreviewer@stroban.app",
            "password": "secretPassword999"
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["email"] == "testreviewer@stroban.app"
    assert data["role"] == "reviewer"
    assert "workspace_id" in data
    assert isinstance(data["workspace_id"], str)
    assert len(data["workspace_id"]) > 0
    assert "token" in data
    assert isinstance(data["token"], str)
    assert len(data["token"]) > 10


def test_auth_login_unauthorized_wrong_password(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "testreviewer@stroban.app",
            "password": "wrongPassword"
        }
    )
    assert response.status_code == 401
    data = response.json()
    assert "detail" in data


def test_auth_login_unauthorized_wrong_email(monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "testreviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "secretPassword999")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "other@stroban.app",
            "password": "secretPassword999"
        }
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_auth_login_default_env(monkeypatch):
    monkeypatch.delenv("DEMO_LOGIN_EMAIL", raising=False)
    monkeypatch.delenv("DEMO_LOGIN_PASSWORD", raising=False)

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "reviewer@stroban.app",
            "password": "reviewer123"
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["role"] == "reviewer"
    assert "workspace_id" in data


def test_reviewer_workspace_separation():
    """Memastikan workspace reviewer ('Stroban Demo Workspace') terpisah
    dan tidak menyentuh atau mencampur data toko live/utama.
    """
    db = TestingSessionLocal()
    try:
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        
        # Verify workspace exists and name is correct
        demo_ws = db.query(Workspace).filter(Workspace.id == demo_ws_id).first()
        assert demo_ws is not None
        assert demo_ws.name == "Stroban Demo Workspace"

        # Verify demo stores exist under demo workspace
        demo_stores = db.query(MarketplaceStore).filter(MarketplaceStore.workspace_id == demo_ws_id).all()
        assert len(demo_stores) >= 2
        platforms = {store.platform for store in demo_stores}
        assert "shopee" in platforms
        assert "tiktok" in platforms

        # Verify live stores (if any in primary/default workspace) are completely separate
        other_workspaces = db.query(Workspace).filter(Workspace.id != demo_ws_id).all()
        for ows in other_workspaces:
            assert ows.name != "Stroban Demo Workspace"
    finally:
        db.close()
def test_cleanup_real_stores_migrates_to_owner_and_keeps_demo_clean():
    """Memverifikasi bahwa:
    1. Toko real ('STROBAN', 'strobanjogja') yang tersimpan di 'Stroban Demo Workspace' 
       dipindahkan ke workspace owner saat cleanup dijalankan.
    2. Data demo ('Stroban Demo Shopee' & 'Stroban Demo TikTok') tetap berada di 'Stroban Demo Workspace'.
    3. Cleanup aman & idempoten (bisa dijalankan berulang kali tanpa error atau kehilangan data).
    """
    from app.seed import cleanup_real_stores_from_demo_workspace, ensure_reviewer_demo_workspace, ensure_primary_workspace
    db = TestingSessionLocal()
    try:
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        demo_ws = db.query(Workspace).filter(Workspace.id == demo_ws_id).first()

        # Buat toko real 'STROBAN' dan 'strobanjogja' di dalam demo workspace (simulasi bug fallback OAuth)
        real_store_1 = MarketplaceStore(
            workspace_id=demo_ws.id,
            platform="shopee",
            store_name="STROBAN",
            shop_id=999001,
            encrypted_access_token="enc_token_1",
            encrypted_refresh_token="enc_refresh_1",
            token_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            is_active=True
        )
        real_store_2 = MarketplaceStore(
            workspace_id=demo_ws.id,
            platform="tiktok",
            store_name="strobanjogja",
            shop_id=999002,
            encrypted_access_token="enc_token_2",
            encrypted_refresh_token="enc_refresh_2",
            token_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            is_active=True
        )
        db.add_all([real_store_1, real_store_2])
        db.commit()

        # Jalankan cleanup
        cleanup_real_stores_from_demo_workspace(db)

        # Verifikasi toko real sudah pindah ke workspace owner
        db.refresh(real_store_1)
        db.refresh(real_store_2)
        assert str(real_store_1.workspace_id) != str(demo_ws.id)
        assert str(real_store_2.workspace_id) != str(demo_ws.id)

        # Verifikasi Stroban Demo Workspace HANYA berisi 'Stroban Demo Shopee' dan 'Stroban Demo TikTok'
        remaining_demo_stores = db.query(MarketplaceStore).filter(MarketplaceStore.workspace_id == demo_ws.id).all()
        assert len(remaining_demo_stores) == 2
        remaining_names = {s.store_name for s in remaining_demo_stores}
        assert remaining_names == {"Stroban Demo Shopee", "Stroban Demo TikTok"}

        # Jalankan cleanup lagi untuk menguji idempotensi (tidak boleh error / merusak data)
        cleanup_real_stores_from_demo_workspace(db)
        remaining_demo_stores_retry = db.query(MarketplaceStore).filter(MarketplaceStore.workspace_id == demo_ws.id).all()
        assert len(remaining_demo_stores_retry) == 2
    finally:
        db.close()



def test_auth_login_owner_success(monkeypatch):
    """Login owner: mengembalikan role 'owner' dan workspace_id != demo_workspace_id."""
    # Set owner credentials via env
    monkeypatch.setenv("OWNER_LOGIN_EMAIL", "owner@stroban.app")
    monkeypatch.setenv("OWNER_LOGIN_PASSWORD", "owner123")

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@stroban.app", "password": "owner123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["email"] == "owner@stroban.app"
    assert data["role"] == "owner"
    assert "workspace_id" in data
    assert isinstance(data["workspace_id"], str)
    assert len(data["workspace_id"]) > 0
    assert "token" in data
    assert isinstance(data["token"], str)
    assert len(data["token"]) > 10

    # Verify workspace_id is NOT the demo workspace ID
    db = TestingSessionLocal()
    try:
        # Get demo workspace ID (ensure it exists)
        from app.seed import ensure_reviewer_demo_workspace
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        # Owner workspace_id must be different
        assert data["workspace_id"] != demo_ws_id, (
            f"Owner workspace_id {data['workspace_id']} must differ from demo workspace_id {demo_ws_id}"
        )
    finally:
        db.close()


def test_auth_login_owner_wrong_password(monkeypatch):
    """Password owner salah → 401."""
    monkeypatch.setenv("OWNER_LOGIN_EMAIL", "owner@stroban.app")
    monkeypatch.setenv("OWNER_LOGIN_PASSWORD", "owner123")

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@stroban.app", "password": "wrongPassword"},
    )
    assert response.status_code == 401
    data = response.json()
    assert "detail" in data


def test_auth_login_reviewer_still_returns_demo_workspace(monkeypatch):
    """Login reviewer tetap mengembalikan demo workspace (regression test)."""
    # Clear owner credentials if set, use default reviewer credentials
    monkeypatch.delenv("OWNER_LOGIN_EMAIL", raising=False)
    monkeypatch.delenv("OWNER_LOGIN_PASSWORD", raising=False)
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "reviewer@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "reviewer123")

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@stroban.app", "password": "reviewer123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["role"] == "reviewer"
    assert "workspace_id" in data
    assert isinstance(data["workspace_id"], str)
    assert len(data["workspace_id"]) > 0

    # Verify workspace_id corresponds to demo workspace
    db = TestingSessionLocal()
    try:
        from app.seed import ensure_reviewer_demo_workspace
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        assert data["workspace_id"] == demo_ws_id, (
            f"Reviewer workspace_id {data['workspace_id']} must equal demo workspace_id {demo_ws_id}"
        )
    finally:
        db.close()


def test_login_then_me_and_connections_e2e(monkeypatch):
    """Unit test end-to-end sesuai instruksi:
    1. Panggil POST /api/v1/auth/login.
    2. Ambil token dari response JSON.
    3. Langsung panggil GET /api/v1/auth/me dan GET /api/v1/stores/connections 
       dengan header Authorization: Bearer <token>.
    4. Pastikan keduanya WAJIB 200 OK (bukan 401).
    """
    monkeypatch.setenv("DEMO_LOGIN_EMAIL", "e2etest@stroban.app")
    monkeypatch.setenv("DEMO_LOGIN_PASSWORD", "e2ePassword123")

    login_res = client.post(
        "/api/v1/auth/login",
        json={
            "email": "e2etest@stroban.app",
            "password": "e2ePassword123"
        }
    )
    assert login_res.status_code == 200, login_res.text
    login_data = login_res.json()
    assert "token" in login_data
    token = login_data["token"]
    assert isinstance(token, str)
    assert token.startswith("stroban_sess_")

    headers = {"Authorization": f"Bearer {token}"}

    me_res = client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200, f"GET /api/v1/auth/me returned {me_res.status_code}: {me_res.text}"
    me_data = me_res.json()
    assert me_data["ok"] is True
    assert me_data["email"] == "e2etest@stroban.app"

    conns_res = client.get("/api/v1/stores/connections", headers=headers)
    assert conns_res.status_code == 200, f"GET /api/v1/stores/connections returned {conns_res.status_code}: {conns_res.text}"
    conns_data = conns_res.json()
    assert isinstance(conns_data, list)
    assert len(conns_data) >= 1



