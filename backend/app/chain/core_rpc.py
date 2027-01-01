"""Клієнт JSON-RPC Bitcoin Core. Усі суми повертаються в сатоші."""

import itertools
import json
from decimal import Decimal

import httpx

from ..config import get_settings
from ..errors import AppError, NotFound, Unavailable

_ids = itertools.count(1)


def sats(btc) -> int:
    return int((Decimal(str(btc)) * 100_000_000).to_integral_value())


class RpcError(AppError):
    def __init__(self, rpc_code: int, message: str):
        super().__init__(f"Bitcoin Core: {message}", 502, "rpc_error", rpc_code=rpc_code)
        self.rpc_code = rpc_code


_TYPES = {
    "pubkeyhash": "p2pkh", "scripthash": "p2sh", "witness_v0_keyhash": "p2wpkh", "witness_v0_scripthash": "p2wsh",
    "witness_v1_taproot": "p2tr", "pubkey": "p2pk", "multisig": "multisig", "nulldata": "op_return",
}


class CoreRpc:
    name = "core"

    def __init__(self):
        s = get_settings()
        self.url, self.scan_timeout = s.bitcoin_rpc_url, s.bitcoin_rpc_scan_timeout
        auth = (s.bitcoin_rpc_user, s.bitcoin_rpc_password or "") if s.bitcoin_rpc_user else None
        self._http = httpx.AsyncClient(auth=auth, timeout=httpx.Timeout(s.bitcoin_rpc_timeout, connect=4), trust_env=False)

    async def call(self, method: str, *params, timeout: float | None = None):
        body = {"jsonrpc": "1.0", "id": next(_ids), "method": method, "params": list(params)}
        kw = {"timeout": httpx.Timeout(timeout, connect=4)} if timeout else {}
        try:
            resp = await self._http.post(self.url, json=body, **kw)
        except httpx.TimeoutException as exc:
            raise Unavailable("Bitcoin Core не відповів вчасно") from exc
        except httpx.HTTPError as exc:
            raise Unavailable("Немає з'єднання з Bitcoin Core") from exc
        if resp.status_code in (401, 403):
            raise Unavailable("Bitcoin Core відхилив логін або пароль RPC")
        try:
            data = json.loads(resp.text, parse_float=Decimal)
        except ValueError as exc:
            raise Unavailable(f"Bitcoin Core відповів кодом {resp.status_code}") from exc
        if err := data.get("error"):
            if err["code"] == -28:
                raise Unavailable("Bitcoin Core ще запускається")
            raise RpcError(err["code"], err["message"])
        return data["result"]

    async def status(self) -> dict:
        c = await self.call("getblockchaininfo")
        n = await self.call("getnetworkinfo")
        idx = await self.call("getindexinfo")
        return {
            "chain": c["chain"], "height": c["blocks"], "headers": c["headers"], "best_hash": c["bestblockhash"],
            "synced": not c["initialblockdownload"], "progress": float(c["verificationprogress"]),
            "pruned": c["pruned"], "difficulty": float(c["difficulty"]), "version": n["subversion"].strip("/"),
            "version_number": n["version"], "peers": n["connections"],
            "txindex": bool(idx.get("txindex", {}).get("synced")),
            "blockfilter": bool(idx.get("basic block filter index", {}).get("synced")),
        }

    async def height(self) -> int:
        return await self.call("getblockcount")

    # --- блоки -------------------------------------------------------------

    async def block(self, ref: str) -> dict:
        try:
            h = await self.call("getblockhash", int(ref)) if ref.isdigit() else ref.lower()
            b = await self.call("getblock", h, 1)
        except RpcError as exc:
            if exc.rpc_code in (-5, -8):
                raise NotFound("Такого блока немає в ланцюгу") from exc
            raise
        return self._block(b)

    @staticmethod
    def _block(b: dict) -> dict:
        return {
            "hash": b["hash"], "height": b["height"], "time": b["time"], "median_time": b["mediantime"],
            "tx_count": b["nTx"], "size": b["size"], "weight": b["weight"], "merkle_root": b["merkleroot"],
            "previous": b.get("previousblockhash"), "next": b.get("nextblockhash"), "nonce": b["nonce"],
            "bits": b["bits"], "difficulty": float(b["difficulty"]), "version": b["version"],
        }

    async def block_txs(self, block_hash: str, start: int) -> list[dict]:
        b = await self.call("getblock", block_hash, 1)
        return [await self.tx(txid, block_hash, header=b) for txid in b["tx"][start : start + 25]]

    async def recent_blocks(self, count: int = 8) -> list[dict]:
        out, h = [], await self.call("getbestblockhash")
        while h and len(out) < count:
            b = self._block(await self.call("getblock", h, 1))
            out.append(b)
            h = b["previous"]
        return out

    # --- транзакції ----------------------------------------------------------

    async def tx(self, txid: str, block_hash: str | None = None, header: dict | None = None) -> dict:
        args = [txid, 2] + ([block_hash] if block_hash else [])
        try:
            t = await self.call("getrawtransaction", *args)
        except RpcError as exc:
            if exc.rpc_code in (-5, -8):
                raise NotFound(
                    "Вузол не знайшов такої транзакції. Без txindex=1 він бачить лише mempool і відомі блоки"
                ) from exc
            raise
        status = {"confirmed": False, "height": None, "block_hash": None, "time": None}
        if t.get("blockhash"):
            head = header or await self.call("getblockheader", t["blockhash"])
            status = {"confirmed": True, "height": head["height"], "block_hash": t["blockhash"], "time": head["time"]}
        vin = []
        for i in t["vin"]:
            if "coinbase" in i:
                vin.append({"coinbase": True, "script_sig": i["coinbase"], "sequence": i["sequence"], "prevout": None,
                            "txid": None, "vout": None, "witness": i.get("txinwitness", [])})
                continue
            prev = i.get("prevout")
            vin.append({
                "coinbase": False, "txid": i["txid"], "vout": i["vout"], "sequence": i["sequence"],
                "script_sig": i["scriptSig"]["hex"], "witness": i.get("txinwitness", []),
                "prevout": self._out(prev) if prev else await self._prevout(i["txid"], i["vout"]),
            })
        fee = t.get("fee")
        if fee is None and vin and not vin[0]["coinbase"] and all(v["prevout"] for v in vin):
            fee_sats = sum(v["prevout"]["value"] for v in vin) - sum(sats(o["value"]) for o in t["vout"])
        else:
            fee_sats = sats(fee) if fee is not None else None
        return {
            "txid": t["txid"], "version": t["version"], "locktime": t["locktime"], "size": t["size"],
            "weight": t["weight"], "fee": fee_sats, "vin": vin, "vout": [self._out(o) for o in t["vout"]], "status": status,
        }

    async def _prevout(self, txid: str, vout: int) -> dict | None:
        try:
            t = await self.call("getrawtransaction", txid, 1)
            return self._out(t["vout"][vout])
        except RpcError:
            return None

    @staticmethod
    def _out(o: dict) -> dict:
        spk = o["scriptPubKey"]
        return {"value": sats(o["value"]), "script": spk["hex"], "type": _TYPES.get(spk["type"], "unknown"),
                "address": spk.get("address")}

    async def raw_tx(self, txid: str, block_hash: str | None = None) -> str:
        return await self.call("getrawtransaction", txid, 0, *([block_hash] if block_hash else []))

    async def outspends(self, tx: dict) -> list[dict]:
        """Вузол знає лише, чи вихід досі невитрачений; хто його витратив, без індексу невідомо."""
        out = []
        for n, o in enumerate(tx["vout"]):
            if o["type"] == "op_return":
                out.append({"spent": False, "txid": None})
                continue
            u = await self.call("gettxout", tx["txid"], n, True)
            out.append({"spent": u is None, "txid": None})
        return out

    # --- адреси ---------------------------------------------------------------

    async def utxos(self, address: str) -> tuple[list[dict], int]:
        r = await self.call("scantxoutset", "start", [f"addr({address})"], timeout=self.scan_timeout)
        items = []
        for u in r["unspents"]:
            items.append({
                "txid": u["txid"], "vout": u["vout"], "value": sats(u["amount"]), "height": u["height"],
                "confirmed": True, "coinbase": u["coinbase"], "block_hash": u.get("blockhash"), "time": None,
            })
        for h in {u["height"] for u in items}:
            head = await self.call("getblockheader", await self.call("getblockhash", h))
            for u in items:
                if u["height"] == h:
                    u["time"] = head["time"]
        return items, r["height"]

    async def history(self, address: str) -> list[dict]:
        """Повна підтверджена історія через blockfilterindex і getdescriptoractivity (Bitcoin Core 29+)."""
        desc = [f"addr({address})"]
        found = await self.call("scanblocks", "start", desc, timeout=self.scan_timeout)
        if not found or not found.get("completed", True):
            raise Unavailable("Сканування блоків перервано")
        txids: dict[str, str | None] = {}
        blocks = found["relevant_blocks"]
        for i in range(0, len(blocks), 50):
            act = await self.call("getdescriptoractivity", blocks[i : i + 50], desc, True, timeout=self.scan_timeout)
            for a in act["activity"]:
                txids[a["spend_txid"] if a["type"] == "spend" else a["txid"]] = a.get("blockhash")
        if not blocks:
            act = await self.call("getdescriptoractivity", [], desc, True)
            for a in act["activity"]:
                txids[a["spend_txid"] if a["type"] == "spend" else a["txid"]] = a.get("blockhash")
        txs = [await self.tx(t, b) for t, b in txids.items()]
        txs.sort(key=lambda t: (t["status"]["height"] or 10**9), reverse=True)
        return txs

    # --- mempool, комісії, трансляція -------------------------------------------

    async def mempool(self) -> dict:
        m = await self.call("getmempoolinfo")
        return {"count": m["size"], "vsize": m["bytes"], "total_fee": sats(m.get("total_fee", 0))}

    async def fees(self) -> dict:
        out = {}
        for name, blocks in (("fast", 1), ("medium", 6), ("slow", 144)):
            r = await self.call("estimatesmartfee", max(blocks, 2))
            out[name] = round(float(r["feerate"]) * 100_000, 3) if "feerate" in r else None
        info = await self.call("getmempoolinfo")
        out["minimum"] = round(float(max(info["mempoolminfee"], info["minrelaytxfee"])) * 100_000, 3)
        return out

    async def test_accept(self, raw: str) -> dict:
        r = (await self.call("testmempoolaccept", [raw]))[0]
        return {"allowed": r.get("allowed", False), "reason": r.get("reject-reason") or r.get("package-error")}

    async def broadcast(self, raw: str) -> str:
        return await self.call("sendrawtransaction", raw)
