# SPDX-License-Identifier: Apache-2.0
"""Generate LLVM 22 scheduling and integration patches from Seal5 settings.

The first baseline adapter supports Rocket. It reuses the checkout's complete
Rocket definitions, renaming records and adding a common issue resource.
Optional CPU overlays provide explicit measured latency/resource overrides. This is intentionally a
small, version-checked adapter, not general TableGen inheritance.
"""

import argparse
import difflib
import fnmatch
import hashlib
import json
from pathlib import Path
import re

from seal5.settings import Seal5Settings

TARGET = Path("llvm/lib/Target/RISCV")

# LLVM 22 already adds durations for repeated zero-start resource uses. Extend
# that policy to repeated equal delayed starts; do not merge arbitrary intervals.
INTERVAL_MERGE_OLD = """              assert(WPREntry.AcquireAtCycle == 0 &&
                     "multiple use ofthe same resource is not yet handled");
              WriteProcResources[WPRIdx].ReleaseAtCycle +=
                  WPREntry.ReleaseAtCycle;"""
INTERVAL_MERGE_NEW = """              // SEAL5_EQUAL_START_RESOURCE_INTERVALS
              if (WPREntry.AcquireAtCycle !=
                  WriteProcResources[WPRIdx].AcquireAtCycle)
                PrintFatalError(WriteRes->getLoc(),
                                "Cannot combine repeated resource uses with "
                                "different acquisition cycles");
              WriteProcResources[WPRIdx].ReleaseAtCycle +=
                  WPREntry.ReleaseAtCycle - WPREntry.AcquireAtCycle;"""


def interval_compatibility_files(llvm):
    """Version-checked LLVM 22 support for repeated equal-start reservations."""
    path = Path("llvm/utils/TableGen/SubtargetEmitter.cpp")
    text = (llvm / path).read_text()
    if INTERVAL_MERGE_NEW in text:
        return {}
    if text.count(INTERVAL_MERGE_OLD) != 1:
        raise ValueError("Unsupported LLVM 22 repeated-resource merge layout")
    return {path: text.replace(INTERVAL_MERGE_OLD, INTERVAL_MERGE_NEW)}


def positive(value, label):
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer; unknown timing is not schedulable")


def identifier(value):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Invalid TableGen identifier: {value!r}")
    return value


def acquire_intervals(acquires, releases, enabled):
    if not acquires:
        return
    if not enabled:
        raise ValueError("Delayed resource acquisition requires enable_intervals")
    for name, cycle in acquires.items():
        if not releases or name not in releases:
            raise ValueError("Acquisition must reference a reserved resource")
        if type(cycle) is not int or cycle < 0 or cycle >= releases[name]:
            raise ValueError("Resource acquisition must be nonnegative and before release")


def validate(config, intrinsics):
    if config.schema_version != 1 or config.baseline != "rocket":
        raise ValueError("PoC supports schema_version=1 and baseline=rocket only")
    identifier(config.namespace)
    if not config.profiles:
        raise ValueError("At least one scheduling profile is required")
    resources = set()
    reserved_resources = {
        "Issue",
        "UnitALU",
        "UnitIMul",
        "UnitMem",
        "UnitB",
        "UnitFPALU",
        "UnitIDiv",
        "UnitFPDivSqrt",
    }
    for resource in config.resources:
        identifier(resource.name)
        positive(resource.units, "resource units")
        if type(resource.buffer_size) is not int or resource.buffer_size < 0:
            raise ValueError("Resource buffer_size must be a nonnegative integer")
        if resource.name in reserved_resources or resource.name in resources:
            raise ValueError("Duplicate or reserved resource name")
        resources.add(resource.name)
    names = {i.instr_name: i for i in intrinsics}
    if len(names) != len(intrinsics) or (not names and any(not p.cpu_only for p in config.profiles)):
        raise ValueError("PoC requires unique configured intrinsic instruction names")
    for intrinsic in (names.values() if any(not p.cpu_only for p in config.profiles) else []):
        identifier(intrinsic.instr_name)
        if not intrinsic.has_side_effects or not intrinsic.state_register or intrinsic.ret_type != "i32":
            raise ValueError("PoC requires stateful intrinsics with one i32 result and one opaque state token")
        identifier(intrinsic.state_register)
    profiles, tunes = set(), set()
    mapping = {}
    for profile in config.profiles:
        if type(profile.enable_intervals) is not bool:
            raise ValueError("enable_intervals must be boolean")
        if type(profile.disable_memory_clustering) is not bool:
            raise ValueError("disable_memory_clustering must be boolean")
        shared_resources = set()
        identifier(profile.name)
        if not re.fullmatch(r"[a-z][a-z0-9-]*", profile.tune):
            raise ValueError("Invalid tuning target name")
        if profile.name in profiles or profile.tune in tunes:
            raise ValueError("Duplicate profile or tuning target")
        profiles.add(profile.name)
        tunes.add(profile.tune)
        if profile.cpu:
            cpu_resources = {
                "Issue",
                "UnitALU",
                "UnitIMul",
                "UnitMem",
                "UnitB",
                "UnitFPALU",
                "UnitIDiv",
                "UnitFPDivSqrt",
            }
            for resource in profile.cpu.resources:
                identifier(resource.name)
                positive(resource.units, "CPU resource units")
                if resource.name in cpu_resources or resource.name in resources:
                    raise ValueError("Duplicate CPU resource")
                if type(resource.buffer_size) is not int or resource.buffer_size < 0:
                    raise ValueError("CPU resource buffer_size must be nonnegative")
                cpu_resources.add(resource.name)
                shared_resources.add(resource.name)
            writes = set()
            for write in profile.cpu.writes:
                identifier(write.name)
                positive(write.latency, "CPU write latency")
                if write.name in writes:
                    raise ValueError("Duplicate CPU scheduling write")
                writes.add(write.name)
                if write.resource_cycles is not None:
                    if "Issue" not in write.resource_cycles or set(write.resource_cycles) - cpu_resources:
                        raise ValueError("CPU write must use Issue and declared resources")
                    for cycles in write.resource_cycles.values():
                        positive(cycles, "CPU resource occupancy")
                acquire_intervals(write.resource_acquire_cycles, write.resource_cycles, profile.enable_intervals)
            for name, advance in profile.cpu.read_advances.items():
                identifier(name)
                if type(advance) is not int or advance < 0:
                    raise ValueError("Read advances must be nonnegative integers")
        if profile.cpu_only:
            if profile.classes:
                raise ValueError("CPU-only profiles must not define CFU scheduling classes")
            mapping[profile.name] = {}
            continue
        selected, classes = {}, set()
        for cls in profile.classes:
            identifier(cls.name)
            if cls.name in classes:
                raise ValueError("Duplicate scheduling class")
            classes.add(cls.name)
            positive(cls.response_latency, "response_latency")
            if cls.result_latency is not None:
                positive(cls.result_latency, "result_latency")
            positive(cls.state_latency, "state_latency")
            if not cls.resource_cycles or set(cls.resource_cycles) - (resources | shared_resources):
                raise ValueError("Class must reference declared resources")
            for cycles in cls.resource_cycles.values():
                positive(cycles, "resource occupancy")
            acquire_intervals(cls.resource_acquire_cycles, cls.resource_cycles, profile.enable_intervals)
            matched = [
                name
                for name in names
                if any(fnmatch.fnmatchcase(name, pattern) for pattern in cls.matches)
                and not any(fnmatch.fnmatchcase(name, pattern) for pattern in cls.exclude)
            ]
            if not matched:
                raise ValueError(f"Class {cls.name} matches no instructions")
            for name in matched:
                if name in selected:
                    raise ValueError(f"Overlapping scheduling classes for {name}")
                selected[name] = cls.name
        if set(selected) != set(names):
            raise ValueError(f"Unscheduled instructions: {sorted(set(names) - set(selected))}")
        mapping[profile.name] = selected
    return mapping


def rocket_adapter(source, prefix):
    required = [
        "def RocketModel : SchedMachineModel",
        "let IssueWidth = 1;",
        "let MicroOpBufferSize = 0;",
        "let SchedModel = RocketModel in {",
    ]
    if any(token not in source for token in required):
        raise ValueError("Unsupported Rocket TableGen layout; update the LLVM baseline adapter")
    renamed = re.sub(r"\bRocket(?=[A-Za-z0-9_])", prefix, source)
    pipelines = re.findall(r"def " + re.escape(prefix) + r"Unit\w+\s*: ProcResource<\d+>;", renamed)
    if len(pipelines) != 7 or "AcquireAtCycles" in renamed:
        raise ValueError("Unsupported Rocket resource layout")
    # Add a one-cycle issue reservation to each normal write. A Super resource
    # would inherit the *entire* divide/FP resource occupancy and accidentally
    # block independent CPU instructions for that interval.
    pattern = r"(WriteRes<\w+,\s*\[)([^]]*)(\]>)"

    def add_issue(match):
        resources = match[2].strip()
        if "," in resources:
            raise ValueError("Rocket adapter expects at most one pipeline resource per write")
        return match[1] + resources + (", " if resources else "") + prefix + "Issue" + match[3]

    renamed, count = re.subn(pattern, add_issue, renamed)
    if count != renamed.count("WriteRes<"):
        raise ValueError("Unsupported Rocket WriteRes layout")
    release_pattern = r"(ReleaseAtCycles\s*=\s*\[)(\d+)(\])"
    renamed, count = re.subn(release_pattern, r"\1\2, 1\3", renamed)
    if count != renamed.count("ReleaseAtCycles"):
        raise ValueError("Unsupported Rocket occupancy layout")
    return f"def {prefix}Issue : ProcResource<1> {{ let BufferSize = 0; }}\n" + renamed


def cpu_overlay(text, cpu, prefix):
    """Apply explicit measured ordinary-instruction overrides to a baseline copy."""
    if cpu is None:
        return text
    definitions = []
    for resource in cpu.resources:
        definitions.append(
            f"def {prefix}{resource.name} : ProcResource<{resource.units}> "
            f"{{ let BufferSize = {resource.buffer_size}; }}"
        )
    if definitions:
        marker = "// Define each kind of processor resource"
        if text.count(marker) != 1:
            raise ValueError("Unsupported CPU resource insertion layout")
        text = text.replace(
            marker, f"let SchedModel = {prefix}Model in {{\n" + "\n".join(definitions) + "\n}\n\n" + marker, 1
        )
    for write in cpu.writes:
        pattern = r"(def\s*:\s*WriteRes<" + re.escape(write.name) + r",\s*\[([^]]*)\]>)\s*(;|\{([^{}]*)\})"

        def replace(match):
            head, body = match[1], match[4] or ""
            if re.search(r"let\s+Latency\s*=", body):
                body = re.sub(r"let\s+Latency\s*=\s*\d+;", f"let Latency = {write.latency};", body)
            else:
                body += f" let Latency = {write.latency};"
            if write.resource_cycles is not None:
                names = ", ".join(prefix + n for n in write.resource_cycles)
                head = f"def : WriteRes<{write.name}, [{names}]>"
                cycles = ", ".join(str(v) for v in write.resource_cycles.values())
                body = re.sub(r"let\s+ReleaseAtCycles\s*=\s*\[[^]]*\];", "", body)
                body += f" let ReleaseAtCycles = [{cycles}];"
                if write.resource_acquire_cycles:
                    cycles = ", ".join(str(write.resource_acquire_cycles.get(n, 0)) for n in write.resource_cycles)
                    body += f" let AcquireAtCycles = [{cycles}];"
            return head + " {" + body + " }"

        text, count = re.subn(pattern, replace, text)
        if count != 1:
            raise ValueError(f"Unknown/unsupported CPU write layout: {write.name}")
    for name, advance in cpu.read_advances.items():
        text, count = re.subn(r"ReadAdvance<" + re.escape(name) + r",\s*\d+>", f"ReadAdvance<{name}, {advance}>", text)
        if count != 1:
            raise ValueError(f"Unknown/unsupported CPU read layout: {name}")
    return text


def tablegen(config, intrinsics, rocket):
    mapping = validate(config, intrinsics)
    lines = [
        "// Generated by Seal5 riscv_scheduling; do not edit.",
        "// Baseline Rocket SHA256: " + hashlib.sha256(rocket.encode()).hexdigest(),
    ]
    for profile in config.profiles:
        prefix = config.namespace + profile.name
        baseline = cpu_overlay(rocket_adapter(rocket, prefix), profile.cpu, prefix)
        if profile.enable_intervals:
            baseline = baseline.replace(
                "let MicroOpBufferSize = 0;", "let MicroOpBufferSize = 0;\n  let EnableIntervals = true;"
            )
        lines.append(baseline)
        lines.append(f"let SchedModel = {prefix}Model in {{")
        for resource in ([] if profile.cpu_only else config.resources):
            lines.append(
                f"def {prefix}{resource.name} : ProcResource<{resource.units}> "
                f"{{ let BufferSize = {resource.buffer_size}; }}"
            )
        for cls in profile.classes:
            name = prefix + cls.name
            issue_cycles = cls.response_latency if cls.cpu_blocking else 1
            result_latency = cls.result_latency if cls.result_latency is not None else cls.response_latency
            lines.append(
                f"def {name}Result : SchedWriteRes<[{prefix}Issue]> {{ "
                f"let Latency = {result_latency}; let NumMicroOps = 1; "
                f"let ReleaseAtCycles = [{issue_cycles}]; }}"
            )
            resources = ", ".join(prefix + key for key in cls.resource_cycles)
            cycles = ", ".join(str(v) for v in cls.resource_cycles.values())
            acquire = ""
            if cls.resource_acquire_cycles:
                values = ", ".join(str(cls.resource_acquire_cycles.get(n, 0)) for n in cls.resource_cycles)
                acquire = f" let AcquireAtCycles = [{values}];"
            lines.append(
                f"def {name}State : SchedWriteRes<[{resources}]> {{ "
                f"let Latency = {cls.state_latency}; let NumMicroOps = 0; "
                f"let ReleaseAtCycles = [{cycles}];{acquire} }}"
            )
            instructions = ", ".join(sorted(n for n, c in mapping[profile.name].items() if c == cls.name))
            lines.append(f"def : InstRW<[{name}Result, {name}State], (instrs {instructions})>;")
        lines.append("}")
        features = ["TunePostRAScheduler"] if config.post_ra else []
        if profile.disable_memory_clustering:
            features.extend(
                [
                    "TuneDisableMISchedLoadClustering",
                    "TuneDisableMISchedStoreClustering",
                    "TuneDisablePostMISchedLoadClustering",
                    "TuneDisablePostMISchedStoreClustering",
                ]
            )
        tune_features = "[" + ", ".join(features) + "]"
        lines.append(f'def : RISCVTuneProcessorModel<"{profile.tune}", {prefix}Model, {tune_features}>;')
    return "\n".join(lines) + "\n"


def memory_hook(config, intrinsics):
    # Exact tune names, not an ISA-wide change or a user-controlled prefix.
    tunes = " || ".join(f'Tune.getValueAsString() == "{p.tune}"' for p in config.profiles if not p.cpu_only)
    names = sorted(i.instr_name for i in intrinsics)
    state_pairs = " || ".join(
        f"(Other.readsRegister(RISCV::{state}, &getRegisterInfo()) && "
        f"Other.definesRegister(RISCV::{state}, &getRegisterInfo()))"
        for state in sorted({i.state_register for i in intrinsics})
    )
    cases = "\n".join(f"    case RISCV::{name}:" for name in names)
    return f"""  // SEAL5_SCHEDULING_MEMORY_BEGIN
  {{
    auto Tune = MI->getMF()->getFunction().getFnAttribute("tune-cpu");
    if (Tune.isStringAttribute() && ({tunes})) {{
      switch (MI->getOpcode()) {{
{cases}
        if (MI->mayLoadOrStore())
          return TargetInstrInfo::isGlobalMemoryObject(MI);
        for (const MachineInstr &Other : *MI->getParent()) {{
          if (Other.isCall() || (!Other.mayLoadOrStore() && ({state_pairs})))
            continue;
          if (Other.isInlineAsm() && !Other.getOperand(0).getSymbolName()[0])
            continue;
          if (Other.isInlineAsm() || TargetInstrInfo::isGlobalMemoryObject(&Other))
            return TargetInstrInfo::isGlobalMemoryObject(MI);
        }}
        return false;
      default: break;
      }}
    }}
  }}
  // SEAL5_SCHEDULING_MEMORY_END
"""


def reservation_files(llvm, states):
    """Reserve non-allocatable extension state independently of the CPU scheduling model."""
    if not states:
        return {}
    files = {}
    register = TARGET / "RISCVRegisterInfo.cpp"
    text = (llvm / register).read_text()
    missing = [
        state
        for state in sorted(set(states))
        if not re.search(r"markSuperRegs\(Reserved,\s*RISCV::" + re.escape(state) + r"\);", text)
    ]
    if missing:
        anchor = "  // Floating point environment registers."
        if text.count(anchor) != 1:
            raise ValueError("Unsupported RISCVRegisterInfo reservation layout")
        lines = "\n".join(f"  markSuperRegs(Reserved, RISCV::{state});" for state in missing)
        files[register] = text.replace(anchor, "  // Seal5 opaque instruction state.\n" + lines + "\n\n" + anchor)
    return files


def integration_files(llvm, config, intrinsics, registers=()):
    states = {i.state_register for i in intrinsics if i.state_register}
    files = reservation_files(llvm, states.union(registers))
    if not config.register_only or not any(not p.cpu_only for p in config.profiles):
        return files
    header = TARGET / "RISCVInstrInfo.h"
    text = (llvm / header).read_text()
    declaration = "  bool isGlobalMemoryObject(const MachineInstr *MI) const override;"
    if declaration not in text:
        start = text.index("public:", text.index("class RISCVInstrInfo ")) + len("public:")
        files[header] = text[:start] + "\n" + declaration + "\n" + text[start:]
    cpp = TARGET / "RISCVInstrInfo.cpp"
    text = (llvm / cpp).read_text()
    hook = memory_hook(config, intrinsics)
    begin, end = "  // SEAL5_SCHEDULING_MEMORY_BEGIN", "  // SEAL5_SCHEDULING_MEMORY_END\n"
    if begin in text:
        start = text.index(begin)
        stop = text.index(end, start) + len(end)
        text = text[:start] + hook + text[stop:]
    else:
        signature = "bool RISCVInstrInfo::isGlobalMemoryObject(const MachineInstr *MI) const {\n"
        if signature in text:
            # Preserve any existing target-specific policy for all other tunes.
            text = text.replace(signature, signature + hook, 1)
        elif "bool RISCVInstrInfo::isGlobalMemoryObject" in text:
            raise ValueError("Unsupported existing isGlobalMemoryObject signature")
        else:
            text += "\n" + signature + hook + "  return TargetInstrInfo::isGlobalMemoryObject(MI);\n}\n"
    files[cpp] = text
    return files


def generate(llvm, config, intrinsics, registers=()):
    """Return changed files without writing to the LLVM checkout."""
    if not config.enabled:
        return {}
    validate(config, intrinsics)
    version = (llvm / "llvm/CMakeLists.txt").read_text()
    if not re.search(r"set\(LLVM_VERSION_MAJOR 22\)", version):
        # LLVM 22 stores release version in cmake/Modules/LLVMVersion.cmake.
        version_file = llvm / "cmake/Modules/LLVMVersion.cmake"
        if not version_file.exists() or not re.search(r"set\(LLVM_VERSION_MAJOR 22\)", version_file.read_text()):
            raise ValueError("Scheduling PoC supports LLVM 22 only")
    rocket = (llvm / TARGET / "RISCVSchedRocket.td").read_text()
    name = f"RISCVSched{config.namespace}.td"
    existing = llvm / TARGET / name
    if existing.exists() and not existing.read_text().startswith("// Generated by Seal5 riscv_scheduling;"):
        raise ValueError(f"Refusing to overwrite an unrelated scheduling file: {existing}")
    files = {TARGET / name: tablegen(config, intrinsics, rocket)}
    include = f'include "{name}"'
    text = (llvm / TARGET / "RISCV.td").read_text()
    if include not in text:
        files[TARGET / "RISCV.td"] = text + "\n" + include + "\n"
    files.update(integration_files(llvm, config, intrinsics, registers))
    if any(
        any(write.resource_acquire_cycles.values())
        for profile in config.profiles
        if profile.cpu
        for write in profile.cpu.writes
    ) or any(any(cls.resource_acquire_cycles.values()) for profile in config.profiles for cls in profile.classes):
        files.update(interval_compatibility_files(llvm))
    return {
        path: content
        for path, content in files.items()
        if not (llvm / path).exists() or (llvm / path).read_text() != content
    }


def write_patch(llvm, files, output):
    chunks = []
    for path, content in sorted(files.items()):
        source = llvm / path
        before = source.read_text() if source.exists() else ""
        chunks.extend(
            difflib.unified_diff(
                before.splitlines(True),
                content.splitlines(True),
                fromfile="a/" + str(path) if source.exists() else "/dev/null",
                tofile="b/" + str(path),
            )
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(chunks))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--intrinsics", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="Generated unified LLVM patch")
    parser.add_argument("--apply", action="store_true", help="Apply generated files without committing")
    args = parser.parse_args()
    settings = Seal5Settings.from_yaml_file(args.config)
    config = settings.scheduling
    if config is None:
        parser.error("Configuration has no scheduling section")
    intrinsics = Seal5Settings.from_yaml_file(args.intrinsics).intrinsics.intrinsics if args.intrinsics else []
    files = generate(args.llvm, config, intrinsics)
    write_patch(args.llvm, files, args.output)
    manifest = {
        "schema_version": 1,
        "baseline": config.baseline,
        "configuration_sha256": hashlib.sha256(args.config.read_bytes()).hexdigest(),
        "files": {str(path): hashlib.sha256(content.encode()).hexdigest() for path, content in files.items()},
    }
    args.output.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    if args.apply:
        for path, content in files.items():
            (args.llvm / path).write_text(content)


if __name__ == "__main__":
    main()
