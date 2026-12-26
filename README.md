# Дистанційний моніторинг пацієнтів (блокчейн + машинне навчання)

Навчальний проєкт з дисципліни «Технологія блокчейн та машинне навчання», ХНУРЕ, група ПЗПІ-23-9.
Команда: Михайленко Д. О., Якубець В. О.

Носимий датчик передає ЕКГ. Модель машинного навчання шукає аномальні скорочення серця
(класи S, V, F за AAMI EC57). Якщо аномалію знайдено, оракул створює в смарт-контракті тривогу.
Контракт стежить, щоб на неї відреагували: якщо закріплений лікар не підтвердив тривогу вчасно,
вона переходить до чергового лікаря. Сам сигнал ЕКГ зберігається поза ланцюгом, у ланцюг потрапляє
лише його SHA-256.

## Структура

| Каталог | Вміст |
|---|---|
| `blockchain/` | Смарт-контракти (Solidity 0.8.28, Hardhat 2), тести, скрипти розгортання |
| `ml/` | Конвеєр підготовки даних, навчання моделей, картка моделі |
| `oracle/` | Сервіс-оракул: модель → контракт |
| `api/` | Серверний API (FastAPI) і позаланцюгове сховище записів |
| `frontend/` | Вебінтерфейс (React + ethers.js) |
| `notebooks/` | Первинний аналіз даних (`01_eda.ipynb`) |
| `docs/uml/` | UML-діаграми (PlantUML) |
| `data/` | Сирі (`raw/`, не в репозиторії) та підготовлені дані |

## Швидкий старт

```bash
# 1. дані (PhysioNet, ~90 МБ) і підготовка ознак
pip install -r requirements.txt
python -c "import wfdb; wfdb.dl_database('mitdb', dl_dir='data/raw/mitdb')"
python ml/prepare.py

# 2. контракти
cd blockchain
npm install
npx hardhat test
```

Налаштування мережі та ключів – у файлі `.env` за зразком `.env.example`.

## Розгортання в Sepolia

| Контракт | Адреса |
|---|---|
| DeviceRegistry | [0xE4Ab7B80589546A45204f72d10cD3d0AceB9c9Bc](https://sepolia.etherscan.io/address/0xE4Ab7B80589546A45204f72d10cD3d0AceB9c9Bc#code) |
| CareLog | [0x45c324ed0a3b84d08f10A8ee908d70421522E25F](https://sepolia.etherscan.io/address/0x45c324ed0a3b84d08f10A8ee908d70421522E25F#code) |
| AlertManager | [0xc8fA29cc893318133728258A314d218F7ee7Ca4F](https://sepolia.etherscan.io/address/0xc8fA29cc893318133728258A314d218F7ee7Ca4F#code) |

```bash
cd blockchain
npx hardhat test                 # 62 тести, з них 11 фазингових
npx hardhat coverage             # покриття
npx hardhat node                 # локальна мережа (окреме вікно)
npx hardhat run scripts/deploy.js --network localhost
npx hardhat run scripts/seed.js --network localhost
npx hardhat run scripts/scenario.js --network localhost
npx hardhat run scripts/reassign.js --network localhost   # вичерпані ескалації, лікаря призначає адміністратор
cd .. && NETWORK=localhost python oracle/stub.py data/samples/window_208_60.json
NETWORK=localhost python oracle/verify.py data/samples/window_208_60.json
```

## Архітектура

```
шлюз / симулятор ──POST /ingest──> API (FastAPI) ──> сховище вікон (SHA-256) + черга
                                                        │
                    сервіс-оракул <─────────────────────┘
                    (історія пристрою, SQI, XGBoost, SHAP)
                        │ storeRecord / raiseAlert / escalate
                        ▼
   DeviceRegistry ── AlertManager (автомат тривоги) ── CareLog (згоди, хеші, журнал реакцій)
                        ▲
вебінтерфейс (React + ethers, MetaMask) ── acknowledge / resolve / accessRecord / згоди
```

## Запуск усієї системи

```bash
pip install -r requirements.txt
cd blockchain && npm install && cd ../frontend && npm install && cd ..
python ml/pipeline.py              # дані -> моделі -> картка моделі (models/, docs/model_card.md)
python run_local.py                # вузол Hardhat, контракти, API :8000, оракул, інтерфейс :5173
python oracle/simulator.py --record 208 --windows 4   # потік ЕКГ від «пристрою»
python -m pytest api oracle        # тести API та оракула
```

`run_local.py` шукає Node.js у PATH і стандартних каталогах; іншу теку задає змінна `NODE_DIR`.

Запис 202 бази MIT-BIH не використовується: це той самий пацієнт, що й 201 (DS1), тому в тестовій частині
(DS2) залишено 21 запис.

## Експерименти (ЛР 4)

| Скрипт | Що вимірює |
|---|---|
| `experiments/chain_latency.py` | затримка підтвердження транзакцій (Hardhat, Sepolia) |
| `blockchain/scripts/exp_gas_scaling.js` | газ від кількості записів і розміру даних |
| `experiments/load_test.py` | навантаження 10 / 50 / 100 клієнтів |
| `experiments/scenario_timing.py` | час головного сценарію за компонентами |
| `experiments/ml_experiments.py` | значущість, стійкість до шуму, обсяг навчальних даних |
| `experiments/centralized.py` | централізований варіант без блокчейну |
| `blockchain/scripts/exp_attacks.js`, `experiments/failures.py` | атаки і відмови |
| `experiments/plots.py` | рисунки з сирих результатів `experiments/results/` |
