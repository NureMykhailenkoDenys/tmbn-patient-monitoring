"""E3: пропускна здатність і затримка при 10, 50, 100 одночасних клієнтах (по 5 повторів).

Кожен клієнт надсилає одне унікальне вікно ЕКГ у POST /ingest. Вимірюється затримка API і час,
за який оракул обробляє всю пачку (від надсилання до появи рішення в decisions).
Потрібна запущена система (python run_local.py).  Запуск: python experiments/load_test.py
"""
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "ml"))
from oracle.simulator import windows  # noqa: E402
from prepare import DS1, DS2  # noqa: E402

API = "http://127.0.0.1:8000"
DB = ROOT / "storage" / "oracle.db"
LEVELS = [10, 50, 100]
REPEATS = 5


def payloads(n):
    out = []
    recs = DS1 + DS2
    for k in range(n):
        rec = recs[k % len(recs)]
        start = 600 + 10 * (k // len(recs))
        w = next(windows(rec, start, 1))
        out.append({"device_id": "ECG-PATCH-0001", **w})
    return out


def post(p):
    t0 = time.perf_counter()
    r = requests.post(f"{API}/ingest", json=p, timeout=60)
    return time.perf_counter() - t0, r.status_code, r.json().get("hash")


def main():
    total = sum(LEVELS) * REPEATS
    print("генерація", total, "вікон...")
    pool = payloads(total)
    res = {str(l): [] for l in LEVELS}
    used = 0
    for lvl in LEVELS:
        for rep in range(REPEATS):
            batch = pool[used:used + lvl]
            used += lvl
            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=lvl) as ex:
                out = list(ex.map(post, batch))
            t_api = time.perf_counter() - t0
            hashes = [h for _, s, h in out if s == 201]
            errors = sum(1 for _, s, _ in out if s != 201)
            # чекаємо, поки оракул обробить усі вікна пачки
            con = sqlite3.connect(DB)
            q = f"select count(*) from decisions where hash in ({','.join('?' * len(hashes))})"
            while con.execute(q, hashes).fetchone()[0] < len(hashes):
                time.sleep(0.2)
                if time.perf_counter() - t0 > 900:
                    break
            t_all = time.perf_counter() - t0
            n_alert = con.execute(q.replace("count(*)", "sum(alert)"), hashes).fetchone()[0] or 0
            lat = sorted(x for x, _, _ in out)
            row = {"api_latency_ms": [x * 1000 for x in lat], "api_batch_s": t_api, "drain_s": t_all,
                   "throughput_wps": len(hashes) / t_all, "errors": errors, "alerts": int(n_alert)}
            res[str(lvl)].append(row)
            print(f"{lvl:>4} клієнтів, повтор {rep + 1}: API медіана {lat[len(lat) // 2] * 1000:.0f} мс, "
                  f"p95 {lat[int(len(lat) * .95) - 1] * 1000:.0f} мс; оброблено за {t_all:.1f} с "
                  f"({len(hashes) / t_all:.2f} вікон/с), тривог {n_alert}, помилок {errors}", flush=True)
            time.sleep(3)
    (ROOT / "experiments" / "results" / "load.json").write_text(json.dumps(res))


if __name__ == "__main__":
    main()
