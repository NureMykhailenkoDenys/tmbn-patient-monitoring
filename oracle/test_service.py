"""Тести сервісу-оракула без мережі: стан пристрою після збою RPC.  Запуск: python -m pytest oracle -q"""
import json

import pytest

from api import db, storage
from oracle import service

DEVICE = "ECG-PATCH-0001"
WINDOW = {"device_id": DEVICE, "start_sec": 0, "fs": 360, "samples": [0.0, 0.1], "r_peaks": [1]}


class FakeDetector:
    """Дописує один інтервал в історію на кожен виклик – так видно, скільки разів вікно враховано."""
    name, version = "fake", "0x" + "1" * 64

    def decide(self, window, hist):
        hist.rr.append(0.8)
        return {"alert": True, "score": 9000, "label": 2, "n_beats": 1, "n_abnormal": 2, "model_version": self.version}


@pytest.fixture()
def oracle(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DIR", tmp_path / "st")
    monkeypatch.setattr(service, "w3", lambda: None)
    monkeypatch.setattr(service, "deployments", dict)
    monkeypatch.setattr(service, "contract", lambda *_: None)
    monkeypatch.setattr(service, "account", lambda role: None)
    o = service.Oracle(db.connect(tmp_path / "oracle.db"), FakeDetector())
    h = storage.put(json.dumps(WINDOW).encode(), device=DEVICE)
    db.enqueue(o.con, h, DEVICE)
    return o, h


def test_failed_window_does_not_change_device_history(oracle, monkeypatch):
    o, h = oracle

    def rpc_down(device_id):
        raise ConnectionError("RPC недоступний")

    monkeypatch.setattr(o, "device_key", rpc_down)
    for attempt in range(1, 4):
        o.run_jobs()
        job = o.con.execute("select status, attempts from jobs where hash = ?", (h,)).fetchone()
        assert (job["status"], job["attempts"]) == ("retry", attempt)
        assert o.history(DEVICE).rr == [], "невдала спроба не повинна змінювати історію"


def test_window_counted_once_after_retry(oracle, monkeypatch):
    o, h = oracle
    monkeypatch.setattr(o, "device_key", lambda d: (_ for _ in ()).throw(ConnectionError("RPC недоступний")))
    o.run_jobs()
    # мережа відновилась: рішення без тривоги, щоб не звертатися до контрактів
    decide = o.det.decide
    monkeypatch.setattr(o.det, "decide", lambda w, hist: {**decide(w, hist), "alert": False})
    o.run_jobs()
    assert o.con.execute("select status from jobs where hash = ?", (h,)).fetchone()["status"] == "done"
    assert o.history(DEVICE).rr == [0.8]
    assert o.process(h, DEVICE) == "skipped"
    assert o.history(DEVICE).rr == [0.8]
