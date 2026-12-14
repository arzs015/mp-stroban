-- Migration 001: Initial Core Schema for Multi-Tenant Shopee & TikTok Shop
-- Precision: NUMERIC(18,2) for all financial values, encrypted OAuth tokens, and approval workflow.

CREATE TABLE IF NOT EXISTS workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS marketplace_stores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    platform VARCHAR(50) NOT NULL, -- 'shopee' or 'tiktok'
    store_name VARCHAR(255) NOT NULL,
    encrypted_access_token TEXT NOT NULL,
    encrypted_refresh_token TEXT NOT NULL,
    token_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS products_sku (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    sku_code VARCHAR(100) NOT NULL,
    product_name VARCHAR(255) NOT NULL,
    cogs NUMERIC(18,2) NOT NULL DEFAULT 0.00, -- HPP
    current_price NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    current_stock INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(store_id, sku_code)
);

CREATE TABLE IF NOT EXISTS orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    order_sn VARCHAR(100) UNIQUE NOT NULL,
    buyer_username VARCHAR(100),
    order_status VARCHAR(50) NOT NULL,
    total_amount NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    shipping_fee NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    currency VARCHAR(10) DEFAULT 'IDR',
    timezone VARCHAR(50) DEFAULT 'Asia/Jakarta',
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS order_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    sku_id UUID REFERENCES products_sku(id) ON DELETE SET NULL,
    quantity INT NOT NULL DEFAULT 1,
    unit_price NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    commission_fee NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    service_fee NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    affiliate_commission NUMERIC(18,2) NOT NULL DEFAULT 0.00
);

CREATE TABLE IF NOT EXISTS returns_refunds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    refund_amount NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    reason TEXT,
    status VARCHAR(50) NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS settlement_fee_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    order_sn VARCHAR(100) NOT NULL,
    fee_type VARCHAR(100) NOT NULL,
    amount NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS ad_campaigns_daily (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    campaign_name VARCHAR(255) NOT NULL,
    spend NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    impressions INT DEFAULT 0,
    clicks INT DEFAULT 0,
    conversions INT DEFAULT 0,
    gmv NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    report_date DATE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS affiliate_commissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    order_sn VARCHAR(100) NOT NULL,
    commission_amount NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS approval_actions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    store_id UUID NOT NULL REFERENCES marketplace_stores(id) ON DELETE CASCADE,
    action_type VARCHAR(100) NOT NULL, -- 'update_price', 'update_stock', 'update_ad_budget'
    payload_before JSONB NOT NULL,
    payload_after JSONB NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'pending_approval', -- 'pending_approval', 'approved', 'rejected', 'executed'
    idempotency_key VARCHAR(255) UNIQUE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    executed_at TIMESTAMP WITH TIME ZONE
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID REFERENCES workspaces(id) ON DELETE SET NULL,
    action VARCHAR(255) NOT NULL,
    request_payload JSONB,
    response_payload JSONB,
    status_code INT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for performance and quick SKU profit queries
CREATE INDEX IF NOT EXISTS idx_orders_workspace_store_date ON orders(store_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_products_sku_store_code ON products_sku(store_id, sku_code);
CREATE INDEX IF NOT EXISTS idx_approval_status ON approval_actions(status);
