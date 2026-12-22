"""Ключі, адреси, підписи (ECDSA secp256k1) і хешування."""
import hashlib
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> bytes:
    """Детермінована серіалізація: відсортовані ключі, без пробілів – ті самі дані дають ті самі байти."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class Wallet:
    def __init__(self, private_key=None):
        self.key = private_key or ec.generate_private_key(ec.SECP256K1())

    @property
    def public_hex(self) -> str:
        return self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.CompressedPoint).hex()

    @property
    def address(self) -> str:
        return address_of(self.public_hex)

    def sign(self, data: bytes) -> str:
        return self.key.sign(data, ec.ECDSA(hashes.SHA256())).hex()

    def to_pem(self) -> str:
        return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()).decode()

    @classmethod
    def from_pem(cls, pem: str):
        return cls(serialization.load_pem_private_key(pem.encode(), password=None))


def address_of(public_hex: str) -> str:
    """Адреса – перші 20 байт SHA-256 від стиснутого публічного ключа."""
    return sha256(bytes.fromhex(public_hex))[:40]


def verify(public_hex: str, signature_hex: str, data: bytes) -> bool:
    try:
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), bytes.fromhex(public_hex))
        pub.verify(bytes.fromhex(signature_hex), data, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False
