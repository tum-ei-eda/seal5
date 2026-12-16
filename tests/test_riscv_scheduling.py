# SPDX-License-Identifier: Apache-2.0
"""Custom-only scheduling generation: legality, baseline reuse and opt-in scope."""

import copy
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

import yaml

from seal5.backends.riscv_scheduling.writer import (
    INTERVAL_MERGE_OLD,
    INTERVAL_MERGE_NEW,
    interval_compatibility_files,
    generate,
    tablegen,
    validate,
    write_patch,
)
from seal5.settings import IntrinsicDefn, SchedulingSettings, Seal5Settings

ROCKET = (
    """def RocketModel : SchedMachineModel {
  let IssueWidth = 1;
  let MicroOpBufferSize = 0;
}
// Define each kind of processor resource
let BufferSize = 0 in {
"""
    + "\n".join(
        f"def RocketUnit{i} : ProcResource<1>;" for i in ["ALU", "IMul", "Mem", "B", "FPALU", "IDiv", "FPDivSqrt"]
    )
    + """
}
let SchedModel = RocketModel in {
let Latency = 4 in { def : WriteRes<WriteIMul, [RocketUnitIMul]>; }
let Latency = 3 in { def : WriteRes<WriteLDW, [RocketUnitMem]>; }
def : WriteRes<WriteIDiv, [RocketUnitIDiv]> { let Latency = 33; let ReleaseAtCycles = [33]; }
}
"""
)


def settings():
    return SchedulingSettings.from_dict(
        {
            "namespace": "Demo",
            "register_only": True,
            "resources": [{"name": "Gate"}, {"name": "Engine"}],
            "profiles": [
                {
                    "name": "Async",
                    "tune": "demo-async",
                    "classes": [
                        {
                            "name": "MAC",
                            "matches": ["CUSTOM_MAC"],
                            "response_latency": 1,
                            "state_latency": 9,
                            "resource_cycles": {"Gate": 9, "Engine": 9},
                        },
                        {
                            "name": "Other",
                            "matches": ["CUSTOM_PUSH"],
                            "response_latency": 1,
                            "state_latency": 1,
                            "resource_cycles": {"Gate": 2},
                        },
                    ],
                }
            ],
        }
    )


def intrinsics():
    return [
        IntrinsicDefn(
            name, name.lower(), set_name="Custom", ret_type="i32", has_side_effects=True, state_register="DemoState"
        )
        for name in ["CUSTOM_MAC", "CUSTOM_PUSH"]
    ]


class SchedulingTests(unittest.TestCase):
    def test_interval_compatibility_is_version_checked_and_idempotent(self):
        path = Path("llvm/utils/TableGen/SubtargetEmitter.cpp")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / path
            source.parent.mkdir(parents=True)
            source.write_text("// LLVM 22\n" + INTERVAL_MERGE_OLD + "\n")
            changes = interval_compatibility_files(root)
            self.assertEqual(changes[path], "// LLVM 22\n" + INTERVAL_MERGE_NEW + "\n")
            self.assertIn("WPREntry.ReleaseAtCycle - WPREntry.AcquireAtCycle", changes[path])
            self.assertIn("different acquisition cycles", changes[path])
            source.write_text(changes[path])
            self.assertEqual(interval_compatibility_files(root), {})
            source.write_text("// Unknown LLVM layout\n")
            with self.assertRaisesRegex(ValueError, "merge layout"):
                interval_compatibility_files(root)

    @unittest.skipUnless(shutil.which("c++"), "C++ compiler required for the LLVM adapter")
    def test_repeated_resource_intervals_require_equal_starts_in_both_orders(self):
        # Exercise the generated C++ directly without building TableGen.
        source = (
            """
#include <cassert>
struct Use { int AcquireAtCycle, ReleaseAtCycle; };
struct Resource { int getLoc() { return 0; } };
void PrintFatalError(int, const char *) { throw 1; }

int merge(Use first, Use WPREntry) {
    Resource resource, *WriteRes = &resource;
    Use WriteProcResources[] = {first};
    const int WPRIdx = 0;
    try {
"""
            + INTERVAL_MERGE_NEW
            + """
    } catch (int) { return -1; }
    return WriteProcResources[0].ReleaseAtCycle;
}

int main() {
    assert(merge({2, 3}, {0, 1}) == -1);
    assert(merge({0, 1}, {2, 3}) == -1);
    assert(merge({2, 3}, {1, 2}) == -1);
    assert(merge({2, 3}, {2, 4}) == 5);
    assert(merge({0, 1}, {0, 2}) == 3);
}
"""
        )
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "merge"
            subprocess.run(
                ["c++", "-std=c++11", "-x", "c++", "-", "-o", executable], input=source, text=True, check=True
            )
            subprocess.run([executable], check=True)

    def test_delayed_profiles_generate_emitter_compatibility_patch(self):
        from seal5.settings import SchedulingCPU, SchedulingCPUWrite, SchedulingResource

        cfg = settings()
        profile = cfg.profiles[0]
        profile.cpu_only = True
        profile.classes = []
        profile.enable_intervals = True
        profile.cpu = SchedulingCPU(
            resources=[SchedulingResource("Admission")],
            writes=[SchedulingCPUWrite("WriteLDW", 3, {"UnitMem": 1, "Issue": 1, "Admission": 3}, {"Admission": 2})],
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "llvm/lib/Target/RISCV"
            target.mkdir(parents=True)
            (root / "llvm/CMakeLists.txt").write_text("set(LLVM_VERSION_MAJOR 22)\n")
            (target / "RISCVSchedRocket.td").write_text(ROCKET)
            (target / "RISCV.td").write_text("// Existing target\n")
            (target / "RISCVRegisterInfo.cpp").write_text("// Existing registers\n")
            emitter = Path("llvm/utils/TableGen/SubtargetEmitter.cpp")
            (root / emitter).parent.mkdir(parents=True)
            (root / emitter).write_text(INTERVAL_MERGE_OLD)
            changes = generate(root, cfg, [])
            self.assertIn(emitter, changes)
            for path, content in changes.items():
                (root / path).write_text(content)
            self.assertEqual(generate(root, cfg, []), {})
            # Ordinary profiles must not require this optional LLVM adapter.
            profile.cpu.writes[0].resource_acquire_cycles = {}
            (root / emitter).unlink()
            self.assertNotIn(emitter, generate(root, cfg, []))

    def test_baseline_timings_and_one_microop_per_instruction(self):
        text = tablegen(settings(), intrinsics(), ROCKET)
        self.assertIn("let Latency = 4 in { def : WriteRes<WriteIMul, [DemoAsyncUnitIMul, DemoAsyncIssue]>;", text)
        self.assertIn("let Latency = 3 in { def : WriteRes<WriteLDW, [DemoAsyncUnitMem, DemoAsyncIssue]>;", text)
        self.assertNotIn("let Super", text)
        self.assertIn("let Latency = 9; let NumMicroOps = 0;", text)
        self.assertIn("InstRW<[DemoAsyncMACResult, DemoAsyncMACState]", text)
        self.assertIn("let Latency = 1; let NumMicroOps = 1; let ReleaseAtCycles = [1]", text)
        self.assertNotIn("WCA", text)
        self.assertIn('RISCVTuneProcessorModel<"demo-async", DemoAsyncModel, [TunePostRAScheduler]>', text)
        self.assertIn("let Latency = 33; let ReleaseAtCycles = [33, 1]", text)

    def test_blocking_reserves_cpu_issue_for_response_interval(self):
        cfg = settings()
        cls = cfg.profiles[0].classes[0]
        cls.cpu_blocking, cls.response_latency = True, 9
        text = tablegen(cfg, intrinsics(), ROCKET)
        self.assertIn(
            "MACResult : SchedWriteRes<[DemoAsyncIssue]> { let Latency = 9; "
            "let NumMicroOps = 1; let ReleaseAtCycles = [9]",
            text,
        )

    def test_invalid_or_incomplete_timing_is_rejected(self):
        for mutate in [
            lambda c: setattr(c.profiles[0].classes[0], "state_latency", None),
            lambda c: setattr(c.profiles[0].classes[0], "response_latency", True),
            lambda c: c.profiles[0].classes.pop(),
            lambda c: c.profiles[0].classes.append(copy.deepcopy(c.profiles[0].classes[0])),
            lambda c: c.profiles[0].classes[0].resource_cycles.update(Unknown=3),
            lambda c: setattr(c.profiles[0], "tune", 'bad"name'),
            lambda c: setattr(c, "baseline", "invented"),
        ]:
            cfg = settings()
            mutate(cfg)
            with self.assertRaises(ValueError):
                validate(cfg, intrinsics())

    def test_unsafe_intrinsic_contract_is_rejected(self):
        values = intrinsics()
        values[0].has_side_effects = False
        with self.assertRaisesRegex(ValueError, "stateful"):
            validate(settings(), values)

    def test_opt_in_and_typed_settings_roundtrip(self):
        self.assertIsNone(Seal5Settings.from_dict({}).scheduling)
        cfg = settings()
        parsed = Seal5Settings.from_yaml(Seal5Settings(scheduling=cfg).to_yaml())
        self.assertEqual(parsed.scheduling, cfg)
        cfg.enabled = False
        self.assertEqual(generate(Path("/does/not/exist"), cfg, intrinsics()), {})

    def test_fresh_integration_and_idempotence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "llvm/lib/Target/RISCV"
            target.mkdir(parents=True)
            (root / "llvm/CMakeLists.txt").write_text("set(LLVM_VERSION_MAJOR 22)\n")
            (target / "RISCVSchedRocket.td").write_text(ROCKET)
            (target / "RISCV.td").write_text('include "seal5.td"\n')
            (target / "RISCVInstrInfo.h").write_text("class RISCVInstrInfo : public TargetInstrInfo {\npublic:\n};\n")
            (target / "RISCVInstrInfo.cpp").write_text("// Existing target code\n")
            (target / "RISCVRegisterInfo.cpp").write_text(
                "  // Floating point environment registers.\n  markSuperRegs(Reserved, RISCV::FRM);\n"
            )
            changes = generate(root, settings(), intrinsics())
            write_patch(root, changes, root / "generated.patch")
            for path, content in changes.items():
                (root / path).write_text(content)
            cpp = (target / "RISCVInstrInfo.cpp").read_text()
            self.assertIn("Other.isInlineAsm() || TargetInstrInfo::isGlobalMemoryObject(&Other)", cpp)
            self.assertIn("Other.readsRegister(RISCV::DemoState", cpp)
            self.assertIn('Tune.getValueAsString() == "demo-async"', cpp)
            self.assertNotIn("starts_with", cpp)
            self.assertIn("markSuperRegs(Reserved, RISCV::DemoState);", (target / "RISCVRegisterInfo.cpp").read_text())
            self.assertEqual(generate(root, settings(), intrinsics()), {})

    def test_shared_state_register_is_declared_once_across_input_models(self):
        from seal5.backends.riscv_register_info.writer import _state_registers
        from seal5.settings import IntrinsicsSettings

        cfg = Seal5Settings(intrinsics=IntrinsicsSettings(intrinsics()))
        cfg.intrinsics.intrinsics[0].instr_name = "custom_mac"
        cfg.intrinsics.intrinsics[1].set_name = "Queue"

        def registers(set_name, opcode):
            extension = SimpleNamespace(instructions={opcode: SimpleNamespace(name=opcode)})
            return _state_registers(SimpleNamespace(settings=cfg, sets={set_name: extension}))

        self.assertEqual(registers("Other", "CUSTOM_MAC"), [])
        self.assertEqual(registers("Queue", "CUSTOM_PUSH"), [])
        self.assertEqual(registers("Custom", "CUSTOM_MAC"), ["DemoState"])

    def test_global_pass_resolves_intrinsics_across_inputs_and_emits_one_patch_pair(self):
        from seal5.flow import Seal5Flow
        from seal5.model import SEAL5_METAMODEL_VERSION, Seal5Model
        from seal5.model_utils import dump_model
        from seal5.passes import PassScope
        from seal5.settings import IntrinsicsSettings

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            flow = Seal5Flow(directory=root)
            scheduling = next(p for p in flow.passes if p.name == "riscv_scheduling")
            self.assertEqual(scheduling.pass_scope, PassScope.GLOBAL)
            cfg = flow.settings
            cfg.scheduling = settings()
            cfg.patches = []
            cfg.inputs = ["math.core_desc", "queue.core_desc", "other.core_desc"]
            cfg.intrinsics = IntrinsicsSettings(intrinsics())
            mac, push = cfg.intrinsics.intrinsics
            mac.instr_name = "custom_mac"
            push.set_name = "Queue"
            cfg.models_dir.mkdir(parents=True)

            def write_model(model_name, set_name, opcode, **attrs):
                instr = SimpleNamespace(name=opcode, llvm_attributes=attrs)
                extension = SimpleNamespace(instructions={opcode: instr})
                model = Seal5Model(SEAL5_METAMODEL_VERSION, {}, {set_name: extension}, {})
                dump_model(model, cfg.models_dir / model_name)

            write_model("math", "Custom", "CUSTOM_MAC")
            write_model("queue", "Queue", "CUSTOM_PUSH", mayLoad=True)
            write_model("other", "Other", "CUSTOM_MAC", mayStore=True)
            with self.assertRaisesRegex(ValueError, "cannot cover memory instruction CUSTOM_PUSH"):
                scheduling.run(cfg.model_names, settings=cfg)
            write_model("queue", "Queue", "CUSTOM_PUSH")
            for invalid_set in ("Custom", "queue", "Missing", None):
                push.set_name = invalid_set
                with self.subTest(set_name=invalid_set), self.assertRaisesRegex(ValueError, "Unknown.*CUSTOM_PUSH"):
                    scheduling.run(cfg.model_names, settings=cfg)
            self.assertEqual(cfg.patches, [])
            push.set_name = "Queue"

            target = root / "llvm/lib/Target/RISCV"
            target.mkdir(parents=True)
            (root / "llvm/CMakeLists.txt").write_text("set(LLVM_VERSION_MAJOR 22)\n")
            (target / "RISCVSchedRocket.td").write_text(ROCKET)
            (target / "RISCV.td").write_text('include "seal5.td"\n')
            (target / "RISCVInstrInfo.h").write_text("class RISCVInstrInfo {\npublic:\n};\n")
            (target / "RISCVInstrInfo.cpp").write_text("// Existing target code\n")
            (target / "RISCVRegisterInfo.cpp").write_text("  // Floating point environment registers.\n")
            scheduling.run(cfg.model_names, settings=cfg)
            self.assertEqual([p.name for p in cfg.patches], ["riscv_scheduling", "riscv_scheduling_hooks"])
            self.assertEqual([(p.stage, p.priority) for p in cfg.patches], [(2, 0), (2, -1)])
            index, hooks = cfg.patches
            td, include = yaml.safe_load(Path(index.index).read_text())["artifacts"]
            self.assertTrue(td["dest_path"].endswith("/RISCVSchedDemo.td"))
            self.assertEqual(include["content"].strip(), 'include "RISCVSchedDemo.td"')
            patch = Path(hooks.file).read_text()
            self.assertEqual(patch.count("case RISCV::CUSTOM_MAC:"), 1)
            self.assertEqual(patch.count("case RISCV::CUSTOM_PUSH:"), 1)
            self.assertEqual(patch.count("markSuperRegs(Reserved, RISCV::DemoState);"), 1)
            self.assertEqual(mac.instr_name, "custom_mac")

    def test_measured_cpu_overlay_and_cpu_only_profiles(self):
        from seal5.settings import SchedulingCPU, SchedulingCPUWrite, SchedulingResource

        cfg = settings()
        profile = cfg.profiles[0]
        profile.cpu_only = True
        profile.classes = []
        profile.cpu = SchedulingCPU(
            resources=[SchedulingResource("StoreGate")],
            writes=[
                SchedulingCPUWrite("WriteLDW", 3),
                SchedulingCPUWrite("WriteIMul", 3),
                SchedulingCPUWrite("WriteIDiv", 35, {"UnitIDiv": 34, "Issue": 34}),
            ],
        )
        text = tablegen(cfg, [IntrinsicDefn("PURE", "pure", ret_type="i32")], ROCKET)
        self.assertIn("WriteRes<WriteLDW, [DemoAsyncUnitMem, DemoAsyncIssue]> { let Latency = 3;", text)
        self.assertIn("let Latency = 35;", text)
        self.assertIn("let ReleaseAtCycles = [34, 34];", text)
        self.assertNotIn("CUSTOM_MAC", text)
        self.assertNotIn("MACResult :", text)
        self.assertIn("def DemoAsyncStoreGate", text)
        profile.cpu.writes.append(SchedulingCPUWrite("UnknownWrite", 1))
        with self.assertRaisesRegex(ValueError, "Unknown/unsupported CPU write"):
            tablegen(cfg, [], ROCKET)

    def test_cpu_overlay_rejects_unknown_resources_and_invalid_advances(self):
        from seal5.settings import SchedulingCPU, SchedulingCPUWrite

        cfg = settings()
        cfg.profiles[0].cpu = SchedulingCPU(writes=[SchedulingCPUWrite("WriteLDW", 3, {"Unknown": 1, "Issue": 1})])
        with self.assertRaisesRegex(ValueError, "declared resources"):
            validate(cfg, intrinsics())
        cfg.profiles[0].cpu = SchedulingCPU(read_advances={"ReadMemBase": -1})
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            validate(cfg, intrinsics())

    def test_existing_target_policy_is_preserved(self):
        from seal5.backends.riscv_scheduling.writer import integration_files, TARGET

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / TARGET
            target.mkdir(parents=True)
            (target / "RISCVRegisterInfo.cpp").write_text("markSuperRegs(Reserved, RISCV::DemoState);\n")
            (target / "RISCVInstrInfo.h").write_text(
                "  bool isGlobalMemoryObject(const MachineInstr *MI) const override;\n"
            )
            old = (
                "bool RISCVInstrInfo::isGlobalMemoryObject(const MachineInstr *MI) const {\n"
                "  return existingTargetPolicy(MI);\n}\n"
            )
            (target / "RISCVInstrInfo.cpp").write_text(old)
            generated = integration_files(root, settings(), intrinsics())[TARGET / "RISCVInstrInfo.cpp"]
            self.assertIn("return existingTargetPolicy(MI);", generated)
            self.assertEqual(generated.count("bool RISCVInstrInfo::isGlobalMemoryObject"), 1)
            self.assertIn("MI->mayLoadOrStore()", generated)
            self.assertIn("Other.isInlineAsm() || TargetInstrInfo::isGlobalMemoryObject(&Other)", generated)
            self.assertIn("CUSTOM_PUSH", generated)

    def test_delayed_shared_pipeline_resource_and_result_forwarding(self):
        from seal5.settings import SchedulingCPU, SchedulingCPUWrite, SchedulingResource

        cfg = settings()
        profile = cfg.profiles[0]
        profile.enable_intervals = True
        profile.disable_memory_clustering = True
        profile.cpu = SchedulingCPU(
            resources=[SchedulingResource("Admission")],
            writes=[SchedulingCPUWrite("WriteLDW", 3, {"UnitMem": 1, "Issue": 1, "Admission": 3}, {"Admission": 2})],
        )
        cls = profile.classes[1]
        cls.result_latency = 2
        cls.resource_cycles["Admission"] = 2
        text = tablegen(cfg, intrinsics(), ROCKET)
        self.assertIn("let EnableIntervals = true;", text)
        for feature in [
            "TuneDisableMISchedLoadClustering",
            "TuneDisableMISchedStoreClustering",
            "TuneDisablePostMISchedLoadClustering",
            "TuneDisablePostMISchedStoreClustering",
        ]:
            self.assertIn(feature, text)
        self.assertIn("let ReleaseAtCycles = [1, 1, 3]; let AcquireAtCycles = [0, 0, 2];", text)
        self.assertIn(
            "OtherResult : SchedWriteRes<[DemoAsyncIssue]> { let Latency = 2; "
            "let NumMicroOps = 1; let ReleaseAtCycles = [1]",
            text,
        )
        self.assertIn("OtherState : SchedWriteRes<[DemoAsyncGate, DemoAsyncAdmission]>", text)
        parsed = SchedulingSettings.from_yaml(cfg.to_yaml())
        self.assertEqual(parsed, cfg)
        for mutate in [
            lambda p: setattr(p, "enable_intervals", False),
            lambda p: p.cpu.writes[0].resource_acquire_cycles.update(Admission=3),
            lambda p: p.cpu.writes[0].resource_acquire_cycles.update(Admission=-1),
            lambda p: p.cpu.writes[0].resource_acquire_cycles.update(Unknown=0),
            lambda p: setattr(p.classes[1], "result_latency", 0),
        ]:
            invalid = copy.deepcopy(cfg)
            mutate(invalid.profiles[0])
            with self.assertRaises(ValueError):
                validate(invalid, intrinsics())


if __name__ == "__main__":
    unittest.main()
