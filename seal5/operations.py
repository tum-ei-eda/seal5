# SPDX-License-Identifier: Apache-2.0
"""Explicit standard-operation mappings, independent of any vendor extension."""

from seal5.settings import RISCVLegalizerSetting

# Contracts are deliberately explicit. No arbitrary helper body is assumed pure.
OPERATIONS = {"ctpop": ("CTPOP", "ctpop")}


def model_operations(settings, model_name):
    model = (settings.models or {}).get(model_name)
    return (model.riscv.operations or []) if model and model.riscv else []


def validate(mapping):
    if mapping.operation == "dot":
        from seal5.dot import validate_dot

        validate_dot(mapping)
        return
    if mapping.operation not in OPERATIONS:
        raise ValueError(f"Unsupported semantic operation: {mapping.operation}")
    if mapping.type not in ("i32", "i64"):
        raise ValueError("Scalar operation mappings currently require i32 or i64")
    if not mapping.selectors or set(mapping.selectors) - {"dagisel", "gisel"}:
        raise ValueError("Operation selectors must contain dagisel and/or gisel")
    from seal5.backends.riscv_legalizer.writer import identifier

    identifier(mapping.instruction)
    identifier(mapping.set_name)


def legalization_defaults(settings, selector):
    rules = []
    for name, model in (settings.models or {}).items():
        for mapping in model_operations(settings, name):
            validate(mapping)
            if mapping.operation == "dot" or selector not in mapping.selectors:
                continue
            extension = (model.extensions or {}).get(mapping.set_name)
            if extension is None:
                raise ValueError(f"Operation mapping requires declared extension {mapping.set_name}")
            predicate = "Has" + extension.get_predicate(name=mapping.set_name)
            rules.append(
                RISCVLegalizerSetting(
                    name=OPERATIONS[mapping.operation][0],
                    types=mapping.type,
                    onlyif=[predicate],
                    xlen=int(mapping.type[1:]),
                    action="legal",
                )
            )
    return rules


def mapping_for_instruction(settings, model_name, set_name, instr):
    matches = [
        m
        for m in model_operations(settings, model_name)
        if m.set_name == set_name and instr.name in (m.instruction, m.accumulating_instruction)
    ]
    if len(matches) > 1:
        raise ValueError(f"Multiple semantic mappings for {instr.name}")
    if not matches:
        return None
    mapping = matches[0]
    validate(mapping)
    if mapping.operation == "dot":
        from seal5.dot import validate_instruction

        validate_instruction(mapping, instr)
        return mapping
    # ctpop is one scalar GPR input and output, without memory/control effects.
    if len(instr.llvm_reads) != 1 or len(instr.llvm_writes) != 1 or instr.llvm_constraints:
        raise ValueError(f"{instr.name}: ctpop requires one untied input/output")
    attrs = instr.llvm_attributes
    for flag in ("mayLoad", "mayStore", "isBranch", "isCall", "isReturn", "isTerminator", "Uses", "Defs"):
        if attrs.get(flag, 0) not in (0, False, "0", None, [], ""):
            raise ValueError(f"{instr.name}: pure operation conflicts with {flag}")
    return mapping


def pattern(mapping, instr):
    if mapping.operation == "dot":
        from seal5.dot import instruction_pattern

        return instruction_pattern(mapping, instr)
    node = OPERATIONS[mapping.operation][1]
    # The metamodel supplies the operand spelling/register class. No vendor names.
    operand = instr.llvm_ins_str
    if "," in operand or not operand.startswith("GPR:$") or not instr.llvm_outs_str.startswith("GPR:$"):
        raise ValueError(f"{instr.name}: scalar operation mapping requires GPR operands")
    return f"def : Pat<({mapping.type} ({node} {operand})), ({instr.name} {operand})>;"
