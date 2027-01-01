"""Жива перевірка публічної Esplora в основній мережі за незмінними фактами блокчейну."""

import asyncio
import os

import pytest

pytestmark = pytest.mark.live
ESPLORA = os.environ.get("LBR_LIVE_ESPLORA", "https://mempool.space/api")


def run(coro_fn):
    from app.chain import esplora

    class S:
        esplora_url, esplora_timeout = ESPLORA, 30

    original, esplora.get_settings = esplora.get_settings, lambda: S
    try:
        return asyncio.run(coro_fn(esplora.Esplora()))
    finally:
        esplora.get_settings = original


def test_first_payment():
    txid = "f4184fc596403b9d638783cf57adfe4c75c605f6356fbc91338530e9831e9e16"
    tx, spends, raw = run(lambda e: _first(e, txid))
    assert tx["status"]["height"] == 170 and [o["value"] for o in tx["vout"]] == [1_000_000_000, 4_000_000_000]
    assert all(s["spent"] and s["txid"] for s in spends)
    from embit.transaction import Transaction

    assert Transaction.parse(bytes.fromhex(raw)).txid().hex() == txid


async def _first(e, txid):
    tx = await e.tx(txid)
    return tx, await e.outspends(tx), await e.raw_tx(txid)


def test_block_and_overview():
    async def go(e):
        return await e.block("0"), await e.status(), await e.recent_blocks(5), await e.mempool(), await e.fees(), await e.block_txs("00000000d1145790a8694403d4063f323d499e655c83426834d4ce2f8dd4a2ee", 0)

    genesis, st, recent, pool, fees, txs = run(go)
    assert genesis["hash"] == "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f" and genesis["time"] == 1231006505
    assert st["height"] > 930_000 and len(recent) == 5 and pool["count"] >= 0 and fees["fast"] and len(txs) == 2


def test_address_history_is_consistent():
    """Баланс, порахований з історії, має збігатися з балансом від сервісу та сумою UTXO."""
    from app.chain.analysis import address_analysis

    async def go(e):
        block = await e.block("200000")
        for t in await e.block_txs(block["hash"], 0):
            for o in t["vout"]:
                if o["address"]:
                    a = await e.address(o["address"])
                    if 2 <= a["tx_count"] <= 20:
                        return o["address"], a, await e.history_page(o["address"], 200), (await e.utxos(o["address"]))[0]
        raise AssertionError("немає придатної адреси")

    address, info, txs, utxos = run(go)
    r = address_analysis(address, "p2pkh", {"txs": txs, "complete": True, "total": len(txs), "source": "esplora"}, info | {"height": 1})
    assert len(txs) == info["tx_count"]
    assert r["series"][-1]["balance"] == info["confirmed"] == sum(u["value"] for u in utxos if u["confirmed"])
