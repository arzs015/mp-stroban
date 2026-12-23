import pytest
from datetime import datetime
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app.main import app
from app.database import get_db
from app.models import Base, Workspace, User, MarketplaceStore, hash_password
from app.auth_router import create_session_token

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tenant_strict.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

client = TestClient(app)

@pytest.fixture(autouse=True, scope="function")
def setup_db():
    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()

def test_tenant_isolation_strict_workspace_security():
    """Memverifikasi bahwa Owner A, Owner B, dan Akun Demo (reviewer) tidak bisa saling melihat toko/data satu sama lain:
    1. Demo user (reviewer@stroban.id) hanya bisa mengakses 'Stroban Demo Workspace'.
    2. Owner A (ari.stroban@gmail.com) hanya bisa mengakses workspace miliknya sendiri.
    3. Owner B hanya bisa mengakses workspace miliknya sendiri.
    4. Mengakses endpoint terproteksi dengan meminta workspace_id milik workspace lain ditolak (403 Forbidden).
    """
    db = TestingSessionLocal()
    
    # Buat Workspaces
    ws_demo = Workspace(name="Stroban Demo Workspace")
    ws_ownerA = Workspace(name="Toko Ari Owner A")
    ws_ownerB = Workspace(name="Toko B Owner B")
    db.add_all([ws_demo, ws_ownerA, ws_ownerB])
    db.commit()

    ws_demo_id = ws_demo.id
    ws_ownerA_id = ws_ownerA.id
    ws_ownerB_id = ws_ownerB.id
    db.commit()

    ws_demo_id_str = str(ws_demo_id)
    ws_ownerA_id_str = str(ws_ownerA_id)
    ws_ownerB_id_str = str(ws_ownerB_id)

    # Buat Users
    ph, salt = hash_password("secret123")
    user_demo = User(workspace_id=ws_demo_id, email="reviewer@stroban.id", password_hash=ph, password_salt=salt, full_name="Demo Reviewer", role="reviewer", is_active=True)
    user_ownerA = User(workspace_id=ws_ownerA_id, email="ari.stroban@gmail.com", password_hash=ph, password_salt=salt, full_name="Ari Owner A", role="owner", is_active=True)
    user_ownerB = User(workspace_id=ws_ownerB_id, email="ownerb@stroban.app", password_hash=ph, password_salt=salt, full_name="Owner B", role="owner", is_active=True)
    db.add_all([user_demo, user_ownerA, user_ownerB])
    db.commit()

    user_ownerA_id_str = str(user_ownerA.id)
    user_ownerB_id_str = str(user_ownerB.id)
    user_demo_id_str = str(user_demo.id)

    # Tambahkan toko untuk masing-masing workspace
    exp_time = datetime(2027, 12, 31, 23, 59, 59)
    store_demo = MarketplaceStore(id="store-demo", workspace_id=ws_demo_id, platform="shopee", shop_id=101, store_name="Demo Store", encrypted_access_token="enc_token_demo", encrypted_refresh_token="enc_ref_demo", token_expires_at=exp_time)
    store_a = MarketplaceStore(id="store-a", workspace_id=ws_ownerA_id, platform="shopee", shop_id=202, store_name="Ari Store", encrypted_access_token="enc_token_a", encrypted_refresh_token="enc_ref_a", token_expires_at=exp_time)
    store_b = MarketplaceStore(id="store-b", workspace_id=ws_ownerB_id, platform="tiktok", shop_id=303, store_name="B Store", encrypted_access_token="enc_token_b", encrypted_refresh_token="enc_ref_b", token_expires_at=exp_time)
    db.add_all([store_demo, store_a, store_b])
    db.commit()
    db.close()

    token_a = create_session_token(user_ownerA_id_str, ws_ownerA_id_str, "owner")
    token_b = create_session_token(user_ownerB_id_str, ws_ownerB_id_str, "owner")
    token_demo_real = create_session_token(user_demo_id_str, ws_demo_id_str, "reviewer")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    headers_demo = {"Authorization": f"Bearer {token_demo_real}"}

    # 1. Owner A mencoba mengambil list connections dengan workspace_id miliknya -> Sukses & hanya melihat tokonya sendiri
    res = client.get("/api/v1/stores/connections", headers=headers_a, params={"workspace_id": ws_ownerA_id_str})
    assert res.status_code == 200
    stores = res.json()
    assert len(stores) == 1
    assert stores[0]["id"] == "store-a"

    # 2. Owner A mencoba mengakses workspace_id milik Owner B -> Ditolak 403 Forbidden
    res_forbidden = client.get("/api/v1/stores/connections", headers=headers_a, params={"workspace_id": ws_ownerB_id_str})
    assert res_forbidden.status_code == 403

    # 3. Owner A mencoba mengakses dashboard summary dengan workspace_id milik Owner B -> Ditolak 403 Forbidden
    res_sum_forbidden = client.get("/api/v1/dashboard/summary", headers=headers_a, params={"workspace_id": ws_ownerB_id_str, "period": "month"})
    assert res_sum_forbidden.status_code == 403

    # 4. Reviewer (Demo) mencoba mengakses workspace milik Owner A -> Ditolak 403 Forbidden
    res_demo_forbidden = client.get("/api/v1/dashboard/summary", headers=headers_demo, params={"workspace_id": ws_ownerA_id_str, "period": "month"})
    assert res_demo_forbidden.status_code == 403

    # 5. Reviewer (Demo) mengakses workspace demo miliknya sendiri -> Sukses
    res_demo_ok = client.get("/api/v1/stores/connections", headers=headers_demo, params={"workspace_id": ws_demo_id_str})
    assert res_demo_ok.status_code == 200
    assert len(res_demo_ok.json()) == 1
    assert res_demo_ok.json()[0]["id"] == "store-demo"

