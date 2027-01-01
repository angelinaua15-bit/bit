import hmac
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

import pyotp
import segno
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import func, select, text, update

from .. import security as sec
from ..audit import record
from ..cache import get_redis, hit_limit
from ..config import get_settings
from ..errors import AppError, Conflict, Forbidden, NotFound
from ..models import Session, User
from ..vault import seal
from .deps import DB, IP

router = APIRouter(tags=["auth"])
Password = Annotated[str, StringConstraints(min_length=12, max_length=200)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def view(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "is_active": u.is_active, "totp_enabled": u.totp_enabled,
            "created_at": u.created_at, "last_login_at": u.last_login_at}


class SetupIn(BaseModel):
    setup_token: str
    email: EmailStr
    name: Name
    password: Password


@router.get("/auth/state")
async def state(db: DB):
    return {"needs_setup": not await db.scalar(select(func.count()).select_from(User))}


@router.post("/auth/setup")
async def setup(body: SetupIn, request: Request, response: Response, db: DB, ip: IP):
    if await hit_limit(f"setup:{ip}", 10, 900):
        raise AppError("Забагато спроб. Спробуйте за 15 хвилин", 429, "rate_limited")
    if not hmac.compare_digest(body.setup_token.strip().encode(), get_settings().setup_token.encode()):
        raise Forbidden("Неправильний код запуску. Він записаний у SETUP_TOKEN у файлі .env")
    await db.execute(text("LOCK TABLE users IN EXCLUSIVE MODE"))
    if await db.scalar(select(func.count()).select_from(User)):
        raise Conflict("Адміністратора вже створено")
    user = User(id=sec.new_id(), email=body.email.lower(), name=body.name, password_hash=sec.hash_password(body.password), role="admin")
    db.add(user)
    await db.flush()
    await sec.open_session(db, user, request, response)
    await record(db, "auth.setup", user=user, ip=ip)
    await db.commit()
    return view(user)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)
    code: str | None = Field(None, max_length=10)


@router.post("/auth/login")
async def login(body: LoginIn, request: Request, response: Response, db: DB, ip: IP):
    email = body.email.lower()
    if await hit_limit(f"login:{ip}", 30, 900) or await hit_limit(f"login:{email}", 10, 900):
        raise AppError("Забагато спроб входу. Спробуйте за 15 хвилин", 429, "rate_limited")
    user = await db.scalar(select(User).where(User.email == email))
    ok = sec.check_password(user.password_hash if user else None, body.password)
    if not ok or not user.is_active:
        await record(db, "auth.login_failed", actor=email, ip=ip)
        await db.commit()
        raise AppError("Неправильна пошта або пароль", 401, "bad_credentials")
    if user.totp_enabled:
        if not body.code:
            raise AppError("Введіть код з автентифікатора", 401, "totp_required")
        if not await sec.totp_ok(user, body.code):
            await record(db, "auth.totp_failed", user=user, ip=ip)
            await db.commit()
            raise AppError("Неправильний або вже використаний код", 401, "totp_invalid")
    await get_redis().delete(f"rl:login:{email}")
    await sec.open_session(db, user, request, response)
    await record(db, "auth.login", user=user, ip=ip)
    await db.commit()
    return view(user)


@router.post("/auth/logout")
async def logout(response: Response, db: DB, ip: IP, pair=Depends(sec.current_session)):
    pair[0].revoked_at = datetime.now(UTC)
    await record(db, "auth.logout", user=pair[1], ip=ip)
    await db.commit()
    response.delete_cookie(sec.COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
async def me(user: User = Depends(sec.current_user)):
    return view(user)


class PasswordIn(BaseModel):
    current: str
    new: Password


@router.post("/auth/password")
async def change_password(body: PasswordIn, db: DB, ip: IP, pair=Depends(sec.current_session)):
    session, user = pair
    await _confirm(user, body.current)
    user.password_hash = sec.hash_password(body.new)
    await db.execute(update(Session).where(Session.user_id == user.id, Session.id != session.id, Session.revoked_at.is_(None)).values(revoked_at=datetime.now(UTC)))
    await record(db, "auth.password_changed", user=user, ip=ip)
    await db.commit()
    return {"ok": True}


async def _confirm(user: User, password: str) -> None:
    if await hit_limit(f"confirm:{user.id}", 8, 900):
        raise AppError("Забагато спроб. Спробуйте за 15 хвилин", 429, "rate_limited")
    if not sec.check_password(user.password_hash, password):
        raise Forbidden("Неправильний поточний пароль")


class TotpStart(BaseModel):
    password: str


@router.post("/auth/totp/start")
async def totp_start(body: TotpStart, db: DB, user: User = Depends(sec.current_user)):
    await _confirm(user, body.password)
    if user.totp_enabled:
        raise Conflict("Двофакторний вхід уже ввімкнено")
    secret = pyotp.random_base32()
    user.totp_secret = seal(secret.encode(), f"totp:{user.id}")
    await db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(user.email, issuer_name="LOST BITCOIN RESEARCH")
    return {"secret": secret, "qr": segno.make(uri, error="m").svg_data_uri(scale=5, border=2, light="#ffffff")}


class CodeIn(BaseModel):
    code: str = Field(max_length=10)


@router.post("/auth/totp/enable")
async def totp_enable(body: CodeIn, db: DB, ip: IP, user: User = Depends(sec.current_user)):
    if await hit_limit(f"totp:{user.id}", 10, 900):
        raise AppError("Забагато спроб. Спробуйте за 15 хвилин", 429, "rate_limited")
    if user.totp_enabled or not await sec.totp_ok(user, body.code):
        raise AppError("Код не підійшов. Перевірте час на телефоні")
    user.totp_enabled = True
    await record(db, "auth.totp_enabled", user=user, ip=ip)
    await db.commit()
    return view(user)


class TotpOff(BaseModel):
    password: str
    code: str = Field(max_length=10)


@router.post("/auth/totp/disable")
async def totp_disable(body: TotpOff, db: DB, ip: IP, user: User = Depends(sec.current_user)):
    await sec.step_up(user, body.password, body.code)
    user.totp_enabled, user.totp_secret = False, None
    await record(db, "auth.totp_disabled", user=user, ip=ip)
    await db.commit()
    return view(user)


# --- користувачі -----------------------------------------------------------------


class UserIn(BaseModel):
    email: EmailStr
    name: Name
    password: Password
    role: Literal["admin", "analyst", "auditor"]


@router.get("/users")
async def users(db: DB, _: User = Depends(sec.admin)):
    return [view(u) for u in await db.scalars(select(User).order_by(User.created_at))]


@router.post("/users", status_code=201)
async def add_user(body: UserIn, db: DB, ip: IP, me: User = Depends(sec.admin)):
    if await db.scalar(select(User.id).where(User.email == body.email.lower())):
        raise Conflict("Користувач із такою поштою вже є")
    u = User(id=sec.new_id(), email=body.email.lower(), name=body.name, password_hash=sec.hash_password(body.password), role=body.role)
    db.add(u)
    await record(db, "user.created", user=me, object_type="user", object_id=u.id, details={"email": u.email, "role": u.role}, ip=ip)
    await db.commit()
    return view(u)


class UserPatch(BaseModel):
    role: Literal["admin", "analyst", "auditor"] | None = None
    is_active: bool | None = None


@router.patch("/users/{uid}")
async def patch_user(uid: UUID, body: UserPatch, db: DB, ip: IP, me: User = Depends(sec.admin)):
    u = await db.get(User, uid)
    if not u:
        raise NotFound("Користувача не знайдено")
    if u.id == me.id:
        raise Conflict("Власну роль і доступ змінює інший адміністратор")
    if body.role:
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
        if not u.is_active:
            await db.execute(update(Session).where(Session.user_id == u.id, Session.revoked_at.is_(None)).values(revoked_at=datetime.now(UTC)))
    await record(db, "user.updated", user=me, object_type="user", object_id=u.id, details=body.model_dump(exclude_none=True), ip=ip)
    await db.commit()
    return view(u)
