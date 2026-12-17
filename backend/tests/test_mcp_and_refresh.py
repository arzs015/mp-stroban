"""Test S5-01: auto-refresh token OAuth + MCP Server bearer-token per workspace.

Memakai file DB tes bersama ./test_db_tmp.db seperti test_sprint4_routers.py
agar override dependency_overrides[get_db] dan tabel selaras. Semua mock
(tanpa API asli). Token dummy memakai marker MUST_NOT_APPEAR_*.
"""
import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import (
    AdCampaignDaily,
    ApprovalAction,
    AuditLog,
    Base,
    MarketplaceStore,
    ProductSKU,
    Workspace,
    WorkspaceToken,
)
from app.utils import decrypt_token, encrypt_token

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tmp.db"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=engine
)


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
        db.query(ApprovalAction).delete(synchronize_session=False)
        db.query(AuditLog).delete(synchronize_session=False)
        db.query(WorkspaceToken).delete(synchronize_session=False)
        db.query(AdCampaignDaily).delete(synchronize_session=False)
        db.query(ProductSKU).delete(synchronize_session=False)
        db.query(MarketplaceStore).delete(synchronize_session=False)
        db.query(Workspace).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _make_workspace_with_token(name="WS MCP", raw_token="ws-token-aaa"):
    db = TestingSessionLocal()
    ws = Workspace(name=name)
    db.add(ws)
    db.commit()
    db.refresh(ws)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    db.add(WorkspaceToken(workspace_id=ws.id, token_hash=token_hash, name="Test token"))
    db.commit()
    ws_id = ws.id
    db.close()
    return ws_id, token_hash


def _make_store(workspace_id, token_expires_at, platform="tiktok"):
    db = TestingSessionLocal()
    store = MarketplaceStore(
        workspace_id=workspace_id,
        platform=platform,
        store_name="TikTok Shop cipher-mcp-1" if platform == "tiktok" else "Shopee Shop 123456",
        encrypted_access_token=encrypt_token("MUST_NOT_APPEAR_ACCESS"),
        encrypted_refresh_token=encrypt_token("MUST_NOT_APPEAR_REFRESH"),
        token_expires_at=token_expires_at,
        is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(store)
    store_id = store.id
    db.close()
    return store_id

def test_auto_refresh_token_on_sync_expired(monkeypatch):
    """Sync dengan token yang hampir kedaluwarsa (<10 menit) memicu auto-refresh token."""
    ws_id, _ = _make_workspace_with_token()
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    store_id = _make_store(ws_id, expired_at, platform="tiktok")
    refreshed_called = {}

    def fake_refresh(refresh_token):
        refreshed_called["called"] = True
        return {
            "access_token": "MUST_NOT_APPEAR_NEW_ACCESS",
            "refresh_token": "MUST_NOT_APPEAR_NEW_REFRESH",
            "access_token_expire_in": 9999999999,
        }

    import app.oauth_router as oauth_mod
    import app.sync_router as sync_mod

    monkeypatch.setattr(oauth_mod, "_refresh_tiktok_token", fake_refresh)
    monkeypatch.setattr(sync_mod, "_refresh_tiktok_token", fake_refresh)

    class _FakeResp:
        def __init__(self, data):
            self._data = data
            self.is_error = False
            self.status_code = 200

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers):
            if "/authorization/202309/shops" in url:
                return _FakeResp({
                    "code": 0, "message": "ok",
                    "data": {"shops": [{"cipher": "cipher-mcp-1", "name": "Shop MCP"}]},
                })
            raise AssertionError(url)

        def post(self, url, *, params, headers, content):
            if "products/search" in url:
                return _FakeResp({"code": 0, "message": "ok", "data": {"products": []}})
            return _FakeResp({"code": 0, "message": "ok", "data": {"orders": []}})

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("TIKTOK_APP_KEY", "tt-key-mcp")
    monkeypatch.setenv("TIKTOK_APP_SECRET", "MUST_NOT_APPEAR_SECRET")
    monkeypatch.delenv("TIKTOK_API_BASE_URL", raising=False)

    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    assert refreshed_called.get("called") is True

    db = TestingSessionLocal()
    store = db.query(MarketplaceStore).filter_by(id=store_id).first()
    assert decrypt_token(store.encrypted_access_token) == "MUST_NOT_APPEAR_NEW_ACCESS"
    assert decrypt_token(store.encrypted_refresh_token) == "MUST_NOT_APPEAR_NEW_REFRESH"
    db.close()


def test_shopee_refresh_token_includes_shop_id(monkeypatch):
    """Shopee refresh token memanggil _refresh_shopee_token dengan shop_id (int) di body JSON."""
    ws_id, _ = _make_workspace_with_token()
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    store_id = _make_store(ws_id, expired_at, platform="shopee")
    captured = {}

    def fake_refresh(refresh_token, shop_id):
        captured["shop_id"] = shop_id
        captured["called"] = True
        return {
            "access_token": "MUST_NOT_APPEAR_NEW_ACCESS",
            "refresh_token": "MUST_NOT_APPEAR_NEW_REFRESH",
            "access_token_expire_in": 9999999999,
        }

    import app.oauth_router as oauth_mod
    import app.sync_router as sync_mod

    monkeypatch.setattr(oauth_mod, "_refresh_shopee_token", fake_refresh)
    monkeypatch.setattr(sync_mod, "_refresh_shopee_token", fake_refresh)

    class _FakeResp:
        def __init__(self, data):
            self._data = data
            self.is_error = False
            self.status_code = 200

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, *, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, *, params, headers=None):
            return _FakeResp({"error": "", "message": "", "response": {"item_list": [], "order_list": []}})

        def post(self, url, *, params, headers, content):
            return _FakeResp({"error": "", "message": "", "response": {}})

    monkeypatch.setattr(sync_mod.httpx, "Client", FakeClient)
    monkeypatch.setenv("SHOPEE_PARTNER_ID", "12345")
    monkeypatch.setenv("SHOPEE_PARTNER_KEY", "MUST_NOT_APPEAR_PARTNER_KEY")
    monkeypatch.delenv("SHOPEE_API_BASE_URL", raising=False)

    r = client.post(f"/api/v1/stores/{store_id}/sync", params={"workspace_id": ws_id})
    assert r.status_code == 200, r.text
    assert captured.get("called") is True
    assert captured.get("shop_id") == 123456
    assert isinstance(captured.get("shop_id"), int)


def test_mcp_bearer_auth_and_tenant_isolation():
    """MCP: Header Bearer token SHA-256 wajib; isolasi tenant antar workspace."""
    ws_1, _ = _make_workspace_with_token(name="WS 1", raw_token="token-ws-1")
    _make_workspace_with_token(name="WS 2", raw_token="token-ws-2")
    _make_store(ws_1, datetime.now(timezone.utc) + timedelta(days=1), platform="shopee")

    r = client.get("/api/v1/mcp/read_sku_profit")
    assert r.status_code == 401, r.text

    r = client.get(
        "/api/v1/mcp/read_sku_profit",
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert r.status_code == 401, r.text

    r = client.get(
        "/api/v1/mcp/read_sku_profit",
        headers={"Authorization": "Bearer token-ws-2"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == []

    r = client.get(
        "/api/v1/mcp/read_sku_profit",
        headers={"Authorization": "Bearer token-ws-1"},
    )
    assert r.status_code == 200, r.text


def test_mcp_propose_and_execute_approval_gate():
    """MCP: propose_write_action (pending_approval) & execute_approved_action (approved & belum expired)."""
    ws_1, _ = _make_workspace_with_token(name="WS 1", raw_token="token-ws-1")
    store_id = _make_store(ws_1, datetime.now(timezone.utc) + timedelta(days=1), platform="shopee")

    r = client.post(
        "/api/v1/mcp/propose_write_action",
        headers={"Authorization": "Bearer token-ws-1"},
        json={
            "store_id": store_id,
            "action_type": "update_price",
            "payload_before": {"price": 100000},
            "payload_after": {"price": 120000},
            "idempotency_key": "mcp-idem-999",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "pending_approval"
    action_id = data["id"]

    r_exec = client.post(
        f"/api/v1/mcp/execute_approved_action/{action_id}",
        headers={"Authorization": "Bearer token-ws-1"},
    )
    assert r_exec.status_code == 409, r_exec.text

    db = TestingSessionLocal()
    act = db.query(ApprovalAction).filter_by(id=action_id).first()
    act.status = "approved"
    db.commit()
    db.close()

    r_exec2 = client.post(
        f"/api/v1/mcp/execute_approved_action/{action_id}",
        headers={"Authorization": "Bearer token-ws-1"},
    )
    assert r_exec2.status_code == 200, r_exec2.text
    assert r_exec2.json()["status"] == "executed"
    assert r_exec2.json()["success"] is True


def test_mcp_cross_workspace_execute_rejected() -> None:
    """Workspace A tidak dapat mengeksekusi approval action milik Workspace B."""
    ws_a, _ = _make_workspace_with_token(name="WS A", raw_token="token-ws-a")
    ws_b, _ = _make_workspace_with_token(name="WS B", raw_token="token-ws-b")
    store_a = _make_store(ws_a, datetime.now(timezone.utc) + timedelta(days=1))
    store_b = _make_store(ws_b, datetime.now(timezone.utc) + timedelta(days=1))

    r_prop = client.post(
        "/api/v1/mcp/propose_write_action",
        headers={"Authorization": "Bearer token-ws-b"},
        json={
            "store_id": store_b,
            "action_type": "update_price",
            "payload_before": {"price": 100000},
            "payload_after": {"price": 200000},
            "idempotency_key": "mcp-cross-ws-b",
        },
    )
    assert r_prop.status_code == 200, r_prop.text
    action_id_b = r_prop.json()["id"]

    db = TestingSessionLocal()
    act = db.query(ApprovalAction).filter_by(id=action_id_b).first()
    act.status = "approved"
    db.commit()
    db.close()

    # Workspace A mencoba eksekusi action milik Workspace B -> harus gagal (tidak ditemukan di WS A)
    r_exec = client.post(
        f"/api/v1/mcp/execute_approved_action/{action_id_b}",
        headers={"Authorization": "Bearer token-ws-a"},
    )
    assert r_exec.status_code == 404, r_exec.text
    # Pastikan status action B masih approved (tidak dieksekusi oleh A)
    db = TestingSessionLocal()
    act = db.query(ApprovalAction).filter_by(id=action_id_b).first()
    assert act.status == "approved"
    db.close()


def test_mcp_expired_execution_rejected() -> None:
    """Action yang telah melewati APPROVAL_TTL_HOURS ditolak saat eksekusi."""
    ws_id, _ = _make_workspace_with_token(name="WS Expired", raw_token="token-exp")
    store_id = _make_store(ws_id, datetime.now(timezone.utc) + timedelta(days=1))

    r_prop = client.post(
        "/api/v1/mcp/propose_write_action",
        headers={"Authorization": "Bearer token-exp"},
        json={
            "store_id": store_id,
            "action_type": "update_price",
            "payload_before": {"price": 50000},
            "payload_after": {"price": 60000},
            "idempotency_key": "mcp-expired-idem",
        },
    )
    assert r_prop.status_code == 200, r_prop.text
    action_id = r_prop.json()["id"]

    db = TestingSessionLocal()
    act = db.query(ApprovalAction).filter_by(id=action_id).first()
    act.status = "approved"
    # Set created_at ke waktu yang sudah melewati TTL (72 jam)
    act.created_at = datetime.now(timezone.utc) - timedelta(hours=73)
    db.commit()
    db.close()

    r_exec = client.post(
        f"/api/v1/mcp/execute_approved_action/{action_id}",
        headers={"Authorization": "Bearer token-exp"},
    )
    assert r_exec.status_code == 410, r_exec.text
    db = TestingSessionLocal()
    act = db.query(ApprovalAction).filter_by(id=action_id).first()
    assert act.status == "approved"  # tidak berubah menjadi executed
    db.close()
