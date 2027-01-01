import base64
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..audit import record
from ..chain.service import get_chain
from ..config import get_settings
from ..errors import AppError, Conflict, Forbidden, NotFound
from ..models import Asset, TxDraft, User
from ..security import analyst, current_user, step_up
from ..wallet import psbt as px
from .assets import get_asset
from .clients import active_authorization
from .deps import DB, IP

router = APIRouter(tags=["transactions"])
MAX_FEE_SHARE = 0.25


async def eligible(db, a: Asset):
    """Умови, без яких транзакція не готується, не затверджується й не надсилається."""
    if a.archived:
        raise Conflict("Актив в архіві")
    if a.ownership != "verified":
        raise Forbidden("Спершу доведіть володіння адресою підписом повідомлення")
    if not a.client_id:
        return None
    auth = await active_authorization(db, a.client_id, a.case_id)
    if not auth:
        raise Forbidden("Клієнт не має підтвердженого чинного повноваження")
    return auth


def view(t: TxDraft, a: Asset | None = None, users: dict | None = None, full: bool = False) -> dict:
    out = {"id": t.id, "asset_id": t.asset_id, "asset_label": a and a.label, "source": a and a.address, "network": t.network, "status": t.status, "destination": t.destination,
           "amount": t.amount, "fee": t.fee, "fee_rate": t.fee_rate, "vsize": t.vsize, "change": t.change, "purpose": t.purpose, "txid": t.txid, "block_height": t.block_height,
           "approved_at": t.approved_at, "signed_at": t.signed_at, "broadcast_at": t.broadcast_at, "reject_reason": t.reject_reason, "created_at": t.created_at, "created_by": t.created_by}
    if full:
        names = users or {}
        out |= {"inputs": t.inputs, "info": px.describe(t.psbt), "created_by_name": names.get(t.created_by), "approved_by_name": names.get(t.approved_by), "broadcast_by_name": names.get(t.broadcast_by),
                # До затвердження PSBT не видається, щоб його не підписали передчасно.
                "psbt": t.psbt if t.status in ("approved", "signed", "broadcast", "confirmed") else None}
    return out


async def _get(db, tid: UUID, lock: bool = False) -> TxDraft:
    t = await db.get(TxDraft, tid, with_for_update=lock)
    if not t:
        raise NotFound("Транзакцію не знайдено")
    return t


async def _full(db, t: TxDraft) -> dict:
    names = dict((await db.execute(select(User.id, User.name))).all())
    return view(t, await get_asset(db, t.asset_id), names, True)


@router.get("/transactions")
async def listing(db: DB, _: User = Depends(current_user)):
    rows = await db.execute(select(TxDraft, Asset).join(Asset, Asset.id == TxDraft.asset_id).order_by(TxDraft.created_at.desc()).limit(300))
    return [view(t, a) for t, a in rows]


class DraftIn(BaseModel):
    asset_id: UUID
    destination: str = Field(max_length=100)
    amount_sats: int | None = Field(None, gt=0, le=21_000_000 * 100_000_000)  # None: увесь залишок
    fee_rate: float = Field(gt=0, le=2000)
    utxos: list[str] | None = Field(None, max_length=200)
    purpose: str = Field(min_length=3, max_length=2000)


async def _plan(db, body: DraftIn):
    a, chain = await get_asset(db, body.asset_id), get_chain()
    auth = await eligible(db, a)
    minimum = (await chain.fees()).get("minimum") or 0
    if body.fee_rate < minimum:
        raise AppError(f"Ставка нижча за мінімальну, яку зараз приймає мережа: {minimum} сат/vB")
    dest = body.destination.strip()
    u = await chain.utxos(db, a.address, fresh=True)
    busy = set()
    for t in await db.scalars(select(TxDraft).where(TxDraft.asset_id == a.id, TxDraft.status.in_(("draft", "approved", "signed")))):
        busy |= {f"{i['txid']}:{i['vout']}" for i in t.inputs}
    # Винагороду майнера мережа дозволяє витрачати лише після 100 підтверджень.
    free = [x for x in u["items"] if f"{x['txid']}:{x['vout']}" not in busy and not (x["coinbase"] and u["height"] - x["height"] < 99)]
    if not free and u["items"]:
        raise Conflict("Вільних виходів немає: вони зайняті іншими незавершеними переказами або це незріла винагорода майнера")
    p = px.plan(a.script_type, a.address, dest, a.network, free, body.amount_sats, body.fee_rate, body.utxos)
    return a, auth, dest, p, u


@router.post("/transactions/preview")
async def preview(body: DraftIn, db: DB, _: User = Depends(analyst)):
    a, _auth, dest, p, _u = await _plan(db, body)
    return {"source": a.address, "destination": dest, "amount": p["amount"], "fee": p["fee"], "change": p["change"], "vsize": p["vsize"], "inputs": p["inputs"],
            "high_fee": p["fee"] > p["amount"] * MAX_FEE_SHARE}


@router.post("/transactions", status_code=201)
async def create(body: DraftIn, db: DB, ip: IP, user: User = Depends(analyst)):
    a, auth, dest, p, u = await _plan(db, body)
    pub = bytes.fromhex(a.ownership_pubkey) if a.ownership_pubkey else None
    raw = await px.build(get_chain(), a.script_type, p, u["height"], pub)
    t = TxDraft(asset_id=a.id, authorization_id=auth and auth.id, network=a.network, destination=dest, amount=p["amount"], fee=p["fee"], fee_rate=round(p["fee"] / p["vsize"], 3), vsize=p["vsize"],
                change=p["change"], inputs=[{k: x[k] for k in ("txid", "vout", "value")} for x in p["inputs"]], purpose=body.purpose, psbt=raw, created_by=user.id)
    db.add(t)
    await db.flush()
    await record(db, "tx.drafted", user=user, object_type="transaction", object_id=t.id, details={"asset": a.id, "destination": dest, "amount": t.amount, "fee": t.fee}, ip=ip)
    await db.commit()
    return await _full(db, t)


@router.get("/transactions/{tid}")
async def detail(tid: UUID, db: DB, _: User = Depends(current_user)):
    return await _full(db, await _get(db, tid))


class ApproveIn(BaseModel):
    password: str
    code: str | None = None
    destination_tail: str = Field(min_length=6, max_length=6)


def _check_tail(t: TxDraft, tail: str) -> None:
    if t.destination[-6:] != tail.strip():
        raise AppError("Останні 6 символів адреси отримувача не збігаються")


@router.post("/transactions/{tid}/approve")
async def approve(tid: UUID, body: ApproveIn, db: DB, ip: IP, user: User = Depends(analyst)):
    t = await _get(db, tid, True)
    if t.status != "draft":
        raise Conflict("Затвердити можна лише чернетку")
    await eligible(db, await get_asset(db, t.asset_id))
    if get_settings().tx_require_second_approver and t.created_by == user.id:
        raise Forbidden("Транзакцію має затвердити інша людина, а не її автор")
    _check_tail(t, body.destination_tail)
    await step_up(user, body.password, body.code)
    t.status, t.approved_by, t.approved_at = "approved", user.id, datetime.now(UTC)
    await record(db, "tx.approved", user=user, object_type="transaction", object_id=t.id, details={"destination": t.destination, "amount": t.amount, "fee": t.fee}, ip=ip)
    await db.commit()
    return await _full(db, t)


@router.get("/transactions/{tid}/psbt")
async def download(tid: UUID, db: DB, ip: IP, user: User = Depends(analyst), format: Literal["base64", "binary"] = "binary"):
    t = await _get(db, tid)
    if t.status not in ("approved", "signed"):
        raise Conflict("PSBT доступний після затвердження")
    await record(db, "tx.psbt_downloaded", user=user, object_type="transaction", object_id=t.id, ip=ip)
    await db.commit()
    if format == "base64":
        return Response(t.psbt, media_type="text/plain")
    return Response(base64.b64decode(t.psbt), media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{str(t.id)[:8]}.psbt"'})


class SignedIn(BaseModel):
    signed: str = Field(min_length=20, max_length=4_000_000)


@router.post("/transactions/{tid}/signed")
async def signed(tid: UUID, body: SignedIn, db: DB, ip: IP, user: User = Depends(analyst)):
    from ..secret_guard import find_secret

    t = await _get(db, tid, True)
    if t.status != "approved":
        raise Conflict("Підпис приймається лише для затвердженої транзакції")
    if len(body.signed) < 200 and (what := find_secret(body.signed)):
        raise AppError(f"Це {what}, а не підписана транзакція. Дані не збережено. Вважайте цей ключ розкритим", 422, "secret_detected")
    res = px.verify_signed(t.psbt, body.signed)
    check = await get_chain().test_accept(res["raw"])
    if check and not check["allowed"]:
        raise AppError(f"Підписи дійсні, але вузол не прийме транзакцію: {check['reason']}", 422, "rejected")
    t.status, t.signed_tx, t.txid, t.signed_at = "signed", res["raw"], res["txid"], datetime.now(UTC)
    await record(db, "tx.signed", user=user, object_type="transaction", object_id=t.id, details={"txid": t.txid, "node_checked": bool(check)}, ip=ip)
    await db.commit()
    return await _full(db, t)


@router.post("/transactions/{tid}/broadcast")
async def broadcast(tid: UUID, body: ApproveIn, db: DB, ip: IP, user: User = Depends(analyst)):
    if not get_settings().tx_broadcast_enabled:
        raise Forbidden("Надсилання вимкнено (TX_BROADCAST_ENABLED). Завантажте підписану транзакцію й надішліть її власними засобами")
    t = await _get(db, tid, True)
    if t.status != "signed":
        raise Conflict("Надіслати можна лише підписану транзакцію")
    await eligible(db, await get_asset(db, t.asset_id))
    _check_tail(t, body.destination_tail)
    await step_up(user, body.password, body.code)
    chain = get_chain()
    try:
        txid, via = await chain.broadcast(t.signed_tx)
    except AppError:
        # Мережа могла прийняти транзакцію раніше, а відповідь загубилася: тоді вона вже відома.
        try:
            txid, via = (await chain.tx(t.txid))["txid"], "already_known"
        except AppError:
            txid = None
        if not txid:
            raise
    if txid != t.txid:
        raise AppError("Мережа повернула інший txid. Перевірте транзакцію вручну", 502, "bad_source")
    t.status, t.broadcast_by, t.broadcast_at = "broadcast", user.id, datetime.now(UTC)
    await record(db, "tx.broadcast", user=user, object_type="transaction", object_id=t.id, details={"txid": txid, "via": via}, ip=ip)
    await db.commit()
    return await _full(db, t)


@router.get("/transactions/{tid}/raw")
async def raw(tid: UUID, db: DB, _: User = Depends(analyst)):
    t = await _get(db, tid)
    if not t.signed_tx:
        raise Conflict("Підписаної транзакції ще немає")
    return Response(t.signed_tx, media_type="text/plain")


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


@router.post("/transactions/{tid}/reject")
async def reject(tid: UUID, body: RejectIn, db: DB, ip: IP, user: User = Depends(analyst)):
    t = await _get(db, tid, True)
    if t.status not in ("draft", "approved", "signed"):
        raise Conflict("Цю транзакцію вже не можна скасувати")
    t.status, t.reject_reason = "rejected", body.reason
    await record(db, "tx.rejected", user=user, object_type="transaction", object_id=t.id, details={"reason": body.reason}, ip=ip)
    await db.commit()
    return await _full(db, t)


