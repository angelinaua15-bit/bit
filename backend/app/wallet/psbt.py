"""Підготовка PSBT і перевірка підписаного результату.

Бекенд бачить лише публічні дані. Підписує власник у своєму гаманці або апаратному пристрої.
"""

import base64
import math

from embit.psbt import PSBT
from embit.script import Script, Witness
from embit.transaction import Transaction, TransactionInput, TransactionOutput

from ..chain.address import to_script
from ..errors import AppError
from .sighash import verify_input

INPUT_WEIGHT = {"p2pkh": 592, "p2sh": 364, "p2wpkh": 272, "p2tr": 230}
DUST = {"p2pkh": 546, "p2sh": 540, "p2wpkh": 294, "p2wsh": 330, "p2tr": 330}
MAX_INPUTS = 200
RBF = 0xFFFFFFFD


def _vsize(kind: str, n_in: int, outs: list[bytes]) -> int:
    weight = 4 * (4 + 4 + (1 if n_in < 253 else 3) + 1) + n_in * INPUT_WEIGHT[kind] + 4 * sum(9 + len(s) for s in outs)
    if kind != "p2pkh":
        weight += 2
    return math.ceil(weight / 4)


def plan(kind: str, source: str, destination: str, network: str, utxos: list[dict], amount: int | None, rate: float,
         chosen: list[str] | None = None) -> dict:
    """Вибирає входи. amount=None означає переказ усього вибраного залишку."""
    if kind not in INPUT_WEIGHT:
        raise AppError("Транзакції можна готувати лише для P2PKH, P2SH-P2WPKH, P2WPKH і P2TR")
    src_spk, _ = to_script(source, network)
    dst_spk, dst_kind = to_script(destination, network)
    if dst_kind not in DUST:
        raise AppError("Тип адреси отримувача не підтримується")
    pool = [u for u in utxos if u["confirmed"]]
    if chosen:
        by_id = {f"{u['txid']}:{u['vout']}": u for u in pool}
        if missing := [c for c in chosen if c not in by_id]:
            raise AppError(f"Вихід {missing[0]} уже витрачено або не підтверджено")
        pool = [by_id[c] for c in dict.fromkeys(chosen)]
    if not pool:
        raise AppError("На адресі немає підтверджених невитрачених виходів")
    pool.sort(key=lambda u: -u["value"])
    per_input = INPUT_WEIGHT[kind] / 4 * rate

    if amount is None:
        picked = pool if chosen else [u for u in pool if u["value"] > per_input]
        if len(picked) > MAX_INPUTS:
            raise AppError(f"Понад {MAX_INPUTS} входів: виберіть виходи вручну й розділіть переказ на частини")
        total = sum(u["value"] for u in picked)
        size = _vsize(kind, len(picked), [dst_spk])
        fee = math.ceil(size * rate)
        if not picked or total - fee < DUST[dst_kind]:
            raise AppError("Після комісії не лишається суми, яку приймає мережа")
        return {"inputs": picked, "amount": total - fee, "fee": fee, "change": 0, "vsize": size, "src": src_spk, "dst": dst_spk}

    if amount < DUST[dst_kind]:
        raise AppError(f"Сума менша за мінімальну для цього типу адреси: {DUST[dst_kind]} сатоші")
    picked, total = [], 0
    for u in pool:
        picked.append(u)
        total += u["value"]
        if chosen and len(picked) < len(pool):
            continue
        size = _vsize(kind, len(picked), [dst_spk, src_spk])
        fee = math.ceil(size * rate)
        if total >= amount + fee + DUST[kind]:
            break
        size1 = _vsize(kind, len(picked), [dst_spk])
        if total >= amount + math.ceil(size1 * rate):
            # Решта менша за мінімальну, тож додається до комісії.
            size, fee = size1, total - amount
            break
    else:
        raise AppError("Недостатньо підтверджених коштів на суму разом із комісією")
    if len(picked) > MAX_INPUTS:
        raise AppError(f"Потрібно понад {MAX_INPUTS} входів: зменште суму")
    return {"inputs": picked, "amount": amount, "fee": fee, "change": total - amount - fee, "vsize": size, "src": src_spk,
            "dst": dst_spk}


async def build(chain, kind: str, p: dict, locktime: int, pubkey: bytes | None) -> str:
    tx = Transaction(
        version=2, locktime=locktime,
        vin=[TransactionInput(bytes.fromhex(u["txid"]), u["vout"], sequence=RBF) for u in p["inputs"]],
        vout=[TransactionOutput(p["amount"], Script(p["dst"]))]
        + ([TransactionOutput(p["change"], Script(p["src"]))] if p["change"] else []),
    )
    psbt = PSBT(tx)
    cache: dict[str, Transaction] = {}
    for n, u in enumerate(p["inputs"]):
        if u["txid"] not in cache:
            prev = Transaction.parse(bytes.fromhex(await chain.raw_tx(u["txid"], u.get("block_hash"))))
            if prev.txid().hex() != u["txid"]:
                raise AppError("Джерело повернуло транзакцію з іншим txid", 502, "bad_source")
            cache[u["txid"]] = prev
        prev = cache[u["txid"]]
        out = prev.vout[u["vout"]]
        # Не довіряємо сумі з переліку UTXO: звіряємо її з самою транзакцією.
        if out.value != u["value"] or out.script_pubkey.data != p["src"]:
            raise AppError("Дані UTXO не збігаються з транзакцією, яка його створила", 502, "bad_source")
        scope = psbt.inputs[n]
        if kind != "p2tr":
            scope.non_witness_utxo = prev
        if kind != "p2pkh":
            scope.witness_utxo = out
        if kind == "p2sh" and pubkey:
            from ..chain.address import pubkey_scripts

            scope.redeem_script = Script(pubkey_scripts(pubkey)["p2wpkh"])
    return psbt.to_string()


def _clean(tx: Transaction) -> bytes:
    """Серіалізація без підписів: саме її затверджувала людина."""
    bare = Transaction(version=tx.version, locktime=tx.locktime,
                       vin=[TransactionInput(i.txid, i.vout, sequence=i.sequence) for i in tx.vin], vout=tx.vout)
    return bare.serialize()


def _push(*items: bytes) -> bytes:
    return b"".join(bytes([len(i)]) + i for i in items)


def verify_signed(original: str, signed: str) -> dict:
    """Приймає підписаний PSBT (Base64 або hex) чи готову транзакцію в hex, перевіряє кожен підпис."""
    base = PSBT.from_string(original)
    data = "".join(signed.split())
    try:
        raw = bytes.fromhex(data)
    except ValueError:
        try:
            raw = base64.b64decode(data, validate=True)
        except ValueError as exc:
            raise AppError("Очікується PSBT у Base64 або транзакція в hex") from exc
    try:
        if raw[:5] == b"psbt\xff":
            got = PSBT.parse(raw)
            tx = got.tx
            if _clean(tx) != _clean(base.tx):
                raise AppError("Підписана транзакція відрізняється від затвердженої", 422, "mismatch")
            for n, scope in enumerate(got.inputs):
                _finalize(tx, n, scope, base.inputs[n])
        else:
            tx = Transaction.parse(raw)
            if _clean(tx) != _clean(base.tx):
                raise AppError("Підписана транзакція відрізняється від затвердженої", 422, "mismatch")
    except AppError:
        raise
    except Exception as exc:
        raise AppError("Не вдалося розібрати підписану транзакцію") from exc

    utxos = [s.witness_utxo or s.non_witness_utxo.vout[base.tx.vin[n].vout] for n, s in enumerate(base.inputs)]
    spks, values = [u.script_pubkey.data for u in utxos], [u.value for u in utxos]
    for n in range(len(tx.vin)):
        ok, why = verify_input(tx, n, spks, values)
        if not ok:
            detail = "підпис недійсний" if why in ("ecdsa", "schnorr") else why
            raise AppError(f"Вхід №{n}: {detail}", 422, "bad_signature")
    return {"raw": tx.serialize().hex(), "txid": tx.txid().hex()}


def _finalize(tx: Transaction, n: int, scope, base) -> None:
    """Збирає остаточні scriptSig і witness, якщо гаманець повернув лише часткові підписи."""
    vin = tx.vin[n]
    if scope.final_scriptsig or scope.final_scriptwitness:
        if scope.final_scriptsig:
            vin.script_sig = scope.final_scriptsig
        if scope.final_scriptwitness:
            vin.witness = scope.final_scriptwitness
        return
    spk = (base.witness_utxo or base.non_witness_utxo.vout[vin.vout]).script_pubkey.data
    if len(spk) == 34:
        sig = getattr(scope, "taproot_key_sig", None) or next(iter((scope.taproot_sigs or {}).values()), None)
        if sig:
            vin.witness = Witness([sig])
        return
    if not scope.partial_sigs:
        raise AppError(f"Вхід №{n} не підписано", 422, "unsigned")
    pub, sig = next(iter(scope.partial_sigs.items()))
    key = pub.sec()
    if spk[:3] == b"\x76\xa9\x14":
        vin.script_sig = Script(_push(sig, key))
    else:
        vin.witness = Witness([sig, key])
        if spk[:2] == b"\xa9\x14":
            from ..chain.address import pubkey_scripts

            vin.script_sig = Script(_push(pubkey_scripts(key)["p2wpkh"]))


def describe(psbt: str) -> dict:
    p = PSBT.from_string(psbt)
    return {"version": p.tx.version, "locktime": p.tx.locktime, "unsigned_txid": p.tx.txid().hex(), "inputs": len(p.tx.vin)}
