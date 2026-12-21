import hashlib
import hmac
import secrets
import uuid
from sqlalchemy import (
    Column,
    String,
    DateTime,
    Numeric,
    Integer,
    Boolean,
    Text,
    ForeignKey,
    Date,
    UniqueConstraint,
    JSON,
    CheckConstraint,
)
from sqlalchemy.orm import declarative_base
from sqlalchemy.sql import func
from .database import Base

# Cross-dialect UUID (compatible with both PostgreSQL and SQLite for tests)
PGUUID = String(36)

# --- Helpers autentikasi password (hashlib.scrypt bawaan Python, tanpa dependency C tambahan) ---
def hash_password(password: str) -> tuple[str, str]:
    """Hash plaintext password menggunakan hashlib.scrypt + random salt.

    Mengembalikan (hash_hex, salt_hex). Tidak memerlukan library kripto eksternal.
    """
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return key.hex(), salt.hex()


def verify_password(password: str, hash_hex: str, salt_hex: str) -> bool:
    """Verifikasi plaintext password terhadap hash scrypt dengan perbandingan constant-time."""
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return hmac.compare_digest(key.hex(), hash_hex)


class User(Base):
    """Akun pengguna untuk RBAC per workspace. Semua aksi user diisolasi per workspace_id."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('owner','admin','finance','staff','reviewer')", name="chk_user_role"),
    )

    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(PGUUID, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(128), nullable=False)
    password_salt = Column(String(64), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())

    @staticmethod
    def normalize_email(email: str) -> str:
        """Simpan email selalu lowercase dan di-trim."""
        return email.strip().lower()


class WorkspaceToken(Base):
    """Hash SHA-256 bearer token per workspace untuk MCP (S5-01).

    Token mentah TIDAK PERNAH disimpan; hanya digest hex yang dicocokkan
    dengan header Authorization saat verifikasi. Pemilik token mentah adalah
    pengguna workspace (diberikan sekali saat provisioning di luar repo ini).
    """

    __tablename__ = "workspace_tokens"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(PGUUID, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), unique=True, nullable=False)
    name = Column(String(255), nullable=False, default="Default Workspace Token")
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())


class Workspace(Base):
    __tablename__ = "workspaces"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())
    updated_at = Column(DateTime(timezone=True), server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class MarketplaceStore(Base):
    __tablename__ = "marketplace_stores"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(PGUUID, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(50), nullable=False)
    store_name = Column(String(255), nullable=False)
    shop_id = Column(Integer, nullable=True)
    encrypted_access_token = Column(Text, nullable=False)
    encrypted_refresh_token = Column(Text, nullable=False)
    token_expires_at = Column(DateTime(timezone=True), nullable=False)
    last_sync_at = Column(DateTime(timezone=True), nullable=True, default=None)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())
    updated_at = Column(DateTime(timezone=True), server_default=func.current_timestamp(), onupdate=func.current_timestamp())


class ProductSKU(Base):
    __tablename__ = "products_sku"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    sku_code = Column(String(100), nullable=False)
    product_name = Column(String(255), nullable=False)
    cogs = Column(Numeric(18,2), nullable=False, default=0.00)
    current_price = Column(Numeric(18,2), nullable=False, default=0.00)
    current_stock = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())
    updated_at = Column(DateTime(timezone=True), server_default=func.current_timestamp(), onupdate=func.current_timestamp())
    __table_args__ = (UniqueConstraint('store_id', 'sku_code'),)


class Order(Base):
    __tablename__ = "orders"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_sn = Column(String(100), nullable=False)
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    buyer_username = Column(String(100))
    order_status = Column(String(50), nullable=False)
    total_amount = Column(Numeric(18,2), nullable=False, default=0.00)
    shipping_fee = Column(Numeric(18,2), nullable=False, default=0.00)
    currency = Column(String(10), nullable=False, default='IDR')
    timezone = Column(String(50), nullable=False, default='Asia/Jakarta')
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())
    __table_args__ = (UniqueConstraint('store_id', 'order_sn'),)

class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(PGUUID, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    sku_id = Column(PGUUID, ForeignKey("products_sku.id", ondelete="SET NULL"))
    quantity = Column(Integer, nullable=False, default=1)
    unit_price = Column(Numeric(18,2), nullable=False, default=0.00)
    commission_fee = Column(Numeric(18,2), nullable=False, default=0.00)
    service_fee = Column(Numeric(18,2), nullable=False, default=0.00)
    affiliate_commission = Column(Numeric(18,2), nullable=False, default=0.00)


class ReturnRefund(Base):
    __tablename__ = "returns_refunds"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(PGUUID, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    refund_amount = Column(Numeric(18,2), nullable=False, default=0.00)
    reason = Column(Text)
    status = Column(String(50), nullable=False)
    occurred_at = Column(DateTime(timezone=True), nullable=False)

class SettlementFeeLine(Base):
    __tablename__ = "settlement_fee_lines"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    order_sn = Column(String(100), nullable=False)
    fee_type = Column(String(100), nullable=False)
    amount = Column(Numeric(18,2), nullable=False, default=0.00)
    occurred_at = Column(DateTime(timezone=True), nullable=False)

class AdCampaignDaily(Base):
    __tablename__ = "ad_campaigns_daily"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    campaign_name = Column(String(255), nullable=False)
    spend = Column(Numeric(18,2), nullable=False, default=0.00)
    impressions = Column(Integer, nullable=False, default=0)
    clicks = Column(Integer, nullable=False, default=0)
    conversions = Column(Integer, nullable=False, default=0)
    gmv = Column(Numeric(18,2), nullable=False, default=0.00)
    report_date = Column(Date, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())

class AffiliateCommission(Base):
    __tablename__ = "affiliate_commissions"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    order_sn = Column(String(100), nullable=False)
    commission_amount = Column(Numeric(18,2), nullable=False, default=0.00)
    occurred_at = Column(DateTime(timezone=True), nullable=False)

class ApprovalAction(Base):
    __tablename__ = "approval_actions"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(PGUUID, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    store_id = Column(PGUUID, ForeignKey("marketplace_stores.id", ondelete="CASCADE"), nullable=False)
    action_type = Column(String(100), nullable=False)
    payload_before = Column(JSON, nullable=False)
    payload_after = Column(JSON, nullable=False)
    status = Column(String(50), nullable=False, default='pending_approval')
    idempotency_key = Column(String(255), unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())
    executed_at = Column(DateTime(timezone=True))

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(PGUUID, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(PGUUID, ForeignKey("workspaces.id", ondelete="SET NULL"))
    action = Column(String(255), nullable=False)
    request_payload = Column(JSON)
    response_payload = Column(JSON)
    status_code = Column(Integer)
    created_at = Column(DateTime(timezone=True), server_default=func.current_timestamp())

# Indexes
from sqlalchemy import Index
Index('idx_orders_workspace_store_date', Order.store_id, Order.occurred_at)
Index('idx_products_sku_store_code', ProductSKU.store_id, ProductSKU.sku_code)
Index('idx_approval_status', ApprovalAction.status)

