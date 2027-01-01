from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..security import client_ip

DB = Annotated[AsyncSession, Depends(get_db)]


def _ip(request: Request) -> str | None:
    return client_ip(request)


IP = Annotated[str | None, Depends(_ip)]


async def page(db: AsyncSession, stmt, offset: int, limit: int) -> tuple[list, int]:
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    return list((await db.scalars(stmt.offset(offset).limit(limit))).all()), total
