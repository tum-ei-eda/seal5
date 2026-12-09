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
