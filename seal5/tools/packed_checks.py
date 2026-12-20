# SPDX-License-Identifier: Apache-2.0
"""Validate emitted RV32 packed-instruction semantics with a bounded interpreter.

The reference follows the pinned CORE-V ISA manual and cv32e40p ALU/multiplier
RTL. The scalar test ABI is (output pointer, source1 value, optional source2
value); preserved destination bits are initialized independently. Only the
output word and a bounded stack region may be accessed. Unknown instructions,
control flow and memory accesses fail closed. Selection coverage is reported
separately from semantic acceptance. This is not target ISS/RTL execution.
"""

import argparse
import json
import random
import re
import sys

MASK = 0xFFFFFFFF
PACKED_INSTRUCTIONS = (
    "CV_ABS_B",
    "CV_ABS_H",
    "CV_AND_SCI_B",
    "CV_AND_SCI_H",
    "CV_AND_SC_B",
    "CV_AND_SC_H",
    "CV_CPLXCONJ",
    "CV_CPLXMUL_I",
    "CV_CPLXMUL_I_DIV2",
    "CV_CPLXMUL_I_DIV4",
    "CV_CPLXMUL_I_DIV8",
    "CV_CPLXMUL_R",
    "CV_CPLXMUL_R_DIV2",
    "CV_CPLXMUL_R_DIV4",
    "CV_CPLXMUL_R_DIV8",
    "CV_EXTRACT",
    "CV_MAXU_B",
    "CV_MAXU_H",
    "CV_MAXU_SCI_B",
    "CV_MAXU_SCI_H",
    "CV_MAXU_SC_B",
    "CV_MAXU_SC_H",
    "CV_MAX_B",
    "CV_MAX_H",
    "CV_MAX_SCI_B",
    "CV_MAX_SCI_H",
    "CV_MAX_SC_B",
    "CV_MAX_SC_H",
    "CV_MINU_B",
    "CV_MINU_H",
    "CV_MINU_SCI_B",
    "CV_MINU_SCI_H",
    "CV_MINU_SC_B",
    "CV_MINU_SC_H",
    "CV_MIN_B",
    "CV_MIN_H",
    "CV_MIN_SCI_B",
    "CV_MIN_SCI_H",
    "CV_MIN_SC_B",
    "CV_MIN_SC_H",
    "CV_OR_SCI_B",
    "CV_OR_SCI_H",
    "CV_OR_SC_B",
    "CV_OR_SC_H",
    "CV_PACK",
    "CV_PACKHI_B",
    "CV_PACKLO_B",
    "CV_PACK_H",
    "CV_SHUFFLE2_B",
    "CV_SHUFFLE2_H",
    "CV_SHUFFLEI0_SCI_B",
    "CV_SHUFFLEI1_SCI_B",
    "CV_SHUFFLEI2_SCI_B",
    "CV_SHUFFLEI3_SCI_B",
    "CV_SHUFFLE_B",
    "CV_SHUFFLE_H",
    "CV_SHUFFLE_SCI_H",
    "CV_SLL_B",
    "CV_SLL_H",
    "CV_SLL_SCI_B",
    "CV_SLL_SCI_H",
    "CV_SLL_SC_B",
    "CV_SLL_SC_H",
    "CV_SRA_B",
    "CV_SRA_H",
    "CV_SRA_SCI_B",
    "CV_SRA_SCI_H",
    "CV_SRA_SC_B",
    "CV_SRA_SC_H",
    "CV_SRL_B",
    "CV_SRL_H",
    "CV_SRL_SCI_B",
    "CV_SRL_SCI_H",
    "CV_SRL_SC_B",
    "CV_SRL_SC_H",
    "CV_SUBROTMJ",
    "CV_SUBROTMJ_DIV2",
    "CV_SUBROTMJ_DIV4",
    "CV_SUBROTMJ_DIV8",
    "CV_XOR_SCI_B",
    "CV_XOR_SCI_H",
    "CV_XOR_SC_B",
    "CV_XOR_SC_H",
)


def signed(v, b):
    v &= (1 << b) - 1
    return v - (1 << b) if v & (1 << (b - 1)) else v


def oracle(name, a, b, d, imm=0, offset=0, length=0):
    norm = re.fullmatch(r"CV_(ADD|SUB)(U?)(R?)N", name)
    mac = re.fullmatch(r"CV_MAC(HH)?([US])(R?)N", name)
    if norm or mac:
        if norm:
            op, unsigned, rounded = norm.groups()
            value = (a + b if op == "ADD" else a - b) & MASK
        else:
            high, sign, rounded = mac.groups()
            unsigned = sign == "U"
            x, y = (a >> 16, b >> 16) if high else (a & 65535, b & 65535)
            if not unsigned:
                x, y = signed(x, 16), signed(y, 16)
            value = (x * y + d) & MASK
        if rounded:
            value = (value + ((1 << imm) >> 1)) & MASK
        return ((value if unsigned else signed(value, 32)) >> imm) & MASK
    if name == "CV_EXTRACT":
        # CV32E40P ALU_BEXT uses arithmetic shift before mask/sign extension.
        return signed(signed(a, 32) >> offset, length + 1) & MASK
    if name.startswith("CV_CPLXMUL_"):
        a0, a1 = signed(a, 16), signed(a >> 16, 16)
        b0, b1 = signed(b, 16), signed(b >> 16, 16)
        shift = 15 + {"DIV2": 1, "DIV4": 2, "DIV8": 3}.get(name.rsplit("_", 1)[-1], 0)
        imag = name.startswith("CV_CPLXMUL_I")
        v = signed(a0 * b1 + a1 * b0 if imag else a0 * b0 - a1 * b1, 32)
        lane = (v >> shift) & 0xFFFF
        return (d & 0xFFFF) | (lane << 16) if imag else (d & 0xFFFF0000) | lane
    if name == "CV_CPLXCONJ":
        return (a & 0xFFFF) | ((-((a >> 16) & 0xFFFF) & 0xFFFF) << 16)
    if name.startswith("CV_SUBROTMJ"):
        shift = {"DIV2": 1, "DIV4": 2, "DIV8": 3}.get(name.rsplit("_", 1)[-1], 0)
        low = signed((a >> 16) - (b >> 16), 16) >> shift
        hi = signed((b & 0xFFFF) - (a & 0xFFFF), 16) >> shift
        return (low & 0xFFFF) | ((hi & 0xFFFF) << 16)
    if name.startswith("CV_PACK"):
        if name == "CV_PACK":
            return ((a & 0xFFFF) << 16) | (b & 0xFFFF)
        if name == "CV_PACK_H":
            return (a & 0xFFFF0000) | (b >> 16)
        if name == "CV_PACKHI_B":
            return ((a & 255) << 24) | ((b & 255) << 16) | (d & 0xFFFF)
        if name == "CV_PACKLO_B":
            return (d & 0xFFFF0000) | ((a & 255) << 8) | (b & 255)
    if name.startswith("CV_SHUFFLE"):
        bits = 16 if name.endswith("_H") else 8
        n = 32 // bits
        mask = (1 << bits) - 1
        result = 0
        is2 = name.startswith("CV_SHUFFLE2")
        isimm = "_SCI_" in name
        variant = re.search(r"SHUFFLEI([0-3])", name)
        for lane in range(n):
            if variant and lane == 3:
                index = int(variant[1])
            elif isimm:
                index = (imm >> (lane * (1 if bits == 16 else 2))) & (n - 1)
            else:
                index = (b >> (lane * bits)) & (n - 1)
            source = d if is2 and (b >> (lane * bits + (1 if bits == 16 else 2))) & 1 == 0 else a
            result |= ((source >> (index * bits)) & mask) << (lane * bits)
        return result
    bits = 16 if name.endswith("_H") else 8
    mask = (1 << bits) - 1
    family = name.split("_")[1]
    result = 0
    for lane in range(32 // bits):
        x = (a >> (bits * lane)) & mask
        y = (
            (imm if family in ("MINU", "MAXU", "SRL", "SRA", "SLL", "AVGU") else signed(imm, 6)) & mask
            if "_SCI_" in name
            else ((b >> (0 if "_SC_" in name else bits * lane)) & mask)
        )
        if family.startswith("CMP"):
            predicate = family[3:]
            unsigned = predicate.endswith("U")
            predicate = predicate.removesuffix("U")
            lhs = x if unsigned else signed(x, bits)
            if "_SCI_" in name:
                rhs = (imm & 63) if unsigned else signed(imm, 6)
            else:
                rhs = y if unsigned else signed(y, bits)
            truth = {
                "EQ": lhs == rhs,
                "NE": lhs != rhs,
                "GT": lhs > rhs,
                "GE": lhs >= rhs,
                "LT": lhs < rhs,
                "LE": lhs <= rhs,
            }[predicate]
            v = mask if truth else 0
        elif family == "ADD":
            v = x + y
        elif family == "SUB":
            v = x - y
        elif family in ("MIN", "MAX"):
            v = min(signed(x, bits), signed(y, bits)) if family == "MIN" else max(signed(x, bits), signed(y, bits))
        elif family in ("MINU", "MAXU"):
            v = min(x, y) if family == "MINU" else max(x, y)
        elif family == "SRL":
            v = x >> (y & (bits - 1))
        elif family == "SRA":
            v = signed(x, bits) >> (y & (bits - 1))
        elif family == "SLL":
            v = x << (y & (bits - 1))
        elif family == "OR":
            v = x | y
        elif family == "AND":
            v = x & y
        elif family == "XOR":
            v = x ^ y
        elif family == "ABS":
            v = abs(signed(x, bits))
        elif family in ("AVG", "AVGU"):
            total = (x + y) & mask
            v = (signed(total, bits) if family == "AVG" else total) >> 1
        else:
            raise ValueError(name)
        result |= (v & mask) << (bits * lane)
    return result


aliases = {"zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4, "s0": 8, "fp": 8, "s1": 9}
aliases.update({f"a{i}": 10 + i for i in range(8)})
aliases.update({f"t{i}": 5 + i for i in range(3)})
aliases.update({f"t{i}": 25 + i for i in range(3, 7)})
aliases.update({f"s{i}": 16 + i for i in range(2, 12)})
aliases.update({f"x{i}": i for i in range(32)})


def parse(text):
    instructions = []
    labels = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.endswith(":"):
            labels[line[:-1]] = len(instructions)
            continue
        if line.startswith("."):
            continue
        m = re.fullmatch(r"([\w.]+)(?:\s+(.*))?", line)
        assert m, line
        instructions.append((m[1], [a.strip() for a in m[2].split(",")] if m[2] else []))
    return instructions, labels


def execute(parsed, a, b, d):
    instructions, labels = parsed
    regs = [0] * 32
    regs[10:13] = [0x1000, a, b]
    regs[2] = 0x10000
    memory = {0x1000 + i: (d >> (8 * i)) & 255 for i in range(4)}
    written = set()
    pc = 0

    def read(n):
        return regs[aliases[n]]

    def put(n, v):
        if aliases[n]:
            regs[aliases[n]] = v & MASK

    for step in range(4096):
        if not 0 <= pc < len(instructions):
            raise ValueError("Escaped function")
        op, args = instructions[pc]
        pc += 1
        if op == "ret":
            assert regs[2] == 0x10000 and all(regs[i] == 0 for i in [8, 9, *range(18, 28)]), "ABI preservation"
            if not written:
                raise ValueError("Missing output writeback")
            return sum(memory[0x1000 + i] << (8 * i) for i in range(4))
        if op == "j":
            pc = labels[args[0]]
            continue
        if op in ("beqz", "bnez", "bgez", "bltz", "bgtz", "blez"):
            x = read(args[0])
            sx = signed(x, 32)
            take = {"beqz": x == 0, "bnez": x != 0, "bgez": sx >= 0, "bltz": sx < 0, "bgtz": sx > 0, "blez": sx <= 0}[
                op
            ]
            if take:
                pc = labels[args[1]]
            continue
        if op in ("beq", "bne", "blt", "bge", "bltu", "bgeu", "bgt", "ble", "bgtu", "bleu"):
            x, y = read(args[0]), read(args[1])
            sx, sy = signed(x, 32), signed(y, 32)
            take = {
                "beq": x == y,
                "bne": x != y,
                "blt": sx < sy,
                "bge": sx >= sy,
                "bltu": x < y,
                "bgeu": x >= y,
                "bgt": sx > sy,
                "ble": sx <= sy,
                "bgtu": x > y,
                "bleu": x <= y,
            }[op]
            if take:
                pc = labels[args[2]]
            continue
        if op in ("sw", "sh", "sb", "lw", "lh", "lhu", "lb", "lbu"):
            m = re.fullmatch(r"(-?\d+)\((\w+)\)", args[1])
            assert m, args
            address = (read(m[2]) + int(m[1])) & MASK
            width = 4 if op in ("sw", "lw") else 2 if op in ("sh", "lh", "lhu") else 1
            output = 0x1000 <= address <= 0x1004 - width
            if not (output or 0xF000 <= address <= 0x10000 - width):
                raise ValueError("Unexpected memory access")
            if op.startswith("s"):
                if output:
                    written.update(range(address, address + width))
                for i in range(width):
                    memory[address + i] = (read(args[0]) >> (8 * i)) & 255
            else:
                value = sum(memory[address + i] << (8 * i) for i in range(width))
                put(args[0], signed(value, width * 8) if op in ("lh", "lb") else value)
            continue
        if op.startswith(("seal5.cv.", "cv.")):
            name = "CV_" + op.split("cv.", 1)[1].replace(".", "_").upper()
            x = read(args[1])
            old = read(args[0])
            y = 0
            if name == "CV_EXTRACT":
                value = oracle(name, x, 0, old, offset=int(args[3], 0), length=int(args[2], 0))
            elif re.fullmatch(r"CV_(?:(?:ADD|SUB)U?R?N|MAC(?:HH)?[US]R?N)", name):
                value = oracle(name, x, read(args[2]), old, imm=int(args[3], 0))
            elif "_SCI_" in name:
                value = oracle(name, x, 0, old, imm=int(args[2], 0) & 63)
            else:
                if len(args) == 3:
                    y = read(args[2])
                value = oracle(name, x, y, old)
            put(args[0], value)
            continue
        if op in ("li", "lui"):
            value = int(args[1], 0) << (12 if op == "lui" else 0)
        elif op in ("mv", "neg", "not", "seqz", "snez", "sext.b", "sext.h", "zext.b", "zext.h", "sgtz"):
            x = read(args[1])
            value = {
                "mv": lambda: x,
                "neg": lambda: -x,
                "not": lambda: ~x,
                "seqz": lambda: int(x == 0),
                "snez": lambda: int(x != 0),
                "sext.b": lambda: signed(x, 8),
                "sext.h": lambda: signed(x, 16),
                "zext.h": lambda: x & 65535,
                "zext.b": lambda: x & 255,
                "sgtz": lambda: int(signed(x, 32) > 0),
            }[op]()
        elif op in ("addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti", "sltiu"):
            x, y = read(args[1]), int(args[2], 0)
            value = {
                "addi": lambda: x + y,
                "andi": lambda: x & y,
                "ori": lambda: x | y,
                "xori": lambda: x ^ y,
                "slli": lambda: x << (y & 31),
                "srli": lambda: x >> (y & 31),
                "srai": lambda: signed(x, 32) >> (y & 31),
                "slti": lambda: int(signed(x, 32) < y),
                "sltiu": lambda: int(x < (y & MASK)),
            }[op]()
        elif op in (
            "add",
            "sub",
            "and",
            "or",
            "xor",
            "sll",
            "srl",
            "sra",
            "slt",
            "sltu",
            "mul",
            "min",
            "max",
            "minu",
            "maxu",
        ):
            x, y = read(args[1]), read(args[2])
            sx, sy = signed(x, 32), signed(y, 32)
            value = {
                "add": lambda: x + y,
                "sub": lambda: x - y,
                "and": lambda: x & y,
                "or": lambda: x | y,
                "xor": lambda: x ^ y,
                "sll": lambda: x << (y & 31),
                "srl": lambda: x >> (y & 31),
                "sra": lambda: sx >> (y & 31),
                "slt": lambda: int(sx < sy),
                "sltu": lambda: int(x < y),
                "mul": lambda: x * y,
                "min": lambda: min(sx, sy),
                "max": lambda: max(sx, sy),
                "minu": lambda: min(x, y),
                "maxu": lambda: max(x, y),
            }[op]()
        else:
            raise ValueError("Unsupported instruction " + op)
        put(args[0], value)
    raise ValueError("Step limit exceeded")


def packed_spec(instruction, constant_inputs=False):
    name = instruction.removeprefix("SEAL5_")
    if constant_inputs and re.fullmatch(r"CV_(?:(?:ADD|SUB)U?R?N|MAC(?:HH)?[US]N)", name):
        return {"instruction": name, "function": "impl" + instruction, "specialized": True}
    if constant_inputs and re.fullmatch(r"CV_(?:ADD|SUB|AVG|AVGU|CMP(?:EQ|NE|GTU?|GEU?|LTU?|LEU?))_SCI_[BH]", name):
        return {"instruction": name, "function": "impl" + instruction, "specialized": True}
    average = re.fullmatch(r"CV_AVGU?_(?:SC_)?[BH]", name)
    bitwise = re.fullmatch(r"CV_(?:AND|OR|XOR)_[BH]", name)
    if name not in PACKED_INSTRUCTIONS and average is None and bitwise is None:
        return None
    if name in ("CV_XOR_SCI_H", "CV_SHUFFLE_SCI_H"):
        return {"instruction": name, "function": "impl" + instruction, "specialized": True}
    if "_SCI_" in name or name == "CV_EXTRACT":
        return None  # Immediate specialization has separate variant coverage.
    return {"instruction": name, "function": "impl" + instruction}


def selection_required(instruction, imm):
    """Zero-shift normalized add/sub is ordinary scalar arithmetic."""
    return not (imm == 0 and re.fullmatch(r"CV_(?:ADD|SUB)U?R?N", instruction))


def check_selection(contents, spec):
    if spec.get("specialized"):
        functions = spec.get("functions", [])
        if not functions:
            raise ValueError("Missing immediate specialization inventory")
        results = []
        for name in functions:
            suffix = name.removeprefix(spec["function"] + "_")
            if not re.fullmatch(r"n?\d+", suffix):
                raise ValueError("Invalid immediate specialization " + name)
            imm = -int(suffix[1:]) if suffix.startswith("n") else int(suffix)
            child = dict(spec, function=name, specialized=False, imm=imm, require_selection=True)
            results.append(check_selection(contents, child))
        return {
            "cases": sum(r["cases"] for r in results),
            "variants": len(results),
            "selection_required_variants": sum(r["selection_required"] for r in results),
            "selection_not_required_variants": sum(not r["selection_required"] for r in results),
            "exact_variants": sum(r["selection_required"] and r["exact_instruction_selected"] for r in results),
            "equivalent_variants": sum(
                r["selection_required"] and not r["exact_instruction_selected"] for r in results
            ),
            "exact_instruction_selected": all(r["exact_instruction_selected"] for r in results),
        }
    function = re.escape(spec["function"])
    match = re.search(r"(?m)^" + function + r":[^\n]*\n.*?(?=^\s*\.Lfunc_end|^\s*\.size|\Z)", contents, re.S)
    if match is None:
        raise ValueError("Missing selected packed function")
    parsed = parse(match.group())
    boundaries = [0, 1, 0xFFFFFFFF, 0x80008000, 0x7FFF7FFF, 0x80808080, 0x7F7F7F7F]
    vectors = [
        (a, b, boundaries[(i + j) % len(boundaries)])
        for i, a in enumerate(boundaries)
        for j, b in enumerate(boundaries)
    ]
    randomizer = random.Random(480505)
    vectors += [
        (randomizer.getrandbits(32), randomizer.getrandbits(32), randomizer.getrandbits(32)) for _ in range(128)
    ]
    if "imm" in spec:
        bits = 16 if spec["instruction"].endswith("_H") else 8
        mask = (1 << bits) - 1
        # Comparison thresholds need targeted values; random words alone can
        # miss an off-by-one immediate in an otherwise valid alternative.
        imm = spec["imm"]
        for value in (imm - 1, imm, imm + 1, 0, mask, 1 << (bits - 1), (1 << (bits - 1)) - 1):
            packed = sum((value & mask) << lane for lane in range(0, 32, bits))
            vectors.extend([(packed, 0, 0), (packed ^ mask, MASK, MASK)])
    for a, b, d in vectors:
        expected = oracle(spec["instruction"], a, b, d, imm=spec.get("imm", 0))
        actual = execute(parsed, a, b, d)
        if actual != expected:
            raise ValueError(f"Packed mismatch for {a:#x}/{b:#x}/{d:#x}: {actual:#x} != {expected:#x}")
    expected_op = "seal5.cv." + spec["instruction"].removeprefix("CV_").lower().replace("_", ".")
    exact = any(op.lower() == expected_op for op, _args in parsed[0])
    required = selection_required(spec["instruction"], spec.get("imm"))
    if spec.get("require_selection") and required and not exact:
        imm = spec["imm"]
        identity = (spec["instruction"] == "CV_XOR_SCI_H" and imm == 0) or (
            spec["instruction"] == "CV_SHUFFLE_SCI_H" and imm & 3 == 2
        )
        alternatives = set()
        normalized = re.fullmatch(r"CV_((?:ADD|SUB)U?|MAC(?:HH)?[US])N", spec["instruction"])
        if normalized and imm == 0:
            # Rounding contributes zero at shift zero. Check all operands,
            # wrapping arithmetic and preserved accumulator via the oracle.
            alternatives.add("seal5.cv." + normalized[1].lower() + "rn")
            if normalized[1].startswith(("ADD", "SUB")):
                stem = normalized[1][:3].lower()
                alternatives.update({"seal5.cv." + stem + "rn", "seal5.cv." + stem + "urn"})
        if re.fullmatch(r"CV_(?:ADD|SUB)_SCI_[BH]", spec["instruction"]):
            identity |= imm == 0
            # Negating a representable immediate exchanges packed add/sub.
            # The interpreter checks the actual immediate and operands below.
            family = "sub" if "_ADD_" in spec["instruction"] else "add"
            alternatives.add("seal5.cv." + family + ".sci." + spec["instruction"][-1].lower())
            alternatives.add("seal5.cv." + family + ".sc." + spec["instruction"][-1].lower())
        if re.fullmatch(r"CV_CMP(?:EQ|NE|GTU?|GEU?|LTU?|LEU?)_SCI_[BH]", spec["instruction"]):
            # LLVM may adjust the threshold and exchange < with <=, etc.
            # Acceptance still requires the correct lane-wise result above.
            alternatives.update(
                op.lower()
                for op, _ in parsed[0]
                if op.lower().startswith("seal5.cv.cmp") and op.lower().endswith("." + spec["instruction"][-1].lower())
            )
            identity |= imm == 0 and spec["instruction"].split("_")[1] in ("CMPLTU", "CMPGEU")
            if ("_CMPLT_" in spec["instruction"] and imm == 0) or ("_CMPLE_" in spec["instruction"] and imm == -1):
                # Sign masks are arithmetic lane shifts by lane-width minus one.
                alternatives.add("seal5.cv.sra.sci." + spec["instruction"][-1].lower())
        if re.fullmatch(r"CV_AVGU?_SCI_[BH]", spec["instruction"]):
            alternatives.add(expected_op.replace(".sci.", ".sc."))
        if re.fullmatch(r"CV_AVGU?_SCI_[BH]", spec["instruction"]) and imm == 0:
            # Averaging with zero is a lane-wise shift, verified above.
            identity = True
            alternatives.update(
                op.lower() for op, _ in parsed[0] if op.lower().startswith(("seal5.cv.sra", "seal5.cv.srl"))
            )
        if spec["instruction"] == "CV_XOR_SCI_H" and imm == -1:
            alternatives.add("seal5.cv.xor.sci.b")
        if spec["instruction"] == "CV_SHUFFLE_SCI_H":
            alternatives.update(
                {0: ["seal5.cv.pack"], 1: ["seal5.cv.shufflei1.sci.b"], 3: ["seal5.cv.pack.h"]}.get(imm & 3, [])
            )
        if not identity and not any(op.lower() in alternatives for op, _ in parsed[0]):
            raise ValueError("Missing expected instruction or validated equivalent in " + spec["function"])
    return {"cases": len(vectors), "exact_instruction_selected": exact, "selection_required": required}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=json.loads)
    args = parser.parse_args()
    result = check_selection(sys.stdin.read(), args.spec)
    if "variants" in result:
        print(
            f"Variants: {result['variants']}; exact: {result['exact_variants']}; "
            f"validated equivalents: {result['equivalent_variants']}; "
            f"selection required: {result['selection_required_variants']}; "
            f"selection not required: {result['selection_not_required_variants']}"
        )
    print(
        f"PASS: {result['cases']} emitted-assembly semantic cases; "
        f"exact instruction selected: {result['exact_instruction_selected']}"
    )


if __name__ == "__main__":
    main()
