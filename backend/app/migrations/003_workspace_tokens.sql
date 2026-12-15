-- Migration 003: hash bearer token per workspace untuk MCP server (S5-01).
-- Idempoten: tabel/indeks dibuat hanya bila belum ada.
-- Kolom token_hash menyimpan SHA-256(token mentah) hex 64 karakter;
-- token mentah TIDAK PERNAH disimpan di database.
CREATE TABLE IF NOT EXISTS workspace_tokens (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL DEFAULT 'Default Workspace Token',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_workspace_tokens_hash ON workspace_tokens (token_hash);
