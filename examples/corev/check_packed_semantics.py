# SPDX-License-Identifier: Apache-2.0
"""Validate packed CORE-V descriptions against an ISA/RTL-derived oracle.

The typed evaluator checks all architectural registers, including aliases and x0.
This is source-model validation, not RTL execution or instruction-selection coverage.
The reference follows cv32e40p_alu.sv, cv32e40p_mult.sv and the pinned
CORE-V instruction_set_extensions.rst (SIMD, shuffle, pack and complex operations).
"""

from pathlib import Path
import json
import random
from m2isar.metamodel import behav, arch
from m2isar.metamodel.type_info import TypeKind
from seal5.model_utils import load_model

from seal5.tools.packed_checks import PACKED_INSTRUCTIONS, oracle, signed

VALIDATED_INSTRUCTIONS = PACKED_INSTRUCTIONS

MASK = 0xFFFFFFFF


def cast(v, ty):
    if ty is None:
        return v
    size = getattr(ty, "size", None)
    if size is None:
        return v
    size = int(arch.get_const_or_val(size))
    v &= (1 << size) - 1
    # Empty slices have no sign bit and contribute zero to concatenations.
    return signed(v, size) if size and ty.kind == TypeKind.INT else v


class Evaluator:
    def __init__(self, registers, values):
        self.regs = list(registers)
        self.vals = dict(values)

    def set(self, target, value):
        if isinstance(target, behav.VarDefinition):
            target = behav.NamedReference(target.var)
        if isinstance(target, behav.NamedReference):
            self.vals[target.reference.name] = cast(value, target.ty)
            return
        if isinstance(target, behav.IndexedReference) and target.reference.name == "X":
            i = self.run(target.index)
            if i:
                self.regs[i] = value & MASK
            return
        if isinstance(target, behav.SliceOperation):
            left, right = self.run(target.left), self.run(target.right)
            lo = min(left, right)
            width = abs(left - right) + 1
            old = self.run(target.expr)
            mask = ((1 << width) - 1) << lo
            self.set(target.expr, (old & ~mask) | ((value << lo) & mask))
            return
        raise TypeError(("target", type(target)))

    def run(self, e):
        if isinstance(e, list):
            for s in e:
                self.run(s)
            return
        if isinstance(e, behav.Operation):
            return self.run(e.statements)
        if isinstance(e, behav.VarDefinition):
            self.vals[e.var.name] = 0
            return
        if isinstance(e, behav.Assignment):
            self.set(e.target, self.run(e.expr))
            return
        if isinstance(e, behav.Conditional):
            for i, c in enumerate(e.conds):
                if c is None or self.run(c):
                    return self.run(e.stmts[i])
            if len(e.stmts) > len(e.conds):
                return self.run(e.stmts[-1])
            return
        if isinstance(e, behav.Literal):
            v = int(e.value, e.base) if isinstance(e.value, str) else int(e.value)
        elif isinstance(e, behav.NamedReference):
            r = e.reference
            v = self.vals[r.name] if r.name in self.vals else int(arch.get_const_or_val(r.value))
        elif isinstance(e, behav.IndexedReference):
            assert e.reference.name == "X", e.reference.name
            v = self.regs[self.run(e.index)]
        elif isinstance(e, behav.SliceOperation):
            l, r = self.run(e.left), self.run(e.right)
            v = (self.run(e.expr) >> min(l, r)) & ((1 << (abs(l - r) + 1)) - 1)
        elif isinstance(e, (behav.Group, behav.TypeConv)):
            v = self.run(e.expr)
        elif isinstance(e, behav.Ternary):
            v = self.run(e.then_expr if self.run(e.cond) else e.else_expr)
        elif isinstance(e, behav.UnaryOperation):
            a = self.run(e.right)
            op = e.op.value
            v = {"-": lambda: -a, "~": lambda: ~a, "!": lambda: int(not a), "+": lambda: a}[op]()
        elif isinstance(e, behav.BinaryOperation):
            a, b = self.run(e.left), self.run(e.right)
            op = e.op.value
            v = {
                "+": lambda: a + b,
                "-": lambda: a - b,
                "*": lambda: a * b,
                "<<": lambda: a << b,
                ">>": lambda: a >> b,
                "&": lambda: a & b,
                "|": lambda: a | b,
                "^": lambda: a ^ b,
                "<": lambda: int(a < b),
                ">": lambda: int(a > b),
                "==": lambda: int(a == b),
                "!=": lambda: int(a != b),
                "&&": lambda: int(bool(a) and bool(b)),
                "||": lambda: int(bool(a) or bool(b)),
                "<=": lambda: int(a <= b),
                ">=": lambda: int(a >= b),
            }[op]()
        else:
            raise TypeError(type(e))
        return cast(v, getattr(e, "ty", None))


def validate(model_path, names, output, quick=False):
    model = load_model(Path(model_path), compat=True)
    instructions = {i.name: i for s in model.sets.values() for i in s.instructions.values()}
    rng = random.Random(480505)
    rows = []
    failures = []
    boundaries = [0, 1, 0xFFFFFFFF, 0x80008000, 0x7FFF7FFF, 0x80808080, 0x7F7F7F7F, 0x01020304, 0x1F201F20, 0xFFFF0000]
    aliases = [(1, 2, 3), (2, 2, 3), (3, 2, 3), (2, 2, 2), (1, 2, 2), (0, 2, 3), (1, 0, 3), (1, 2, 0)]
    for name in names:
        inst = instructions[name]
        cases = 0
        vectors = [
            (v, boundaries[(i + 3) % len(boundaries)], boundaries[(i + 5) % len(boundaries)])
            for i, v in enumerate(boundaries)
        ] + [(rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(32)) for _ in range(2 if quick else 24)]
        imms = ((0, 15, 32, 63) if quick else range(64)) if "_SCI_" in name else (0,)
        offsets = ((0, 15, 31) if quick else range(32)) if name == "CV_EXTRACT" else (0,)
        lengths = ((0, 15, 31) if quick else range(32)) if name == "CV_EXTRACT" else (0,)
        if name == "CV_EXTRACT":
            vectors = vectors[:10]
        for imm in imms:
            for offset in offsets:
                for length in lengths:
                    for a, b, d in vectors:
                        for rd, rs1, rs2 in aliases:
                            regs = [0] * 32
                            regs[1] = d
                            regs[2] = a
                            regs[3] = b
                            regs[0] = 0
                            old = list(regs)
                            expected = oracle(name, regs[rs1], regs[rs2], regs[rd], imm, offset, length) if rd else 0
                            evaluator = Evaluator(
                                regs,
                                {
                                    "rd": rd,
                                    "rs1": rs1,
                                    "rs2": rs2,
                                    "Imm6": imm,
                                    "Iuimm5": offset,
                                    "Luimm5": length,
                                    "XLEN": 32,
                                },
                            )
                            evaluator.run(inst.operation)
                            want = list(old)
                            if rd:
                                want[rd] = expected
                            cases += 1
                            if evaluator.regs != want:
                                failures.append(
                                    {
                                        "instruction": name,
                                        "rd": rd,
                                        "rs1": rs1,
                                        "rs2": rs2,
                                        "inputs": [old[rs1], old[rs2], old[rd]],
                                        "imm": imm,
                                        "offset": offset,
                                        "length": length,
                                        "actual": evaluator.regs[rd],
                                        "expected": expected,
                                    }
                                )
                                break
                        if failures and failures[-1]["instruction"] == name:
                            break
                    if failures and failures[-1]["instruction"] == name:
                        break
                if failures and failures[-1]["instruction"] == name:
                    break
            if failures and failures[-1]["instruction"] == name:
                break
        rows.append(
            {"instruction": name, "cases": cases, "passed": not (failures and failures[-1]["instruction"] == name)}
        )
        print(name, cases, rows[-1]["passed"], flush=True)
    result = {
        "instructions": rows,
        "cases": sum(r["cases"] for r in rows),
        "failures": failures,
        "scope": (
            "typed metamodel evaluation against independent ISA/RTL-derived Python oracle; "
            "whole register file, x0, aliases, all encoded immediates; not RTL execution"
        ),
    }
    Path(output).write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--instructions", default=",".join(VALIDATED_INSTRUCTIONS))
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    result = validate(args.model, args.instructions.split(","), args.output, quick=args.quick)
    raise SystemExit(bool(result["failures"]))
