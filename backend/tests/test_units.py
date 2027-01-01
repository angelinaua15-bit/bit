import asyncio
import json
import os
import uuid
from pathlib import Path

import pytest

from app.ai.redact import find_secret
from app.chain import analysis as an
from app.chain.address import detect, from_script, to_script
from app.errors import AppError
from app.forensics import signatures, wallets
from app.vault import CHUNK, EncryptedWriter, VaultError, read_encrypted, seal, unseal
from app.wallet.message import verify
from app.wallet.psbt import plan

VEC = json.loads((Path(__file__).parent / "vectors/bip322.json").read_text())
SINGLE = {"p2pkh", "p2wpkh", "p2sh-p2wpkh", "p2tr"}


@pytest.mark.parametrize("v", VEC["valid"], ids=lambda v: v["type"])
def test_bip322_valid(v):
    spk, _ = to_script(v["address"], "main")
    for sig in v["signatures"]:
        # Мультипідпис і часові замки не підтримуються, тому мають бути відхилені, а не прийняті.
        assert verify(spk, v["message"], sig).ok is (v["type"] in SINGLE)


@pytest.mark.parametrize("v", VEC["error"], ids=lambda v: v["description"][:50])
def test_bip322_rejects(v):
    assert not verify(to_script(v["address"], "main")[0], v["message"], v["signature"]).ok


def test_address_roundtrip_and_network():
    for a, kind in {"1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa": "p2pkh", "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy": "p2sh", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq": "p2wpkh"}.items():
        spk, k = to_script(a, "main")
        assert k == kind and from_script(spk, "main") == a
        with pytest.raises(AppError):
            to_script(a, "regtest")
    for bad in ("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNb", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdx", "привіт", ""):
        with pytest.raises(AppError):
            to_script(bad, "main")
    assert detect("840000", "main") == "block"


def test_secrets_are_detected_but_public_data_is_not():
    assert find_secret("ключ 5HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTLvyTJ")  # приклад із документації Bitcoin
    assert find_secret("abandon " * 11 + "about")
    assert find_secret("private key: " + "1" * 64)
    assert not find_secret("що з 1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa та " + "ab" * 32)


def test_vault_detects_tampering(tmp_path):
    ident, data = str(uuid.uuid4()), os.urandom(CHUNK * 2 + 77)
    w = EncryptedWriter(tmp_path / "x", ident)
    w.write(data)
    key = w.close()
    assert b"".join(read_encrypted(tmp_path / "x", ident, key)) == data
    raw = bytearray((tmp_path / "x").read_bytes())
    assert data[:64] not in raw
    for mutated in (raw[:-100], raw[: 13 + CHUNK + 16], raw[:500] + bytes([raw[500] ^ 1]) + raw[501:]):
        (tmp_path / "y").write_bytes(mutated)
        with pytest.raises(VaultError):
            b"".join(read_encrypted(tmp_path / "y", ident, key))
        (tmp_path / "y").unlink()
    with pytest.raises(VaultError):
        unseal(seal(b"a", "one"), "two")


@pytest.mark.parametrize("size", [0, 1, CHUNK, CHUNK + 1, CHUNK * 2])
def test_vault_sizes(tmp_path, size):
    w = EncryptedWriter(tmp_path / "x", "i")
    w.write(b"z" * size)
    key = w.close()
    assert sum(map(len, read_encrypted(tmp_path / "x", "i", key))) == size


SRC, DST = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"


def utxo(n, value, ok=True):
    return {"txid": f"{n:064x}", "vout": 0, "value": value, "confirmed": ok}


def test_plan_conserves_value():
    us = [utxo(1, 50_000), utxo(2, 30_000), utxo(3, 100), utxo(4, 10**9, False)]
    for amount in (None, 10_000, 49_000, 60_000):
        p = plan("p2wpkh", SRC, DST, "main", us, amount, 5)
        assert sum(u["value"] for u in p["inputs"]) == p["amount"] + p["change"] + p["fee"]
        assert p["fee"] >= p["vsize"] * 5 and all(u["confirmed"] for u in p["inputs"])
    assert utxo(3, 100) not in plan("p2wpkh", SRC, DST, "main", us, None, 5)["inputs"]
    with pytest.raises(AppError):
        plan("p2wpkh", SRC, DST, "main", us, 80_000, 5)
    chosen = plan("p2wpkh", SRC, DST, "main", us, 10_000, 1, [f"{2:064x}:0"])
    assert [u["value"] for u in chosen["inputs"]] == [30_000]


def test_wallet_formats():
    electrum = {"seed_version": 18, "wallet_type": "standard", "use_encryption": False, "keystore": {"type": "bip32", "xprv": "xprvSECRET", "seed": "SEED WORDS"}, "addresses": {"receiving": [SRC], "change": []}}
    r = wallets.identify(json.dumps(electrum).encode(), "default_wallet", "main")
    assert r["format"] == "electrum_json" and r["addresses"][0]["address"] == SRC
    assert "SECRET" not in json.dumps(r) and "SEED WORDS" not in json.dumps(r)
    assert wallets.identify(b'{"payload":"x","pbkdf2_iterations":5000,"version":3}', "wallet.aes.json", "main")["encryption"]["iterations"] == 5000
    assert wallets.identify(b"just text", "a.txt", "main") is None
    assert signatures.identify(b"%PDF-1.7 ...")[0] == "pdf"
    assert signatures.extension_mismatch("photo.jpg", "pdf") and not signatures.extension_mismatch("wallet.dat", "sqlite")


def test_change_heuristic_is_labelled_as_assumption():
    out = lambda v, a: {"value": v, "address": a, "type": "p2wpkh", "script": "00"}  # noqa: E731
    tx = {"txid": "aa" * 32, "weight": 561, "fee": 141, "vin": [{"coinbase": False, "sequence": 0xFFFFFFFD, "witness": ["00"], "prevout": out(200_141, "a")}],
          "vout": [out(100_000, "b"), out(100_000 - 0, "a")], "status": {"confirmed": True, "height": 10, "time": 1}}
    a = an.tx_analysis(tx, 12)
    assert a["likely_change"] == 1 and a["confirmations"] == 3 and a["rbf"]
    assert all({"confidence", "basis"} <= set(x) for x in a["assumptions"])
    assert not any("решт" in f["text"] for f in a["facts"])


def test_core_endpoint_errors_are_readable(monkeypatch):
    from app.chain.core_rpc import CoreRpc

    monkeypatch.setattr("app.chain.core_rpc.get_settings", lambda: type("S", (), {"bitcoin_rpc_url": "http://127.0.0.1:1", "bitcoin_rpc_scan_timeout": 5, "bitcoin_rpc_user": None, "bitcoin_rpc_password": None, "bitcoin_rpc_timeout": 2})())
    with pytest.raises(AppError) as e:
        asyncio.run(CoreRpc().call("getblockcount"))
    assert e.value.status == 503


class TestAiAdapters:
    """Контракт HTTP: форма запиту й розбір відповіді. Справжній сервіс тут не викликається."""

    GOOD = {"answer": "Відповідь", "facts": [{"text": "ф", "refs": ["ab" * 32, "cd" * 32]}], "assumptions": [{"text": "п", "confidence": "low", "basis": "б"}], "unknowns": []}

    def call(self, monkeypatch, provider, status, body, key="k"):
        import httpx

        from app.ai import client as ai

        seen = {}

        def handler(req):
            seen.update(url=str(req.url), headers=dict(req.headers), body=json.loads(req.content))
            return httpx.Response(status, json=body)

        real = httpx.AsyncClient
        monkeypatch.setattr(ai.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler)))
        cfg = ai.AiConfig(provider, key, None if provider == "anthropic" else "m", None, 1000)
        return asyncio.run(ai.ask(cfg, "s", [{"role": "user", "content": "q"}])), seen

    def test_anthropic(self, monkeypatch):
        from app.ai.research import check_refs

        body = {"model": "claude-sonnet-5-6", "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(self.GOOD)}], "usage": {"input_tokens": 5, "output_tokens": 7}}
        (out, meta), seen = self.call(monkeypatch, "anthropic", 200, body)
        assert seen["url"] == "https://api.anthropic.com/v1/messages" and seen["headers"]["x-api-key"] == "k" and seen["headers"]["anthropic-version"]
        assert seen["body"]["output_config"]["format"]["type"] == "json_schema" and "temperature" not in seen["body"]
        assert meta["usage"] == {"input": 5, "output": 7}
        check_refs(out, [{"txid": "ab" * 32}])
        assert [r["verified"] for r in out["facts"][0]["refs"]] == [True, False] and not out["facts"][0]["verified"]

    def test_openai_compatible(self, monkeypatch):
        (out, _), seen = self.call(monkeypatch, "openai", 200, {"choices": [{"message": {"content": json.dumps(self.GOOD)}}]})
        assert out["answer"] == "Відповідь" and seen["url"].endswith("/v1/chat/completions") and seen["body"]["messages"][0]["role"] == "system"

    @pytest.mark.parametrize("status,body", [(401, {"error": {"message": "invalid x-api-key"}}), (200, {"stop_reason": "max_tokens", "content": []}), (200, {"content": [{"type": "text", "text": "не JSON"}], "usage": {"input_tokens": 1, "output_tokens": 1}})])
    def test_failures_are_reported(self, monkeypatch, status, body):
        with pytest.raises(AppError):
            self.call(monkeypatch, "anthropic", status, body)


def test_esplora_parses_real_response():
    """Фрагмент справжньої відповіді mempool.space для першої транзакції між людьми (блок 170)."""
    from app.chain.esplora import Esplora

    raw = json.loads((Path(__file__).parent / "vectors/esplora_tx_block170.json").read_text())
    t = Esplora._tx(raw)
    assert t["vin"][0]["prevout"]["type"] == "p2pk" and t["vin"][0]["prevout"]["address"] is None
    a = an.tx_analysis(t, 900_000)
    assert a["total_in"] == a["total_out"] == 5_000_000_000 and a["confirmations"] == 900_000 - 169
