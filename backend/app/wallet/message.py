"""Доказ володіння адресою: підпис повідомлення за BIP 137 (legacy) або BIP 322 (simple, full)."""

import base64
import binascii
import io

from coincurve import PublicKey
from embit import compact
from embit.hashes import double_sha256, tagged_hash
from embit.script import Script, Witness
from embit.transaction import Transaction, TransactionInput, TransactionOutput

from ..chain.address import pubkey_scripts
from .sighash import input_pubkey, verify_input


class Result:
    def __init__(self, ok: bool, method: str | None, detail: str, pubkey: bytes | None = None):
        self.ok, self.method, self.detail, self.pubkey = ok, method, detail, pubkey


def legacy_digest(message: str) -> bytes:
    m = message.encode()
    return double_sha256(b"\x18Bitcoin Signed Message:\n" + compact.to_bytes(len(m)) + m)


def _legacy(raw: bytes, spk: bytes, message: str) -> Result:
    head = raw[0]
    if not 27 <= head <= 42:
        return Result(False, None, "Невідомий формат підпису")
    try:
        pub = PublicKey.from_signature_and_message(raw[1:] + bytes([(head - 27) & 3]), legacy_digest(message), hasher=None)
    except Exception:
        return Result(False, "BIP137", "Підпис пошкоджено")
    # 27–30: нестиснений ключ; решта діапазонів означає стиснений.
    key = pub.format(compressed=head >= 31)
    if spk in pubkey_scripts(key).values():
        return Result(True, "BIP137", "Підпис відповідає адресі", key)
    return Result(False, "BIP137", "Підпис створено іншим ключем або для іншого тексту")


def to_spend(spk: bytes, message: str) -> Transaction:
    h = tagged_hash("BIP0322-signed-message", message.encode())
    return Transaction(version=0, locktime=0,
                       vin=[TransactionInput(b"\x00" * 32, 0xFFFFFFFF, Script(b"\x00\x20" + h), sequence=0)],
                       vout=[TransactionOutput(0, Script(spk))])


def _empty_to_sign(prev: Transaction) -> Transaction:
    return Transaction(version=0, locktime=0, vin=[TransactionInput(prev.txid(), 0, sequence=0)],
                       vout=[TransactionOutput(0, Script(b"\x6a"))])


def _bip322(raw: bytes, spk: bytes, message: str, full: bool) -> Result:
    prev = to_spend(spk, message)
    method = "BIP322 full" if full else "BIP322 simple"
    try:
        if full:
            tx = Transaction.parse(raw)
            if tx.serialize() != raw:
                raise ValueError
            if len(tx.vin) != 1 or tx.vin[0].txid != prev.txid() or tx.vin[0].vout != 0:
                return Result(False, method, "Підпис створено для іншої адреси або іншого тексту")
            if len(tx.vout) != 1 or tx.vout[0].value != 0 or tx.vout[0].script_pubkey.data != b"\x6a" or tx.version not in (0, 2):
                return Result(False, method, "Структура підпису не відповідає BIP 322")
        else:
            buf = io.BytesIO(raw)
            wit = Witness.read_from(buf)
            if buf.read(1):
                raise ValueError
            tx = _empty_to_sign(prev)
            tx.vin[0].witness = wit
    except Exception:
        return Result(False, method, "Не вдалося розібрати підпис")
    ok, why = verify_input(tx, 0, [spk], [0], allow_legacy=full)
    if ok:
        return Result(True, method, "Підпис відповідає адресі", input_pubkey(tx, 0))
    return Result(False, method, why if why not in ("ecdsa", "schnorr") else "Підпис створено іншим ключем або для іншого тексту")


def verify(spk: bytes, message: str, signature: str) -> Result:
    sig = "".join(signature.split())
    prefix = sig[:3] if sig[:3] in ("smp", "ful", "pof") else None
    if prefix == "pof":
        return Result(False, "BIP322 pof", "Формат Proof of Funds не підтримується: надішліть простий підпис")
    try:
        raw = base64.b64decode(sig[3:] if prefix else sig, validate=True)
    except (binascii.Error, ValueError):
        return Result(False, None, "Підпис має бути рядком Base64")
    if not prefix and len(raw) == 65 and 27 <= raw[0] <= 42:
        return _legacy(raw, spk, message)
    if len(raw) < 2:
        return Result(False, None, "Підпис закороткий")
    return _bip322(raw, spk, message, prefix == "ful")
