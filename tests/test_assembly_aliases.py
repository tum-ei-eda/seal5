# SPDX-License-Identifier: Apache-2.0
"""CORE-V aliases use the canonical encoding, operand types and predicates."""

from copy import deepcopy
from pathlib import Path
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from seal5.assembly_aliases import gen_assembly_alias, resolve_assembly_aliases
from seal5.model import DataType, Seal5Operand, Seal5OperandAttribute as OA, Seal5Type
from seal5.model_utils import load_model
from seal5.settings import Seal5Settings

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "examples/corev/cfg/aliases.yml"


def model():
    settings = Seal5Settings.from_yaml_file(CONFIG)
    sets = {}
    for name in ("XCoreVMac", "XCoreVAlu"):
        definitions = [
            item
            for item in settings.assembly.instruction_aliases + settings.assembly.mnemonic_aliases
            if item.set_name == name
        ]
        instructions = {}
        for definition in definitions:
            operands = {
                op: Seal5Operand(op, Seal5Type(DataType.U, 5, 1), {OA.IS_REG: []}, []) for op in ("rd", "rs1", "rs2")
            }
            ins = "GPR:$rs1, GPR:$rs2"
            if name == "XCoreVMac":
                operands["Is3"] = Seal5Operand("Is3", Seal5Type(DataType.U, 5, 1), {OA.IS_IMM: []}, [])
                ins += ", seal5_uimm5:$Is3"
            instr = SimpleNamespace(
                name="SEAL5_" + definition.target,
                mnemonic="seal5." + definition.target.lower().replace("cv_", "cv."),
                operands=operands,
                llvm_outs_str="GPR:$rd",
                llvm_ins_str=ins,
            )
            instructions[instr.name] = instr
        sets[name] = SimpleNamespace(
            instructions=instructions,
            aliases={},
            assembly_targets={item.target: "SEAL5_" + item.target for item in definitions},
            assembly_prefix="seal5.",
        )
    return SimpleNamespace(settings=settings, sets=sets)


def test_yaml_round_trip_merge_and_all_six_aliases():
    m = model()
    other = Seal5Settings.from_yaml(m.settings.to_yaml())
    empty = Seal5Settings()
    empty.reset()
    empty.merge(other, inplace=True)
    assert empty.assembly == other.assembly
    resolve_assembly_aliases(m)
    assert sum(len(s.aliases) for s in m.sets.values()) == 6
    for s in m.sets.values():
        for alias in s.aliases.values():
            text = gen_assembly_alias(alias, s.instructions[alias.target])
            if alias.mnemonic_only:
                assert "MnemonicAlias" in text
                assert s.instructions[alias.target].mnemonic in text
            else:
                assert f"({alias.target} GPR:$rd, GPR:$rs1, GPR:$rs2, 0), 0>" in text
    resolve_assembly_aliases(m)  # Settings are processed more than once in the flow.
    assert len(m.sets["XCoreVMac"].aliases) == 4


@pytest.mark.parametrize(
    "change,message",
    [
        ({"target": "TYPO"}, "unknown target"),
        ({"mnemonic": "cv.mulun"}, "conflicts"),
        ({"mnemonic": 'bad"name'}, "invalid mnemonic"),
        ({"operands": ["rd", "rs1"]}, "partition"),
        ({"operands": ["rd", "rs1", "rs1"]}, "duplicate operands"),
        ({"fixed": {"Is3": 32}}, "outside"),
        ({"fixed": {"Is3": -1}}, "outside"),
        ({"fixed": {"Is3": True}}, "outside"),
        ({"operands": ["rs1", "rs2", "Is3"], "fixed": {"rd": 0}}, "must be an immediate"),
        ({"emit_priority": -1}, "nonnegative"),
    ],
)
def test_invalid_alias_rejected(change, message):
    m = model()
    for name, value in change.items():
        setattr(m.settings.assembly.instruction_aliases[0], name, value)
    with pytest.raises(ValueError, match=message):
        resolve_assembly_aliases(m)


def test_duplicate_alias_rejected():
    m = model()
    m.settings.assembly.instruction_aliases.append(deepcopy(m.settings.assembly.instruction_aliases[0]))
    with pytest.raises(ValueError, match="duplicate alias"):
        resolve_assembly_aliases(m)


@pytest.mark.parametrize("value,valid", [(-16, True), (15, True), (-17, False), (16, False)])
def test_signed_fixed_immediate(value, valid):
    m = model()
    m.sets["XCoreVMac"].instructions["SEAL5_CV_MULUN"].operands["Is3"].ty.datatype = DataType.S
    m.settings.assembly.instruction_aliases[0].fixed = {"Is3": value}
    if valid:
        resolve_assembly_aliases(m)
    else:
        with pytest.raises(ValueError, match="outside"):
            resolve_assembly_aliases(m)


def test_filtered_targets_and_alias_filter():
    m = model()
    del m.sets["XCoreVMac"].instructions["SEAL5_CV_MULUN"]
    m.settings = m.settings.merge(Seal5Settings.from_dict({"filter": {"aliases": {"drop": ["cv.mulhhu$"]}}}))
    resolve_assembly_aliases(m)
    assert set(m.sets["XCoreVMac"].aliases) == {"seal5.cv.muls", "seal5.cv.mulhhs"}
    m.assembly_alias_filter = ([r"seal5\.cv\.slet$"], [])
    resolve_assembly_aliases(m)
    assert not m.sets["XCoreVMac"].aliases
    assert set(m.sets["XCoreVAlu"].aliases) == {"seal5.cv.slet"}


def test_unprefixed_alias_and_reordered_syntax():
    m = model()
    s = m.sets["XCoreVMac"]
    s.assembly_prefix = ""
    definition = m.settings.assembly.instruction_aliases[0]
    definition.operands = ["rs2", "rd", "rs1"]
    definition.emit_priority = 2
    resolve_assembly_aliases(m)
    text = gen_assembly_alias(s.aliases["cv.mulu"], s.instructions["SEAL5_CV_MULUN"])
    assert '"cv.mulu $rs2, $rd, $rs1"' in text
    assert "GPR:$rd, GPR:$rs1, GPR:$rs2, 0), 2>" in text


@pytest.mark.parametrize(
    "set_name,targets,count",
    [
        ("XCoreVMac", "SEAL5_CV_MULUN$,SEAL5_CV_MULHHUN$,SEAL5_CV_MULSN$,SEAL5_CV_MULHHSN$", 4),
        ("XCoreVAlu", "SEAL5_CV_SLE$,SEAL5_CV_SLEU$", 2),
    ],
)
def test_corev_source_to_generated_aliases(tmp_path, set_name, targets, count):
    """Use actual vendor descriptions, conversion prefixes, filters and backend."""

    def run(module, *args):
        result = subprocess.run([sys.executable, "-m", module, *map(str, args)], capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr

    run(
        "seal5.frontends.coredsl",
        ROOT / f"examples/corev/cdsl/{set_name}.core_desc",
        "-I",
        ROOT / "examples/common/cdsl/rv_base",
        "--allow-undefined-const",
        "-o",
        tmp_path,
    )
    path = tmp_path / f"{set_name}.seal5model"
    run("seal5.transform.converter", tmp_path / f"{set_name}.m2isarmodel", "--prefix", "SEAL5_")
    run("seal5.transform.filter_model.filter", path, "--keep-sets", set_name, "--keep-instructions", targets)
    for module in (
        "eliminate_rd_cmp_zero.transform",
        "detect_registers.detect",
        "collect_register_operands.collect",
        "collect_immediate_operands.collect",
        "collect_operand_types.collect",
        "detect_inouts.collect",
    ):
        run("seal5.transform." + module, path)
    config = tmp_path / "settings.yml"
    config.write_text(
        CONFIG.read_text() + f"\nmodels:\n  {set_name}:\n    extensions:\n      {set_name}:\n        vendor: true\n"
    )
    run("seal5.transform.process_settings.transform", path, "--yaml", config)
    m = load_model(path)
    assert len(m.sets[set_name].aliases) == count
    output = tmp_path / "generated"
    output.mkdir()
    run("seal5.backends.riscv_instr_info.writer", path, "-o", output, "--splitted", "--no-add-intrinsics")
    files = list((output / set_name).glob("*.td"))
    assert len(files) == count
    for file in files:
        text = file.read_text()
        assert f"Predicates = [HasVendor{set_name}, IsRV32]" in text
        assert "InstAlias" in text or "MnemonicAlias" in text
        assert '"seal5.cv.' in text

    # Both publication layouts preserve the real instruction/alias bodies.
    import yaml

    index = tmp_path / "combined-index.yml"
    run("seal5.backends.riscv_instr_info.writer", path, "-o", output, "--no-add-intrinsics", "--index", index)
    combined = (output / f"{set_name}InstrInfo.td").read_text()
    for file in files:
        assert file.read_text().strip() in combined
    entries = yaml.safe_load(index.read_text())["extensions"][0]["artifacts"]
    published = [entry for entry in entries if "key" not in entry]
    assert len(published) == 1
    assert published[0]["dest_path"].endswith(f"/seal5/{set_name}InstrInfo.td")
    assert not any(f"seal5/{set_name}/" in str(entry) for entry in entries)

    # Optional validation with existing LLVM trees; never builds/downloads LLVM.
    # Both canonical instructions and aliases pass LLVM's actual operand checker.
    for tree in filter(None, os.environ.get("SEAL5_TEST_LLVM_TREES", "").split(os.pathsep)):
        tree = Path(tree)
        tool = tree / ".seal5/build/release_assertions/bin/llvm-tblgen"
        instruction_set = m.sets[set_name]
        target_instructions = {instr.name: instr for instr in instruction_set.instructions.values()}
        for priority in (0, 1):
            aliases = []
            for alias in instruction_set.aliases.values():
                alias.emit_priority = priority
                aliases.append(gen_assembly_alias(alias, target_instructions[alias.target]))
            wrapper = tmp_path / "aliases.td"
            wrapper.write_text(
                'include "RISCV.td"\n'
                + f"let Predicates = [HasVendor{set_name}, IsRV32] in {{\n"
                + "".join(aliases)
                + "}\n"
            )
            for generator in ("-gen-asm-matcher", "-gen-asm-writer"):
                result = subprocess.run(
                    [
                        str(tool),
                        generator,
                        "-I",
                        str(tree / "llvm/include"),
                        "-I",
                        str(tree / "llvm/lib/Target/RISCV"),
                        str(wrapper),
                        "-o",
                        os.devnull,
                    ],
                    text=True,
                    capture_output=True,
                )
                assert result.returncode == 0, result.stdout + result.stderr

    keep_alias = "cv.mulu$" if set_name == "XCoreVMac" else "cv.slet$"
    run("seal5.transform.filter_model.filter", path, "--keep-aliases", keep_alias)
    assert len(load_model(path).sets[set_name].aliases) == 1
    drop_target = "SEAL5_CV_MULUN$" if set_name == "XCoreVMac" else "SEAL5_CV_SLE$"
    run("seal5.transform.filter_model.filter", path, "--keep-aliases", keep_alias, "--drop-instructions", drop_target)
    assert not load_model(path).sets[set_name].aliases
