"""BCrypt, HS256 JWT and refresh-token helpers matching the Java service."""

from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt

from tradepulse_runtime.public_api.config import Settings

BCRYPT_MAX_BYTES = 72


class TokenError(ValueError):
    """Access token cannot be parsed or verified."""


@dataclass(frozen=True)
class ParsedToken:
    subject: UUID
    email: str
    role: str
    token_version: int
    exp: datetime


def hash_password(password: str, rounds: int = 10) -> str:
    # Spring Security 7.1 BCryptPasswordEncoder.encode throws for >72 bytes;
    # historical verification (matches) truncates instead. Mirror both.
    raw = password.encode("utf-8")
    if len(raw) > BCRYPT_MAX_BYTES:
        raise ValueError("password cannot be more than 72 bytes")
    salt = bcrypt.gensalt(rounds=rounds, prefix=b"2a")
    return bcrypt.hashpw(raw, salt).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            password.encode("utf-8")[:BCRYPT_MAX_BYTES], password_hash.encode("ascii")
        )
    except ValueError:
        return False


def create_access_token(settings: Settings, subject: UUID, email: str, role: str, token_version: int) -> str:
    now = datetime.now(timezone.utc)
    # Nimbus serializes Date claims as whole epoch seconds; the full Duration is
    # applied first, exactly like JwtService.createAccessToken.
    expires = now + timedelta(seconds=settings.access_ttl_seconds)
    payload = {
        "sub": str(subject),
        "email": email,
        "role": role,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def parse_access_token(settings: Settings, token: str) -> ParsedToken:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"verify_exp": False, "verify_iat": False},
        )
    except jwt.PyJWTError as ex:
        raise TokenError("Invalid JWT") from ex

    try:
        return ParsedToken(
            subject=UUID(str(claims["sub"])),
            email=str(claims["email"]),
            role=str(claims["role"]),
            token_version=int(claims["ver"]),
            exp=datetime.fromtimestamp(int(claims["exp"]), tz=timezone.utc),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as ex:
        raise TokenError("Invalid JWT") from ex


def generate_refresh_token() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()