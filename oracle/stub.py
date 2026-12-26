"""Заглушка оракула (ЛР 2): зберігає вікно ЕКГ у сховищі і надсилає в контракт тестовий результат.

Моделі ще немає, тому score і label задаються вручну. У ЛР 3 заглушку замінює oracle/service.py.
Запуск:  NETWORK=localhost|sepolia python oracle/stub.py data/samples/window_208_60.json [score] [label]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from api import storage  # noqa: E402
from oracle.chain import w3, contract, account, send, deployments, explorer, settled  # noqa: E402


def main():
    path = Path(sys.argv[1])
    score = int(sys.argv[2]) if len(sys.argv) > 2 else 8800
    label = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    web3 = w3()
    d = deployments()
    care, alerts = contract(web3, "CareLog"), contract(web3, "AlertManager")
    oracle = account("ORACLE")

    data = path.read_bytes()
    h = storage.put(data, device=d["device"], patient=d["patient"])
    print(f"Файл {path.name} ({len(data)} байт) збережено, SHA-256 = {h}")

    if care.functions.recordPatient(h).call() == "0x" + "0" * 40:
        r = send(web3, oracle, care.functions.storeRecord(h, d["patient"]))
        print(f"storeRecord    газ {r.gasUsed:>7}  {explorer(r.transactionHash)}")
        settled(care.functions.recordPatient(h).call, lambda p: p == d["patient"])
    if alerts.functions.alertByInput(h).call() != 0:
        print("Рішення для цього вікна вже записане – повторно не надсилаємо")
        return
    r = send(web3, oracle, alerts.functions.raiseAlert(d["device"], score, label, d["model"], h))
    ev = alerts.events.AlertRaised().process_receipt(r)[0].args
    print(f"raiseAlert     газ {r.gasUsed:>7}  {explorer(r.transactionHash)}")
    print(f"Тривога #{ev.id}: score={ev.score / 100:.2f} %, клас={ev.label}, відповідальний {ev.responder}, "
          f"дедлайн {ev.deadline}")


if __name__ == "__main__":
    main()
