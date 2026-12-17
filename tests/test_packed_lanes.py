# SPDX-License-Identifier: Apache-2.0
"""Validate packed-lane contracts and their generic source integration."""

from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys

import pytest

from seal5.packed_lanes import collect, generate, patched_files
from seal5.settings import Seal5Settings

ROOT = Path(__file__).resolve().parents[1]


def settings():
    return Seal5Settings.from_yaml_file(ROOT / "examples/corev/cfg/XCoreVSimd.yml")


def instructions(s):
    result = {}
    for model in s.models.values():
        for rule in model.riscv.packed_lanes or []:
            for step in (rule.build or []) + ([rule.insert] if rule.insert else []):
                inputs = ["GPR:$" + name for name in step.operands]
                if step.preserve:
                    inputs.insert(0, "GPR:$" + step.preserve)
                if step.index:
                    inputs.append(f"seal5_uimm{(rule.lanes - 1).bit_length()}:${step.index}")
                result[step.instruction] = SimpleNamespace(
                    llvm_ins_str=", ".join(inputs),
                    llvm_outs_str="GPR:$out",
                    llvm_constraints=[f"${step.preserve} = $out"] if step.preserve else [],
                    llvm_attributes={},
                )
    return result


def test_generic_contract_and_operand_order():
    s = settings()
    model = s.models.pop("XCoreVSimd")
    s.models["TestModel"] = model
    ext = model.extensions.pop("XCoreVSimd")
    model.extensions["TestExt"] = ext
    for rule in model.riscv.packed_lanes:
        rule.set_name = "TestExt"
        for step in (rule.build or []) + [rule.insert]:
            step.instruction = step.instruction.replace("SEAL5_CV_", "TEST_")
    ins = instructions(s)
    ins["TEST_PACK"].llvm_ins_str = "GPR:$rs2, GPR:$rs1"
    payload = generate(s, ins)
    assert "CoreV" not in str(payload)
    assert "Inputs[0], Inputs[1]" in payload["gisel"]
    assert "DAG.getAnyExtOrTrunc(Op.getOperand(0)" in payload["dag"]
    assert "ST.hasVInstructions()" in payload["dag"]
    assert "G_EXTRACT_VECTOR_ELT" in payload["gisel"]
    assert "getSplatValue()" in payload["dag"]


@pytest.mark.parametrize("bad", ["partial", "overlap", "range", "tie", "effects", "index", "duplicate", "extension"])
def test_reject_invalid_contract(bad):
    s = settings()
    rules = s.models["XCoreVSimd"].riscv.packed_lanes
    ins = instructions(s)
    rule = rules[0]
    if bad == "partial":
        rule.build.pop()
    elif bad == "overlap":
        rule.build[1].operands["rs1"] = 1
    elif bad == "range":
        rule.build[0].operands["rs1"] = 4
    elif bad == "tie":
        ins[rule.insert.instruction].llvm_constraints = []
    elif bad == "effects":
        ins[rule.build[0].instruction].llvm_attributes = {"mayStore": 1}
    elif bad == "index":
        ins[rule.insert.instruction].llvm_ins_str = ins[rule.insert.instruction].llvm_ins_str.replace("uimm2", "uimm1")
    elif bad == "duplicate":
        rules.append(rule)
    else:
        rule.set_name = "Missing"
    with pytest.raises(ValueError):
        collect(s, ins)


@pytest.mark.parametrize("dot", [False, True])
def test_patch_application_idempotence_and_provenance(tmp_path, dot):
    from seal5.patch_provenance import run_with_provenance, capture

    s = settings()
    payload = generate(s, instructions(s))
    base = tmp_path / "llvm/lib/Target/RISCV"
    (base / "GISel").mkdir(parents=True)
    (base / "RISCVISelLowering.cpp").write_text(
        "RISCVTargetLowering::RISCVTargetLowering() { original(); }\n"
        "SDValue RISCVTargetLowering::LowerOperation() { return original(); }\n"
    )
    (base / "RISCVTargetTransformInfo.cpp").write_text(
        "int RISCVTTIImpl::getVectorInstrCost() { return original(); }\n"
        "int RISCVTTIImpl::getScalarizationOverhead() { return original(); }\n"
    )
    for name in ["RISCVPreLegalizerCombiner", "RISCVO0PreLegalizerCombiner"]:
        (base / "GISel" / (name + ".cpp")).write_text(
            "#define GET_GICOMBINER_DEPS\nvoid f() {\n"
            "auto *CSEInfo = &Wrapper.get(TPC.getCSEConfig());\n"
            + ("return Combined || Seal5Changed;" if dot else "return Impl.combineMachineInstrs();")
            + "\n}\n"
        )
    for path, content in patched_files(tmp_path, payload).items():
        p = tmp_path / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    for path, content in patched_files(tmp_path, payload).items():
        assert (tmp_path / path).read_text() == content
    patch = SimpleNamespace(provenance=None, index=None)
    run_with_provenance(lambda _, settings: capture(settings, patch), "riscv_packed_lanes", None, settings=s)
    assert patch.provenance["sets"] == ["XCoreVSimd"]
    assert len(patch.provenance["instructions"]) == 5
    assert patch.provenance["support_area"] == "Code generation / lowering"


def test_actual_corev_model(tmp_path):
    def run(module, *args):
        result = subprocess.run([sys.executable, "-m", module, *map(str, args)], capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr

    s = settings()
    cfg = tmp_path / "settings.yml"
    s.to_yaml_file(cfg)
    run(
        "seal5.frontends.coredsl",
        ROOT / "examples/corev/cdsl/XCoreVSimd.core_desc",
        "-I",
        ROOT / "examples/common/cdsl/rv_base",
        "--allow-undefined-const",
        "-o",
        tmp_path,
    )
    run("seal5.transform.converter", tmp_path / "XCoreVSimd.m2isarmodel", "--prefix", "SEAL5_")
    model = tmp_path / "XCoreVSimd.seal5model"
    names = instructions(s)
    run(
        "seal5.transform.filter_model.filter",
        model,
        "--keep-sets",
        "XCoreVSimd",
        "--keep-instructions",
        ",".join(n + "$" for n in names),
    )
    for mod in [
        "eliminate_rd_cmp_zero.transform",
        "detect_registers.detect",
        "collect_register_operands.collect",
        "collect_immediate_operands.collect",
        "collect_operand_types.collect",
        "detect_inouts.collect",
    ]:
        run("seal5.transform." + mod, model)
    run("seal5.transform.process_settings.transform", model, "--yaml", cfg)
    from seal5.model_utils import load_model

    ins = {i.name: i for i in load_model(model).sets["XCoreVSimd"].instructions.values()}
    assert len(collect(s, ins)) == 2
    assert "Inputs[1], Inputs[0]" in generate(s, ins)["gisel"]


def test_disabled_and_independent_operations():
    s = settings()
    model = s.models["XCoreVSimd"]
    model.riscv.packed_lanes = []
    assert generate(s, {}) == {}
    s = settings()
    rule = s.models["XCoreVSimd"].riscv.packed_lanes[0]
    s.models["XCoreVSimd"].riscv.packed_lanes = [rule]
    rule.build = None
    payload = generate(s, instructions(s))
    assert "ISD::BUILD_VECTOR" not in payload["dag"]
    assert payload["tti_build"] == ""
    assert "ISD::INSERT_VECTOR_ELT" in payload["dag"]
