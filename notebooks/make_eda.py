"""Генерує ноутбук 01_eda.ipynb з первинним аналізом даних і виконує його.

Запуск:  python notebooks/make_eda.py
Рисунки зберігаються також у docs/figures/eda/ для звіту.
"""
from pathlib import Path

import nbformat as nbf
from nbconvert.preprocessors import ExecutePreprocessor

HERE = Path(__file__).resolve().parent
nb = nbf.v4.new_notebook()
C = []


def md(s):
    C.append(nbf.v4.new_markdown_cell(s.strip()))


def code(s):
    C.append(nbf.v4.new_code_cell(s.strip()))


md("""
# Первинний аналіз даних: MIT-BIH Arrhythmia Database

Набір: 48 двоканальних записів ЕКГ по 30 хв від 47 пацієнтів, частота 360 Гц,
кожне скорочення розмічене двома кардіологами. Джерело – PhysioNet, ліцензія ODC-By 1.0.
Скорочення виділено скриптом `ml/prepare.py` (запускати перед ноутбуком).
Використано 43 записи: виключено 102, 104, 107, 217 (кардіостимулятор) і 202 (той самий пацієнт, що й 201).
""")
code("""
import warnings; warnings.filterwarnings('ignore')
import numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns, wfdb
from pathlib import Path
ROOT = Path.cwd().parent
FIG = ROOT / 'docs' / 'figures' / 'eda'; FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams.update({'figure.dpi': 110, 'font.size': 11, 'font.family': 'DejaVu Sans'})
df = pd.read_csv(ROOT / 'data/processed/beats.csv')
waves = np.load(ROOT / 'data/processed/waves.npy')
def save(name): plt.tight_layout(); plt.savefig(FIG / f'{name}.png', dpi=150); plt.show()
print(df.shape); df.head()
""")
md("## 1. Розмір набору і словник ознак")
code("""
print('Записів:', df.record.nunique(), ' скорочень:', len(df))
print('Пацієнтів з невідомим віком:', df.groupby('record').age.first().isna().sum())
df.describe().T.round(3)
""")
md("## 2. Баланс класів")
code("""
order = ['N', 'S', 'V', 'F']
cnt = df.groupby(['split', 'aami']).size().unstack()[order]
ax = cnt.T.plot.bar(logy=True, figsize=(7, 4), color=['#555', '#bbb'], edgecolor='k')
ax.set_xlabel('Клас AAMI'); ax.set_ylabel('Кількість скорочень (логарифмічна шкала)')
ax.set_title('Розподіл класів у навчальній (DS1) і тестовій (DS2) частинах')
for c in ax.containers: ax.bar_label(c, fontsize=8)
save('01_classes')
print((cnt.T / cnt.sum(axis=1)).round(4))
""")
md("""
**Висновок.** Нормальні скорочення становлять 89,3 % набору, клас F – менше 1 %.
Метрика accuracy тут малоінформативна: модель «усе нормальне» отримала б майже 90 %.
Тому основні метрики – precision, recall, F1 і площа під PR-кривою для аномальних скорочень,
а при навчанні застосовується зважування класів.
""")
md("## 3. Вигляд часового ряду")
code("""
rec = '208'
sig, f = wfdb.rdsamp(str(ROOT / 'data/raw/mitdb' / rec), sampfrom=0, sampto=360 * 10)
ann = wfdb.rdann(str(ROOT / 'data/raw/mitdb' / rec), 'atr', sampto=360 * 10)
t = np.arange(len(sig)) / 360
plt.figure(figsize=(10, 3.2))
plt.plot(t, sig[:, 0], 'k', lw=0.8)
for s, sym in zip(ann.sample, ann.symbol):
    if sym in 'NVAF':
        plt.text(s / 360, sig[s, 0] + 0.25, sym, ha='center', fontsize=9)
plt.xlabel('Час, с'); plt.ylabel('Амплітуда, мВ'); plt.title(f'Запис {rec}, відведення MLII, перші 10 с')
save('02_timeseries')
""")
md("""
**Висновок.** На 10-секундному фрагменті поруч стоять нормальні (N) і шлуночкові (V) скорочення;
V-скорочення ширші й мають іншу полярність. Видно також дрейф ізолінії, тому перед виділенням
скорочень сигнал фільтрується медіанними фільтрами. Вікно 10 с обрано одиницею, яку оракул аналізує
і хеш якої записується в ланцюг.
""")
md("## 4. Середня форма скорочення за класами")
code("""
x = np.arange(waves.shape[1]) / 180 - 0.25
plt.figure(figsize=(9, 3.6))
for i, c in enumerate(order):
    w = waves[(df.aami == c).values]
    m, s = w.mean(0), w.std(0)
    plt.subplot(1, 4, i + 1); plt.plot(x, m, 'k'); plt.fill_between(x, m - s, m + s, color='0.8')
    plt.title(f'{c} (n={len(w)})'); plt.xlabel('Час від R, с')
    if i == 0: plt.ylabel('мВ')
plt.suptitle('Середня форма скорочення ± одне стандартне відхилення')
save('03_mean_beats')
""")
md("""
**Висновок.** Класи V і F відрізняються формою комплексу QRS, а клас S за формою майже не відрізняється
від N: суправентрикулярне скорочення виникає раніше, але проводиться звичайним шляхом. Отже, для S
головна інформація міститься в RR-інтервалах, а не у формі, і без ознак ритму модель цей клас не розпізнає.
""")
md("## 5. Розподіли ключових ознак")
code("""
fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
for c, col in zip(order, ['k', 'tab:blue', 'tab:red', 'tab:green']):
    v = df.loc[df.aami == c, 'rr_ratio'].clip(0, 2)
    ax[0].hist(v, bins=80, density=True, histtype='step', color=col, label=c, lw=1.3)
ax[0].set_xlabel('RR до скорочення / середній локальний RR'); ax[0].set_ylabel('Щільність'); ax[0].legend()
ax[0].set_title('Передчасність скорочення')
sns.boxplot(data=df, x='aami', y='rel_qrs_width', order=order, ax=ax[1], color='0.85', fliersize=1)
ax[1].set_ylim(0, 4); ax[1].set_xlabel('Клас AAMI'); ax[1].set_ylabel('Ширина QRS / медіана пацієнта')
ax[1].set_title('Відносна ширина QRS')
save('04_distributions')
print(df.groupby('aami')[['rr_ratio', 'rel_qrs_width']].median().round(3))
""")
md("""
**Висновок.** Для S і V медіанне відношення RR становить 0,73–0,76 проти 1,00 у нормі, тобто
передчасність добре розділяє класи. Відносна ширина QRS вища для V і F. Розподіли перекриваються,
тому одне правило дасть помітну кількість хибних тривог – це обґрунтовує використання моделі.
""")
md("## 6. Викиди")
code("""
plt.figure(figsize=(11, 3.6))
sns.boxplot(data=df, x='record', y='r_amp', color='0.85', fliersize=1)
plt.xticks(rotation=90, fontsize=8); plt.xlabel('Запис'); plt.ylabel('Амплітуда R, мВ')
plt.title('Амплітуда R-зубця за записами')
save('05_outliers')
q1, q3 = df.r_amp.quantile([.25, .75]); iqr = q3 - q1
out = ((df.r_amp < q1 - 3 * iqr) | (df.r_amp > q3 + 3 * iqr)).mean()
print(f'Частка викидів за правилом 3*IQR: {out:.2%}')
""")
md("""
**Висновок.** Амплітуда R-зубця сильно залежить від пацієнта (розташування електродів, будова тіла):
медіани записів відрізняються в кілька разів, а в деяких записах R від'ємний. Глобальні пороги на
абсолютну амплітуду не переносяться між пацієнтами, тому ознаки нормуються відносно медіани
попередніх скорочень того самого пацієнта. Викиди не видаляються: це часто саме аномальні скорочення.
""")
md("## 7. Кореляції ознак")
code("""
import sys; sys.path.insert(0, str(ROOT / "ml")); from prepare import FEATURES
plt.figure(figsize=(9, 7.5))
corr = df[FEATURES + ['label']].corr()
sns.heatmap(corr, cmap='RdBu_r', vmin=-1, vmax=1, square=True, cbar_kws={'shrink': .7})
plt.title('Кореляційна матриця ознак і мітки')
save('06_corr')
print(corr['label'].drop('label').sort_values(key=abs, ascending=False).round(3).head(8))
""")
md("""
**Висновок.** Сильно корельовані групи: rr_pre / rr_local / rr_post і w_max / r_amp / qrs_energy.
Для дерев рішень це не проблема, для логістичної регресії частину дублікатів варто прибрати.
Жодна ознака не має з міткою кореляції, близької до 1, тобто явного «підглядання» в ціль немає.
""")
md("## 8. Неоднорідність пацієнтів і перевірка на витік")
code("""
share = df.groupby(['split', 'record']).label.mean().reset_index()
plt.figure(figsize=(11, 3.4))
plt.bar(share.record, share.label * 100, color=np.where(share.split == 'DS1', '0.35', '0.75'))
plt.xticks(rotation=90, fontsize=8); plt.ylabel('Аномальних скорочень, %'); plt.xlabel('Запис (темні – DS1, світлі – DS2)')
plt.title('Частка аномальних скорочень у кожному записі')
save('07_patients')
leak = ['symbol', 'aami']
print('Ознаки, що походять від мітки і виключаються з моделі:', leak)
# записи 201 і 202 належать одному пацієнту, решта записів бази – різним
who = df.record.astype(str).replace({'201': 'P201-202', '202': 'P201-202'})
print('Пацієнтів у перетині DS1 і DS2:', len(set(who[df.split=="DS1"]) & set(who[df.split=="DS2"])))
""")
md("""
**Висновок.** Частка аномалій у записах коливається від 0 до 78 % (запис 232), тобто пацієнти дуже різні.
Якщо ділити скорочення випадково, скорочення одного пацієнта потраплять і в навчання, і в тест, і
модель запам'ятає конкретну людину – саме так у літературі отримують 98–99 % точності. Тому
використовується розбиття de Chazal: DS1 для навчання, DS2 для тесту. Записи 201 і 202 належать одному
пацієнту, але в цьому розбитті вони в різних частинах, тому 202 вилучено з тесту і перетину немає.
Поля `symbol` і `aami` є самою міткою і в ознаки не входять; `record` і `sample` – теж.
""")
md("## 9. Базовий метод (доповнення)")
code("""
from sklearn.metrics import classification_report, confusion_matrix, ConfusionMatrixDisplay
te = df[df.split == 'DS2']
pred = ((te.rr_ratio < 0.85) | (te.rel_qrs_width > 1.5)).astype(int)
print(classification_report(te.label, pred, target_names=['норма', 'аномалія'], digits=3))
ConfusionMatrixDisplay(confusion_matrix(te.label, pred), display_labels=['норма', 'аномалія']).plot(cmap='Greys', colorbar=False)
plt.title('Базове правило на DS2'); plt.xlabel('Прогноз'); plt.ylabel('Факт')
save('08_baseline_cm')
""")
md("""
**Висновок.** Правило «скорочення передчасне (RR < 0,85 середнього) або QRS у 1,5 раза ширший за звичайний для
пацієнта» знаходить більшість аномалій, але дає багато хибних тривог. Це нижня межа, з якою порівнюватимуться
моделі в ЛР 3.
""")

nb.cells = C
nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
ExecutePreprocessor(timeout=900, kernel_name="python3").preprocess(nb, {"metadata": {"path": str(HERE)}})
nbf.write(nb, HERE / "01_eda.ipynb")
print("ok")
