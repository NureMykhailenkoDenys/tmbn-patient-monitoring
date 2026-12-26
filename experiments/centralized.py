"""E8: спрощений централізований варіант головного сценарію – сервер і база даних без блокчейну.

Той самий автомат станів тривоги (Raised -> Acknowledged / Escalated -> Resolved / FalseAlarm) і журнал
реакцій у SQLite з повним fsync. Вимірюється затримка операцій (200 повторів) і показується, що
адміністратор БД може непомітно змінити історію.  Запуск: python experiments/centralized.py
"""
import json
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "experiments" / "results" / "central.db"
ACK, ESC = 60, 120


class Central:
    def __init__(self):
        DB.unlink(missing_ok=True)
        self.c = sqlite3.connect(DB, isolation_level=None)
        self.c.execute("pragma synchronous = FULL")
        self.c.executescript("""
            create table alerts(id integer primary key, device text, input_hash text unique, score int, label int,
                                model text, responder text, state text, deadline real, escalations int default 0);
            create table reactions(alert int, by text, action text, at real);""")

    def tx(self, fn):
        t0 = time.perf_counter()
        self.c.execute("begin immediate")
        try:
            fn()
            self.c.execute("commit")
        except Exception:
            self.c.execute("rollback")
            raise
        return time.perf_counter() - t0

    def raise_alert(self, h, now):
        def f():
            self.c.execute("insert into alerts(device, input_hash, score, label, model, responder, state, deadline) "
                           "values(?,?,?,?,?,?,?,?)", ("DEV", h, 9000, 2, "v1", "doctor", "Raised", now + ACK))
        return self.tx(f)

    def act(self, aid, who, action, new_state, allowed, now, deadline_check=None):
        def f():
            st, resp, dl = self.c.execute("select state, responder, deadline from alerts where id=?", (aid,)).fetchone()
            if st not in allowed:
                raise ValueError("InvalidTransition")
            if deadline_check == "before" and now > dl or deadline_check == "after" and now <= dl:
                raise ValueError("Deadline")
            upd = "update alerts set state=?" + (", responder=?, deadline=?, escalations=escalations+1" if action == "escalated" else "") + " where id=?"
            args = (new_state, who, now + ESC, aid) if action == "escalated" else (new_state, aid)
            self.c.execute(upd, args)
            self.c.execute("insert into reactions values(?,?,?,?)", (aid, who, action, now))
        return self.tx(f)


def main():
    c = Central()
    lat = {"raiseAlert": [], "escalate": [], "acknowledge": [], "resolve": []}
    for i in range(200):
        now = time.time()
        lat["raiseAlert"].append(c.raise_alert(f"h{i}", now))
        aid = i + 1
        lat["escalate"].append(c.act(aid, "duty", "escalated", "Escalated", ("Raised", "Escalated"), now + ACK + 1, "after"))
        lat["acknowledge"].append(c.act(aid, "duty", "acknowledged", "Acknowledged", ("Raised", "Escalated"), now + ACK + 2, "before"))
        lat["resolve"].append(c.act(aid, "duty", "resolved", "Resolved", ("Acknowledged",), now + ACK + 3))
    # непомітна зміна історії адміністратором БД: «лікар підтвердив вчасно, ескалації не було»
    before = c.c.execute("select by, action, at from reactions where alert = 1").fetchall()
    c.c.execute("update reactions set by='doctor', action='acknowledged' where alert=1 and action='escalated'")
    c.c.execute("update alerts set escalations=0, responder='doctor' where id=1")
    after = c.c.execute("select by, action, at from reactions where alert = 1").fetchall()
    res = {"latency_ms": {k: [v * 1000 for v in vs] for k, vs in lat.items()},
           "tamper": {"before": before, "after": after, "detectable": False}}
    (ROOT / "experiments" / "results" / "central.json").write_text(json.dumps(res, ensure_ascii=False))
    for k, v in lat.items():
        v = sorted(v)
        print(f"{k:12} медіана {v[100] * 1000:.2f} мс, p95 {v[190] * 1000:.2f} мс")
    print("журнал тривоги 1 до зміни:", before)
    print("після UPDATE адміністратором:", after, "– слідів зміни в БД немає")


if __name__ == "__main__":
    main()
