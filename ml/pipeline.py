"""Увесь ML-конвеєр однією командою: python ml/pipeline.py
prepare.py (скорочення й ознаки) -> train.py (моделі, метрики, рисунки) -> model_card.py."""
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
for step in ("prepare.py", "train.py", "model_card.py"):
    print(f"=== {step}")
    runpy.run_path(str(HERE / step), run_name="__main__")
