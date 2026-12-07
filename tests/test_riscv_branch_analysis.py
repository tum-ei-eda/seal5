# SPDX-License-Identifier: Apache-2.0
"""Custom conditional branches need their modeled MC displacement position."""

import sys
from types import SimpleNamespace

import pytest

from seal5.backends.riscv_disass import writer
from seal5.model import Seal5InstrAttribute as IA, Seal5OperandAttribute as OA
from seal5.settings import Seal5Settings


def branch(name="BNZ", inputs="GPR:$rs1, patterngen_btarget:$offset", outputs=""):
    return SimpleNamespace(
        name=name,
        attributes={IA.IS_BRANCH: []},
        operands={"offset": SimpleNamespace(attributes={OA.IS_BRANCH_OFFS: []})},
        llvm_ins_str=inputs,
        llvm_outs_str=outputs,
    )


@pytest.mark.parametrize(
    "inputs,outputs,index",
    [
        ("GPR:$rs1, patterngen_btarget:$offset", "", 1),
        ("GPR:$rs1, GPR:$rs2, patterngen_btarget:$offset", "", 2),
        ("GPR:$rs1, seal5_simm5:$constant, patterngen_btarget:$offset", "", 2),
        ("patterngen_btarget:$offset, GPR:$rs1, seal5_simm5:$constant", "", 0),
        ("patterngen_btarget:$offset, GPR:$rs1", "GPR:$rd", 1),
    ],
)
def test_displacement_uses_mc_order(inputs, outputs, index):
    text = writer.gen_branch_analysis([branch(inputs=inputs, outputs=outputs)])
    assert "case RISCV::BNZ:" in text
    assert f"Target = Addr + Inst.getOperand({index}).getImm();" in text
    assert f"Inst.getNumOperands() <= {index} || !Inst.getOperand({index}).isImm()" in text


def test_nonbranches_are_ignored_and_ambiguous_offsets_rejected():
    instr = branch()
    instr.attributes = {}
    assert writer.gen_branch_analysis([instr]) == ""
    instr.attributes = {IA.IS_BRANCH: []}
    instr.operands["other"] = instr.operands["offset"]
    with pytest.raises(ValueError, match="expected one branch displacement"):
        writer.gen_branch_analysis([instr])


def test_analysis_is_emitted_as_a_global_patch(tmp_path, monkeypatch):
    settings = Seal5Settings.from_dict(
        {
            "llvm": {"state": {"version": {"major": 22}}},
            "models": {"Model": {"extensions": {"Custom": {"enc_sizes": [32]}}}},
        }
    )
    extension = settings.models["Model"].extensions["Custom"]
    model = SimpleNamespace(
        settings=settings,
        sets={"Custom": SimpleNamespace(name="Custom", settings=extension, instructions={"BNZ": branch()})},
    )
    monkeypatch.setattr(writer, "load_model", lambda *a, **kw: model)
    index = tmp_path / "index.yml"
    monkeypatch.setattr(sys, "argv", ["writer", "Model.seal5model", "--index", str(index)])
    writer.main()
    # The patch must survive index serialization and address the analysis hook.
    assert "riscv_branch_analysis" in index.read_text()
    assert "case RISCV::BNZ:" in index.read_text()
    assert "RISCVMCTargetDesc.cpp" in index.read_text()
