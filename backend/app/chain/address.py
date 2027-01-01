"""Розбір і перевірка адрес та скриптів Bitcoin для вибраної мережі."""

import re

from embit import base58, bech32
from embit.hashes import hash160

from ..errors import AppError

PARAMS = {
    "main": {"p2pkh": 0x00, "p2sh": 0x05, "hrp": "bc"},
    "test": {"p2pkh": 0x6F, "p2sh": 0xC4, "hrp": "tb"},
    "signet": {"p2pkh": 0x6F, "p2sh": 0xC4, "hrp": "tb"},
    "regtest": {"p2pkh": 0x6F, "p2sh": 0xC4, "hrp": "bcrt"},
}
NET_NAMES = {"main": "основна мережа", "test": "testnet", "signet": "signet", "regtest": "regtest"}
TYPE_NAMES = {
    "p2pkh": "P2PKH", "p2sh": "P2SH", "p2wpkh": "P2WPKH", "p2wsh": "P2WSH", "p2tr": "P2TR",
    "p2pk": "P2PK", "multisig": "Multisig", "op_return": "OP_RETURN", "unknown": "Невідомий",
}
HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


def to_script(address: str, network: str) -> tuple[bytes, str]:
    """Повертає (scriptPubKey, тип) або кидає AppError із поясненням."""
    address = address.strip()
    params = PARAMS[network]
    low = address.lower()
    if low.startswith(("bc1", "tb1", "bcrt1")):
        hrp = low[: low.rfind("1")]
        if hrp != params["hrp"]:
            raise AppError(f"Адреса належить іншій мережі, а платформа працює з: {NET_NAMES[network]}", code="wrong_network")
        ver, prog = bech32.decode(params["hrp"], address)
        if ver is None:
            raise AppError("Контрольна сума адреси не збігається: перевірте, чи скопійовано її повністю", code="bad_address")
        prog = bytes(prog)
        script = bytes([0x50 + ver if ver else 0, len(prog)]) + prog
        kind = {(0, 20): "p2wpkh", (0, 32): "p2wsh", (1, 32): "p2tr"}.get((ver, len(prog)), "unknown")
        return script, kind
    try:
        raw = base58.decode_check(address)
    except Exception as exc:
        raise AppError("Це не схоже на адресу Bitcoin або її скопійовано з помилкою", code="bad_address") from exc
    if len(raw) != 21:
        raise AppError("Це не адреса Bitcoin", code="bad_address")
    if raw[0] == params["p2pkh"]:
        return b"\x76\xa9\x14" + raw[1:] + b"\x88\xac", "p2pkh"
    if raw[0] == params["p2sh"]:
        return b"\xa9\x14" + raw[1:] + b"\x87", "p2sh"
    raise AppError(f"Адреса належить іншій мережі, а платформа працює з: {NET_NAMES[network]}", code="wrong_network")


def script_type(spk: bytes) -> str:
    n = len(spk)
    if n == 25 and spk[:3] == b"\x76\xa9\x14" and spk[23:] == b"\x88\xac":
        return "p2pkh"
    if n == 23 and spk[:2] == b"\xa9\x14" and spk[22] == 0x87:
        return "p2sh"
    if n == 22 and spk[:2] == b"\x00\x14":
        return "p2wpkh"
    if n == 34 and spk[:2] == b"\x00\x20":
        return "p2wsh"
    if n == 34 and spk[:2] == b"\x51\x20":
        return "p2tr"
    if n in (35, 67) and spk[0] == n - 2 and spk[-1] == 0xAC:
        return "p2pk"
    if spk[:1] == b"\x6a":
        return "op_return"
    if n > 3 and spk[-1] == 0xAE and 0x51 <= spk[0] <= 0x60:
        return "multisig"
    return "unknown"


def from_script(spk: bytes, network: str) -> str | None:
    p, kind = PARAMS[network], script_type(spk)
    if kind == "p2pkh":
        return base58.encode_check(bytes([p["p2pkh"]]) + spk[3:23])
    if kind == "p2sh":
        return base58.encode_check(bytes([p["p2sh"]]) + spk[2:22])
    if kind in ("p2wpkh", "p2wsh"):
        return bech32.encode(p["hrp"], 0, list(spk[2:]))
    if kind == "p2tr":
        return bech32.encode(p["hrp"], 1, list(spk[2:]))
    return None


def pubkey_scripts(pubkey: bytes) -> dict[str, bytes]:
    """Односигнатурні скрипти, які може витрачати цей публічний ключ."""
    h = hash160(pubkey)
    out = {"p2pkh": b"\x76\xa9\x14" + h + b"\x88\xac"}
    if len(pubkey) == 33:
        wpkh = b"\x00\x14" + h
        out["p2wpkh"] = wpkh
        out["p2sh"] = b"\xa9\x14" + hash160(wpkh) + b"\x87"
    return out


def detect(query: str, network: str) -> str:
    q = query.strip()
    if q.isdigit() and len(q) <= 8:
        return "block"
    if HEX64.match(q):
        # Геш блока завжди починається з нулів; на regtest складність мінімальна, тож там вирішує пошук.
        return "block" if q.startswith("00000000") else "tx"
    to_script(q, network)
    return "address"
