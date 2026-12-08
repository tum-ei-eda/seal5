# SPDX-License-Identifier: Apache-2.0
"""Check average helper IR against independent truncated-lane ISA semantics."""

import argparse
from pathlib import Path
import random
import re
import subprocess


def reference(a, b, bits, signed, mode):
    mask = (1 << bits) - 1
    result = 0
    for lane in range(32 // bits):
        left = (a >> (lane * bits)) & mask
        right = (b >> (lane * bits)) & mask if mode == "VV" else b & mask
        total = (left + right) & mask
        if signed and total & (1 << (bits - 1)):
            total -= 1 << bits
        result |= ((total >> 1) & mask) << (lane * bits)
    return result


def word(value):
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value & 0x80000000 else value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--opt", default="opt")
    parser.add_argument("--random-cases", type=int, default=128)
    args = parser.parse_args()
    randomizer = random.Random(0x415647)
    pieces = ["declare void @llvm.assume(i1)"]
    checks = {}
    for path in sorted(args.directory.glob("*CV_AVG*.ll")):
        match = re.fullmatch(r"(?:SEAL5_)?CV_AVG(U?)(?:_(SC|SCI))?_([BH])", path.stem)
        if match is None:
            continue
        unsigned, mode, width = match.groups()
        mode = mode or "VV"
        bits = 8 if width == "B" else 16
        signed = not unsigned
        text = path.read_text()
        bodies = re.findall(r"define void @impl.*?^}", text, re.M | re.S)
        assert len(bodies) == 1, path
        pieces.append(re.sub(r", ![\w.]+ !\d+", "", re.sub(r" #\d+", "", bodies[0])))
        lane_mask = (1 << bits) - 1
        lane_values = [0, 1, (1 << (bits - 2)), (1 << (bits - 1)) - 1, 1 << (bits - 1), lane_mask - 1, lane_mask]
        replicated = [sum(v << (lane * bits) for lane in range(32 // bits)) for v in lane_values]
        cases = [(a, b) for a in replicated for b in replicated]
        cases += [(randomizer.getrandbits(32), randomizer.getrandbits(32)) for _ in range(args.random_cases)]
        if mode == "SCI":
            immediates = range(-32, 32) if signed else range(64)
            cases = [(a, b) for a in replicated for b in immediates]
        for index, (a, b) in enumerate(cases):
            name = f"check_{path.stem}_{index}"
            checks[name] = word(reference(a, b, bits, signed, mode))
            b_arg = f"i32 {word(b)}" if mode == "SCI" else "ptr %rs2"
            pieces.append(
                f"""define i32 @{name}() {{
  %rd = alloca i32
  %rs1 = alloca i32
  %rs2 = alloca i32
  store i32 {word(a)}, ptr %rs1
  store i32 {word(b)}, ptr %rs2
  call void @impl{path.stem}(ptr %rd, ptr %rs1, {b_arg})
  %result = load i32, ptr %rd
  ret i32 %result
}}"""
            )
    assert len({name.rsplit("_", 1)[0] for name in checks}) == 12, "Expected all 12 average forms"
    result = subprocess.run(
        [args.opt, "-S", "-passes=default<O2>", "-o", "-"],
        input="\n".join(pieces),
        text=True,
        capture_output=True,
        check=True,
    )
    for name, expected in checks.items():
        body = re.search(r"define [^@]*@" + name + r"\(\).*?^}", result.stdout, re.M | re.S).group()
        value = re.search(r"ret i32 (-?\d+)", body)
        if value is None or int(value[1]) != expected:
            raise AssertionError(f"{name}: expected {expected}; got {body}")
    print(f"PASS: {len(checks)} semantic cases covering all 12 signed/unsigned average forms")


if __name__ == "__main__":
    main()
