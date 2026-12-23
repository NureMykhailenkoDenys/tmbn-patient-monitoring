"""Демонстрація: три вузли, синхронізація, штучне розгалуження і його розв'язання.

Запуск: python demo_network.py   (сам запускає три вузли на портах 5001–5003 з чистими даними)
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from minichain.crypto import Wallet  # noqa: E402
from minichain.transaction import create  # noqa: E402

N = {1: "http://127.0.0.1:5001", 2: "http://127.0.0.1:5002", 3: "http://127.0.0.1:5003"}
OUT = []


def say(s=""):
    print(s, flush=True)
    OUT.append(s)


def tips():
    for k, u in N.items():
        c = requests.get(f"{u}/chain").json()
        say(f"  вузол {k}: довжина {c['length']}, вершина {c['blocks'][-1]['hash'][:16]}…, робота {c['work']}")


def main():
    data = ROOT / "data_demo"
    shutil.rmtree(data, ignore_errors=True)
    procs = []
    for p in (5001, 5002, 5003):
        peers = ",".join(f"http://127.0.0.1:{q}" for q in (5001, 5002, 5003) if q != p)
        env = {**os.environ, "PORT": str(p), "PEERS": peers, "DATA": str(data), "PYTHONUTF8": "1"}
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "minichain.node:app", "--port", str(p),
                                       "--log-level", "warning"], cwd=ROOT, env=env))
    try:
        for u in N.values():
            for _ in range(60):
                try:
                    requests.get(f"{u}/peers", timeout=1); break
                except requests.RequestException:
                    time.sleep(0.5)
        say("=== 1. Гаманці: Аліса на вузлі 1, Боб на вузлі 2, Керол на вузлі 3")
        alice = requests.post(f"{N[1]}/wallets").json()["address"]
        bob = requests.post(f"{N[2]}/wallets").json()["address"]
        carol = requests.post(f"{N[3]}/wallets").json()["address"]
        say(f"  Аліса {alice}\n  Боб   {bob}\n  Керол {carol}")
        say("=== 2. Вузол 1 майнить два блоки (винагорода Алісі), блоки розходяться мережею")
        for _ in range(2):
            r = requests.post(f"{N[1]}/mine", json={"miner": alice}).json()
            say(f"  намайнено блок #{r['index']} {r['hash'][:16]}…, nonce {r['nonce']}, складність {r['difficulty']}")
        time.sleep(1.5)
        tips()
        say("=== 3. Аліса надсилає Бобу 30 монет через вузол 1; блок майнить вузол 2")
        tx = requests.post(f"{N[1]}/tx/send", json={"sender": alice, "recipient": bob, "amount": 30, "fee": 2}).json()
        time.sleep(1)
        say(f"  транзакція {tx['txid'][:16]}… у мемпулах: " +
            ", ".join(f"вузол {k}: {len(requests.get(f'{u}/mempool').json())}" for k, u in N.items()))
        r = requests.post(f"{N[2]}/mine", json={"miner": bob}).json()
        say(f"  вузол 2 намайнив блок #{r['index']} з {r['txs']} транзакціями")
        time.sleep(1.5)
        tips()
        for k, u in N.items():
            say(f"  вузол {k}: баланс Аліси {requests.get(f'{u}/balance/{alice}').json()['balance']}, "
                f"Боба {requests.get(f'{u}/balance/{bob}').json()['balance']}")
        say("=== 4. Штучне розгалуження: вузол 3 від'єднано")
        requests.post(f"{N[3]}/network/disconnect")
        w_alice = Wallet.from_pem(next((data / "node_5001").glob(f"wallet_{alice}.pem")).read_text())
        nonce = len([1 for b in requests.get(f"{N[1]}/chain").json()["blocks"] for t in b["txs"] if t["sender"] == alice])
        x = create(w_alice, carol, 15, 1, nonce)
        r = requests.post(f"{N[3]}/tx", json=x.to_dict())
        say(f"  транзакція Аліса → Керол 15 монет {x.txid[:16]}… надійшла лише на вузол 3: {r.json()}")
        r = requests.post(f"{N[3]}/mine", json={"miner": carol}).json()
        say(f"  вузол 3 (ізольовано) намайнив блок #{r['index']} {r['hash'][:16]}… з цією транзакцією")
        for _ in range(2):
            r = requests.post(f"{N[1]}/mine", json={"miner": alice}).json()
            say(f"  вузол 1 намайнив блок #{r['index']} {r['hash'][:16]}…")
        time.sleep(1.5)
        say("  стан до відновлення зв'язку (два різні ланцюги):")
        tips()
        say("=== 5. Вузол 3 знову в мережі і синхронізується")
        requests.post(f"{N[3]}/network/connect")
        s = requests.post(f"{N[3]}/sync").json()
        for line in s["log"]:
            say(f"  {line}")
        tips()
        mp = requests.get(f"{N[3]}/mempool").json()
        say(f"  мемпул вузла 3 після переходу: {[t['txid'][:16] + '…' for t in mp]} "
            f"({'транзакцію з відкинутого блоку повернуто' if any(t['txid'] == x.txid for t in mp) else 'транзакції немає'})")
        say(f"  баланс Керол на вузлі 3: {requests.get(f'{N[3]}/balance/{carol}').json()['balance']} (винагорода з відкинутого блоку зникла)")
        say("=== 6. Перевірка ланцюга на всіх вузлах")
        for k, u in N.items():
            say(f"  вузол {k}: {requests.get(f'{u}/validate').json()}")
        say("=== 7. Легкий клієнт: доказ Меркла для транзакції Аліса → Боб")
        out = subprocess.run([sys.executable, "cli.py", "--node", N[2], "light", tx["txid"]], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}).stdout.strip()
        say("  " + out)
    finally:
        for p in procs:
            p.terminate()
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "network_demo.txt").write_text("\n".join(OUT), encoding="utf-8")


if __name__ == "__main__":
    main()
