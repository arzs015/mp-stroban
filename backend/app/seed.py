import os
import uuid
from datetime import datetime, timezone, date
from decimal import Decimal
from sqlalchemy.orm import Session
from .database import SessionLocal, engine, Base
from .models import (
    Workspace, MarketplaceStore, ProductSKU, Order, OrderItem,
    ReturnRefund, SettlementFeeLine, AdCampaignDaily, AffiliateCommission,
    ApprovalAction, AuditLog
)
from .utils import encrypt_token

def seed_database():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # Check if already seeded
        existing_ws = db.query(Workspace).filter(Workspace.name == "Demo Multi-Store Workspace").first()
        if existing_ws:
            print("Database already seeded.")
            return

        print("Seeding demo data for Shopee & TikTok Shop...")
        ws = Workspace(name="Demo Multi-Store Workspace")
        db.add(ws)
        db.flush()

        # Shopee Store
        shopee_store = MarketplaceStore(
            workspace_id=ws.id,
            platform="shopee",
            store_name="Stroban Official Shopee",
            encrypted_access_token=encrypt_token("shopee_mock_access_token_xyz"),
            encrypted_refresh_token=encrypt_token("shopee_mock_refresh_token_xyz"),
            token_expires_at=datetime.now(timezone.utc),
            is_active=True
        )
        db.add(shopee_store)

        # TikTok Shop Store
        tiktok_store = MarketplaceStore(
            workspace_id=ws.id,
            platform="tiktok",
            store_name="Stroban TikTok Shop",
            encrypted_access_token=encrypt_token("tiktok_mock_access_token_xyz"),
            encrypted_refresh_token=encrypt_token("tiktok_mock_refresh_token_xyz"),
            token_expires_at=datetime.now(timezone.utc),
            is_active=True
        )
        db.add(tiktok_store)
        db.flush()

        # SKUs for Shopee
        sku_shopee_1 = ProductSKU(
            store_id=shopee_store.id,
            sku_code="STR-SHP-01",
            product_name="Stroban Premium Hoodie Black",
            cogs=Decimal("120000.00"),
            current_price=Decimal("250000.00"),
            current_stock=150
        )
        sku_shopee_2 = ProductSKU(
            store_id=shopee_store.id,
            sku_code="STR-SHP-02",
            product_name="Stroban Oversized T-Shirt White",
            cogs=Decimal("50000.00"),
            current_price=Decimal("120000.00"),
            current_stock=300
        )
        db.add_all([sku_shopee_1, sku_shopee_2])

        # SKUs for TikTok
        sku_tiktok_1 = ProductSKU(
            store_id=tiktok_store.id,
            sku_code="STR-TT-01",
            product_name="Stroban Canvas Tote Bag",
            cogs=Decimal("35000.00"),
            current_price=Decimal("89000.00"),
            current_stock=500
        )
        db.add(sku_tiktok_1)
        db.flush()

        # Orders & Items for Shopee
        order_shp_1 = Order(
            store_id=shopee_store.id,
            order_sn="SHP202612140001",
            buyer_username="buyer_joko_99",
            order_status="COMPLETED",
            total_amount=Decimal("250000.00"),
            shipping_fee=Decimal("15000.00"),
            currency="IDR",
            timezone="Asia/Jakarta",
            occurred_at=datetime.now(timezone.utc)
        )
        db.add(order_shp_1)
        db.flush()

        item_shp_1 = OrderItem(
            order_id=order_shp_1.id,
            sku_id=sku_shopee_1.id,
            quantity=1,
            unit_price=Decimal("250000.00"),
            commission_fee=Decimal("12500.00"),
            service_fee=Decimal("2500.00"),
            affiliate_commission=Decimal("10000.00")
        )
        db.add(item_shp_1)

        # Ad campaign for Shopee
        ad_shp = AdCampaignDaily(
            store_id=shopee_store.id,
            campaign_name="Shopee Flash Sale Hoodie",
            spend=Decimal("50000.00"),
            impressions=5000,
            clicks=250,
            conversions=10,
            gmv=Decimal("2500000.00"),
            report_date=date.today()
        )
        db.add(ad_shp)

        # TikTok Order & Item
        order_tt_1 = Order(
            store_id=tiktok_store.id,
            order_sn="TT202612140001",
            buyer_username="siti_tiktok_livestream",
            order_status="COMPLETED",
            total_amount=Decimal("89000.00"),
            shipping_fee=Decimal("10000.00"),
            currency="IDR",
            timezone="Asia/Jakarta",
            occurred_at=datetime.now(timezone.utc)
        )
        db.add(order_tt_1)
        db.flush()

        item_tt_1 = OrderItem(
            order_id=order_tt_1.id,
            sku_id=sku_tiktok_1.id,
            quantity=1,
            unit_price=Decimal("89000.00"),
            commission_fee=Decimal("4450.00"),
            service_fee=Decimal("1000.00"),
            affiliate_commission=Decimal("5000.00")
        )
        db.add(item_tt_1)

        ad_tt = AdCampaignDaily(
            store_id=tiktok_store.id,
            campaign_name="TikTok GMV Max Tote Bag",
            spend=Decimal("20000.00"),
            impressions=2000,
            clicks=120,
            conversions=5,
            gmv=Decimal("445000.00"),
            report_date=date.today()
        )
        db.add(ad_tt)

        db.commit()
        print("Seeding completed successfully.")
    except Exception as e:
        db.rollback()
        print(f"Error seeding database: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    seed_database()
