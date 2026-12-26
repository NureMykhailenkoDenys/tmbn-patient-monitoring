"""Інференс для оракула: 10-секундне вікно ЕКГ + історія пристрою -> рішення по вікну.

Ознаки рахуються так само, як у ml/prepare.py. Нормування і локальний RR беруть лише минулі дані
пристрою (медіани попередніх скорочень, 10 попередніх RR). Виняток – rr_post і rr_pre_post: їм потрібен
наступний R-пік, тому скорочення оцінюється із затримкою в один удар, а останнє у вікні не оцінюється.
"""
import json
import sys
from pathlib import Path

import numpy as np
import xgboost as xgb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import AFTER, BEFORE, DOWN, FEATURES, REL, remove_baseline  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "models"
MIN_ABNORMAL = 2          # тривога, якщо у вікні щонайменше 2 аномальні скорочення
HIST = 2000               # скільки минулих значень ознак пам'ятати для медіан
SQI_MAX = 0.08            # поріг індексу якості: на чистих вікнах MIT-BIH максимум 0,044


def signal_quality(x):
    """Відношення високочастотної складової до розмаху сигналу: зростає при шумі й артефактах."""
    amp = np.percentile(x, 99.5) - np.percentile(x, 0.5)
    return float(np.std(np.diff(x)) / amp) if amp > 0 else float("inf")


class DeviceHistory:
    """Стан пристрою між вікнами: останній R-пік, попередні RR і минулі значення ознак."""

    def __init__(self, d=None):
        d = d or {}
        self.last_r = d.get("last_r")            # час останнього R-піку, с
        self.rr = d.get("rr", [])
        self.vals = d.get("vals", {c: [] for c in REL})

    def to_dict(self):
        return {"last_r": self.last_r, "rr": self.rr[-10:], "vals": {c: v[-HIST:] for c, v in self.vals.items()}}


class Detector:
    def __init__(self, name="xgb_v1.json"):
        res = json.loads((MOD / "results.json").read_text(encoding="utf-8"))
        self.model = xgb.XGBClassifier()
        self.model.load_model(MOD / name)
        self.threshold = float(res["xgb"]["threshold"])
        self.version = res["hashes"][name]
        self.name = name
        import shap
        self.explainer = shap.TreeExplainer(self.model)

    def beats(self, window, hist: DeviceHistory):
        fs = window["fs"]
        x = remove_baseline(np.asarray(window["samples"], dtype=np.float64))
        t0 = float(window["start_sec"])
        peaks = [int(p) for p in window["r_peaks"]]
        rows, times = [], []
        for k, p in enumerate(peaks):
            t = t0 + p / fs
            prev_t = t0 + peaks[k - 1] / fs if k > 0 else hist.last_r
            if k + 1 >= len(peaks) or prev_t is None:     # для останнього скорочення ще немає наступного R
                if prev_t is not None:
                    hist.rr.append(t - prev_t)
                hist.last_r = t
                continue
            s, e = p - BEFORE, p + AFTER
            pre, post = t - prev_t, (peaks[k + 1] - p) / fs
            if s < 0 or e > len(x) or not hist.rr:
                hist.rr.append(pre); hist.last_r = t
                continue
            w = x[s:e]
            local = float(np.mean(hist.rr[-10:]))
            f = {"rr_pre": pre, "rr_post": post, "rr_local": local, "rr_ratio": pre / local, "rr_pre_post": pre / post,
                 "r_amp": w[BEFORE], "w_min": w.min(), "w_max": w.max(),
                 "qrs_energy": float(np.sum(w[BEFORE - 18:BEFORE + 18] ** 2)),
                 "qrs_width": int(np.sum(np.abs(w[BEFORE - 36:BEFORE + 36]) > 0.3 * abs(w[BEFORE]))),
                 "t_area": float(np.sum(w[BEFORE + 36:])) / fs, "w_std": w.std()}
            for c in REL:
                past = hist.vals[c]
                med = float(np.median(past)) if past else 0.0
                f["rel_" + c] = f[c] / med if med else 1.0
                past.append(f[c])
            hist.rr.append(pre)
            hist.last_r = t
            rows.append(f); times.append(t)
        return rows, times

    def decide(self, window, hist: DeviceHistory):
        sqi = signal_quality(remove_baseline(np.asarray(window["samples"], dtype=np.float64)))
        if sqi > SQI_MAX:
            # зашумлене вікно не оцінюється моделлю і не змінює історію пристрою
            return {"alert": False, "rejected": "low_quality", "sqi": round(sqi, 4), "n_beats": 0, "n_abnormal": 0,
                    "score": 0, "probs": [], "factors": [], "model_version": self.version}
        rows, times = self.beats(window, hist)
        if not rows:
            return {"alert": False, "n_beats": 0, "n_abnormal": 0, "score": 0, "probs": [], "factors": []}
        X = np.array([[r[c] for c in FEATURES] for r in rows], dtype=np.float64)
        p = self.model.predict_proba(X)[:, 1]
        n_ab = int((p >= self.threshold).sum())
        i = int(np.argmax(p))
        sv = self.explainer.shap_values(X[i:i + 1])[0]
        order = np.argsort(-np.abs(sv))[:4]
        factors = [{"feature": FEATURES[j], "value": round(float(X[i, j]), 3), "shap": round(float(sv[j]), 3)}
                   for j in order]
        label = 2 if rows[i]["rel_qrs_width"] > 1.5 else 1   # V – широкий QRS, інакше S
        return {"alert": n_ab >= MIN_ABNORMAL, "sqi": round(sqi, 4), "n_beats": len(rows), "n_abnormal": n_ab,
                "score": int(round(float(p[i]) * 10000)), "label": label, "max_prob": float(p[i]),
                "probs": [round(float(v), 4) for v in p], "beat_times": [round(t, 3) for t in times],
                "factors": factors, "threshold": self.threshold, "model": self.name, "model_version": self.version}
