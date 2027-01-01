"""Визначення типу файлу за вмістом, а не за розширенням."""

import math
from collections import Counter

MAGIC: list[tuple[int, bytes, str, str]] = [
    (0, b"SQLite format 3\x00", "sqlite", "База даних SQLite 3"),
    (0, b"%PDF-", "pdf", "Документ PDF"),
    (0, b"\x89PNG\r\n\x1a\n", "png", "Зображення PNG"),
    (0, b"\xff\xd8\xff", "jpeg", "Зображення JPEG"),
    (0, b"GIF87a", "gif", "Зображення GIF"),
    (0, b"GIF89a", "gif", "Зображення GIF"),
    (0, b"II*\x00", "tiff", "Зображення TIFF"),
    (0, b"MM\x00*", "tiff", "Зображення TIFF"),
    (4, b"ftypheic", "heic", "Зображення HEIC"),
    (0, b"PK\x03\x04", "zip", "Архів ZIP"),
    (0, b"PK\x05\x06", "zip", "Порожній архів ZIP"),
    (0, b"\x1f\x8b", "gzip", "Стиснений файл gzip"),
    (0, b"BZh", "bzip2", "Стиснений файл bzip2"),
    (0, b"\xfd7zXZ\x00", "xz", "Стиснений файл XZ"),
    (0, b"(\xb5/\xfd", "zstd", "Стиснений файл Zstandard"),
    (0, b"7z\xbc\xaf\x27\x1c", "7z", "Архів 7-Zip"),
    (0, b"Rar!\x1a\x07", "rar", "Архів RAR"),
    (257, b"ustar", "tar", "Архів TAR"),
    (0, b"\x7fELF", "elf", "Програма Linux (ELF)"),
    (0, b"MZ", "pe", "Програма Windows (PE)"),
    (0, b"\xcf\xfa\xed\xfe", "macho", "Програма macOS (Mach-O)"),
    (0, b"\xca\xfe\xba\xbe", "macho_fat", "Універсальна програма macOS або клас Java"),
    (0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole", "Документ Microsoft Office 97–2003"),
    (0, b"LUKS\xba\xbe", "luks", "Зашифрований том LUKS"),
    (0, b"KDMV", "vmdk", "Образ диска VMware"),
    (0, b"QFI\xfb", "qcow2", "Образ диска QEMU"),
    (0, b"conectix", "vhd", "Образ диска VHD"),
    (0, b"-----BEGIN PGP MESSAGE", "pgp", "Повідомлення PGP"),
    (0, b"Salted__", "openssl", "Дані, зашифровані OpenSSL"),
    (0, b"\x03\xd9\xa2\x9a", "keepass", "База паролів KeePass"),
    (0, b"RIFF", "riff", "Медіаконтейнер RIFF"),
    (0, b"ID3", "mp3", "Аудіо MP3"),
]

EXT = {
    "sqlite": {"sqlite", "sqlite3", "db", "dat"}, "pdf": {"pdf"}, "png": {"png"}, "jpeg": {"jpg", "jpeg"}, "gif": {"gif"},
    "tiff": {"tif", "tiff"}, "heic": {"heic", "heif"}, "gzip": {"gz", "tgz"}, "bzip2": {"bz2"}, "xz": {"xz"}, "7z": {"7z"},
    "rar": {"rar"}, "tar": {"tar"}, "pe": {"exe", "dll", "sys"},
    "zip": {"zip", "docx", "xlsx", "pptx", "jar", "apk", "odt", "ods", "epub", "aes"},
}


def identify(data: bytes) -> tuple[str, str]:
    for off, magic, code, name in MAGIC:
        if data[off : off + len(magic)] == magic:
            return code, name
    if len(data) >= 512 and data[510:512] == b"\x55\xaa" and data[0] in (0xEB, 0xE9, 0x33, 0xFA):
        return "disk", "Завантажувальний сектор або образ диска"
    sample = data[:65536]
    if not sample:
        return "empty", "Порожній файл"
    for enc in ("utf-8", "utf-16"):
        if enc == "utf-16" and sample[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            text = sample[: len(sample) - 4 if len(data) > 65536 else None].decode(enc)
        except UnicodeDecodeError:
            continue
        if sum(c.isprintable() or c in "\r\n\t\f" for c in text) >= 0.97 * max(len(text), 1):
            return "text", "Текстовий файл"
    return "binary", "Невідомі двійкові дані"


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    step = max(1, len(data) // (4 * 1024 * 1024))
    sample = data[::step]
    n = len(sample)
    return round(-sum(c / n * math.log2(c / n) for c in Counter(sample).values()), 4)


def extension_mismatch(name: str, code: str) -> bool:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return bool(ext and code in EXT and ext not in EXT[code]) and ext not in ("bak", "backup", "old", "tmp", "bin")
