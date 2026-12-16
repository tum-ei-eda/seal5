# SPDX-License-Identifier: Apache-2.0
"""Packed-dot policy generation and LLVM API compatibility regressions."""

import subprocess
from types import SimpleNamespace

import pytest
import yaml

from seal5.dot_tti import generate, patched_files


def mapping(**kw):
    return SimpleNamespace(
        **(
            dict(vectorize=True, selectors=["dagisel", "gisel"], signedness=["signed", "signed"], lanes=4, lane_width=8)
            | kw
        )
    )


def test_opt_in_and_contract_validation():
    assert generate([(mapping(vectorize=False), "HasMyPacked")]) == []
    for kw in [dict(selectors=["gisel"]), dict(signedness=["signed", "unsigned"])]:
        with pytest.raises(ValueError):
            generate([(mapping(**kw), "HasMyPacked")])


@pytest.mark.parametrize("version", [21, 22, 23])
def test_api_adaptation_and_idempotent_patch(tmp_path, version):
    target = tmp_path / "llvm/lib/Target/RISCV"
    target.mkdir(parents=True)
    (target / "RISCVTargetTransformInfo.h").write_text(
        """class RISCVTTIImpl {
public:
  bool isLegalToVectorizeReduction(const RecurrenceDescriptor &RdxDesc, ElementCount VF) const override {
    if (!VF.isScalable()) return true;
    return originalLegality();
  }
};
"""
    )
    (target / "RISCVTargetTransformInfo.cpp").write_text("// existing target code\n")
    basic = tmp_path / "llvm/include/llvm/CodeGen/BasicTTIImpl.h"
    basic.parent.mkdir(parents=True)
    basic.write_text(
        "getMulAccReductionCost(bool IsUnsigned, "
        + ("unsigned RedOpcode, " if version >= 22 else "")
        + "Type *ResTy, VectorType *Ty, TTI::TargetCostKind CostKind) const override {}\n"
    )
    vp = tmp_path / "llvm/lib/Transforms/Vectorize/LoopVectorize.cpp"
    vp.parent.mkdir(parents=True)
    name = "tryToBuildVPlan" if version == 23 else "tryToBuildVPlanWithVPRecipes"
    vp.write_text(f"VPlanPtr LoopVectorizationPlanner::{name}(VPlanPtr Plan, VFRange &Range) {{\n return Plan;\n}}\n")
    if version != 23:
        with vp.open("a") as f:
            f.write("VPlanPtr LoopVectorizationPlanner::tryToBuildVPlan(VFRange &Range) { return {}; }\n")
    entries = generate([(mapping(), "HasMyPacked")])
    import difflib

    diffs = []
    for path, content in patched_files(tmp_path, entries).items():
        p = tmp_path / path
        diffs.extend(
            difflib.unified_diff(
                p.read_text().splitlines(True) if p.exists() else [],
                content.splitlines(True),
                fromfile="a/" + path if p.exists() else "/dev/null",
                tofile="b/" + path,
            )
        )
    patch = tmp_path / "policy.patch"
    patch.write_text("".join(diffs))
    subprocess.run(["git", "apply", "--check", str(patch)], cwd=tmp_path, check=True)
    subprocess.run(["git", "apply", str(patch)], cwd=tmp_path, check=True)
    for path, content in patched_files(tmp_path, entries).items():
        assert (tmp_path / path).read_text() == content
    cpp = (target / "seal5/Seal5DotTTI.inc").read_text()
    assert "ST->hasMyPacked()" in cpp and "CoreV" not in cpp
    assert ("unsigned RedOpcode" in cpp) == (version >= 22)
    assert "VF == ElementCount::getFixed(4)" in cpp
    assert "Mul->hasOneUse()" in cpp
    assert "ST->hasVInstructions()" in cpp and "ST->is64Bit()" in cpp
    assert "originalLegality()" in (target / "RISCVTargetTransformInfo.h").read_text()
    assert "TTI.isLegalToVectorizeReduction(R.second, VF)" in vp.read_text()


def test_corev_enables_all_contracts():
    from pathlib import Path
    from seal5.settings import Seal5Settings
    from seal5.dot import collect

    data = yaml.safe_load((Path(__file__).parents[1] / "examples/corev/cfg/XCoreVSimd.yml").read_text())
    entries = generate(collect(Seal5Settings.from_dict(data)))
    assert {(e["width"], e["unsigned"]) for e in entries} == {(8, False), (8, True), (16, False), (16, True)}
