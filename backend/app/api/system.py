import asyncio
import logging
import time

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select, text

from ..ai.research import load_config
from ..cache import get_redis
from ..chain.service import get_chain
from ..config import get_settings
from ..db import SessionLocal
from ..errors import AppError
from ..models import Asset, Case, Evidence, Job, TxDraft, User
from ..security import current_user
from ..worker import HEARTBEAT
from .deps import DB

router = APIRouter(tags=["system"])


async def _timed(fn) -> dict:
    t = time.perf_counter()
    try:
        extra = await asyncio.wait_for(fn(), 12)
        return {"ok": True, "ms": round((time.perf_counter() - t) * 1000), **(extra or {})}
    except AppError as exc:
        return {"ok": False, "error": exc.message}
    except TimeoutError:
        return {"ok": False, "error": "Немає відповіді за 12 секунд"}
    except Exception as exc:
        logging.getLogger("status").warning("check failed: %s", type(exc).__name__)
        return {"ok": False, "error": "Немає з'єднання"}


async def _pg():
    async with SessionLocal() as s:
        await s.execute(text("SELECT 1"))


async def _redis():
    await get_redis().ping()


async def _worker():
    beat = await get_redis().get(HEARTBEAT)
    if not beat:
        raise AppError("Фоновий процес не запущено")
    return {"seen_seconds_ago": int(time.time()) - int(beat)}


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(response: Response):
    pg, rd = await asyncio.gather(_timed(_pg), _timed(_redis))
    ok = pg["ok"] and rd["ok"]
    response.status_code = 200 if ok else 503
    return {"status": "ok" if ok else "degraded", "postgres": pg["ok"], "redis": rd["ok"]}


@router.get("/status")
async def status(db: DB, _: User = Depends(current_user)):
    chain, s = get_chain(), get_settings()
    off = {"ok": None, "error": "Не налаштовано"}

    async def skip():
        return off

    pg, rd, wk, core, esp = await asyncio.gather(
        _timed(_pg), _timed(_redis), _timed(_worker),
        _timed(chain.core.status) if chain.core else skip(), _timed(chain.esplora.status) if chain.esplora else skip(),
    )
    if core.get("ok") and core["chain"] != s.bitcoin_network:
        core = core | {"ok": False, "error": f"Вузол працює в мережі {core['chain']}, а платформа налаштована на {s.bitcoin_network}"}
    cfg, _origin = await load_config(db)
    ai = {"ok": None, "error": cfg.problem} if cfg.problem else {"ok": True, "configured": True, "provider": cfg.provider, "model": cfg.model}
    return {"network": s.bitcoin_network, "mode": s.chain_backend, "postgres": pg, "redis": rd, "worker": wk, "core": core, "esplora": esp, "ai": ai,
            "broadcast_enabled": s.tx_broadcast_enabled, "second_approver": s.tx_require_second_approver, "max_upload_mb": s.max_upload_mb}


@router.get("/counts")
async def counts(db: DB, _: User = Depends(current_user)):
    async def n(model, *where):
        return await db.scalar(select(func.count()).select_from(model).where(*where))

    return {
        "assets": await n(Asset, ~Asset.archived), "assets_verified": await n(Asset, ~Asset.archived, Asset.ownership == "verified"),
        "cases_open": await n(Case, Case.status == "open"), "evidence": await n(Evidence, Evidence.purpose == "evidence"),
        "wallets": await n(Evidence, Evidence.is_wallet), "tx_pending": await n(TxDraft, TxDraft.status.in_(("draft", "approved", "signed"))),
        "jobs_active": await n(Job, Job.status.in_(("queued", "running"))),
    }
