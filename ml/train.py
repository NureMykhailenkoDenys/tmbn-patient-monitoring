"""Навчання і порівняння моделей (ЛР 3). Запуск однією командою:  python ml/train.py

1. Базове правило, XGBoost і 1D-CNN оцінюються перехресною перевіркою GroupKFold на DS1
   (група – запис; у DS1 кожен запис належить іншому пацієнту), гіперпараметри обираються за середнім PR-AUC.
2. Поріг класифікації обирається за F1 на out-of-fold прогнозах DS1.
3. Тестова частина DS2 використовується один раз – для фінальних метрик.
Повторна оцінка вже збережених моделей на DS2 без навчання:  python ml/train.py --eval
Результати: models/*.json|*.pt, models/results.json, docs/figures/lr3/*.png
"""
import hashlib
import itertools
import json
import os
import random
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
import torch
import xgboost as xgb
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score, precision_recall_curve,
                             precision_score, recall_score, roc_auc_score, roc_curve)
from sklearn.model_selection import GroupKFold
from torch import nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import PATIENT  # noqa: E402
from models import (CNN_SIDE, ECGNet, FEATURES, predict_cnn, prep_waves, rule_predict, rule_score,  # noqa: E402
                    side_features)

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "models"
FIG = ROOT / "docs" / "figures" / "lr3"
SEED = 42
DEV = "cuda" if torch.cuda.is_available() else "cpu"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})


def seed_all(s=SEED):
    random.seed(s); np.random.seed(s); torch.manual_seed(s); torch.cuda.manual_seed_all(s)
    os.environ["PYTHONHASHSEED"] = str(s)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def metrics(y, p, thr, yhat=None):
    """yhat – готові рішення (для правила, де рішення задають умови, а не поріг оцінки)."""
    yhat = (p >= thr).astype(int) if yhat is None else yhat
    return {"precision": precision_score(y, yhat, zero_division=0), "recall": recall_score(y, yhat),
            "f1": f1_score(y, yhat), "pr_auc": average_precision_score(y, p), "roc_auc": roc_auc_score(y, p)}


def best_threshold(y, p):
    pr, rc, th = precision_recall_curve(y, p)
    f1 = 2 * pr * rc / (pr + rc + 1e-12)
    i = int(np.nanargmax(f1[:-1]))
    return float(th[i])


def bootstrap_ci(df_te, p, thr, yhat=None, n=1000):
    """95 % довірчі інтервали бутстрепом за пацієнтами (перевибірка записів, а не скорочень)."""
    rng = np.random.default_rng(SEED)
    recs = df_te["record"].unique()
    idx = {r: np.where(df_te["record"].to_numpy() == r)[0] for r in recs}
    y = df_te["label"].to_numpy()
    vals = {"f1": [], "pr_auc": [], "recall": [], "precision": []}
    for _ in range(n):
        s = np.concatenate([idx[r] for r in rng.choice(recs, len(recs))])
        if y[s].sum() == 0:
            continue
        m = metrics(y[s], p[s], thr, None if yhat is None else yhat[s])
        for k in vals:
            vals[k].append(m[k])
    return {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in vals.items()}


def train_cnn(wtr, str_, ytr, cfg, epochs, wva=None, sva=None, yva=None):
    seed_all()
    model = ECGNet(cfg["channels"], cfg["dropout"]).to(DEV)
    opt = torch.optim.Adam(model.parameters(), lr=cfg["lr"], weight_decay=1e-4)
    pos_w = torch.tensor((ytr == 0).sum() / max(1, ytr.sum()), device=DEV)
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_w)
    W, S, Y = (torch.from_numpy(x).to(DEV) for x in (wtr, str_, ytr.astype(np.float32)))
    g = torch.Generator(device="cpu").manual_seed(SEED)
    hist = {"train": [], "val": []}
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(W), generator=g).to(DEV)
        tot = 0.0
        for i in range(0, len(W), 512):
            b = perm[i:i + 512]
            opt.zero_grad()
            loss = loss_fn(model(W[b], S[b]), Y[b])
            loss.backward()
            opt.step()
            tot += loss.item() * len(b)
        hist["train"].append(tot / len(W))
        if wva is not None:
            model.eval()
            with torch.no_grad():
                lv = loss_fn(model(torch.from_numpy(wva).to(DEV), torch.from_numpy(sva).to(DEV)),
                             torch.from_numpy(yva.astype(np.float32)).to(DEV)).item()
            hist["val"].append(lv)
    return model, hist


def load_data():
    df = pd.read_csv(ROOT / "data" / "processed" / "beats.csv")
    waves = prep_waves(np.load(ROOT / "data" / "processed" / "waves.npy"))
    # перевірка на витік: жоден пацієнт (не лише запис) не трапляється в навчальній і тестовій частинах
    who = df.record.astype(str).map(lambda r: PATIENT.get(r, r))
    assert not set(who[df.split == "DS1"]) & set(who[df.split == "DS2"])
    return df, waves, side_features(df)


def rule_cv(dtr, ytr, folds):
    out = []
    for _, b in folds:
        d = dtr.iloc[b]
        out.append(metrics(ytr[b], rule_score(d), 0.5, rule_predict(d)))
    return out


def main():
    if "--eval" in sys.argv:
        return evaluate_saved()
    seed_all()
    MOD.mkdir(exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    df, waves, side = load_data()
    tr = (df.split == "DS1").to_numpy()
    te = ~tr
    dtr, dte = df[tr].reset_index(drop=True), df[te].reset_index(drop=True)
    ytr, yte = dtr.label.to_numpy(), dte.label.to_numpy()
    Xtr, Xte = dtr[FEATURES], dte[FEATURES]
    groups = dtr.record.to_numpy()
    folds = list(GroupKFold(n_splits=5).split(Xtr, ytr, groups))
    for a, b in folds:
        assert not set(groups[a]) & set(groups[b])
    res = {"seed": SEED, "device": DEV, "n_train": int(len(dtr)), "n_test": int(len(dte))}

    # ---------------- базове правило ----------------
    fold_rule = rule_cv(dtr, ytr, folds)
    t0 = time.perf_counter(); p_rule = rule_score(dte); t_rule = (time.perf_counter() - t0) / len(dte)
    m_rule = metrics(yte, p_rule, 0.5, rule_predict(dte))
    res["rule"] = {"cv": fold_rule, "test": m_rule, "threshold": 0.5, "infer_ms": t_rule * 1e3,
                   "train_s": 0.0, "size_bytes": 0, "ci": bootstrap_ci(dte, p_rule, 0.5, rule_predict(dte))}
    print("rule", {k: round(v, 3) for k, v in m_rule.items()})

    # ---------------- XGBoost: підбір гіперпараметрів ----------------
    grid = {"max_depth": [3, 5, 7], "learning_rate": [0.05, 0.1], "n_estimators": [200, 500]}
    spw = float((ytr == 0).sum() / ytr.sum())
    xgb_rows = []
    for md, lr, ne in itertools.product(*grid.values()):
        oof = np.zeros(len(dtr))
        aps = []
        for a, b in folds:
            m = xgb.XGBClassifier(max_depth=md, learning_rate=lr, n_estimators=ne, scale_pos_weight=spw,
                                  subsample=0.8, colsample_bytree=0.8, tree_method="hist", device=DEV,
                                  random_state=SEED, eval_metric="logloss")
            m.fit(Xtr.iloc[a], ytr[a])
            oof[b] = m.predict_proba(Xtr.iloc[b])[:, 1]
            aps.append(average_precision_score(ytr[b], oof[b]))
        xgb_rows.append({"max_depth": md, "learning_rate": lr, "n_estimators": ne,
                         "cv_pr_auc": float(np.mean(aps)), "cv_pr_auc_std": float(np.std(aps)), "oof": oof})
        print("xgb", md, lr, ne, round(np.mean(aps), 4))
    bx = max(xgb_rows, key=lambda r: r["cv_pr_auc"])
    thr_x = best_threshold(ytr, bx["oof"])
    fold_x = [metrics(ytr[b], bx["oof"][b], thr_x) for _, b in folds]
    cfg_x = {k: bx[k] for k in grid}
    t0 = time.perf_counter()
    mx = xgb.XGBClassifier(**cfg_x, scale_pos_weight=spw, subsample=0.8, colsample_bytree=0.8, tree_method="hist",
                           device=DEV, random_state=SEED, eval_metric="logloss")
    a, b = folds[0]
    mx_curve = xgb.XGBClassifier(**cfg_x, scale_pos_weight=spw, subsample=0.8, colsample_bytree=0.8,
                                 tree_method="hist", device=DEV, random_state=SEED, eval_metric="logloss")
    mx_curve.fit(Xtr.iloc[a], ytr[a], eval_set=[(Xtr.iloc[a], ytr[a]), (Xtr.iloc[b], ytr[b])], verbose=False)
    xgb_curve = mx_curve.evals_result()
    mx.fit(Xtr, ytr)
    t_train_x = time.perf_counter() - t0
    mx.set_params(device="cpu")
    t0 = time.perf_counter(); p_x = mx.predict_proba(Xte)[:, 1]; t_x = (time.perf_counter() - t0) / len(dte)
    mx.save_model(MOD / "xgb_v1.json")
    m_x = metrics(yte, p_x, thr_x)
    res["xgb"] = {"cv": fold_x, "test": m_x, "threshold": thr_x, "params": cfg_x, "infer_ms": t_x * 1e3,
                  "train_s": t_train_x, "size_bytes": (MOD / "xgb_v1.json").stat().st_size,
                  "grid": [{k: v for k, v in r.items() if k != "oof"} for r in xgb_rows],
                  "ci": bootstrap_ci(dte, p_x, thr_x)}
    print("xgb test", {k: round(v, 3) for k, v in m_x.items()}, "thr", round(thr_x, 3))

    # ---------------- 1D-CNN: підбір гіперпараметрів ----------------
    wtr, wte, s_tr, s_te = waves[tr], waves[te], side[tr], side[te]
    cnn_grid = {"channels": [16, 32], "dropout": [0.2, 0.4], "lr": [1e-3, 3e-3]}
    folds3 = list(GroupKFold(n_splits=3).split(wtr, ytr, groups))
    EPOCHS = 12
    cnn_rows = []
    for ch, dr, lr in itertools.product(*cnn_grid.values()):
        cfg = {"channels": ch, "dropout": dr, "lr": lr}
        oof = np.zeros(len(dtr))
        aps, curves = [], []
        for a, b in folds3:
            m, h = train_cnn(wtr[a], s_tr[a], ytr[a], cfg, EPOCHS, wtr[b], s_tr[b], ytr[b])
            oof[b] = predict_cnn(m, wtr[b], s_tr[b], DEV)
            aps.append(average_precision_score(ytr[b], oof[b]))
            curves.append(h)
        cnn_rows.append({**cfg, "cv_pr_auc": float(np.mean(aps)), "cv_pr_auc_std": float(np.std(aps)),
                         "oof": oof, "curve": curves[0]})
        print("cnn", cfg, round(np.mean(aps), 4))
    bc = max(cnn_rows, key=lambda r: r["cv_pr_auc"])
    cfg_c = {k: bc[k] for k in cnn_grid}
    thr_c = best_threshold(ytr, bc["oof"])
    fold_c = [metrics(ytr[b], bc["oof"][b], thr_c) for _, b in folds3]
    t0 = time.perf_counter()
    mc, _ = train_cnn(wtr, s_tr, ytr, cfg_c, EPOCHS)
    t_train_c = time.perf_counter() - t0
    mc = mc.cpu()
    torch.save({"state": mc.state_dict(), "cfg": cfg_c, "side": CNN_SIDE}, MOD / "cnn_v1.pt")
    t0 = time.perf_counter(); p_c = predict_cnn(mc, wte, s_te, "cpu"); t_c = (time.perf_counter() - t0) / len(dte)
    m_c = metrics(yte, p_c, thr_c)
    res["cnn"] = {"cv": fold_c, "test": m_c, "threshold": thr_c, "params": cfg_c, "infer_ms": t_c * 1e3,
                  "train_s": t_train_c, "size_bytes": (MOD / "cnn_v1.pt").stat().st_size, "epochs": EPOCHS,
                  "grid": [{k: v for k, v in r.items() if k not in ("oof", "curve")} for r in cnn_rows],
                  "ci": bootstrap_ci(dte, p_c, thr_c)}
    print("cnn test", {k: round(v, 3) for k, v in m_c.items()}, "thr", round(thr_c, 3))

    # ---------------- версії моделей ----------------
    for name in ("xgb_v1.json", "cnn_v1.pt"):
        res.setdefault("hashes", {})[name] = "0x" + hashlib.sha256((MOD / name).read_bytes()).hexdigest()

    learning_curves(xgb_curve, bc["curve"], EPOCHS)
    analyse(res, dte, Xte, yte, mx, p_rule, p_x, p_c)


def evaluate_saved():
    """Перераховує метрики DS2 і рисунки для файлів models/xgb_v1.json і models/cnn_v1.pt.
    Перехресна перевірка, пороги і час навчання беруться з results.json; файли моделей не змінюються."""
    seed_all()
    res = json.loads((MOD / "results.json").read_text(encoding="utf-8"))
    for name, h in res["hashes"].items():
        assert "0x" + hashlib.sha256((MOD / name).read_bytes()).hexdigest() == h, f"{name} не той файл"
    df, waves, side = load_data()
    tr = (df.split == "DS1").to_numpy()
    dtr, dte = df[tr].reset_index(drop=True), df[~tr].reset_index(drop=True)
    ytr, yte, Xte = dtr.label.to_numpy(), dte.label.to_numpy(), dte[FEATURES]
    res["n_train"], res["n_test"] = int(len(dtr)), int(len(dte))
    folds = list(GroupKFold(n_splits=5).split(dtr[FEATURES], ytr, dtr.record.to_numpy()))
    mx = xgb.XGBClassifier()
    mx.load_model(MOD / "xgb_v1.json")
    ck = torch.load(MOD / "cnn_v1.pt", weights_only=False)
    mc = ECGNet(ck["cfg"]["channels"], ck["cfg"]["dropout"])
    mc.load_state_dict(ck["state"])
    p = {"rule": rule_score(dte), "xgb": mx.predict_proba(Xte)[:, 1], "cnn": predict_cnn(mc, waves[~tr], side[~tr], "cpu")}
    res["rule"]["cv"] = rule_cv(dtr, ytr, folds)
    for k in p:
        yhat = rule_predict(dte) if k == "rule" else None
        res[k]["test"] = metrics(yte, p[k], res[k]["threshold"], yhat)
        res[k]["ci"] = bootstrap_ci(dte, p[k], res[k]["threshold"], yhat)
        print(k, {m: round(v, 3) for m, v in res[k]["test"].items()})
    analyse(res, dte, Xte, yte, mx, p["rule"], p["xgb"], p["cnn"])


def learning_curves(xgb_curve, cnn_curve, epochs):
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    ax[0].plot(xgb_curve["validation_0"]["logloss"], "k-", label="навчальна частина фолду")
    ax[0].plot(xgb_curve["validation_1"]["logloss"], "k--", label="валідаційні пацієнти")
    ax[0].set_xlabel("Кількість дерев"); ax[0].set_ylabel("Log loss"); ax[0].set_title("XGBoost"); ax[0].legend()
    ax[1].plot(range(1, epochs + 1), cnn_curve["train"], "k-o", ms=3, label="навчальна частина фолду")
    ax[1].plot(range(1, epochs + 1), cnn_curve["val"], "k--s", ms=3, label="валідаційні пацієнти")
    ax[1].set_xlabel("Епоха"); ax[1].set_ylabel("Зважена BCE"); ax[1].set_title("1D-CNN"); ax[1].legend()
    plt.tight_layout(); plt.savefig(FIG / "01_learning_curves.png", dpi=150); plt.close()


def analyse(res, dte, Xte, yte, mx, p_rule, p_x, p_c):
    """Розбір помилок на DS2, results.json і рисунки 02–09."""
    thr_x, thr_c = res["xgb"]["threshold"], res["cnn"]["threshold"]
    fold_rule, fold_x, fold_c = (res[k]["cv"] for k in ("rule", "xgb", "cnn"))
    m_x, m_c = res["xgb"]["test"], res["cnn"]["test"]
    # ---------------- аналіз за класами і вікнами ----------------
    preds = {"rule": (rule_predict(dte), p_rule), "xgb": ((p_x >= thr_x).astype(int), p_x),
             "cnn": ((p_c >= thr_c).astype(int), p_c)}
    res["per_class_recall"] = {k: {c: float(v[0][(dte.aami == c).to_numpy()].mean()) for c in "SVF"}
                               for k, v in preds.items()}
    res["fpr"] = {k: float(v[0][yte == 0].mean()) for k, v in preds.items()}
    dte["win"] = (dte.t_sec // 10).astype(int)
    win = {}
    for k, (yh, _) in preds.items():
        g = dte.assign(pred=yh).groupby(["record", "win"]).agg(true=("label", "sum"), pred=("pred", "sum"))
        yt, yp = (g.true >= 2).astype(int), (g.pred >= 2).astype(int)
        win[k] = {"precision": precision_score(yt, yp), "recall": recall_score(yt, yp), "f1": f1_score(yt, yp),
                  "n_windows": int(len(g)), "n_positive": int(yt.sum())}
    res["window"] = win
    per_rec = {}
    for k, (yh, _) in preds.items():
        per_rec[k] = {str(r): float(f1_score(dte.label[dte.record == r], yh[(dte.record == r).to_numpy()], zero_division=0))
                      for r in sorted(dte.record.unique(), key=str)}
    res["per_record_f1"] = per_rec

    # ---------------- SHAP для XGBoost ----------------
    expl = shap.TreeExplainer(mx)
    sample = Xte.sample(3000, random_state=SEED)
    sv = expl.shap_values(sample)
    imp = pd.Series(np.abs(sv).mean(0), index=FEATURES).sort_values(ascending=False)
    res["shap_importance"] = imp.round(4).to_dict()
    json.dump(res, open(MOD / "results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2,
              default=lambda o: float(o) if isinstance(o, np.floating) else str(o))

    # ================== рисунки ==================
    names = {"rule": "Базове правило", "xgb": "XGBoost", "cnn": "1D-CNN"}
    # 2. матриці помилок
    fig, ax = plt.subplots(1, 3, figsize=(11, 3.4))
    for i, (k, (yh, _)) in enumerate(preds.items()):
        cm = confusion_matrix(yte, yh)
        ax[i].imshow(cm, cmap="Greys")
        for (a_, b_), v in np.ndenumerate(cm):
            ax[i].text(b_, a_, f"{v}", ha="center", va="center", color="white" if v > cm.max() / 2 else "black")
        ax[i].set_xticks([0, 1], ["норма", "аномалія"]); ax[i].set_yticks([0, 1], ["норма", "аномалія"])
        ax[i].set_xlabel("Прогноз"); ax[i].set_ylabel("Факт"); ax[i].set_title(names[k])
    plt.tight_layout(); plt.savefig(FIG / "02_confusion.png", dpi=150); plt.close()
    # 3-4. ROC і PR
    styles = {"rule": ":", "xgb": "--", "cnn": "-"}
    plt.figure(figsize=(5.4, 4.4))
    for k, (_, p) in preds.items():
        fpr, tpr, _ = roc_curve(yte, p)
        plt.plot(fpr, tpr, "k" + styles[k], label=f"{names[k]} (AUC {roc_auc_score(yte, p):.3f})")
    plt.plot([0, 1], [0, 1], color="0.7", lw=0.8)
    plt.xlabel("Частка хибних тривог (FPR)"); plt.ylabel("Чутливість (TPR)"); plt.title("ROC-криві на DS2"); plt.legend()
    plt.tight_layout(); plt.savefig(FIG / "03_roc.png", dpi=150); plt.close()
    plt.figure(figsize=(5.4, 4.4))
    for k, (_, p) in preds.items():
        pr, rc, _ = precision_recall_curve(yte, p)
        plt.plot(rc, pr, "k" + styles[k], label=f"{names[k]} (AP {average_precision_score(yte, p):.3f})")
    plt.axhline(yte.mean(), color="0.7", lw=0.8)
    plt.xlabel("Recall"); plt.ylabel("Precision"); plt.title("PR-криві на DS2"); plt.legend()
    plt.tight_layout(); plt.savefig(FIG / "04_pr.png", dpi=150); plt.close()
    # 5. SHAP
    plt.figure(figsize=(6.5, 4.6))
    top = imp.head(12)[::-1]
    plt.barh(top.index, top.values, color="0.4")
    plt.xlabel("Середнє |SHAP| (внесок у логарифм шансів)"); plt.title("Важливість ознак XGBoost (SHAP, DS2)")
    plt.tight_layout(); plt.savefig(FIG / "05_shap.png", dpi=150); plt.close()
    # 6. порівняння моделей з розкидом по фолдах
    fig, ax = plt.subplots(figsize=(7, 3.8))
    cvs = {"rule": fold_rule, "xgb": fold_x, "cnn": fold_c}
    x = np.arange(2)
    for i, k in enumerate(cvs):
        vals = [[f[m] for f in cvs[k]] for m in ("f1", "pr_auc")]
        ax.bar(x + (i - 1) * 0.27, [np.mean(v) for v in vals], 0.27, yerr=[np.std(v) for v in vals], capsize=4,
               color=["0.85", "0.55", "0.25"][i], edgecolor="k", label=names[k])
    ax.set_xticks(x, ["F1", "PR-AUC"]); ax.set_ylim(0, 1); ax.set_ylabel("Значення на валідаційних фолдах DS1")
    ax.set_title("Порівняння моделей: середнє ± стандартне відхилення по фолдах"); ax.legend()
    plt.tight_layout(); plt.savefig(FIG / "06_compare.png", dpi=150); plt.close()
    # 7. вплив гіперпараметра
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    g = pd.DataFrame(res["xgb"]["grid"])
    for (lr, ne), sub in g.groupby(["learning_rate", "n_estimators"]):
        ax[0].errorbar(sub.max_depth, sub.cv_pr_auc, yerr=sub.cv_pr_auc_std, capsize=3, marker="o",
                       label=f"lr={lr}, дерев={ne}")
    ax[0].set_xlabel("max_depth"); ax[0].set_ylabel("PR-AUC (GroupKFold, DS1)"); ax[0].set_title("XGBoost"); ax[0].legend(fontsize=8)
    gc = pd.DataFrame(res["cnn"]["grid"])
    for (ch, dr), sub in gc.groupby(["channels", "dropout"]):
        ax[1].errorbar(sub.lr, sub.cv_pr_auc, yerr=sub.cv_pr_auc_std, capsize=3, marker="s", label=f"канали={ch}, dropout={dr}")
    ax[1].set_xscale("log"); ax[1].set_xlabel("Швидкість навчання"); ax[1].set_ylabel("PR-AUC"); ax[1].set_title("1D-CNN"); ax[1].legend(fontsize=8)
    plt.tight_layout(); plt.savefig(FIG / "07_hyperparams.png", dpi=150); plt.close()
    # 8. помилки за пацієнтами
    recs = list(per_rec["cnn"].keys())  # номери записів як рядки
    xx = np.arange(len(recs))
    plt.figure(figsize=(11, 3.6))
    for i, k in enumerate(preds):
        plt.bar(xx + (i - 1) * 0.27, [per_rec[k][r] for r in recs], 0.27, color=["0.85", "0.55", "0.25"][i], edgecolor="k", lw=0.4, label=names[k])
    plt.xticks(xx, recs, rotation=90); plt.ylabel("F1 аномального класу"); plt.xlabel("Запис DS2")
    plt.title("Якість на окремих пацієнтах DS2"); plt.legend(ncol=3)
    plt.tight_layout(); plt.savefig(FIG / "08_per_record.png", dpi=150); plt.close()
    # 9. помилки за класами AAMI і за передчасністю
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    cls = ["S", "V", "F"]
    for i, k in enumerate(preds):
        ax[0].bar(np.arange(3) + (i - 1) * 0.27, [res["per_class_recall"][k][c] for c in cls], 0.27,
                  color=["0.85", "0.55", "0.25"][i], edgecolor="k", label=names[k])
    ax[0].set_xticks(range(3), [f"{c} (n={int((dte.aami == c).sum())})" for c in cls]); ax[0].set_ylabel("Recall")
    ax[0].set_title("Чутливість за класами аномалій"); ax[0].legend()
    bins = pd.cut(dte.rr_ratio, [0, 0.7, 0.85, 0.95, 1.05, 1.2, 10])
    best = "cnn" if m_c["f1"] >= m_x["f1"] else "xgb"
    yh = preds[best][0]
    fp = pd.Series((yh == 1) & (yte == 0)).groupby(bins.to_numpy()).mean()
    fn = pd.Series((yh == 0) & (yte == 1)).groupby(bins.to_numpy()).sum() / pd.Series(yte == 1).groupby(bins.to_numpy()).sum()
    ax[1].plot(range(len(fp)), fp.values * 100, "k-o", label="хибні тривоги серед норми, %")
    ax[1].plot(range(len(fn)), fn.values * 100, "k--s", label="пропущені серед аномалій, %")
    ax[1].set_xticks(range(len(fp)), [str(i) for i in fp.index], rotation=20, fontsize=8)
    ax[1].set_xlabel("Відношення RR до локального середнього"); ax[1].set_ylabel("%")
    ax[1].set_title(f"Помилки {names[best]} залежно від передчасності"); ax[1].legend()
    plt.tight_layout(); plt.savefig(FIG / "09_errors.png", dpi=150); plt.close()
    print("готово, найкраща модель:", best)


if __name__ == "__main__":
    main()
