# SPDX-License-Identifier: Apache-2.0
"""Validate YAML assembly aliases and resolve their canonical instructions."""

import re

from seal5.model import Seal5Alias, Seal5OperandAttribute


def _selected(name, source_name, keep, drop):
    names = (name, source_name)
    return (not keep or any(re.match(expr, value) for expr in keep for value in names)) and not any(
        re.match(expr, value) for expr in drop for value in names
    )


def resolve_assembly_aliases(model):
    """Resolve before generation; other input models' extension entries are ignored.

    The converter's target catalogue survives instruction filtering. It lets us
    omit aliases of filtered instructions while still rejecting misspelled targets.
    """
    settings = model.settings
    assembly = getattr(settings, "assembly", None)
    if assembly is None:
        return
    for set_def in model.sets.values():
        set_def.aliases = {}
    definitions = [(item, False) for item in assembly.instruction_aliases]
    definitions += [(item, True) for item in assembly.mnemonic_aliases]
    seen = set()
    for definition, mnemonic_only in definitions:
        set_def = model.sets.get(definition.set_name)
        if set_def is None:
            continue
        prefix = getattr(set_def, "assembly_prefix", "")
        mnemonic = prefix + definition.mnemonic
        context = f"Assembly alias {definition.set_name}.{definition.mnemonic}"
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", definition.mnemonic):
            raise ValueError(f"{context}: invalid mnemonic")
        key = (definition.set_name, mnemonic)
        if key in seen:
            raise ValueError(f"{context}: duplicate alias")
        seen.add(key)
        instructions = {instr.name: instr for instr in set_def.instructions.values()}
        targets = getattr(set_def, "assembly_targets", {name: name for name in instructions})
        target = targets.get(definition.target)
        if target is None and definition.target in instructions:
            target = definition.target
        if target is None:
            raise ValueError(f"{context}: unknown target {definition.target}")
        if target not in instructions:
            continue  # Its canonical instruction was explicitly filtered out.
        instr = instructions[target]
        if any(mnemonic == item.mnemonic for item in instructions.values()):
            raise ValueError(f"{context}: mnemonic conflicts with a canonical instruction")
        operands = [] if mnemonic_only else definition.operands
        fixed = {} if mnemonic_only else definition.fixed
        priority = 1 if mnemonic_only else definition.emit_priority
        if not mnemonic_only:
            if type(priority) is not int or priority < 0:
                raise ValueError(f"{context}: emit_priority must be a nonnegative integer")
            if len(set(operands)) != len(operands):
                raise ValueError(f"{context}: duplicate operands")
            if set(operands) & fixed.keys() or set(operands) | fixed.keys() != instr.operands.keys():
                raise ValueError(f"{context}: operands and fixed must partition the target operands")
            for name in operands:
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                    raise ValueError(f"{context}: invalid operand name {name}")
            for name, value in fixed.items():
                operand = instr.operands[name]
                if Seal5OperandAttribute.IS_IMM not in operand.attributes:
                    raise ValueError(f"{context}: fixed operand {name} must be an immediate")
                ty = operand.ty
                if not ty.is_int or not ty.is_scalar or not ty.width:
                    raise ValueError(f"{context}: fixed operand {name} must have a scalar integer type")
                minimum = -(1 << (ty.width - 1)) if ty.is_signed_int else 0
                maximum = (1 << (ty.width - int(ty.is_signed_int))) - 1
                if type(value) is not int or not minimum <= value <= maximum:
                    raise ValueError(f"{context}: fixed {name}={value} is outside [{minimum}, {maximum}]")
        alias_filter = getattr(getattr(settings, "filter", None), "aliases", None)
        keep = alias_filter.keep if alias_filter else []
        drop = alias_filter.drop if alias_filter else []
        cli_filter = getattr(model, "assembly_alias_filter", ([], []))
        if not _selected(mnemonic, definition.mnemonic, keep, drop) or not _selected(
            mnemonic, definition.mnemonic, *cli_filter
        ):
            continue
        set_def.aliases[mnemonic] = Seal5Alias(target, mnemonic, list(operands), dict(fixed), priority, mnemonic_only)


def gen_assembly_alias(alias, instr):
    """Emit within the canonical instruction's feature/XLEN predicate block."""
    if alias.mnemonic_only:
        return f'\ndef : MnemonicAlias<"{alias.mnemonic}", "{instr.mnemonic}">;\n'
    # LLVM ResultInst arguments use machine operand order: outputs before inputs.
    # This also preserves tied read/write operands emitted by Seal5.
    arguments = []
    for spec in (instr.llvm_outs_str, instr.llvm_ins_str):
        for item in spec.split(","):
            if not item.strip():
                continue
            llvm_type, operand = item.strip().split(":$", 1)
            source = operand[:-3] if operand.endswith("_wb") else operand
            if source in alias.fixed:
                arguments.append(str(alias.fixed[source]))
            else:
                arguments.append(f"{llvm_type}:${source}")
    syntax = ", ".join(f"${name}" for name in alias.operands)
    args = ", ".join(arguments)
    result = instr.name + (" " + args if args else "")
    return f'\ndef : InstAlias<"{alias.mnemonic} {syntax}", ({result}), {alias.emit_priority}>;\n'
