"""Тести серверного API.  Запуск:  python -m pytest api -q"""
import json
import os

import pytest
from fastapi.testclient import TestClient

from api import app as appmod, db, storage


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DIR", tmp_path / "st")
    monkeypatch.setenv("ORACLE_DB", str(tmp_path / "oracle.db"))
    return TestClient(appmod.app)


def window(**kw):
    w = {"device_id": "ECG-PATCH-0001", "start_sec": 0, "fs": 360, "samples": [0.01 * (i % 50) for i in range(3600)],
         "r_peaks": [100, 400, 700]}
    w.update(kw)
    return w


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_ingest_returns_sha256_and_queues(client):
    r = client.post("/ingest", json=window())
    assert r.status_code == 201
    body = r.json()
    assert body["hash"].startswith("0x") and len(body["hash"]) == 66 and body["queued"] is True


def test_ingest_same_window_is_not_queued_twice(client):
    assert client.post("/ingest", json=window()).json()["queued"] is True
    assert client.post("/ingest", json=window()).json()["queued"] is False
    con = db.connect(os.environ['ORACLE_DB'])
    assert con.execute("select count(*) from jobs").fetchone()[0] == 1


def test_record_bytes_match_hash(client):
    h = client.post("/ingest", json=window()).json()["hash"]
    r = client.get(f"/records/{h}")
    assert r.status_code == 200
    assert storage.sha256(r.content) == h


def test_hash_endpoint_detects_tampering(client):
    h = client.post("/ingest", json=window()).json()["hash"]
    original = client.get(f"/records/{h}").content
    tampered = original.replace(b"0.01", b"0.02", 1)
    assert client.post("/hash", files={"file": ("w.json", original)}).json()["hash"] == h
    assert client.post("/hash", files={"file": ("w.json", tampered)}).json()["hash"] != h


def test_bad_hash_format_rejected(client):
    assert client.get("/records/abc").status_code == 400
    assert client.get("/decisions/0x123").status_code == 400


def test_unknown_record_404(client):
    assert client.get("/records/0x" + "a" * 64).status_code == 404


def test_validation_short_window(client):
    assert client.post("/ingest", json=window(samples=[0.0] * 10)).status_code == 422


def test_validation_nonphysical_amplitude(client):
    w = window()
    w["samples"][5] = 500.0
    assert client.post("/ingest", json=w).status_code == 422


def test_validation_peaks_out_of_window(client):
    assert client.post("/ingest", json=window(r_peaks=[100, 5000])).status_code == 422
    assert client.post("/ingest", json=window(r_peaks=[400, 100])).status_code == 422


def test_decision_404_then_found(client):
    h = client.post("/ingest", json=window()).json()["hash"]
    assert client.get(f"/decisions/{h}").status_code == 404
    con = db.connect(os.environ['ORACLE_DB'])
    with con:
        con.execute("insert into decisions values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (h, "ECG-PATCH-0001", 1, 9100, 2, 10, 3, json.dumps({"factors": []}), "0xv", None, "0xtx", 1, 0))
    d = client.get(f"/decisions/{h}").json()
    assert d["alert"] == 1 and d["alert_id"] == 1 and d["details"] == {"factors": []}
    assert len(client.get("/decisions?alerts_only=true").json()) == 1


def test_records_listing_and_limit(client):
    client.post("/ingest", json=window())
    client.post("/ingest", json=window(start_sec=10))
    assert len(client.get("/records").json()) == 2
    assert client.get("/records?limit=0").status_code == 400


def test_oracle_status_reports_queue(client):
    client.post("/ingest", json=window())
    s = client.get("/oracle/status").json()
    assert s["queue"] == {"pending": 1} and s["alive"] is False


def test_openapi_documented(client):
    spec = client.get("/openapi.json").json()
    assert "/ingest" in spec["paths"] and "/decisions/{h}" in spec["paths"]
