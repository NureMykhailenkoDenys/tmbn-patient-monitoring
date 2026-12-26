"""Запуск усієї системи однією командою (локальна мережа Hardhat):

    python run_local.py

Піднімає вузол Hardhat, розгортає і наповнює контракти (з реєстрацією справжньої версії моделі),
запускає API (:8000), сервіс-оракул і вебінтерфейс (:5173). Ctrl+C зупиняє все.
"""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "build" / "logs"
LOGS.mkdir(parents=True, exist_ok=True)


def find_node():
    """Тека з node: змінна NODE_DIR, потім PATH, потім стандартні місця встановлення."""
    dirs = [os.environ.get("NODE_DIR"), os.path.dirname(shutil.which("node") or ""),
            r"C:\Program Files\nodejs", r"D:\Program Files\nodejs", "/usr/local/bin", "/opt/homebrew/bin"]
    for d in filter(None, dirs):
        if shutil.which("node", path=d):
            return d
    sys.exit("Node.js не знайдено. Встановіть Node.js 20+ або вкажіть теку: set NODE_DIR=D:\\шлях\\до\\nodejs")


NODE = find_node()
env = {**os.environ, "PATH": NODE + os.pathsep + os.environ["PATH"], "NETWORK": "localhost", "PYTHONUTF8": "1"}
NPX = shutil.which("npx", path=env["PATH"]) or "npx"
NODE_EXE = shutil.which("node", path=NODE)
procs = []
# python run_local.py --without oracle,frontend  – пропустити компоненти (для експериментів з відмовами)
SKIP = set(sys.argv[sys.argv.index("--without") + 1].split(",")) if "--without" in sys.argv else set()


def start(name, cmd, cwd=ROOT, extra=None):
    f = open(LOGS / f"run_{name}.log", "w", encoding="utf-8")
    p = subprocess.Popen(cmd, cwd=cwd, env={**env, **(extra or {})}, stdout=f, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    procs.append(p)
    print(f"запущено {name} (pid {p.pid}), журнал build/logs/run_{name}.log")
    return p


def wait_http(url, timeout=90, data=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=2)
            return True
        except Exception:
            time.sleep(1)
    raise RuntimeError(f"{url} не відповідає")


def run(cmd, cwd, extra=None):
    subprocess.run(cmd, cwd=cwd, env={**env, **(extra or {})}, check=True)


def main():
    try:
        boot()
    finally:
        for p in procs:
            p.terminate()


def boot():
    for f in (ROOT / "storage").glob("*"):          # чистий стан для нової локальної мережі
        if f.is_file():
            f.unlink()
    start("node", [NPX, "hardhat", "node"], ROOT / "blockchain")
    wait_http("http://127.0.0.1:8545", data=b'{"jsonrpc":"2.0","id":1,"method":"eth_chainId","params":[]}')
    model = ROOT / "models" / "xgb_v1.json"
    version = "0x" + hashlib.sha256(model.read_bytes()).hexdigest()
    ack = os.environ.get("ACK_TIMEOUT", "60")
    run([NPX, "hardhat", "run", "scripts/deploy.js", "--network", "localhost"], ROOT / "blockchain",
        {"ACK_TIMEOUT": ack, "ESC_TIMEOUT": os.environ.get("ESC_TIMEOUT", "120")})
    run([NPX, "hardhat", "run", "scripts/seed.js", "--network", "localhost"], ROOT / "blockchain",
        {"MODEL_HASH": version, "MODEL_NAME": model.name})
    start("api", [sys.executable, "-m", "uvicorn", "api.app:app", "--port", "8000"])
    wait_http("http://127.0.0.1:8000/health")
    if "oracle" not in SKIP:
        start("oracle", [sys.executable, "oracle/service.py"])
    run([NODE_EXE, "scripts/export-contracts.cjs"], ROOT / "frontend")
    if "frontend" not in SKIP:
        start("frontend", [NPX, "vite", "--host", "127.0.0.1", "--port", "5173", "--strictPort"], ROOT / "frontend")
        wait_http("http://127.0.0.1:5173")
    print("\nСистема працює:\n  інтерфейс     http://127.0.0.1:5173\n  API і OpenAPI http://127.0.0.1:8000/docs\n"
          "  потік ЕКГ:    python oracle/simulator.py --record 208 --windows 6\nCtrl+C – зупинити")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
