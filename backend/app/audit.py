"""Журнал аудиту: лише додавання, кожен запис містить геш попереднього."""

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AuditEvent, User

GENESIS = "0" * 64
_LOCK = 0x4C42_5241


def _digest(prev: str, at: datetime, actor_id, actor, action, otype, oid, details, ip) -> str:
    body = json.dumps(
        [prev, at.astimezone(UTC).isoformat(timespec="microseconds"), str(actor_id) if actor_id else None,
         actor, action, otype, oid, details, ip],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(body.encode()).hexdigest()


async def record(
    db: AsyncSession, action: str, *, user: User | None = None, actor: str | None = None,
    object_type: str | None = None, object_id: object = None, details: dict | None = None, ip: str | None = None,
) -> AuditEvent:
    """Додає подію в поточну транзакцію: дія та її запис зберігаються разом або ніяк."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK})
    prev = await db.scalar(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)) or GENESIS
    details = json.loads(json.dumps(details or {}, default=str))
    at = datetime.now(UTC)
    who, who_id = (user.email, user.id) if user else (actor or "система", None)
    oid = str(object_id) if object_id is not None else None
    event = AuditEvent(
        at=at, actor_id=who_id, actor=who, action=action, object_type=object_type, object_id=oid, details=details,
        ip=ip, prev_hash=prev, hash=_digest(prev, at, who_id, who, action, object_type, oid, details, ip),
    )
    db.add(event)
    await db.flush()
    return event


async def verify_chain(db: AsyncSession) -> dict:
    prev, count = GENESIS, 0
    rows = await db.stream_scalars(select(AuditEvent).order_by(AuditEvent.id).execution_options(yield_per=500))
    async for e in rows:
        expected = _digest(prev, e.at, e.actor_id, e.actor, e.action, e.object_type, e.object_id, e.details, e.ip)
        if e.prev_hash != prev or e.hash != expected:
            return {"ok": False, "checked": count, "broken_at": e.id}
        prev, count = e.hash, count + 1
    return {"ok": True, "checked": count, "head": prev}


def parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None
