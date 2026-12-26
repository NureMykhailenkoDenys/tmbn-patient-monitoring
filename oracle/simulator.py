"""Симулятор носимого пристрою / шлюзу: відтворює запис MIT-BIH як потік 10-секундних вікон.

R-піки беруться з розмітки бази: це заміняє детектор QRS, який у реальних кардіопатчах працює на
самому пристрої. Запуск:  python oracle/simulator.py --record 208 --device ECG-PATCH-0001 --windows 6
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import requests
import wfdb

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "mitdb"
FS, DUR = 360, 10
BEATS = set("NLRejaAJSVEF/fQ")


def windows(record, start=0.0, count=6, noise=0.0, seed=0):
    sig, f = wfdb.rdsamp(str(RAW / record))
    lead = f["sig_name"].index("MLII")
    ann = wfdb.rdann(str(RAW / record), "atr")
    peaks = np.array([s for s, sym in zip(ann.sample, ann.symbol) if sym in BEATS])
    rng = np.random.default_rng(seed)
    for k in range(count):
        s = int((start + k * DUR) * FS)
        x = sig[s:s + DUR * FS, lead]
        if noise:
            x = x + rng.normal(0, noise, len(x))
        r = (peaks[(peaks >= s) & (peaks < s + DUR * FS)] - s).tolist()
        yield {"start_sec": start + k * DUR, "fs": FS, "unit": "mV", "lead": "MLII",
               "samples": np.round(x, 3).tolist(), "r_peaks": [int(v) for v in r]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", default="208")
    ap.add_argument("--device", default="ECG-PATCH-0001")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--windows", type=int, default=6)
    ap.add_argument("--interval", type=float, default=0.0, help="пауза між вікнами, с")
    ap.add_argument("--noise", type=float, default=0.0, help="СКВ гаусового шуму, мВ")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    a = ap.parse_args()
    for w in windows(a.record, a.start, a.windows, a.noise):
        r = requests.post(f"{a.api}/ingest", json={"device_id": a.device, **w}, timeout=30)
        r.raise_for_status()
        print(f"{a.device} t={w['start_sec']:>6.0f} с, R-піків {len(w['r_peaks']):>2} -> {r.json()['hash']}")
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
