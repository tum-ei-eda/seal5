# SPDX-License-Identifier: Apache-2.0
"""The automatic limit must support six-bit SIMD immediates."""

from types import SimpleNamespace

from seal5.model import Seal5InstrAttribute, Seal5OperandAttribute
from seal5.transform.handle_auto_unroll_operands import transform


def test_automatic_specialization_includes_six_bits_but_respects_parser_limit(monkeypatch, tmp_path):
    def operand(width, immediate=True):
        attrs = {Seal5OperandAttribute.IS_IMM: []} if immediate else {}
        return SimpleNamespace(ty=SimpleNamespace(is_int=True, is_scalar=True, width=width), attributes=attrs)

    operands = {"five": operand(5), "six": operand(6), "seven": operand(7), "register": operand(5, False)}
    instruction = SimpleNamespace(name="SIMD", attributes={Seal5InstrAttribute.AUTO_UNROLL_IMM: []}, operands=operands)
    ordinary = SimpleNamespace(name="ordinary", attributes={}, operands={"six": operand(6)})
    model = SimpleNamespace(sets={"test": SimpleNamespace(name="test", instructions={"SIMD": instruction, "ordinary": ordinary})})
    saved = []
    monkeypatch.setattr(transform, "load_model", lambda *a, **k: model)
    monkeypatch.setattr(transform, "dump_model", lambda result, *a, **k: saved.append(result))
    transform.run(
        SimpleNamespace(
            top_level=str(tmp_path / "input.seal5model"), output=None, compat=False, log="error", skip_failing=False
        )
    )
    selected = {name for name, op in operands.items() if Seal5OperandAttribute.IS_UNROLL_IMM in op.attributes}
    assert selected == {"five", "six"}
    assert Seal5InstrAttribute.AUTO_UNROLL_IMM not in instruction.attributes
    assert Seal5OperandAttribute.IS_UNROLL_IMM not in ordinary.operands["six"].attributes
    assert saved == [model]
