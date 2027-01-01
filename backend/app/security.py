import hashlib
import ipaddress
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .cache import get_redis, hit_limit
from .config import get_settings
from .db import get_db
from .errors import AppError, Forbidden
from .models import Session, User
from .vault import unseal

COOKIE = "lbr_session"
ROLES = {"auditor": 0, "analyst": 1, "admin": 2}
_ph = PasswordHasher()
_DUMMY = _ph.hash("unused-password-for-timing")


def hash_password(p: str) -> str:
    return _ph.hash(p)


def check_password(stored: str | None, password: str) -> bool:
    try:
        return _ph.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str | None:
    """Бекенд стоїть за Next.js у приватній мережі, тож X-Forwarded-For приймаємо лише від приватних адрес."""
    host = request.client.host if request.client else None
    fwd = request.headers.get("x-forwarded-for")
    try:
        if fwd and host and ipaddress.ip_address(host).is_private:
            return str(ipaddress.ip_address(fwd.split(",")[-1].strip().removeprefix("::ffff:")))
    except ValueError:
        pass
    return host


async def open_session(db: AsyncSession, user: User, request: Request, response: Response) -> None:
    s = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(Session(user_id=user.id, token_hash=_digest(token), expires_at=now + timedelta(hours=s.session_hours),
                   ip=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:300]))
    user.last_login_at = now
    response.set_cookie(COOKIE, token, max_age=s.session_hours * 3600, httponly=True, samesite="strict", secure=s.cookie_secure, path="/")


async def current_session(request: Request, db: AsyncSession = Depends(get_db)) -> tuple[Session, User]:
    token = request.cookies.get(COOKIE)
    row = None
    if token:
        row = (await db.execute(
            select(Session, User).join(User, User.id == Session.user_id)
            .where(Session.token_hash == _digest(token), Session.revoked_at.is_(None), Session.expires_at > datetime.now(UTC), User.is_active)
        )).first()
    if not row:
        raise AppError("Увійдіть, щоб продовжити", 401, "unauthorized")
    return row[0], row[1]


async def current_user(pair=Depends(current_session)) -> User:
    return pair[1]


def require(role: str):
    async def dep(user: User = Depends(current_user)) -> User:
        if ROLES[user.role] < ROLES[role]:
            raise Forbidden("Ваша роль не дозволяє цю дію")
        return user

    return dep


analyst = require("analyst")
admin = require("admin")


async def totp_ok(user: User, code: str | None) -> bool:
    if not code or not user.totp_secret:
        return False
    code = code.replace(" ", "")
    secret = unseal(user.totp_secret, f"totp:{user.id}").decode()
    if not pyotp.TOTP(secret).verify(code, valid_window=1):
        return False
    # Один код діє один раз.
    return bool(await get_redis().set(f"totp:{user.id}:{code}", 1, ex=120, nx=True))


async def step_up(user: User, password: str, code: str | None = None) -> None:
    """Повторне підтвердження особи перед незворотною дією."""
    if await hit_limit(f"stepup:{user.id}", 8, 900):
        raise AppError("Забагато спроб. Спробуйте за 15 хвилин", 429, "rate_limited")
    if not check_password(user.password_hash, password):
        raise Forbidden("Неправильний пароль")
    if user.totp_enabled and not await totp_ok(user, code):
        raise Forbidden("Неправильний або вже використаний код автентифікатора")
    await get_redis().delete(f"rl:stepup:{user.id}")


def new_id() -> uuid.UUID:
    return uuid.uuid4()
