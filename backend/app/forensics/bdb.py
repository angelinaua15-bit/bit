"""Читання файлів Berkeley DB (btree) лише на читання, без бібліотеки BDB.

Сторінки обходяться послідовно, тому записи можна побачити навіть тоді, коли дерево пошкоджене
і Bitcoin Core відмовляється відкривати гаманець.
"""

import struct
from dataclasses import dataclass, field

BTREE_MAGIC = 0x00053162
P_OVERFLOW, P_LBTREE, P_BTREEMETA = 7, 5, 9


@dataclass
class BdbFile:
    page_size: int
    version: int
    endian: str
    pages: int
    last_page: int
    records: list[tuple[bytes, bytes]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    leaf_pages: int = 0
    unflushed: bool = False


def is_bdb(data: bytes) -> bool:
    return len(data) >= 512 and data[12:16] in (b"\x62\x31\x05\x00", b"\x00\x05\x31\x62")


def parse(data: bytes, max_records: int = 2_000_000) -> BdbFile:
    en = "<" if data[12:16] == b"\x62\x31\x05\x00" else ">"
    version, page_size = struct.unpack(en + "II", data[16:24])
    if page_size < 512 or page_size > 65536 or page_size & (page_size - 1):
        raise ValueError("Недійсний розмір сторінки BDB")
    last_page = struct.unpack(en + "I", data[32:36])[0]
    f = BdbFile(page_size, version, en, len(data) // page_size, last_page)
    if data[24]:
        f.problems.append("База використовує власне шифрування BDB: записи прочитати неможливо")
        return f
    if len(data) % page_size:
        f.problems.append("Розмір файлу не кратний розміру сторінки: файл, імовірно, обрізано")
    if last_page + 1 > f.pages:
        f.problems.append(f"Бракує сторінок: заголовок очікує {last_page + 1}, у файлі {f.pages}")

    bad_numbers = bad_pages = 0
    for n in range(f.pages):
        page = data[n * page_size : (n + 1) * page_size]
        lsn_file, lsn_off, pgno = struct.unpack(en + "III", page[:12])
        kind = page[25]
        if pgno != n and any(page[:26]):
            bad_numbers += 1
            continue
        # Core скидає LSN під час коректного закриття; (0,1) означає «без журналу».
        if kind in (P_LBTREE, P_BTREEMETA, P_OVERFLOW) and lsn_file != 0:
            f.unflushed = True
        if kind != P_LBTREE:
            continue
        f.leaf_pages += 1
        try:
            f.records += _leaf(data, page, page_size, en, f.pages)
        except (struct.error, ValueError, IndexError):
            bad_pages += 1
        if len(f.records) > max_records:
            raise ValueError("Забагато записів у базі")
    if bad_numbers:
        f.problems.append(f"Сторінок із неправильним номером: {bad_numbers}")
    if bad_pages:
        f.problems.append(f"Пошкоджених сторінок із даними: {bad_pages}")
    return f


def _leaf(data: bytes, page: bytes, size: int, en: str, pages: int) -> list[tuple[bytes, bytes]]:
    count = struct.unpack(en + "H", page[20:22])[0]
    if count % 2 or 26 + 2 * count > size:
        raise ValueError("сторінка")
    offs = struct.unpack(f"{en}{count}H", page[26 : 26 + 2 * count])
    out = []
    for k, v in zip(offs[::2], offs[1::2], strict=True):
        key, val = _item(data, page, k, size, en, pages), _item(data, page, v, size, en, pages)
        if key is not None and val is not None:
            out.append((key, val))
    return out


def _item(data: bytes, page: bytes, off: int, size: int, en: str, pages: int) -> bytes | None:
    length, kind = struct.unpack(en + "HB", page[off : off + 3])
    if kind & 0x80:  # запис позначено видаленим
        return None
    if kind == 1:
        if off + 3 + length > size:
            raise ValueError("елемент")
        return page[off + 3 : off + 3 + length]
    if kind == 3:
        pgno, total = struct.unpack(en + "II", page[off + 4 : off + 12])
        buf, seen = bytearray(), set()
        while pgno and len(buf) < total:
            if pgno in seen or pgno >= pages:
                raise ValueError("ланцюжок")
            seen.add(pgno)
            p = data[pgno * size : (pgno + 1) * size]
            if p[25] != P_OVERFLOW:
                raise ValueError("ланцюжок")
            buf += p[26 : 26 + struct.unpack(en + "H", p[22:24])[0]]
            pgno = struct.unpack(en + "I", p[16:20])[0]
        if len(buf) != total:
            raise ValueError("ланцюжок")
        return bytes(buf)
    return None
