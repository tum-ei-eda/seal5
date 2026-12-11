# SPDX-License-Identifier: Apache-2.0
"""Packed semantic checks accept equivalent lowering and reject wrong writeback."""

import pytest
from seal5.tools.packed_checks import packed_spec, check_selection, oracle


def assembly(name, body):
    return f"implSEAL5_{name}:\n {body}\n.Lfunc_end0:\n"


def test_custom_and_native_bitwise_lowering():
    spec = packed_spec("SEAL5_CV_OR_H")
    for opcode in ("or", "seal5.cv.or.h", "seal5.cv.or.b"):
        result = check_selection(assembly("CV_OR_H", f"{opcode} a3, a1, a2\n sw a3, 0(a0)\n ret"), spec)
        assert result["cases"] == 177
    with pytest.raises(ValueError):
        check_selection(assembly("CV_OR_H", "xor a3, a1, a2\n sw a3, 0(a0)\n ret"), spec)


def test_inout_preservation_and_wrong_complex_predicate():
    spec = packed_spec("SEAL5_CV_CPLXMUL_I")
    body = "lw a3, 0(a0)\n seal5.cv.cplxmul.i a3, a1, a2\n sw a3, 0(a0)\n ret"
    assert check_selection(assembly("CV_CPLXMUL_I", body), spec)["exact_instruction_selected"]
    with pytest.raises(ValueError):
        check_selection(assembly("CV_CPLXMUL_I", body.replace("lw a3, 0(a0)", "li a3, 0")), spec)
    with pytest.raises(ValueError):
        check_selection(assembly("CV_CPLXMUL_I", body.replace("cplxmul.i", "cplxmul.r")), spec)


def test_unary_partial_store_and_memory_bounds():
    spec = packed_spec("SEAL5_CV_CPLXCONJ")
    body = "seal5.cv.cplxconj a3, a1\n sw a3, 0(a0)\n ret"
    assert check_selection(assembly("CV_CPLXCONJ", body), spec)["cases"] == 177
    for wrong in (body.replace("0(a0)", "4(a0)"), body.replace("sw a3, 0(a0)", "mul a3, a1, a1")):
        with pytest.raises((ValueError, KeyError)):
            check_selection(assembly("CV_CPLXCONJ", wrong), spec)
    assert packed_spec("SEAL5_CV_MIN_SCI_H") is None
    assert packed_spec("SEAL5_CV_EXTRACT") is None


def test_average_immediate_signedness_in_the_instruction_oracle():
    assert oracle("CV_AVGU_SCI_B", 0, 0, 0, imm=63) == 0x1F1F1F1F
    assert oracle("CV_AVG_SCI_B", 0, 0, 0, imm=63) == 0xFFFFFFFF


def test_immediate_equivalents_require_correct_operands_and_immediates():
    for name, imm, good, bad in [
        ("CV_XOR_SCI_H", "n1", "seal5.cv.xor.sci.b a3, a1, -1", "seal5.cv.xor.sci.b a3, a1, -2"),
        ("CV_SHUFFLE_SCI_H", "0", "seal5.cv.pack a3, a1, a1", "seal5.cv.pack a3, a1, a2"),
        ("CV_SHUFFLE_SCI_H", "1", "seal5.cv.shuffleI1.sci.b a3, a1, 14", "seal5.cv.shuffleI1.sci.b a3, a1, 13"),
        ("CV_SHUFFLE_SCI_H", "3", "seal5.cv.pack.h a3, a1, a1", "seal5.cv.pack.h a3, a2, a1"),
    ]:
        spec = packed_spec("SEAL5_" + name)
        spec["functions"] = ["implSEAL5_" + name + "_" + imm]
        code = assembly(name + "_" + imm, good + "\n sw a3, 0(a0)\n ret")
        assert check_selection(code, spec)["cases"] == 191
        with pytest.raises(ValueError):
            check_selection(code.replace(good, bad), spec)
        with pytest.raises(ValueError):
            check_selection(code.replace("0(a0)", "4(a0)"), spec)
        with pytest.raises(ValueError):
            check_selection("", spec)


def test_specialized_alias_generator_uses_base_instruction_and_all_functions(tmp_path):
    from unittest.mock import patch
    from seal5.tools.cdsl2llvm import run_pattern_gen

    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/pattern-gen").touch()
    src = tmp_path / "SEAL5_CV_XOR_SCI_H.core_desc"
    src.touch()
    dest = src.with_suffix(".td")
    src.with_suffix(".ll").write_text(
        "define void @implSEAL5_CV_XOR_SCI_H_n1(ptr %rd, i32 %rs1.seal5_value) {\n"
        "  %v = xor i32 %rs1.seal5_value, -1\n  store i32 %v, ptr %rd, align 4\n  ret void\n}\n"
    )

    def execute(*args, **kwargs):
        dest.write_text("def SEAL5_CV_XOR_SCI_H_ : RVInst_SEAL5_CV_XOR_SCI_H<(outs GPR:$rd), (ins GPR:$rs1)>;")
        return "Pattern for SEAL5_CV_XOR_SCI_H_n1 [seal5.cv.xor.sci.h]: (xor GPR:$rs1, -1)\n"

    with (
        patch("seal5.tools.cdsl2llvm.utils.exec_getout", side_effect=execute),
        patch("seal5.tools.cdsl2llvm.scalarize_register_inputs", side_effect=lambda contents, *args: contents),
    ):
        files = run_pattern_gen(tmp_path, src, dest, xlen=32, mattr="+m", immediate_operands=["Imm6"])
    assert len(files) == 3
    for selector in ("sdag", "gisel"):
        text = dest.with_suffix(".test-cg-" + selector + ".ll").read_text()
        assert "test-cg-packed.py" in text
        assert "implSEAL5_CV_XOR_SCI_H_n1" in text
        assert '"functions":["implSEAL5_CV_XOR_SCI_H_n1"]' in text
        assert "FileCheck" not in text
