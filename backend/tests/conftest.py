import pytest
import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Kunci enkripsi token KHUSUS TEST: app.utils kini menolak kunci kosong/
# invalid (tidak ada fallback acak), jadi test menyuplai kunci Fernet
# deterministik sendiri SEBELUM modul app apa pun diimpor. Setelan shell/CI
# tetap menang (setdefault); nilai ini bukan kredensial produksi — jangan
# pernah dipakai di luar test. Token dummy di bawah adalah ciphertext
# contoh untuk seed, bukan hasil encrypt_token apa pun.
from cryptography.fernet import Fernet
import os
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())

from app.database import Base
from app.models import Workspace, MarketplaceStore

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
