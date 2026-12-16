# SPDX-License-Identifier: Apache-2.0
"""Validate CORE-V vector comparison selection, including operand provenance.

Only symmetric vector/vector forms are covered. Scalar and immediate broadcast
forms deliberately retain their exact checks. This file is also copied beside
emitted LLVM tests, so its CLI depends only on the Python standard library.
"""

import argparse
import json
import re
import sys

SWAPPED = {
    "EQ": "EQ",
    "NE": "NE",
    "LT": "GT",
    "LE": "GE",
    "GT": "LT",
    "GE": "LE",
    "LTU": "GTU",
    "LEU": "GEU",
    "GTU": "LTU",
    "GEU": "LEU",
}
PREDICATES = {
    "EQ": "eq",
    "NE": "ne",
    "LT": "slt",
    "LE": "sle",
    "GT": "sgt",
    "GE": "sge",
    "LTU": "ult",
    "LEU": "ule",
    "GTU": "ugt",
    "GEU": "uge",
}


def comparison_spec(instruction, target, mnemonic, tablegen, ir):
    match = re.fullmatch(r"(.*CV_CMP)(EQ|NE|LTU?|LEU?|GTU?|GEU?)_([BH])", instruction)
    if match is None:
        return None
    prefix, pred, width = match.groups()
    reg = "GPR32V2" if width == "H" else "GPR32V4"
    if f"(ins {reg}:$rs1, {reg}:$rs2)" not in tablegen or target != instruction + "_":
        return None
    bits, lanes = (16, 2) if width == "H" else (8, 4)
    # Names alone are insufficient: verify the source predicate and full-lane
    # mask result before accepting the known ISA equivalence.
    if not re.search(r"icmp " + PREDICATES[pred] + rf" <{lanes} x i{bits}>", ir):
        return None
    if not re.search(rf"sext <{lanes} x i1> .* to <{lanes} x i{bits}>", ir):
        return None
    swapped = SWAPPED[pred]
    other = prefix + swapped + "_" + width + "_"
    expected_mnemonic = "cv.cmp" + pred.lower() + "." + width.lower()
    if not mnemonic.endswith(expected_mnemonic):
        return None
    alternate_mnemonic = mnemonic[: -len(expected_mnemonic)] + "cv.cmp" + swapped.lower() + "." + width.lower()
    forms = [(target, mnemonic, ["lhs", "rhs"]), (other, alternate_mnemonic, ["rhs", "lhs"])]
    return {"function": "impl" + instruction, "forms": forms}


def register(name):
    name = name.lstrip("$")
    aliases = {f"a{i}": f"x{10+i}" for i in range(8)}
    return aliases.get(name, name)


def check_selection(contents, spec, mode):
    function = re.escape(spec["function"])
    if mode == "mir":
        body = re.search(r"(?m)^name:\s*" + function + r"\s*\n.*?^\.\.\.", contents, re.S)
    else:
        body = re.search(r"(?m)^" + function + r":[^\n]*\n.*?(?=^\s*\.Lfunc_end|^\s*\.size|\Z)", contents, re.S)
    if body is None:
        raise ValueError("Missing selected function " + spec["function"])
    origins = {"x10": "output", "x11": "lhs", "x12": "rhs"}
    forms = {}
    for opcode, mnemonic, order in spec["forms"]:
        forms.setdefault(opcode if mode == "mir" else mnemonic, []).append(order)
    comparisons = stores = 0
    for line in body.group().splitlines():
        if mode == "mir":
            if "=" in line:
                left, right = line.split("=", 1)
                dest = re.search(r"%\d+", left)
                if dest is None:
                    continue
                dest = dest.group()
                regs = [register(x) for x in re.findall(r"[%$](?:\d+|x\d+)\b", right)]
                copy = re.search(r"\bCOPY\b", right)
                selected = next((op for op in forms if re.search(r"\b" + re.escape(op) + r"\b", right)), None)
                if copy and regs:
                    origins[dest] = origins.get(regs[0])
                elif selected:
                    order = [origins.get(x) for x in regs[:2]]
                    if len(regs) != 2 or order not in forms[selected]:
                        raise ValueError("Wrong comparison operand order: " + line)
                    origins[dest] = "result"
                    comparisons += 1
                else:
                    origins[dest] = None
            elif re.match(r"\s*SW\s", line):
                regs = [register(x) for x in re.findall(r"[%$](?:\d+|x\d+)\b", line.split("::")[0])]
                if (
                    len(regs) == 2
                    and [origins.get(x) for x in regs] == ["result", "output"]
                    and re.search(r",\s*0(?:\s|$)", line.split("::")[0])
                ):
                    stores += 1
        else:
            line = line.split("#", 1)[0].strip()
            match = re.match(r"([\w.]+)\s+(.*)", line)
            if match is None:
                continue
            op, operands = match.groups()
            args = [x.strip() for x in operands.split(",")]
            if op in forms:
                if len(args) != 3 or [origins.get(register(x)) for x in args[1:]] not in forms[op]:
                    raise ValueError("Wrong comparison predicate/operand order: " + line)
                origins[register(args[0])] = "result"
                comparisons += 1
            elif op == "mv" and len(args) == 2:
                origins[register(args[0])] = origins.get(register(args[1]))
            elif op == "addi" and len(args) == 3 and args[2] == "0":
                origins[register(args[0])] = origins.get(register(args[1]))
            elif op == "sw" and len(args) == 2:
                address = re.fullmatch(r"0\((\w+)\)", args[1])
                if (
                    address
                    and origins.get(register(args[0])) == "result"
                    and origins.get(register(address[1])) == "output"
                ):
                    stores += 1
            elif args and re.fullmatch(r"(?:a[0-7]|x\d+)", args[0]) and op not in ("ret", "j", "jr"):
                origins[register(args[0])] = None
    if comparisons != 1 or stores != 1:
        raise ValueError(f"Expected one equivalent comparison and its output store; found {comparisons}/{stores}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("mir", "asm"))
    parser.add_argument("spec", type=json.loads)
    args = parser.parse_args()
    check_selection(sys.stdin.read(), args.spec, args.mode)


if __name__ == "__main__":
    main()
