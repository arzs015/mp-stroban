import hmac
import secrets
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
import os
from .database import SessionLocal
from .seed import ensure_reviewer_demo_workspace

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login")
def login_reviewer(req: LoginRequest):
    """Endpoint login reviewer sederhana yang mencocokkan kredensial dengan
    DEMO_LOGIN_EMAIL & DEMO_LOGIN_PASSWORD dari environment variables.
    Mengembalikan role 'reviewer' dan workspace_id 'Stroban Demo Workspace'.
    """
    expected_email = os.getenv("DEMO_LOGIN_EMAIL", "reviewer@stroban.app")
    expected_password = os.getenv("DEMO_LOGIN_PASSWORD", "reviewer123")

    email_matches = hmac.compare_digest(req.email.strip().lower(), expected_email.strip().lower())
    password_matches = hmac.compare_digest(req.password, expected_password)

    if not (email_matches and password_matches):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password"
        )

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

