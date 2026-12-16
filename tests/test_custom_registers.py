# SPDX-License-Identifier: Apache-2.0
"""Extension-local register policies, from behavioral accesses to LLVM state."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from m2isar.metamodel import arch, behav
from m2isar.metamodel.type_info import TypeKind

from seal5 import pass_list
from seal5.backends.riscv_intrinsics.writer import build_attr, build_target_new
from seal5.backends.riscv_scheduling.writer import TARGET, reservation_files
from seal5.custom_registers import effective_intrinsic, register_names
from seal5.model import SEAL5_METAMODEL_VERSION, Seal5InstrAttribute as Attr, Seal5Instruction, Seal5Model
from seal5.model_utils import dump_model, load_model
from seal5.settings import (
    CustomRegisterSettings,
    ExtensionsSettings,
    IntrinsicDefn,
    IntrinsicsSettings,
    ModelSettings,
    SchedulingSettings,
    Seal5Settings,
)
from seal5.transform.detect_inouts.collect import VisitorContext
from seal5.transform.detect_inouts.visitor import DetectInoutsVisitor


def example(mode, dynamic=False):
    policy = CustomRegisterSettings(mode, "Shared" if mode == "state" else None) if mode else None
    status = arch.Register("status", TypeKind.UINT, 8, {})
    bank = arch.RegisterBank("slots", 4, TypeKind.UINT, 8, {})
    x = arch.RegisterBank("X", 32, TypeKind.UINT, 32, {})
    instr = Seal5Instruction("PUT", {Attr.USES: ["FRM"]}, [arch.BitVal(32, 11)], "put", "", None, None, [], {})
    idx = behav.NamedReference(status) if dynamic else behav.Literal(2)
    instr.operation = behav.Operation(
        [
            behav.Assignment(behav.IndexedReference(bank, idx), behav.NamedReference(status)),
        ]
    )
    ext = SimpleNamespace(
        name="XDemo",
        settings=ExtensionsSettings(custom_registers=policy),
        registers={},
        register_aliases={},
        register_banks={"status": status, "slots": bank, "X": x},
        instructions={(instr.code, instr.mask): instr},
    )
    return ext, instr


@pytest.mark.parametrize("mode", [None, "implicit", "explicit", "state"])
def test_mode_controls_machine_ir_and_reservation_without_scheduling(tmp_path, mode):
    ext, instr = example(mode)
    cfg = Seal5Settings(
        directory=str(tmp_path),
        meta_dir=str(tmp_path / ".seal5"),
        inputs=["demo.core_desc"],
        patches=[],
        models={"demo": ModelSettings(extensions={ext.name: ext.settings})},
    )
    cfg.models_dir.mkdir(parents=True)
    cfg.temp_dir.mkdir()
    model = Seal5Model(SEAL5_METAMODEL_VERSION, {}, {ext.name: ext}, {})
    model.settings = cfg
    path = cfg.models_dir / "demo.seal5model"
    dump_model(model, path)
    pass_list.detect_inouts("demo", settings=cfg)
    model = load_model(path)
    instr = next(iter(model.sets[ext.name].instructions.values()))
    expected = {
        None: (["FRM", "status"], []),
        "implicit": (["FRM"], []),
        "explicit": (["FRM", "XDemo_status"], ["XDemo_slots_2"]),
        "state": (["FRM", "Shared"], ["Shared"]),
    }
    uses, defs = expected[mode]
    assert instr.attributes.get(Attr.USES, []) == uses
    assert instr.attributes.get(Attr.DEFS, []) == defs
    assert instr.llvm_attributes["hasSideEffects"] == int(mode is not None)
    if mode:
        assert Attr.SKIP_PATTERN_GEN in instr.attributes
        intrinsic = IntrinsicDefn("put", "put", set_name=ext.name, ret_type="i32", args=[])
        effective = effective_intrinsic(intrinsic, instr)
        assert effective.has_side_effects and not intrinsic.has_side_effects
        assert effective.state_register == ("Shared" if mode == "state" else None)
        assert "IntrSpeculatable" not in build_attr("demo", effective)
        assert "IntrHasSideEffects" in build_attr("demo", effective)
        assert "Const" not in build_target_new("demo", "xdemo", effective, xlen=32)

    names = set(uses + defs) - {"FRM", "status"}
    assert register_names(model) == names
    source = tmp_path / TARGET / "RISCVRegisterInfo.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("  // Floating point environment registers.\n")
    pass_list.gen_riscv_scheduling_patch(None, settings=cfg)
    if not names:
        assert not cfg.patches
        return
    assert len(cfg.patches) == 1
    assert cfg.patches[0].generated and cfg.patches[0].stage == 2
    patch = Path(cfg.patches[0].file).read_text()
    assert "RISCVSched" not in patch
    for name in names:
        assert patch.count(f"markSuperRegs(Reserved, RISCV::{name});") == 1
    changes = reservation_files(tmp_path, names)
    source.write_text(changes[TARGET / source.name])
    assert not reservation_files(tmp_path, names)


def test_runtime_bank_write_preserves_unselected_elements():
    ext, instr = example("explicit", dynamic=True)
    ctx = VisitorContext(ext)
    DetectInoutsVisitor().generate(instr.operation, ctx)
    ctx.custom.apply(instr)
    elements = {f"XDemo_slots_{i}" for i in range(4)}
    assert set(instr.attributes[Attr.DEFS]) == elements
    assert set(instr.attributes[Attr.USES]) == elements | {"FRM", "XDemo_status"}


def test_encoded_bank_selector_is_an_immediate(tmp_path):
    ext, _ = example("explicit")
    encoding = [arch.BitVal(30, 0), arch.BitField("slot", arch.RangeSpec(1, 0), TypeKind.UINT)]
    instr = Seal5Instruction("GET", {}, encoding, "get", "{slot}", None, None, [], {})
    selector = behav.NamedReference(instr.fields["slot"])
    instr.operation = behav.Operation(
        [
            behav.Assignment(
                behav.NamedReference(ext.register_banks["status"]),
                behav.IndexedReference(ext.register_banks["slots"], selector),
            ),
        ]
    )
    ext.instructions = {(instr.code, instr.mask): instr}
    ext.xlen = 32
    cfg = Seal5Settings(meta_dir=str(tmp_path), models={"demo": ModelSettings(extensions={ext.name: ext.settings})})
    cfg.models_dir.mkdir()
    cfg.temp_dir.mkdir()
    path = cfg.models_dir / "demo.seal5model"
    dump_model(Seal5Model(SEAL5_METAMODEL_VERSION, {}, {ext.name: ext}, {}), path)
    for transform in (
        pass_list.collect_register_operands,
        pass_list.collect_immediate_operands,
        pass_list.detect_inouts,
    ):
        assert transform("demo", settings=cfg).metrics["n_failed"] == 0
    result = next(iter(load_model(path).sets[ext.name].instructions.values()))
    assert result.llvm_reads == ["seal5_uimm2:$slot"]
    assert result.attributes[Attr.USES] == [f"XDemo_slots_{i}" for i in range(4)]
    assert result.attributes[Attr.DEFS] == ["XDemo_status"]


def test_pure_integer_instruction_gets_no_state():
    ext, instr = example("state")
    x = ext.register_banks["X"]
    ctx = VisitorContext(ext)
    DetectInoutsVisitor().generate(
        behav.Assignment(behav.IndexedReference(x, behav.Literal(1)), behav.IndexedReference(x, behav.Literal(2))), ctx
    )
    ctx.custom.apply(instr)
    assert instr.custom_registers is None
    assert instr.attributes == {Attr.USES: ["FRM"]}


def test_scheduling_uses_inferred_state_and_rejects_conflicting_tokens(tmp_path):
    ext, instr = example("state")
    ctx = VisitorContext(ext)
    DetectInoutsVisitor().generate(instr.operation, ctx)
    ctx.custom.apply(instr)
    intrinsic = IntrinsicDefn("put", "put", set_name=ext.name, ret_type="i32", args=[])
    cfg = Seal5Settings(meta_dir=str(tmp_path), inputs=["demo.core_desc"], intrinsics=IntrinsicsSettings([intrinsic]))
    cfg.scheduling = SchedulingSettings()
    cfg.models_dir.mkdir()
    dump_model(Seal5Model(SEAL5_METAMODEL_VERSION, {}, {ext.name: ext}, {}), cfg.models_dir / "demo.seal5model")
    resolved, names = pass_list._scheduling_inputs(cfg, True)
    assert names == {"Shared"}
    assert resolved[0].state_register == "Shared" and resolved[0].has_side_effects
    intrinsic.state_register = "Other"
    with pytest.raises(ValueError, match="conflicts"):
        effective_intrinsic(intrinsic, instr)


def test_configuration_validation():
    policy = ExtensionsSettings.from_yaml("custom_registers: {mode: state, state_register: Shared}")
    assert ExtensionsSettings.from_yaml(policy.to_yaml()) == policy
    for invalid in (
        "{mode: invalid}",
        "{mode: explicit, state_register: A}",
        "{mode: state, state_register: bad-name}",
    ):
        with pytest.raises(ValueError):
            ExtensionsSettings.from_yaml("custom_registers: " + invalid)
