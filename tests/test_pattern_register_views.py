# SPDX-License-Identifier: Apache-2.0
"""Mixed register views retain operand identity instead of invalid named leaves."""

import pytest
from seal5.tools.pattern_register_views import normalize_mixed_register_views


@pytest.mark.parametrize("lanes,ty", [(2, "v2i16"), (4, "v4i8")])
def test_mixed_views_keep_scalar_identity(lanes, ty):
    source = f"let AddedComplexity = 1000 in def : Pat<(xor GPR:$rs1, (bitconvert GPR32V{lanes}:$rs1)), (OP GPR:$rs1)>;"
    result = normalize_mixed_register_views(source)
    assert f"({ty} (bitconvert (i32 GPR:$rs1)))" in result
    assert result.endswith(", (OP GPR:$rs1)>;")
    assert normalize_mixed_register_views(result) == result


def test_different_operands_and_separate_rules_are_unchanged():
    source = """def : Pat<(add GPR32V4:$rs1, GPR32V4:$rs2), (OP GPR:$rs1, GPR:$rs2)>;
def : Pat<(xor GPR:$rs1, GPR:$rs2), (OP GPR:$rs1, GPR:$rs2)>;
def : Pat<(xor GPR:$rs1, (bitconvert GPR32V4:$rs2)), (OP GPR:$rs1, GPR:$rs2)>;
"""
    assert normalize_mixed_register_views(source) == source
