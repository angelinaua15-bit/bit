"""Не пропускає секрети до зовнішнього ШІ: повідомлення з ними блокується, а не «очищується» мовчки."""

import re

from embit import base58
from mnemonic import Mnemonic

_WORDS: set[str] = set(Mnemonic("english").wordlist)
_B58 = re.compile(r"[1-9A-HJ-NP-Za-km-z]{50,113}")
_HEX = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")


def find_secret(text: str) -> str | None:
    """Повертає назву знайденого секрету або None."""
    for m in _B58.finditer(text):
        token = m.group()
        if token.startswith("6P") and len(token) == 58:
            return "приватний ключ BIP 38"
        try:
            raw = base58.decode_check(token)
        except Exception:
            continue
        if len(raw) in (33, 34) and raw[0] in (0x80, 0xEF):
            return "приватний ключ у форматі WIF"
        if len(raw) == 78 and raw[45] == 0:
            return "розширений приватний ключ"
    run = 0
    for w in re.findall(r"[a-zA-Z]+", text):
        run = run + 1 if w.lower() in _WORDS else 0
        if run >= 11:
            return "seed-фразу"
    if re.search(r"\bprivate[ _-]?key\b\s*[:=]|приватн\w+ ключ\s*[:=]", text, re.I) and _HEX.search(text):
        return "приватний ключ у hex"
    return None


def hex_tokens(text: str) -> list[str]:
    """64-значні hex-рядки: це може бути txid, але може бути й приватний ключ, тож кожен звіряється з ланцюгом."""
    return list(dict.fromkeys(t.lower() for t in _HEX.findall(text)))
