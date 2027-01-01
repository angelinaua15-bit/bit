import asyncio
import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..audit import record
from ..errors import AppError, Conflict, Forbidden, NotFound
from ..forensics import signatures, store
from ..forensics.wallets import CATALOG
from ..jobs import enqueue
from ..models import Case, Client, Evidence, RecoveryRecord, User
from ..security import analyst, current_user, step_up
from .clients import active_authorization
from .deps import DB, IP, page

router = APIRouter(tags=["forensics"])
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def case_view(c: Case, **extra) -> dict:
    return {"id": c.id, "number": c.number, "title": c.title, "description": c.description, "client_id": c.client_id, "status": c.status,
            "read_only": c.read_only, "created_at": c.created_at, **extra}


def evidence_view(e: Evidence, full: bool = False) -> dict:
    out = {"id": e.id, "case_id": e.case_id, "purpose": e.purpose, "name": e.name, "size": e.size, "sha256": e.sha256, "expected_sha256": e.expected_sha256,
           "origin": e.origin, "origin_path": e.origin_path, "origin_mtime": e.origin_mtime, "status": e.status, "kind": e.kind, "is_wallet": e.is_wallet,
           "error": e.error, "verified_at": e.verified_at, "verified_ok": e.verified_ok, "created_at": e.created_at,
           "title": (e.analysis["wallet"]["name"] if e.analysis["wallet"] else e.analysis["title"]) if e.analysis else None}
    return out | {"analysis": e.analysis} if full else out


async def get_case(db, cid: UUID, *, write: bool = False) -> Case:
    c = await db.get(Case, cid)
    if not c:
        raise NotFound("Справу не знайдено")
    if write and c.status == "closed":
        raise Conflict("Справу закрито. Відкрийте її знову, щоб вносити зміни")
    if write and c.read_only:
        raise Conflict("Увімкнено режим лише для читання: справу можна переглядати, але не змінювати")
    return c


async def get_evidence(db, eid: UUID) -> Evidence:
    e = await db.get(Evidence, eid)
    if not e:
        raise NotFound("Доказ не знайдено")
    return e


class CaseIn(BaseModel):
    title: Title
    description: str | None = Field(None, max_length=8000)
    client_id: UUID | None = None


@router.get("/cases")
async def cases(db: DB, _: User = Depends(current_user), status: Literal["open", "closed"] | None = None, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    s = select(Case).order_by(Case.created_at.desc())
    if status:
        s = s.where(Case.status == status)
    rows, total = await page(db, s, offset, limit)
    counts = dict((await db.execute(select(Evidence.case_id, func.count()).where(Evidence.case_id.in_([c.id for c in rows])).group_by(Evidence.case_id))).all())
    names = dict((await db.execute(select(Client.id, Client.name).where(Client.id.in_([c.client_id for c in rows if c.client_id])))).all())
    return {"total": total, "items": [case_view(c, evidence_count=counts.get(c.id, 0), client_name=names.get(c.client_id)) for c in rows]}


@router.post("/cases", status_code=201)
async def create_case(body: CaseIn, db: DB, ip: IP, user: User = Depends(analyst)):
    if body.client_id and not await db.get(Client, body.client_id):
        raise NotFound("Клієнта не знайдено")
    year = datetime.now(UTC).year
    for _ in range(5):
        last = await db.scalar(select(func.max(Case.number)).where(Case.number.like(f"LBR-{year}-%")))
        c = Case(number=f"LBR-{year}-{int(last.rsplit('-', 1)[1]) + 1 if last else 1:04d}", created_by=user.id, **body.model_dump())
        try:
            async with db.begin_nested():
                db.add(c)
            break
        except IntegrityError:
            continue
    else:
        raise Conflict("Не вдалося присвоїти номер справі. Спробуйте ще раз")
    await record(db, "case.created", user=user, object_type="case", object_id=c.id, details={"number": c.number, "title": c.title}, ip=ip)
    await db.commit()
    return case_view(c)


@router.get("/cases/{cid}")
async def case(cid: UUID, db: DB, _: User = Depends(current_user)):
    c = await get_case(db, cid)
    client = await db.get(Client, c.client_id) if c.client_id else None
    ev = await db.scalars(select(Evidence).where(Evidence.case_id == c.id).order_by(Evidence.created_at.desc()))
    rec = await db.scalars(select(RecoveryRecord).where(RecoveryRecord.case_id == c.id).order_by(RecoveryRecord.created_at.desc()))
    auth = await active_authorization(db, c.client_id, c.id) if c.client_id else None
    return case_view(c, client_name=client and client.name, authorized=bool(auth), evidence=[evidence_view(e) for e in ev],
                     records=[{"id": r.id, "step": r.step, "summary": r.summary, "outcome": r.outcome, "evidence_id": r.evidence_id, "created_at": r.created_at} for r in rec])


class CasePatch(BaseModel):
    title: Title | None = None
    description: str | None = Field(None, max_length=8000)
    client_id: UUID | None = None
    status: Literal["open", "closed"] | None = None
    read_only: bool | None = None


@router.patch("/cases/{cid}")
async def patch_case(cid: UUID, body: CasePatch, db: DB, ip: IP, user: User = Depends(analyst)):
    c = await get_case(db, cid)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("read_only") is False and c.read_only and user.role != "admin":
        raise Forbidden("Вимкнути режим лише для читання може адміністратор")
    if (c.read_only and "read_only" not in changes) or (c.read_only and changes.get("read_only") is not False):
        raise Conflict("Увімкнено режим лише для читання: справу можна переглядати, але не змінювати")
    if changes.get("client_id") and not await db.get(Client, changes["client_id"]):
        raise NotFound("Клієнта не знайдено")
    for k, v in changes.items():
        if k in ("title", "status", "read_only") and v is None:
            continue
        setattr(c, k, v)
    await record(db, "case.updated", user=user, object_type="case", object_id=c.id, details=changes, ip=ip)
    await db.commit()
    return case_view(c)


class RecordIn(BaseModel):
    step: Literal["intake", "analysis", "restore", "password", "export", "other"]
    summary: str = Field(min_length=1, max_length=4000)
    outcome: Literal["planned", "success", "failed", "info"]
    evidence_id: UUID | None = None


@router.post("/cases/{cid}/records", status_code=201)
async def add_record(cid: UUID, body: RecordIn, db: DB, ip: IP, user: User = Depends(analyst)):
    from ..secret_guard import find_secret

    c = await get_case(db, cid, write=True)
    if what := find_secret(body.summary):
        raise AppError(f"Текст схожий на {what}. Запис не збережено: секретам тут не місце", 422, "secret_detected")
    if body.evidence_id and (await get_evidence(db, body.evidence_id)).case_id != c.id:
        raise AppError("Доказ належить іншій справі")
    r = RecoveryRecord(case_id=c.id, created_by=user.id, **body.model_dump())
    db.add(r)
    await db.flush()
    await record(db, "recovery.recorded", user=user, object_type="case", object_id=c.id, details={"step": r.step, "outcome": r.outcome}, ip=ip)
    await db.commit()
    return {"id": r.id}


# --- докази -----------------------------------------------------------------------


def _hash(v: str | None) -> str | None:
    v = (v or "").strip().lower()
    if v and not re.fullmatch(r"[0-9a-f]{64}", v):
        raise AppError("Очікуваний SHA-256 складається з 64 символів 0–9 та a–f")
    return v or None


async def _register(db, user, ip, saved: dict, name: str, case_: Case | None, expected: str | None, **kw) -> Evidence:
    e = Evidence(**saved, name=name[:300], case_id=case_.id if case_ else None, expected_sha256=expected, created_by=user.id, verified_ok=None, **kw)
    db.add(e)
    await db.flush()
    await record(db, "evidence.acquired", user=user, object_type="evidence", object_id=e.id, ip=ip,
                 details={"name": e.name, "size": e.size, "sha256": e.sha256, "origin": e.origin, "expected_match": None if not expected else expected == e.sha256})
    await db.commit()
    await enqueue(db, "analyze_evidence", {"evidence_id": str(e.id)}, user)
    return e


@router.post("/cases/{cid}/evidence", status_code=201)
async def upload(cid: UUID, db: DB, ip: IP, user: User = Depends(analyst), file: UploadFile = File(), expected_sha256: str | None = Form(None)):
    c, expected = await get_case(db, cid, write=True), _hash(expected_sha256)

    async def chunks():
        while chunk := await file.read(1 << 20):
            yield chunk

    saved = await store.save(chunks())
    name = (file.filename or "без назви").replace("\\", "/").rsplit("/", 1)[-1]
    return evidence_view(await _register(db, user, ip, saved, name, c, expected, origin="upload"))


@router.get("/inbox")
async def inbox(path: str = "", _: User = Depends(analyst)):
    return await asyncio.to_thread(store.list_inbox, path)


class InspectIn(BaseModel):
    path: str


@router.post("/inbox/inspect")
async def inspect(body: InspectIn, db: DB, ip: IP, user: User = Depends(analyst)):
    """Геш і тип файлу в теці без копіювання до сховища."""
    import hashlib

    p = store.inbox_path(body.path)
    if not p.is_file():
        raise NotFound("Файл не знайдено")
    h, head = hashlib.sha256(), b""
    async for chunk in store.read_file(p):
        head = head or chunk
        h.update(chunk)
    await record(db, "inbox.inspected", user=user, object_type="inbox", object_id=body.path[:128], details={"sha256": h.hexdigest()}, ip=ip)
    await db.commit()
    return {"path": body.path, "sha256": h.hexdigest(), "type": signatures.identify(head)[1]}


class ImportIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=100)


@router.post("/cases/{cid}/import", status_code=201)
async def import_inbox(cid: UUID, body: ImportIn, db: DB, ip: IP, user: User = Depends(analyst)):
    c, out = await get_case(db, cid, write=True), []
    for rel in body.paths:
        p = store.inbox_path(rel)
        if not p.is_file():
            out.append({"path": rel, "ok": False, "error": "Файл не знайдено"})
            continue
        mtime = datetime.fromtimestamp(p.stat().st_mtime, UTC)
        try:
            saved = await store.save(store.read_file(p))
            e = await _register(db, user, ip, saved, p.name, c, None, origin="inbox", origin_path=rel, origin_mtime=mtime)
            out.append({"path": rel, "ok": True, "id": e.id})
        except (AppError, OSError) as exc:
            out.append({"path": rel, "ok": False, "error": getattr(exc, "message", "Не вдалося прочитати файл")})
    return out


@router.get("/evidence")
async def evidence_list(db: DB, _: User = Depends(current_user), wallets: bool | None = None, q: str | None = None, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    s = select(Evidence).where(Evidence.purpose == "evidence").order_by(Evidence.created_at.desc())
    if wallets is not None:
        s = s.where(Evidence.is_wallet == wallets)
    if q:
        s = s.where(Evidence.name.icontains(q, autoescape=True) | (Evidence.sha256 == q.strip().lower()))
    rows, total = await page(db, s, offset, limit)
    return {"total": total, "items": [evidence_view(e) for e in rows]}


@router.get("/evidence/{eid}")
async def evidence(eid: UUID, db: DB, ip: IP, user: User = Depends(current_user)):
    e = await get_evidence(db, eid)
    if e.status != "pending":  # сторінка опитує стан під час аналізу, це не окремі перегляди
        await record(db, "evidence.viewed", user=user, object_type="evidence", object_id=e.id, ip=ip)
        await db.commit()
    c = await db.get(Case, e.case_id) if e.case_id else None
    return evidence_view(e, True) | {"case_number": c and c.number, "case_title": c and c.title}


@router.post("/evidence/{eid}/verify")
async def verify(eid: UUID, db: DB, ip: IP, user: User = Depends(current_user)):
    e = await get_evidence(db, eid)
    ok, why = await asyncio.to_thread(store.verify, e)
    e.verified_at, e.verified_ok = datetime.now(UTC), ok
    await record(db, "evidence.verified", user=user, object_type="evidence", object_id=e.id, details={"ok": ok, "detail": why}, ip=ip)
    await db.commit()
    return {"ok": ok, "detail": why, "verified_at": e.verified_at}


@router.post("/evidence/{eid}/analyze", status_code=202)
async def reanalyze(eid: UUID, db: DB, user: User = Depends(analyst)):
    e = await get_evidence(db, eid)
    e.status, e.error = "pending", None
    job = await enqueue(db, "analyze_evidence", {"evidence_id": str(e.id)}, user)
    return {"job_id": job.id}


class ExportIn(BaseModel):
    password: str
    code: str | None = None


@router.post("/evidence/{eid}/export")
async def export(eid: UUID, body: ExportIn, db: DB, ip: IP, user: User = Depends(analyst)):
    """Видає оригінал для відновлення у власника. Гаманці: лише з чинним підтвердженим повноваженням."""
    e = await get_evidence(db, eid)
    await step_up(user, body.password, body.code)
    if e.is_wallet or (e.purpose == "evidence" and e.status != "analyzed"):
        c = await db.get(Case, e.case_id) if e.case_id else None
        if not c or not c.client_id or not await active_authorization(db, c.client_id, c.id):
            raise Forbidden("Копію гаманця можна видати лише для клієнта з підтвердженим чинним повноваженням")
    ok, why = await asyncio.to_thread(store.verify, e)
    if not ok:
        raise AppError(why, 422, "integrity")
    await record(db, "evidence.exported", user=user, object_type="evidence", object_id=e.id, details={"sha256": e.sha256}, ip=ip)
    await db.commit()
    return StreamingResponse(store.stream(e), media_type="application/octet-stream",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(e.name)}", "X-Content-SHA256": e.sha256})


@router.get("/wallet-formats")
async def formats(_: User = Depends(current_user)):
    return CATALOG
