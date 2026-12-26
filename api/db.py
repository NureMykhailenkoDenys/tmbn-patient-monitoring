"""Спільна база API і оракула (SQLite): черга задач, рішення моделі, журнал операцій, стан пристроїв."""
import json
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "storage" / "oracle.db"

SCHEMA = """
create table if not exists jobs(hash text primary key, device text, created real, status text default 'pending',
                                attempts int default 0, error text, updated real);
create table if not exists decisions(hash text primary key, device text, alert int, score int, label int,
                                     n_beats int, n_abnormal int, details text, model_version text,
                                     record_tx text, alert_tx text, alert_id int, created real);
create table if not exists oplog(id integer primary key autoincrement, ts real, level text, msg text);
create table if not exists devices(device text primary key, state text);
create table if not exists status(key text primary key, value text);
"""


def connect(path=None):
    p = Path(path or PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def enqueue(con, h, device):
    """Нова задача; повторне надсилання того самого вікна не створює дубліката."""
    with con:
        cur = con.execute("insert or ignore into jobs(hash, device, created, updated) values(?,?,?,?)",
                          (h, device, time.time(), time.time()))
    return cur.rowcount == 1


def log(con, level, msg):
    with con:
        con.execute("insert into oplog(ts, level, msg) values(?,?,?)", (time.time(), level, msg))


def set_status(con, key, value):
    with con:
        con.execute("insert or replace into status values(?,?)", (key, json.dumps(value)))


def get_status(con):
    return {r["key"]: json.loads(r["value"]) for r in con.execute("select * from status")}
