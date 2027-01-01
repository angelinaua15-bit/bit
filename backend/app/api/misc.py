import json
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..audit import record, verify_chain
from ..errors import NotFound
from ..models import AuditEvent, Report, User
from ..reports import build as rb
from ..reports.pdf import render
from ..security import analyst, current_user
from .deps import DB, IP, page

router = APIRouter()

# --- звіти -----------------------------------------------------------------------------


def rep_view(r: Report) -> dict:
    return {"id": r.id, "title": r.title, "kind": r.kind, "subject": r.subject, "sha256": r.sha256, "created_at": r.created_at}


class ReportIn(BaseModel):
    kind: Literal["address", "tx", "case"]
    subject: str = Field(min_length=1, max_length=128)


@router.get("/reports", tags=["reports"])
async def reports(db: DB, _: User = Depends(current_user)):
    return [rep_view(r) for r in await db.scalars(select(Report).order_by(Report.created_at.desc()).limit(200))]


@router.post("/reports", status_code=201, tags=["reports"])
async def create_report(body: ReportIn, db: DB, ip: IP, user: User = Depends(analyst)):
    content = await rb.build(db, body.kind, body.subject.strip(), user)
    r = Report(title=content["title"][:250], kind=body.kind, subject=body.subject.strip(), content=content, sha256=rb.digest(content), created_by=user.id)
    db.add(r)
    await db.flush()
    await record(db, "report.created", user=user, object_type="report", object_id=r.id, details={"kind": r.kind, "subject": r.subject, "sha256": r.sha256}, ip=ip)
    await db.commit()
    return rep_view(r)


async def _report(db, rid: UUID) -> Report:
    r = await db.get(Report, rid)
    if not r:
        raise NotFound("Звіт не знайдено")
    return r


@router.get("/reports/{rid}", tags=["reports"])
async def report(rid: UUID, db: DB, _: User = Depends(current_user)):
    r = await _report(db, rid)
    return rep_view(r) | {"content": r.content, "intact": rb.digest(r.content) == r.sha256}


@router.get("/reports/{rid}/export", tags=["reports"])
async def export_report(rid: UUID, db: DB, format: Literal["pdf", "csv", "json"] = "pdf", _: User = Depends(current_user)):
    import asyncio

    r = await _report(db, rid)
    if format == "pdf":
        data, mime = await asyncio.to_thread(render, r.content, r.sha256), "application/pdf"
    elif format == "csv":
        data, mime = rb.to_csv(r.content).encode(), "text/csv; charset=utf-8"
    else:
        data, mime = json.dumps(r.content | {"sha256": r.sha256}, ensure_ascii=False, indent=2).encode(), "application/json"
    return Response(data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'LBR-{r.kind}-{str(r.id)[:8]}.{format}')}"})


# --- аудит -----------------------------------------------------------------------------


@router.get("/audit", tags=["audit"])
async def audit(db: DB, _: User = Depends(current_user), action: str | None = None, actor: str | None = None, object_id: str | None = None,
                offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    s = select(AuditEvent).order_by(AuditEvent.id.desc())
    if action:
        s = s.where(AuditEvent.action.startswith(action, autoescape=True))
    if actor:
        s = s.where(AuditEvent.actor.icontains(actor, autoescape=True))
    if object_id:
        s = s.where(AuditEvent.object_id == object_id)
    rows, total = await page(db, s, offset, limit)
    return {"total": total, "items": [{"id": e.id, "at": e.at, "actor": e.actor, "action": e.action, "object_type": e.object_type, "object_id": e.object_id,
                                       "details": e.details, "ip": e.ip, "hash": e.hash} for e in rows]}


@router.get("/audit/verify", tags=["audit"])
async def audit_verify(db: DB, _: User = Depends(current_user)):
    return await verify_chain(db)
