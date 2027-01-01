"""Клієнт Esplora REST API (mempool.space, blockstream.info або власний electrs)."""

import asyncio

import httpx

from ..config import get_settings
from ..errors import AppError, NotFound, Unavailable

_TYPES = {"v0_p2wpkh": "p2wpkh", "v0_p2wsh": "p2wsh", "v1_p2tr": "p2tr", "p2pkh": "p2pkh", "p2sh": "p2sh",
          "p2pk": "p2pk", "multisig": "multisig", "op_return": "op_return"}


class Esplora:
    name = "esplora"

    def __init__(self):
        s = get_settings()
        self.base = s.esplora_url.rstrip("/")
        self.host = httpx.URL(self.base).host
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(s.esplora_timeout, connect=6), follow_redirects=True,
                                       headers={"User-Agent": "lost-bitcoin-research/1.0"})
        self._gate = asyncio.Semaphore(4)

    async def _get(self, path: str, missing: str = "Не знайдено в блокчейні"):
        async with self._gate:
            for attempt in range(3):
                try:
                    r = await self._http.get(self.base + path)
                except httpx.TimeoutException as exc:
                    if attempt == 2:
                        raise Unavailable(f"{self.host} не відповів вчасно") from exc
                    continue
                except httpx.HTTPError as exc:
                    raise Unavailable(f"Немає з'єднання з {self.host}") from exc
                if r.status_code == 429 or r.status_code >= 502:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                break
        if r.status_code == 404:
            raise NotFound(missing)
        if r.status_code == 429:
            raise Unavailable(f"{self.host} обмежив кількість запитів. Спробуйте за хвилину або підключіть власний вузол")
        if r.status_code == 400:
            if "too many" in r.text.lower():
                raise AppError("Адреса має забагато записів для публічного API", 422, "too_many")
            raise NotFound(missing)
        if not r.is_success:  # mempool.space для кешованих даних відповідає 203
            raise Unavailable(f"{self.host} відповів кодом {r.status_code}")
        try:
            return r.json() if "json" in r.headers.get("content-type", "") else r.text
        except ValueError as exc:
            raise Unavailable(f"{self.host} повернув пошкоджену відповідь") from exc

    async def status(self) -> dict:
        h = int(await self._get("/blocks/tip/height"))
        tip = await self._get(f"/block/{await self._get('/blocks/tip/hash')}")
        return {"height": h, "best_hash": tip["id"], "difficulty": tip["difficulty"], "host": self.host, "synced": True}

    async def height(self) -> int:
        return int(await self._get("/blocks/tip/height"))

    async def block(self, ref: str) -> dict:
        h = (await self._get(f"/block-height/{ref}", "Такого блока ще немає")).strip() if ref.isdigit() else ref.lower()
        b = self._block(await self._get(f"/block/{h}", "Такого блока немає в ланцюгу"))
        st = await self._get(f"/block/{h}/status")
        b["next"] = st.get("next_best")
        return b

    @staticmethod
    def _block(b: dict) -> dict:
        return {
            "hash": b["id"], "height": b["height"], "time": b["timestamp"], "median_time": b.get("mediantime"),
            "tx_count": b["tx_count"], "size": b["size"], "weight": b["weight"], "merkle_root": b["merkle_root"],
            "previous": b.get("previousblockhash"), "next": None, "nonce": b["nonce"], "bits": f"{b['bits']:08x}",
            "difficulty": b["difficulty"], "version": b["version"],
        }

    async def block_txs(self, block_hash: str, start: int) -> list[dict]:
        return [self._tx(t) for t in await self._get(f"/block/{block_hash}/txs/{start - start % 25}")]

    async def recent_blocks(self, count: int = 8) -> list[dict]:
        return [self._block(b) for b in (await self._get("/blocks"))[:count]]

    @staticmethod
    def _out(o: dict) -> dict:
        return {"value": o["value"], "script": o["scriptpubkey"], "type": _TYPES.get(o["scriptpubkey_type"], "unknown"),
                "address": o.get("scriptpubkey_address")}

    @classmethod
    def _tx(cls, t: dict) -> dict:
        st = t["status"]
        return {
            "txid": t["txid"], "version": t["version"], "locktime": t["locktime"], "size": t["size"], "weight": t["weight"],
            "fee": None if t["vin"] and t["vin"][0].get("is_coinbase") else t.get("fee"),
            "vin": [{
                "coinbase": bool(i.get("is_coinbase")), "txid": None if i.get("is_coinbase") else i["txid"],
                "vout": None if i.get("is_coinbase") else i["vout"], "sequence": i["sequence"],
                "script_sig": i.get("scriptsig", ""), "witness": i.get("witness", []),
                "prevout": cls._out(i["prevout"]) if i.get("prevout") else None,
            } for i in t["vin"]],
            "vout": [cls._out(o) for o in t["vout"]],
            "status": {"confirmed": st["confirmed"], "height": st.get("block_height"), "block_hash": st.get("block_hash"),
                       "time": st.get("block_time")},
        }

    async def tx(self, txid: str, block_hash: str | None = None) -> dict:
        return self._tx(await self._get(f"/tx/{txid}", "Такої транзакції немає ні в ланцюгу, ні в mempool"))

    async def raw_tx(self, txid: str, block_hash: str | None = None) -> str:
        return (await self._get(f"/tx/{txid}/hex")).strip()

    async def outspends(self, tx: dict) -> list[dict]:
        return [{"spent": o["spent"], "txid": o.get("txid")} for o in await self._get(f"/tx/{tx['txid']}/outspends")]

    async def address(self, address: str) -> dict:
        a = await self._get(f"/address/{address}")
        c, m = a["chain_stats"], a["mempool_stats"]
        return {
            "confirmed": c["funded_txo_sum"] - c["spent_txo_sum"], "unconfirmed": m["funded_txo_sum"] - m["spent_txo_sum"],
            "received": c["funded_txo_sum"], "sent": c["spent_txo_sum"], "tx_count": c["tx_count"] + m["tx_count"],
            "utxo_count": c["funded_txo_count"] - c["spent_txo_count"],
        }

    async def utxos(self, address: str) -> tuple[list[dict], int]:
        rows = await self._get(f"/address/{address}/utxo")
        return [{
            "txid": u["txid"], "vout": u["vout"], "value": u["value"], "confirmed": u["status"]["confirmed"],
            "height": u["status"].get("block_height"), "time": u["status"].get("block_time"),
            "block_hash": u["status"].get("block_hash"), "coinbase": None,
        } for u in rows], await self.height()

    async def history_page(self, address: str, limit: int) -> list[dict]:
        """Від найновіших до найстаріших, поки не закінчаться або не вичерпано ліміт."""
        rows = await self._get(f"/address/{address}/txs")
        txs = [self._tx(t) for t in rows]
        last = next((t for t in reversed(txs) if t["status"]["confirmed"]), None)
        while last and len(txs) < limit:
            rows = await self._get(f"/address/{address}/txs/chain/{last['txid']}")
            seen = {t["txid"] for t in txs}
            page = [t for t in map(self._tx, rows) if t["txid"] not in seen]
            if not page:
                break
            txs += page
            last = page[-1]
        return txs

    async def mempool(self) -> dict:
        m = await self._get("/mempool")
        return {"count": m["count"], "vsize": m["vsize"], "total_fee": m["total_fee"]}

    async def fees(self) -> dict:
        f = await self._get("/fee-estimates")
        pick = lambda n: round(f[n], 3) if n in f else None  # noqa: E731
        return {"fast": pick("1"), "medium": pick("6"), "slow": pick("144"), "minimum": pick("1008")}

    async def broadcast(self, raw: str) -> str:
        try:
            r = await self._http.post(self.base + "/tx", content=raw)
        except httpx.HTTPError as exc:
            raise Unavailable(f"Немає з'єднання з {self.host}. Перевірте txid, перш ніж надсилати повторно") from exc
        if not r.is_success:
            raise AppError(f"Мережа відхилила транзакцію: {r.text[:300]}", 422, "rejected")
        return r.text.strip()
