"""Позаланцюгове сховище вікон ЕКГ: файли JSON, адресовані SHA-256, і індекс у SQLite.

У ланцюг потрапляє лише хеш файлу. Перевірка цілісності: прочитати файл, обчислити SHA-256,
знайти запис у контракті CareLog.
"""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "storage"


def canonical(window: dict) -> bytes:
    """Детермінована серіалізація: однаковий вміст завжди дає однакові байти і хеш."""
    return json.dumps(window, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: bytes) -> str:
    return "0x" + hashlib.sha256(data).hexdigest()


def _db():
    DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DIR / "storage.db")
    con.execute("create table if not exists files(hash text primary key, device text, patient text,"
                " size int, created real)")
    return con


def put(data: bytes, device: str = "", patient: str = "") -> str:
    h = sha256(data)
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / f"{h[2:]}.json").write_bytes(data)
    with _db() as con:
        con.execute("insert or ignore into files values(?,?,?,?,?)", (h, device, patient, len(data), time.time()))
    return h


def get(h: str) -> bytes:
    return (DIR / f"{h.removeprefix('0x')}.json").read_bytes()


def exists(h: str) -> bool:
    return (DIR / f"{h.removeprefix('0x')}.json").exists()


def listing(limit=50):
    with _db() as con:
        return con.execute("select hash, device, patient, size, created from files order by created desc limit ?",
                           (limit,)).fetchall()
