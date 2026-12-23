"""Консольний клієнт вузла MiniChain.

  python cli.py --node http://127.0.0.1:5001 wallet
  python cli.py send <від> <кому> <сума> [--fee 1]
  python cli.py mine <адреса_майнера>
  python cli.py chain | balance <адреса> | validate | peers <url> | sync | mempool
  python cli.py light <txid>        – легкий клієнт: перевірка доказу Меркла лише за заголовками
"""
import argparse
import json
import sys

import requests

sys.path.insert(0, __import__("os").path.dirname(__file__))
from minichain.merkle import verify_proof  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", default="http://127.0.0.1:5001")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("wallet")
    s = sub.add_parser("send"); s.add_argument("sender"); s.add_argument("recipient"); s.add_argument("amount", type=int); s.add_argument("--fee", type=int, default=1)
    m = sub.add_parser("mine"); m.add_argument("miner")
    sub.add_parser("chain")
    b = sub.add_parser("balance"); b.add_argument("address")
    sub.add_parser("validate")
    p = sub.add_parser("peers"); p.add_argument("url")
    sub.add_parser("sync")
    sub.add_parser("mempool")
    l = sub.add_parser("light"); l.add_argument("txid")
    a = ap.parse_args()
    n = a.node
    if a.cmd == "wallet":
        r = requests.post(f"{n}/wallets")
    elif a.cmd == "send":
        r = requests.post(f"{n}/tx/send", json={"sender": a.sender, "recipient": a.recipient, "amount": a.amount, "fee": a.fee})
    elif a.cmd == "mine":
        r = requests.post(f"{n}/mine", json={"miner": a.miner})
    elif a.cmd == "chain":
        d = requests.get(f"{n}/chain").json()
        for blk in d["blocks"]:
            h = blk["header"]
            print(f"#{h['index']:<3} {blk['hash'][:16]}…  prev {h['prev_hash'][:10]}…  d={h['difficulty']} nonce={h['nonce']:<7} txs={len(blk['txs'])}")
        print(f"довжина {d['length']}, сумарна робота {d['work']}")
        return
    elif a.cmd == "balance":
        r = requests.get(f"{n}/balance/{a.address}")
    elif a.cmd == "validate":
        r = requests.get(f"{n}/validate")
    elif a.cmd == "peers":
        r = requests.post(f"{n}/peers", json={"url": a.url})
    elif a.cmd == "sync":
        r = requests.post(f"{n}/sync")
    elif a.cmd == "mempool":
        r = requests.get(f"{n}/mempool")
    elif a.cmd == "light":
        hs = {h["index"]: h for h in requests.get(f"{n}/headers").json()}
        pr = requests.get(f"{n}/proof/{a.txid}").json()
        root = hs[pr["block"]]["merkle_root"]
        ok = verify_proof(a.txid, [tuple(x) for x in pr["proof"]], root)
        print(f"блок #{pr['block']}, корінь із заголовка {root[:16]}…, кроків доказу {len(pr['proof'])}: "
              f"{'транзакція входить у блок' if ok else 'доказ НЕ сходиться'}")
        return
    print(r.status_code, json.dumps(r.json(), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
