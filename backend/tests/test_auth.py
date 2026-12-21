import pytest
import os
from fastapi.testclient import TestClient
from app.models import Workspace, MarketplaceStore
from app.database import SessionLocal, Base, engine
from app.seed import ensure_reviewer_demo_workspace
from app.main import app

# Pastikan tabel dibuat setelah models diimpor
Base.metadata.create_all(bind=engine)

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
    db = SessionLocal()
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
    db = SessionLocal()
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
    db = SessionLocal()
    try:
        from app.seed import ensure_reviewer_demo_workspace
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        assert data["workspace_id"] == demo_ws_id, (
            f"Reviewer workspace_id {data['workspace_id']} must equal demo workspace_id {demo_ws_id}"
        )
    finally:
        db.close()


def test_ensure_primary_workspace_empty_db_scenario(monkeypatch):
    """Unit test pytest khusus kondisi DB kosong:
    Hanya demo workspace yang ada terlebih dulu -> login owner harus membuat & mengembalikan
    workspace produksi berbeda (bukan demo), bernama 'Stroban Production Workspace'.
    """
    db = SessionLocal()
    try:
        # Bersihkan DB atau pastikan hanya demo workspace yang ada atau kosongkan workspace non-demo
        db.query(Workspace).filter(Workspace.name != "Stroban Demo Workspace").delete()
        db.commit()

        # Pastikan demo workspace ada
        demo_ws_id = ensure_reviewer_demo_workspace(db)

        # Jalankan ensure_primary_workspace pada kondisi hanya demo workspace yang ada
        from app.seed import ensure_primary_workspace
        prod_ws_id = ensure_primary_workspace(db)

        # Verifikasi bahwa prod_ws_id berhasil dibuat dan berbeda dari demo_ws_id
        assert prod_ws_id != demo_ws_id

        # Verifikasi nama workspace produksi adalah "Stroban Production Workspace"
        prod_ws = db.query(Workspace).filter(Workspace.id == prod_ws_id).first()
        assert prod_ws is not None
        assert prod_ws.name == "Stroban Production Workspace"
    finally:
        db.close()


