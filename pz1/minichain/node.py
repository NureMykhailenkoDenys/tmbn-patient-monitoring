"""Вузол мережі: REST API (FastAPI), пересилання транзакцій і блоків сусідам, синхронізація.

Запуск одного вузла:  PORT=5001 PEERS=http://127.0.0.1:5002,http://127.0.0.1:5003 uvicorn minichain.node:app --port 5001
"""
import os
import threading
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .chain import Block, Blockchain, ChainError, Header, Mempool, mine
from .crypto import Wallet
from .merkle import merkle_proof
from .transaction import Transaction, create

PORT = int(os.environ.get("PORT", "5001"))
ME = f"http://127.0.0.1:{PORT}"
DATA = Path(os.environ.get("DATA", Path(__file__).resolve().parent.parent / "data")) / f"node_{PORT}"
DATA.mkdir(parents=True, exist_ok=True)
CHAIN_FILE = DATA / "chain.json"

lock = threading.RLock()
chain = Blockchain.load(CHAIN_FILE)
mempool = Mempool()
peers = set(p for p in os.environ.get("PEERS", "").split(",") if p)
online = {"value": True}      # для штучного розгалуження: вузол тимчасово «від'єднаний»
app = FastAPI(title=f"MiniChain node {PORT}")


def save():
    chain.save(CHAIN_FILE)


def broadcast(path, payload):
    if not online["value"]:
        return
    def go(peer):
        try:
            requests.post(peer + path, json=payload, timeout=5, headers={"X-From": ME})
        except requests.RequestException:
            pass
    for p in list(peers):
        threading.Thread(target=go, args=(p,), daemon=True).start()


def wallets():
    out = {}
    for f in DATA.glob("wallet_*.pem"):
        w = Wallet.from_pem(f.read_text())
        out[w.address] = w
    return out


class SendReq(BaseModel):
    sender: str
    recipient: str
    amount: int
    fee: int = 1


class PeerReq(BaseModel):
    url: str


class MineReq(BaseModel):
    miner: str


@app.post("/wallets", summary="Створити гаманець (ключ зберігається на вузлі)")
def new_wallet():
    w = Wallet()
    (DATA / f"wallet_{w.address}.pem").write_text(w.to_pem())
    return {"address": w.address, "public_key": w.public_hex}


@app.get("/wallets")
def list_wallets():
    with lock:
        return [{"address": a, "balance": chain.balance(a)} for a in wallets()]


@app.post("/tx/send", summary="Створити, підписати і надіслати транзакцію з локального гаманця")
def send(req: SendReq):
    w = wallets().get(req.sender)
    if w is None:
        raise HTTPException(404, "гаманця з такою адресою на цьому вузлі немає")
    with lock:
        st = chain.state()
        pending = sum(1 for t in mempool.txs.values() if t.sender == w.address)
        tx = create(w, req.recipient, req.amount, req.fee, st.nonce.get(w.address, -1) + 1 + pending)
        ok, msg = mempool.add(tx, chain)
    if not ok:
        raise HTTPException(400, msg)
    broadcast("/tx", tx.to_dict())
    return {"txid": tx.txid, "tx": tx.to_dict()}


@app.post("/tx", summary="Прийняти підписану транзакцію (від клієнта або сусіда)")
def receive_tx(tx: dict):
    t = Transaction.from_dict(tx)
    with lock:
        if t.txid in mempool.txs:
            return {"accepted": False, "reason": "вже в мемпулі"}
        ok, msg = mempool.add(t, chain)
    if not ok:
        raise HTTPException(400, msg)
    broadcast("/tx", tx)
    return {"accepted": True, "txid": msg}


@app.get("/mempool")
def get_mempool():
    return [t.to_dict() | {"txid": t.txid} for t in mempool.txs.values()]


@app.post("/mine", summary="Намайнити блок")
def mine_block(req: MineReq):
    with lock:
        cand = chain.build_block(req.miner, mempool)
    mine(cand.header)
    with lock:
        try:
            chain.add_block(cand)
        except ChainError as e:
            raise HTTPException(409, f"блок застарів: {e}")
        mempool.remove_confirmed(chain)
        save()
    broadcast("/blocks", cand.to_dict())
    return {"index": cand.header.index, "hash": cand.hash, "nonce": cand.header.nonce,
            "difficulty": cand.header.difficulty, "txs": len(cand.txs)}


@app.post("/blocks", summary="Прийняти блок від сусіда")
def receive_block(d: dict):
    if not online["value"]:
        raise HTTPException(503, "вузол від'єднаний")
    blk = Block.from_dict(d)
    with lock:
        if blk.hash == chain.tip.hash or any(b.hash == blk.hash for b in chain.blocks):
            return {"result": "вже є"}
        if blk.header.prev_hash == chain.tip.hash:
            try:
                chain.add_block(blk)
            except ChainError as e:
                raise HTTPException(400, f"блок відхилено: {e}")
            mempool.remove_confirmed(chain)
            save()
            res = "додано"
        else:
            res = "розгалуження – синхронізація"
    if res == "додано":
        broadcast("/blocks", d)
        return {"result": res}
    return {"result": res, "sync": sync()}


@app.get("/chain")
def get_chain():
    return {"length": len(chain.blocks), "work": chain.total_work, "blocks": [b.to_dict() for b in chain.blocks]}


@app.get("/headers", summary="Лише заголовки (для легкого клієнта)")
def headers():
    return [b.to_dict()["header"] | {"hash": b.hash} for b in chain.blocks]


@app.get("/balance/{addr}")
def balance(addr: str):
    with lock:
        return {"address": addr, "balance": chain.balance(addr)}


@app.get("/validate")
def validate():
    ok, why = chain.validate()
    return {"valid": ok, "reason": why, "length": len(chain.blocks)}


@app.post("/peers")
def add_peer(req: PeerReq):
    if req.url != ME:
        peers.add(req.url.rstrip("/"))
    return sorted(peers)


@app.get("/peers")
def get_peers():
    return {"peers": sorted(peers), "online": online["value"]}


@app.post("/sync", summary="Синхронізація: перейти на коректний ланцюг сусіда з найбільшою роботою")
def sync():
    if not online["value"]:
        return {"replaced": False, "reason": "вузол від'єднаний"}
    log = []
    for p in list(peers):
        try:
            data = requests.get(p + "/chain", timeout=10).json()
        except requests.RequestException:
            log.append(f"{p}: недоступний")
            continue
        blocks = [Block.from_dict(b) for b in data["blocks"]]
        with lock:
            ok, msg = chain.try_replace(blocks, mempool)
            if ok:
                save()
        log.append(f"{p}: {msg}")
    return {"length": len(chain.blocks), "work": chain.total_work, "log": log}


@app.post("/network/{mode}", summary="Від'єднати (disconnect) або під'єднати (connect) вузол – для демонстрації розгалуження")
def network(mode: str):
    online["value"] = mode == "connect"
    return {"online": online["value"]}


@app.get("/proof/{txid}", summary="Доказ Меркла: транзакція входить у блок")
def proof(txid: str):
    for b in chain.blocks:
        ids = [t.txid for t in b.txs]
        if txid in ids:
            return {"block": b.header.index, "merkle_root": b.header.merkle_root,
                    "proof": merkle_proof(ids, ids.index(txid))}
    raise HTTPException(404, "транзакцію не знайдено в ланцюгу")
