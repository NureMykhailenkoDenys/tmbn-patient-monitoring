# ПЗ 2 – Краудфандинг з поверненням коштів (сценарій A)

Три контракти (Solidity 0.8.28, OpenZeppelin 5.6.1, Hardhat 2.30):

| Контракт | Роль |
|---|---|
| `CreatorRegistry` | заявки авторів, схвалення верифікатором, блокування |
| `RewardToken` | ERC-20 «Backer Reward» (BKR), випускає лише `Crowdfunding` |
| `Crowdfunding` | кампанії: ціль, дедлайн, внески, виплата автору (мінус 2 %), повернення внесків, винагорода 100 BKR за 1 ETH |

Навчальні `contracts/attack/*` – вразлива копія `refund`, контракт-атакувальник і вкладник, що відхиляє ефір.

## Sepolia (код верифіковано)

| Контракт | Адреса |
|---|---|
| CreatorRegistry | [0x8d188e76424AA4A697cc71795d5e899D48261b93](https://sepolia.etherscan.io/address/0x8d188e76424AA4A697cc71795d5e899D48261b93#code) |
| RewardToken | [0x2BC34d18bAbC51D3667CCd21201D1dA452E669d2](https://sepolia.etherscan.io/address/0x2BC34d18bAbC51D3667CCd21201D1dA452E669d2#code) |
| Crowdfunding | [0x5268deB97cBA87F0d0C0F59634A9b8d49918C7BA](https://sepolia.etherscan.io/address/0x5268deB97cBA87F0d0C0F59634A9b8d49918C7BA#code) |

## Запуск

```bash
npm install && (cd frontend && npm install)
npx hardhat test                    # 31 тест
npx hardhat coverage                # 100 % рядків, 95 % гілок
REPORT_GAS=1 npx hardhat test       # звіт про газ
python run_local.py                 # вузол, розгортання, інтерфейс http://127.0.0.1:5174
npx hardhat run scripts/deploy.js --network sepolia   # ключі – лише з ../.env (див. ../.env.example)
```
