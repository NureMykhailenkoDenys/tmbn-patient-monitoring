"""Нарізка записів MIT-BIH на 10-секундні вікна у форматі, який шлюз пристроїв надсилає в API."""
from pathlib import Path

import numpy as np
import wfdb

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "mitdb"
FS = 360
DUR = 10


def window(record: str, start_sec: float, device_id: str = "ECG-PATCH-0001") -> dict:
    s = int(start_sec * FS)
    sig, f = wfdb.rdsamp(str(RAW / record), sampfrom=s, sampto=s + DUR * FS)
    lead = f["sig_name"].index("MLII")
    return {
        "device_id": device_id,
        "record": record,          # у реальній системі поля record немає – лише пристрій
        "start_sec": start_sec,
        "fs": FS,
        "unit": "mV",
        "lead": "MLII",
        "samples": np.round(sig[:, lead], 3).tolist(),
    }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    from api.storage import canonical
    out = ROOT / "data" / "samples"
    out.mkdir(parents=True, exist_ok=True)
    for rec, t in [("208", 0), ("208", 60), ("100", 0), ("119", 30), ("233", 120)]:
        p = out / f"window_{rec}_{t}.json"
        p.write_bytes(canonical(window(rec, t)))
        print(p.name, p.stat().st_size, "байт")
