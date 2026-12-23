"""Тести MiniChain.  Запуск: python -m pytest tests -v"""
import copy

import pytest

from minichain import chain as C
from minichain.chain import Blockchain, ChainError, Mempool, mine
from minichain.crypto import Wallet, canonical, verify
from minichain.merkle import merkle_proof, merkle_root, verify_proof
from minichain.transaction import create

C.INITIAL_DIFFICULTY = 1      # швидкий майнінг у тестах


@pytest.fixture()
def net():
    a, b = Wallet(), Wallet()
    ch, mp = Blockchain(), Mempool()
    mine_to(ch, mp, a.address)            # у a 50 монет
    return ch, mp, a, b


def mine_to(ch, mp, miner, now=None):
    blk = ch.build_block(miner, mp, now)
    mine(blk.header)
    ch.add_block(blk)
    mp.remove_confirmed(ch)
    return blk


def test_signature_and_address():
    w = Wallet()
    data = b"hello"
    sig = w.sign(data)
    assert verify(w.public_hex, sig, data)
    assert not verify(w.public_hex, sig, b"hellO")
    assert len(w.address) == 40


def test_serialization_is_deterministic(net):
    _, _, a, b = net
    t1 = create(a, b.address, 5, 1, 0)
    t2 = create(a, b.address, 5, 1, 0)
    assert t1.payload() == t2.payload() and t1.txid == t2.txid
    assert canonical({"b": 1, "a": 2}) == canonical({"a": 2, "b": 1})


def test_merkle_even_odd():
    h = [f"{i:064x}" for i in range(1, 5)]
    assert merkle_root(h[:4]) != merkle_root(h[:3])
    # непарна кількість: останній листок дублюється
    assert merkle_root(h[:3]) == merkle_root(h[:3] + [h[2]])
    assert merkle_root([h[0]]) == h[0]


def test_merkle_proof_all_positions():
    h = [f"{i:064x}" for i in range(1, 8)]
    root = merkle_root(h)
    for i in range(len(h)):
        assert verify_proof(h[i], merkle_proof(h, i), root)
    assert not verify_proof(h[0], merkle_proof(h, 1), root)


def test_mempool_four_checks(net):
    ch, mp, a, b = net
    good = create(a, b.address, 10, 1, 0)
    assert mp.add(good, ch)[0]
    assert "дублікат" in mp.add(good, ch)[1]
    assert "nonce" in mp.add(create(a, b.address, 10, 1, 5), ch)[1]
    assert "недостатньо" in mp.add(create(a, b.address, 45, 1, 1), ch)[1]   # 50 - 11 у черзі = 39
    forged = create(a, b.address, 1, 1, 1)
    forged.amount = 2
    assert mp.add(forged, ch)[1] == "неправильний підпис"


def test_pow_and_reward_with_fees(net):
    ch, mp, a, b = net
    mp.add(create(a, b.address, 10, 3, 0), ch)
    blk = mine_to(ch, mp, b.address)
    assert blk.hash.startswith("0" * blk.header.difficulty)
    assert blk.txs[0].amount == C.REWARD + 3
    assert ch.balance(a.address) == 50 - 13 and ch.balance(b.address) == 10 + 53


def test_difficulty_adjustment():
    ch, mp, w = Blockchain(), Mempool(), Wallet()
    t = C.GENESIS_TIME + 100
    for _ in range(2 * C.ADJUST_EVERY - 1):
        t += 1                                 # блоки по 1 с – набагато швидше за 10 с
        mine_to(ch, mp, w.address, now=t)
    assert ch.next_difficulty() == ch.tip.header.difficulty + 1


def test_save_and_load(tmp_path, net):
    ch, mp, a, b = net
    mp.add(create(a, b.address, 7, 1, 0), ch)
    mine_to(ch, mp, a.address)
    ch.save(tmp_path / "c.json")
    ch2 = Blockchain.load(tmp_path / "c.json")
    assert ch2.tip.hash == ch.tip.hash and ch2.balance(b.address) == 7


def test_tampered_amount_detected(net):
    ch, mp, a, b = net
    mp.add(create(a, b.address, 7, 1, 0), ch)
    mine_to(ch, mp, a.address)
    mine_to(ch, mp, a.address)
    ch.blocks[2].txs[1].amount = 700
    ok, why = ch.validate()
    assert not ok


def test_tampered_with_rehash_breaks_link(net):
    ch, mp, a, b = net
    mine_to(ch, mp, a.address)
    mine_to(ch, mp, a.address)
    blk = ch.blocks[2]
    blk.txs[0].recipient = b.address              # перенаправляємо винагороду і перераховуємо цей блок
    blk.header.merkle_root = merkle_root([t.txid for t in blk.txs])
    blk.header.nonce = 0
    mine(blk.header)
    ok, why = ch.validate()
    assert not ok and "prev_hash" in why and "блок 3" in why


def test_double_spend_and_replay(net):
    ch, mp, a, b = net
    c = Wallet()
    assert mp.add(create(a, b.address, 49, 1, 0), ch)[0]
    assert not mp.add(create(a, c.address, 49, 1, 1), ch)[0]       # друга на весь баланс
    tx = list(mp.txs.values())[0]
    mine_to(ch, mp, a.address)
    assert "дублікат" in mp.add(tx, ch)[1]                          # повтор підтвердженої


def test_fork_choice_and_return_to_mempool(net):
    ch, mp, a, b = net
    other = Blockchain(copy.deepcopy(ch.blocks))
    other_mp = Mempool()
    tx = create(a, b.address, 5, 1, 0)
    mp.add(tx, ch)
    mine_to(ch, mp, a.address)                        # наш ланцюг: +1 блок з tx
    mine_to(other, other_mp, b.address)               # чужий: +2 блоки без tx
    mine_to(other, other_mp, b.address)
    ok, msg = ch.try_replace(other.blocks, mp)
    assert ok and ch.tip.hash == other.tip.hash
    assert tx.txid in mp.txs                          # транзакція з відкинутого блоку повернулася


def test_shorter_or_invalid_chain_rejected(net):
    ch, mp, a, b = net
    mine_to(ch, mp, a.address)
    short = Blockchain(copy.deepcopy(ch.blocks[:2]))
    assert not ch.try_replace(short.blocks, mp)[0]
    bad = Blockchain(copy.deepcopy(ch.blocks))
    mine_to(bad, Mempool(), a.address)
    bad.blocks[-1].txs[0].amount = 10 ** 6
    assert "некоректний" in ch.try_replace(bad.blocks, mp)[1]


def test_block_size_and_fee_priority(net):
    ch, mp, a, b = net
    for i in range(C.MAX_BLOCK_TXS + 5):
        mp.add(create(a, b.address, 1, 1 if i < 10 else 0, i), ch)
    blk = ch.build_block(a.address, mp)
    assert len(blk.txs) - 1 == C.MAX_BLOCK_TXS


def test_coinbase_reward_cannot_be_inflated(net):
    ch, mp, a, b = net
    blk = ch.build_block(a.address, mp)
    blk.txs[0].amount = 1000
    blk.header.merkle_root = merkle_root([t.txid for t in blk.txs])
    mine(blk.header)
    with pytest.raises(ChainError, match="винагорода"):
        ch.add_block(blk)
