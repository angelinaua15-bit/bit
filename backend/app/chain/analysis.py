"""Аналітика ланцюга.

Кожен результат розділено на `facts` (прямо випливають із даних блокчейну) та
`assumptions` (евристики з рівнем упевненості й підставою). Змішувати їх не можна.
"""

import time
from collections import defaultdict
from datetime import UTC, datetime
from statistics import median

DAY = 86400
YEAR = 365.25 * DAY


def btc(sats: int | None) -> str:
    return "невідомо" if sats is None else f"{sats / 1e8:.8f}".rstrip("0").rstrip(".").replace(".", ",") + " BTC"


def day(ts: int | None) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%d.%m.%Y") if ts else "невідомо"


def fact(text: str, ref: str | None = None) -> dict:
    return {"text": text, "ref": ref}


def guess(text: str, confidence: str, basis: str) -> dict:
    return {"text": text, "confidence": confidence, "basis": basis}


def plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    return few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many


def span(seconds: float) -> str:
    if seconds >= YEAR:
        y, m = int(seconds // YEAR), int(seconds % YEAR // (YEAR / 12))
        out = f"{y} {plural(y, 'рік', 'роки', 'років')}"
        return out + (f" {m} міс." if m else "")
    d = int(seconds // DAY)
    if d < 1:
        return "менше доби"
    return f"{d} {plural(d, 'день', 'дні', 'днів')}"


# --- адреса --------------------------------------------------------------------


def entry(tx: dict, address: str) -> dict:
    """Що транзакція змінила саме для цієї адреси."""
    got = sum(o["value"] for o in tx["vout"] if o["address"] == address)
    spent = sum(i["prevout"]["value"] for i in tx["vin"] if i["prevout"] and i["prevout"]["address"] == address)
    return {
        "txid": tx["txid"], "time": tx["status"]["time"], "height": tx["status"]["height"],
        "confirmed": tx["status"]["confirmed"], "received": got, "spent": spent, "delta": got - spent,
        "direction": "out" if spent and got - spent < 0 else "in", "fee": tx["fee"] if spent else None,
        "coinbase": any(i["coinbase"] for i in tx["vin"]),
    }


def address_analysis(address: str, kind: str, history: dict, info: dict, now: int | None = None) -> dict:
    now = now or int(time.time())
    txs, complete = history["txs"], history["complete"]
    rows = [entry(t, address) for t in txs]
    conf = sorted((r for r in rows if r["confirmed"] and r["time"]), key=lambda r: (r["height"], r["spent"]))
    first, last = (conf[0], conf[-1]) if conf else (None, None)
    outs = [r for r in conf if r["spent"]]
    last_out = outs[-1] if outs else None

    balance, series = (0 if complete else None), []
    if complete:
        for r in conf:
            balance += r["delta"]
            series.append({"time": r["time"], "height": r["height"], "balance": balance})

    buckets: dict[str, dict] = defaultdict(lambda: {"received": 0, "spent": 0, "count": 0})
    for r in conf:
        b = buckets[datetime.fromtimestamp(r["time"], UTC).strftime("%Y-%m")]
        b["received"] += max(r["delta"], 0)
        b["spent"] += max(-r["delta"], 0)
        b["count"] += 1

    peers: dict[str, dict] = defaultdict(lambda: {"in": 0, "out": 0, "txs": 0})
    cluster: dict[str, int] = defaultdict(int)
    for t in txs:
        ins = {i["prevout"]["address"] for i in t["vin"] if i["prevout"] and i["prevout"]["address"]}
        mine = address in ins
        if mine:
            for a in ins - {address}:
                cluster[a] += 1
            for o in t["vout"]:
                if o["address"] and o["address"] != address:
                    peers[o["address"]]["out"] += o["value"]
                    peers[o["address"]]["txs"] += 1
        else:
            share = sum(o["value"] for o in t["vout"] if o["address"] == address)
            for a in ins:
                peers[a]["in"] += share // max(len(ins), 1)
                peers[a]["txs"] += 1

    facts, notes = [], []
    if info.get("confirmed") is not None:
        facts.append(fact(f"Підтверджений баланс: {btc(info['confirmed'])} (висота {info['height']})."))
    if info.get("tx_count") is not None:
        facts.append(fact(f"Усього транзакцій за участі адреси: {info['tx_count']}."))
    if first and complete:
        facts.append(fact(f"Перша поява в ланцюгу: {day(first['time'])}, блок {first['height']}.", first["txid"]))
    if last:
        facts.append(fact(f"Остання підтверджена активність: {day(last['time'])}, блок {last['height']}.", last["txid"]))
    if last_out:
        facts.append(fact(f"Останнє витрачання: {day(last_out['time'])}, блок {last_out['height']}.", last_out["txid"]))
    elif conf and complete:
        facts.append(fact("З цієї адреси ніколи не витрачали кошти."))
    mined = [r for r in conf if r["coinbase"]]
    if mined:
        facts.append(fact(f"Отримано винагороду за блок: {len(mined)} {plural(len(mined), 'раз', 'рази', 'разів')}.", mined[0]["txid"]))
    exposed = bool(outs) or kind == "p2tr"
    if outs:
        facts.append(fact("Публічний ключ або скрипт адреси розкрито в ланцюгу під час витрачання.", outs[0]["txid"]))

    bal = info.get("confirmed") or 0
    idle = now - last_out["time"] if last_out else (now - first["time"] if first and complete else None)
    if idle and bal > 0:
        since = "останнього витрачання" if last_out else "першого надходження"
        facts.append(fact(f"Від {since} минуло {span(idle)}."))
        if idle > 10 * YEAR:
            notes.append(guess(
                "Власник міг втратити доступ до ключа, але так само міг свідомо зберігати кошти.", "low",
                "Немає витрачань понад 10 років за ненульового балансу. Тривалість спокою не доводить втрати ключа."))
        elif idle > 5 * YEAR:
            notes.append(guess("Схоже на довгострокове зберігання.", "medium", "Понад 5 років без витрачань."))
    dust_in = [r for r in conf if r["direction"] == "in" and 0 < r["received"] <= 1000]
    if last_out and dust_in and dust_in[-1]["time"] > last_out["time"] + YEAR:
        notes.append(guess("Частина пізніх надходжень схожа на розсилання «пилу», а не на дії власника.", "medium",
                           f"{len(dust_in)} надходжень до 1000 сатоші. Вхідний платіж може надіслати будь-хто."))
    if cluster:
        notes.append(guess(
            f"Ще {len(cluster)} {plural(len(cluster), 'адреса може', 'адреси можуть', 'адрес можуть')} належати тому самому власнику.", "medium",
            "Евристика спільних входів: адреси разом підписували транзакції. Не діє для CoinJoin і PayJoin."))
    if not complete:
        notes.append(guess(
            f"Висновки про ранню історію неповні: завантажено {len(txs)} із {history['total']} транзакцій.", "high",
            "Ліміт MAX_HISTORY_TXS."))

    stats = {
        "first_seen": first if complete else None, "last_seen": last, "last_spent": last_out, "idle_seconds": idle,
        "pubkey_exposed": exposed, "coinbase_count": len(mined), "incoming": sum(r["direction"] == "in" for r in conf),
        "outgoing": sum(r["direction"] == "out" for r in conf),
    }
    top = sorted(peers.items(), key=lambda p: -(p[1]["in"] + p[1]["out"]))[:25]
    return {
        "facts": facts, "assumptions": notes, "stats": stats, "series": series,
        "months": [{"month": k, **v} for k, v in sorted(buckets.items())],
        "counterparties": [{"address": a, **v} for a, v in top],
        "cluster": [{"address": a, "shared_txs": n} for a, n in sorted(cluster.items(), key=lambda p: -p[1])[:50]],
        "complete": complete, "loaded": len(txs), "total": history["total"], "source": history["source"],
    }


def filter_entries(rows: list[dict], direction: str | None, min_sats: int | None, since: int | None, until: int | None) -> list[dict]:
    return [
        r for r in rows
        if (not direction or r["direction"] == direction) and (not min_sats or abs(r["delta"]) >= min_sats)
        and (not since or (r["time"] or 1 << 60) >= since) and (not until or (r["time"] or 1 << 60) < until)
    ]


# --- UTXO ------------------------------------------------------------------------

INPUT_VB = {"p2pkh": 148, "p2sh": 91, "p2wpkh": 68, "p2tr": 57.5}


def utxo_analysis(kind: str, utxos: dict, fee_rate: float | None, now: int | None = None) -> dict:
    now = now or int(time.time())
    items = sorted(utxos["items"], key=lambda u: -u["value"])
    vb = INPUT_VB.get(kind)
    rate = fee_rate or 1
    for u in items:
        u["age_seconds"] = now - u["time"] if u.get("time") else None
        u["spend_cost"] = round(vb * rate) if vb else None
        u["uneconomic"] = bool(vb and u["value"] <= vb * rate)
    bands = [("до місяця", 30 * DAY), ("1–12 міс.", YEAR), ("1–3 роки", 3 * YEAR), ("3–5 років", 5 * YEAR),
             ("5–10 років", 10 * YEAR), ("понад 10 років", float("inf"))]
    ages = [{"label": n, "value": 0, "count": 0} for n, _ in bands]
    for u in items:
        if u["age_seconds"] is None:
            continue
        i = next(k for k, (_, top) in enumerate(bands) if u["age_seconds"] < top)
        ages[i]["value"] += u["value"]
        ages[i]["count"] += 1
    total = sum(u["value"] for u in items)
    uneconomic = [u for u in items if u["uneconomic"]]
    return {
        "items": items, "total": total, "count": len(items), "ages": ages, "fee_rate": rate,
        "uneconomic_count": len(uneconomic), "uneconomic_value": sum(u["value"] for u in uneconomic),
        "sweep_cost": round(vb * rate * len(items)) if vb else None,
        "median_value": int(median([u["value"] for u in items])) if items else None,
        "source": utxos["source"], "height": utxos["height"],
    }


# --- транзакція ------------------------------------------------------------------


def _round(v: int) -> bool:
    return v >= 100_000 and v % 100_000 == 0


def tx_analysis(tx: dict, height: int) -> dict:
    vin, vout, st = tx["vin"], tx["vout"], tx["status"]
    vsize = -(-tx["weight"] // 4)
    coinbase = bool(vin and vin[0]["coinbase"])
    total_out = sum(o["value"] for o in vout)
    total_in = None if coinbase or any(not i["prevout"] for i in vin) else sum(i["prevout"]["value"] for i in vin)
    rate = round(tx["fee"] / vsize, 3) if tx["fee"] is not None and vsize else None
    conf = height - st["height"] + 1 if st["confirmed"] else 0
    in_addrs = {i["prevout"]["address"] for i in vin if i["prevout"] and i["prevout"]["address"]}
    pay = [o for o in vout if o["type"] != "op_return"]
    rbf = any(i["sequence"] < 0xFFFFFFFE for i in vin) and not coinbase
    segwit = any(i["witness"] for i in vin)

    facts = [
        fact(f"Підтверджено в блоці {st['height']} ({day(st['time'])}), підтверджень: {conf}." if st["confirmed"]
             else "Ще не підтверджено: перебуває в mempool."),
        fact(f"Входів: {len(vin)}, виходів: {len(vout)}, передано {btc(total_out)}."),
    ]
    if coinbase:
        facts.append(fact("Це coinbase: нові монети та комісії блока отримує майнер."))
    elif tx["fee"] is not None:
        facts.append(fact(f"Комісія {tx['fee']} сат, {str(rate).replace('.', ',')} сат/vB."))
    if rbf:
        facts.append(fact("Сигналізує про можливість заміни (BIP 125)."))
    for o in vout:
        if o["type"] == "op_return":
            facts.append(fact(f"Містить дані OP_RETURN: {len(o['script']) // 2 - 1} байтів."))
            break

    notes, tags, change = [], [], None
    values = [o["value"] for o in pay]
    same = max((values.count(v) for v in set(values)), default=0)
    if not coinbase:
        if same >= 3 and len(vin) >= same and len(in_addrs) >= same:
            tags.append("coinjoin")
            notes.append(guess("Схоже на CoinJoin: спільна транзакція кількох учасників.", "medium",
                               f"{same} однакових виходів і щонайменше стільки ж різних адрес на вході."))
        elif len(in_addrs) > 1:
            notes.append(guess(f"Усі {len(in_addrs)} вхідні адреси, ймовірно, контролює одна сторона.", "medium",
                               "Евристика спільних входів: для підпису потрібні всі ключі."))
        if len(vin) >= 5 and len(pay) == 1:
            tags.append("consolidation")
            notes.append(guess("Схоже на консолідацію власних монет.", "medium", "Багато входів і один вихід."))
        if len(pay) >= 10 and len(vin) <= max(3, len(pay) // 5):
            tags.append("batch")
            notes.append(guess("Схоже на пакетну виплату біржі або сервісу.", "medium", f"{len(pay)} отримувачів з кількох входів."))
        if len(pay) == 2 and "coinjoin" not in tags:
            votes: dict[int, list[str]] = {0: [], 1: []}
            in_types = {i["prevout"]["type"] for i in vin if i["prevout"]}
            for n, o in enumerate(pay):
                if o["address"] in in_addrs:
                    votes[n] += ["адреса збігається з вхідною"] * 3
                if len(in_types) == 1 and o["type"] in in_types and pay[1 - n]["type"] not in in_types:
                    votes[n].append("тип скрипту збігається з входами")
                if _round(pay[1 - n]["value"]) and not _round(o["value"]):
                    votes[n].append("інша сума кругла")
            best = max(votes, key=lambda k: len(votes[k]))
            if len(votes[best]) > len(votes[1 - best]):
                change = vout.index(pay[best])
                notes.append(guess(f"Вихід №{change} ({btc(pay[best]['value'])}), імовірно, є рештою відправника.",
                                   "high" if len(votes[best]) >= 3 else "medium" if len(votes[best]) == 2 else "low",
                                   "; ".join(dict.fromkeys(votes[best])).capitalize() + "."))
        if len(pay) == 1 and len(vin) == 1:
            notes.append(guess("Можливий переказ усього залишку або перенесення між власними гаманцями.", "low",
                               "Один вхід, один вихід, без решти."))
    return {
        "facts": facts, "assumptions": notes, "tags": tags, "likely_change": change, "vsize": vsize, "fee_rate": rate,
        "total_in": total_in, "total_out": total_out, "confirmations": conf, "coinbase": coinbase, "rbf": rbf, "segwit": segwit,
    }


async def tx_graph(chain, txid: str, limit: int = 12) -> dict:
    """Один крок зв'язків: звідки прийшли входи та куди пішли виходи."""
    tx = await chain.tx(txid)
    spends = await chain.outspends(tx)
    nodes = {tx["txid"]: {"id": tx["txid"], "kind": "tx", "role": "center", "value": sum(o["value"] for o in tx["vout"]),
                          "time": tx["status"]["time"]}}
    edges, hidden = [], {"in": 0, "out": 0}
    parents: dict[str, int] = defaultdict(int)
    for i in tx["vin"]:
        if i["coinbase"]:
            nodes["coinbase"] = {"id": "coinbase", "kind": "coinbase", "role": "in", "value": sum(o["value"] for o in tx["vout"])}
            edges.append({"from": "coinbase", "to": tx["txid"], "value": sum(o["value"] for o in tx["vout"]), "address": None})
        else:
            parents[i["txid"]] += i["prevout"]["value"] if i["prevout"] else 0
    ranked = sorted(parents.items(), key=lambda p: -p[1])
    hidden["in"] = max(0, len(ranked) - limit)
    for p, v in ranked[:limit]:
        addrs = {i["prevout"]["address"] for i in tx["vin"] if i["txid"] == p and i["prevout"]}
        nodes[p] = {"id": p, "kind": "tx", "role": "in", "value": v}
        edges.append({"from": p, "to": tx["txid"], "value": v, "address": next(iter(addrs)) if len(addrs) == 1 else None})
    outs = sorted(((n, o) for n, o in enumerate(tx["vout"]) if o["type"] != "op_return"), key=lambda p: -p[1]["value"])
    hidden["out"] = max(0, len(outs) - limit)
    for n, o in outs[:limit]:
        s = spends["items"][n]
        if s["spent"] and s["txid"]:
            node = {"id": s["txid"], "kind": "tx", "role": "out", "value": o["value"]}
        else:
            node = {"id": f"{tx['txid']}:{n}", "kind": "spent_unknown" if s["spent"] else "utxo", "role": "out", "value": o["value"],
                    "address": o["address"]}
        if node["id"] in nodes and nodes[node["id"]]["role"] == "out":
            nodes[node["id"]]["value"] += o["value"]
        else:
            nodes.setdefault(node["id"], node)
        edges.append({"from": tx["txid"], "to": node["id"], "value": o["value"], "address": o["address"]})
    return {"nodes": list(nodes.values()), "edges": edges, "hidden": hidden, "source": spends["source"],
            "spender_known": spends["spender_known"]}
