# SPDX-License-Identifier: Apache-2.0
"""Constant-input test generation must not specialize production patterns."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from seal5.tools.immediate_tests import immediate_values, immediate_combinations, specialize_immediate_tests
from seal5.tools.packed_checks import packed_spec, check_selection
from seal5.backends.report.test_results.writer import coverage_evidence

IR = """define void @implTEST(ptr %rd, i32 %rs, i32 %Imm) {
  %v = add i32 %rs, %Imm
  store i32 %v, ptr %rd, align 4
  ret void
}
"""


def test_ranges_and_bounded_multi_operand_sampling():
    assert immediate_values(6, True) == list(range(-32, 32))
    assert immediate_values(6, False) == list(range(64))
    assert {-2048, -2047, -1, 0, 1, 1024, 2046, 2047} <= set(immediate_values(12, True))
    rows, exhaustive = immediate_combinations({"a": {"width": 2, "signed": False}, "b": {"width": 2, "signed": True}})
    assert len(rows) == 16 and exhaustive
    rows, exhaustive = immediate_combinations(
        {"a": {"width": 32, "signed": False}, "b": {"width": 32, "signed": True}}, budget=32
    )
    assert len(rows) == 32 and not exhaustive
    assert any(r["a"] == 2**32 - 1 for r in rows)
    assert any(r["b"] == -(2**31) for r in rows)


def test_specialization_replaces_only_the_named_operand_and_preserves_input():
    def optimize(command, **kwargs):
        assert "-passes=default<O3>" in command
        return SimpleNamespace(stdout=kwargs["input"])

    with patch("seal5.tools.immediate_tests.subprocess.run", side_effect=optimize):
        text, report = specialize_immediate_tests(IR, {"Imm": {"width": 2, "signed": True}}, "opt")
    assert "%Imm" in IR and "%Imm" not in text
    assert "i32 %rs" in text and "add i32 %rs, -2" in text
    assert set(report["functions"]) == {"implTEST_n2", "implTEST_n1", "implTEST_0", "implTEST_1"}
    assert report["exhaustive"]
    with pytest.raises(ValueError, match="metadata"):
        specialize_immediate_tests(IR, {"missing": {"width": 2, "signed": False}}, "opt")


def test_invalid_specialization_is_reported_not_counted_as_passing():
    def optimize(command, **kwargs):
        text = kwargs["input"].replace(
            "  %v = add i32 %rs, 0\n  store i32 %v, ptr %rd, align 4\n  ret void", "  unreachable"
        )
        return SimpleNamespace(stdout=text)

    with patch("seal5.tools.immediate_tests.subprocess.run", side_effect=optimize):
        text, report = specialize_immediate_tests(IR, {"Imm": {"width": 1, "signed": False}}, "opt")
    assert "implTEST_0" not in text
    assert list(report["excluded"]) == ["implTEST_0"]
    assert list(report["functions"]) == ["implTEST_1"]


def test_constant_add_sub_alias_checks_validate_immediate_and_writeback():
    spec = packed_spec("SEAL5_CV_SUB_SCI_H", constant_inputs=True)
    spec["functions"] = ["implSEAL5_CV_SUB_SCI_H_1"]
    text = "implSEAL5_CV_SUB_SCI_H_1:\n seal5.cv.add.sci.h a3, a1, -1\n sw a3, 0(a0)\n ret\n.Lfunc_end0:\n"
    result = check_selection(text, spec)
    assert result["equivalent_variants"] == 1 and result["exact_variants"] == 0
    for bad in (text.replace(", -1", ", 1"), text.replace("a3, a1", "a3, a2"), text.replace("0(a0)", "4(a0)")):
        with pytest.raises((ValueError, KeyError)):
            check_selection(bad, spec)


def test_coverage_distinguishes_generation_from_execution():
    for status, reason in [("skipped", "pattern generation failed"), ("failed", "opt failed")]:
        row = coverage_evidence(
            "TEST", "cg", "c|ll|mir", True, [], {"test_generation_status": status, "test_generation_reason": reason}
        )
        assert row["missing_reason"] == reason and row["missing_required"]
    row = coverage_evidence("TEST", "cg", "c|ll|mir", True, [], {"test_generation_status": "generated"})
    assert row["missing_reason"] == "tests generated but no execution result recorded"


def test_generator_keeps_symbolic_patterns_and_emits_both_selectors(tmp_path):
    from seal5.tools.cdsl2llvm import run_pattern_gen

    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/pattern-gen").touch()
    src = tmp_path / "TEST.core_desc"
    src.touch()
    src.with_suffix(".ll").write_text(IR)
    dest = src.with_suffix(".td")
    production = "def TEST_ : RVInst_TEST<(outs GPR:$rd), (ins GPR:$rs, simm2:$Imm)>;"

    def execute(*args, **kwargs):
        dest.write_text(production)
        return "Pattern for TEST [test]: (add GPR:$rs, simm2:$Imm)\n"

    def optimize(command, **kwargs):
        return SimpleNamespace(stdout=kwargs["input"])

    with (
        patch("seal5.tools.cdsl2llvm.utils.exec_getout", side_effect=execute),
        patch("seal5.tools.immediate_tests.subprocess.run", side_effect=optimize),
    ):
        files = run_pattern_gen(
            tmp_path,
            src,
            dest,
            xlen=32,
            mattr="+m",
            immediate_operands=["Imm"],
            immediate_types={"Imm": {"width": 2, "signed": True}},
        )
    assert dest.read_text() == production
    assert src.with_suffix(".ll").read_text() == IR
    assert len(files) == 2
    for selector in ("sdag", "gisel"):
        text = src.with_suffix(".test-cg-" + selector + ".ll").read_text()
        assert "name: implTEST_n2" in text and "name: implTEST_1" in text
        assert "%Imm" not in text
    report = json.loads(src.with_suffix(".test-generation.json").read_text())
    assert len(report["functions"]) == 4


def test_generation_metadata_survives_instruction_reports_without_being_summed():
    from seal5.tools.pattern_metrics import report_rows

    rows = [
        {
            "model": "M",
            "set": "S",
            "instruction": "I",
            "mode": "tablegen",
            "status": "success",
            "n_processed_instructions": 1,
            "test_generation_status": "generated",
            "test_generation_reason": "",
            "test_generation_variants": 64,
        }
    ]
    result = report_rows(rows)
    assert result[0]["test_generation_status"] == "generated"
    assert "test_generation_status" not in result[-1]


def test_comparison_threshold_alternative_rejects_off_by_one():
    spec = packed_spec("SEAL5_CV_CMPGE_SCI_H", constant_inputs=True)
    spec["functions"] = ["implSEAL5_CV_CMPGE_SCI_H_5"]
    code = "implSEAL5_CV_CMPGE_SCI_H_5:\n seal5.cv.cmpgt.sci.h a3, a1, 4\n sw a3, 0(a0)\n ret\n.Lfunc_end0:\n"
    assert check_selection(code, spec)["equivalent_variants"] == 1
    with pytest.raises(ValueError):
        check_selection(code.replace(", 4", ", 5"), spec)


def test_zero_and_noop_specializations_do_not_demand_an_arithmetic_opcode():
    from seal5.testgen_utils import identity_test_checks

    code = "define void @implTEST_0(ptr %rd) {\n  ; RV32-MIR: TEST_\n  store i32 0, ptr %rd, align 4\n  ret void\n}"
    result = identity_test_checks(code, 32)
    assert "= COPY $x0" in result and "[[implTEST_0_Z]]" in result and "sw zero, 0(a0)" in result
    assert "RV32-MIR: TEST_" not in result
    code = "define void @implTEST_0(ptr %rd) {\n  ; RV32-MIR: TEST_\n  ret void\n}"
    result = identity_test_checks(code, 32)
    assert "No-op specialization" in result and "RV32-MIR: TEST_" not in result


def test_disabled_generation_does_not_invoke_specialization(tmp_path):
    from seal5.tools.cdsl2llvm import run_pattern_gen

    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/pattern-gen").touch()
    src = tmp_path / "TEST.core_desc"
    src.touch()
    src.with_suffix(".ll").write_text(IR)
    dest = src.with_suffix(".td")

    def execute(*args, **kwargs):
        dest.write_text("def TEST_ : RVInst_TEST<(outs GPR:$rd), (ins GPR:$rs, simm2:$Imm)>;")
        return "Pattern for TEST [test]: (add GPR:$rs, simm2:$Imm)\n"

    with (
        patch("seal5.tools.cdsl2llvm.utils.exec_getout", side_effect=execute),
        patch("seal5.tools.cdsl2llvm.specialize_immediate_tests") as specialize,
    ):
        files = run_pattern_gen(
            tmp_path,
            src,
            dest,
            xlen=32,
            mattr="+m",
            immediate_operands=["Imm"],
            immediate_types={"Imm": {"width": 2, "signed": True}},
            generate_codegen_tests=False,
        )
    assert files == []
    specialize.assert_not_called()
    assert json.loads(src.with_suffix(".test-generation.json").read_text())["reason"] == "test generation disabled"
