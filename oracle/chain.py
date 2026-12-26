"""Спільні функції роботи з контрактами через web3.py (оракул, заглушка, перевірка цілісності)."""
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from eth_account import Account
from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
ART = ROOT / "blockchain" / "artifacts" / "contracts"


def network():
    return os.environ.get("NETWORK", "localhost")


def w3():
    url = os.environ["SEPOLIA_RPC_URL"] if network() == "sepolia" else "http://127.0.0.1:8545"
    return Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))


def deployments():
    return json.loads((ROOT / "blockchain" / "deployments" / f"{network()}.json").read_text())


def abi(name):
    return json.loads((ART / f"{name}.sol" / f"{name}.json").read_text())["abi"]


def contract(web3, name):
    return web3.eth.contract(address=deployments()[name], abi=abi(name))


# Тестові акаунти Hardhat (індекси як у scripts/common.js); у Sepolia – ключі з .env
HARDHAT_MNEMONIC = "test test test test test test test test test test test junk"
ROLES = ["DEPLOYER", "ORACLE", "DOCTOR", "DUTY1", "DUTY2", "PATIENT", "KEEPER"]


def account(role):
    if network() == "sepolia":
        return Account.from_key(os.environ[f"{role}_PRIVATE_KEY"])
    Account.enable_unaudited_hdwallet_features()
    return Account.from_mnemonic(HARDHAT_MNEMONIC, account_path=f"m/44'/60'/0'/0/{ROLES.index(role)}")


def send(web3, acct, fn, retries=3, log=print):
    """Підписує і надсилає транзакцію; при мережевій помилці повторює з паузою."""
    last = None
    for attempt in range(1, retries + 1):
        try:
            tx = fn.build_transaction({
                "from": acct.address,
                "nonce": web3.eth.get_transaction_count(acct.address, "pending"),
                "chainId": web3.eth.chain_id,
            })
            signed = acct.sign_transaction(tx)
            h = web3.eth.send_raw_transaction(signed.raw_transaction)
            rcpt = web3.eth.wait_for_transaction_receipt(h, timeout=180)
            if rcpt.status != 1:
                raise RuntimeError(f"транзакцію відхилено: {h.hex()}")
            return rcpt
        except (ConnectionError, TimeoutError, OSError) as e:   # мережеві збої – повтор
            last = e
            log(f"спроба {attempt} не вдалася: {e}; повтор через {2 ** attempt} с")
            time.sleep(2 ** attempt)
    raise last


def settled(read, ok, tries=60, pause=3):
    """Повторює читання, доки вузол публічного RPC не покаже стан після транзакції."""
    need, hits = (3 if network() == "sepolia" else 1), 0   # кілька відповідей поспіль, бо вузли різні
    for _ in range(tries):
        try:
            v = read()
            hits = hits + 1 if ok(v) else 0
            if hits >= need:
                return v
        except Exception:      # відсталий вузол ще не бачить нового блоку
            hits = 0
        time.sleep(pause if network() == "sepolia" else 0.1)
    raise RuntimeError("вузол RPC не повернув очікуваний стан")


def explorer(txh):
    txh = txh if isinstance(txh, str) else "0x" + txh.hex().removeprefix("0x")
    return f"https://sepolia.etherscan.io/tx/{txh}" if network() == "sepolia" else txh
