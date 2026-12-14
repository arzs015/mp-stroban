import pytest
import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
from backend.app.models import Workspace, MarketplaceStore

# SQLite in-memory database with StaticPool for test isolation
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"

@pytest.fixture(scope="session")
def engine():
    eng = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=__import__('sqlalchemy.pool', fromlist=['StaticPool']).StaticPool
    )
    Base.metadata.create_all(bind=eng)
    return eng

@pytest.fixture(scope="function")
def db_session(engine):
    connection = engine.connect()
    transaction = connection.begin()
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=connection)
    session = SessionLocal()

    # Seed initial test workspace & store for tenant tests
    ws = Workspace(name="Default QA Workspace")
    session.add(ws)
    session.commit()
    session.refresh(ws)

    store = MarketplaceStore(
        workspace_id=ws.id,
        platform="shopee",
        store_name="Default QA Store",
        encrypted_access_token="gAAAAA_mock_encrypted_token_abc",
        encrypted_refresh_token="gAAAAA_mock_encrypted_refresh_xyz",
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=1)
    )
    session.add(store)
    session.commit()
    session.refresh(store)

    yield session

    session.close()
    transaction.rollback()
    connection.close()
