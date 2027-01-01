from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import func, or_, select

from ..audit import record
from ..errors import AppError, Conflict, NotFound
from ..models import Asset, Authorization, Case, Client, Evidence, User
from ..security import admin, analyst, current_user
from .deps import DB, IP

router = APIRouter(tags=["clients"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


async def active_authorization(db, client_id: UUID, case_id: UUID | None = None) -> Authorization | None:
    s = select(Authorization).where(Authorization.client_id == client_id, Authorization.status == "verified",
                                    or_(Authorization.valid_until.is_(None), Authorization.valid_until > datetime.now(UTC)))
    # Повноваження, видане для однієї справи, не поширюється на інші.
    s = s.where(or_(Authorization.case_id.is_(None), Authorization.case_id == case_id) if case_id else Authorization.case_id.is_(None))
    return await db.scalar(s.order_by(Authorization.reviewed_at.desc()).limit(1))


def auth_view(a: Authorization, doc: Evidence | None = None) -> dict:
    expired = bool(a.valid_until and a.valid_until <= datetime.now(UTC))
    return {"id": a.id, "client_id": a.client_id, "case_id": a.case_id, "basis": a.basis, "scope": a.scope, "document_id": a.document_id,
            "document_name": doc and doc.name, "document_sha256": doc and doc.sha256, "valid_until": a.valid_until, "expired": expired, "status": a.status,
            "review_note": a.review_note, "reviewed_at": a.reviewed_at, "created_at": a.created_at}


def view(c: Client, **extra) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email, "reference": c.reference, "notes": c.notes, "created_at": c.created_at, **extra}


class ClientIn(BaseModel):
    name: Name
    email: EmailStr | None = None
    reference: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=8000)


@router.get("/clients")
async def clients(db: DB, _: User = Depends(current_user)):
    rows = (await db.scalars(select(Client).order_by(Client.name))).all()
    valid = set(await db.scalars(select(Authorization.client_id).where(Authorization.status == "verified", or_(Authorization.valid_until.is_(None), Authorization.valid_until > datetime.now(UTC)))))
    assets = dict((await db.execute(select(Asset.client_id, func.count()).where(Asset.client_id.is_not(None), ~Asset.archived).group_by(Asset.client_id))).all())
    return [view(c, authorized=c.id in valid, asset_count=assets.get(c.id, 0)) for c in rows]


@router.post("/clients", status_code=201)
async def add(body: ClientIn, db: DB, ip: IP, user: User = Depends(analyst)):
    c = Client(created_by=user.id, **body.model_dump())
    db.add(c)
    await db.flush()
    await record(db, "client.created", user=user, object_type="client", object_id=c.id, details={"name": c.name}, ip=ip)
    await db.commit()
    return view(c)


async def _client(db, cid: UUID) -> Client:
    c = await db.get(Client, cid)
    if not c:
        raise NotFound("Клієнта не знайдено")
    return c


@router.get("/clients/{cid}")
async def client(cid: UUID, db: DB, _: User = Depends(current_user)):
    c = await _client(db, cid)
    auths = (await db.execute(select(Authorization, Evidence).outerjoin(Evidence, Evidence.id == Authorization.document_id).where(Authorization.client_id == cid).order_by(Authorization.created_at.desc()))).all()
    cases = await db.scalars(select(Case).where(Case.client_id == cid).order_by(Case.created_at.desc()))
    assets = await db.scalars(select(Asset).where(Asset.client_id == cid, ~Asset.archived))
    return view(c, authorizations=[auth_view(a, d) for a, d in auths], cases=[{"id": x.id, "number": x.number, "title": x.title, "status": x.status} for x in cases],
                assets=[{"id": x.id, "label": x.label, "address": x.address, "ownership": x.ownership} for x in assets])


@router.put("/clients/{cid}")
async def update(cid: UUID, body: ClientIn, db: DB, ip: IP, user: User = Depends(analyst)):
    c = await _client(db, cid)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    await record(db, "client.updated", user=user, object_type="client", object_id=c.id, ip=ip)
    await db.commit()
    return view(c)


Basis = Literal["owner", "heir", "court_order", "power_of_attorney", "corporate"]


@router.post("/clients/{cid}/authorizations", status_code=201)
async def add_authorization(
    cid: UUID, db: DB, ip: IP, user: User = Depends(analyst), basis: Basis = Form(), scope: str = Form(min_length=1, max_length=4000),
    case_id: UUID | None = Form(None), valid_until: datetime | None = Form(None), document: UploadFile = File(),
):
    from ..forensics import store
    from .forensics import _register

    c = await _client(db, cid)
    if case_id:
        case = await db.get(Case, case_id)
        if not case or case.client_id != cid:
            raise AppError("Справа не належить цьому клієнту")
    if valid_until and valid_until.tzinfo is None:
        valid_until = valid_until.replace(tzinfo=UTC)
    if valid_until and valid_until <= datetime.now(UTC):
        raise AppError("Строк дії вже минув")

    async def chunks():
        while chunk := await document.read(1 << 20):
            yield chunk

    saved = await store.save(chunks())
    doc = await _register(db, user, ip, saved, (document.filename or "документ").replace("\\", "/").rsplit("/", 1)[-1], None, None, origin="upload", purpose="document", client_id=c.id)
    a = Authorization(client_id=cid, case_id=case_id, basis=basis, scope=scope, valid_until=valid_until, document_id=doc.id, created_by=user.id)
    db.add(a)
    await db.flush()
    await record(db, "authorization.submitted", user=user, object_type="client", object_id=cid, details={"authorization": a.id, "basis": basis, "document_sha256": doc.sha256}, ip=ip)
    await db.commit()
    return auth_view(a, doc)


class ReviewIn(BaseModel):
    decision: Literal["verified", "rejected", "revoked"]
    note: str = Field(min_length=3, max_length=2000)


@router.post("/authorizations/{aid}/review")
async def review(aid: UUID, body: ReviewIn, db: DB, ip: IP, user: User = Depends(admin)):
    a = await db.get(Authorization, aid)
    if not a:
        raise NotFound("Повноваження не знайдено")
    allowed = {"pending": ("verified", "rejected"), "verified": ("revoked",)}.get(a.status, ())
    if body.decision not in allowed:
        raise Conflict("Для цього стану така дія недоступна")
    a.status, a.review_note, a.reviewed_by, a.reviewed_at = body.decision, body.note, user.id, datetime.now(UTC)
    await record(db, f"authorization.{body.decision}", user=user, object_type="client", object_id=a.client_id, details={"authorization": a.id, "note": body.note}, ip=ip)
    await db.commit()
    return auth_view(a)
