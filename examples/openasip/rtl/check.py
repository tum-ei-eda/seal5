# SPDX-License-Identifier: Apache-2.0
"""Emit a self-checking RV32 assembly program with independent reference values."""

from random import Random


def ror(x, n):
    n %= 32
    return ((x >> n) | (x << (32 - n))) & 0xFFFFFFFF


def cases(x, n):
    def sigma(a, b, c):
        return ror(x, a) ^ ror(x, b) ^ (x >> c)

    def big_sigma(a, b, c):
        return ror(x, a) ^ ror(x, b) ^ ror(x, c)

    yield "aes283xor", (x * 2) ^ (283 if x >> 7 == 1 else 0)
    yield "aes283xorb", (x * 2) ^ (283 if x >> 8 == 1 else 0)
    yield "reflect8", int(f"{x & 255:08b}"[::-1], 2)
    yield "reflect32", int(f"{x:032b}"[::-1], 2)
    for suffix in ("", "b"):
        yield "sha256sig0" + suffix, sigma(7, 18, 3)
        yield "sha256sig1" + suffix, sigma(17, 19, 10)
        yield "sha256sum0" + suffix, big_sigma(2, 13, 22)
        yield "sha256sum1" + suffix, big_sigma(6, 11, 25)
    yield "rotl32", ror(x, -n)
    yield "rotr32", ror(x, n)


rng = Random(42)
inputs = [0, 1, 0x7F, 0x80, 0xFF, 0x100, 0x180, 0x200, 0x80000080, 0xFFFFFFFF]
inputs.extend(rng.getrandbits(32) for _ in range(64))
print(".text\n.globl main\nmain:")
for i, word in enumerate(inputs):
    amount = i if i < 32 else (0xFFFFFFE0 | (i % 32))
    print(f"  li t0, {word}\n  li t1, {amount}")
    for op, expected in cases(word, amount):
        second = ", t1" if op.startswith("rot") else ""
        print(f"  seal5.oa.{op} t2, t0{second}")
        print(f"  li t3, {expected & 0xFFFFFFFF}")
        print("  beq t2, t3, 1f\n  li a0, 1\n  ret\n1:")
print("  li a0, 0\n  ret")
