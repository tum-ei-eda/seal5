# SPDX-License-Identifier: Apache-2.0
"""Unused fields are fixed in the transformed model, before any backend runs."""

from types import SimpleNamespace

import pytest
from m2isar.metamodel import arch, behav
from m2isar.metamodel.type_info import TypeKind

from seal5 import pass_list
from seal5.backends.riscv_gnu.encoding import compile_encoding
from seal5.backends.riscv_instr_info.writer import gen_riscv_instr_info_str
from seal5.model import SEAL5_METAMODEL_VERSION, Seal5Instruction, Seal5Model, Seal5OperandAttribute as Attr
from seal5.model_utils import dump_model, load_model
from seal5.settings import ExtensionsSettings, Seal5Settings


def field(name, hi=4, lo=0):
    return arch.BitField(name, arch.RangeSpec(hi, lo), TypeKind.UINT)


def instruction(assembly="{name(rd)}, {name(rs1)}, {name(rs2)}"):
    encoding = [arch.BitVal(7, 42), field("rs2"), field("rs1"), arch.BitVal(3, 0), field("rd"), arch.BitVal(7, 11)]
    instr = Seal5Instruction("TEST", {}, encoding, "test", assembly, None, None, [], {})
    bank = arch.RegisterBank("X", 32, TypeKind.UINT, 32, {})

    def reg(name):
        instr.operands[name].attributes.update({Attr.IS_REG: [], Attr.REG_CLASS: "GPR"})
        return behav.IndexedReference(bank, behav.NamedReference(instr.fields[name]))

    instr.operation = behav.Operation([behav.Assignment(reg("rd"), reg("rs1"))])
    return instr


def transform(tmp_path, instructions, **options):
    extension = SimpleNamespace(
        name="Test",
        instructions={(i.code, i.mask): i for i in instructions},
        registers={},
        register_banks={},
        register_aliases={},
        settings=ExtensionsSettings(),
    )
    model = Seal5Model(SEAL5_METAMODEL_VERSION, {}, {"Test": extension}, {})
    settings = Seal5Settings(meta_dir=str(tmp_path))
    settings.models_dir.mkdir(exist_ok=True)
    settings.temp_dir.mkdir(exist_ok=True)
    path = settings.models_dir / "test.seal5model"
    dump_model(model, path)
    result = pass_list.detect_inouts("test", settings=settings, **options)
    assert result.metrics["n_failed"] == 0
    return load_model(path).sets["Test"]


def test_strict_by_default(tmp_path):
    extension = transform(tmp_path, [instruction()])
    instr = next(iter(extension.instructions.values()))
    with pytest.raises(RuntimeError, match="Found unused operand: rs2"):
        _ = instr.llvm_reads


@pytest.mark.parametrize("use_subprocess", [False, True])
def test_pass_override_rewrites_encoding_assembly_and_tablegen(tmp_path, use_subprocess):
    options = Seal5Settings.from_yaml(
        "passes:\n  overrides:\n    detect_inouts:\n      allow_unused_operands: true\n"
    ).passes.overrides["detect_inouts"]
    instr = instruction("{name(rd)}, {name(rs2)}, {name(rs1)}")
    assert instr.llvm_asm_order == ["$rd", "$rs2", "$rs1"]
    extension = transform(tmp_path, [instr], use_subprocess=use_subprocess, **options)
    rewritten = extension.instructions[instr.code, instr.mask | (31 << 20)]
    assert rewritten.size == 32
    assert rewritten.fields.keys() == rewritten.operands.keys() == {"rd", "rs1"}
    assert rewritten.llvm_asm_str == "$rd, $rs1"
    assert rewritten.llvm_intrin_reads == ["GPR:$rs1"]
    assert compile_encoding(rewritten).mask == rewritten.mask == 0xFFF0707F
    td = gen_riscv_instr_info_str(rewritten, extension)
    assert "rs2" not in td
    assert "let Inst{24-20} = 0b00000;" in td
    assert "(outs GPR:$rd), (ins GPR:$rs1)" in td


@pytest.mark.parametrize("assembly", [None, "{rs2:#05x}, {name(rd)}, {name(rs1)}", "{name(rd)}, {name(rs1)}"])
def test_split_unused_operand_and_optional_assembly(tmp_path, assembly):
    instr = instruction(assembly)
    instr.encoding[1:2] = [field("rs2", 4, 3), field("rs2", 2, 0)]
    extension = transform(tmp_path, [instr], allow_unused_operands=True)
    result = next(iter(extension.instructions.values()))
    assert result.encoding[1:3] == [arch.BitVal(2, 0), arch.BitVal(3, 0)]
    assert result.llvm_asm_str == "$rd, $rs1"


def test_all_operands_unused_and_collision_detection(tmp_path):
    instr = instruction()
    instr.operation = behav.Operation([])
    extension = transform(tmp_path, [instr], allow_unused_operands=True)
    fixed = extension.instructions[instr.code, 0xFFFFFFFF]
    assert not fixed.fields and not fixed.operands
    assert fixed.llvm_asm_str == "" and fixed.llvm_asm_order == []
    with pytest.raises(ValueError, match="same encoding"):
        transform(tmp_path, [instr, fixed], allow_unused_operands=True)


def test_invalid_options_and_mixed_argument(tmp_path):
    with pytest.raises(ValueError, match="boolean"):
        transform(tmp_path, [instruction()], allow_unused_operands="false")
    with pytest.raises(ValueError, match="compound assembly operand"):
        transform(tmp_path, [instruction("{name(rd)}, {rs2}({name(rs1)})")], allow_unused_operands=True)
