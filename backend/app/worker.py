"""Фоновий процес: аналіз доказів, сканування адрес вузлом, моніторинг балансів і підтверджень."""

import asyncio
import logging
import signal
from datetime import UTC, datetime, timedelta
from uuid import UUID

import redis.asyncio as redis
from sqlalchemy import select, text, update

from .audit import record
from .cache import get_redis
from .chain.service import get_chain
from .config import get_settings
from .db import SessionLocal
from .errors import AppError, NotFound
from .forensics import analyzer, store
from .jobs import QUEUE
from .logs import log, setup_logging
from .models import AddressScan, Asset, BalanceSnapshot, Evidence, Job, TxDraft
from .vault import VaultError

HEARTBEAT = "lbr:worker:heartbeat"


async def analyze_evidence(payload: dict) -> dict:
    async with SessionLocal() as db:
        e = await db.get(Evidence, UUID(payload["evidence_id"]))
        if not e:
            raise NotFound("Доказ не знайдено")
        try:
            data = await asyncio.to_thread(store.load, e)
            result = await asyncio.to_thread(analyzer.analyze, data, e.name)
        except (VaultError, AppError) as exc:
            e.status, e.error = "failed", str(exc)
            await record(db, "evidence.analysis_failed", object_type="evidence", object_id=e.id, details={"error": str(exc)})
            await db.commit()
            return {"status": "failed"}
        if result["hashes"]["sha256"] != e.sha256:
            e.status, e.error = "failed", "SHA-256 не збігається: файл змінено у сховищі"
        else:
            w = result["wallet"]
            e.status, e.error, e.analysis = "analyzed", None, result
            e.kind, e.is_wallet = (w["format"] if w else result["type"]), bool(w)
        await record(db, "evidence.analyzed", object_type="evidence", object_id=e.id, details={"kind": e.kind, "status": e.status})
        await db.commit()
        return {"status": e.status, "kind": e.kind}


async def scan_address(payload: dict) -> dict:
    chain = get_chain()
    out = await chain.run_core_scan(payload["address"])
    async with SessionLocal() as db:
        db.add(AddressScan(address=payload["address"], network=chain.net, **out))
        await db.commit()
    return {"height": out["height"], "has_history": out["has_history"]}


HANDLERS = {"analyze_evidence": analyze_evidence, "scan_address": scan_address}


async def claim() -> Job | None:
    async with SessionLocal() as db:
        job = await db.scalar(select(Job).where(Job.status == "queued").order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
        if not job:
            return None
        job.status, job.started_at, job.attempts = "running", datetime.now(UTC), job.attempts + 1
        await db.commit()
        return job


async def run(job: Job) -> None:
    status, error, result = "done", None, None
    try:
        result = await HANDLERS[job.kind](job.payload)
    except AppError as exc:
        status, error = "failed", exc.message
    except Exception:
        logging.getLogger("worker").exception("job failed", extra={"ctx": {"job": str(job.id), "kind": job.kind}})
        status, error = "failed", "Внутрішня помилка під час виконання завдання"
    async with SessionLocal() as db:
        await db.execute(update(Job).where(Job.id == job.id).values(status=status, error=error, result=result, finished_at=datetime.now(UTC)))
        await db.commit()
    log("worker", "job finished", job=str(job.id), kind=job.kind, status=status)


async def consume(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if job := await claim():
                await run(job)
                continue
            try:
                await get_redis().brpop(QUEUE, timeout=3)
            except redis.RedisError:
                await asyncio.sleep(3)
        except Exception:
            logging.getLogger("worker").exception("queue error")
            await asyncio.sleep(5)


async def snapshot_assets() -> None:
    chain = get_chain()
    if not chain.configured:
        return
    async with SessionLocal() as db:
        assets = (await db.scalars(select(Asset).where(Asset.monitor, ~Asset.archived, Asset.network == chain.net))).all()
    for a in assets:
        try:
            async with SessionLocal() as db:
                if chain.esplora:
                    d = await chain.address(db, a.address)
                    vals = {"confirmed": d["confirmed"], "unconfirmed": d["unconfirmed"], "utxo_count": d["utxo_count"], "height": d["height"],
                            "source": "esplora"}
                else:
                    u = await chain.utxos(db, a.address, fresh=True)
                    vals = {"confirmed": sum(x["value"] for x in u["items"]), "unconfirmed": 0, "utxo_count": len(u["items"]),
                            "height": u["height"], "source": "core"}
                last = await db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.asset_id == a.id).order_by(BalanceSnapshot.id.desc()).limit(1))
                if last and last.confirmed != vals["confirmed"]:
                    await record(db, "asset.balance_changed", object_type="asset", object_id=a.id,
                                 details={"address": a.address, "before": last.confirmed, "after": vals["confirmed"], "height": vals["height"]})
                db.add(BalanceSnapshot(asset_id=a.id, **vals))
                await db.commit()
        except AppError as exc:
            log("worker", "snapshot skipped", logging.WARNING, asset=str(a.id), reason=exc.message)


async def track_transactions() -> None:
    chain = get_chain()
    async with SessionLocal() as db:
        for d in (await db.scalars(select(TxDraft).where(TxDraft.status == "broadcast"))).all():
            try:
                t = await chain.tx(d.txid)
            except AppError:
                continue
            if t["status"]["confirmed"]:
                d.status, d.block_height = "confirmed", t["status"]["height"]
                await record(db, "tx.confirmed", object_type="transaction", object_id=d.id, details={"txid": d.txid, "height": d.block_height})
                await db.commit()


async def periodic(stop: asyncio.Event) -> None:
    next_snapshot = 0.0
    loop = asyncio.get_running_loop()
    while not stop.is_set():
        try:
            await get_redis().set(HEARTBEAT, int(datetime.now(UTC).timestamp()), ex=120)
            await track_transactions()
            if loop.time() >= next_snapshot:
                next_snapshot = loop.time() + get_settings().monitor_interval_seconds
                await snapshot_assets()
        except Exception:
            logging.getLogger("worker").exception("periodic error")
        try:
            await asyncio.wait_for(stop.wait(), 20)
        except TimeoutError:
            pass


async def main() -> None:
    setup_logging(get_settings().log_level)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with SessionLocal() as db:
        await db.execute(text("SELECT 1"))
        # Завдання, які обірвав перезапуск, повертаються в чергу; після третьої спроби позначаються невдалими.
        stale = datetime.now(UTC) - timedelta(seconds=1)
        await db.execute(update(Job).where(Job.status == "running", Job.started_at < stale, Job.attempts < 3).values(status="queued"))
        await db.execute(update(Job).where(Job.status == "running").values(status="failed", error="Перервано перезапуском", finished_at=datetime.now(UTC)))
        await db.commit()
    log("worker", "started")
    # Два споживачі, щоб довге сканування вузла не блокувало аналіз доказів.
    await asyncio.gather(consume(stop), consume(stop), periodic(stop))
    log("worker", "stopped")


if __name__ == "__main__":
    asyncio.run(main())
