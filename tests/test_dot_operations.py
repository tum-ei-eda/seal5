# SPDX-License-Identifier: Apache-2.0
"""Test packed dot-product mappings and instruction selector generation."""

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from seal5.dot import generate as generate_impl, validate_dot, validate_instruction, instruction_pattern, insert_body
from seal5.operations import legalization_defaults
from seal5.settings import Seal5Settings

ROOT = Path(__file__).resolve().parents[1]


def settings():
    data = yaml.safe_load((ROOT / "examples/corev/cfg/XCoreVSimd.yml").read_text())
    data["models"]["XCoreVSimd"]["extensions"] = {"XCoreVSimd": {"vendor": True}}
    # Most tests isolate selection from the separately tested vectorizer policy.
    for mapping in data["models"]["XCoreVSimd"]["riscv"]["operations"]:
        mapping["vectorize"] = False
    return Seal5Settings.from_dict(data)


def generate(s):
    instrs = {}
    for model in s.models.values():
        for m in model.riscv.operations:
            for name in filter(None, [m.instruction, m.accumulating_instruction]):
                accumulated = name == m.accumulating_instruction
                ops = ([m.accumulator] if accumulated else []) + m.operands
                instrs[name] = SimpleNamespace(
                    name=name,
                    llvm_ins_str=", ".join("GPR:$" + op for op in ops),
                    llvm_outs_str="GPR:$result",
                    llvm_writes=["result"],
                    llvm_constraints=(f"${m.accumulator} = $result" if accumulated else ""),
                    llvm_attributes={},
                )
    return generate_impl(s, instrs)


def test_generic_generation_and_selector_limits():
    s = settings()
    generated = generate(s)
    assert len(generated["nodes"].split(" : SDNode<")) == 5
    assert "getMachineNode" not in generated["combine"]
    assert "SEAL5_CV_" not in generated["combine"]
    assert "Product.hasOneUse()" in generated["combine"]
    assert "return N->hasOneUse()" in generated["nodes"]
    assert legalization_defaults(s, "gisel") == []
    mapping = s.models["XCoreVSimd"].riscv.operations[0]
    assert "G_VECREDUCE_ADD" in generated["gisel"]
    mapping.selectors = ["invalid"]
    with pytest.raises(ValueError, match="selectors"):
        validate_dot(mapping)


def test_no_vendor_assumptions_and_mixed_signedness():
    s = settings()
    model = s.models.pop("XCoreVSimd")
    s.models["AnotherModel"] = model
    ext = model.extensions.pop("XCoreVSimd")
    model.extensions["AnotherExtension"] = ext
    model.riscv.operations = model.riscv.operations[:1]
    m = model.riscv.operations[0]
    m.set_name = "AnotherExtension"
    m.instruction = "TEST_DOT"
    m.accumulating_instruction = "TEST_ACC_DOT"
    m.signedness = ["signed", "unsigned"]
    out = generate(s)
    assert "CoreV" not in str(out)
    assert "hasVendorXAnotherExtension()" in out["combine"]
    assert "SDNPCommutative" not in out["nodes"]
    assert "std::swap(A, B)" in out["combine"]


def test_operand_contract_and_accumulator_order():
    m = settings().models["XCoreVSimd"].riscv.operations[0]
    instr = SimpleNamespace(
        name=m.accumulating_instruction,
        llvm_ins_str="GPR:$rs2, GPR:$rd, GPR:$rs1",
        llvm_outs_str="GPR:$rd_wb",
        llvm_writes=["GPR:$rd_wb"],
        llvm_constraints="$rd = $rd_wb",
        llvm_attributes={},
    )
    validate_instruction(m, instr)
    pat = instruction_pattern(m, instr)
    assert "(add GPR:$rd, (seal5_dot_4x8_ss_oneuse GPR:$rs1, GPR:$rs2))" in pat
    assert f"({m.accumulating_instruction} GPR:$rs2, GPR:$rd, GPR:$rs1)" in pat
    instr.llvm_attributes = {"Uses": "[X1]"}
    with pytest.raises(ValueError, match="pure dot"):
        validate_instruction(m, instr)


def test_source_insertion_is_idempotent():
    source = "SDValue RISCVTargetLowering::PerformDAGCombine() { /* } */ return {}; }"
    one = insert_body(source, "RISCVTargetLowering::PerformDAGCombine(", "code;\n")
    assert insert_body(one, "RISCVTargetLowering::PerformDAGCombine(", "code;\n") == one


def test_actual_corev_model_and_patterns(tmp_path):
    def run(module, *args):
        p = subprocess.run([sys.executable, "-m", module, *map(str, args)], capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr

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
    model = tmp_path / "XCoreVSimd.seal5model"
    run("seal5.transform.converter", tmp_path / "XCoreVSimd.m2isarmodel", "--prefix", "SEAL5_")
    names = [
        name for m in s.models["XCoreVSimd"].riscv.operations for name in (m.instruction, m.accumulating_instruction)
    ]
    run(
        "seal5.transform.filter_model.filter",
        model,
        "--keep-sets",
        "XCoreVSimd",
        "--keep-instructions",
        ",".join(n + "$" for n in names),
    )
    for mod in (
        "eliminate_rd_cmp_zero.transform",
        "detect_registers.detect",
        "collect_register_operands.collect",
        "collect_immediate_operands.collect",
        "collect_operand_types.collect",
        "detect_inouts.collect",
    ):
        run("seal5.transform." + mod, model)
    run("seal5.transform.process_settings.transform", model, "--yaml", cfg)
    import shutil

    s.meta_dir = str(tmp_path / "meta")
    s.models_dir.mkdir(parents=True)
    shutil.copyfile(model, s.models_dir / model.name)
    s.to_yaml_file(cfg)
    index = tmp_path / "dot-index.yml"
    run("seal5.dot", "--yaml", cfg, "--index", index)
    assert "G_VECREDUCE_ADD" in yaml.safe_load(index.read_text())["dot"]["gisel"]
    output = tmp_path / "generated"
    output.mkdir()
    run("seal5.backends.riscv_instr_info.writer", model, "-o", output, "--splitted", "--no-add-intrinsics")
    files = list((output / "XCoreVSimd").glob("*.td"))
    assert len(files) == 8
    for p in files:
        text = p.read_text()
        assert "hasSideEffects = 0" in text
        assert "seal5_dot_" in text
        assert ("_oneuse" in text) == ("_SDOT" in p.name)
    tblgen = os.environ.get("SEAL5_TEST_LLVM_TBLGEN")
    includes = os.environ.get("SEAL5_TEST_LLVM_INCLUDE")
    if tblgen and includes:
        fixture = tmp_path / "dot.td"
        fixture.write_text(
            """include "llvm/Target/Target.td"
def R0 : Register<"r0">;
def GPR : RegisterClass<"RISCV", [i32], 32, (add R0)>;
def HasVendorXCoreVSimd : Predicate<"true">;
def IsRV32 : Predicate<"true">;
def TestInfo : InstrInfo;
def TestTarget : Target { let InstructionSet = TestInfo; }
"""
            + generate(s)["nodes"]
            + "\n".join(p.read_text() for p in files)
        )
        for mode in ("-gen-dag-isel", "-gen-global-isel"):
            out = tmp_path / (mode + ".inc")
            subprocess.run([tblgen, mode, str(fixture), "-I", includes, "-o", str(out)], check=True)
            if mode == "-gen-dag-isel":
                assert all(name in out.read_text() for name in names)
            else:
                # GISel uses generated early selection, not imported SDNode patterns.
                assert all(name not in out.read_text() for name in names)


def test_materialized_patch_applies_and_is_repeatable(tmp_path):
    from seal5.dot import materialize, patched_files

    target = tmp_path / "llvm/lib/Target/RISCV"
    target.mkdir(parents=True)
    (target / "RISCVSelectionDAGInfo.h").write_text("#define GET_SDNODE_ENUM\n")
    (target / "RISCVInstrInfo.td").write_text("// RISCVInstrInfo.td - riscv_instr_info_includes - INSERTION_START\n")
    (target / "RISCVISelLowering.cpp").write_text(
        """RISCVTargetLowering::RISCVTargetLowering() { initialize(); }
SDValue RISCVTargetLowering::PerformDAGCombine() { return {}; }
"""
    )
    (target / "GISel").mkdir()
    for name in ("RISCVPreLegalizerCombiner", "RISCVO0PreLegalizerCombiner"):
        (target / "GISel" / (name + ".cpp")).write_text(
            "#define GET_GICOMBINER_DEPS\n"
            "bool run(MachineFunction &MF) {\n"
            "  if (MF.getProperties().hasFailedISel())\n    return false;\n"
            "  auto *CSEInfo = &Wrapper.get(TPC.getCSEConfig());\nreturn Impl.combineMachineInstrs();\n}\n"
        )
    (target / "GISel/RISCVLegalizerInfo.cpp").write_text("RISCVLegalizerInfo::RISCVLegalizerInfo() {}\n")
    (target / "GISel/RISCVInstructionSelector.cpp").write_text(
        "bool RISCVInstructionSelector::select(MachineInstr &MI) {}\n"
    )
    payload = generate(settings())
    index = tmp_path / "index.yml"
    index.write_text(yaml.safe_dump({"artifacts": [], "extensions": [], "dot": payload}))
    patch = tmp_path / "dot.patch"
    materialize(index, tmp_path, patch)
    subprocess.run(["git", "apply", "--check", str(patch)], cwd=tmp_path, check=True)
    subprocess.run(["git", "apply", str(patch)], cwd=tmp_path, check=True)
    for path, content in patched_files(tmp_path, payload).items():
        assert (tmp_path / path).read_text() == content


@pytest.mark.parametrize(
    "field,value",
    [
        ("type", "i64"),
        ("lane_width", 32),
        ("lanes", 8),
        ("signedness", ["signed"]),
        ("operands", ["a", "a"]),
        ("accumulator", None),
    ],
)
def test_invalid_dot_contract_rejected(field, value):
    mapping = settings().models["XCoreVSimd"].riscv.operations[0]
    setattr(mapping, field, value)
    with pytest.raises(ValueError):
        validate_dot(mapping)


def test_selectors_are_independent():
    s = settings()
    for m in s.models["XCoreVSimd"].riscv.operations:
        m.selectors = ["dagisel"]
    assert generate(s)["gisel"] == ""
    for m in s.models["XCoreVSimd"].riscv.operations:
        m.selectors = ["gisel"]
    out = generate(s)
    assert "getBitcast" not in out["combine"]
    assert "G_VECREDUCE_ADD" in out["gisel"]


def test_vectorization_payload_is_opt_in():
    s = settings()
    assert generate(s)["tti"] == []
    for mapping in s.models["XCoreVSimd"].riscv.operations:
        mapping.vectorize = True
    payload = generate(s)
    assert len(payload["tti"]) == 4
    assert {e["width"] for e in payload["tti"]} == {8, 16}
