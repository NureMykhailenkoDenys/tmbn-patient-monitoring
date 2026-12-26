"""E4: час повного проходження головного сценарію з розкладом за компонентами (локальна мережа, 5 повторів).

Компоненти: API (POST /ingest) -> черга оракула -> модель -> storeRecord + raiseAlert -> acknowledge -> resolve.
Очікування дедлайну (конфігурується, 60 с) у розклад не входить – воно задане політикою, а не системою.
Потрібна запущена система (run_local.py).  Запуск: python experiments/scenario_timing.py
"""
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from oracle.chain import account, contract, w3  # noqa: E402
from oracle.simulator import windows  # noqa: E402

API = "http://127.0.0.1:8000"
DB = ROOT / "storage" / "oracle.db"


def tx(web3, acct, fn):
    t = fn.build_transaction({"from": acct.address, "nonce": web3.eth.get_transaction_count(acct.address, "pending"),
                              "chainId": web3.eth.chain_id})
    t0 = time.perf_counter()
    web3.eth.wait_for_transaction_receipt(web3.eth.send_raw_transaction(acct.sign_transaction(t).raw_transaction))
    return time.perf_counter() - t0


def main():
    web3 = w3()
    am = contract(web3, "AlertManager")
    doctor = account("DOCTOR")
    rows = []
    for k in range(5):
        w = next(windows("208", 1300 + 10 * k, 1))
        t0 = time.perf_counter()
        h = requests.post(f"{API}/ingest", json={"device_id": "ECG-PATCH-0001", **w}).json()["hash"]
        t_api = time.perf_counter() - t0
        con = sqlite3.connect(DB)
        while True:
            r = con.execute("select alert_id, created from decisions where hash=?", (h,)).fetchone()
            if r:
                break
            time.sleep(0.05)
        t_oracle = time.perf_counter() - t0 - t_api
        aid = r[0]
        if not aid:
            print("вікно без тривоги, пропуск"); continue
        t_ack = tx(web3, doctor, am.functions.acknowledge(aid))
        t_res = tx(web3, doctor, am.functions.resolve(aid, True, b"\x02" * 32))
        rows.append({"api": t_api, "oracle_total": t_oracle, "acknowledge": t_ack, "resolve": t_res,
                     "total": t_api + t_oracle + t_ack + t_res})
        print(k + 1, {a: round(b, 3) for a, b in rows[-1].items()}, flush=True)
    (ROOT / "experiments" / "results" / os.environ.get("OUT", "scenario_timing.json")).write_text(json.dumps(rows))


if __name__ == "__main__":
    main()
