"""Діаграма газу функцій до оптимізації і в остаточній версії.  Запуск: python blockchain/gas/plot.py"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
b, f = (json.loads((HERE / n).read_text()) for n in ("before.json", "final.json"))
names = sorted((k for k in f if not k.startswith("deploy")), key=lambda k: -f[k]["avg"])
x = np.arange(len(names))
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
plt.figure(figsize=(11, 4.6))
plt.bar(x - 0.2, [b[k]["avg"] / 1000 if k in b else 0 for k in names], 0.4, color="0.75", edgecolor="k", label="до оптимізації")
plt.bar(x + 0.2, [f[k]["avg"] / 1000 for k in names], 0.4, color="0.3", edgecolor="k", label="остаточна версія")
plt.xticks(x, names, rotation=45, ha="right"); plt.ylabel("Газ, тис. (середнє)")
plt.title("Газ функцій, що змінюють стан (локальна мережа Hardhat)"); plt.legend(); plt.grid(axis="y", alpha=.3)
plt.tight_layout()
plt.savefig(HERE.parent.parent / "docs" / "figures" / "lr2" / "gas_functions.png", dpi=150)
