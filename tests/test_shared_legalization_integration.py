# SPDX-License-Identifier: Apache-2.0
import subprocess
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from seal5.backends.riscv_legalizer.patch import install, materialize, unshare_builders
from seal5.backends.riscv_legalizer.writer import generate
from seal5.operations import legalization_defaults, mapping_for_instruction, pattern
from seal5.settings import Seal5Settings

ROOT = Path(__file__).resolve().parents[1]


def marker(key):
    return f"// test.cpp - {key} - INSERTION_START\n// test.cpp - {key} - INSERTION_END\n"


def test_dag_rules_override_later_native_defaults():
    source = "RISCVTargetLowering::RISCVTargetLowering() : X(0) {\n" + marker("legal_ops")
    source += "if (true) { /* } */ setOperationAction(ISD::CTPOP, MVT::i32, Expand); }\n}\nvoid other() {}\n"
    result = install(source, "setOperationAction(ISD::CTPOP, MVT::i32, Legal);\n", "dagisel")
    assert result.index(", Expand)") < result.index(", Legal)") < result.index("void other")
    assert install(result, "setOperationAction(ISD::CTPOP, MVT::i32, Legal);\n", "dagisel").count(", Legal)") == 1


def test_gisel_groups_do_not_alias_configured_opcodes():
    source = (
        marker("riscv_legalizer_info")
        + """  getActionDefinitionsBuilder({G_ADD, G_SUB})
    .legalIf([](const LegalityQuery &Q) { int x = 1; return Q.Types[0].isScalar() && x; })
    .lower();
"""
    )
    result = install(source, "getActionDefinitionsBuilder(TargetOpcode::G_SUB).legalFor({LLT::scalar(32)});\n", "gisel")
    assert "for (unsigned Seal5Opcode : {G_ADD, G_SUB})" in result
    assert "int x = 1; return" in result
    assert result.index("TargetOpcode::G_SUB") < result.index("for (unsigned")
    assert unshare_builders(result, {"G_SUB"}) == result


def test_unknown_named_builder_fails_without_modifying_input():
    with pytest.raises(ValueError, match="named GlobalISel builder"):
        unshare_builders("  auto &Actions = getActionDefinitionsBuilder({G_ADD, G_SUB});\n", {"G_ADD"})


def test_yaml_cli_both_selectors_and_stale_index(tmp_path):
    config = tmp_path / "settings.yml"
    config.write_text(
        """riscv:
  legalization:
    common:
      ops:
      - name: [SMIN, SMAX, UMIN, UMAX]
        types: [v2i16, v4i8]
        onlyif: HasGPR32V
        xlen: 32
    gisel:
      ops:
      - name: G_SMAX
        types: v2i16
        onlyif: HasGPR32V
        xlen: 32
        action: lower
"""
    )
    for selector in ("dagisel", "gisel"):
        output = tmp_path / (selector + ".cpp")
        index = tmp_path / (selector + ".yml")
        cmd = [
            sys.executable,
            "-m",
            "seal5.backends.riscv_legalizer.writer",
            "none",
            "--yaml",
            str(config),
            "--selector",
            selector,
            "-o",
            str(output),
            "--index",
            str(index),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        content = output.read_text()
        assert len(yaml.safe_load(index.read_text())["artifacts"]) == 1
        assert content.count("setOperationAction" if selector == "dagisel" else "getActionDefinitionsBuilder") == 8
        assert ("lowerFor" in content) == (selector == "gisel")
        artifact = yaml.safe_load(index.read_text())["artifacts"][0]
        dest = tmp_path / artifact["dest_path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            ("RISCVTargetLowering::RISCVTargetLowering() {\n" + marker("legal_ops") + "}\n")
            if selector == "dagisel"
            else marker("riscv_legalizer_info")
        )
        patch = tmp_path / (selector + ".patch")
        materialize(index, tmp_path, patch, selector)
        assert content.splitlines()[0] in patch.read_text()
    config.write_text("{}\n")
    subprocess.run(cmd, check=True, capture_output=True)
    assert not index.exists()
    assert output.read_text() == ""


def test_popcount_contract_generates_both_legalizers():
    settings = Seal5Settings.from_yaml_file(ROOT / "examples/corev/cfg/XCoreVBitmanip.yml")
    for selector in ("dagisel", "gisel"):
        content = generate(None, selector, legalization_defaults(settings, selector))
        assert "CTPOP" in content
        assert "hasVendorXCoreVBitmanip()" in content
    instr = SimpleNamespace(
        name="SEAL5_CV_CNT",
        llvm_reads=["rs1"],
        llvm_writes=["rd"],
        llvm_constraints="",
        llvm_attributes={},
        llvm_ins_str="GPR:$rs1",
        llvm_outs_str="GPR:$rd",
    )
    mapping = mapping_for_instruction(settings, "XCoreVBitmanip", "XCoreVBitmanip", instr)
    assert "(i32 (ctpop GPR:$rs1))" in pattern(mapping, instr)
    instr.llvm_attributes = {"mayLoad": 1}
    with pytest.raises(ValueError, match="mayLoad"):
        mapping_for_instruction(settings, "XCoreVBitmanip", "XCoreVBitmanip", instr)


def test_corev_popcount_real_model(tmp_path):
    def run(module, *args):
        result = subprocess.run([sys.executable, "-m", module, *map(str, args)], capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr

    source = tmp_path / "XCoreVBitmanip.core_desc"
    source.write_text('import "RVI.core_desc"\n' + (ROOT / "examples/corev/cdsl/XCoreVBitmanip.core_desc").read_text())
    run(
        "seal5.frontends.coredsl",
        source,
        "-I",
        ROOT / "examples/common/cdsl/rv_base",
        "--allow-undefined-const",
        "-o",
        tmp_path,
    )
    model = tmp_path / "XCoreVBitmanip.seal5model"
    run("seal5.transform.converter", tmp_path / "XCoreVBitmanip.m2isarmodel", "--prefix", "SEAL5_")
    run(
        "seal5.transform.filter_model.filter",
        model,
        "--keep-sets",
        "XCoreVBitmanip",
        "--keep-instructions",
        "SEAL5_CV_CNT$",
    )
    for module in (
        "eliminate_rd_cmp_zero.transform",
        "detect_registers.detect",
        "collect_register_operands.collect",
        "collect_immediate_operands.collect",
        "collect_operand_types.collect",
        "detect_inouts.collect",
    ):
        run("seal5.transform." + module, model)
    run("seal5.transform.process_settings.transform", model, "--yaml", ROOT / "examples/corev/cfg/XCoreVBitmanip.yml")
    out = tmp_path / "generated"
    out.mkdir()
    run("seal5.backends.riscv_instr_info.writer", model, "-o", out, "--splitted", "--no-add-intrinsics")
    text = (out / "XCoreVBitmanip/SEAL5_CV_CNTInstrInfo.td").read_text()
    assert "hasSideEffects = 0" in text
    assert "Predicates = [HasVendorXCoreVBitmanip, IsRV32]" in text
    assert "(i32 (ctpop GPR:$rs1))" in text

    tblgen = os.environ.get("SEAL5_TEST_LLVM_TBLGEN")
    include = os.environ.get("SEAL5_TEST_LLVM_INCLUDE")
    if tblgen and include:
        wrapper = tmp_path / "popcount.td"
        wrapper.write_text(
            """include "llvm/Target/Target.td"
def R0 : Register<"r0">;
def GPR : RegisterClass<"RISCV", [i32], 32, (add R0)>;
def HasVendorXCoreVBitmanip : Predicate<"true">;
def IsRV32 : Predicate<"true">;
def TestInstrInfo : InstrInfo;
def TestTarget : Target { let InstructionSet = TestInstrInfo; }
"""
            + text
        )
        for mode in ("-gen-dag-isel", "-gen-global-isel"):
            output = tmp_path / (mode + ".inc")
            subprocess.run([tblgen, mode, str(wrapper), "-I", include, "-o", str(output)], check=True)
            assert "SEAL5_CV_CNT" in output.read_text()


def test_multiline_named_builder_not_misparsed_as_chain():
    with pytest.raises(ValueError, match="named GlobalISel builder"):
        unshare_builders("  auto &Actions =\n      getActionDefinitionsBuilder({G_ADD, G_SUB});\n", {"G_ADD"})


def test_older_named_minmax_builder_supported():
    source = """  auto &MinMaxActions =
      getActionDefinitionsBuilder({G_UMAX, G_UMIN, G_SMAX, G_SMIN});
  if (ST.hasStdExtZbb())
    MinMaxActions.legalFor({sXLen}).minScalar(0, sXLen);
  MinMaxActions.lower();
"""
    result = unshare_builders(source, {"G_SMAX"})
    assert "getActionDefinitionsBuilder(Opcode)" in result
    assert "MinMaxActions.lower();" in result
