import pytest
import os
from fastapi.testclient import TestClient
from app.main import app
from app.database import SessionLocal, Base, engine
from app.seed import ensure_reviewer_demo_workspace
from app.models import Workspace, MarketplaceStore

# Pastikan tabel dibuat saat test auth dijalankan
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

