import hmac
import secrets
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
import os
from .database import SessionLocal
from .seed import ensure_reviewer_demo_workspace, ensure_primary_workspace

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login")
def login(req: LoginRequest):
    """Endpoint login yang mengutamakan akun Owner, lalu Reviewer (demo).
    
    Urutan pemeriksaan:
    1. Owner: cek OWNER_LOGIN_EMAIL (case-insensitive email, exact password match via hmac.compare_digest).
       Jika cocok → pastikan workspace utama/produksi (bukan 'Stroban Demo Workspace') tersedia
       via ensure_primary_workspace(db), lalu kembalikan role: 'owner'.
    2. Reviewer: cek DEMO_LOGIN_EMAIL & DEMO_LOGIN_PASSWORD seperti sekarang.
       Kembalikan role: 'reviewer' dan workspace_id 'Stroban Demo Workspace'.
    3. Jika keduanya tidak cocok → kembalikan HTTP 401.
    """
    # Daftar kredensial environment
    owner_email = os.getenv("OWNER_LOGIN_EMAIL", "")
    owner_password = os.getenv("OWNER_LOGIN_PASSWORD", "")
    demo_email = os.getenv("DEMO_LOGIN_EMAIL", "reviewer@stroban.app")
    demo_password = os.getenv("DEMO_LOGIN_PASSWORD", "reviewer123")

    # 1. Cek Owner terlebih dulu
    # Email: case-insensitive strip, Password: exact match via hmac.compare_digest
    owner_email_matches = hmac.compare_digest(req.email.strip().lower(), owner_email.strip().lower()) if owner_email else False
    owner_password_matches = hmac.compare_digest(req.password, owner_password) if owner_password else False

    if owner_email_matches and owner_password_matches:
        db = SessionLocal()
        try:
            primary_ws_id = ensure_primary_workspace(db)
        finally:
            db.close()

        session_token = f"stroban_sess_{secrets.token_hex(32)}"

        return {
            "ok": True,
            "email": req.email.strip(),
            "role": "owner",
            "workspace_id": primary_ws_id,
            "token": session_token
        }

    # 2. Cek Reviewer (demo)
    email_matches = hmac.compare_digest(req.email.strip().lower(), demo_email.strip().lower())
    password_matches = hmac.compare_digest(req.password, demo_password)

    if email_matches and password_matches:
        db = SessionLocal()
        try:
            demo_ws_id = ensure_reviewer_demo_workspace(db)
        finally:
            db.close()

        session_token = f"stroban_sess_{secrets.token_hex(32)}"

        return {
            "ok": True,
            "email": req.email.strip(),
            "role": "reviewer",
            "workspace_id": demo_ws_id,
            "token": session_token
        }

    # 3. Keduanya tidak cocok → 401
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password"
    )

