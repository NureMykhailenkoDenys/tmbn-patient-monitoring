"""Запуск трьох вузлів однією командою: python run_nodes.py  (порти 5001–5003, Ctrl+C – зупинити)."""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORTS = [5001, 5002, 5003]
procs = []
for p in PORTS:
    peers = ",".join(f"http://127.0.0.1:{q}" for q in PORTS if q != p)
    env = {**os.environ, "PORT": str(p), "PEERS": peers, "PYTHONUTF8": "1"}
    log = open(ROOT / "data" / f"node_{p}.log", "w", encoding="utf-8") if (ROOT / "data").mkdir(exist_ok=True) is None else None
    procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "minichain.node:app", "--port", str(p), "--log-level", "warning"],
                                  cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT))
    print(f"вузол :{p}, сусіди {peers}")
try:
    while all(x.poll() is None for x in procs):
        time.sleep(1)
except KeyboardInterrupt:
    pass
finally:
    for x in procs:
        x.terminate()
