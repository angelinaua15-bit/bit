import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from ..audit import record
from ..cache import hit_limit
from ..chain.address import TYPE_NAMES, to_script
from ..chain.service import get_chain
from ..errors import AppError, Conflict, NotFound
from ..models import Asset, BalanceSnapshot, Case, Client, Evidence, OwnershipProof, TxDraft, User
from ..security import analyst, current_user
from ..wallet import message
from .clients import active_authorization
from .deps import DB, IP

router = APIRouter(tags=["assets"])
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def view(a: Asset, snap: BalanceSnapshot | None = None, **extra) -> dict:
    return {"id": a.id, "label": a.label, "address": a.address, "network": a.network, "type": a.script_type, "type_name": TYPE_NAMES[a.script_type], "client_id": a.client_id,
            "case_id": a.case_id, "evidence_id": a.evidence_id, "notes": a.notes, "monitor": a.monitor, "ownership": a.ownership, "ownership_at": a.ownership_at,
            "archived": a.archived, "created_at": a.created_at,
            "balance": snap and {"confirmed": snap.confirmed, "unconfirmed": snap.unconfirmed, "utxo_count": snap.utxo_count, "at": snap.at, "height": snap.height, "source": snap.source}, **extra}


async def get_asset(db, aid: UUID) -> Asset:
    a = await db.get(Asset, aid)
    if not a:
        raise NotFound("Актив не знайдено")
    return a


async def last_snapshot(db, aid: UUID) -> BalanceSnapshot | None:
    return await db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.asset_id == aid).order_by(BalanceSnapshot.id.desc()).limit(1))


@router.get("/assets")
async def assets(db: DB, _: User = Depends(current_user), archived: bool = False):
    rows = (await db.scalars(select(Asset).where(Asset.archived == archived).order_by(Asset.created_at.desc()))).all()
    latest = select(BalanceSnapshot).distinct(BalanceSnapshot.asset_id).order_by(BalanceSnapshot.asset_id, BalanceSnapshot.id.desc())
    snaps = {s.asset_id: s for s in await db.scalars(latest)}
    names = dict((await db.execute(select(Client.id, Client.name))).all())
    return [view(a, snaps.get(a.id), client_name=names.get(a.client_id)) for a in rows]


class AssetItem(BaseModel):
    address: str
    label: Label


class AssetIn(BaseModel):
    items: list[AssetItem] = Field(min_length=1, max_length=200)
    client_id: UUID | None = None
    case_id: UUID | None = None
    evidence_id: UUID | None = None
    notes: str | None = Field(None, max_length=4000)


@router.post("/assets", status_code=201)
async def create(body: AssetIn, db: DB, ip: IP, user: User = Depends(analyst)):
    net = get_chain().net
    for model, ref, name in ((Client, body.client_id, "Клієнта"), (Case, body.case_id, "Справу"), (Evidence, body.evidence_id, "Доказ")):
        if ref and not await db.get(model, ref):
            raise NotFound(f"{name} не знайдено")
    made, skipped = [], []
    for item in body.items:
        addr = item.address.strip()
        addr = addr.lower() if addr.lower().startswith(("bc1", "tb1", "bcrt1")) else addr
        _spk, kind = to_script(addr, net)
        if await db.scalar(select(Asset.id).where(Asset.address == addr, Asset.network == net)):
            skipped.append(addr)
            continue
        a = Asset(address=addr, label=item.label, network=net, script_type=kind, client_id=body.client_id, case_id=body.case_id, evidence_id=body.evidence_id, notes=body.notes, created_by=user.id)
        db.add(a)
        await db.flush()
        made.append(a)
        await record(db, "asset.created", user=user, object_type="asset", object_id=a.id, details={"address": addr, "label": a.label}, ip=ip)
    if not made:
        raise Conflict("Ці адреси вже є в реєстрі")
    await db.commit()
    return {"created": [view(a) for a in made], "skipped": skipped}


@router.get("/assets/{aid}")
async def asset(aid: UUID, db: DB, _: User = Depends(current_user)):
    a = await get_asset(db, aid)
    client = await db.get(Client, a.client_id) if a.client_id else None
    case = await db.get(Case, a.case_id) if a.case_id else None
    snaps = (await db.scalars(select(BalanceSnapshot).where(BalanceSnapshot.asset_id == aid).order_by(BalanceSnapshot.id.desc()).limit(500))).all()
    proofs = await db.scalars(select(OwnershipProof).where(OwnershipProof.asset_id == aid).order_by(OwnershipProof.created_at.desc()).limit(20))
    txs = await db.scalars(select(TxDraft).where(TxDraft.asset_id == aid).order_by(TxDraft.created_at.desc()))
    auth = await active_authorization(db, a.client_id, a.case_id) if a.client_id else None
    return view(a, snaps[0] if snaps else None, client_name=client and client.name, case_number=case and case.number, authorized=bool(auth) if a.client_id else None,
                snapshots=[{"at": s.at, "confirmed": s.confirmed} for s in reversed(snaps)],
                proofs=[{"id": p.id, "message": p.message, "status": "expired" if p.status == "issued" and p.expires_at < datetime.now(UTC) else p.status, "method": p.method, "detail": p.detail, "signature": p.signature,
                         "expires_at": p.expires_at, "created_at": p.created_at, "verified_at": p.verified_at} for p in proofs],
                transactions=[{"id": t.id, "status": t.status, "amount": t.amount, "destination": t.destination, "created_at": t.created_at} for t in txs])


class AssetPatch(BaseModel):
    label: Label | None = None
    notes: str | None = Field(None, max_length=4000)
    client_id: UUID | None = None
    case_id: UUID | None = None
    monitor: bool | None = None
    archived: bool | None = None


@router.patch("/assets/{aid}")
async def patch(aid: UUID, body: AssetPatch, db: DB, ip: IP, user: User = Depends(analyst)):
    a = await get_asset(db, aid)
    ch = body.model_dump(exclude_unset=True)
    if ch.get("client_id") and not await db.get(Client, ch["client_id"]):
        raise NotFound("Клієнта не знайдено")
    if ch.get("case_id") and not await db.get(Case, ch["case_id"]):
        raise NotFound("Справу не знайдено")
    for k, v in ch.items():
        if v is None and k in ("label", "monitor", "archived"):
            continue
        setattr(a, k, v)
    await record(db, "asset.updated", user=user, object_type="asset", object_id=a.id, details=ch, ip=ip)
    await db.commit()
    return view(a, await last_snapshot(db, a.id))


@router.post("/assets/{aid}/refresh")
async def refresh(aid: UUID, db: DB, _: User = Depends(analyst)):
    a, chain = await get_asset(db, aid), get_chain()
    u = await chain.utxos(db, a.address, fresh=True)
    pending = sum(x["value"] for x in u["items"] if not x["confirmed"])
    s = BalanceSnapshot(asset_id=a.id, confirmed=sum(x["value"] for x in u["items"] if x["confirmed"]), unconfirmed=pending, utxo_count=len(u["items"]), height=u["height"], source=u["source"])
    db.add(s)
    await db.commit()
    return view(a, s)


# --- доказ володіння ----------------------------------------------------------------


@router.post("/assets/{aid}/proofs", status_code=201)
async def challenge(aid: UUID, db: DB, ip: IP, user: User = Depends(analyst)):
    a = await get_asset(db, aid)
    if a.script_type not in ("p2pkh", "p2sh", "p2wpkh", "p2tr"):
        raise AppError("Для цього типу адреси підпис повідомлення поки не підтримується")
    expires = datetime.now(UTC) + timedelta(hours=72)
    text = f"LOST BITCOIN RESEARCH ownership proof | address {a.address} | nonce {secrets.token_hex(16)} | valid until {expires:%Y-%m-%d %H:%M} UTC"
    p = OwnershipProof(asset_id=a.id, message=text, expires_at=expires, created_by=user.id)
    db.add(p)
    await db.flush()
    await record(db, "ownership.challenge_issued", user=user, object_type="asset", object_id=a.id, details={"proof": p.id}, ip=ip)
    await db.commit()
    return {"id": p.id, "message": text, "expires_at": expires}


class SignatureIn(BaseModel):
    signature: str = Field(min_length=10, max_length=20000)


@router.post("/proofs/{pid}/verify")
async def verify(pid: UUID, body: SignatureIn, db: DB, ip: IP, user: User = Depends(analyst)):
    from ..secret_guard import find_secret

    p = await db.get(OwnershipProof, pid, with_for_update=True)
    if not p:
        raise NotFound("Запит на підпис не знайдено")
    if p.status == "verified":
        raise Conflict("Цей запит уже підтверджено")
    if p.expires_at < datetime.now(UTC):
        raise Conflict("Строк дії запиту минув. Створіть новий")
    if what := find_secret(body.signature):
        raise AppError(f"Це {what}, а не підпис. Дані не збережено. Вважайте цей ключ розкритим", 422, "secret_detected")
    if await hit_limit(f"proof:{pid}", 20, 3600):
        raise AppError("Забагато спроб. Спробуйте за годину", 429, "rate_limited")
    a = await get_asset(db, p.asset_id)
    spk, _kind = to_script(a.address, a.network)
    r = message.verify(spk, p.message, body.signature)
    p.signature, p.method, p.detail = "".join(body.signature.split()), r.method, r.detail
    p.status = "verified" if r.ok else "failed"
    if r.ok:
        p.verified_at = a.ownership_at = datetime.now(UTC)
        a.ownership, a.ownership_pubkey = "verified", r.pubkey.hex() if r.pubkey else None
    await record(db, "ownership.verified" if r.ok else "ownership.failed", user=user, object_type="asset", object_id=a.id, details={"proof": p.id, "method": r.method, "detail": r.detail}, ip=ip)
    await db.commit()
    return {"ok": r.ok, "method": r.method, "detail": r.detail}


@router.get("/assets/{aid}/utxos")
async def utxos(aid: UUID, db: DB, _: User = Depends(analyst), fresh: bool = Query(False)):
    a = await get_asset(db, aid)
    return await get_chain().utxos(db, a.address, fresh=fresh)
