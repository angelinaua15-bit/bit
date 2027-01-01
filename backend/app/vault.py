"""Шифрування на диску: AES-256-GCM з окремим ключем для кожного файлу.

Формат файлу: b"LBRE1" | 8 байтів префікса nonce | блоки по 1 МіБ (+16 байтів тегу).
AAD кожного блока містить ідентифікатор доказу, номер блока та ознаку останнього,
тому переставлення, обрізання чи підміна блоків виявляються під час читання.
"""

import os
import struct
from collections.abc import Iterator
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import get_settings

MAGIC = b"LBRE1"
CHUNK = 1024 * 1024


class VaultError(Exception):
    pass


def _master() -> AESGCM:
    return AESGCM(bytes.fromhex(get_settings().master_key))


def seal(data: bytes, context: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + _master().encrypt(nonce, data, context.encode())


def unseal(blob: bytes, context: str) -> bytes:
    try:
        return _master().decrypt(blob[:12], blob[12:], context.encode())
    except InvalidTag as exc:
        raise VaultError("Не вдалося розшифрувати: інший MASTER_KEY або пошкоджені дані") from exc


def _aad(ident: str, index: int, last: bool) -> bytes:
    return f"{ident}|{index}|{int(last)}".encode()


class EncryptedWriter:
    def __init__(self, path: Path, ident: str):
        self.path, self.ident = path, ident
        self.key = AESGCM.generate_key(256)
        self._gcm, self._prefix = AESGCM(self.key), os.urandom(8)
        self._buf, self._index = bytearray(), 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "xb")
        self._fh.write(MAGIC + self._prefix)

    def _emit(self, block: bytes, last: bool) -> None:
        nonce = self._prefix + struct.pack(">I", self._index)
        self._fh.write(self._gcm.encrypt(nonce, block, _aad(self.ident, self._index, last)))
        self._index += 1

    def write(self, data: bytes) -> None:
        self._buf += data
        while len(self._buf) > CHUNK:
            self._emit(bytes(self._buf[:CHUNK]), False)
            del self._buf[:CHUNK]

    def close(self) -> bytes:
        self._emit(bytes(self._buf), True)
        self._fh.flush()
        os.fsync(self._fh.fileno())
        self._fh.close()
        os.chmod(self.path, 0o400)
        return seal(self.key, f"evidence:{self.ident}")

    def abort(self) -> None:
        self._fh.close()
        self.path.unlink(missing_ok=True)


def read_encrypted(path: Path, ident: str, wrapped_key: bytes) -> Iterator[bytes]:
    gcm = AESGCM(unseal(wrapped_key, f"evidence:{ident}"))
    try:
        size = path.stat().st_size
        fh = open(path, "rb")
    except OSError as exc:
        raise VaultError("Файл доказу відсутній у сховищі") from exc
    with fh:
        if fh.read(len(MAGIC)) != MAGIC:
            raise VaultError("Невідомий формат сховища")
        prefix, index = fh.read(8), 0
        while True:
            block = fh.read(CHUNK + 16)
            last = fh.tell() >= size
            try:
                yield gcm.decrypt(prefix + struct.pack(">I", index), block, _aad(ident, index, last))
            except (InvalidTag, ValueError) as exc:
                raise VaultError(f"Блок {index} не пройшов перевірку цілісності") from exc
            index += 1
            if last:
                return
