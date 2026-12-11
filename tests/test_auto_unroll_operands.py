# SPDX-License-Identifier: Apache-2.0
"""The automatic limit must support six-bit SIMD immediates."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from seal5.settings import Seal5Settings

from seal5.model import Seal5InstrAttribute, Seal5OperandAttribute
from seal5.transform.handle_auto_unroll_operands import transform


@pytest.mark.parametrize("limit,expected", [(0, set()), (5, {"five"}), (6, {"five", "six"})])
def test_automatic_specialization_respects_configured_limit(monkeypatch, tmp_path, limit, expected):
    def operand(width, immediate=True):
        attrs = {Seal5OperandAttribute.IS_IMM: []} if immediate else {}
        return SimpleNamespace(ty=SimpleNamespace(is_int=True, is_scalar=True, width=width), attributes=attrs)

    operands = {"five": operand(5), "six": operand(6), "seven": operand(7), "register": operand(5, False)}
    instruction = SimpleNamespace(name="SIMD", attributes={Seal5InstrAttribute.AUTO_UNROLL_IMM: []}, operands=operands)
    ordinary = SimpleNamespace(name="ordinary", attributes={}, operands={"six": operand(6)})
    model = SimpleNamespace(
        sets={"test": SimpleNamespace(name="test", instructions={"SIMD": instruction, "ordinary": ordinary})}
    )
    saved = []
    monkeypatch.setattr(transform, "load_model", lambda *a, **k: model)
    monkeypatch.setattr(transform, "dump_model", lambda result, *a, **k: saved.append(result))
    transform.run(
        SimpleNamespace(
            top_level=str(tmp_path / "input.seal5model"),
            output=None,
            compat=False,
            log="error",
            skip_failing=False,
            max_imm_width=limit,
        )
    )
    selected = {name for name, op in operands.items() if Seal5OperandAttribute.IS_UNROLL_IMM in op.attributes}
    assert selected == expected
    assert Seal5InstrAttribute.AUTO_UNROLL_IMM not in instruction.attributes
    assert Seal5OperandAttribute.IS_UNROLL_IMM not in ordinary.operands["six"].attributes
    assert saved == [model]


@pytest.mark.parametrize("limit", [-1, 7, True, "5"])
def test_invalid_limit_rejected_before_loading_model(limit):
    with pytest.raises(ValueError, match="max_imm_width"):
        transform.run(SimpleNamespace(max_imm_width=limit))


def test_yaml_override_reaches_transform(monkeypatch, tmp_path):
    from seal5 import pass_list
    import seal5.transform.handle_auto_unroll_operands as entrypoint

    settings = Seal5Settings.from_yaml(
        "passes:\n  overrides:\n    handle_auto_unroll_operands:\n      max_imm_width: 5\n"
    )
    (tmp_path / "test.seal5model").touch()
    saved = []
    monkeypatch.setattr(
        entrypoint, "HandleAutoUnrollOperands", lambda argv: saved.append(transform.get_parser().parse_args(argv))
    )
    runtime_settings = SimpleNamespace(models_dir=tmp_path, save=lambda: None)
    pass_list.handle_auto_unroll_operands(
        "test",
        settings=runtime_settings,
        **settings.passes.overrides["handle_auto_unroll_operands"],
    )
    assert saved[0].max_imm_width == 5
    assert transform.get_parser().parse_args(["input.seal5model"]).max_imm_width == 5


def test_corev_demo_overrides_default_limit():
    config = Path(__file__).resolve().parents[1] / "examples/corev/cfg/corev.yml"
    settings = Seal5Settings.from_yaml_file(config)
    assert settings.passes.overrides["handle_auto_unroll_operands"]["max_imm_width"] == 6
