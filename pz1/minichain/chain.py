"""Блок, ланцюг, Proof of Work, коригування складності, повна перевірка, мемпул і вибір гілки."""
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from .crypto import canonical, sha256
from .merkle import merkle_root
from .transaction import Transaction, coinbase

REWARD = 50                # фіксована винагорода майнеру
ADJUST_EVERY = 10          # K: коригування складності кожні 10 блоків
TARGET_BLOCK_TIME = 10.0   # бажаний середній час блоку, с
INITIAL_DIFFICULTY = 3     # кількість шістнадцяткових нулів на початку хешу
MAX_BLOCK_TXS = 20         # обмеження розміру блоку (без транзакції-винагороди)
GENESIS_TIME = 1_735_689_600.0


@dataclass
class Header:
    index: int
    timestamp: float
    prev_hash: str
    merkle_root: str
    difficulty: int
    nonce: int = 0

    def hash(self) -> str:
        return sha256(canonical(asdict(self)))


@dataclass
class Block:
    header: Header
    txs: List[Transaction] = field(default_factory=list)

    @property
    def hash(self):
        return self.header.hash()

    def to_dict(self):
        return {"header": asdict(self.header), "txs": [t.to_dict() for t in self.txs], "hash": self.hash}

    @classmethod
    def from_dict(cls, d):
        return cls(Header(**d["header"]), [Transaction.from_dict(t) for t in d["txs"]])


def meets(h: str, difficulty: int) -> bool:
    return h.startswith("0" * difficulty)


def work(difficulty: int) -> int:
    """Очікувана кількість спроб хешування для знаходження блоку: 16^d."""
    return 16 ** difficulty


def mine(header: Header, stop=None) -> Header:
    """Підбір nonce, доки хеш заголовка не почнеться з difficulty нулів."""
    while not meets(header.hash(), header.difficulty):
        header.nonce += 1
        if stop and header.nonce % 5000 == 0 and stop():
            raise InterruptedError
    return header


def genesis() -> Block:
    h = Header(0, GENESIS_TIME, "0" * 64, merkle_root([]), INITIAL_DIFFICULTY, 0)
    return Block(mine(h), [])


class ChainError(Exception):
    pass


class State:
    """Баланси та останні nonce, отримані повторним проходом по ланцюгу."""

    def __init__(self):
        self.balance, self.nonce, self.txids = {}, {}, set()

    def apply(self, tx: Transaction, check=True):
        if tx.txid in self.txids:
            raise ChainError(f"повтор транзакції {tx.txid[:12]}")
        if not tx.is_coinbase:
            if check:
                if not tx.signature_ok():
                    raise ChainError(f"неправильний підпис {tx.txid[:12]}")
                if tx.amount <= 0 or tx.fee < 0:
                    raise ChainError("сума має бути додатною, комісія – невід'ємною")
                if tx.nonce != self.nonce.get(tx.sender, -1) + 1:
                    raise ChainError(f"неправильний nonce {tx.nonce} для {tx.sender[:10]}")
                if self.balance.get(tx.sender, 0) < tx.amount + tx.fee:
                    raise ChainError(f"недостатньо коштів у {tx.sender[:10]}")
            self.balance[tx.sender] = self.balance.get(tx.sender, 0) - tx.amount - tx.fee
            self.nonce[tx.sender] = tx.nonce
        self.balance[tx.recipient] = self.balance.get(tx.recipient, 0) + tx.amount
        self.txids.add(tx.txid)


class Blockchain:
    def __init__(self, blocks=None):
        self.blocks: List[Block] = blocks or [genesis()]

    # ---------- складність ----------
    def next_difficulty(self, blocks=None) -> int:
        b = blocks if blocks is not None else self.blocks
        last = b[-1].header
        if len(b) % ADJUST_EVERY or len(b) < ADJUST_EVERY + 1:
            return last.difficulty
        span = last.timestamp - b[-ADJUST_EVERY - 1].header.timestamp
        avg = span / ADJUST_EVERY
        if avg < TARGET_BLOCK_TIME / 2:
            return last.difficulty + 1          # блоки занадто швидкі
        if avg > TARGET_BLOCK_TIME * 2 and last.difficulty > 1:
            return last.difficulty - 1          # занадто повільні
        return last.difficulty

    # ---------- стан ----------
    def state(self, upto=None) -> State:
        st = State()
        for blk in self.blocks[:upto]:
            for tx in blk.txs:
                st.apply(tx, check=False)
        return st

    def balance(self, addr) -> int:
        return self.state().balance.get(addr, 0)

    @property
    def tip(self) -> Block:
        return self.blocks[-1]

    @property
    def total_work(self) -> int:
        return sum(work(b.header.difficulty) for b in self.blocks)

    # ---------- перевірка ----------
    @staticmethod
    def validate_block(blk: Block, prev: Block, st: State, expected_difficulty: int):
        h = blk.header
        if h.index != prev.header.index + 1:
            raise ChainError(f"блок {h.index}: неправильний номер")
        if h.prev_hash != prev.hash:
            raise ChainError(f"блок {h.index}: prev_hash не збігається з хешем блоку {prev.header.index}")
        if h.difficulty != expected_difficulty:
            raise ChainError(f"блок {h.index}: складність {h.difficulty}, очікувалася {expected_difficulty}")
        if not meets(blk.hash, h.difficulty):
            raise ChainError(f"блок {h.index}: хеш не відповідає складності")
        if h.timestamp < prev.header.timestamp:
            raise ChainError(f"блок {h.index}: мітка часу раніша за попередній блок")
        if h.merkle_root != merkle_root([t.txid for t in blk.txs]):
            raise ChainError(f"блок {h.index}: корінь Меркла не збігається з транзакціями")
        if not blk.txs or not blk.txs[0].is_coinbase or any(t.is_coinbase for t in blk.txs[1:]):
            raise ChainError(f"блок {h.index}: перша транзакція має бути єдиною винагородою")
        if len(blk.txs) - 1 > MAX_BLOCK_TXS:
            raise ChainError(f"блок {h.index}: перевищено розмір блоку")
        fees = 0
        for tx in blk.txs[1:]:
            st.apply(tx)
            fees += tx.fee
        cb = blk.txs[0]
        if cb.amount != REWARD + fees or cb.nonce != h.index:
            raise ChainError(f"блок {h.index}: винагорода {cb.amount}, дозволено {REWARD + fees}")
        st.apply(cb)

    def validate(self, blocks=None):
        """Повна перевірка ланцюга за всіма правилами; повертає (True, '') або (False, причина)."""
        b = blocks or self.blocks
        try:
            if b[0].to_dict() != genesis().to_dict():
                raise ChainError("генезис-блок відрізняється")
            st = State()
            for i in range(1, len(b)):
                self.validate_block(b[i], b[i - 1], st, Blockchain.next_difficulty(self, b[:i]))
            return True, ""
        except ChainError as e:
            return False, str(e)

    # ---------- додавання ----------
    def add_block(self, blk: Block):
        st = self.state()
        self.validate_block(blk, self.tip, st, self.next_difficulty())
        self.blocks.append(blk)

    def build_block(self, miner, mempool, now=None) -> Block:
        """Блок-кандидат: транзакції з найбільшою комісією, що проходять перевірку стану."""
        st = self.state()
        chosen = []
        for tx in sorted(mempool.txs.values(), key=lambda t: (-t.fee, t.sender, t.nonce)):
            if len(chosen) >= MAX_BLOCK_TXS:
                break
            try:
                st.apply(tx)
                chosen.append(tx)
            except ChainError:
                continue
        # транзакції одного відправника мають іти за зростанням nonce
        chosen.sort(key=lambda t: (t.sender, t.nonce))
        idx = self.tip.header.index + 1
        cb = coinbase(miner, REWARD + sum(t.fee for t in chosen), idx)
        txs = [cb] + chosen
        h = Header(idx, max(now or time.time(), self.tip.header.timestamp), self.tip.hash,
                   merkle_root([t.txid for t in txs]), self.next_difficulty())
        return Block(h, txs)

    # ---------- збереження ----------
    def save(self, path):
        Path(path).write_text(json.dumps([b.to_dict() for b in self.blocks], ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path):
        p = Path(path)
        if not p.exists():
            return cls()
        c = cls([Block.from_dict(d) for d in json.loads(p.read_text(encoding="utf-8"))])
        ok, why = c.validate()
        if not ok:
            raise ChainError(f"файл ланцюга пошкоджено: {why}")
        return c

    # ---------- розгалуження ----------
    def try_replace(self, other_blocks, mempool):
        """Перехід на коректний ланцюг з більшою сумарною роботою; транзакції з відкинутих блоків – у мемпул."""
        ok, why = self.validate(other_blocks)
        if not ok:
            return False, f"чужий ланцюг некоректний: {why}"
        other_work = sum(work(b.header.difficulty) for b in other_blocks)
        if other_work <= self.total_work:
            return False, "чужий ланцюг не має більшої сумарної роботи"
        new_ids = {t.txid for b in other_blocks for t in b.txs}
        orphaned = [t for b in self.blocks for t in b.txs if t.txid not in new_ids and not t.is_coinbase]
        self.blocks = other_blocks
        mempool.revalidate(self)
        returned = [t for t in orphaned if mempool.add(t, self)[0]]
        return True, f"ланцюг замінено (робота {other_work} > попередньої), повернуто в мемпул: {len(returned)}"


class Mempool:
    def __init__(self):
        self.txs = {}

    def add(self, tx: Transaction, chain: Blockchain):
        """Чотири перевірки: підпис, баланс з урахуванням черги, nonce, дублікати."""
        if tx.is_coinbase:
            return False, "транзакцію-винагороду не можна надіслати в мемпул"
        if not tx.signature_ok():
            return False, "неправильний підпис"
        if tx.amount <= 0 or tx.fee < 0:
            return False, "сума має бути додатною, комісія – невід'ємною"
        st = chain.state()
        if tx.txid in self.txs or tx.txid in st.txids:
            return False, "дублікат: така транзакція вже є в черзі або в ланцюгу"
        pending = sorted((t for t in self.txs.values() if t.sender == tx.sender), key=lambda t: t.nonce)
        expected = st.nonce.get(tx.sender, -1) + 1 + len(pending)
        if tx.nonce != expected:
            return False, f"неправильний nonce {tx.nonce}, очікувався {expected}"
        spent = sum(t.amount + t.fee for t in pending)
        if st.balance.get(tx.sender, 0) - spent < tx.amount + tx.fee:
            return False, (f"недостатньо коштів: баланс {st.balance.get(tx.sender, 0)}, у черзі {spent}, "
                           f"потрібно {tx.amount + tx.fee}")
        self.txs[tx.txid] = tx
        return True, tx.txid

    def remove_confirmed(self, chain: Blockchain):
        ids = chain.state().txids
        self.txs = {k: v for k, v in self.txs.items() if k not in ids}

    def revalidate(self, chain: Blockchain):
        old, self.txs = sorted(self.txs.values(), key=lambda t: (t.sender, t.nonce)), {}
        for t in old:
            self.add(t, chain)
