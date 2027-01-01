import csv
import io
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..audit import record
from ..chain import analysis as an
from ..chain.address import HEX64, TYPE_NAMES, detect, to_script
from ..chain.service import get_chain
from ..errors import AppError, NotFound
from ..jobs import enqueue, view
from ..models import Job, Lookup, User
from ..security import analyst, current_user
from .deps import DB, IP, page

router = APIRouter(tags=["chain"])


async def remember(db, user: User, kind: str, query: str, source: str, summary: dict) -> None:
    """Повторний перегляд того самого об'єкта оновлює запис, а не створює новий."""
    row = await db.scalar(select(Lookup).where(Lookup.user_id == user.id, Lookup.kind == kind, Lookup.query == query).order_by(Lookup.created_at.desc()).limit(1))
    if row:
        row.summary, row.source, row.created_at = summary, source, datetime.now().astimezone()
    else:
        db.add(Lookup(user_id=user.id, kind=kind, query=query, network=get_chain().net, source=source, summary=summary))
    await db.commit()


@router.get("/chain/overview")
async def overview(_: User = Depends(current_user)):
    return await get_chain().overview()


@router.get("/chain/search")
async def search(q: str = Query(min_length=1, max_length=120), _: User = Depends(current_user)):
    chain, q = get_chain(), q.strip()
    kind = detect(q, chain.net)
    if HEX64.match(q):
        for k in (kind, "tx" if kind == "block" else "block"):
            try:
                await (chain.block(q.lower()) if k == "block" else chain.tx(q))
                return {"kind": k, "ref": q.lower()}
            except NotFound:
                continue
        raise NotFound("Немає ні транзакції, ні блока з таким гешем")
    return {"kind": kind, "ref": q}


@router.get("/chain/block/{ref}")
async def block(ref: str, db: DB, user: User = Depends(current_user)):
    if not (ref.isdigit() and len(ref) <= 8 or HEX64.match(ref)):
        raise AppError("Вкажіть висоту або геш блока")
    b = await get_chain().block(ref)
    await remember(db, user, "block", str(b["height"]), b["source"], {"time": b["time"], "tx_count": b["tx_count"]})
    return b


@router.get("/chain/block/{block_hash}/txs")
async def block_txs(block_hash: str, start: int = Query(0, ge=0, multiple_of=25), _: User = Depends(current_user)):
    if not HEX64.match(block_hash):
        raise AppError("Вкажіть геш блока")
    txs = await get_chain().block_txs(block_hash, start)
    return [{"txid": t["txid"], "coinbase": t["vin"][0]["coinbase"], "inputs": len(t["vin"]), "outputs": len(t["vout"]), "fee": t["fee"],
             "value": sum(o["value"] for o in t["vout"]), "vsize": -(-t["weight"] // 4)} for t in txs]


def _txid(v: str) -> str:
    if not HEX64.match(v):
        raise AppError("Txid складається з 64 символів 0–9 та a–f")
    return v.lower()


@router.get("/chain/tx/{txid}")
async def tx(txid: str, db: DB, user: User = Depends(current_user)):
    chain = get_chain()
    t = await chain.tx(_txid(txid))
    a = an.tx_analysis(t, await chain.height())
    for o in t["vout"]:
        o["type_name"] = TYPE_NAMES[o["type"]]
    try:
        spends = await chain.outspends(t)
    except AppError:
        spends = None
    await remember(db, user, "tx", t["txid"], t["source"], {"value": a["total_out"], "time": t["status"]["time"], "height": t["status"]["height"]})
    return {"tx": t, "analysis": a, "outspends": spends}


@router.get("/chain/tx/{txid}/graph")
async def graph(txid: str, _: User = Depends(current_user)):
    return await an.tx_graph(get_chain(), _txid(txid))


@router.get("/chain/address/{address}")
async def address(address: str, db: DB, user: User = Depends(current_user)):
    info = await get_chain().address(db, address)
    await remember(db, user, "address", address, info["source"], {"confirmed": info["confirmed"], "tx_count": info["tx_count"], "type": info["type_name"]})
    return info


@router.post("/chain/address/{address}/scan", status_code=202)
async def scan(address: str, db: DB, ip: IP, user: User = Depends(analyst)):
    chain = get_chain()
    to_script(address, chain.net)
    if not chain.core:
        raise AppError("Сканування потребує власного вузла Bitcoin Core (BITCOIN_RPC_URL)")
    await record(db, "chain.scan_requested", user=user, object_type="address", object_id=address, ip=ip)
    return view(await enqueue(db, "scan_address", {"address": address}, user))


@router.get("/chain/address/{address}/analysis")
async def address_analysis(address: str, db: DB, _: User = Depends(current_user)):
    chain = get_chain()
    info = await chain.address(db, address)
    return an.address_analysis(address, info["type"], await chain.history(db, address), info)


async def _rows(db, address, direction, min_sats, since, until):
    hist = await get_chain().history(db, address)
    ts = lambda d: int(d.timestamp()) if d else None  # noqa: E731
    return an.filter_entries([an.entry(t, address) for t in hist["txs"]], direction, min_sats, ts(since), ts(until)), hist


@router.get("/chain/address/{address}/txs")
async def address_txs(
    address: str, db: DB, _: User = Depends(current_user), direction: Literal["in", "out"] | None = None, min_sats: int | None = Query(None, ge=0),
    since: datetime | None = None, until: datetime | None = None, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=200),
):
    rows, hist = await _rows(db, address, direction, min_sats, since, until)
    return {"items": rows[offset : offset + limit], "matched": len(rows), "loaded": len(hist["txs"]), "total": hist["total"], "complete": hist["complete"]}


@router.get("/chain/address/{address}/txs.csv")
async def address_csv(
    address: str, db: DB, _: User = Depends(current_user), direction: Literal["in", "out"] | None = None, min_sats: int | None = None,
    since: datetime | None = None, until: datetime | None = None,
):
    rows, _h = await _rows(db, address, direction, min_sats, since, until)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["txid", "time_utc", "height", "direction", "received_sats", "spent_sats", "delta_sats"])
    for r in rows:
        w.writerow([r["txid"], datetime.fromtimestamp(r["time"], UTC).isoformat() if r["time"] else "", r["height"] or "", r["direction"], r["received"], r["spent"], r["delta"]])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{address}.csv"'})


@router.get("/chain/address/{address}/utxos")
async def address_utxos(address: str, db: DB, _: User = Depends(current_user)):
    chain = get_chain()
    _spk, kind = to_script(address, chain.net)
    try:
        rate = (await chain.fees()).get("medium")
    except AppError:
        rate = None
    return an.utxo_analysis(kind, await chain.utxos(db, address), rate)


@router.get("/chain/fees")
async def fees(_: User = Depends(current_user)):
    return await get_chain().fees()


class CompareIn(BaseModel):
    addresses: list[str] = Field(min_length=1, max_length=25)


@router.post("/research/compare")
async def compare(body: CompareIn, db: DB, _: User = Depends(current_user)):
    """Зіставляє історію кількох адрес. Помилка однієї адреси не зупиняє решту."""
    chain, out = get_chain(), []
    for a in dict.fromkeys(x.strip() for x in body.addresses if x.strip()):
        try:
            info = await chain.address(db, a)
            r = an.address_analysis(a, info["type"], await chain.history(db, a), info)
            st = r["stats"]
            out.append({"address": a, "ok": True, "type": info["type_name"], "confirmed": info["confirmed"], "received": info["received"], "tx_count": info["tx_count"],
                        "first_seen": st["first_seen"] and st["first_seen"]["time"], "last_seen": st["last_seen"] and st["last_seen"]["time"],
                        "last_spent": st["last_spent"] and st["last_spent"]["time"], "idle_seconds": st["idle_seconds"], "pubkey_exposed": st["pubkey_exposed"],
                        "complete": r["complete"], "cluster": [c["address"] for c in r["cluster"]], "counterparties": [c["address"] for c in r["counterparties"]]})
        except AppError as exc:
            out.append({"address": a, "ok": False, "error": exc.message, "code": exc.code})
    good = [x for x in out if x["ok"]]
    links = []
    for i, x in enumerate(good):
        for y in good[i + 1 :]:
            if y["address"] in x["cluster"]:
                links.append({"a": x["address"], "b": y["address"], "kind": "shared_input"})
            elif y["address"] in x["counterparties"] or x["address"] in y["counterparties"]:
                links.append({"a": x["address"], "b": y["address"], "kind": "payment"})
    for x in good:
        x.pop("cluster"), x.pop("counterparties")
    return {"items": out, "links": links}


@router.get("/research/lookups")
async def lookups(
    db: DB, user: User = Depends(current_user), kind: Literal["address", "tx", "block"] | None = None, saved: bool | None = None,
    q: str | None = None, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
):
    s = select(Lookup).where(Lookup.user_id == user.id).order_by(Lookup.created_at.desc())
    if kind:
        s = s.where(Lookup.kind == kind)
    if saved is not None:
        s = s.where(Lookup.saved == saved)
    if q:
        s = s.where(Lookup.query.icontains(q, autoescape=True) | Lookup.note.icontains(q, autoescape=True))
    rows, total = await page(db, s, offset, limit)
    return {"total": total, "items": [{"id": r.id, "kind": r.kind, "query": r.query, "source": r.source, "summary": r.summary, "note": r.note,
                                       "saved": r.saved, "created_at": r.created_at} for r in rows]}


class LookupPatch(BaseModel):
    saved: bool | None = None
    note: str | None = Field(None, max_length=4000)


@router.patch("/research/lookups/{lid}")
async def patch_lookup(lid: UUID, body: LookupPatch, db: DB, user: User = Depends(current_user)):
    r = await db.get(Lookup, lid)
    if not r or r.user_id != user.id:
        raise NotFound("Запис не знайдено")
    if body.saved is not None:
        r.saved = body.saved
    if body.note is not None:
        r.note = body.note or None
    await db.commit()
    return {"ok": True}


@router.get("/jobs/{jid}")
async def job(jid: UUID, db: DB, _: User = Depends(current_user)):
    j = await db.get(Job, jid)
    if not j:
        raise NotFound("Завдання не знайдено")
    return view(j)
