# SPDX-License-Identifier: Apache-2.0
"""Selector results and identity semantics must not hide each other."""

from seal5.testgen_utils import identity_test_checks, selector_test_contents
from seal5.backends.report.test_results.writer import selector_counts, test_selector as selector_for_test


def test_selectors_have_independent_run_commands():
    text = (
        "; RUN: llc %s -global-isel=1 -global-isel-abort=1 -stop-after=instruction-select -o - \\\n"
        "; RUN: | FileCheck %s\n"
    )
    result = selector_test_contents(text)
    assert "-global-isel=0 -stop-after=finalize-isel" in result["sdag"]
    assert "-global-isel=1 -global-isel-abort=1 -stop-after=instruction-select" in result["gisel"]
    assert result["sdag"].count("; RUN:") == 1
    assert "-global-isel=1" not in result["sdag"]
    assert "-global-isel=0" not in result["gisel"]


def test_declared_gisel_exclusion_is_not_reported_as_pass():
    result = selector_test_contents("; RUN: llc %s -global-isel=0\n", dag_only=True)
    assert "; UNSUPPORTED: true" in result["gisel"]
    assert "UNSUPPORTED" not in result["sdag"]


def test_duplicate_existing_selector_commands_are_not_repeated():
    result = selector_test_contents("; RUN: llc %s -global-isel=0\n; RUN: llc %s -global-isel=1 -global-isel-abort=1\n")
    assert all(text.count("; RUN:") == 1 for text in result.values())


def test_identity_checks_original_operand_and_destination():
    text = (
        "define void @implEXTRACT_0_31(ptr noalias %rd, i32 %value) {\n"
        "  ; RV32-MIR: {{^ *[^;]*}} EXTRACT{{[ ,]}}\n"
        "  store i32 %value, ptr %rd, align 4\n"
        "  ret void\n"
        "}\n"
    )
    result = identity_test_checks(text, 32)
    assert "; RV32-MIR: EXTRACT" not in result
    assert "= COPY $x10" in result and "= COPY $x11" in result
    assert "; RV32-ASM: sw a1, 0(a0)" in result
    assert "store i32 %value, ptr %rd" in result
    assert "[[implEXTRACT_0_31_V]]" in result


def test_nonidentity_and_effectful_functions_keep_strict_checks():
    for body in [
        "%r = add i32 %value, 1\n  store i32 %r, ptr %rd, align 4",
        "store volatile i32 %value, ptr %rd, align 4",
        "call void @effect()\n  store i32 %value, ptr %rd, align 4",
    ]:
        text = f"define void @implTEST(ptr %rd, i32 %value) {{\n  ; RV32-MIR: TEST\n  {body}\n  ret void\n}}\n"
        assert identity_test_checks(text, 32) == text


def test_report_preserves_selector_failures_and_exclusions():
    rows = [
        dict(selector=selector_for_test(name), result=result)
        for name, result in [
            ("A.test-cg-sdag.ll", "PASS"),
            ("A.test-cg-gisel.ll", "FAIL"),
            ("B.test-cg-gisel.ll", "UNSUPPORTED"),
            ("legacy.test-cg.ll", "PASS"),
        ]
    ]
    counts = selector_counts(rows)
    assert counts["sdag_pass"] == 1
    assert counts["gisel_fail"] == 1
    assert counts["gisel_unsupported"] == 1
    assert counts["gisel_pass"] == 0
    assert rows[-1]["selector"] == "unspecified"


def test_coverage_distinguishes_existence_from_success_and_exclusion():
    from seal5.backends.report.test_results.writer import coverage_evidence

    tests = [("cg", "A.test-cg-sdag.ll", "ll", "PASS"), ("cg", "A.test-cg-gisel.ll", "ll", "UNSUPPORTED")]
    result = coverage_evidence("A", "cg", "ll", True, tests)
    assert result["validation"] == "partial"
    assert result["sdag_validation"] == "passed"
    assert result["gisel_validation"] == "unsupported"
    assert not result["missing_required"]
    tests.append(("cg", "legacy.test-cg.ll", "ll", "FAIL"))
    assert coverage_evidence("A", "cg", "ll", True, tests)["validation"] == "failed"
    missing = coverage_evidence("A", "cg", "c", True, tests)
    assert missing["missing_required"]
    assert missing["expected_file"] == "A.test-cg.c"
    assert missing["validation"] == "unobserved"


def test_any_codegen_input_format_satisfies_one_coverage_requirement():
    from seal5.backends.report.test_results.writer import coverage_evidence

    for fmt in ("c", "ll", "mir"):
        result = coverage_evidence("A", "cg", "c|ll|mir", True, [("cg", f"A.test-cg.{fmt}", fmt, "PASS")])
        assert not result["missing_required"]
        assert result["validation"] == "passed"
        assert result["observed_formats"] == fmt
    result = coverage_evidence("A", "cg", "c|ll|mir", True, [("mc", "A.test-mc.s", "s", "PASS")])
    assert result["missing_required"]
