"""Серверний API: приймає вікна ЕКГ від шлюзу, віддає інтерфейсу файли, рішення моделі і стан оракула.

Запуск:  uvicorn api.app:app --port 8000      документація OpenAPI: http://localhost:8000/docs
"""
import json
import os
import time
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from api import db, storage

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="ECG Monitoring API", version="1.0",
              description="Позаланцюгове сховище вікон ЕКГ, рішення моделі та стан сервісу-оракула")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
HEX = "0123456789abcdef"


class Window(BaseModel):
    device_id: str = Field(min_length=1, max_length=64)
    start_sec: float = Field(ge=0)
    fs: int = Field(ge=100, le=2000)
    unit: str = "mV"
    lead: str = "MLII"
    samples: List[float] = Field(min_length=100)
    r_peaks: List[int] = []
    record: str | None = None

    @field_validator("samples")
    @classmethod
    def finite(cls, v):
        if any(x != x or abs(x) > 20 for x in v):            # NaN або нефізична амплітуда
            raise ValueError("samples мають бути скінченними і в межах ±20 мВ")
        return v

    @field_validator("r_peaks")
    @classmethod
    def peaks_sorted(cls, v):
        if v != sorted(v) or (v and v[0] < 0):
            raise ValueError("r_peaks мають бути невід'ємними і впорядкованими")
        return v


def _con():
    return db.connect(os.environ.get("ORACLE_DB"))


def _check_hash(h):
    h = h.lower()
    if not (h.startswith("0x") and len(h) == 66 and all(c in HEX for c in h[2:])):
        raise HTTPException(400, "хеш має бути 0x + 64 шістнадцяткові символи")
    return h


@app.get("/health", summary="Перевірка, що API працює")
def health():
    return {"status": "ok", "time": time.time()}


@app.post("/ingest", status_code=201, summary="Шлюз пристроїв надсилає 10-секундне вікно ЕКГ")
def ingest(w: Window):
    if w.r_peaks and w.r_peaks[-1] >= len(w.samples):
        raise HTTPException(422, "r_peaks виходять за межі вікна")
    data = storage.canonical(w.model_dump(exclude_none=True))
    h = storage.put(data, device=w.device_id)
    con = _con()
    new = db.enqueue(con, h, w.device_id)
    return {"hash": h, "queued": new, "size": len(data)}


@app.get("/records", summary="Останні збережені записи")
def records(limit: int = 50):
    if not 1 <= limit <= 500:
        raise HTTPException(400, "limit від 1 до 500")
    return [{"hash": r[0], "device": r[1], "size": r[3], "created": r[4]} for r in storage.listing(limit)]


@app.get("/records/{h}", summary="Файл вікна ЕКГ (саме ці байти хешуються)")
def record(h: str):
    h = _check_hash(h)
    if not storage.exists(h):
        raise HTTPException(404, "запис не знайдено")
    return Response(storage.get(h), media_type="application/json")


@app.post("/hash", summary="SHA-256 завантаженого файлу (для перевірки цілісності)")
async def hash_file(file: UploadFile):
    data = await file.read()
    return {"hash": storage.sha256(data), "size": len(data)}


def _decision(row):
    d = dict(row)
    d["details"] = json.loads(d["details"]) if d["details"] else None
    return d


@app.get("/decisions", summary="Рішення моделі, починаючи з найновіших")
def decisions(limit: int = 50, alerts_only: bool = False):
    q = "select * from decisions" + (" where alert = 1" if alerts_only else "") + " order by created desc limit ?"
    return [_decision(r) for r in _con().execute(q, (limit,))]


@app.get("/decisions/{h}", summary="Рішення моделі для конкретного вікна: ймовірності та головні чинники")
def decision(h: str):
    h = _check_hash(h)
    row = _con().execute("select * from decisions where hash = ?", (h,)).fetchone()
    if row is None:
        raise HTTPException(404, "рішення для цього вікна ще немає")
    return _decision(row)


@app.get("/models", summary="Картка моделі: метрики, поріг, хеш файлу")
def models():
    res = json.loads((ROOT / "models" / "results.json").read_text(encoding="utf-8"))
    out = []
    for key, file in (("xgb", "xgb_v1.json"), ("cnn", "cnn_v1.pt")):
        m = res[key]
        out.append({"name": file, "version": res["hashes"][file], "threshold": m["threshold"],
                    "params": m["params"], "test": m["test"]})
    return out


@app.get("/oracle/status", summary="Стан сервісу-оракула: черга, останнє оброблення, помилки")
def oracle_status():
    con = _con()
    counts = {r[0]: r[1] for r in con.execute("select status, count(*) from jobs group by status")}
    st = db.get_status(con)
    hb = st.get("heartbeat", 0)
    return {"queue": counts, "alive": time.time() - hb < 30, "heartbeat": hb, **st}


@app.get("/oracle/log", summary="Журнал операцій оракула")
def oracle_log(limit: int = 100):
    return [dict(r) for r in _con().execute("select * from oplog order by id desc limit ?", (limit,))]


@app.exception_handler(ValueError)
async def value_error(_: Request, e: ValueError):
    return Response(json.dumps({"detail": str(e)}, ensure_ascii=False), status_code=400, media_type="application/json")
