"""Сервіс-оракул (ЛР 3): замінює заглушку oracle/stub.py.

Цикл роботи:
  1. бере з черги нові вікна ЕКГ, які API отримав від шлюзу;
  2. рахує ознаки з урахуванням історії пристрою і викликає модель;
  3. якщо аномалія – storeRecord + raiseAlert(score, label, версія моделі, хеш вікна);
  4. як сервіс-таймер ескалює прострочені тривоги (escalate може викликати будь-хто).
Надійність: повтор при мережевих збоях, одне вікно не обробляється двічі (таблиця decisions і
alertByInput у контракті), усі операції пишуться в журнал oplog і файл oracle/oracle.log.
Запуск:  NETWORK=localhost python oracle/service.py
"""
import json
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ml"))
from api import db, storage  # noqa: E402
from inference import Detector, DeviceHistory  # noqa: E402
from web3.logs import DISCARD  # noqa: E402
from oracle.chain import account, contract, deployments, network, send, w3  # noqa: E402

ZERO = "0x" + "0" * 40
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    handlers=[logging.FileHandler(Path(__file__).with_name("oracle.log"), encoding="utf-8"),
                              logging.StreamHandler(sys.stdout)])
L = logging.getLogger("oracle")


class Oracle:
    def __init__(self, con=None, detector=None):
        self.con = con or db.connect(os.environ.get("ORACLE_DB"))
        self.web3 = w3()
        self.d = deployments()
        self.care = contract(self.web3, "CareLog")
        self.alerts = contract(self.web3, "AlertManager")
        self.registry = contract(self.web3, "DeviceRegistry")
        self.acct = account("ORACLE")
        self.keeper = account("KEEPER")
        self.det = detector or Detector()
        self.device_ids = {}

    def info(self, msg):
        L.info(msg)
        db.log(self.con, "INFO", msg)

    def error(self, msg):
        L.error(msg)
        db.log(self.con, "ERROR", msg)

    # ---------- стан пристроїв ----------
    def history(self, device):
        row = self.con.execute("select state from devices where device = ?", (device,)).fetchone()
        return DeviceHistory(json.loads(row[0]) if row else None)

    def device_key(self, device_id):
        """deviceId у ланцюгу – keccak256 серійного номера пристрою."""
        return self.web3.keccak(text=device_id)

    # ---------- обробка одного вікна ----------
    def process(self, h, device):
        if self.con.execute("select 1 from decisions where hash = ?", (h,)).fetchone():
            self.info(f"{h[:12]} уже оброблено, пропуск")
            return "skipped"
        window = json.loads(storage.get(h))
        hist = self.history(device)
        dec = self.det.decide(window, hist)      # змінює hist лише в пам'яті
        rec_tx = alert_tx = None
        alert_id = None
        if dec["alert"]:
            dev = self.device_key(device)
            patient, active = self.registry.functions.deviceInfo(dev).call()
            if patient == ZERO or not active:
                raise RuntimeError(f"пристрій {device} не зареєстрований або неактивний")
            if self.care.functions.recordPatient(h).call() == ZERO:
                r = send(self.web3, self.acct, self.care.functions.storeRecord(h, patient), log=self.info)
                rec_tx = r.transactionHash.to_0x_hex()
            alert_id = self.alerts.functions.alertByInput(h).call()
            if alert_id == 0:
                r = send(self.web3, self.acct, self.alerts.functions.raiseAlert(
                    dev, dec["score"], dec["label"], dec["model_version"], h), log=self.info)
                alert_tx = r.transactionHash.to_0x_hex()
                alert_id = self.alerts.events.AlertRaised().process_receipt(r, errors=DISCARD)[0].args.id
            self.info(f"{h[:12]} {device}: тривога #{alert_id}, score={dec['score'] / 100:.1f} %, "
                      f"аномальних {dec['n_abnormal']}/{dec['n_beats']}, tx {alert_tx}")
        elif dec.get("rejected"):
            self.info(f"{h[:12]} {device}: низька якість сигналу (SQI {dec['sqi']:.3f} > 0.08), вікно не оцінюється")
        else:
            self.info(f"{h[:12]} {device}: норма, аномальних {dec['n_abnormal']}/{dec['n_beats']}")
        # Історія пристрою і рішення зберігаються разом і лише після успішних транзакцій. Якби історію
        # записали раніше, повтор після збою RPC врахував би те саме вікно двічі.
        with self.con:
            self.con.execute("insert or replace into devices values(?,?)", (device, json.dumps(hist.to_dict())))
            self.con.execute("insert into decisions values(?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                h, device, int(dec["alert"]), dec["score"], dec.get("label", 0), dec["n_beats"], dec["n_abnormal"],
                json.dumps(dec), dec.get("model_version"), rec_tx, alert_tx, alert_id, time.time()))
        return "alert" if dec["alert"] else "normal"

    def run_jobs(self, limit=20):
        jobs = self.con.execute("select hash, device, attempts from jobs where status in ('pending','retry') "
                                "and attempts < 5 order by created limit ?", (limit,)).fetchall()
        for j in jobs:
            try:
                self.process(j["hash"], j["device"])
                status, err = "done", None
            except Exception as e:                       # будь-яка помилка – повтор пізніше
                status, err = "retry", str(e)[:300]
                self.error(f"{j['hash'][:12]}: {err}")
            with self.con:
                self.con.execute("update jobs set status=?, attempts=attempts+1, error=?, updated=? where hash=?",
                                 (status if j["attempts"] < 4 or status == "done" else "failed", err, time.time(), j["hash"]))
        return len(jobs)

    # ---------- сервіс-таймер ----------
    def escalate_overdue(self):
        if network() == "localhost":
            # у локальній мережі блоки з'являються лише з транзакціями; без нового блоку оцінка газу
            # виконується з «застарілим» часом і escalate відхиляється DeadlineNotReached
            self.web3.provider.make_request("evm_mine", [])
        now = self.web3.eth.get_block("latest").timestamp
        n = self.alerts.functions.alertCount().call()
        done = 0
        for a0 in range(0, n, 50):
            for i, a in enumerate(self.alerts.functions.getAlerts(a0, 50).call(), a0 + 1):
                state, esc, deadline = a[9], a[8], a[11]   # порядок полів структури Alert
                if state in (1, 3) and now > deadline and esc < 3:
                    try:
                        r = send(self.web3, self.keeper, self.alerts.functions.escalate(i), log=self.info)
                        to = self.alerts.events.AlertEscalated().process_receipt(r, errors=DISCARD)[0].args.to
                        self.info(f"тривога #{i} прострочена – ескальовано до {to}, tx {r.transactionHash.to_0x_hex()}")
                        done += 1
                    except Exception as e:
                        self.error(f"ескалація #{i}: {e}")
        return done

    def loop(self, period=2.0):
        self.info(f"оракул запущено: мережа {network()}, модель {self.det.name} ({self.det.version[:12]}…), "
                  f"адреса {self.acct.address}")
        while True:
            try:
                self.run_jobs()
                if os.environ.get("KEEPER", "1") == "1":
                    self.escalate_overdue()
                db.set_status(self.con, "heartbeat", time.time())
                db.set_status(self.con, "model", {"name": self.det.name, "version": self.det.version})
                db.set_status(self.con, "address", self.acct.address)
            except Exception as e:      # недоступний RPC тощо: не падаємо, пробуємо знову
                self.error(f"цикл: {e}")
                time.sleep(5)
            time.sleep(period)


if __name__ == "__main__":
    Oracle().loop(float(os.environ.get("ORACLE_PERIOD", "2.0")))
