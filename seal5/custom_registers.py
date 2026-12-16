# SPDX-License-Identifier: Apache-2.0
"""Lower architectural register accesses to LLVM instruction dependencies."""

from dataclasses import replace

from m2isar.metamodel import arch, behav

from seal5.model import Seal5InstrAttribute as Attr
from seal5.register_pairs import is_pair_bank
from seal5.transform.explicit_names import ungroup


def is_custom_register(reg):
    """Leave architectural operand banks, the PC, register pairs and CSRs to their existing handlers."""
    if isinstance(reg, arch.RegisterBank):
        return not (
            reg.is_main_reg or reg.is_float_reg or reg.is_vector_reg or is_pair_bank(reg) or reg.name in ("CSR", "XW")
        )
    return isinstance(reg, arch.Register) and not reg.is_pc and reg.name not in ("PC", "CSR")


class CustomRegisterAccess:
    def __init__(self, extension):
        self.config = extension.settings.custom_registers
        self.extension = extension
        self.reads = set()
        self.writes = set()
        self.accessed = False

    def record(self, expr, write):
        reg = expr.reference
        if not is_custom_register(reg) or reg.name not in self.extension.register_banks:
            return False
        self.accessed = True
        if self.config.mode != "explicit":
            return True

        name = f"{self.extension.name}_{reg.name}"
        targets = self.writes if write else self.reads
        if isinstance(reg, arch.Register):
            targets.add(name)
            return True

        length = arch.get_const_or_val(reg.ty.length)
        index = ungroup(expr.index) if isinstance(expr, behav.IndexedReference) else None
        last = ungroup(expr.right) if index is not None and expr.right is not None else index
        if isinstance(index, behav.Literal) and isinstance(last, behav.Literal):
            lo, hi = sorted((index.value, last.value))
            if lo < 0 or hi >= length:
                raise ValueError(f"{name}: register index outside bank of size {length}")
            indices = range(lo, hi + 1)
        else:
            # A runtime index may select any element. A write preserves the others.
            indices = range(length)
            if write:
                self.reads.update(f"{name}_{i}" for i in indices)
        targets.update(f"{name}_{i}" for i in indices)
        return True

    def apply(self, instr):
        if not self.accessed:
            return
        instr.attributes[Attr.HAS_SIDE_EFFECTS] = []
        instr.attributes[Attr.SKIP_PATTERN_GEN] = []
        if self.config.mode == "state":
            instr.custom_state_register = self.config.state_register or f"{self.extension.name}State"
            self.reads.add(instr.custom_state_register)
            self.writes.add(instr.custom_state_register)
        instr.custom_registers = tuple(sorted(self.reads | self.writes))
        for attr, names in ((Attr.USES, self.reads), (Attr.DEFS, self.writes)):
            if names:
                existing = instr.attributes.setdefault(attr, [])
                existing.extend(sorted(names.difference(existing)))


def effective_intrinsic(intrinsic, instr):
    """Make Clang, LLVM IR and the scheduling model agree with the machine instruction."""
    if getattr(instr, "custom_registers", None) is None:
        return intrinsic
    state = instr.custom_state_register
    if intrinsic.state_register and intrinsic.state_register != state:
        raise ValueError(f"{instr.name}: intrinsic state_register conflicts with custom_registers")
    return replace(intrinsic, has_side_effects=True, state_register=state)


def register_names(model):
    return {
        name
        for extension in model.sets.values()
        for instr in extension.instructions.values()
        for name in (getattr(instr, "custom_registers", None) or ())
    }
