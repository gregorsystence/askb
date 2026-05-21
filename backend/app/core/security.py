"""Password hashing and JWT helpers."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import jwt
from passlib.context import CryptContext

from app.core.config import get_settings


settings = get_settings()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

JWT_ALGORITHM = "HS256"

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except (ValueError, TypeError):
        return False


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def create_access_token(user_id: UUID | str, email: str, role: str) -> tuple[str, datetime]:
    expires_at = _now() + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "typ": TOKEN_TYPE_ACCESS,
        "iat": int(_now().timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    token = jwt.encode(payload, settings.app_secret_key, algorithm=JWT_ALGORITHM)
    return token, expires_at


def create_refresh_token(user_id: UUID | str, email: str, role: str) -> tuple[str, str, datetime]:
    """Returns (token, jti, expires_at)."""
    jti = secrets.token_urlsafe(24)
    ttl_minutes = getattr(settings, "refresh_token_ttl_minutes", None)
    if ttl_minutes and int(ttl_minutes) > 0:
        expires_at = _now() + timedelta(minutes=int(ttl_minutes))
    else:
        expires_at = _now() + timedelta(days=settings.refresh_token_ttl_days)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "typ": TOKEN_TYPE_REFRESH,
        "iat": int(_now().timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": jti,
    }
    token = jwt.encode(payload, settings.app_secret_key, algorithm=JWT_ALGORITHM)
    return token, jti, expires_at


def decode_token(token: str) -> dict[str, Any]:
    """Decode a JWT. Raises jwt.PyJWTError on failure."""
    return jwt.decode(token, settings.app_secret_key, algorithms=[JWT_ALGORITHM])
