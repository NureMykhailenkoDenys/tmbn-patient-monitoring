"""Поведінка при відмовах: недоступний оракул, недоступне сховище, відхилена транзакція.

Потрібні запущені вузол Hardhat (з розгорнутими й наповненими контрактами) і API; оракул скрипт
запускає і зупиняє сам.  Запуск: NETWORK=localhost python experiments/failures.py
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from oracle.chain import account, contract, send, w3  # noqa: E402
from oracle.simulator import windows  # noqa: E402

API = "http://127.0.0.1:8000"
DB = ROOT / "storage" / "oracle.db"
ENV = {**os.environ, "NETWORK": "localhost", "PYTHONUTF8": "1", "KEEPER": "0"}
LOG = []


def say(s):
    print(s, flush=True)
    LOG.append(s)


def ingest(rec, start):
    w = next(windows(rec, start, 1))
    return requests.post(f"{API}/ingest", json={"device_id": "ECG-PATCH-0001", **w}).json()["hash"]


def status(h):
    con = sqlite3.connect(DB)
    j = con.execute("select status, attempts, error from jobs where hash=?", (h,)).fetchone()
    d = con.execute("select alert, alert_id from decisions where hash=?", (h,)).fetchone()
    return j, d


def start_oracle():
    return subprocess.Popen([sys.executable, "oracle/service.py"], cwd=ROOT, env=ENV,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait(cond, t=60):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        time.sleep(0.5)
    return cond()


def main():
    say("=== Відмова 1: сервіс-оракул недоступний")
    hs = [ingest("208", 900 + 10 * k) for k in range(3)]
    time.sleep(3)
    say(f"API прийняв 3 вікна, у черзі: {[status(h)[0][0] for h in hs]}; рішень: {sum(status(h)[1] is not None for h in hs)}")
    p = start_oracle()
    ok = wait(lambda: all(status(h)[1] is not None for h in hs))
    say(f"оракул запущено -> оброблено {sum(status(h)[1] is not None for h in hs)}/3, тривог "
        f"{sum(status(h)[1][0] for h in hs if status(h)[1])}; втрачених вікон: {0 if ok else 'є'}")

    say("=== Відмова 2: недоступне сховище (файл вікна тимчасово відсутній)")
    h = ingest("208", 1000)
    f = ROOT / "storage" / f"{h[2:]}.json"
    if not wait(lambda: f.exists(), 5):
        pass
    p.terminate(); p.wait()
    shutil.move(f, f.with_suffix(".bak"))
    p = start_oracle()
    wait(lambda: (status(h)[0] or ("", 0, ""))[1] >= 1, 30)
    j, d = status(h)
    say(f"оракул не знайшов файл: статус задачі '{j[0]}', спроб {j[1]}, помилка: {(j[2] or '')[:70]}")
    shutil.move(f.with_suffix(".bak"), f)
    ok = wait(lambda: status(h)[1] is not None, 30)
    j, d = status(h)
    say(f"сховище відновлено -> статус '{j[0]}', спроб {j[1]}, рішення {'є' if d else 'немає'}, тривога #{d[1] if d else '-'}")

    say("=== Відмова 3: відхилена транзакція (контракт на паузі)")
    web3 = w3()
    am = contract(web3, "AlertManager")
    send(web3, account("DEPLOYER"), am.functions.pause())
    h = ingest("208", 1100)
    wait(lambda: (status(h)[0] or ("", 0, ""))[1] >= 1, 30)
    j, d = status(h)
    say(f"raiseAlert відхилено: статус '{j[0]}', спроб {j[1]}, помилка: {(j[2] or '')[:60]}")
    send(web3, account("DEPLOYER"), am.functions.unpause())
    ok = wait(lambda: status(h)[1] is not None, 30)
    j, d = status(h)
    say(f"пауза знята -> статус '{j[0]}', спроб {j[1]}, тривога #{d[1] if d else '-'}")
    st = requests.get(f"{API}/oracle/status").json()
    say(f"GET /oracle/status: alive={st['alive']}, черга={st['queue']}")
    errs = [r["msg"][:90] for r in requests.get(f"{API}/oracle/log?limit=50").json() if r["level"] == "ERROR"][:3]
    say("останні помилки в журналі оракула: " + " | ".join(errs))
    p.terminate()
    (ROOT / "experiments" / "results" / "failures.txt").write_text("\n".join(LOG), encoding="utf-8")


if __name__ == "__main__":
    main()
