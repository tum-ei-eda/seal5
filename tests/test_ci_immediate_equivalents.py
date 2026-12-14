# SPDX-License-Identifier: Apache-2.0
"""Equivalent opcodes must preserve immediates, operands and accumulator state."""

import pytest
from seal5.tools.packed_checks import packed_spec, check_selection
from seal5.backends.riscv_intrinsics.writer import build_builtin_test
from seal5.settings import IntrinsicDefn, IntrinsicArg


def check(name, imm, body):
    spec = packed_spec("SEAL5_" + name, constant_inputs=True)
    function = spec["function"] + "_" + ("n" + str(-imm) if imm < 0 else str(imm))
    spec["functions"] = [function]
    return check_selection(f"{function}:\n{body}\n.Lfunc_end0:\n", spec)


@pytest.mark.parametrize("name", ["CV_ADDN", "CV_ADDUN", "CV_SUBN", "CV_SUBUN"])
def test_zero_shift_rounded_alias(name):
    stem = "add" if "ADD" in name else "sub"
    code = f"seal5.cv.{stem}RN a3, a1, a2, 0\nsw a3, 0(a0)\nret"
    assert check(name, 0, code)["selection_not_required_variants"] == 1
    with pytest.raises(ValueError):
        check(name, 0, code.replace(", 0\n", ", 1\n"))
    with pytest.raises(ValueError):
        check(name, 0, code.replace("a1, a2", "a1, a1"))


@pytest.mark.parametrize("stem", ["macu", "macs", "machhu", "machhs"])
def test_zero_shift_mac_alias_preserves_accumulator(stem):
    name = "CV_" + stem.upper() + "N"
    code = f"lw a3, 0(a0)\nseal5.cv.{stem}rn a3, a1, a2, 0\nsw a3, 0(a0)\nret"
    assert check(name, 0, code)["equivalent_variants"] == 1
    with pytest.raises(ValueError):
        check(name, 0, code.replace("lw a3, 0(a0)", "li a3, 0"))


@pytest.mark.parametrize("lane", ["h", "b"])
def test_materialized_immediate_is_checked(lane):
    code = f"li a2, 32\nseal5.cv.add.sc.{lane} a3, a1, a2\nsw a3, 0(a0)\nret"
    assert check("CV_SUB_SCI_" + lane.upper(), -32, code)["equivalent_variants"] == 1
    with pytest.raises(ValueError):
        check("CV_SUB_SCI_" + lane.upper(), -32, code.replace("a2, 32", "a2, 31"))
    code = f"li a2, -32\nseal5.cv.avg.sc.{lane} a3, a1, a2\nsw a3, 0(a0)\nret"
    assert check("CV_AVG_SCI_" + lane.upper(), -32, code)["equivalent_variants"] == 1
    with pytest.raises(ValueError):
        check("CV_AVG_SCI_" + lane.upper(), -32, code.replace("a2, -32", "a2, 32"))


def test_sign_mask_checks_shift_and_preserves_selection_gap():
    code = "seal5.cv.sra.sci.h a3, a1, 15\nsw a3, 0(a0)\nret"
    assert check("CV_CMPLT_SCI_H", 0, code)["equivalent_variants"] == 1
    with pytest.raises(ValueError):
        check("CV_CMPLT_SCI_H", 0, code.replace(", 15", ", 14"))
    result = check("CV_ADDN", 0, "add a3, a1, a2\nsw a3, 0(a0)\nret")
    assert result["selection_not_required_variants"] == 1
    assert result["selection_required_variants"] == 0
    assert result["exact_variants"] == result["equivalent_variants"] == 0


def test_builtin_generation_uses_real_builtin_and_intrinsic_operand_order():
    intrinsic = IntrinsicDefn(
        instr_name="TEST",
        intrinsic_name="test_SC",
        set_name="Demo",
        ret_type="i32",
        args=[
            IntrinsicArg(arg_name="imm", arg_type="i32", immediate=True),
            IntrinsicArg(arg_name="src", arg_type="i32", signed=True),
        ],
    )
    text = build_builtin_test("demo", "xdemo", intrinsic, 32)
    assert "__builtin_riscv_demo_test_SC(0, arg1)" in text
    assert "__builtin_riscv_demo_test_SC(1, arg1)" in text
    assert "@llvm.riscv.demo.test.SC(i32 1, i32 %arg1)" in text
    assert "+xdemo" in text and "riscv32" in text
    assert "int __builtin" not in text
    assert "implicit-function-declaration" in text


@pytest.mark.parametrize(
    "name", ["CV_ADDN", "CV_ADDUN", "CV_SUBN", "CV_SUBUN", "CV_ADDRN", "CV_ADDURN", "CV_SUBRN", "CV_SUBURN"]
)
def test_zero_shift_scalar_arithmetic_keeps_semantic_check(name):
    op = "add" if "ADD" in name else "sub"
    body = f"{op} a3, a1, a2\nsw a3, 0(a0)\nret"
    result = check(name, 0, body)
    assert result["selection_required_variants"] == 0
    assert result["selection_not_required_variants"] == 1
    with pytest.raises(ValueError, match="Packed mismatch"):
        check(name, 0, body.replace("a1, a2", "a1, a1"))
    with pytest.raises(ValueError):
        check(name, 1, body)


def test_zero_shift_mac_still_requires_custom_selection():
    from seal5.tools.packed_checks import selection_required

    assert selection_required("CV_MACUN", 0)
    body = (
        "lw a3, 0(a0)\n"
        "slli a4, a1, 16\n"
        "srli a4, a4, 16\n"
        "slli a5, a2, 16\n"
        "srli a5, a5, 16\n"
        "mul a4, a4, a5\n"
        "add a3, a3, a4\n"
        "sw a3, 0(a0)\n"
        "ret"
    )
    with pytest.raises(ValueError, match="Missing expected instruction"):
        check("CV_MACUN", 0, body)


def test_selection_denominator_excludes_only_zero_shift():
    spec = packed_spec("SEAL5_CV_ADDN", constant_inputs=True)
    spec["functions"] = ["implSEAL5_CV_ADDN_0", "implSEAL5_CV_ADDN_1"]
    code = "implSEAL5_CV_ADDN_0:\nadd a3, a1, a2\nsw a3, 0(a0)\nret\n.Lfunc_end0:\n"
    code += "implSEAL5_CV_ADDN_1:\nseal5.cv.addn a3, a1, a2, 1\nsw a3, 0(a0)\nret\n.Lfunc_end1:\n"
    result = check_selection(code, spec)
    assert result["variants"] == 2
    assert result["selection_required_variants"] == result["exact_variants"] == 1
    assert result["selection_not_required_variants"] == 1
    assert result["equivalent_variants"] == 0
