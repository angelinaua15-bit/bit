import json
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..ai import client as ai
from ..ai import research
from ..audit import record, verify_chain
from ..cache import hit_limit
from ..errors import AppError, NotFound
from ..models import AiConversation, AiMessage, AppSetting, AuditEvent, Report, User
from ..reports import build as rb
from ..reports.pdf import render
from ..security import admin, analyst, current_user
from ..vault import seal
from .deps import DB, IP, page

router = APIRouter()

# --- ШІ ------------------------------------------------------------------------------


def conv_view(c: AiConversation) -> dict:
    return {"id": c.id, "title": c.title, "subject_kind": c.subject_kind, "subject_ref": c.subject_ref, "created_at": c.created_at}


class ConvIn(BaseModel):
    subject_kind: Literal["address", "tx", "block"] | None = None
    subject_ref: str | None = Field(None, max_length=128)


@router.get("/ai/conversations", tags=["ai"])
async def conversations(db: DB, user: User = Depends(current_user)):
    return [conv_view(c) for c in await db.scalars(select(AiConversation).where(AiConversation.user_id == user.id).order_by(AiConversation.created_at.desc()).limit(100))]


@router.post("/ai/conversations", status_code=201, tags=["ai"])
async def new_conversation(body: ConvIn, db: DB, user: User = Depends(analyst)):
    title = f"{body.subject_ref[:16]}…" if body.subject_ref else "Нове дослідження"
    c = AiConversation(user_id=user.id, title=title, subject_kind=body.subject_kind if body.subject_ref else None, subject_ref=body.subject_ref)
    db.add(c)
    await db.commit()
    return conv_view(c)


async def _conv(db, cid: UUID, user: User) -> AiConversation:
    c = await db.get(AiConversation, cid)
    if not c or c.user_id != user.id:
        raise NotFound("Розмову не знайдено")
    return c


def msg_view(m: AiMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "data": m.data, "model": m.model, "created_at": m.created_at}


@router.get("/ai/conversations/{cid}", tags=["ai"])
async def conversation(cid: UUID, db: DB, user: User = Depends(current_user)):
    c = await _conv(db, cid, user)
    return conv_view(c) | {"messages": [msg_view(m) for m in await db.scalars(select(AiMessage).where(AiMessage.conversation_id == cid).order_by(AiMessage.id))]}


@router.delete("/ai/conversations/{cid}", tags=["ai"])
async def drop_conversation(cid: UUID, db: DB, user: User = Depends(current_user)):
    await db.delete(await _conv(db, cid, user))
    await db.commit()
    return {"ok": True}


class AskIn(BaseModel):
    content: str = Field(min_length=1, max_length=6000)


@router.post("/ai/conversations/{cid}/messages", tags=["ai"])
async def ask(cid: UUID, body: AskIn, db: DB, ip: IP, user: User = Depends(analyst)):
    c = await _conv(db, cid, user)
    cfg, _o = await research.load_config(db)
    if cfg.problem:
        raise AppError(f"{cfg.problem}. Зробіть це в налаштуваннях", 503, "unavailable")
    if await hit_limit(f"ai:{user.id}", 60, 3600):
        raise AppError("Ліміт: 60 запитів до ШІ на годину", 429, "rate_limited")
    context = await research.gather(db, body.content, (c.subject_kind, c.subject_ref) if c.subject_ref else None)
    past = (await db.scalars(select(AiMessage).where(AiMessage.conversation_id == cid).order_by(AiMessage.id.desc()).limit(8))).all()
    messages = [{"role": m.role, "content": m.content} for m in reversed(past)]
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    result, meta = await ai.ask(cfg, research.SYSTEM, [*messages, {"role": "user", "content": research.prompt(body.content, context)}])
    research.check_refs(result, context)
    sources = [{"kind": x["kind"], "ref": x.get("address") or x.get("txid") or x["block"]["hash"]} for x in context]
    q = AiMessage(conversation_id=cid, role="user", content=body.content)
    db.add(q)
    await db.flush()
    a = AiMessage(conversation_id=cid, role="assistant", content=result["answer"], data=result | {"sources": sources, "usage": meta["usage"]}, model=meta["model"])
    db.add(a)
    if not past and not c.subject_ref:
        c.title = body.content[:80]
    await record(db, "ai.asked", user=user, object_type="ai", object_id=cid, details={"provider": cfg.provider, "model": meta["model"], "sources": [s["ref"] for s in sources]}, ip=ip)
    await db.commit()
    return [msg_view(q), msg_view(a)]


# --- налаштування ---------------------------------------------------------------------


@router.get("/settings/ai", tags=["settings"])
async def ai_settings(db: DB, _: User = Depends(admin)):
    cfg, origin = await research.load_config(db)
    return {"provider": cfg.provider, "model": cfg.model, "base_url": cfg.base_url, "has_key": bool(cfg.api_key), "origin": origin, "problem": cfg.problem}


class AiIn(BaseModel):
    provider: Literal["anthropic", "openai"]
    model: str | None = Field(None, max_length=100)
    base_url: str | None = Field(None, max_length=300, pattern=r"^https?://")
    api_key: str | None = Field(None, max_length=400)  # None: лишити попередній


@router.put("/settings/ai", tags=["settings"])
async def save_ai(body: AiIn, db: DB, ip: IP, user: User = Depends(admin)):
    old, _o = await research.load_config(db)
    target = ai.AiConfig(body.provider, None, body.model, body.base_url, 1).base_url
    if body.api_key is None and old.api_key and target != old.base_url:
        raise AppError("Адресу сервісу змінено: введіть ключ API для нового сервісу")
    vals = {"ai_provider": body.provider, "ai_model": body.model or "", "ai_base_url": body.base_url or ""}
    if body.api_key is not None:
        vals["ai_api_key"] = body.api_key.strip()
    for k, v in vals.items():
        await db.merge(AppSetting(key=k, value=seal(v.encode(), f"setting:{k}"), updated_at=datetime.now(UTC), updated_by=user.id))
    await record(db, "settings.ai_updated", user=user, details={"provider": body.provider, "model": body.model, "key_changed": body.api_key is not None}, ip=ip)
    await db.commit()
    return await ai_settings(db, user)


@router.delete("/settings/ai", tags=["settings"])
async def reset_ai(db: DB, ip: IP, user: User = Depends(admin)):
    await db.execute(delete(AppSetting).where(AppSetting.key.in_(research.KEYS)))
    await record(db, "settings.ai_reset", user=user, ip=ip)
    await db.commit()
    return await ai_settings(db, user)


@router.post("/settings/ai/test", tags=["settings"])
async def test_ai(db: DB, _: User = Depends(admin)):
    cfg, _o = await research.load_config(db)
    result, meta = await ai.ask(cfg, research.SYSTEM, [{"role": "user", "content": research.prompt("Підтвердь одним реченням, що з'єднання працює. Фактів і припущень не додавай.", [])}])
    return {"ok": True, "answer": result["answer"], "model": meta["model"]}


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
