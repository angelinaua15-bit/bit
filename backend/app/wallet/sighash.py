"""Перевірка підписів односигнатурних входів. Приватні ключі цей код не приймає ніде."""

from coincurve import PublicKey, PublicKeyXOnly
from embit.hashes import hash160
from embit.script import Script
from embit.transaction import SIGHASH, Transaction

N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def parse_der(sig: bytes) -> tuple[int, int]:
    """Строгий DER (BIP 66)."""
    if len(sig) < 8 or len(sig) > 72 or sig[0] != 0x30 or sig[1] != len(sig) - 2 or sig[2] != 2:
        raise ValueError("DER")
    rl = sig[3]
    if rl == 0 or 5 + rl >= len(sig) or sig[4 + rl] != 2:
        raise ValueError("DER")
    sl = sig[5 + rl]
    if sl == 0 or 6 + rl + sl != len(sig):
        raise ValueError("DER")
    rb, sb = sig[4 : 4 + rl], sig[6 + rl :]
    for b in (rb, sb):
        if b[0] & 0x80 or (len(b) > 1 and b[0] == 0 and not b[1] & 0x80):
            raise ValueError("DER")
    return int.from_bytes(rb, "big"), int.from_bytes(sb, "big")


def _ecdsa(pubkey: bytes, sig: bytes, digest: bytes) -> bool:
    try:
        r, s = parse_der(sig)
        if not (0 < r < N and 0 < s <= N // 2):
            return False
        return PublicKey(pubkey).verify(sig, digest, hasher=None)
    except Exception:
        return False


def _pushes(script: bytes) -> list[bytes] | None:
    out, i = [], 0
    while i < len(script):
        op = script[i]
        i += 1
        if op <= 75:
            n = op
        elif op == 76 and i < len(script):
            n, i = script[i], i + 1
        else:
            return None
        if i + n > len(script):
            return None
        out.append(script[i : i + n])
        i += n
    return out


def p2pkh_code(h: bytes) -> Script:
    return Script(b"\x76\xa9\x14" + h + b"\x88\xac")


def taproot_digest(tx: Transaction, index: int, spks: list[bytes], values: list[int], sighash: int) -> bytes:
    return tx.sighash_taproot(index, [Script(s) for s in spks], values, sighash=sighash)


def verify_input(tx: Transaction, index: int, spks: list[bytes], values: list[int], *, allow_legacy: bool = True) -> tuple[bool, str]:
    """Повертає (чи дійсний, пояснення). Підтримує P2PKH, P2WPKH, P2SH-P2WPKH і P2TR за ключем."""
    spk, value, vin = spks[index], values[index], tx.vin[index]
    sig_script = vin.script_sig.data if vin.script_sig else b""
    wit = list(vin.witness.items) if vin.witness else []

    if len(spk) == 34 and spk[:2] == b"\x51\x20":
        if sig_script:
            return False, "P2TR не допускає scriptSig"
        if len(wit) != 1:
            return False, "Підтримується лише підпис P2TR за ключем, без скриптів"
        sig = wit[0]
        if len(sig) == 64:
            kind = SIGHASH.DEFAULT
        elif len(sig) == 65 and sig[64] == SIGHASH.ALL:
            kind = SIGHASH.ALL
        else:
            return False, "Підпис має охоплювати всю транзакцію (SIGHASH_ALL)"
        try:
            ok = PublicKeyXOnly(spk[2:]).verify(sig[:64], taproot_digest(tx, index, spks, values, kind))
        except Exception:
            ok = False
        return ok, "schnorr"

    def witness_key(h: bytes) -> tuple[bool, str]:
        if len(wit) != 2 or not wit[0]:
            return False, "Очікувалися підпис і публічний ключ"
        sig, pub = wit
        if hash160(pub) != h:
            return False, "Публічний ключ не відповідає адресі"
        if sig[-1] != SIGHASH.ALL:
            return False, "Підпис має охоплювати всю транзакцію (SIGHASH_ALL)"
        return _ecdsa(pub, sig[:-1], tx.sighash_segwit(index, p2pkh_code(h), value, SIGHASH.ALL)), "ecdsa"

    if len(spk) == 22 and spk[:2] == b"\x00\x14":
        return (False, "P2WPKH не допускає scriptSig") if sig_script else witness_key(spk[2:])

    if len(spk) == 23 and spk[:2] == b"\xa9\x14":
        push = _pushes(sig_script)
        redeem = push[0] if push and len(push) == 1 else b""
        if len(redeem) != 22 or redeem[:2] != b"\x00\x14" or hash160(redeem) != spk[2:22]:
            return False, "Підтримується лише P2SH-P2WPKH"
        return witness_key(redeem[2:])

    if allow_legacy and len(spk) == 25 and spk[:3] == b"\x76\xa9\x14":
        push = _pushes(sig_script)
        if wit or not push or len(push) != 2 or not push[0]:
            return False, "Очікувалися підпис і публічний ключ"
        sig, pub = push
        if hash160(pub) != spk[3:23]:
            return False, "Публічний ключ не відповідає адресі"
        if sig[-1] != SIGHASH.ALL:
            return False, "Підпис має охоплювати всю транзакцію (SIGHASH_ALL)"
        return _ecdsa(pub, sig[:-1], tx.sighash_legacy(index, Script(spk), SIGHASH.ALL)), "ecdsa"
    return False, "Цей тип скрипту не підтримується"


def input_pubkey(tx: Transaction, index: int) -> bytes | None:
    vin = tx.vin[index]
    if vin.witness and len(vin.witness.items) == 2:
        return vin.witness.items[1]
    push = _pushes(vin.script_sig.data) if vin.script_sig else None
    return push[1] if push and len(push) == 2 else None

