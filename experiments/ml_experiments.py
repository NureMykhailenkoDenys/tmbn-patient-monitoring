"""ЛР 4: експерименти з моделлю.  Запуск: python experiments/ml_experiments.py

E5  порівняння моделей з базовим методом: парний бутстреп за пацієнтами, тест Мак-Немара
E6  стійкість: гаусів шум 0,02 / 0,05 / 0,1 / 0,2 мВ, по 5 повторів з різним зерном
E7  залежність якості від обсягу навчальних даних: 25 / 50 / 75 / 100 % пацієнтів DS1, по 5 повторів (різні набори пацієнтів і зерно моделі)
Сирі результати: experiments/results/ml.json; рисунки: docs/figures/lr4/
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
import xgboost as xgb
from scipy.stats import chi2
from sklearn.metrics import average_precision_score, f1_score

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
import prepare  # noqa: E402
from models import ECGNet, FEATURES, predict_cnn, prep_waves, rule_predict, side_features  # noqa: E402

OUT = ROOT / "experiments" / "results"
FIG = ROOT / "docs" / "figures" / "lr4"
OUT.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
RES = json.loads((ROOT / "models" / "results.json").read_text(encoding="utf-8"))
SEED = 42


def load_models():
    mx = xgb.XGBClassifier()
    mx.load_model(ROOT / "models" / "xgb_v1.json")
    ck = torch.load(ROOT / "models" / "cnn_v1.pt", weights_only=False)
    mc = ECGNet(ck["cfg"]["channels"], ck["cfg"]["dropout"])
    mc.load_state_dict(ck["state"])
    return mx, mc


def predict_all(df, waves, mx, mc):
    p_x = mx.predict_proba(df[FEATURES])[:, 1]
    p_c = predict_cnn(mc, prep_waves(waves), side_features(df), "cpu")
    return {"rule": rule_predict(df), "xgb": (p_x >= RES["xgb"]["threshold"]).astype(int),
            "cnn": (p_c >= RES["cnn"]["threshold"]).astype(int)}, {"xgb": p_x, "cnn": p_c}


def extract(recs, split, noise=0.0, seed=0):
    """Повторне виділення скорочень з доданим шумом до сирого сигналу (до фільтрації)."""
    rng = np.random.default_rng(seed)
    orig = prepare.load_record

    def noisy(rec):
        x, ann, age, sex = orig(rec)
        return x + rng.normal(0, noise, len(x)) if noise else x, ann, age, sex

    prepare.load_record = noisy
    try:
        rows, waves = [], []
        for rec in recs:
            r_, w_ = prepare.beats_of(rec, split)
            rows += r_
            waves += w_
    finally:
        prepare.load_record = orig
    df = pd.DataFrame(rows)
    g = df.groupby("record")
    for c in prepare.REL:
        med = g[c].transform(lambda s: s.expanding().median().shift(1))
        df["rel_" + c] = (df[c] / med.replace(0, np.nan)).fillna(1.0)
    return df, np.stack(waves)


def noise_run(args):
    lvl, seed = args
    torch.set_num_threads(2)
    d, w = extract(prepare.DS2, "DS2", lvl, seed)
    p, _ = predict_all(d, w, *load_models())
    return lvl, seed, {k: float(f1_score(d.label, p[k])) for k in p}


def patient_bootstrap(df, preds, pairs, n=2000):
    rng = np.random.default_rng(SEED)
    recs = df.record.unique()
    idx = {r: np.where(df.record.to_numpy() == r)[0] for r in recs}
    y = df.label.to_numpy()
    out = {}
    for a, b in pairs:
        d = []
        for _ in range(n):
            s = np.concatenate([idx[r] for r in rng.choice(recs, len(recs))])
            d.append(f1_score(y[s], preds[a][s]) - f1_score(y[s], preds[b][s]))
        d = np.array(d)
        out[f"{a}-{b}"] = {"diff": float(f1_score(y, preds[a]) - f1_score(y, preds[b])), "mean": float(d.mean()), "ci": [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))],
                           "p_two_sided": float(2 * min((d <= 0).mean(), (d >= 0).mean()))}
    return out


def mcnemar(y, a, b):
    ca, cb = a == y, b == y
    n01, n10 = int((ca & ~cb).sum()), int((~ca & cb).sum())
    stat = (abs(n01 - n10) - 1) ** 2 / max(1, n01 + n10)
    return {"a_right_b_wrong": n01, "a_wrong_b_right": n10, "chi2": float(stat), "p": float(chi2.sf(stat, 1))}


def main():
    mx, mc = load_models()
    df = pd.read_csv(ROOT / "data" / "processed" / "beats.csv")
    waves = np.load(ROOT / "data" / "processed" / "waves.npy")
    te = (df.split == "DS2").to_numpy()
    dte, wte = df[te].reset_index(drop=True), waves[te]
    preds, probs = predict_all(dte, wte, mx, mc)
    y = dte.label.to_numpy()
    res = {}

    # ---------------- E5 ----------------
    res["E5"] = {"bootstrap_f1_diff": patient_bootstrap(dte, preds, [("xgb", "rule"), ("cnn", "rule"), ("xgb", "cnn")]),
                 "mcnemar": {k: mcnemar(y, preds[a], preds[b]) for k, (a, b) in
                             {"xgb-rule": ("xgb", "rule"), "cnn-rule": ("cnn", "rule"), "xgb-cnn": ("xgb", "cnn")}.items()},
                 "agreement_xgb_cnn": float((preds["xgb"] == preds["cnn"]).mean())}
    # комбінація: правило для S-подібних (передчасних) скорочень, модель для решти
    comb = np.where(dte.rr_ratio < 0.85, preds["rule"], preds["xgb"])
    res["E5"]["combined_f1"] = float(f1_score(y, comb))
    print("E5", json.dumps(res["E5"], indent=1)[:900])

    # ---------------- E6 ----------------
    levels = [0.0, 0.02, 0.05, 0.1, 0.2]
    e6 = {k: {str(l): [] for l in levels} for k in ("rule", "xgb", "cnn")}
    for k in e6:
        e6[k]["0.0"].append(float(f1_score(y, preds[k])))
    with ProcessPoolExecutor(4) as pool:   # рівні шуму незалежні, тому рахуються паралельно
        for lvl, seed, f in pool.map(noise_run, [(l, s) for l in levels[1:] for s in range(5)]):
            for k in e6:
                e6[k][str(lvl)].append(f[k])
            print("E6", lvl, seed, {k: round(v, 3) for k, v in f.items()}, flush=True)
    res["E6"] = e6

    # ---------------- E7 ----------------
    dtr = df[df.split == "DS1"].reset_index(drop=True)
    recs = np.array(prepare.DS1)
    params = RES["xgb"]["params"]
    spw = float((dtr.label == 0).sum() / dtr.label.sum())
    e7 = {"f1": {}, "pr_auc": {}}
    for frac in (0.25, 0.5, 0.75, 1.0):
        e7["f1"][str(frac)], e7["pr_auc"][str(frac)] = [], []
        for rep in range(5):      # при 100 % набір пацієнтів той самий, змінюється лише зерно моделі
            rng = np.random.default_rng(100 + rep)
            sel = rng.choice(recs, max(2, int(round(frac * len(recs)))), replace=False)
            sub = dtr[dtr.record.astype(str).isin(sel)]
            m = xgb.XGBClassifier(**params, scale_pos_weight=spw, subsample=0.8, colsample_bytree=0.8,
                                  tree_method="hist", random_state=SEED + rep)
            m.fit(sub[FEATURES], sub.label)
            p = m.predict_proba(dte[FEATURES])[:, 1]
            e7["f1"][str(frac)].append(float(f1_score(y, p >= RES["xgb"]["threshold"])))
            e7["pr_auc"][str(frac)].append(float(average_precision_score(y, p)))
            print("E7", frac, rep, round(e7["pr_auc"][str(frac)][-1], 3))
    res["E7"] = e7
    json.dump(res, open(OUT / "ml.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)

    # ---------------- рисунки ----------------
    names = {"rule": "Базове правило", "xgb": "XGBoost", "cnn": "1D-CNN"}
    st = {"rule": ":o", "xgb": "--s", "cnn": "-^"}
    plt.figure(figsize=(6.4, 4.2))
    for k in e6:
        m_ = [np.mean(e6[k][str(l)]) for l in levels]
        s_ = [np.std(e6[k][str(l)]) for l in levels]
        plt.errorbar(levels, m_, yerr=s_, fmt="k" + st[k], capsize=3, label=names[k])
    plt.xlabel("СКВ доданого гаусового шуму, мВ"); plt.ylabel("F1 аномального класу (DS2)")
    plt.title("Стійкість до шуму (5 повторів на рівень)"); plt.legend(); plt.grid(alpha=.3)
    plt.tight_layout(); plt.savefig(FIG / "e6_noise.png", dpi=150); plt.close()
    fr = [0.25, 0.5, 0.75, 1.0]
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    for i, key in enumerate(("pr_auc", "f1")):
        m_ = [np.mean(e7[key][str(f)]) for f in fr]
        s_ = [np.std(e7[key][str(f)]) for f in fr]
        ax[i].errorbar([f * 22 for f in fr], m_, yerr=s_, fmt="k-o", capsize=3)
        ax[i].set_xlabel("Кількість пацієнтів DS1 у навчанні"); ax[i].set_ylabel("PR-AUC" if key == "pr_auc" else "F1")
        ax[i].grid(alpha=.3)
    ax[0].set_title("Ранжування (PR-AUC) на DS2"); ax[1].set_title("F1 на DS2 при фіксованому порозі")
    plt.tight_layout(); plt.savefig(FIG / "e7_train_size.png", dpi=150); plt.close()
    bs = res["E5"]["bootstrap_f1_diff"]
    plt.figure(figsize=(6.4, 3.2))
    keys = list(bs)
    for i, k in enumerate(keys):
        lo, hi = bs[k]["ci"]
        plt.plot([lo, hi], [i, i], "k-", lw=2); plt.plot(bs[k]["diff"], i, "ks")
    plt.axvline(0, color="0.5", ls="--")
    plt.yticks(range(len(keys)), ["XGBoost − правило", "1D-CNN − правило", "XGBoost − 1D-CNN"])
    plt.xlabel("Різниця F1, 95 % ДІ (бутстреп за пацієнтами)"); plt.title("Значущість різниці між методами")
    plt.tight_layout(); plt.savefig(FIG / "e5_significance.png", dpi=150); plt.close()
    print("готово")


if __name__ == "__main__":
    main()
