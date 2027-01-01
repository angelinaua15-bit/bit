"""Сховище доказів: потокове приймання, геш під час запису, шифрування, лише читання після збереження."""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

from ..config import get_settings
from ..errors import AppError, Forbidden, NotFound
from ..models import Evidence
from ..vault import EncryptedWriter, VaultError, read_encrypted


async def save(chunks: AsyncIterator[bytes]) -> dict:
    limit = get_settings().max_upload_mb * 1024 * 1024
    ident = uuid.uuid4()
    path = get_settings().evidence_dir / ident.hex[:2] / f"{ident}.enc"
    writer, digest, size = await asyncio.to_thread(EncryptedWriter, path, str(ident)), hashlib.sha256(), 0
    try:
        async for chunk in chunks:
            size += len(chunk)
            if size > limit:
                raise AppError(f"Файл більший за дозволені {get_settings().max_upload_mb} МБ", 413, "too_large")
            digest.update(chunk)
            await asyncio.to_thread(writer.write, chunk)
        key = await asyncio.to_thread(writer.close)
    except BaseException:
        writer.abort()
        raise
    return {"id": ident, "path": str(path), "wrapped_key": key, "size": size, "sha256": digest.hexdigest()}


def load(e: Evidence) -> bytes:
    return b"".join(read_encrypted(Path(e.path), str(e.id), e.wrapped_key))


def stream(e: Evidence):
    return read_encrypted(Path(e.path), str(e.id), e.wrapped_key)


def verify(e: Evidence) -> tuple[bool, str]:
    h, size = hashlib.sha256(), 0
    try:
        for chunk in stream(e):
            h.update(chunk)
            size += len(chunk)
    except VaultError as exc:
        return False, str(exc)
    if size != e.size or h.hexdigest() != e.sha256:
        return False, "SHA-256 не збігається з гешем під час приймання"
    return True, "SHA-256 збігається з гешем під час приймання"


# --- тека лише для читання ------------------------------------------------------


def inbox_path(rel: str) -> Path:
    root = get_settings().inbox_dir.resolve()
    path = (root / rel).resolve()
    if path != root and root not in path.parents:
        raise Forbidden("Шлях виходить за межі теки доказів")
    return path


def list_inbox(rel: str = "") -> dict:
    root = get_settings().inbox_dir
    if not root.is_dir():
        raise NotFound("Теку доказів не підключено. Перевірте EVIDENCE_INBOX у файлі .env")
    here = inbox_path(rel)
    if not here.is_dir():
        raise NotFound("Такої теки немає")
    rows = []
    for p in sorted(here.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))[:2000]:
        if p.is_symlink() or p.name == ".gitkeep":
            continue
        st = p.stat()
        rows.append({"name": p.name, "path": str(p.relative_to(root)), "dir": p.is_dir(), "size": None if p.is_dir() else st.st_size,
                     "modified": datetime.fromtimestamp(st.st_mtime, UTC).isoformat()})
    return {"path": rel, "items": rows}


async def read_file(path: Path) -> AsyncIterator[bytes]:
    fh = await asyncio.to_thread(open, path, "rb")
    try:
        while chunk := await asyncio.to_thread(fh.read, 1 << 20):
            yield chunk
    finally:
        fh.close()
