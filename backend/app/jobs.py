"""Черга: стан завдань зберігає PostgreSQL, Redis лише будить воркера."""

import uuid

import redis.asyncio as redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .cache import get_redis
from .models import Job, User

QUEUE = "lbr:jobs"


async def enqueue(db: AsyncSession, kind: str, payload: dict, user: User | None) -> Job:
    """Не дублює однакове завдання, яке вже чекає або виконується. Комітить транзакцію."""
    same = await db.scalar(select(Job).where(Job.kind == kind, Job.payload == payload, Job.status.in_(("queued", "running"))).limit(1))
    if same:
        await db.commit()
        return same
    job = Job(id=uuid.uuid4(), kind=kind, payload=payload, created_by=user.id if user else None)
    db.add(job)
    await db.commit()
    try:
        await get_redis().lpush(QUEUE, "1")
    except redis.RedisError:
        pass  # воркер усе одно перевіряє таблицю раз на кілька секунд
    return job


def view(j: Job) -> dict:
    return {"id": j.id, "kind": j.kind, "status": j.status, "error": j.error, "payload": j.payload, "created_at": j.created_at,
            "started_at": j.started_at, "finished_at": j.finished_at}
