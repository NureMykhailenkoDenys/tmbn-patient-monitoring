"""Локальний запуск ПЗ 2: вузол Hardhat, розгортання, інтерфейс :5174.  python run_local.py"""
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NODE = r"C:\Program Files\nodejs"
env = {**os.environ, "PATH": NODE + os.pathsep + os.environ["PATH"]}
NPX = shutil.which("npx", path=env["PATH"])
procs = [subprocess.Popen([NPX, "hardhat", "node"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)]
for _ in range(60):
    try:
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8545", data=b'{"jsonrpc":"2.0","id":1,"method":"eth_chainId","params":[]}',
                                                      headers={"Content-Type": "application/json"}), timeout=2); break
    except Exception:
        time.sleep(1)
subprocess.run([NPX, "hardhat", "run", "scripts/deploy.js", "--network", "localhost"], cwd=ROOT, env=env, check=True)
subprocess.run([str(Path(NODE) / "node.exe"), "scripts/export-contracts.cjs"], cwd=ROOT / "frontend", env=env, check=True)
procs.append(subprocess.Popen([NPX, "vite", "--host", "127.0.0.1", "--port", "5174", "--strictPort"], cwd=ROOT / "frontend", env=env))
print("інтерфейс: http://127.0.0.1:5174  (Ctrl+C – зупинити)", flush=True)
try:
    while all(p.poll() is None for p in procs):
        time.sleep(1)
except KeyboardInterrupt:
    pass
finally:
    for p in procs:
        p.terminate()
