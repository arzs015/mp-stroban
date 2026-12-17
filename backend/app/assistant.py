import os
import json
import sqlite3
import uuid
from typing import Optional, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter
from backend.app.ai_router import ai_router
from backend.prompts.system_id import SYSTEM_PROMPT_ID
from backend.prompts.system_en import SYSTEM_PROMPT_EN
from backend.prompts.system_zh import SYSTEM_PROMPT_ZH

router = APIRouter(prefix='/api/v1/assistant', tags=['Assistant'])
DB_PATH = r'd:\project\mp-stroban\backend\stroban_dev.db'

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

class ChatRequest(BaseModel):
    workspace_id: str
    store_id: Optional[str] = None
    message: str
    locale: str = 'id'

def fetch_store_context(workspace_id: str, store_id: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db()
    cursor = conn.cursor()
    if store_id:
        cursor.execute('SELECT id, store_name, platform AS marketplace, \'IDR\' as currency, \'Asia/Jakarta\' as timezone FROM marketplace_stores WHERE workspace_id = ? AND id = ?', (workspace_id, store_id))
    else:
        cursor.execute('SELECT id, store_name, platform AS marketplace, \'IDR\' as currency, \'Asia/Jakarta\' as timezone FROM marketplace_stores WHERE workspace_id = ?', (workspace_id,))
    stores = [dict(row) for row in cursor.fetchall()]
    store_ids = [s['id'] for s in stores]
    products = []
    if store_ids:
        placeholders = ','.join(['?'] * len(store_ids))
        cursor.execute(f'SELECT sku_code AS sku, product_name AS name, current_price AS price, cogs, current_stock AS stock FROM products_sku WHERE store_id IN ({placeholders}) LIMIT 20', store_ids)
        products = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {'connected_stores': stores, 'sample_products_sku': products}

def create_approval_action_record(workspace_id: str, store_id: Optional[str], action_type: str, payload: dict) -> str:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS approval_actions (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, store_id TEXT, action_type TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT \'pending_approval\', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);')
    action_id = str(uuid.uuid4())
    cursor.execute('INSERT INTO approval_actions (id, workspace_id, store_id, action_type, payload, status) VALUES (?, ?, ?, ?, ?, ?)', (action_id, workspace_id, store_id, action_type, json.dumps(payload), 'pending_approval'))
    conn.commit()
    conn.close()
    return action_id

@router.post('/chat')
def assistant_chat(req: ChatRequest):
    system_prompt = SYSTEM_PROMPT_EN if req.locale == 'en' else (SYSTEM_PROMPT_ZH if req.locale == 'zh' else SYSTEM_PROMPT_ID)
    context_data = fetch_store_context(req.workspace_id, req.store_id)
    full_user_message = f'Context Data:\n{json.dumps(context_data, indent=2)}\n\nUser Message: {req.message}'
    ai_raw_response = ai_router.chat_completion(system_prompt, full_user_message)
    try:
        cleaned = ai_raw_response.strip()
        if cleaned.startswith('`json'): cleaned = cleaned[7:]
        if cleaned.endswith('`'): cleaned = cleaned[:-3]
        parsed = json.loads(cleaned.strip())
    except Exception:
        parsed = {'reply': ai_raw_response, 'detected_action': None}
    detected_action = parsed.get('detected_action')
    status = 'success'
    if detected_action and isinstance(detected_action, dict):
        action_type = detected_action.get('action_type')
        if action_type:
            action_store_id = detected_action.get('store_id') or req.store_id
            payload = detected_action.get('payload', {})
            approval_id = create_approval_action_record(req.workspace_id, action_store_id, action_type, payload)
            status = 'pending_approval'
            detected_action['approval_id'] = approval_id
    return {'reply': parsed.get('reply'), 'detected_action': detected_action, 'status': status}
