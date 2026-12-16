# SPDX-License-Identifier: Apache-2.0
"""Exercise opt-in word rotate combines independently of any particular extension."""

import subprocess
import sys

import pytest
import yaml

from seal5.backends.riscv_legalizer import rotates
from seal5.backends.riscv_legalizer.patch import materialize
from seal5.backends.riscv_legalizer.writer import effective_rules, generate, rotate_guards
from seal5.settings import RISCVLegalizerSetting as Rule, RISCVLegalizerSettings as Rules


def word_rotates(width, **options):
    return Rule(name=["ROTL", "ROTR"], types=f"i{width}", xlen=width, **options)


@pytest.mark.parametrize("selector", ["dagisel", "gisel"])
def test_rotate_guards_and_overrides(selector):
    rules = {
        "common": Rules(
            ops=[
                word_rotates(32, onlyif="HasFoo", canonicalize_rotates=True),
                word_rotates(64, onlyif=["HasBar", "HasBaz"], canonicalize_rotates=True),
            ]
        ),
        selector: Rules(ops=[Rule(name="ROTR", types="i32", xlen=32, onlyif="HasFoo", action="lower")]),
    }
    guards = list(rotate_guards(effective_rules(rules, selector), selector))
    assert len(guards) == 1
    assert "hasFoo" not in guards[0] and "hasBar()" in guards[0] and "hasBaz()" in guards[0]
    assert "is64Bit()" in guards[0] and "!" not in guards[0]
    rules[selector].ops[0].onlyif = "HasOverride"
    guards = list(rotate_guards(effective_rules(rules, selector), selector))
    rv32 = next(cond for cond in guards if "hasFoo" in cond)
    assert "!(" in rv32 and "hasOverride()" in rv32
    rules = {"common": Rules(ops=[word_rotates(32)])}
    assert not list(rotate_guards(effective_rules(rules, selector), selector))


@pytest.mark.parametrize(
    "rule",
    [
        Rule(name="ROTR", types="i32", xlen=32, canonicalize_rotates=True),
        Rule(name=["ROTL", "ROTR"], types="i32", xlen=64, canonicalize_rotates=True),
        word_rotates(32, action="lower", canonicalize_rotates=True),
        word_rotates(32, gisel_min_scalar=True),
        Rule(name="BITREVERSE", types="v4i8", gisel_min_scalar=True),
        Rule(name="BITREVERSE", types=["i16", "i32"], gisel_min_scalar=True),
        Rule(name="BITREVERSE", types="i32", action="lower", gisel_min_scalar=True),
    ],
)
def test_bad_options(rule):
    with pytest.raises(ValueError):
        generate({"common": Rules(ops=[rule])}, "gisel")


@pytest.mark.parametrize("selector", ["dagisel", "gisel"])
def test_rotate_patch_from_yaml(tmp_path, selector):
    config = tmp_path / "input.yml"
    config.write_text(
        """riscv:
  legalization:
    common:
      ops:
      - name: [ROTR, ROTL]
        types: i64
        xlen: 64
        onlyif: HasOtherISA
        canonicalize_rotates: true
      - name: BITREVERSE
        types: i64
        xlen: 64
        onlyif: HasOtherISA
        gisel_min_scalar: true
"""
    )
    index = tmp_path / "index.yml"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "seal5.backends.riscv_legalizer.writer",
            "none",
            "--selector",
            selector,
            "--yaml",
            config,
            "--index",
            index,
            "-o",
            tmp_path / "rules.cpp",
        ],
        check=True,
    )
    rules, combine = yaml.safe_load(index.read_text())["artifacts"]
    assert (".minScalar(0, LLT::scalar(64))" in rules["content"]) == (selector == "gisel")
    key = rules["key"]
    marker = f"// test - {key} - INSERTION_START\n// test - {key} - INSERTION_END\n"
    if selector == "dagisel":
        marker = "RISCVTargetLowering::RISCVTargetLowering() {\n" + marker + "}\n"
        source = "void RISCVDAGToDAGISel::PreprocessISelDAG() {\n  switch (N->getOpcode()) {\n  }\n}\n"
    else:
        source = 'def RISCVPostLegalizerCombiner : GICombiner<"RISCVPostLegalizerCombinerImpl", [native]> {}\n'
    for artifact, text in [(rules, marker), (combine, source)]:
        path = tmp_path / artifact["dest_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    patch = tmp_path / "rules.patch"
    materialize(index, tmp_path, patch, selector)
    assert "hasOtherISA()" in patch.read_text() and "OpenASIP" not in patch.read_text()
    assert "getXLen()" in combine["content"]
    updated = rotates.install(source, combine["content"], selector)
    assert rotates.install(updated, combine["content"], selector) == updated
    if selector == "gisel":
        assert "[seal5_constant_rotate, native]" in updated
    with pytest.raises(ValueError):
        rotates.install("", combine["content"], selector)
