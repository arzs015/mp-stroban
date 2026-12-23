import os
import uuid
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal
from sqlalchemy.orm import Session
from .database import SessionLocal, engine, Base
from .models import (
    Workspace, MarketplaceStore, ProductSKU, Order, OrderItem,
    ReturnRefund, SettlementFeeLine, AdCampaignDaily, AffiliateCommission,
    ApprovalAction, AuditLog, User, hash_password
)
from .utils import encrypt_token

def ensure_reviewer_demo_workspace(db: Session) -> str:
    """Membuat atau memastikan keberadaan 1 workspace terpisah khusus reviewer
    ('Stroban Demo Workspace') dengan data fiktif/dummy yang aman.
    Mengembalikan workspace_id (string UUID).
    """
    ws_name = "Stroban Demo Workspace"
    ws = db.query(Workspace).filter(Workspace.name == ws_name).first()
    if ws:
        return str(ws.id)

    print("Creating Stroban Demo Workspace for reviewer...")
    ws = Workspace(name=ws_name)
    db.add(ws)
    db.flush()

    shopee_demo = MarketplaceStore(
        workspace_id=ws.id, platform="shopee", store_name="Stroban Demo Shopee",
        shop_id=888881, encrypted_access_token=encrypt_token("demo_shp_acc"),
        encrypted_refresh_token=encrypt_token("demo_shp_ref"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=30), is_active=True
    )
    tiktok_demo = MarketplaceStore(
        workspace_id=ws.id, platform="tiktok", store_name="Stroban Demo TikTok",
        shop_id=888882, encrypted_access_token=encrypt_token("demo_tt_acc"),
        encrypted_refresh_token=encrypt_token("demo_tt_ref"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(days=30), is_active=True
    )
    db.add_all([shopee_demo, tiktok_demo])
    db.flush()

    sku_shp_1 = ProductSKU(
        store_id=shopee_demo.id, sku_code="DEMO-SHP-01", product_name="Demo Hoodie",
        cogs=Decimal("95000.00"), current_price=Decimal("220000.00"), current_stock=120
    )
    sku_shp_2 = ProductSKU(
        store_id=shopee_demo.id, sku_code="DEMO-SHP-02", product_name="Demo T-Shirt",
        cogs=Decimal("40000.00"), current_price=Decimal("99000.00"), current_stock=250
    )
    sku_tt_1 = ProductSKU(
        store_id=tiktok_demo.id, sku_code="DEMO-TT-01", product_name="Demo Tote",
        cogs=Decimal("28000.00"), current_price=Decimal("79000.00"), current_stock=400
    )
    db.add_all([sku_shp_1, sku_shp_2, sku_tt_1])
    db.flush()

    now = datetime.now(timezone.utc)
    for i in range(1, 15):
        order = Order(
            store_id=shopee_demo.id, order_sn=f"DEMOSHP{i:04d}", buyer_username=f"buyer_{i}",
            order_status="COMPLETED" if i != 5 else "CANCELLED",
            total_amount=Decimal("220000.00"), shipping_fee=Decimal("15000.00"),
            currency="IDR", timezone="Asia/Jakarta", occurred_at=now - timedelta(days=i)
        )
        db.add(order)
        db.flush()
        db.add(OrderItem(
            order_id=order.id, sku_id=sku_shp_1.id, quantity=1, unit_price=Decimal("220000.00"),
            commission_fee=Decimal("11000.00"), service_fee=Decimal("1000.00"), affiliate_commission=Decimal("8800.00")
        ))
        if i == 3:
            db.add(ReturnRefund(
                order_id=order.id, refund_amount=Decimal("220000.00"), reason="Wrong size",
                status="APPROVED", occurred_at=now - timedelta(days=2)
            ))

    for i in range(1, 8):
        order = Order(
            store_id=tiktok_demo.id, order_sn=f"DEMOTT{i:04d}", buyer_username=f"tt_buyer_{i}",
            order_status="COMPLETED", total_amount=Decimal("79000.00"), shipping_fee=Decimal("10000.00"),
            currency="IDR", timezone="Asia/Jakarta", occurred_at=now - timedelta(days=i)
        )
        db.add(order)
        db.flush()
        db.add(OrderItem(
            order_id=order.id, sku_id=sku_tt_1.id, quantity=1, unit_price=Decimal("79000.00"),
            commission_fee=Decimal("3950.00"), service_fee=Decimal("1000.00"), affiliate_commission=Decimal("3950.00")
        ))

    db.add(AdCampaignDaily(
        store_id=shopee_demo.id, campaign_name="Demo Ad Shopee", spend=Decimal("50000.00"),
        impressions=5000, clicks=250, conversions=10, gmv=Decimal("2200000.00"), report_date=date.today()
    ))
    db.add(ApprovalAction(
        workspace_id=ws.id, store_id=shopee_demo.id, action_type="update_price",
        payload_before={"sku_code": "DEMO-SHP-01", "price": 220000.00},
        payload_after={"sku_code": "DEMO-SHP-01", "price": 230000.00},
        status="pending_approval", idempotency_key="demo_approval_key_1"
    ))
    db.commit()
    print("Stroban Demo Workspace created successfully.")
    return str(ws.id)

def cleanup_real_stores_from_demo_workspace(db: Session) -> None:
    """Helper/fungsi cleanup satu kali yang aman & idempoten:
    1. Menemukan workspace milik Demo ('Stroban Demo Workspace') dan workspace milik Owner.
    2. Pindahkan toko real (yang BUKAN demo/dummy) dari 'Stroban Demo Workspace' ke workspace Owner.
    3. Skip semua toko yang memiliki store_code / external_shop_id berawalan 'DEMO-' (case-insensitive)
       ATAU nama mengandung "demo" (case-insensitive), selain nama 'Stroban Demo Shopee' / 'Stroban Demo TikTok'.
    4. Jika ada toko dummy yang sebelumnya terlanjur ikut pindah ke workspace Owner, kembalikan ke 'Stroban Demo Workspace'.
    """
    demo_ws = db.query(Workspace).filter(Workspace.name == "Stroban Demo Workspace").first()
    if not demo_ws:
        return

    primary_id = ensure_primary_workspace(db)
    owner_ws = db.query(Workspace).filter(Workspace.id == primary_id).first()
    if not owner_ws:
        owner_ws = Workspace(name="Stroban Production Workspace")
        db.add(owner_ws)
        db.flush()

    misplaced_demo_stores = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id != demo_ws.id
    ).all()
    for ds in misplaced_demo_stores:
        name_lower = (ds.store_name or "").lower()
        code_lower = (getattr(ds, "store_code", None) or "").lower()
        ext_id = str(getattr(ds, "external_shop_id", None) or "").lower()
        if (
            name_lower in ["strobandemo shopee", "strobandemo tiktok", "stroban demo shopee", "stroban demo tiktok"]
            or "demo" in name_lower
            or code_lower.startswith("demo-")
            or ext_id.startswith("demo-")
        ):
            ds.workspace_id = demo_ws.id
            db.flush()

    all_demo_ws_stores = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id == demo_ws.id
    ).all()

    real_stores = []
    for store in all_demo_ws_stores:
        s_name = (store.store_name or "").strip()
        s_name_lower = s_name.lower()
        s_code = (getattr(store, "store_code", None) or "").lower()
        s_ext = str(getattr(store, "external_shop_id", None) or "").lower()

        is_official_demo = s_name in ["Stroban Demo Shopee", "Stroban Demo TikTok"]
        has_demo_keyword = "demo" in s_name_lower or s_code.startswith("demo-") or s_ext.startswith("demo-")

        if is_official_demo or has_demo_keyword:
            continue
        else:
            real_stores.append(store)

    if not real_stores:
        return

    print(f"Cleanup: Found {len(real_stores)} real store(s) in Stroban Demo Workspace. Moving to owner workspace ({owner_ws.name})...")
    for store in real_stores:
        store.workspace_id = owner_ws.id

        db.query(Order).filter(Order.store_id == store.id).update({"store_id": store.id}, synchronize_session=False)
        db.query(ProductSKU).filter(ProductSKU.store_id == store.id).update({"store_id": store.id}, synchronize_session=False)
        db.query(AdCampaignDaily).filter(AdCampaignDaily.store_id == store.id).update({"store_id": store.id}, synchronize_session=False)
        db.query(ApprovalAction).filter(
            ApprovalAction.store_id == store.id,
            ApprovalAction.workspace_id == demo_ws.id
        ).update({"workspace_id": owner_ws.id}, synchronize_session=False)

    demo_stores = db.query(MarketplaceStore).filter(
        MarketplaceStore.workspace_id == demo_ws.id
    ).all()
    demo_store_ids = [ds.id for ds in demo_stores]
    if demo_store_ids:
        db.query(ApprovalAction).filter(
            ApprovalAction.store_id.in_(demo_store_ids)
        ).update({"workspace_id": demo_ws.id}, synchronize_session=False)

    db.commit()
    print("Cleanup real stores from demo workspace completed successfully.")

def ensure_primary_workspace(db: Session) -> str:
    """Membuat atau memastikan keberadaan workspace utama/produksi ('Stroban Production Workspace')
    secara deterministik tanpa query .first() acak.
    Mengembalikan workspace_id (string UUID).
    """
    owner_email = os.getenv("OWNER_LOGIN_EMAIL", "").strip().lower()
    if owner_email:
        owner_user = db.query(User).filter(User.email == owner_email).first()
        if owner_user and owner_user.workspace_id:
            demo_ws = db.query(Workspace).filter(Workspace.name == "Stroban Demo Workspace").first()
            if not demo_ws or str(owner_user.workspace_id) != str(demo_ws.id):
                ws_check = db.query(Workspace).filter(Workspace.id == owner_user.workspace_id).first()
                if ws_check and ws_check.name != "Stroban Demo Workspace":
                    return str(ws_check.id)

    for prod_name in ["Stroban Production Workspace", "Demo Multi-Store Workspace"]:
        ws = db.query(Workspace).filter(Workspace.name == prod_name).first()
        if ws:
            return str(ws.id)

    print("Creating Stroban Production Workspace for owner...")
    ws = Workspace(name="Stroban Production Workspace")
    db.add(ws)
    db.commit()
    return str(ws.id)

def ensure_default_users(db: Session) -> None:
    """Seed user default (idempoten) dari environment variabel.

    - DEMO_LOGIN_EMAIL / DEMO_LOGIN_PASSWORD -> user role="reviewer"
      terhubung ke "Stroban Demo Workspace".
    - Jika OWNER_LOGIN_EMAIL & OWNER_LOGIN_PASSWORD diset -> user role="owner"
      terhubung ke workspace produksi ("Stroban Production Workspace", bukan demo).
      Jika user owner saat ini masih terhubung ke "Stroban Demo Workspace", perbarui workspace_id-nya
      ke "Stroban Production Workspace" yang baru tersebut.

    Password asli hanya dibaca dari environment; hanya hash scrypt yang disimpan.
    """
    demo_ws_id = ensure_reviewer_demo_workspace(db)

    demo_email = os.getenv("DEMO_LOGIN_EMAIL", "reviewer@stroban.app").strip().lower()
    demo_password = os.getenv("DEMO_LOGIN_PASSWORD", "reviewer123")

    existing_demo = (
        db.query(User).filter(User.email == demo_email).first()
    )
    if not existing_demo:
        password_hash, password_salt = hash_password(demo_password)
        db.add(
            User(
                workspace_id=demo_ws_id,
                email=demo_email,
                password_hash=password_hash,
                password_salt=password_salt,
                full_name="Demo Reviewer",
                role="reviewer",
                is_active=True,
            )
        )
        db.flush()
    else:
        existing_demo.workspace_id = demo_ws_id
        existing_demo.role = "reviewer"
        existing_demo.is_active = True
        password_hash, password_salt = hash_password(demo_password)
        existing_demo.password_hash = password_hash
        existing_demo.password_salt = password_salt
        db.flush()

    owner_email = os.getenv("OWNER_LOGIN_EMAIL", "").strip().lower()
    owner_password = os.getenv("OWNER_LOGIN_PASSWORD", "").strip()
    if owner_email and owner_password:
        primary_ws_id = ensure_primary_workspace(db)
        
        # Cek apakah user dengan role="owner" atau email owner sudah ada di DB
        existing_owner = (
            db.query(User)
            .filter((User.email == owner_email) | (User.role == "owner"))
            .first()
        )
        if existing_owner:
            owner_ws = db.query(Workspace).filter(Workspace.id == existing_owner.workspace_id).first()
            if str(existing_owner.workspace_id) == str(demo_ws_id) or (owner_ws is not None and owner_ws.name == "Stroban Demo Workspace"):
                existing_owner.workspace_id = primary_ws_id
            existing_owner.email = owner_email
        else:
            password_hash, password_salt = hash_password(owner_password)
            db.add(
                User(
                    workspace_id=primary_ws_id,
                    email=owner_email,
                    password_hash=password_hash,
                    password_salt=password_salt,
                    full_name="Owner",
                    role="owner",
                    is_active=True,
                )
            )
            db.flush()
    db.commit()


def seed_database():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        existing_ws = db.query(Workspace).filter(Workspace.name == "Demo Multi-Store Workspace").first()
        if not existing_ws:
            ws = Workspace(name="Demo Multi-Store Workspace")
            db.add(ws)
            db.flush()
            shopee_store = MarketplaceStore(
                workspace_id=ws.id, platform="shopee", store_name="Stroban Official Shopee",
                encrypted_access_token=encrypt_token("shopee_mock_access_token_xyz"),
                encrypted_refresh_token=encrypt_token("shopee_mock_refresh_token_xyz"),
                token_expires_at=datetime.now(timezone.utc), is_active=True
            )
            db.add(shopee_store)
            db.flush()
            db.commit()

        ensure_reviewer_demo_workspace(db)
        ensure_primary_workspace(db)
        ensure_default_users(db)
        cleanup_real_stores_from_demo_workspace(db)
    except Exception as e:
        db.rollback()
        print(f"Error seeding database: {e}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_database()

