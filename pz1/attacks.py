"""П'ять атак на MiniChain і реакція системи.  Запуск: python attacks.py"""
import copy
from pathlib import Path

from minichain import chain as C
from minichain.chain import Blockchain, Mempool, mine
from minichain.crypto import Wallet
from minichain.merkle import merkle_root
from minichain.transaction import create

C.INITIAL_DIFFICULTY = 2
OUT = []


def say(s=""):
    print(s); OUT.append(s)


def mine_to(ch, mp, miner):
    b = ch.build_block(miner, mp); mine(b.header); ch.add_block(b); mp.remove_confirmed(ch); return b


def fresh():
    ch, mp, a, b, m = Blockchain(), Mempool(), Wallet(), Wallet(), Wallet()
    mine_to(ch, mp, a.address)
    mp.add(create(a, b.address, 20, 1, 0), ch)
    mine_to(ch, mp, m.address)
    mine_to(ch, mp, m.address)
    return ch, mp, a, b, m


say("=== Атака 1: зміна суми в транзакції старого блоку")
ch, mp, a, b, m = fresh()
say(f"  до атаки: validate() = {ch.validate()}; баланс Боба {ch.balance(b.address)}")
ch.blocks[2].txs[1].amount = 2000
say("  зловмисник змінив суму Аліса → Боб у блоці #2 з 20 на 2000")
say(f"  validate() = {ch.validate()}")

say("=== Атака 2: зміна даних з перерахунком хешу цього ж блоку")
ch, mp, a, b, m = fresh()
blk = ch.blocks[2]
blk.txs[0].recipient = b.address
blk.header.merkle_root = merkle_root([t.txid for t in blk.txs])
blk.header.nonce = 0
mine(blk.header)
say(f"  зловмисник перенаправив винагороду блоку #2 на адресу Боба, перерахував корінь Меркла і знову намайнив блок: {blk.hash[:16]}…")
say(f"  validate() = {ch.validate()}")

say("=== Атака 3: транзакція з підробленим підписом")
ch, mp, a, b, m = fresh()
evil = Wallet()
forged = create(evil, b.address, 10, 1, 1)
forged.sender = a.address                       # від імені Аліси, але підписано чужим ключем
say(f"  мемпул: {mp.add(forged, ch)}")
forged2 = create(a, evil.address, 1, 1, 1)
forged2.amount = 25                              # змінено суму після підпису
say(f"  змінена сума після підпису: {mp.add(forged2, ch)}")

say("=== Атака 4: подвійна витрата (дві транзакції на весь баланс)")
ch, mp, a, b, m = fresh()
bal = ch.balance(a.address)
c = Wallet()
say(f"  баланс Аліси {bal}")
say(f"  транзакція 1 (Бобу {bal - 1} + комісія 1): {mp.add(create(a, b.address, bal - 1, 1, 1), ch)[0]}")
say(f"  транзакція 2 (Керол {bal - 1} + комісія 1): {mp.add(create(a, c.address, bal - 1, 1, 2), ch)}")
say("  те саме в обхід мемпулу – блок з обома транзакціями від майнера-шахрая:")
blk = ch.build_block(m.address, Mempool())
t1, t2 = create(a, b.address, bal - 1, 1, 1), create(a, c.address, bal - 1, 1, 2)
blk.txs += [t1, t2]
blk.txs[0].amount = C.REWARD + 2
blk.header.merkle_root = merkle_root([t.txid for t in blk.txs])
mine(blk.header)
try:
    ch.add_block(blk)
    say("  блок прийнято (ПОМИЛКА)")
except C.ChainError as e:
    say(f"  блок відхилено: {e}")

say("=== Атака 5: повторне надсилання вже підтвердженої транзакції")
ch, mp, a, b, m = fresh()
old = ch.blocks[2].txs[1]
say(f"  транзакція {old.txid[:16]}… уже в блоці #2")
say(f"  мемпул: {mp.add(copy.deepcopy(old), ch)}")
blk = ch.build_block(m.address, Mempool())
blk.txs.append(copy.deepcopy(old)); blk.txs[0].amount += old.fee
blk.header.merkle_root = merkle_root([t.txid for t in blk.txs]); mine(blk.header)
try:
    ch.add_block(blk); say("  блок прийнято (ПОМИЛКА)")
except C.ChainError as e:
    say(f"  блок з повтором відхилено: {e}")
Path("results").mkdir(exist_ok=True)
Path("results/attacks.txt").write_text("\n".join(OUT), encoding="utf-8")
