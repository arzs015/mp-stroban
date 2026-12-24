import pytest
import uuid
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db, Base
from app.main import app
from app.models import Workspace, User, hash_password

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_db_tmp.db"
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
def setup_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)

def test_rbac_login_owner_and_reviewer_from_users_table():
    db = TestingSessionLocal()
    ws_owner = Workspace(name="Primary WS")
    ws_reviewer = Workspace(name="Demo WS")
    db.add_all([ws_owner, ws_reviewer])
    db.commit()

    ph_owner, salt_owner = hash_password("ownerPass123")
    owner_user = User(
        workspace_id=ws_owner.id,
        email="owner@stroban.app",
        password_hash=ph_owner,
        password_salt=salt_owner,
        full_name="Owner User",
        role="owner",
        is_active=True,
    )

    ph_rev, salt_rev = hash_password("reviewer123")
    rev_user = User(
        workspace_id=ws_reviewer.id,
        email="reviewer@stroban.app",
        password_hash=ph_rev,
        password_salt=salt_rev,
        full_name="Reviewer User",
        role="reviewer",
        is_active=True,
    )
    db.add_all([owner_user, rev_user])
    db.commit()
    ws_owner_id_str = str(ws_owner.id)
    ws_reviewer_id_str = str(ws_reviewer.id)
    db.close()

    # Login Owner
    r_owner = client.post("/api/v1/auth/login", json={"email": "owner@stroban.app", "password": "ownerPass123"})
    assert r_owner.status_code == 200, r_owner.text
    d_owner = r_owner.json()
    assert d_owner["role"] == "owner"
    assert d_owner["workspace_id"] == ws_owner_id_str
    assert "token" in d_owner

    # Login Reviewer
    r_rev = client.post("/api/v1/auth/login", json={"email": "reviewer@stroban.app", "password": "reviewer123"})
    assert r_rev.status_code == 200, r_rev.text
    d_rev = r_rev.json()
    assert d_rev["role"] == "reviewer"
    assert d_rev["workspace_id"] == ws_reviewer_id_str
    assert d_rev["workspace_id"] != d_owner["workspace_id"]

def test_rbac_staff_cannot_create_user_forbidden():
    db = TestingSessionLocal()
    ws = Workspace(name="WS Staff")
    db.add(ws)
    db.commit()

    ph, salt = hash_password("staff123")
    staff_user = User(
        workspace_id=ws.id,
        email="staff@stroban.app",
        password_hash=ph,
        password_salt=salt,
        full_name="Staff User",
        role="staff",
        is_active=True,
    )
    db.add(staff_user)
    db.commit()

    token = client.post("/api/v1/auth/login", json={"email": "staff@stroban.app", "password": "staff123"}).json()["token"]
    db.close()

    r = client.post(
        "/api/v1/users",
        json={"email": "newuser@stroban.app", "full_name": "New", "role": "staff", "password": "123"},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 403

def test_rbac_owner_can_create_user_success():
    db = TestingSessionLocal()
    ws = Workspace(name="WS Owner")
    db.add(ws)
    db.commit()

    ph, salt = hash_password("owner123")
    owner_user = User(
        workspace_id=ws.id,
        email="owner2@stroban.app",
        password_hash=ph,
        password_salt=salt,
        full_name="Owner User",
        role="owner",
        is_active=True,
    )
    db.add(owner_user)
    db.commit()

    token = client.post("/api/v1/auth/login", json={"email": "owner2@stroban.app", "password": "owner123"}).json()["token"]
    db.close()

    r = client.post(
        "/api/v1/users",
        json={"email": "staffnew@stroban.app", "full_name": "Staff New", "role": "staff", "password": "123"},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 201
    data = r.json()
    assert data["ok"] is True
    assert data["email"] == "staffnew@stroban.app"
    assert data["workspace_id"] == str(ws.id)

def test_rbac_cross_workspace_isolation_rejected():
    db = TestingSessionLocal()
    ws1 = Workspace(name="WS 1")
    ws2 = Workspace(name="WS 2")
    db.add_all([ws1, ws2])
    db.commit()

    ph1, salt1 = hash_password("owner1")
    u1 = User(workspace_id=ws1.id, email="owner1@stroban.app", password_hash=ph1, password_salt=salt1, full_name="O1", role="owner", is_active=True)

    ph2, salt2 = hash_password("owner2")
    u2 = User(workspace_id=ws2.id, email="owner2@stroban.app", password_hash=ph2, password_salt=salt2, full_name="O2", role="owner", is_active=True)
    db.add_all([u1, u2])
    db.commit()

    token1 = client.post("/api/v1/auth/login", json={"email": "owner1@stroban.app", "password": "owner1"}).json()["token"]
    u2_id = str(u2.id)
    db.close()

    # Owner ws1 attempts to patch user in ws2 -> 404 (cross-tenant isolation)
    r = client.patch(
        f"/api/v1/users/{u2_id}",
        json={"full_name": "Hacked"},
        headers={"Authorization": f"Bearer {token1}"}
    )
    assert r.status_code == 404

def test_rbac_inactive_user_login_fails_401():
    db = TestingSessionLocal()
    ws = Workspace(name="WS Inactive")
    db.add(ws)
    db.commit()

    ph, salt = hash_password("pass123")
    u = User(workspace_id=ws.id, email="inactive@stroban.app", password_hash=ph, password_salt=salt, full_name="Inactive", role="staff", is_active=False)
    db.add(u)
    db.commit()
    db.close()

    r = client.post("/api/v1/auth/login", json={"email": "inactive@stroban.app", "password": "pass123"})
    assert r.status_code == 401
    assert "inactive" in r.json()["detail"].lower()
