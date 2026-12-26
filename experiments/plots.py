"""Рисунки ЛР 4 із сирих результатів experiments/results/*.json.  Запуск: python experiments/plots.py"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "experiments" / "results"
FIG = ROOT / "docs" / "figures" / "lr4"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
J = lambda n: json.loads((RES / n).read_text(encoding="utf-8"))
OPS = ["storeRecord", "raiseAlert", "acknowledge", "resolve"]
ETH_USD = 3000
summary = {}

# 1. затримка підтвердження
loc, sep = J("latency_localhost.json"), J("latency_sepolia.json")
fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
ax[0].boxplot([np.array(loc[o]["latency_s"]) * 1000 for o in OPS], tick_labels=OPS)
ax[0].set_ylabel("Затримка, мс"); ax[0].set_title(f"Локальна мережа Hardhat (n = {len(loc['raiseAlert']['latency_s'])})")
ax[1].boxplot([sep[o]["latency_s"] for o in OPS], tick_labels=OPS)
ax[1].set_ylabel("Затримка, с"); ax[1].set_title(f"Sepolia (n = {len(sep['raiseAlert']['latency_s'])})")
for a in ax: a.grid(axis="y", alpha=.3); a.tick_params(axis="x", rotation=15)
plt.tight_layout(); plt.savefig(FIG / "e1_latency.png", dpi=150); plt.close()
summary["latency"] = {net: {o: {"median": float(np.median(d[o]["latency_s"])), "min": float(np.min(d[o]["latency_s"])),
                                "max": float(np.max(d[o]["latency_s"])), "gas": int(np.median(d[o]["gas"]))} for o in OPS}
                      for net, d in (("local", loc), ("sepolia", sep))}

# 2. газ від кількості записів і розміру даних
g = J("gas_scaling.json")
fig, ax = plt.subplots(1, 3, figsize=(12, 3.6))
x, y = zip(*g["raiseAlert"]); ax[0].plot(x, np.array(y) / 1000, "k-", label="raiseAlert")
x, y = zip(*g["storeRecord"]); ax[0].plot(x, np.array(y) / 1000, "k--", label="storeRecord")
ax[0].set_xlabel("Номер запису в контракті"); ax[0].set_ylabel("Газ, тис."); ax[0].set_title("Зміна стану"); ax[0].legend(); ax[0].set_ylim(0)
x, y = zip(*g["getAlertsView"]); ax[1].plot(x, np.array(y) / 1e6, "k-o")
k = np.polyfit(x, y, 1); ax[1].set_title(f"Читання getAlerts: {k[0] / 1000:.1f} тис. газу на запис")
ax[1].set_xlabel("Кількість тривог у сторінці"); ax[1].set_ylabel("Газ eth_call, млн")
x, y = zip(*g["registerModelByName"]); ax[2].plot(x, np.array(y) / 1000, "k-s")
k2 = np.polyfit(x, y, 1); ax[2].set_title(f"registerModel: {k2[0]:.0f} газу на байт назви")
ax[2].set_xlabel("Довжина назви моделі, байт"); ax[2].set_ylabel("Газ, тис.")
for a in ax: a.grid(alpha=.3)
plt.tight_layout(); plt.savefig(FIG / "e2_gas_scaling.png", dpi=150); plt.close()
summary["gas_scaling"] = {"view_per_alert": float(k[0]), "name_per_byte": float(k2[0]),
                          "raise_min": int(min(v for _, v in g["raiseAlert"][1:])), "raise_max": int(max(v for _, v in g["raiseAlert"][1:])),
                          "raise_first": g["raiseAlert"][0][1], "escalate": g["escalateBy"]}

# 3. навантаження
L = J("load.json")
lv = list(L)
fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
ax[0].boxplot([np.concatenate([r["api_latency_ms"] for r in L[l]]) for l in lv], tick_labels=lv)
ax[0].set_xlabel("Одночасних клієнтів"); ax[0].set_ylabel("Затримка POST /ingest, мс"); ax[0].set_title("Затримка API (5 повторів)")
tp = [[r["throughput_wps"] for r in L[l]] for l in lv]
ax[1].bar(lv, [np.mean(t) for t in tp], yerr=[np.std(t) for t in tp], capsize=4, color="0.6", edgecolor="k")
ax[1].set_xlabel("Одночасних клієнтів"); ax[1].set_ylabel("Оброблено вікон за секунду"); ax[1].set_title("Пропускна здатність до рішення в ланцюгу")
for a in ax: a.grid(axis="y", alpha=.3)
plt.tight_layout(); plt.savefig(FIG / "e3_load.png", dpi=150); plt.close()
summary["load"] = {l: {"api_median_ms": float(np.median(np.concatenate([r["api_latency_ms"] for r in L[l]]))),
                       "api_p95_ms": float(np.percentile(np.concatenate([r["api_latency_ms"] for r in L[l]]), 95)),
                       "throughput": float(np.mean(tp[i])), "throughput_std": float(np.std(tp[i])),
                       "drain_s": float(np.mean([r["drain_s"] for r in L[l]])),
                       "errors": int(sum(r["errors"] for r in L[l])), "alerts": int(sum(r["alerts"] for r in L[l]))}
                   for i, l in enumerate(lv)}

# 4. розклад головного сценарію
s2, s05 = J("scenario_timing.json"), J("scenario_timing_p05.json")
parts = ["api", "oracle_total", "acknowledge", "resolve"]
lab = ["API", "черга + модель + 2 транзакції оракула", "acknowledge", "resolve"]
sep_parts = [np.median([r["api"] for r in s2]),
             0.0119 + summary["latency"]["sepolia"]["storeRecord"]["median"] + summary["latency"]["sepolia"]["raiseAlert"]["median"],
             summary["latency"]["sepolia"]["acknowledge"]["median"], summary["latency"]["sepolia"]["resolve"]["median"]]
cases = {"Hardhat, період оракула 2 с": [np.median([r[p] for r in s2]) for p in parts],
         "Hardhat, період 0,5 с": [np.median([r[p] for r in s05]) for p in parts],
         "Sepolia (оцінка з E1)": sep_parts}
fig, ax = plt.subplots(1, 2, figsize=(11, 3.4), gridspec_kw={"width_ratios": [2, 1.2]})
for j, (case, vals) in enumerate(list(cases.items())[:2]):
    left = 0
    for i, v in enumerate(vals):
        ax[0].barh(j, v, left=left, color=["0.85", "0.55", "0.35", "0.15"][i], edgecolor="k", label=lab[i] if j == 0 else None)
        left += v
ax[0].set_yticks([0, 1], list(cases)[:2]); ax[0].set_xlabel("Час, с (медіана з 5 повторів)"); ax[0].legend(fontsize=8, loc="lower right")
ax[0].set_title("Локальна мережа")
left = 0
for i, v in enumerate(sep_parts):
    ax[1].barh(0, v, left=left, color=["0.85", "0.55", "0.35", "0.15"][i], edgecolor="k"); left += v
ax[1].set_yticks([0], ["Sepolia"]); ax[1].set_xlabel("Час, с"); ax[1].set_title("Sepolia (медіани E1)")
plt.tight_layout(); plt.savefig(FIG / "e4_scenario.png", dpi=150); plt.close()
summary["scenario"] = {c: {"parts": dict(zip(parts, map(float, v))), "total": float(sum(v))} for c, v in cases.items()}
summary["scenario"]["Hardhat, період оракула 2 с"]["totals"] = [r["total"] for r in s2]
summary["scenario"]["Hardhat, період 0,5 с"]["totals"] = [r["total"] for r in s05]

# 8. централізоване рішення проти блокчейну (затримка)
C = J("central.json")["latency_ms"]
cmap = {"storeRecord": None, "raiseAlert": "raiseAlert", "acknowledge": "acknowledge", "resolve": "resolve"}
ops3 = ["raiseAlert", "acknowledge", "resolve"]
x = np.arange(3)
plt.figure(figsize=(7.5, 3.8))
plt.bar(x - 0.27, [np.median(C[o]) for o in ops3], 0.27, color="0.85", edgecolor="k", label="SQLite (централізовано)")
plt.bar(x, [np.median(loc[o]["latency_s"]) * 1000 for o in ops3], 0.27, color="0.55", edgecolor="k", label="Hardhat (локально)")
plt.bar(x + 0.27, [np.median(sep[o]["latency_s"]) * 1000 for o in ops3], 0.27, color="0.2", edgecolor="k", label="Sepolia")
plt.yscale("log"); plt.xticks(x, ops3); plt.ylabel("Медіана затримки, мс (лог. шкала)")
plt.title("Затримка операцій: централізоване рішення проти блокчейну"); plt.legend(); plt.grid(axis="y", alpha=.3)
plt.tight_layout(); plt.savefig(FIG / "e8_central_latency.png", dpi=150); plt.close()
summary["central"] = {o: float(np.median(C[o])) for o in C}

# 9. вартість експлуатації
gas_cycle = sum(summary["latency"]["sepolia"][o]["gas"] for o in OPS)
loads = np.array([100, 300, 1000, 3000, 10000])
def month(gwei, per_tx_usd=0.0, n_tx=4):
    return loads * 30 * (gas_cycle * gwei * 1e-9 * ETH_USD + per_tx_usd * n_tx)
variants = {"Ethereum, 20 gwei": month(20), "Ethereum, 1 gwei": month(1),
            "L2, 0,01 gwei + 0,0005 дол./tx за дані L1": month(0.01, 0.0005), "Централізовано (сервер 25 дол./міс.)": np.full(len(loads), 25.0)}
plt.figure(figsize=(7.5, 4.2))
for (n, v), st in zip(variants.items(), ["k-o", "k--s", "k-.^", "k:d"]):
    plt.plot(loads, v, st, label=n)
plt.xscale("log"); plt.yscale("log"); plt.xlabel("Тривог на добу (цикл: storeRecord, raiseAlert, acknowledge, resolve)")
plt.ylabel("Вартість на місяць, дол. (лог. шкала)"); plt.title(f"Вартість експлуатації (газ циклу в Sepolia: {gas_cycle:,} од.)".replace(",", " "))
plt.legend(fontsize=8); plt.grid(alpha=.3, which="both")
plt.tight_layout(); plt.savefig(FIG / "e9_cost.png", dpi=150); plt.close()
summary["cost"] = {"gas_cycle_sepolia": gas_cycle, "per_cycle_usd": {"mainnet_20": gas_cycle * 20e-9 * ETH_USD, "mainnet_1": gas_cycle * 1e-9 * ETH_USD,
                   "l2": gas_cycle * 0.01e-9 * ETH_USD + 4 * 0.0005}, "month_1000": {n: float(v[2]) for n, v in variants.items()}}

# 10. газ у Sepolia проти локальної мережі
plt.figure(figsize=(7.5, 3.6))
x = np.arange(4)
plt.bar(x - 0.2, [summary["latency"]["local"][o]["gas"] / 1000 for o in OPS], 0.4, color="0.7", edgecolor="k", label="Hardhat 2.30")
plt.bar(x + 0.2, [summary["latency"]["sepolia"][o]["gas"] / 1000 for o in OPS], 0.4, color="0.25", edgecolor="k", label="Sepolia")
for i, o in enumerate(OPS):
    rr = summary["latency"]["sepolia"][o]["gas"] / summary["latency"]["local"][o]["gas"]
    plt.text(i + 0.2, summary["latency"]["sepolia"][o]["gas"] / 1000 + 15, f"×{rr:.1f}", ha="center")
plt.xticks(x, OPS); plt.ylabel("Газ, тис. (медіана)"); plt.title("Фактичний газ однакових транзакцій")
plt.legend(); plt.grid(axis="y", alpha=.3)
plt.tight_layout(); plt.savefig(FIG / "e10_gas_networks.png", dpi=150); plt.close()

(RES / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
print(json.dumps(summary, indent=1, ensure_ascii=False)[:3500])
