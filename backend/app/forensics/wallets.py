"""Розпізнавання історичних форматів гаманців.

Правило модуля: рахувати й описувати записи з ключами, але ніколи не повертати їхній вміст.
Зашифрований головний ключ, сіль і приватні ключі не потрапляють ні в результат, ні в журнал.
"""

import json
import re
import sqlite3
import struct
from collections import Counter
from io import BytesIO

from embit import compact
from embit.bip32 import HDKey
from embit.descriptor import Descriptor
from embit.ec import PublicKey
from embit.hashes import hash160
from embit.networks import NETWORKS

from ..chain.address import from_script, pubkey_scripts
from . import bdb

FEATURES = [
    (169900, "0.17+", "розподілений пул ключів"),
    (159900, "0.16+", "без ключа за замовчуванням"),
    (139900, "0.15+", "HD з окремим ланцюжком решти"),
    (130000, "0.13+", "HD (ієрархічні ключі)"),
    (60000, "0.6+", "стиснені публічні ключі"),
    (40000, "0.4+", "підтримка шифрування"),
    (10500, "0.1+", "базовий формат"),
]
FLAGS = {0: "avoid_reuse", 1: "key_origin_metadata", 2: "last_hardened_xpub_cached", 32: "disable_private_keys",
         33: "blank", 34: "descriptors", 35: "external_signer"}
NETWORK_MAGIC = {0xF9BEB4D9: "main", 0x0B110907: "test", 0xFABFB5DA: "regtest", 0x0A03CF40: "signet"}
MAX_ADDRESSES = 3000

CORE_RESTORE = [
    "Працюйте лише з копією файлу. Оригінал залиште недоторканим.",
    "На комп'ютері власника: bitcoin-cli restorewallet \"recovered\" /шлях/до/копії.dat",
]


def _string(b: BytesIO) -> bytes:
    return b.read(compact.read_from(b))


def _i32(v: bytes) -> int | None:
    return struct.unpack("<i", v[:4])[0] if len(v) >= 4 else None


def _locator(v: bytes) -> str | None:
    b = BytesIO(v[4:])
    try:
        n = compact.read_from(b)
        h = b.read(32)
    except Exception:
        return None
    return h[::-1].hex() if n and len(h) == 32 else None


class Result(dict):
    pass


# Саме приватний ключ на місці ключа: літери "prv" можуть випадково трапитися і всередині публічного.
_PRIVATE = re.compile(r"(?<![0-9A-Za-z])[xyztuv]prv[1-9A-HJ-NP-Za-km-z]{100,}")
_KEY_EXPR = re.compile(r"([xt]pub[1-9A-HJ-NP-Za-km-z]+)((?:/\d+['h])+)")


def _normalize(text: str, cache: dict[int, bytes], network: str) -> str:
    """Core зберігає дескриптор від кореня з твердою деривацією. Підставляє кешований публічний ключ рахунку, щоб адреси можна було побудувати без секретів."""
    version = NETWORKS[network if network != "signet" else "test"]["xpub"]
    n = -1

    def sub(m: re.Match) -> str:
        nonlocal n
        n += 1
        raw = cache.get(n)
        if not raw or len(raw) != 74:
            return m.group()
        account = HDKey(PublicKey.parse(raw[41:74]), raw[9:41], version=version, depth=raw[0], fingerprint=raw[1:5], child_number=int.from_bytes(raw[5:9], "big"))
        origin = hash160(HDKey.from_string(m.group(1)).key.sec())[:4].hex()
        return f"[{origin}{m.group(2).replace(chr(39), 'h')}]{account.to_base58()}"

    return _KEY_EXPR.sub(sub, text.split("#")[0])


def _base(code: str, name: str, **kw) -> Result:
    return Result(format=code, name=name, encrypted=None, encryption=None, created=None, network=None, addresses=[],
                  address_count=0, records={}, details={}, findings=[], warnings=[], recovery=[], integrity="ok") | kw


def _find(text: str, level: str = "info") -> dict:
    return {"text": text, "level": level}


def _core_records(records, network: str, sqlite: bool) -> dict:
    """Спільний розбір записів гаманця Bitcoin Core: формат ключ/значення однаковий для BDB і SQLite."""
    counts: Counter = Counter()
    d: dict = {}
    pubkeys: list[bytes] = []
    watch: list[bytes] = []
    named: dict[str, dict] = {}
    times: list[int] = []
    descriptors: dict[bytes, dict] = {}
    hardened: dict[bytes, dict[int, bytes]] = {}
    spare: set[bytes] = set()
    mkeys = []
    for key, value in records:
        b = BytesIO(key)
        try:
            kind = _string(b).decode("ascii")
        except Exception:
            counts["невідомі"] += 1
            continue
        if not kind or not kind.replace("_", "").isalnum():
            counts["невідомі"] += 1
            continue
        counts[kind] += 1
        try:
            if kind in ("key", "wkey", "ckey"):
                pubkeys.append(_string(b))
            elif kind == "watchs":
                watch.append(_string(b))
            elif kind == "mkey":
                v = BytesIO(value)
                _string(v), _string(v)  # зашифрований ключ і сіль навмисно пропущено
                method, rounds = struct.unpack("<II", v.read(8))
                mkeys.append({"method": "SHA-512 (EVP_BytesToKey)" if method == 0 else f"метод {method}", "iterations": rounds})
            elif kind in ("name", "purpose"):
                named.setdefault(_string(b).decode(), {})[kind] = _string(BytesIO(value)).decode("utf-8", "replace")
            elif kind == "keymeta":
                t = struct.unpack("<q", value[4:12])[0]
                if t > 1:
                    times.append(t)
            elif kind == "version":
                d["last_client_version"] = _i32(value)
            elif kind == "minversion":
                d["min_version"] = _i32(value)
            elif kind in ("bestblock", "bestblock_nomerkle"):
                if h := _locator(value):
                    d["best_block"] = h
            elif kind == "hdchain":
                d["hd"] = True
            elif kind == "flags":
                f = struct.unpack("<Q", value[:8])[0]
                d["flags"] = [n for bit, n in FLAGS.items() if f >> bit & 1]
            elif kind == "walletdescriptorlhcache":
                ident = b.read(32)
                hardened.setdefault(ident, {})[struct.unpack("<I", b.read(4))[0]] = _string(BytesIO(value)) if len(value) == 75 else value
            elif kind == "pool":
                v = BytesIO(value[12:])
                spare.add(_string(v))
            elif kind == "walletdescriptor":
                v = BytesIO(value)
                text = _string(v).decode()
                created, nxt, start, end = struct.unpack("<Qiii", v.read(20))
                if not _PRIVATE.search(text):
                    descriptors[b.read(32)] = {"descriptor": text, "created": created, "next_index": nxt, "range": [start, end]}
                if created > 1:
                    times.append(created)
        except Exception:
            counts["нерозбірливі"] += 1

    r: dict = {"records": dict(counts.most_common()), "details": d, "findings": [], "warnings": [], "recovery": []}
    addresses: dict[str, dict] = {}
    for a, meta in named.items():
        addresses[a] = {"address": a, "label": meta.get("name") or None,
                        "role": "отримання" if meta.get("purpose") == "receive" or (not meta.get("purpose") and sqlite) else
                        "контакт" if meta.get("purpose") == "send" else "адресна книга"}
    segwit = (d.get("min_version") or 0) >= 139900
    # Спершу ключі, які вже видавалися, потім запас, який гаманець створив наперед.
    for pub in sorted(pubkeys, key=lambda k: k in spare):
        for kind, spk in pubkey_scripts(pub).items():
            if kind == "p2pkh" or segwit:
                a = from_script(spk, network)
                addresses.setdefault(a, {"address": a, "label": None, "role": "запасний ключ, не видавався" if pub in spare else "похідна від ключа гаманця"})
    for spk in watch:
        if a := from_script(spk, network):
            addresses.setdefault(a, {"address": a, "label": None, "role": "лише спостереження"})
    failed = 0
    for ident, meta in descriptors.items():
        try:
            meta["descriptor"] = _normalize(meta["descriptor"], hardened.get(ident, {}), network)
            if len(addresses) >= MAX_ADDRESSES:
                continue
            desc = Descriptor.from_string(meta["descriptor"])
            top = min(max(meta["next_index"], 1), 500)
            for i in range(top) if desc.is_wildcard else [0]:
                script = desc.derive(i).script_pubkey() if desc.is_wildcard else desc.script_pubkey()
                if a := from_script(script.data, network):
                    addresses.setdefault(a, {"address": a, "label": None, "role": "похідна від дескриптора"})
        except Exception:
            failed += 1
    if failed:
        r["warnings"].append(_find(f"Дескрипторів, з яких не вдалося побудувати адреси: {failed} із {len(descriptors)}", "warning"))
    r["addresses"] = list(addresses.values())[:MAX_ADDRESSES]
    r["address_count"] = len(addresses)
    r["created"] = min(times) if times else None

    plain = counts["key"] + counts["wkey"] + counts["walletdescriptorkey"]
    crypted = counts["ckey"] + counts["walletdescriptorckey"]
    r["encrypted"] = bool(mkeys)
    if mkeys:
        r["encryption"] = {"cipher": "AES-256-CBC", "kdf": mkeys[0]["method"], "iterations": mkeys[0]["iterations"]}
        r["findings"].append(_find("Приватні ключі зашифровано паролем власника. Без пароля витратити кошти неможливо."))
        if plain:
            r["warnings"].append(_find(f"Поруч із зашифрованими лишилося незашифрованих ключів: {plain}", "critical"))
    elif plain:
        r["warnings"].append(_find(f"Гаманець не зашифровано: {plain} приватних ключів доступні кожному, хто має файл. "
                                   "Зберігайте копії лише на зашифрованих носіях.", "critical"))
    if crypted and not mkeys:
        r["warnings"].append(_find("Є зашифровані ключі, але бракує запису головного ключа (mkey): пароль не допоможе, "
                                   "потрібна інша копія файлу.", "critical"))
    if not plain and not crypted:
        r["findings"].append(_find("Записів із приватними ключами немає: це гаманець лише для спостереження або порожній."))
    if mv := d.get("min_version"):
        feat = next((f for f in FEATURES if mv >= f[0]), None)
        if feat:
            d["min_core"], d["feature"] = feat[1], feat[2]
            r["findings"].append(_find(f"Формат рівня {mv}: Bitcoin Core {feat[1]}, {feat[2]}."))
    d["descriptors"] = [{k: v for k, v in m.items() if k != "range"} for m in descriptors.values()][:50]
    if counts["tx"]:
        r["findings"].append(_find(f"У гаманці збережено транзакцій: {counts['tx']}."))
    return r


def core_bdb(data: bytes, network: str) -> Result | None:
    f = bdb.parse(data)
    records = f.records
    inner = [(k, v) for k, v in records if not (k == b"main" and len(v) == 4)]
    if not any(k[1:].startswith((b"key", b"ckey", b"name", b"version", b"minversion", b"pool", b"keymeta", b"bestblock", b"flags"))
               for k, _ in inner):
        return None
    r = _base("bitcoin_core_bdb", "Bitcoin Core: wallet.dat (Berkeley DB)") | _core_records(inner, network, False)
    r["network"] = network
    r["details"] |= {"page_size": f.page_size, "pages": f.pages, "bdb_version": f.version}
    for p in f.problems:
        r["warnings"].append(_find(p, "serious"))
    if f.unflushed:
        r["findings"].append(_find("Базу не було закрито штатно: частина останніх змін могла лишитися в теці database/ поруч із файлом.", "warning"))
    r["integrity"] = "damaged" if f.problems else "ok"
    r["recovery"] = CORE_RESTORE[:1] + [
        "Bitcoin Core 30 і новіші не відкривають цей формат напряму: потрібне перенесення командою migratewallet.",
        "Для відкриття без змін використайте Bitcoin Core 0.21–29 на комп'ютері власника без доступу до мережі.",
    ]
    if f.problems:
        r["recovery"].append("Файл пошкоджено. Для копії доступна команда bitcoin-wallet -wallet=<назва> salvage з Bitcoin Core до версії 29.")
    return r


def core_sqlite(data: bytes, network: str) -> Result | None:
    app_id = struct.unpack(">I", data[68:72])[0]
    db = sqlite3.connect(":memory:")
    try:
        # Журнал WAL недоступний для бази в пам'яті, тож перемикаємо ознаку лише в копії.
        img = bytearray(data)
        if img[18] == 2:
            img[18] = img[19] = 1
        db.deserialize(bytes(img))
        tables = {t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "main" not in tables or {c[1] for c in db.execute("PRAGMA table_info(main)")} != {"key", "value"}:
            return None
        check = [x for (x,) in db.execute("PRAGMA integrity_check(5)")]
        try:
            rows = [(bytes(k), bytes(v)) for k, v in db.execute("SELECT key, value FROM main")]
        except sqlite3.DatabaseError:
            rows = []
    except sqlite3.DatabaseError:
        if app_id not in NETWORK_MAGIC:
            return None
        check, rows = ["файл не відкривається"], []
    finally:
        db.close()
    net = NETWORK_MAGIC.get(app_id)
    r = _base("bitcoin_core_sqlite", "Bitcoin Core: дескрипторний гаманець (SQLite)") | _core_records(rows, net or network, True)
    r["network"] = net
    if net is None:
        r["warnings"].append(_find("Ідентифікатор мережі в заголовку невідомий: це може бути гаманець іншої монети", "serious"))
    if check != ["ok"]:
        r["integrity"] = "damaged"
        r["warnings"].append(_find("Перевірка цілісності SQLite виявила пошкодження: " + "; ".join(check)[:200], "serious"))
    r["recovery"] = list(CORE_RESTORE)
    return r


def _electrum(obj: dict) -> Result:
    stores = [v for k, v in obj.items() if k == "keystore" or re.fullmatch(r"x\d+/", k)]
    stores = [s for s in stores if isinstance(s, dict)]
    r = _base("electrum_json", "Electrum (JSON)")
    r["encrypted"] = bool(obj.get("use_encryption"))
    r["details"] = {"seed_version": obj.get("seed_version"), "wallet_type": obj.get("wallet_type"),
                    "keystores": [{"type": s.get("type"), "derivation": s.get("derivation"), "hardware": s.get("hw_type"),
                                   "seed_type": s.get("seed_type")} for s in stores]}
    addr = obj.get("addresses")
    if isinstance(addr, dict):
        flat = [(a, role) for role, title in (("receiving", "отримання"), ("change", "решта"))
                for a in (addr.get(role) or []) if isinstance(a, str) for role in [title]]
        r["addresses"] = [{"address": a, "label": None, "role": role} for a, role in flat][:MAX_ADDRESSES]
        r["address_count"] = len(flat)
    has_secret = any(s.get("seed") or s.get("xprv") or s.get("keypairs") for s in stores) or bool(obj.get("seed"))
    if has_secret and not r["encrypted"]:
        r["warnings"].append(_find("Файл містить незашифровані секрети. Їхній вміст не прочитано й не збережено.", "critical"))
    if r["encrypted"]:
        r["encryption"] = {"cipher": "AES-256-CBC", "kdf": "подвійний SHA-256", "iterations": None}
    if not has_secret:
        r["findings"].append(_find("Секретів у файлі немає: гаманець лише для спостереження або апаратний."))
    r["findings"].append(_find(f"Версія формату Electrum: {obj.get('seed_version')}."))
    r["recovery"] = ["Відкрийте копію файлу в офіційному Electrum на комп'ютері власника: File → Open."]
    return r


def identify(data: bytes, name: str, network: str) -> Result | None:
    """Повертає опис гаманця або None, якщо файл не схожий на жоден підтримуваний формат."""
    if bdb.is_bdb(data):
        try:
            return core_bdb(data, network)
        except ValueError as exc:
            return _base("berkeley_db", "Berkeley DB (пошкоджена)", integrity="damaged", warnings=[_find(str(exc), "serious")])
    if data[:16] == b"SQLite format 3\x00" and len(data) >= 100:
        return core_sqlite(data, network)
    if data[:8] == b"\xbaWALLET\x00":
        ver = struct.unpack("<I", data[8:12])[0]
        magic = data[12:16]
        r = _base("armory", "Armory (.wallet)", network="main" if magic == b"\xf9\xbe\xb4\xd9" else None)
        r["details"] = {"format_version": ver}
        r["recovery"] = ["Потрібен Armory 0.96 на комп'ютері власника: Import or Restore Wallet → Import digital backup."]
        if "watchonly" in name.lower():
            r["findings"].append(_find("За назвою це копія лише для спостереження."))
        return r
    if data[:4] == b"H:2," and ".mv" in name.lower():
        r = _base("h2_mvstore", "База H2 MVStore, імовірно Sparrow Wallet")
        r["findings"].append(_find("Формат бази підтверджено, належність Sparrow визначено лише за назвою файлу.", "warning"))
        r["recovery"] = ["Відкрийте копію у Sparrow Wallet: File → Open Wallet."]
        return r
    if b"org.bitcoin.production" in data[:64] or b"org.bitcoin.test" in data[:64]:
        net = "main" if b"production" in data[:64] else "test"
        r = _base("bitcoinj", "Гаманець bitcoinj (MultiBit Classic, Bitcoin Wallet для Android)", network=net)
        r["findings"].append(_find("Формат Protocol Buffers bitcoinj. Наявність пароля визначає програма під час відкриття.", "info"))
        r["recovery"] = ["Відкрийте копію в MultiBit Classic 0.5.19 на комп'ютері власника й експортуйте ключі там."]
        return r

    head = data[:4096].lstrip(b"\xef\xbb\xbf \r\n\t")
    if head.startswith(b"QklFM"):
        r = _base("electrum_encrypted", "Electrum (зашифрований файл)", encrypted=True)
        r["encryption"] = {"cipher": "ECIES, AES-128-CBC", "kdf": "PBKDF2-HMAC-SHA512", "iterations": 1024}
        r["findings"].append(_find("Зашифровано весь файл: без пароля власника не видно навіть адрес."))
        r["recovery"] = ["Відкрийте копію в офіційному Electrum і введіть пароль на комп'ютері власника."]
        return r
    if head.startswith(b"U2FsdGVkX1") and (name.lower().endswith((".key", ".aes", ".aes.json"))):
        r = _base("openssl_backup", "Зашифрована резервна копія ключів (MultiBit Classic або ранній Blockchain.info)", encrypted=True)
        r["encryption"] = {"cipher": "AES-CBC, формат OpenSSL", "kdf": "EVP_BytesToKey або PBKDF2", "iterations": None}
        r["findings"].append(_find("Точну програму визначає походження файлу: обидві використовували однаковий контейнер.", "warning"))
        return r
    if len(data) > 64 * 1024 * 1024:
        return None
    if head.startswith(b"BITCOIN_CORE_WALLET_DUMP,"):
        lines = data.splitlines()
        fmt = next((x.split(b",")[1].decode() for x in lines if x.startswith(b"format,")), None)
        r = _base("bitcoin_wallet_dump", "Дамп bitcoin-wallet", details={"source_format": fmt, "lines": len(lines)})
        ok = lines and lines[-1].startswith(b"checksum,")
        r["integrity"] = "ok" if ok else "damaged"
        r["warnings"].append(_find("Дамп містить усі записи гаманця, зокрема ключі. Їхній вміст не прочитано.", "critical"))
        if not ok:
            r["warnings"].append(_find("Немає рядка checksum: дамп обрізано", "serious"))
        r["recovery"] = ["bitcoin-wallet -dumpfile=<копія> -wallet=<нова назва> createfromdump"]
        return r
    if head.startswith(b"# Wallet dump created by Bitcoin"):
        text = data.decode("utf-8", "replace")
        addrs = re.findall(r"# addr=(\S+)", text)
        flat = [a for group in addrs for a in group.split(",")]
        r = _base("bitcoin_core_dumpwallet", "Текстовий дамп Bitcoin Core (dumpwallet)", encrypted=False)
        r["addresses"] = [{"address": a, "label": None, "role": "із дампу"} for a in flat][:MAX_ADDRESSES]
        r["address_count"] = len(flat)
        made = re.search(r"# \* Created on (\S+)", text)
        r["details"] = {"client": text.splitlines()[0].removeprefix("# Wallet dump created by ").strip(),
                        "created_on": made.group(1) if made else None, "keys": len(addrs)}
        r["warnings"].append(_find("Файл містить приватні ключі відкритим текстом. Їхній вміст не прочитано й не збережено в результатах.", "critical"))
        r["integrity"] = "ok" if "# End of dump" in text else "damaged"
        r["recovery"] = ["bitcoin-cli importwallet /шлях/до/копії.txt (лише legacy-гаманці, Bitcoin Core до версії 29)"]
        return r
    if head.startswith(b"{"):
        if head.startswith(b"{'") and b"'seed_version'" in data[:200000]:
            r = _base("electrum_legacy", "Electrum 1.x (словник Python)")
            r["encrypted"] = b"'use_encryption': True" in data
            m = re.search(rb"'seed_version': (\d+)", data)
            r["details"] = {"seed_version": int(m.group(1)) if m else None}
            r["recovery"] = ["Відкрийте копію в сучасному Electrum: він перетворює старий формат автоматично."]
            return r
        try:
            obj = json.loads(data)
        except ValueError:
            if b'"seed_version"' not in data:
                return None
            # Сучасний Electrum дописує зміни рядками після основного JSON.
            try:
                obj = json.JSONDecoder().raw_decode(data.decode("utf-8"))[0]
            except ValueError:
                return _base("electrum_json", "Electrum (JSON, пошкоджений)", integrity="damaged",
                             warnings=[_find("JSON обірвано або змінено", "serious")])
        if not isinstance(obj, dict):
            return None
        if "seed_version" in obj:
            return _electrum(obj)
        if "payload" in obj and "pbkdf2_iterations" in obj:
            r = _base("blockchain_com", "Резервна копія Blockchain.com (wallet.aes.json)", encrypted=True)
            r["encryption"] = {"cipher": "AES-256-CBC", "kdf": "PBKDF2-HMAC-SHA1", "iterations": obj["pbkdf2_iterations"]}
            r["details"] = {"format_version": obj.get("version")}
            r["recovery"] = ["Потрібен пароль гаманця. Власник може імпортувати файл на login.blockchain.com."]
            return r
        return None
    if re.match(rb"6P[1-9A-HJ-NP-Za-km-z]{56}\s*$", head[:80]):
        r = _base("bip38", "Паперовий гаманець BIP 38", encrypted=True)
        r["encryption"] = {"cipher": "AES-256", "kdf": "scrypt", "iterations": 16384}
        r["recovery"] = ["Розшифруйте ключ у гаманці з підтримкою BIP 38 на комп'ютері без мережі."]
        return r
    return None


CATALOG = [
    {"code": "bitcoin_core_bdb", "name": "Bitcoin Core wallet.dat (Berkeley DB)", "era": "2009–2025", "files": "wallet.dat",
     "depth": "Записи, версія, шифрування, адреси, дата створення, цілісність сторінок"},
    {"code": "bitcoin_core_sqlite", "name": "Bitcoin Core, дескриптори (SQLite)", "era": "2021 — дотепер", "files": "wallet.dat",
     "depth": "Записи, дескриптори, шифрування, адреси, мережа, цілісність"},
    {"code": "bitcoin_wallet_dump", "name": "Дамп bitcoin-wallet", "era": "2021 — дотепер", "files": "*.dump", "depth": "Формат, повнота"},
    {"code": "bitcoin_core_dumpwallet", "name": "Текстовий дамп dumpwallet", "era": "2013–2025", "files": "*.txt",
     "depth": "Адреси, версія програми, повнота"},
    {"code": "electrum_json", "name": "Electrum (JSON)", "era": "2014 — дотепер", "files": "default_wallet",
     "depth": "Тип, версія, сховища ключів, адреси, шифрування"},
    {"code": "electrum_legacy", "name": "Electrum 1.x", "era": "2011–2014", "files": "electrum.dat", "depth": "Версія, шифрування"},
    {"code": "electrum_encrypted", "name": "Electrum, зашифрований файл", "era": "2017 — дотепер", "files": "default_wallet", "depth": "Формат"},
    {"code": "armory", "name": "Armory", "era": "2012–2018", "files": "armory_*.wallet", "depth": "Формат, версія, мережа"},
    {"code": "bitcoinj", "name": "bitcoinj: MultiBit Classic, Android", "era": "2011–2017", "files": "*.wallet", "depth": "Формат, мережа"},
    {"code": "openssl_backup", "name": "MultiBit .key, ранній Blockchain.info", "era": "2011–2015", "files": "*.key, *.aes.json", "depth": "Формат"},
    {"code": "blockchain_com", "name": "Blockchain.com wallet.aes.json", "era": "2013 — дотепер", "files": "wallet.aes.json",
     "depth": "Версія, параметри шифрування"},
    {"code": "h2_mvstore", "name": "Sparrow Wallet (H2)", "era": "2021 — дотепер", "files": "*.mv.db", "depth": "Формат"},
    {"code": "bip38", "name": "Паперовий гаманець BIP 38", "era": "2012 — дотепер", "files": "текст 6P…", "depth": "Формат"},
]
