"""Власна реалізація дерева Меркла: корінь, доказ включення, перевірка доказу."""
from .crypto import sha256


def _parent(a: str, b: str) -> str:
    return sha256(bytes.fromhex(a) + bytes.fromhex(b))


def merkle_root(leaves):
    if not leaves:
        return sha256(b"")
    level = list(leaves)
    while len(level) > 1:
        if len(level) % 2:                 # непарна кількість – останній хеш дублюється
            level.append(level[-1])
        level = [_parent(level[i], level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def merkle_proof(leaves, index):
    """Список (сусідній хеш, сусід праворуч?) від листка до кореня."""
    proof, level, i = [], list(leaves), index
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        sib = i + 1 if i % 2 == 0 else i - 1
        proof.append((level[sib], i % 2 == 0))
        level = [_parent(level[k], level[k + 1]) for k in range(0, len(level), 2)]
        i //= 2
    return proof


def verify_proof(leaf, proof, root) -> bool:
    h = leaf
    for sib, right in proof:
        h = _parent(h, sib) if right else _parent(sib, h)
    return h == root
