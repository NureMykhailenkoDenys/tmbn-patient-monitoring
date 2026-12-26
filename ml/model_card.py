"""Формує картку моделі docs/model_card.md з models/results.json.  Запуск: python ml/model_card.py"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
r = json.loads((ROOT / "models" / "results.json").read_text(encoding="utf-8"))
x, c, b = r["xgb"], r["cnn"], r["rule"]
f = lambda m: f"{m:.3f}"
ci = lambda m, k: f"[{m['ci'][k][0]:.3f}; {m['ci'][k][1]:.3f}]"
md = f"""# Картка моделі: виявлення аномальних скорочень серця

| Поле | Значення |
|---|---|
| Модель для оракула | XGBoost `models/xgb_v1.json` |
| Версія (SHA-256 файлу, зареєстрована в AlertManager) | `{r['hashes']['xgb_v1.json']}` |
| Альтернативна модель | 1D-CNN `models/cnn_v1.pt`, версія `{r['hashes']['cnn_v1.pt']}` |
| Задача | Бінарна класифікація скорочення: норма (N) / аномалія (S, V, F за AAMI EC57) |
| Дані | MIT-BIH Arrhythmia Database (PhysioNet, ODC-By 1.0), відведення MLII, 43 записи |
| Навчання | DS1 – 22 записи, {r['n_train']} скорочень |
| Тест | DS2 – 21 запис інших пацієнтів, {r['n_test']} скорочень (розбиття de Chazal; запис 202 вилучено, бо це той самий пацієнт, що й 201 у DS1) |
| Гіперпараметри XGBoost | {x['params']}, scale_pos_weight = N₀/N₁ |
| Поріг | {x['threshold']:.3f} (максимум F1 на out-of-fold прогнозах DS1) |
| Правило тривоги | ≥ 2 скорочення з імовірністю ≥ порогу у 10-секундному вікні |
| Початкове значення ГВЧ | {r['seed']} |

## Метрики на DS2 (95 % довірчі інтервали – бутстреп за пацієнтами)

| Метод | Precision | Recall | F1 | PR-AUC | ROC-AUC |
|---|---|---|---|---|---|
| Базове правило | {f(b['test']['precision'])} | {f(b['test']['recall'])} | {f(b['test']['f1'])} {ci(b,'f1')} | {f(b['test']['pr_auc'])} | {f(b['test']['roc_auc'])} |
| XGBoost | {f(x['test']['precision'])} | {f(x['test']['recall'])} | {f(x['test']['f1'])} {ci(x,'f1')} | {f(x['test']['pr_auc'])} | {f(x['test']['roc_auc'])} |
| 1D-CNN | {f(c['test']['precision'])} | {f(c['test']['recall'])} | {f(c['test']['f1'])} {ci(c,'f1')} | {f(c['test']['pr_auc'])} | {f(c['test']['roc_auc'])} |

Чутливість за класами (XGBoost): S {r['per_class_recall']['xgb']['S']:.3f}, V {r['per_class_recall']['xgb']['V']:.3f}, F {r['per_class_recall']['xgb']['F']:.3f}.

## Призначення і обмеження

* Можна: попередній відбір вікон ЕКГ для перегляду лікарем у системі дистанційного моніторингу.
* Не можна: встановлювати діагноз без лікаря; використовувати для пацієнтів з кардіостимулятором
  (такі записи виключено з навчання); застосовувати до інших відведень, ніж MLII.
* Клас S розпізнається погано: від нормального скорочення він відрізняється лише ритмом.
* Якість сильно залежить від пацієнта; на окремих записах F1 нижче 0,3.
* Поріг, обраний на DS1, на DS2 дає нижчу повноту: частка класу S у DS2 удвічі вища.
* R-піки надходять від детектора пристрою; помилки детектора модель не виправляє.
"""
(ROOT / "docs" / "model_card.md").write_text(md, encoding="utf-8")
print(md)
