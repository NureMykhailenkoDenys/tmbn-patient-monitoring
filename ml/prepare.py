"""Підготовка даних MIT-BIH: виділення серцевих скорочень, ознаки, розбиття за пацієнтами.

Запуск:  python ml/prepare.py
Результат: data/processed/beats.csv (ознаки + мітки) і data/processed/waves.npy (форма скорочень).
Скрипт детермінований: однакові вхідні файли завжди дають однаковий результат.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import wfdb
from scipy.signal import medfilt

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "mitdb"
OUT = ROOT / "data" / "processed"

FS = 360
BEFORE, AFTER = 90, 144          # 0,25 с до та 0,40 с після R-зубця
DOWN = 2                          # проріджування форми до 180 Гц

# Розбиття de Chazal et al. (2004) за записами: DS1 – навчання, DS2 – тест.
# Записи 102, 104, 107, 217 містять ритм кардіостимулятора і за AAMI EC57 виключаються.
# Записи 201 і 202 зроблено з однієї плівки одного пацієнта (див. коментар у 202.hea), а в оригінальному
# розбитті вони в різних частинах. Щоб пацієнт з навчання не потрапив у тест, 202 вилучено з DS2.
DS1 = ["101", "106", "108", "109", "112", "114", "115", "116", "118", "119", "122",
       "124", "201", "203", "205", "207", "208", "209", "215", "220", "223", "230"]
DS2 = ["100", "103", "105", "111", "113", "117", "121", "123", "200", "210",
       "212", "213", "214", "219", "221", "222", "228", "231", "232", "233", "234"]
# Єдиний пацієнт бази з двома записами; решта записів – різні люди
PATIENT = {"201": "P201-202", "202": "P201-202"}

# Групування анотацій MIT-BIH у класи AAMI EC57
AAMI = {**{s: "N" for s in "NLRej"}, **{s: "S" for s in "aAJS"},
        **{s: "V" for s in "VE"}, "F": "F"}

REL = ["rr_pre", "rr_post", "r_amp", "w_min", "w_max", "qrs_energy", "qrs_width", "t_area", "w_std"]
FEATURES = ["rr_pre", "rr_post", "rr_local", "rr_ratio", "rr_pre_post", "r_amp", "w_min", "w_max",
            "qrs_energy", "qrs_width", "t_area", "w_std"] + ["rel_" + c for c in REL]


def remove_baseline(x):
    """Дрейф ізолінії: два медіанні фільтри 200 мс і 600 мс (de Chazal, 2004)."""
    base = medfilt(medfilt(x, 71), 215)
    return x - base


def load_record(rec):
    sig, fields = wfdb.rdsamp(str(RAW / rec))
    lead = fields["sig_name"].index("MLII")
    x = remove_baseline(sig[:, lead].astype(np.float64))
    ann = wfdb.rdann(str(RAW / rec), "atr")
    age, sex = fields["comments"][0].split()[:2]
    return x, ann, int(age) if age.isdigit() else None, sex


def beats_of(rec, split):
    x, ann, age, sex = load_record(rec)
    # беремо лише анотації скорочень (не ритму й не шуму)
    idx = [i for i, s in enumerate(ann.symbol) if s in AAMI or s in "/fQ"]
    r = np.array([ann.sample[i] for i in idx])
    sym = [ann.symbol[i] for i in idx]
    rr = np.diff(r) / FS
    rows, waves = [], []
    for k in range(1, len(r) - 1):
        cls = AAMI.get(sym[k])
        if cls is None:                       # клас Q (невизначені) не використовуємо
            continue
        s, e = r[k] - BEFORE, r[k] + AFTER
        if s < 0 or e > len(x):
            continue
        w = x[s:e]
        pre, post = rr[k - 1], rr[k]
        # локальний середній RR за 10 попередніх інтервалів: лише минуле, без "погляду в майбутнє"
        local = rr[max(0, k - 10):k].mean()
        rows.append({
            "record": rec, "split": split, "sample": int(r[k]), "t_sec": r[k] / FS,
            "age": age, "sex": sex, "symbol": sym[k], "aami": cls,
            "label": int(cls != "N"),
            "rr_pre": pre, "rr_post": post, "rr_local": local,
            "rr_ratio": pre / local, "rr_pre_post": pre / post,
            "r_amp": w[BEFORE], "w_min": w.min(), "w_max": w.max(),
            "qrs_energy": float(np.sum(w[BEFORE - 18:BEFORE + 18] ** 2)),
            "qrs_width": int(np.sum(np.abs(w[BEFORE - 36:BEFORE + 36]) > 0.3 * abs(w[BEFORE]))),
            "t_area": float(np.sum(w[BEFORE + 36:])) / FS,
            "w_std": w.std(),
        })
        waves.append(w[::DOWN].astype(np.float32))
    return rows, waves


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, waves = [], []
    for split, recs in (("DS1", DS1), ("DS2", DS2)):
        for rec in recs:
            r, w = beats_of(rec, split)
            rows += r
            waves += w
            print(f"{rec} {split}: {len(r)} скорочень")
    df = pd.DataFrame(rows)
    # Нормування відносно медіани попередніх скорочень того самого пацієнта.
    # Використовується тільки минуле (shift(1)), тому ознака доступна в реальному часі.
    g = df.groupby("record")
    for c in REL:
        med = g[c].transform(lambda s: s.expanding().median().shift(1))
        df["rel_" + c] = (df[c] / med.replace(0, np.nan)).fillna(1.0)
    df.to_csv(OUT / "beats.csv", index=False)
    np.save(OUT / "waves.npy", np.stack(waves))
    assert not {PATIENT.get(r, r) for r in DS1} & {PATIENT.get(r, r) for r in DS2}, "пацієнт у двох частинах"
    print(f"Усього {len(df)} скорочень, аномальних {df.label.sum()} ({df.label.mean():.1%})")


if __name__ == "__main__":
    main()
