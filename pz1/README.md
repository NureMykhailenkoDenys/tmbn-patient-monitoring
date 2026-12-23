# MiniChain – власний блокчейн з нуля (ПЗ 1)

Python 3.12. Бібліотеки лише допоміжні: `cryptography` (ECDSA secp256k1), FastAPI/uvicorn (HTTP),
requests, pytest, matplotlib. Блоки, ланцюг, дерево Меркла, Proof of Work, мемпул і вибір гілки
написано власноруч у `minichain/`.

| Модуль | Вміст |
|---|---|
| `minichain/crypto.py` | ключі, адреса = SHA-256(публічний ключ)[:20], підпис і перевірка, детермінована серіалізація |
| `minichain/transaction.py` | транзакція, txid, підпис, винагорода майнеру |
| `minichain/merkle.py` | корінь Меркла, доказ включення |
| `minichain/chain.py` | блок, PoW, складність кожні 10 блоків, стан, повна перевірка, мемпул, вибір гілки за роботою |
| `minichain/node.py` | REST-вузол, пересилання транзакцій і блоків, синхронізація |
| `cli.py` | консольний клієнт |

```bash
pip install cryptography fastapi uvicorn requests pytest matplotlib
python run_nodes.py                       # три вузли: 5001, 5002, 5003
python cli.py wallet                       # створити гаманець на вузлі 5001
python cli.py mine <адреса>                # намайнити блок
python cli.py send <від> <кому> 10 --fee 1
python cli.py --node http://127.0.0.1:5002 chain
python cli.py balance <адреса> | validate | sync | mempool | peers <url> | light <txid>

python -m pytest tests -v                  # 15 тестів
python demo_network.py                     # синхронізація трьох вузлів і розв'язання розгалуження
python attacks.py                          # п'ять атак
python experiment.py                       # час майнінгу від складності
```
