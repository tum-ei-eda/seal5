# SPDX-License-Identifier: Apache-2.0
"""Post-increment contracts must be explicit, validated and vendor independent."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys

import pytest

from seal5.post_increment import generate, instruction_metadata, patched_files, mapping_for_instruction
from seal5.settings import ExtensionsSettings, PostIncrementMemorySetting, Seal5Settings


@pytest.fixture
def contract(monkeypatch):
    m = PostIncrementMemorySetting("DEMO_LOAD", "Demo", "load", 32, "result", "addr", "next", "step", "simm12")
    instr = SimpleNamespace(
        name=m.instruction,
        llvm_ins_str="GPR:$addr, seal5_simm12:$step",
        llvm_outs_str="GPR:$result, GPR:$next",
        llvm_constraints=["$addr = $next"],
        llvm_attributes={"mayLoad": 1, "mayStore": 0, "hasSideEffects": 1},
        size=32,
        encoding=[],
    )
    from seal5.backends.riscv_instr_info import writer

    monkeypatch.setattr(writer, "process_encoding", lambda *a, **kw: ([], [writer.EncodingField("step", 20, 12)]))
    return m, instr


def settings_for(*mappings):
    return SimpleNamespace(
        models={
            "demo": SimpleNamespace(
                riscv=SimpleNamespace(xlen=32, post_increment_memory=list(mappings)),
                extensions={"Demo": ExtensionsSettings(vendor=True)},
            )
        },
        riscv=SimpleNamespace(xlen=32),
    )


def test_contract_drives_metadata_without_mutating_model(contract):
    m, instr = contract
    ins, attrs, fmt = instruction_metadata(m, instr)
    assert ins == "GPR:$addr, simm12_lo:$step"
    assert fmt == "InstFormatI"
    assert attrs == {"mayLoad": 1, "mayStore": 0, "hasSideEffects": 0}
    assert instr.llvm_attributes["hasSideEffects"] == 1
    assert "seal5_simm12" in instr.llvm_ins_str
    assert mapping_for_instruction(settings_for(), "demo", "Demo", instr) is None


@pytest.mark.parametrize(
    "change, message",
    [
        ({"llvm_constraints": []}, "tied"),
        ({"llvm_ins_str": "GPR:$step, GPR:$addr"}, "signed 12-bit"),
        ({"llvm_outs_str": "GPR:$next, GPR:$result"}, "operand order"),
        ({"llvm_attributes": {"mayLoad": 1, "mayStore": 1}}, "mayStore"),
        ({"llvm_attributes": {"mayLoad": 1, "isCall": 1}}, "isCall"),
        ({"size": 16}, "I/S encoding"),
    ],
)
def test_invalid_instruction_contract_rejected(contract, change, message):
    m, instr = contract
    instr.__dict__.update(change)
    with pytest.raises(ValueError, match=message):
        instruction_metadata(m, instr)


def test_nonstandard_immediate_encoding_rejected(contract, monkeypatch):
    m, instr = contract
    from seal5.backends.riscv_instr_info import writer

    monkeypatch.setattr(writer, "process_encoding", lambda *a, **kw: ([], [writer.EncodingField("step", 7, 12)]))
    with pytest.raises(ValueError, match="I/S encoding"):
        instruction_metadata(m, instr)


def test_vendor_independent_generation_and_partial_support(contract):
    m, instr = contract
    payload = generate(settings_for(m), {m.instruction: instr})
    assert "RISCV::DEMO_LOAD" in payload["helper"]
    assert "hasVendorXDemo()" in payload["helper"]
    assert "isInt<12>" in payload["helper"]
    assert "XCoreV" not in str(payload) and "XCV" not in str(payload)
    assert "setIndexedLoadAction" in payload["legal"]
    assert "setIndexedStoreAction" not in payload["legal"]
    assert "CandidateOffset && getSeal5PostIncOpcode" in payload["address"]
    assert "setNodeMemRefs" in payload["select"]
    assert "ST.is64Bit()" in payload["helper"]


def test_register_only_mapping_has_no_immediate_conversion(contract):
    m, instr = contract
    m = replace(m, offset_kind="register")
    instr.llvm_ins_str = "GPR:$addr, GPR:$step"
    payload = generate(settings_for(m), {m.instruction: instr})
    assert "getSignedTargetConstant" not in payload["select"]
    assert "isInt<12>" not in payload["helper"]
    assert instruction_metadata(m, instr)[2] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "atomic"),
        ("memory_bits", 64),
        ("offset_kind", "simm6"),
        ("extension", "sign"),
        ("base", "addr;bad"),
        ("writeback", "addr"),
    ],
)
def test_invalid_mapping_rejected(contract, field, value):
    m, instr = contract
    with pytest.raises(ValueError):
        generate(settings_for(replace(m, **{field: value})), {m.instruction: instr})


def test_unknown_duplicate_and_rv64_mappings_rejected(contract):
    m, instr = contract
    with pytest.raises(ValueError, match="Unknown"):
        generate(settings_for(m), {})
    with pytest.raises(ValueError, match="Ambiguous"):
        generate(settings_for(m, m), {m.instruction: instr})
    settings = settings_for(m)
    settings.models["demo"].riscv.xlen = 64
    with pytest.raises(ValueError, match="RV32"):
        generate(settings, {m.instruction: instr})


def test_source_integration_is_idempotent_and_preserves_native_code(contract, tmp_path):
    m, instr = contract
    payload = generate(settings_for(m), {m.instruction: instr})
    target = tmp_path / "llvm/lib/Target/RISCV"
    target.mkdir(parents=True)
    (target / "RISCVISelLowering.cpp").write_text(
        "using namespace llvm;\n"
        "RISCVTargetLowering::RISCVTargetLowering() { original(); }\n"
        "bool RISCVTargetLowering::getPostIndexedAddressParts() { native(); }\n"
    )
    (target / "RISCVISelDAGToDAG.cpp").write_text(
        "using namespace llvm;\n" "void RISCVDAGToDAGISel::Select(SDNode *Node) { native(); }\n"
    )
    (target / "RISCVTargetTransformInfo.cpp").write_text(
        "int RISCVTTIImpl::getPreferredAddressingMode() const { native(); }\n"
    )
    (target / "RISCVISelLowering.h").write_text("class Lowering {\n  bool getPostIndexedAddressParts();\n};\n")
    (target / "RISCVCombine.td").write_text("[sub_to_add, other_combine]")
    (target / "GISel").mkdir()
    for basename, function in (
        ("RISCVLegalizerInfo", "RISCVLegalizerInfo::RISCVLegalizerInfo()"),
        ("RISCVRegisterBankInfo", "RISCVRegisterBankInfo::getInstrMapping()"),
        ("RISCVInstructionSelector", "RISCVInstructionSelector::select(MachineInstr &MI)"),
    ):
        (target / "GISel" / (basename + ".cpp")).write_text("using namespace llvm;\n" + function + " { native(); }\n")
    files = patched_files(tmp_path, payload)
    for path, content in files.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    assert patched_files(tmp_path, payload) == files
    assert "native();" in files["llvm/lib/Target/RISCV/RISCVISelDAGToDAG.cpp"]
    (target / "RISCVISelDAGToDAG.cpp").write_text("unrecognized LLVM source")
    with pytest.raises(ValueError):
        patched_files(tmp_path, payload)


def test_empty_configuration_removes_stale_index(tmp_path):
    config = tmp_path / "settings.yml"
    config.write_text("{}\n")
    index = tmp_path / "index.yml"
    index.write_text("stale")
    subprocess.run(
        [sys.executable, "-m", "seal5.post_increment", "--yaml", str(config), "--index", str(index)], check=True
    )
    assert not index.exists()


def test_corev_configuration_deserializes_contracts():
    config = Path(__file__).resolve().parents[1] / "examples/corev/cfg/XCoreVMem.yml"
    settings = Seal5Settings.from_yaml_file(config)
    rules = settings.models["XCoreVMem"].riscv.post_increment_memory
    assert len(rules) == 16
    assert all(isinstance(m, PostIncrementMemorySetting) for m in rules)
    assert {m.instruction for m in rules} == {
        f"SEAL5_CV_{op}_{mode}_inc"
        for op in ("LB", "LBU", "LH", "LHU", "LW", "SB", "SH", "SW")
        for mode in ("ri", "rr")
    }


def test_gisel_partial_contracts_are_feature_guarded(contract):
    m, instr = contract
    payload = generate(settings_for(m), {m.instruction: instr})
    assert "RISCV::DEMO_LOAD" in payload["gisel_helper"]
    assert "hasVendorXDemo()" in payload["gisel_helper"]
    assert "hasOrderedMemoryRef" in payload["gisel_helper"]
    assert "MRI.getVRegDef(Offset) == &MI" in payload["gisel_helper"]
    assert "isInt<12>" in payload["gisel_helper"]
    assert "cloneMemRefs" in payload["gisel_select"]
    assert "constrainSelectedInstRegOperands" in payload["gisel_select"]
    assert "Q.Types[0] == LLT::scalar(32)" in payload["gisel_legal"]
    # With no store contract, the indexed-store rule must never be legal.
    store = payload["gisel_legal"].split("TargetOpcode::G_INDEXED_STORE")[1]
    assert "&& (false)" in store
    assert "XCoreV" not in str(payload)


@pytest.mark.parametrize("major, operand", [(21, "simm12"), (22, "simm12_lo"), (23, "simm12_lo")])
@pytest.mark.parametrize("kind", ["load", "store"])
def test_post_increment_versioned_immediate(contract, monkeypatch, major, operand, kind):
    from seal5.backends.riscv_instr_info import writer

    m, instr = contract
    if kind == "store":
        m = replace(m, kind="store")
        instr.llvm_ins_str = "GPR:$result, GPR:$addr, seal5_simm12:$step"
        instr.llvm_outs_str = "GPR:$next"
        instr.llvm_attributes = {"mayLoad": 0, "mayStore": 1}
        monkeypatch.setattr(
            writer,
            "process_encoding",
            lambda *a, **kw: ([], [writer.EncodingField("step{11-5}", 25, 7), writer.EncodingField("step{4-0}", 7, 5)]),
        )
    ins, _, fmt = instruction_metadata(m, instr, llvm_major_version=major)
    assert ins.endswith(f"{operand}:$step")
    assert fmt == ("InstFormatI" if kind == "load" else "InstFormatS")
