import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import Base, get_db
from app.auth_router import create_session_token
from app.models import User

SQLALCHEMY_DATABASE_URL = 'sqlite:///./test_diag.db'
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={'check_same_thread': False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    
    db = TestingSessionLocal()
    user = User(
        id='user_123',
        email='testuser@stroban.id',
        full_name='Test User',
        password_hash='fakehash',
        password_salt='fakesalt',
        workspace_id='ws_123',
        role='owner',
        is_active=True
    )
    db.add(user)
    
    user_ws1 = User(
        id='user_ws1',
        email='ws1@stroban.id',
        full_name='WS1 User',
        password_hash='fakehash',
        password_salt='fakesalt',
        workspace_id='ws_1',
        role='owner',
        is_active=True
    )
    db.add(user_ws1)

    user_ws2 = User(
        id='user_ws2',
        email='ws2@stroban.id',
        full_name='WS2 User',
        password_hash='fakehash',
        password_salt='fakesalt',
        workspace_id='ws_2',
        role='owner',
        is_active=True
    )
    db.add(user_ws2)
    db.commit()
    db.close()

    yield
    Base.metadata.drop_all(bind=engine)

def get_auth_headers(user_id='user_123', workspace_id='ws_123'):
    token = create_session_token(user_id, workspace_id, 'owner')
    return {'Authorization': f'Bearer {token}'}

def test_diagnostics_run_and_flow():
    headers = get_auth_headers(user_id='user_123', workspace_id='ws_123')
    res = client.post('/api/v1/diagnostics/run', json={
        'platform_aktif': 'Keduanya',
        'target_roas': 3.5,
        'batas_hero_sku': 10,
        'notes': 'Stok SKU-HERO-01 ATP 0, cancel rate tinggi'
    }, headers=headers)
    
    assert res.status_code == 200, res.text
    data = res.json()
    assert 'run_id' in data
    assert data['workspace_id'] == 'ws_123'
    assert 'overall_health_score' in data
    assert 'specialist_outputs' in data
    assert 'inventory_atp_guard_agent' in data['specialist_outputs']
    
    assert len(data['conflicts_resolved']) > 0

    run_id = data['run_id']

    res_get = client.get(f'/api/v1/diagnostics/{run_id}', headers=headers)
    assert res_get.status_code == 200
    assert res_get.json()['run_id'] == run_id

    action_item = {
        'title': '[P0] Tahan Iklan & Restock Hero SKU',
        'description': 'Test action',
        'sku': 'SKU-HERO-01',
        'impact': 'Save money',
        'action_type': 'pause_campaign',
        'payload': {'sku': 'SKU-HERO-01'}
    }
    res_approval = client.post(f'/api/v1/diagnostics/{run_id}/queue-approval', json=action_item, headers=headers)
    assert res_approval.status_code == 200
    app_data = res_approval.json()
    assert app_data['status'] == 'success'
    assert 'approval_id' in app_data

def test_tenant_isolation_diagnostics():
    headers_ws1 = get_auth_headers(user_id='user_ws1', workspace_id='ws_1')
    headers_ws2 = get_auth_headers(user_id='user_ws2', workspace_id='ws_2')

    res = client.post('/api/v1/diagnostics/run', json={
        'platform_aktif': 'Shopee',
        'target_roas': 3.0,
        'batas_hero_sku': 5
    }, headers=headers_ws1)
    assert res.status_code == 200, res.text
    run_id = res.json()['run_id']

    res_forbidden = client.get(f'/api/v1/diagnostics/{run_id}', headers=headers_ws2)
    assert res_forbidden.status_code == 403
