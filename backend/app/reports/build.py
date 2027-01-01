"""Звіт — це впорядкований список розділів. Той самий вміст показує інтерфейс і віддають PDF, CSV та JSON."""

import csv
import hashlib
import io
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..chain import analysis as an
from ..chain.address import TYPE_NAMES
from ..chain.service import get_chain
from ..errors import AppError, NotFound
from ..models import Asset, AuditEvent, Authorization, Case, Client, Evidence, RecoveryRecord, User

BASIS = {"owner": "Власник", "heir": "Спадкоємець", "court_order": "Рішення суду", "power_of_attorney": "Довіреність", "corporate": "Уповноважена особа компанії"}
AUTH = {"pending": "Очікує перевірки", "verified": "Підтверджено", "rejected": "Відхилено", "revoked": "Відкликано"}


def kv(title: str, rows: list[tuple[str, object]]) -> dict:
    return {"type": "kv", "title": title, "rows": [[k, "—" if v is None else str(v)] for k, v in rows]}


def table(title: str, columns: list[str], rows: list[list], note: str | None = None) -> dict:
    return {"type": "table", "title": title, "columns": columns, "rows": [["—" if c is None else str(c) for c in r] for r in rows], "note": note}


def claims(facts: list[dict], notes: list[dict]) -> list[dict]:
    return [{"type": "facts", "title": "Підтверджені факти", "items": facts},
            {"type": "assumptions", "title": "Аналітичні припущення", "items": notes}]


def when(t) -> str:
    if t is None:
        return "—"
    if isinstance(t, datetime):
        return t.astimezone(UTC).strftime("%d.%m.%Y %H:%M UTC")
    return datetime.fromtimestamp(t, UTC).strftime("%d.%m.%Y %H:%M UTC")


SRC = {"core": "власний вузол Bitcoin Core", "esplora": "Esplora API"}


async def address_report(db: AsyncSession, ref: str) -> tuple[str, list[dict]]:
    chain = get_chain()
    info = await chain.address(db, ref)
    utxo = an.utxo_analysis(info["type"], await chain.utxos(db, ref), (await chain.fees()).get("medium"))
    sections = [kv("Об'єкт дослідження", [
        ("Адреса", ref), ("Тип", info["type_name"]), ("Мережа", info["network"]), ("Джерело даних", SRC[info["source"]] + (f" ({info['host']})" if info.get("host") else "")),
        ("Висота", info["height"]), ("Баланс", an.btc(info["confirmed"])), ("Отримано всього", an.btc(info["received"])),
        ("Витрачено всього", an.btc(info["sent"])), ("Транзакцій", info["tx_count"]), ("Невитрачених виходів", info["utxo_count"])])]
    try:
        hist = await chain.history(db, ref)
        a = an.address_analysis(ref, info["type"], hist, info)
        sections += claims(a["facts"], a["assumptions"])
        rows = [an.entry(t, ref) for t in hist["txs"]]
        sections.append(table("Транзакції", ["Дата", "Блок", "Txid", "Зміна балансу"],
                              [[when(r["time"]), r["height"], r["txid"], ("+" if r["delta"] > 0 else "") + an.btc(r["delta"])] for r in rows],
                              None if a["complete"] else f"Показано {len(rows)} найновіших із {a['total']}."))
        if a["counterparties"]:
            sections.append(table("Контрагенти", ["Адреса", "Отримано від", "Надіслано на", "Транзакцій"],
                                  [[c["address"], an.btc(c["in"]), an.btc(c["out"]), c["txs"]] for c in a["counterparties"]],
                                  "Розподіл надходжень між вхідними адресами однієї транзакції є наближеним."))
    except AppError as exc:
        sections.append({"type": "text", "title": "Історія", "text": exc.message})
    sections.append(table("Невитрачені виходи", ["Вихід", "Сума", "Блок", "Дата"],
                          [[f"{u['txid']}:{u['vout']}", an.btc(u["value"]), u["height"], when(u["time"])] for u in utxo["items"][:500]]))
    return f"Адреса {ref}", sections


async def tx_report(db: AsyncSession, ref: str) -> tuple[str, list[dict]]:
    chain = get_chain()
    t = await chain.tx(ref)
    a = an.tx_analysis(t, await chain.height())
    return f"Транзакція {t['txid']}", [
        kv("Об'єкт дослідження", [
            ("Txid", t["txid"]), ("Стан", "підтверджено" if t["status"]["confirmed"] else "у mempool"), ("Блок", t["status"]["height"]),
            ("Час", when(t["status"]["time"])), ("Комісія", f"{t['fee']} сат" if t["fee"] is not None else None), ("Ставка", f"{a['fee_rate']} сат/vB" if a["fee_rate"] else None),
            ("Розмір", f"{a['vsize']} vB"), ("Джерело даних", SRC[t["source"]])]),
        *claims(a["facts"], a["assumptions"]),
        table("Входи", ["№", "Звідки", "Адреса", "Сума"],
              [[n, "coinbase" if i["coinbase"] else f"{i['txid']}:{i['vout']}", i["prevout"] and i["prevout"]["address"], an.btc(i["prevout"]["value"]) if i["prevout"] else None] for n, i in enumerate(t["vin"])]),
        table("Виходи", ["№", "Тип", "Адреса", "Сума"], [[n, TYPE_NAMES[o["type"]], o["address"], an.btc(o["value"])] for n, o in enumerate(t["vout"])]),
    ]


async def case_report(db: AsyncSession, ref: str) -> tuple[str, list[dict]]:
    try:
        c = await db.get(Case, UUID(ref))
    except ValueError:
        c = None
    if not c:
        raise NotFound("Справу не знайдено")
    client = await db.get(Client, c.client_id) if c.client_id else None
    ev = (await db.scalars(select(Evidence).where(Evidence.case_id == c.id).order_by(Evidence.created_at))).all()
    sections = [kv("Справа", [("Номер", c.number), ("Назва", c.title), ("Стан", "відкрита" if c.status == "open" else "закрита"),
                              ("Режим лише для читання", "увімкнено" if c.read_only else "вимкнено"), ("Клієнт", client and client.name), ("Відкрито", when(c.created_at)), ("Опис", c.description)])]
    if client:
        auths = (await db.scalars(select(Authorization).where(Authorization.client_id == client.id).order_by(Authorization.created_at))).all()
        sections.append(table("Повноваження клієнта", ["Підстава", "Обсяг", "Стан", "Діє до", "Перевірено"],
                              [[BASIS[x.basis], x.scope, AUTH[x.status], when(x.valid_until), when(x.reviewed_at)] for x in auths]))
    sections.append(table("Реєстр доказів", ["Файл", "Тип", "Розмір, байтів", "SHA-256", "Прийнято", "Остання перевірка"],
                          [[e.name, e.kind, e.size, e.sha256, when(e.created_at), None if e.verified_ok is None else f"{'збігається' if e.verified_ok else 'НЕ ЗБІГАЄТЬСЯ'}, {when(e.verified_at)}"] for e in ev]))
    for e in ev:
        w = (e.analysis or {}).get("wallet")
        if not w:
            continue
        sections.append(kv(f"Гаманець: {e.name}", [
            ("Формат", w["name"]), ("Мережа", w["network"]), ("Зашифровано", {True: "так", False: "ні"}.get(w["encrypted"], "не визначено")),
            ("Найдавніший ключ", when(w["created"])), ("Адрес знайдено", w["address_count"]), ("Цілісність", "без пошкоджень" if w["integrity"] == "ok" else "пошкоджено")]))
        sections.append({"type": "facts", "title": "Результати аналізу", "items": [{"text": f["text"], "ref": None} for f in w["findings"] + w["warnings"]]})
    recs = (await db.scalars(select(RecoveryRecord).where(RecoveryRecord.case_id == c.id).order_by(RecoveryRecord.created_at))).all()
    sections.append(table("Записи відновлення", ["Час", "Крок", "Опис", "Результат"], [[when(r.created_at), r.step, r.summary, {"planned": "заплановано", "success": "успішно", "failed": "невдало", "info": "примітка"}[r.outcome]] for r in recs]))
    assets = (await db.scalars(select(Asset).where(Asset.case_id == c.id))).all()
    sections.append(table("Активи", ["Назва", "Адреса", "Володіння"], [[x.label, x.address, "доведено підписом" if x.ownership == "verified" else "не доведено"] for x in assets]))
    ids = [str(c.id), *(str(e.id) for e in ev)]
    log = (await db.scalars(select(AuditEvent).where(AuditEvent.object_id.in_(ids)).order_by(AuditEvent.id))).all()
    sections.append(table("Ланцюг зберігання", ["№", "Час", "Хто", "Дія", "Геш запису"], [[a.id, when(a.at), a.actor, a.action, a.hash[:16]] for a in log]))
    return f"Справа {c.number}: {c.title}", sections


BUILDERS = {"address": address_report, "tx": tx_report, "case": case_report}


async def build(db: AsyncSession, kind: str, ref: str, user: User) -> dict:
    title, sections = await BUILDERS[kind](db, ref)
    return {"title": title, "kind": kind, "subject": ref, "generated_at": datetime.now(UTC).isoformat(), "author": user.name, "sections": sections}


def digest(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _safe(cell: str) -> str:
    """Захист від формул у табличних редакторах; числа зі знаком лишаються числами."""
    return "'" + cell if cell[:1] in ("=", "@", "\t", "\r") or (cell[:1] in "+-" and not cell[1:2].isdigit()) and cell else cell


def to_csv(content: dict) -> str:
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    for s in content["sections"]:
        w.writerow([_safe(s["title"])])
        if s["type"] == "table":
            w.writerow(s["columns"])
            w.writerows([_safe(c) for c in r] for r in s["rows"])
        elif s["type"] == "kv":
            w.writerows([_safe(c) for c in r] for r in s["rows"])
        elif s["type"] == "facts":
            w.writerows([_safe(i["text"]), i.get("ref") or ""] for i in s["items"])
        elif s["type"] == "assumptions":
            w.writerows([_safe(i["text"]), i["confidence"], _safe(i["basis"])] for i in s["items"])
        else:
            w.writerow([_safe(s["text"])])
        w.writerow([])
    return buf.getvalue()
