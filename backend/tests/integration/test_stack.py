"""Наскрізна перевірка проти живого API та справжнього вузла Bitcoin Core у regtest.

LBR_URL, LBR_SETUP_TOKEN, LBR_RPC_URL (http://user:pass@host:port), LBR_NODE_BACKUP (тека, куди вузол пише копії),
LBR_BACKUP_READ (та сама тека з боку тестів). Запускати на порожній базі.
"""

import base64
import json
import os
import time
import uuid

import httpx
import pytest
from coincurve import PrivateKey
from embit import ec, script
from embit.bip32 import HDKey
from embit.transaction import SIGHASH

from app.chain.address import to_script
from app.wallet.message import _empty_to_sign, to_spend
from app.wallet.sighash import p2pkh_code

pytestmark = pytest.mark.integration
URL = os.environ.get("LBR_URL", "http://127.0.0.1:8000")
RPC = os.environ.get("LBR_RPC_URL", "http://lbr:lbrpass@127.0.0.1:18443")
PASSWORD = "integration-test-password"
http = httpx.Client(base_url=URL + "/api/v1", timeout=120, trust_env=False)
S: dict = {}


def rpc(method, *params, wallet=None):
    r = httpx.post(RPC + (f"/wallet/{wallet}" if wallet else ""), json={"id": 1, "method": method, "params": list(params)}, timeout=120, trust_env=False).json()
    assert not r.get("error"), (method, r["error"])
    return r["result"]


def ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.text[:500])
    return r.json()


def err(r, status, code=None):
    assert r.status_code == status, (r.status_code, r.text[:500])
    e = r.json()["error"]
    assert e["message"] and (code is None or e["code"] == code), e
    return e


def mine(n=1):
    return rpc("generatetoaddress", n, S["miner"])


def wait(fn, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if v := fn():
            return v
        time.sleep(0.4)
    raise AssertionError("час очікування вичерпано")


def scan(address):
    job = ok(http.post(f"/chain/address/{address}/scan"), 202)
    done = wait(lambda: (j := ok(http.get(f"/jobs/{job['id']}")))["status"] in ("done", "failed") and j)
    assert done["status"] == "done", done


def test_01_setup_and_auth():
    assert ok(http.get("/auth/state"))["needs_setup"], "потрібна порожня база"
    body = {"setup_token": "wrong-token-wrong-token", "email": "admin@example.com", "name": "Адміністратор", "password": PASSWORD}
    err(http.post("/auth/setup", json=body), 403)
    err(http.get("/counts"), 401)
    body["setup_token"] = os.environ.get("LBR_SETUP_TOKEN", "local-setup-token-123456")
    r = http.post("/auth/setup", json=body)
    ok(r)
    assert "HttpOnly" in r.headers["set-cookie"] and "samesite=strict" in r.headers["set-cookie"].lower()
    err(http.post("/auth/setup", json=body), 409)
    err(http.post("/cases", json={"title": "x"}, headers={"Origin": "https://evil.example"}), 403, "bad_origin")
    err(httpx.post(URL + "/api/v1/auth/login", json={"email": "admin@example.com", "password": "nope"}, trust_env=False), 401, "bad_credentials")
    st = ok(http.get("/status"))
    assert st["postgres"]["ok"] and st["redis"]["ok"] and st["worker"]["ok"] and st["core"]["ok"], st
    assert st["ai"]["ok"] is None


def test_02_node_fixture():
    tag = uuid.uuid4().hex[:6]
    S["new"], S["old"] = f"new-{tag}", f"old-{tag}"
    rpc("createwallet", S["new"])
    rpc("createwallet", S["old"], False, False, "", False, False)  # Berkeley DB
    S["miner"] = rpc("getnewaddress", "", "bech32", wallet=S["new"])
    mine(110)
    S["addr"] = {k: rpc("getnewaddress", f"тест {k}", t, wallet=S["old"]) for k, t in (("p2pkh", "legacy"), ("p2sh", "p2sh-segwit"), ("p2wpkh", "bech32"))}
    S["addr"]["p2tr"] = rpc("getnewaddress", "", "bech32m", wallet=S["new"])
    for a in S["addr"].values():
        for v in (0.5, 0.25):
            rpc("sendtoaddress", a, v, wallet=S["new"])
    mine()
    S["key"] = {k: rpc("dumpprivkey", S["addr"][k], wallet=S["old"]) for k in ("p2pkh", "p2sh", "p2wpkh")}


def test_03_chain_matches_node():
    ov = ok(http.get("/chain/overview"))
    assert ov["source"] == "core" and ov["height"] == rpc("getblockcount")
    b = ok(http.get(f"/chain/block/{ov['height']}"))
    assert b["hash"] == rpc("getbestblockhash")
    txs = ok(http.get(f"/chain/block/{b['hash']}/txs"))
    assert len(txs) == b["tx_count"] == 9 and txs[0]["coinbase"]
    t = ok(http.get(f"/chain/tx/{txs[1]['txid']}"))
    node = rpc("gettransaction", txs[1]["txid"], wallet=S["new"])
    assert t["tx"]["fee"] == round(-node["fee"] * 1e8) and t["analysis"]["confirmations"] == 1
    g = ok(http.get(f"/chain/tx/{txs[1]['txid']}/graph"))
    assert {n["role"] for n in g["nodes"]} == {"in", "center", "out"}
    assert ok(http.get("/chain/search", params={"q": b["hash"]}))["kind"] == "block"
    assert ok(http.get("/chain/search", params={"q": txs[1]["txid"]}))["kind"] == "tx"
    err(http.get("/chain/search", params={"q": "ff" * 32}), 404)
    err(http.get("/chain/search", params={"q": "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"}), 400, "wrong_network")


def test_04_address_history_from_own_node():
    a = S["addr"]["p2wpkh"]
    err(http.get(f"/chain/address/{a}"), 409, "scan_required")
    scan(a)
    info = ok(http.get(f"/chain/address/{a}"))
    assert (info["confirmed"], info["tx_count"], info["received"], info["sent"]) == (75_000_000, 2, 75_000_000, 0)
    an = ok(http.get(f"/chain/address/{a}/analysis"))
    assert an["complete"] and an["series"][-1]["balance"] == 75_000_000 and not an["stats"]["pubkey_exposed"]
    u = ok(http.get(f"/chain/address/{a}/utxos"))
    assert u["total"] == 75_000_000 and u["count"] == 2
    assert ok(http.get(f"/chain/address/{a}/txs", params={"min_sats": 30_000_000}))["matched"] == 1
    assert ok(http.get(f"/chain/address/{a}/txs", params={"direction": "out"}))["matched"] == 0
    assert len(http.get(f"/chain/address/{a}/txs.csv").text.strip().splitlines()) == 3
    c = ok(http.post("/research/compare", json={"addresses": [a, "bad"]}))
    assert [i["ok"] for i in c["items"]] == [True, False]
    assert any(x["query"] == a for x in ok(http.get("/research/lookups"))["items"])


def backup(wallet):
    name = f"{wallet}-{uuid.uuid4().hex[:4]}.dat"
    rpc("backupwallet", os.path.join(os.environ.get("LBR_NODE_BACKUP", "/home/claude/tools/backup"), name), wallet=wallet)
    with open(os.path.join(os.environ.get("LBR_BACKUP_READ", "/home/claude/tools/backup"), name), "rb") as f:
        return f.read()


def upload(case, name, data, **form):
    return ok(http.post(f"/cases/{case}/evidence", files={"file": (name, data)}, data=form), 201)


def analyzed(eid):
    return wait(lambda: (e := ok(http.get(f"/evidence/{eid}")))["status"] != "pending" and e)


def assert_no_secrets(obj):
    blob = json.dumps(obj)
    for wif in S["key"].values():
        assert wif not in blob and ec.PrivateKey.from_wif(wif).secret.hex() not in blob


def test_05_legacy_wallet():
    import hashlib

    S["client"] = ok(http.post("/clients", json={"name": "ТОВ «Приклад»"}), 201)["id"]
    S["case"] = ok(http.post("/cases", json={"title": "Відновлення", "client_id": S["client"]}), 201)["id"]
    data = backup(S["old"])
    e = analyzed(upload(S["case"], "wallet.dat", data, expected_sha256=hashlib.sha256(data).hexdigest())["id"])
    w = e["analysis"]["wallet"]
    assert w["format"] == "bitcoin_core_bdb" and w["encrypted"] is False and w["integrity"] == "ok", w["warnings"]
    found = {a["address"] for a in w["addresses"]}
    assert set(S["addr"][k] for k in S["key"]) <= found
    assert any(x["label"] == "тест p2pkh" for x in w["addresses"])
    assert w["details"]["min_version"] == 169900 and w["created"] and any(x["level"] == "critical" for x in w["warnings"])
    assert w["details"]["best_block"] == rpc("getbestblockhash")
    assert_no_secrets(e)
    S["plain"] = e["id"]

    rpc("encryptwallet", "correct horse", wallet=S["old"])
    enc = analyzed(upload(S["case"], "encrypted.dat", backup(S["old"]))["id"])["analysis"]["wallet"]
    assert enc["encrypted"] and enc["encryption"]["iterations"] >= 25000 and enc["records"].get("ckey") and not enc["records"].get("key")
    assert set(S["addr"][k] for k in S["key"]) <= {a["address"] for a in enc["addresses"]}

    cut = analyzed(upload(S["case"], "cut.dat", data[: len(data) * 2 // 3 + 100])["id"])["analysis"]["wallet"]
    assert cut["integrity"] == "damaged" and cut["warnings"]


def test_06_descriptor_wallet_and_files():
    w = analyzed(upload(S["case"], "wallet2.dat", backup(S["new"]))["id"])["analysis"]["wallet"]
    assert w["format"] == "bitcoin_core_sqlite" and w["network"] == "regtest" and w["integrity"] == "ok"
    got = {a["address"] for a in w["addresses"]}
    assert S["miner"] in got and S["addr"]["p2tr"] in got
    assert "prv" not in json.dumps(w) and not w["warnings"][1:], w["warnings"]
    # Дескриптори з файлу мають збігатися з тими, які показує сам вузол.
    node = {d["desc"].split("#")[0] for d in rpc("listdescriptors", wallet=S["new"])["descriptors"]}
    assert {d["descriptor"] for d in w["details"]["descriptors"]} == node
    for d in rpc("listdescriptors", wallet=S["new"])["descriptors"]:
        assert rpc("deriveaddresses", d["desc"], [0, 0])[0] in got
    t = analyzed(upload(S["case"], "photo.jpg", b"%PDF-1.4\n%%EOF")["id"])
    assert t["kind"] == "pdf" and t["analysis"]["findings"]
    e = err(http.post(f"/cases/{S['case']}/records", json={"step": "other", "summary": "ключ " + S["key"]["p2pkh"], "outcome": "info"}), 422, "secret_detected")
    assert S["key"]["p2pkh"] not in json.dumps(e)
    assert ok(http.post(f"/evidence/{S['plain']}/verify"))["ok"]


def test_07_read_only_and_authorization():
    err(http.post(f"/evidence/{S['plain']}/export", json={"password": PASSWORD}), 403)
    ok(http.patch(f"/cases/{S['case']}", json={"read_only": True}))
    err(http.post(f"/cases/{S['case']}/evidence", files={"file": ("a", b"a")}), 409)
    err(http.patch(f"/cases/{S['case']}", json={"title": "інша"}), 409)
    assert ok(http.post(f"/evidence/{S['plain']}/verify"))["ok"]
    ok(http.patch(f"/cases/{S['case']}", json={"read_only": False}))
    a = ok(http.post(f"/clients/{S['client']}/authorizations", data={"basis": "owner", "scope": "Відновлення та переказ"}, files={"document": ("doc.pdf", b"%PDF-1.4 test")}), 201)
    err(http.post(f"/evidence/{S['plain']}/export", json={"password": PASSWORD}), 403)
    ok(http.post(f"/authorizations/{a['id']}/review", json={"decision": "verified", "note": "Документ звірено"}))
    S["auth"] = a["id"]
    err(http.post(f"/evidence/{S['plain']}/export", json={"password": "wrong"}), 403)
    r = http.post(f"/evidence/{S['plain']}/export", json={"password": PASSWORD})
    import hashlib

    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == r.headers["x-content-sha256"]


def sign322(kind, address, message):
    spk, _ = to_script(address, "regtest")
    tx = _empty_to_sign(to_spend(spk, message))
    if kind == "p2tr":
        desc = next(d for d in rpc("listdescriptors", True, wallet=S["new"])["descriptors"] if d["desc"].startswith("tr(") and not d["internal"])["desc"]
        path = rpc("getaddressinfo", address, wallet=S["new"])["hdkeypath"]
        root = HDKey.from_string(desc[desc.index("tprv"): desc.index("/", desc.index("tprv"))])
        key = root.derive(path.replace("h", "'")).key
        sig = key.taproot_tweak(b"").schnorr_sign(tx.sighash_taproot(0, [script.Script(spk)], [0], sighash=SIGHASH.DEFAULT))
        wit = b"\x01\x40" + sig.serialize()
    else:
        key = ec.PrivateKey.from_wif(S["key"][kind])
        pub = key.get_public_key().sec()
        sig = PrivateKey(key.secret).sign(tx.sighash_segwit(0, p2pkh_code(script.p2pkh(key).data[3:23]), 0, SIGHASH.ALL), hasher=None) + b"\x01"
        wit = b"\x02" + bytes([len(sig)]) + sig + b"\x21" + pub
        if kind == "p2sh":
            tx.vin[0].script_sig = script.Script(b"\x16" + script.p2wpkh(key).data)
            from embit.script import Witness

            tx.vin[0].witness = Witness([sig, pub])
            return "ful" + base64.b64encode(tx.serialize()).decode()
    return "smp" + base64.b64encode(wit).decode()


@pytest.mark.parametrize("kind", ["p2pkh", "p2sh", "p2wpkh", "p2tr"])
def test_08_ownership_and_transaction(kind):
    addr, wallet = S["addr"][kind], S["new"] if kind == "p2tr" else S["old"]
    a = ok(http.post("/assets", json={"items": [{"address": addr, "label": f"Актив {kind}"}], "client_id": S["client"]}), 201)["created"][0]
    dest = rpc("getnewaddress", wallet=S["new"])
    amount = None if kind == "p2tr" else 60_000_000 if kind == "p2sh" else 30_000_000
    draft = {"asset_id": a["id"], "destination": dest, "amount_sats": amount, "fee_rate": 3, "purpose": "Повернення власнику"}
    err(http.post("/transactions", json=draft), 403)

    proof = ok(http.post(f"/assets/{a['id']}/proofs"), 201)
    if wallet == S["old"]:
        rpc("walletpassphrase", "correct horse", 600, wallet=wallet)
    if kind == "p2pkh":
        bad, good = (rpc("signmessage", addr, m, wallet=wallet) for m in ("інше повідомлення", proof["message"]))
    else:
        bad, good = sign322(kind, addr, "інше повідомлення"), sign322(kind, addr, proof["message"])
    assert not ok(http.post(f"/proofs/{proof['id']}/verify", json={"signature": bad}))["ok"]
    err(http.post("/transactions", json=draft), 403)
    res = ok(http.post(f"/proofs/{proof['id']}/verify", json={"signature": good}))
    assert res["ok"], res

    err(http.post("/transactions", json=draft | {"destination": dest[:-1] + ("q" if dest[-1] != "q" else "p")}), 400, "bad_address")
    t = ok(http.post("/transactions", json=draft), 201)
    assert t["status"] == "draft" and t["psbt"] is None
    assert sum(i["value"] for i in t["inputs"]) == t["amount"] + t["fee"] + t["change"]
    path = f"/transactions/{t['id']}"
    err(http.get(path + "/psbt"), 409)
    err(http.post(path + "/broadcast", json={"password": PASSWORD, "destination_tail": dest[-6:]}), 409)
    err(http.post(path + "/approve", json={"password": "bad", "destination_tail": dest[-6:]}), 403)
    err(http.post(path + "/approve", json={"password": PASSWORD, "destination_tail": "aaaaaa"}), 400)
    psbt = ok(http.post(path + "/approve", json={"password": PASSWORD, "destination_tail": dest[-6:]}))["psbt"]

    dec = rpc("decodepsbt", psbt)
    assert round(dec["fee"] * 1e8) == t["fee"]
    if kind == "p2pkh":  # підміна отримувача після затвердження
        evil = rpc("walletprocesspsbt", rpc("createpsbt", [{"txid": i["txid"], "vout": i["vout"], "sequence": 0xFFFFFFFD} for i in t["inputs"]], [{S["miner"]: 0.1}], dec["tx"]["locktime"]), wallet=wallet)["psbt"]
        err(http.post(path + "/signed", json={"signed": evil}), 422, "mismatch")
    err(http.post(path + "/signed", json={"signed": psbt}), 422)
    final = kind not in ("p2wpkh",)  # один із випадків перевіряє часткові підписи
    signed = rpc("walletprocesspsbt", psbt, True, "DEFAULT", True, final, wallet=wallet)["psbt"]
    if kind == "p2sh":
        signed = rpc("finalizepsbt", signed)["hex"]  # а один — готову транзакцію
    done = ok(http.post(path + "/signed", json={"signed": signed}))
    assert done["status"] == "signed"
    sent = ok(http.post(path + "/broadcast", json={"password": PASSWORD, "destination_tail": dest[-6:]}))
    assert sent["status"] == "broadcast" and sent["txid"] in rpc("getrawmempool")
    entry = rpc("getmempoolentry", sent["txid"])
    assert abs(entry["vsize"] - t["vsize"]) <= 2 * len(t["inputs"]), (entry["vsize"], t["vsize"])
    mine()
    assert round(rpc("getreceivedbyaddress", dest, wallet=S["new"]) * 1e8) == t["amount"]
    S.setdefault("txs", []).append(t["id"])


def test_09_confirmation_tracking_and_monitoring():
    wait(lambda: all(ok(http.get(f"/transactions/{t}"))["status"] == "confirmed" for t in S["txs"]), 90)
    a = next(x for x in ok(http.get("/assets")) if x["address"] == S["addr"]["p2tr"])
    assert ok(http.post(f"/assets/{a['id']}/refresh"))["balance"]["confirmed"] == 0
    ok(http.post(f"/authorizations/{S['auth']}/review", json={"decision": "revoked", "note": "Відкликано клієнтом"}))
    b = next(x for x in ok(http.get("/assets")) if x["address"] == S["addr"]["p2pkh"])
    err(http.post("/transactions", json={"asset_id": b["id"], "destination": S["miner"], "fee_rate": 2, "purpose": "спроба"}), 403)


def test_10_reports():
    a = S["addr"]["p2pkh"]
    scan(a)
    tid = ok(http.get(f"/transactions/{S['txs'][0]}"))["txid"]
    for kind, ref in (("address", a), ("tx", tid), ("case", S["case"])):
        r = ok(http.post("/reports", json={"kind": kind, "subject": ref}), 201)
        full = ok(http.get(f"/reports/{r['id']}"))
        assert full["intact"]
        assert_no_secrets(full)
        pdf = http.get(f"/reports/{r['id']}/export", params={"format": "pdf"})
        assert pdf.content[:5] == b"%PDF-", pdf.text[:300]
        if out := os.environ.get("LBR_PDF_OUT"):
            open(f"{out}/{kind}.pdf", "wb").write(pdf.content)
        assert http.get(f"/reports/{r['id']}/export", params={"format": "csv"}).status_code == 200
        assert http.get(f"/reports/{r['id']}/export", params={"format": "json"}).json()["sha256"] == r["sha256"]


def test_11_ai_is_honest_without_key():
    c = ok(http.post("/ai/conversations", json={}), 201)
    err(http.post(f"/ai/conversations/{c['id']}/messages", json={"content": "привіт"}), 503, "unavailable")


def test_12_roles_and_audit():
    ok(http.post("/users", json={"email": "aud@example.com", "name": "Аудитор", "password": PASSWORD, "role": "auditor"}), 201)
    aud = httpx.Client(base_url=URL + "/api/v1", timeout=30, trust_env=False)
    ok(aud.post("/auth/login", json={"email": "aud@example.com", "password": PASSWORD}))
    err(aud.post("/cases", json={"title": "x"}), 403)
    err(aud.get("/users"), 403)
    v = ok(aud.get("/audit/verify"))
    assert v["ok"] and v["checked"] > 50
    log = ok(aud.get("/audit", params={"action": "tx.", "limit": 200}))
    assert {"tx.drafted", "tx.approved", "tx.signed", "tx.broadcast", "tx.confirmed"} <= {e["action"] for e in log["items"]}
    assert_no_secrets(log)
    ok(aud.post("/auth/logout"))
    err(aud.get("/auth/me"), 401)
