"""Єдина точка доступу до блокчейну: обирає джерело, кешує та завжди вказує, звідки дані."""

import time

from sqlalchemy import select

from ..cache import cached
from ..config import get_settings
from ..errors import AppError, NotFound, Unavailable
from . import address as addr
from .core_rpc import CoreRpc
from .esplora import Esplora


class ScanRequired(AppError):
    def __init__(self):
        super().__init__(
            "Для цієї адреси потрібне сканування власним вузлом. Запустіть його, і результат збережеться",
            409, "scan_required",
        )


class Chain:
    def __init__(self):
        s = get_settings()
        self.net = s.bitcoin_network
        self.mode = s.chain_backend
        self.core = CoreRpc() if s.bitcoin_rpc_url and s.chain_backend != "esplora" else None
        self.esplora = Esplora() if s.esplora_url and s.chain_backend != "core" else None
        self._core_ok: tuple[float, bool] = (0, False)

    @property
    def configured(self) -> bool:
        return bool(self.core or self.esplora)

    async def core_ready(self) -> bool:
        """Вузол придатний, якщо він відповідає, працює в потрібній мережі та синхронізований."""
        if not self.core:
            return False
        at, ok = self._core_ok
        if time.monotonic() - at < 15:
            return ok
        try:
            st = await self.core.status()
            ok = st["chain"] == self.net and st["synced"] or (st["chain"] == self.net == "regtest")
        except AppError:
            ok = False
        self._core_ok = (time.monotonic(), ok)
        return ok

    async def _main(self):
        if await self.core_ready():
            return self.core
        if self.esplora:
            return self.esplora
        if self.core:
            raise Unavailable("Bitcoin Core недоступний, ще синхронізується або працює в іншій мережі")
        raise Unavailable("Не налаштовано жодного джерела блокчейну: вкажіть BITCOIN_RPC_URL або ESPLORA_URL")

    def _key(self, *parts) -> str:
        return ":".join(["chain", self.net, self.mode, *map(str, parts)])

    async def overview(self) -> dict:
        src = await self._main()

        async def load():
            blocks = await src.recent_blocks(10)
            return {"source": src.name, "blocks": blocks, "height": blocks[0]["height"], "difficulty": blocks[0]["difficulty"],
                    "mempool": await src.mempool(), "fees": await src.fees(), "at": int(time.time())}

        return await cached(self._key("overview", src.name), 8, load)

    async def height(self) -> int:
        src = await self._main()
        return await cached(self._key("height", src.name), 8, src.height)

    async def fees(self) -> dict:
        src = await self._main()
        return await cached(self._key("fees", src.name), 30, src.fees)

    async def block(self, ref: str) -> dict:
        src = await self._main()
        b = await cached(self._key("block", src.name, ref), 30, lambda: src.block(ref))
        return b | {"source": src.name}

    async def block_txs(self, block_hash: str, start: int) -> list[dict]:
        src = await self._main()
        return await cached(self._key("btx", src.name, block_hash, start), 3600, lambda: src.block_txs(block_hash, start))

    async def tx(self, txid: str) -> dict:
        txid = txid.lower()
        src = await self._main()
        try:
            t = await cached(self._key("tx", src.name, txid), 30, lambda: src.tx(txid))
        except NotFound:
            if src is self.core and self.esplora:  # вузол без txindex
                src = self.esplora
                t = await cached(self._key("tx", src.name, txid), 30, lambda: src.tx(txid))
            else:
                raise
        return t | {"source": src.name}

    async def raw_tx(self, txid: str, block_hash: str | None = None) -> str:
        src = await self._main()
        try:
            return await src.raw_tx(txid, block_hash)
        except AppError:
            if src is self.core and self.esplora:
                return await self.esplora.raw_tx(txid)
            raise

    async def outspends(self, tx: dict) -> dict:
        # Лише Esplora знає, яка саме транзакція витратила вихід.
        src = self.esplora or await self._main()
        rows = await cached(self._key("os", src.name, tx["txid"]), 30, lambda: src.outspends(tx))
        return {"source": src.name, "items": rows, "spender_known": src is self.esplora}

    # --- адреси ------------------------------------------------------------

    async def latest_scan(self, db, address: str):
        from ..models import AddressScan

        return await db.scalar(
            select(AddressScan).where(AddressScan.address == address, AddressScan.network == self.net)
            .order_by(AddressScan.created_at.desc()).limit(1)
        )

    async def address(self, db, address: str) -> dict:
        _, kind = addr.to_script(address, self.net)
        base = {"address": address, "network": self.net, "type": kind, "type_name": addr.TYPE_NAMES[kind]}
        if self.esplora:
            st = await cached(self._key("addr", address), 30, lambda: self.esplora.address(address))
            return base | st | {"source": "esplora", "host": self.esplora.host, "height": await self.height()}
        scan = await self.latest_scan(db, address)
        if not scan:
            raise ScanRequired()
        d = scan.data
        out = base | {"confirmed": sum(u["value"] for u in d["utxos"]), "unconfirmed": 0, "utxo_count": len(d["utxos"]),
                      "received": None, "sent": None, "tx_count": None, "source": "core", "height": scan.height,
                      "scanned_at": scan.created_at.isoformat()}
        if scan.has_history:
            rec = sent = 0
            for t in d["txs"]:
                if not t["status"]["confirmed"]:
                    continue
                rec += sum(o["value"] for o in t["vout"] if o["address"] == address)
                sent += sum(i["prevout"]["value"] for i in t["vin"] if i["prevout"] and i["prevout"]["address"] == address)
            out |= {"received": rec, "sent": sent, "tx_count": len(d["txs"])}
        return out

    async def utxos(self, db, address: str, fresh: bool = False) -> dict:
        addr.to_script(address, self.net)
        if self.esplora:
            items, height = await cached(self._key("utxo", address), 2 if fresh else 30, lambda: self.esplora.utxos(address))
            return {"source": "esplora", "height": height, "items": items}
        if fresh:
            if not await self.core_ready():
                raise Unavailable("Bitcoin Core недоступний")
            items, height = await self.core.utxos(address)
            return {"source": "core", "height": height, "items": items}
        scan = await self.latest_scan(db, address)
        if not scan:
            raise ScanRequired()
        return {"source": "core", "height": scan.height, "items": scan.data["utxos"]}

    async def history(self, db, address: str) -> dict:
        addr.to_script(address, self.net)
        if self.esplora:
            limit = get_settings().max_history_txs

            async def load():
                txs = await self.esplora.history_page(address, limit)
                total = (await self.esplora.address(address))["tx_count"]
                return {"source": "esplora", "txs": txs, "total": total, "complete": len(txs) >= total}

            return await cached(self._key("hist", address), 60, load)
        scan = await self.latest_scan(db, address)
        if not scan:
            raise ScanRequired()
        if not scan.has_history:
            raise Unavailable(
                "Вузол віддав лише баланс. Для історії потрібні Bitcoin Core 29+, blockfilterindex=1 і txindex=1 або ESPLORA_URL"
            )
        txs = scan.data["txs"]
        return {"source": "core", "txs": txs, "total": len(txs), "complete": True}

    async def run_core_scan(self, address: str) -> dict:
        """Довга операція для воркера: UTXO з поточного набору та, якщо є індекси, повна історія."""
        if not await self.core_ready():
            raise Unavailable("Bitcoin Core недоступний або ще синхронізується")
        st = await self.core.status()
        utxos, height = await self.core.utxos(address)
        has_history = st["version_number"] >= 290000 and st["blockfilter"] and st["txindex"]
        txs = await self.core.history(address) if has_history else []
        return {"height": height, "has_history": has_history, "data": {"utxos": utxos, "txs": txs}}

    async def broadcast(self, raw: str) -> tuple[str, str]:
        src = await self._main()
        if src is self.core:
            check = await src.test_accept(raw)
            if not check["allowed"]:
                raise AppError(f"Вузол відхилив транзакцію ще до відправлення: {check['reason']}", 422, "rejected")
        return await src.broadcast(raw), src.name

    async def test_accept(self, raw: str) -> dict | None:
        return await self.core.test_accept(raw) if await self.core_ready() else None


_chain: Chain | None = None


def get_chain() -> Chain:
    global _chain
    if _chain is None:
        _chain = Chain()
    return _chain
