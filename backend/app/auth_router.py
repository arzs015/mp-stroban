from typing import Any
"""Auth: login (tabel users + fallback legacy env), /me, dan manajemen user (RBAC)."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .database import SessionLocal, get_db
from .models import User, hash_password, verify_password
from .seed import ensure_reviewer_demo_workspace, ensure_primary_workspace
from .utils import ENCRYPTION_KEY

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

SESSION_TOKEN_PREFIX = "stroban_sess_"
SESSION_TTL_SECONDS = 8 * 60 * 60  # 8 jam

_SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY", "")
TOKEN_SIGNING_KEY = (
    _SESSION_SECRET_KEY.encode("utf-8")
    if _SESSION_SECRET_KEY
    else ENCRYPTION_KEY.encode("utf-8")
)
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = 4 - len(text) % 4
    if padding != 4:
        text += "=" * padding
    return base64.urlsafe_b64decode(text.encode("ascii"))


def create_session_token(user_id: str, workspace_id: str, role: str) -> str:
    now = int(time.time())
    payload = {
        "user_id": user_id,
        "workspace_id": workspace_id,
        "role": role,
        "iat": now,
        "exp": now + SESSION_TTL_SECONDS,
    }
    payload_b = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = _b64url(payload_b)
    signature = hmac.new(TOKEN_SIGNING_KEY, payload_b, hashlib.sha256).hexdigest()
    sig_b64 = _b64url(signature.encode("ascii"))
    return f"{SESSION_TOKEN_PREFIX}{payload_b64}.{sig_b64}"


def verify_session_token(token: str) -> Optional[dict]:
    if not token or not token.startswith(SESSION_TOKEN_PREFIX):
        return None
    body = token[len(SESSION_TOKEN_PREFIX):]
    if "." not in body:
        return None
    try:
        payload_b64, sig_b64 = body.split(".", 1)
    except ValueError:
        return None
    try:
        payload_b = _b64url_decode(payload_b64)
        sig = _b64url_decode(sig_b64)
    except Exception:
        return None
    expected_sig = hmac.new(TOKEN_SIGNING_KEY, payload_b, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        payload = json.loads(payload_b.decode("utf-8"))
    except Exception:
        return None
    exp = payload.get("exp", 0)
    if exp is not None and int(time.time()) > exp:
        return None
    return payload


def get_current_user(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid Authorization header")
    token = authorization[len("Bearer "):]
    payload = verify_session_token(token)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    user = db.query(User).filter(User.id == payload["user_id"], User.is_active == True).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login", response_model=None)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    """Endpoint login yang memeriksa tabel users terlebih dahulu (email.strip().lower(), is_active == True, verify_password),
    dengan fallback ke environment variables jika tabel users kosong/tidak ditemukan (untuk backward compatibility test_auth.py).
    """
    normalized_email = User.normalize_email(req.email)
    
    # 1. Cek dari tabel users di database
    user = db.query(User).filter(User.email == normalized_email).first()
    if user is not None:
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive"
            )
        if verify_password(req.password, user.password_hash, user.password_salt):
            session_token = create_session_token(str(user.id), str(user.workspace_id), user.role)
            return {
                "ok": True,
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "workspace_id": str(user.workspace_id),
                "token": session_token
            }
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password"
            )

    # 2. Fallback ke environment variables (untuk backward compatibility test_auth.py)
    owner_email = os.getenv("OWNER_LOGIN_EMAIL", "")
    owner_password = os.getenv("OWNER_LOGIN_PASSWORD", "")
    demo_email = os.getenv("DEMO_LOGIN_EMAIL", "reviewer@stroban.app")
    demo_password = os.getenv("DEMO_LOGIN_PASSWORD", "reviewer123")

    owner_email_matches = hmac.compare_digest(normalized_email, owner_email.strip().lower()) if owner_email else False
    owner_password_matches = hmac.compare_digest(req.password, owner_password) if owner_password else False

    if owner_email_matches and owner_password_matches:
        primary_ws_id = ensure_primary_workspace(db)
        session_token = f"stroban_sess_{secrets.token_hex(32)}"
        return {
            "ok": True,
            "email": req.email.strip(),
            "full_name": "Owner",
            "role": "owner",
            "workspace_id": primary_ws_id,
            "token": session_token
        }

    email_matches = hmac.compare_digest(normalized_email, demo_email.strip().lower())
    password_matches = hmac.compare_digest(req.password, demo_password)

    if email_matches and password_matches:
        demo_ws_id = ensure_reviewer_demo_workspace(db)
        session_token = f"stroban_sess_{secrets.token_hex(32)}"
        return {
            "ok": True,
            "email": req.email.strip(),
            "full_name": "Demo Reviewer",
            "role": "reviewer",
            "workspace_id": demo_ws_id,
            "token": session_token
        }

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password"
    )


@router.get("/me")
def get_me_profile(user: User = Depends(get_current_user)) -> Any:
    return {
        "ok": True,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "workspace_id": str(user.workspace_id),
    }

