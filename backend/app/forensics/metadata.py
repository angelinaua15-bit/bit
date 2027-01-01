"""Метадані файлів. Архіви лише перелічуються: вкладені файли не розпаковуються на диск."""

import gzip
import io
import re
import sqlite3
import struct
import tarfile
import zipfile
from datetime import UTC, datetime

from PIL import ExifTags, Image

LIST_LIMIT = 500


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).isoformat() if ts else None


def extract(data: bytes, code: str) -> dict:
    fn = {"zip": _zip, "gzip": _gzip, "tar": _tar, "sqlite": _sqlite, "pdf": _pdf, "png": _image, "jpeg": _image, "tiff": _image,
          "gif": _image, "text": _text}.get(code)
    if not fn:
        return {}
    try:
        return fn(data)
    except Exception as exc:
        return {"Помилка розбору": f"{type(exc).__name__}: структура файлу пошкоджена або нестандартна"}


def _zip(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        broken = None
        if sum(i.file_size for i in infos) < 256 * 1024 * 1024 and not any(i.flag_bits & 1 for i in infos):
            broken = z.testzip()
        return {
            "Файлів в архіві": len(infos), "Розмір після розпакування": sum(i.file_size for i in infos),
            "Захищено паролем": any(i.flag_bits & 1 for i in infos), "Пошкоджений файл": broken,
            "Коментар": z.comment.decode("utf-8", "replace")[:500] or None,
            "entries": [{"name": i.filename, "size": i.file_size, "modified": "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(*i.date_time)}
                        for i in infos[:LIST_LIMIT]],
        }


def _gzip(data: bytes) -> dict:
    flags, mtime, osid = data[3], struct.unpack("<I", data[4:8])[0], data[9]
    name = None
    if flags & 8:
        start = 10 + (2 + struct.unpack("<H", data[10:12])[0] if flags & 4 else 0)
        name = data[start : data.index(b"\0", start)].decode("latin-1")
    size, ok = 0, True
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            while chunk := g.read(1 << 20):
                size += len(chunk)
                if size > 1 << 30:
                    break
    except (OSError, EOFError):
        ok = False
    return {"Початкова назва": name, "Час зміни": _iso(mtime), "Система": {0: "FAT", 3: "Unix", 7: "Macintosh", 11: "NTFS"}.get(osid),
            "Розмір після розпакування": size, "Контрольна сума": "збігається" if ok else "не збігається"}


def _tar(data: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        members = t.getmembers()
        return {"Файлів в архіві": len(members), "Власники": sorted({m.uname for m in members if m.uname})[:20],
                "entries": [{"name": m.name, "size": m.size, "modified": _iso(m.mtime)} for m in members[:LIST_LIMIT]]}


def _sqlite(data: bytes) -> dict:
    size = struct.unpack(">H", data[16:18])[0]
    enc = {1: "UTF-8", 2: "UTF-16le", 3: "UTF-16be"}.get(struct.unpack(">I", data[56:60])[0])
    ver = struct.unpack(">I", data[96:100])[0]
    out = {
        "Розмір сторінки": 65536 if size == 1 else size, "Сторінок": struct.unpack(">I", data[28:32])[0], "Кодування": enc,
        "application_id": f"0x{struct.unpack('>I', data[68:72])[0]:08x}", "user_version": struct.unpack(">I", data[60:64])[0],
        "Версія SQLite": f"{ver // 1000000}.{ver // 1000 % 1000}.{ver % 1000}" if ver else None,
        "Режим WAL": data[18] == 2,
    }
    img = bytearray(data)
    if img[18] == 2:
        img[18] = img[19] = 1
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(bytes(img))
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 100")]
        out["Таблиці"] = names
    finally:
        db.close()
    return out


def _pdf(data: bytes) -> dict:
    out = {"Версія": data[5:8].decode("latin-1"), "Зашифровано": b"/Encrypt" in data, "Завершено коректно": b"%%EOF" in data[-2048:],
           "Збережень": data.count(b"%%EOF")}
    for key, title in ((b"Title", "Назва"), (b"Author", "Автор"), (b"Creator", "Створено в"), (b"Producer", "Генератор PDF"),
                       (b"CreationDate", "Дата створення"), (b"ModDate", "Дата зміни")):
        if m := re.search(rb"/" + key + rb"\s*\(((?:[^()\\]|\\.){0,300})\)", data):
            raw = m.group(1)
            out[title] = raw.decode("utf-16", "replace") if raw[:2] in (b"\xfe\xff", b"\xff\xfe") else raw.decode("latin-1")
    return out


def _image(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as im:
        out = {"Формат": im.format, "Розміри": f"{im.width} × {im.height}", "Режим кольору": im.mode}
        for k, v in im.getexif().items():
            tag = ExifTags.TAGS.get(k, str(k))
            if tag in ("Make", "Model", "Software", "DateTime", "Artist", "Copyright", "ImageDescription"):
                out[tag] = str(v)[:200]
        gps = im.getexif().get_ifd(ExifTags.IFD.GPSInfo)
        out["Містить геокоординати"] = bool(gps)
    return out


def _text(data: bytes) -> dict:
    bom = {b"\xef\xbb\xbf": "UTF-8 з BOM", b"\xff\xfe": "UTF-16le", b"\xfe\xff": "UTF-16be"}
    enc = next((v for k, v in bom.items() if data.startswith(k)), "UTF-8")
    return {"Кодування": enc, "Рядків": data.count(b"\n") + (not data.endswith(b"\n")),
            "Кінці рядків": "Windows (CRLF)" if b"\r\n" in data else "Unix (LF)"}
