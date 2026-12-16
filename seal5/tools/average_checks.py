# SPDX-License-Identifier: Apache-2.0
"""Check emitted RV32 average and full-word bitwise lowering with a bounded interpreter.

This validates semantics, not exact custom-instruction utilization. Unknown
instructions, memory accesses, or control flow fail closed. Only register and
register-broadcast average wrappers and full-word bitwise wrappers with the
scalar test ABI are supported.
"""

import argparse
import json
import random
import re
import sys


def average_spec(instruction):
    match = re.fullmatch(r"(?:SEAL5_)?CV_AVG(U?)(?:_(SC))?_([BH])", instruction)
    if match is None:
        return None
    unsigned, mode, width = match.groups()
    return {
        "function": "impl" + instruction,
        "bits": 8 if width == "B" else 16,
        "signed": not bool(unsigned),
        "mode": mode or "VV",
    }


def bitwise_spec(instruction):
    match = re.fullmatch(r"(?:SEAL5_)?CV_(AND|OR|XOR)_[BH]", instruction)
    if match is None:
        return None
    return {"function": "impl" + instruction, "bits": 8, "operation": match[1].lower()}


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


def signed_word(value):
    return (value & 0x7FFFFFFF) - (value & 0x80000000)


def execute(instructions, a, b):
    aliases = {"zero": "x0", "ra": "x1", "sp": "x2", "gp": "x3", "tp": "x4"}
    aliases.update({f"a{i}": f"x{10+i}" for i in range(8)})
    aliases.update({f"t{i}": f"x{5+i}" for i in range(3)})
    aliases.update({f"t{i}": f"x{25+i}" for i in range(3, 7)})
    aliases.update({"s0": "x8", "fp": "x8", "s1": "x9"})
    aliases.update({f"s{i}": f"x{16+i}" for i in range(2, 12)})
    registers = {"x0": 0, "x10": 0x1000, "x11": a, "x12": b}
    stores = []

    def reg(name):
        return aliases.get(name, name)

    def read(name):
        key = reg(name)
        if key not in registers:
            raise ValueError("Read of unknown register " + name)
        return registers[key]

    for op, args in instructions:
        if op == "ret":
            if args or len(stores) != 1 or stores[0][0] != 0x1000:
                raise ValueError("Expected exactly one output store followed by ret")
            return stores[0][1]
        if op == "sw":
            address = re.fullmatch(r"(-?\d+)\((\w+)\)", args[1]) if len(args) == 2 else None
            if address is None:
                raise ValueError("Unsupported store address")
            stores.append(((read(address[2]) + int(address[1])) & 0xFFFFFFFF, read(args[0])))
            continue
        bitwise = re.fullmatch(r"(?:seal5\.)?cv\.(and|or|xor)\.[bh]", op)
        custom = re.fullmatch(r"(?:seal5\.)?cv\.avg(u?)(?:\.(sc))?\.([bh])", op)
        if custom and len(args) == 3:
            unsigned, mode, width = custom.groups()
            value = reference(
                read(args[1]), read(args[2]), 8 if width == "b" else 16, not bool(unsigned), "SC" if mode else "VV"
            )
        elif bitwise and len(args) == 3:
            left, right = read(args[1]), read(args[2])
            value = {"and": left & right, "or": left | right, "xor": left ^ right}[bitwise[1]]
        elif op == "mv" and len(args) == 2:
            value = read(args[1])
        elif op == "lui" and len(args) == 2:
            value = int(args[1], 0) << 12
        elif op in ("slli", "srli", "srai", "addi", "andi", "ori", "xori") and len(args) == 3:
            left, imm = read(args[1]), int(args[2], 0)
            if op == "slli":
                value = left << (imm & 31)
            elif op == "srli":
                value = left >> (imm & 31)
            elif op == "srai":
                value = signed_word(left) >> (imm & 31)
            elif op == "addi":
                value = left + imm
            elif op == "andi":
                value = left & imm
            elif op == "ori":
                value = left | imm
            else:
                value = left ^ imm
        elif op in ("add", "sub", "and", "or", "xor") and len(args) == 3:
            left, right = read(args[1]), read(args[2])
            if op == "add":
                value = left + right
            elif op == "sub":
                value = left - right
            elif op == "and":
                value = left & right
            elif op == "or":
                value = left | right
            else:
                value = left ^ right
        else:
            raise ValueError("Unsupported average lowering instruction: " + op)
        if reg(args[0]) != "x0":
            registers[reg(args[0])] = value & 0xFFFFFFFF
    raise ValueError("Missing ret")


def check_selection(contents, spec):
    function = re.escape(spec["function"])
    match = re.search(r"(?m)^" + function + r":[^\n]*\n.*?(?=^\s*\.Lfunc_end|^\s*\.size|\Z)", contents, re.S)
    if match is None:
        raise ValueError("Missing selected function")
    instructions = []
    for line in match.group().splitlines()[1:]:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parsed = re.fullmatch(r"([\w.]+)(?:\s+(.*))?", line)
        if parsed is None:
            raise ValueError("Unsupported control flow or assembly: " + line)
        instructions.append((parsed[1], [arg.strip() for arg in parsed[2].split(",")] if parsed[2] else []))
    bits = spec["bits"]
    lane_values = [0, 1, 1 << (bits - 2), (1 << (bits - 1)) - 1, 1 << (bits - 1), (1 << bits) - 2, (1 << bits) - 1]
    words = [sum(v << (lane * bits) for lane in range(32 // bits)) for v in lane_values]
    cases = [(a, b) for a in words for b in words]
    randomizer = random.Random(0x415647)
    cases += [(randomizer.getrandbits(32), randomizer.getrandbits(32)) for _ in range(128)]
    for a, b in cases:
        if "operation" in spec:
            expected = {"and": a & b, "or": a | b, "xor": a ^ b}[spec["operation"]]
        else:
            expected = reference(a, b, bits, spec["signed"], spec["mode"])
        actual = execute(instructions, a, b)
        if actual != expected:
            raise ValueError(f"Lowering mismatch for {a:#x}/{b:#x}: {actual:#x} != {expected:#x}")
    return len(cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=json.loads)
    args = parser.parse_args()
    count = check_selection(sys.stdin.read(), args.spec)
    print(f"PASS: {count} emitted-assembly semantic cases")


if __name__ == "__main__":
    main()
