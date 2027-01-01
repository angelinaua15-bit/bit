import hashlib
from datetime import UTC, datetime

from ..config import get_settings
from . import metadata, signatures, wallets


def analyze(data: bytes, name: str) -> dict:
    """Повний аналіз файлу в пам'яті. Оригінал не змінюється, розшифрована копія не торкається диска."""
    code, title = signatures.identify(data)
    wallet = wallets.identify(data, name, get_settings().bitcoin_network)
    if wallet and code in ("binary", "text"):
        title = wallet["name"]
    ent = signatures.entropy(data)
    findings = []
    if signatures.extension_mismatch(name, code):
        findings.append({"text": f"Розширення не відповідає вмісту: насправді це {title}.", "level": "warning"})
    if code == "binary" and not wallet and len(data) > 4096 and ent > 7.95:
        findings.append({"text": "Вміст не відрізнити від випадкового: файл зашифровано або стиснено невідомим способом.", "level": "warning"})
    if code == "empty":
        findings.append({"text": "Файл порожній.", "level": "serious"})
    return {
        "type": code, "title": title, "entropy": ent, "metadata": metadata.extract(data, code), "findings": findings,
        "hashes": {"sha256": hashlib.sha256(data).hexdigest(), "sha1": hashlib.sha1(data).hexdigest(), "md5": hashlib.md5(data).hexdigest()},
        "wallet": wallet, "analyzed_at": datetime.now(UTC).isoformat(),
    }
