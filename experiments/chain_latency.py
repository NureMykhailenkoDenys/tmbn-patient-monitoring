"""E1: затримка підтвердження операцій у локальній мережі та в Sepolia.

Для кожного повтору: оракул storeRecord + raiseAlert, лікар acknowledge + resolve.
Вимірюється час від надсилання транзакції до отримання квитанції і фактичний газ.
Запуск:  NETWORK=localhost|sepolia python experiments/chain_latency.py [повторів]
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from oracle.chain import account, contract, deployments, network, w3  # noqa: E402
from web3.logs import DISCARD  # noqa: E402


def timed(web3, acct, fn):
    # газ задається явно: оцінка газу на відсталому вузлі публічного RPC дає хибний revert
    tx = fn.build_transaction({"from": acct.address, "nonce": web3.eth.get_transaction_count(acct.address, "pending"),
                               "chainId": web3.eth.chain_id, "gas": 1_500_000})
    signed = acct.sign_transaction(tx)
    t0 = time.perf_counter()
    h = web3.eth.send_raw_transaction(signed.raw_transaction)
    r = web3.eth.wait_for_transaction_receipt(h, timeout=300, poll_latency=0.5)
    return time.perf_counter() - t0, r


def visible(check, timeout=60):
    """Публічний RPC балансує запити між вузлами: чекаємо, поки новий стан побачать усі (у затримку не входить)."""
    t0 = time.time()
    while not check() and time.time() - t0 < timeout:
        time.sleep(1)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    web3 = w3()
    d = deployments()
    care, alerts = contract(web3, "CareLog"), contract(web3, "AlertManager")
    oracle, doctor = account("ORACLE"), account("DOCTOR")
    out = {k: {"latency_s": [], "gas": []} for k in ("storeRecord", "raiseAlert", "acknowledge", "resolve")}
    for i in range(n):
        h = web3.keccak(text=f"latency-{network()}-{time.time_ns()}")
        h = "0x" + h.hex().removeprefix("0x")
        t, r = timed(web3, oracle, care.functions.storeRecord(h, d["patient"]))
        out["storeRecord"]["latency_s"].append(t); out["storeRecord"]["gas"].append(r.gasUsed)
        visible(lambda: care.functions.recordPatient(h).call() != "0x" + "0" * 40)
        t, r = timed(web3, oracle, alerts.functions.raiseAlert(d["device"], 9000, 2, d["model"], h))
        out["raiseAlert"]["latency_s"].append(t); out["raiseAlert"]["gas"].append(r.gasUsed)
        aid = alerts.events.AlertRaised().process_receipt(r, errors=DISCARD)[0].args.id
        visible(lambda: alerts.functions.alertCount().call() >= aid)
        t, r = timed(web3, doctor, alerts.functions.acknowledge(aid))
        out["acknowledge"]["latency_s"].append(t); out["acknowledge"]["gas"].append(r.gasUsed)
        visible(lambda: alerts.functions.getAlert(aid).call()[9] == 2)
        t, r = timed(web3, doctor, alerts.functions.resolve(aid, False, b"\x01" * 32))
        out["resolve"]["latency_s"].append(t); out["resolve"]["gas"].append(r.gasUsed)
        print(i + 1, {k: round(v["latency_s"][-1], 2) for k, v in out.items()}, flush=True)
        p = ROOT / "experiments" / "results" / f"latency_{network()}.json"
        p.write_text(json.dumps(out, indent=1))
    print("збережено", p)


if __name__ == "__main__":
    main()
