"""Перевірка цілісності файлу ЕКГ: SHA-256 файлу шукається в контракті CareLog.

Запуск:  NETWORK=... python oracle/verify.py <файл>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from api.storage import sha256  # noqa: E402
from oracle.chain import w3, contract  # noqa: E402


def verify(path: Path):
    h = sha256(path.read_bytes())
    exists, patient, stored_at = contract(w3(), "CareLog").functions.verifyRecord(h).call()
    print(f"Файл:   {path.name}")
    print(f"SHA-256: {h}")
    if exists:
        print(f"OK: запис знайдено в ланцюгу, пацієнт {patient}, час {stored_at}")
    else:
        print("ПОМИЛКА: такого хешу в ланцюгу немає – файл змінено або він не реєструвався")
    return exists


if __name__ == "__main__":
    ok = all(verify(Path(p)) for p in sys.argv[1:])
    sys.exit(0 if ok else 1)
