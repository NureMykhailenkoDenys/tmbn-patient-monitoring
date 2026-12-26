"""Фактичний газ розгортання контрактів: квитанції транзакцій створення.  NETWORK=sepolia python experiments/deploy_gas.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from oracle.chain import deployments, w3  # noqa: E402

web3, d = w3(), deployments()
want = {d[k].lower(): k for k in ("DeviceRegistry", "CareLog", "AlertManager")}
out, block = {}, d["fromBlock"] - 40
while len(out) < 3 and block < d["fromBlock"] + 60:
    for tx in web3.eth.get_block(block, full_transactions=True)["transactions"]:
        if tx.get("to") is None and tx["from"] == d["admin"]:
            rc = web3.eth.get_transaction_receipt(tx["hash"])
            if rc["contractAddress"].lower() in want:
                out[want[rc["contractAddress"].lower()]] = {"gas": rc["gasUsed"], "price_gwei": rc["effectiveGasPrice"] / 1e9, "tx": web3.to_hex(tx["hash"])}
    block += 1
(ROOT / "experiments" / "results" / "deploy_gas_sepolia.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
