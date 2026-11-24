from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

ACTIVE = "ACTIVE"
DISABLED = "DISABLED"
ROLE_USER = "USER"


@dataclass
class User:
    id: int | None
    public_id: UUID
    email: str
    password_hash: str
    role: str
    status: str
    token_version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class RefreshSession:
    id: int | None
    user_id: int
    token_hash: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class Principal:
    public_id: UUID
    user_id: int
    role: str
    token_version: int