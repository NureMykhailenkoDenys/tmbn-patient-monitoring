"""Транзакція: відправник, отримувач, сума, комісія, nonce, публічний ключ і підпис."""
from dataclasses import asdict, dataclass

from .crypto import address_of, canonical, sha256, verify

COINBASE = "0" * 40


@dataclass
class Transaction:
    sender: str
    recipient: str
    amount: int
    fee: int
    nonce: int
    public_key: str = ""
    signature: str = ""

    def payload(self) -> bytes:
        """Байти, які підписуються: усі поля, крім підпису. Підпис прив'язаний саме до цих значень."""
        return canonical({"sender": self.sender, "recipient": self.recipient, "amount": self.amount,
                          "fee": self.fee, "nonce": self.nonce, "public_key": self.public_key})

    @property
    def txid(self) -> str:
        return sha256(self.payload())

    @property
    def is_coinbase(self) -> bool:
        return self.sender == COINBASE

    @property
    def size(self) -> int:
        return len(canonical(self.to_dict()))

    def sign(self, wallet):
        self.public_key = wallet.public_hex
        self.signature = wallet.sign(self.payload())
        return self

    def signature_ok(self) -> bool:
        if self.is_coinbase:
            return True
        return address_of(self.public_key) == self.sender and verify(self.public_key, self.signature, self.payload())

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**d)


def create(wallet, recipient, amount, fee, nonce) -> Transaction:
    return Transaction(wallet.address, recipient, int(amount), int(fee), int(nonce)).sign(wallet)


def coinbase(miner: str, amount: int, height: int) -> Transaction:
    # nonce = номер блоку, щоб винагороди різних блоків мали різні txid
    return Transaction(COINBASE, miner, amount, 0, height)
