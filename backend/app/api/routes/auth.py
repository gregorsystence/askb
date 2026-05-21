"""Authentication endpoints: login, refresh, logout, me."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPair,
)
from app.schemas.user import UserPublic


settings = get_settings()

router = APIRouter(prefix="/auth", tags=["auth"])


INVALID_CREDS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _build_token_pair(db: Session, user: User, *, session_started_at: datetime | None = None) -> TokenPair:
    access_token, access_exp = create_access_token(user.id, user.email, user.role)
    refresh_token, jti, refresh_exp = create_refresh_token(user.id, user.email, user.role)
    started = session_started_at or _now()

    db.add(
        RefreshToken(
            jti=jti,
            user_id=user.id,
            expires_at=refresh_exp,
            session_started_at=started,
        )
    )
    db.commit()

    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=int((access_exp - _now()).total_seconds()),
        user=UserPublic.model_validate(user),
    )


@router.post("/login", response_model=TokenPair, summary="Login with email + password")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenPair:
    user = db.execute(
        select(User).where(User.email == payload.email.lower())
    ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise INVALID_CREDS

    if not user.is_active:
        raise INVALID_CREDS

    user.last_login_at = _now()
    db.flush()

    return _build_token_pair(db, user)


@router.post("/refresh", response_model=TokenPair, summary="Exchange a refresh token for a new pair")
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    try:
        claims = decode_token(payload.refresh_token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        ) from exc

    if claims.get("typ") != TOKEN_TYPE_REFRESH:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Wrong token type",
        )

    jti = claims.get("jti")
    sub = claims.get("sub")
    if not jti or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed refresh token",
        )

    stored = db.execute(
        select(RefreshToken).where(RefreshToken.jti == jti)
    ).scalar_one_or_none()
    if stored is None or stored.revoked_at is not None or stored.expires_at <= _now():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token revoked or expired",
        )

    session_limit = timedelta(minutes=int(settings.session_absolute_ttl_minutes))
    if stored.session_started_at and (_now() - stored.session_started_at) > session_limit:
        stored.revoked_at = _now()
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired",
        )

    user = db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User inactive",
        )

    stored.revoked_at = _now()
    db.flush()

    return _build_token_pair(db, user, session_started_at=stored.session_started_at)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the supplied refresh token",
)
def logout(
    payload: LogoutRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    try:
        claims = decode_token(payload.refresh_token)
    except jwt.PyJWTError:
        return None

    jti = claims.get("jti")
    if not jti:
        return None

    stored = db.execute(
        select(RefreshToken).where(RefreshToken.jti == jti)
    ).scalar_one_or_none()
    if stored and stored.revoked_at is None:
        stored.revoked_at = _now()
        db.commit()
    return None


@router.get("/me", response_model=UserPublic, summary="Current authenticated user")
def me(current_user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(current_user)
