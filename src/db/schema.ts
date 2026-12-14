import { pgTable, uuid, varchar, text, numeric, timestamp, jsonb, index } from 'drizzle-orm/pg-core';

// 1. Workspaces (Tenant)
export const workspaces = pgTable('workspaces', {
  id: uuid('id').primaryKey().defaultRandom(),
  name: varchar('name', { length: 255 }).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

// 2. Marketplace Stores (Shopee & TikTok Shop OAuth + Encrypted Tokens)
export const marketplaceStores = pgTable('marketplace_stores', {
  id: uuid('id').primaryKey().defaultRandom(),
  workspaceId: uuid('workspace_id').references(() => workspaces.id, { onDelete: 'cascade' }).notNull(),
  platform: varchar('platform', { length: 50 }).notNull(), // 'shopee' | 'tiktok'
  storeName: varchar('store_name', { length: 255 }).notNull(),
  storeExternalId: varchar('store_external_id', { length: 255 }).notNull(),
  accessTokenEncrypted: text('access_token_encrypted').notNull(),
  refreshTokenEncrypted: text('refresh_token_encrypted').notNull(),
  tokenExpiresAt: timestamp('token_expires_at').notNull(),
  isActive: varchar('is_active', { length: 20 }).default('active').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
}, (table) => {
  return {
    workspaceStoreIdx: index('workspace_store_idx').on(table.workspaceId, table.platform),
  };
});

// 3. Products SKU (Precision Financials NUMERIC)
export const productsSku = pgTable('products_sku', {
  id: uuid('id').primaryKey().defaultRandom(),
  storeId: uuid('store_id').references(() => marketplaceStores.id, { onDelete: 'cascade' }).notNull(),
  skuCode: varchar('sku_code', { length: 100 }).notNull(),
  productName: varchar('product_name', { length: 500 }).notNull(),
  price: numeric('price', { precision: 18, scale: 2 }).notNull(),
  cogs: numeric('cogs', { precision: 18, scale: 2 }).notNull(), // HPP
  stock: varchar('stock', { length: 50 }).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
}, (table) => {
  return {
    storeSkuIdx: index('store_sku_idx').on(table.storeId, table.skuCode),
  };
});

// 4. Approval Actions (Mandatory approval gate for write operations)
export const approvalActions = pgTable('approval_actions', {
  id: uuid('id').primaryKey().defaultRandom(),
  workspaceId: uuid('workspace_id').references(() => workspaces.id, { onDelete: 'cascade' }).notNull(),
  storeId: uuid('store_id').references(() => marketplaceStores.id, { onDelete: 'cascade' }).notNull(),
  actionType: varchar('action_type', { length: 100 }).notNull(), // 'update_price' | 'update_stock' | 'update_ads_budget' | 'pause_ads'
  targetId: varchar('target_id', { length: 255 }).notNull(), // SKU ID or Campaign ID
  payloadBefore: jsonb('payload_before').notNull(),
  payloadAfter: jsonb('payload_after').notNull(),
  status: varchar('status', { length: 50 }).default('pending_approval').notNull(), // 'pending_approval' | 'approved' | 'rejected' | 'executed'
  idempotencyKey: varchar('idempotency_key', { length: 255 }).unique().notNull(),
  requestedBy: varchar('requested_by', { length: 255 }).notNull(),
  approvedBy: varchar('approved_by', { length: 255 }),
  expiresAt: timestamp('expires_at').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
}, (table) => {
  return {
    workspaceStatusIdx: index('workspace_status_idx').on(table.workspaceId, table.status),
  };
});

