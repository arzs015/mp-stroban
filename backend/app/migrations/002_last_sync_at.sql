-- Migration 002: waktu sinkronisasi baca-saja terakhir per toko.
-- Idempoten (aman diulang): kolom ditambahkan hanya bila belum ada.
-- Dipakai POST /api/v1/stores/{store_id}/sync untuk menandai data segar.
ALTER TABLE marketplace_stores
    ADD COLUMN IF NOT EXISTS last_sync_at TIMESTAMP WITH TIME ZONE;
