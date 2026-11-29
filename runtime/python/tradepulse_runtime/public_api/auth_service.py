"""Auth use cases mirroring ``com.tradepulse.auth.service.AuthService``.

Every mutation locks the user row first (user -> refresh session order), so
concurrent refresh, logout and password changes serialize per user and see a
fresh token version instead of a stale snapshot.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import (
    ACTIVE,
    ROLE_USER,
    Principal,
    RefreshSession,
    User,
)
from tradepulse_runtime.public_api.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from tradepulse_runtime.public_api.store import AuthStore, DuplicateEmail


class AuthService:
    def __init__(self, store: AuthStore, settings: Settings) -> None:
        self._store = store
        self._settings = settings

    def register(self, email: str, password: str) -> dict[str, Any]:
        if "@" not in email:
            raise ApiError(ErrorCode.VALIDATION_ERROR, 400, "Invalid email")
        normalized = _normalize_email(email)
        if self._store.find_user_by_email(normalized):
            raise _email_taken()

        now = datetime.now(timezone.utc)
        user = User(
            id=None,
            public_id=uuid4(),
            email=normalized,
            password_hash=hash_password(password, self._settings.bcrypt_rounds),
            role=ROLE_USER,
            status=ACTIVE,
            token_version=0,
            created_at=now,
            updated_at=now,
        )
        try:
            self._store.insert_user(user)
        except DuplicateEmail as ex:
            raise _email_taken() from ex
        return self._issue_token_pair(user)

    def login(self, email: str, password: str) -> dict[str, Any]:
        candidate = self._store.find_user_by_email(_normalize_email(email))
        if candidate is None:
            raise _invalid_credentials()
        # Same user-row lock as change-password/logout-all: a concurrent password
        # change or revocation must be visible before a refresh session is issued.
        user = self._store.find_user_by_id_for_update(candidate.id)
        if user is None or not verify_password(password, user.password_hash):
            raise _invalid_credentials()
        _ensure_active(user)
        return self._issue_token_pair(user)

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        token_hash = hash_refresh_token(refresh_token)
        session = self._store.find_refresh_by_hash(token_hash)
        if session is None:
            raise _refresh_revoked()
        user = self._store.find_user_by_id_for_update(session.user_id)
        if user is None:
            raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")

        session = self._store.find_refresh_by_hash_for_update(token_hash)
        if session is None or session.user_id != user.id or session.revoked_at is not None:
            raise _refresh_revoked()
        if session.expires_at < datetime.now(timezone.utc):
            raise ApiError(ErrorCode.REFRESH_EXPIRED, 401, "Refresh token expired")

        _ensure_active(user)
        self._store.revoke_refresh(session.id, datetime.now(timezone.utc))
        return self._issue_token_pair(user)

    def logout(self, principal: Principal, refresh_token: str | None) -> None:
        if not refresh_token or not refresh_token.strip():
            return
        if self._store.find_user_by_id_for_update(principal.user_id) is None:
            return
        session = self._store.find_refresh_by_hash_for_update(hash_refresh_token(refresh_token))
        if session is None or session.revoked_at is not None or session.user_id != principal.user_id:
            return
        self._store.revoke_refresh(session.id, datetime.now(timezone.utc))

    def logout_all(self, principal: Principal) -> None:
        user = self._require_locked_user(principal)
        self._revoke_all_and_bump_version(user)

    def change_password(self, principal: Principal, old_password: str, new_password: str) -> None:
        user = self._require_locked_user(principal)
        if not verify_password(old_password, user.password_hash):
            raise _invalid_credentials()
        now = datetime.now(timezone.utc)
        self._store.update_password(user.id, hash_password(new_password, self._settings.bcrypt_rounds), now)
        self._revoke_all_and_bump_version(user, now)

    def me(self, principal: Principal) -> dict[str, Any]:
        return _user_response(self._require_user(principal))

    def _issue_token_pair(self, user: User) -> dict[str, Any]:
        access_token = create_access_token(
            self._settings,
            user.public_id,
            user.email,
            user.role,
            user.token_version,
        )
        refresh_token = generate_refresh_token()
        now = datetime.now(timezone.utc)
        self._store.insert_refresh(
            RefreshSession(
                id=None,
                user_id=user.id,
                token_hash=hash_refresh_token(refresh_token),
                expires_at=now + timedelta(seconds=self._settings.refresh_ttl_seconds),
                revoked_at=None,
                created_at=now,
            )
        )
        return {
            "accessToken": access_token,
            "refreshToken": refresh_token,
            "tokenType": "Bearer",
            # Java exposes Duration.toSeconds(); sub-second TTLs truncate here
            # but keep full precision in the stored refresh expiry.
            "expiresIn": int(self._settings.access_ttl_seconds),
            "user": _user_response(user),
        }

    def _revoke_all_and_bump_version(self, user: User, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        self._store.revoke_all_active(user.id, now)
        user.token_version = self._store.bump_token_version(user.id, now)
        user.updated_at = now

    def _require_user(self, principal: Principal) -> User:
        return self._require_user_by_id(principal.user_id)

    def _require_locked_user(self, principal: Principal) -> User:
        user = self._store.find_user_by_id_for_update(principal.user_id)
        if user is None:
            raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
        return user

    def _require_user_by_id(self, user_id: int) -> User:
        user = self._store.find_user_by_id(user_id)
        if user is None:
            raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
        return user


def _user_response(user: User) -> dict[str, Any]:
    return {
        "publicId": str(user.public_id),
        "email": user.email,
        "role": user.role,
        "status": user.status,
    }


def _ensure_active(user: User) -> None:
    if user.status != ACTIVE:
        raise ApiError(ErrorCode.USER_DISABLED, 401, "User is disabled")


def _invalid_credentials() -> ApiError:
    return ApiError(ErrorCode.UNAUTHORIZED, 401, "Invalid credentials")


def _email_taken() -> ApiError:
    return ApiError(ErrorCode.EMAIL_TAKEN, 409, "Email already registered")


def _refresh_revoked() -> ApiError:
    return ApiError(ErrorCode.REFRESH_REVOKED, 401, "Refresh token revoked")


def _normalize_email(email: str) -> str:
    return email.strip().lower()