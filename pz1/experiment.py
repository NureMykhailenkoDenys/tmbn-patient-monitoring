"""Експеримент: час майнінгу залежно від складності (1–5 шістнадцяткових нулів, по 10 запусків).

Запуск: python experiment.py   -> results/mining.json, results/mining.png
"""
import json
import os
import statistics
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from minichain.chain import Header, mine

OUT = Path("results"); OUT.mkdir(exist_ok=True)
LEVELS, RUNS = [1, 2, 3, 4, 5], 10
res = {}
for d in LEVELS:
    times, nonces = [], []
    for run in range(RUNS):
        h = Header(1, time.time(), os.urandom(32).hex(), os.urandom(32).hex(), d, 0)
        t0 = time.perf_counter()
        mine(h)
        times.append(time.perf_counter() - t0)
        nonces.append(h.nonce + 1)
    res[d] = {"times": times, "nonces": nonces, "mean": statistics.mean(times), "std": statistics.stdev(times),
              "mean_nonce": statistics.mean(nonces)}
    print(f"складність {d}: середній час {res[d]['mean']:.4f} с (σ {res[d]['std']:.4f}), "
          f"середня кількість спроб {res[d]['mean_nonce']:.0f} (теорія 16^{d} = {16 ** d})", flush=True)
rate = sum(sum(r["nonces"]) for r in res.values()) / sum(sum(r["times"]) for r in res.values())
print(f"швидкість хешування ≈ {rate:,.0f} хеш/с".replace(",", " "))
json.dump({"levels": res, "hash_rate": rate}, open(OUT / "mining.json", "w"), indent=1)
plt.rcParams["font.family"] = "DejaVu Sans"
plt.figure(figsize=(6.4, 4.2))
m = [res[d]["mean"] for d in LEVELS]
plt.errorbar(LEVELS, m, yerr=[res[d]["std"] for d in LEVELS], fmt="ko-", capsize=4, label="виміряно (середнє ± σ, 10 запусків)")
plt.plot(LEVELS, [16 ** d / rate for d in LEVELS], "k--", label="теорія: 16^d / швидкість хешування")
plt.yscale("log"); plt.xticks(LEVELS)
plt.xlabel("Складність (кількість шістнадцяткових нулів)"); plt.ylabel("Час майнінгу блоку, с (лог. шкала)")
plt.title("Час майнінгу залежно від складності"); plt.legend(); plt.grid(alpha=.3, which="both")
plt.tight_layout(); plt.savefig(OUT / "mining.png", dpi=150)
