# SPDX-License-Identifier: Apache-2.0
"""Configured RV32 scalar post-increment memory support for SelectionDAG and GlobalISel.

Contracts explicitly assert memory access followed by base writeback. They are
not inferred from opcode names or from arbitrary CoreDSL behavior.
"""

import argparse
import difflib
import re
from pathlib import Path

import yaml

from seal5.backends.riscv_legalizer.patch import mask_cpp, closing
from seal5.backends.riscv_legalizer.writer import identifier
from seal5.model_utils import load_model
from seal5.settings import Seal5Settings


def mappings(settings, model_name):
    model = (settings.models or {}).get(model_name)
    return (model.riscv.post_increment_memory or []) if model and model.riscv else []


def validate(mapping):
    for key in ("instruction", "set_name", "value", "base", "writeback", "offset"):
        identifier(getattr(mapping, key))
    if len({mapping.value, mapping.base, mapping.writeback, mapping.offset}) != 4:
        raise ValueError("Post-increment operand names must be distinct")
    if mapping.kind not in ("load", "store") or mapping.memory_bits not in (8, 16, 32):
        raise ValueError("Post-increment mappings require scalar 8/16/32-bit loads or stores")
    if mapping.offset_kind not in ("simm12", "register"):
        raise ValueError("Post-increment offset must be simm12 or register")
    allowed = ("sign", "zero") if mapping.kind == "load" and mapping.memory_bits < 32 else ("none",)
    if mapping.extension not in allowed:
        raise ValueError("Invalid post-increment load extension")


def instruction_metadata(mapping, instr, llvm_major_version=None):
    """Validate the ABI and side effects before changing emitted instruction flags."""
    validate(mapping)
    reads = [part.strip() for part in instr.llvm_ins_str.split(",")]
    writes = [part.strip() for part in instr.llvm_outs_str.split(",")]
    offset = reads[-1] if reads else ""
    if mapping.offset_kind == "register":
        expected_offset = f"GPR:${mapping.offset}"
    else:
        if not re.fullmatch(r"(?:seal5_)?simm12(?:_lo)?:\$" + re.escape(mapping.offset), offset):
            raise ValueError("Post-increment immediate requires a signed 12-bit operand")
        expected_offset = offset
    expected_reads = [f"GPR:${mapping.base}", expected_offset]
    expected_writes = [f"GPR:${mapping.writeback}"]
    if mapping.kind == "load":
        expected_writes.insert(0, f"GPR:${mapping.value}")
    else:
        expected_reads.insert(0, f"GPR:${mapping.value}")
    if reads != expected_reads or writes != expected_writes:
        raise ValueError(f"{instr.name}: incompatible post-increment GPR operand order")
    if instr.llvm_constraints != [f"${mapping.base} = ${mapping.writeback}"]:
        raise ValueError(f"{instr.name}: post-increment base must be tied to writeback")
    attrs = dict(instr.llvm_attributes)
    for key, expected in (("mayLoad", mapping.kind == "load"), ("mayStore", mapping.kind == "store")):
        if attrs.get(key, 0) != int(expected):
            raise ValueError(f"{instr.name}: post-increment contract conflicts with {key}")
    for flag in ("isBranch", "isCall", "isReturn", "isTerminator", "Uses", "Defs"):
        if attrs.get(flag, 0) not in (0, False, "0", None, [], ""):
            raise ValueError(f"{instr.name}: post-increment contract conflicts with {flag}")
    attrs["hasSideEffects"] = 0
    fmt = None
    if mapping.offset_kind == "simm12":
        # Relocations require the actual I/S encoding, not just a 12-bit width.
        from seal5.backends.riscv_instr_info.writer import process_encoding

        _, fields = process_encoding(instr.encoding)
        immediate = {(f.name, f.start, f.length) for f in fields if f.name and f.name.split("{")[0] == mapping.offset}
        expected = (
            {(mapping.offset, 20, 12)}
            if mapping.kind == "load"
            else {(mapping.offset + "{11-5}", 25, 7), (mapping.offset + "{4-0}", 7, 5)}
        )
        if instr.size != 32 or immediate != expected:
            raise ValueError(f"{instr.name}: post-increment immediate requires I/S encoding")
        # LLVM 21 uses simm12 for both constants and low relocations.
        # LLVM 22 split the relocation-capable operand into simm12_lo.
        operand = "simm12" if llvm_major_version == 21 else "simm12_lo"
        reads[-1] = f"{operand}:${mapping.offset}"
        fmt = "InstFormatI" if mapping.kind == "load" else "InstFormatS"
    return ", ".join(reads), attrs, fmt


def mapping_for_instruction(settings, model_name, set_name, instr):
    matches = [m for m in mappings(settings, model_name) if m.set_name == set_name and m.instruction == instr.name]
    if len(matches) > 1:
        raise ValueError(f"Duplicate post-increment mapping for {instr.name}")
    if not matches:
        return None
    instruction_metadata(matches[0], instr)
    return matches[0]


def generate(settings, instructions=None):
    entries = []
    seen = set()
    for name, model in (settings.models or {}).items():
        rules = mappings(settings, name)
        if not rules:
            continue
        obj = load_model(settings.models_dir / (name + ".seal5model")) if instructions is None else None
        if (model.riscv.xlen or settings.riscv.xlen) != 32:
            raise ValueError("Post-increment memory currently supports RV32 only")
        for m in rules:
            validate(m)
            ext = (model.extensions or {}).get(m.set_name)
            if ext is None:
                raise ValueError(f"Post-increment mapping requires declared extension {m.set_name}")
            predicate = identifier("Has" + ext.get_predicate(name=m.set_name))
            key = (predicate, m.kind, m.memory_bits, m.extension, m.offset_kind)
            if key in seen:
                raise ValueError(f"Ambiguous post-increment mapping: {key}")
            seen.add(key)
            if obj is not None and obj.sets[m.set_name].xlen != 32:
                raise ValueError("Post-increment instruction set must use RV32")
            available = (
                instructions
                if instructions is not None
                else {i.name: i for i in obj.sets[m.set_name].instructions.values()}
            )
            if m.instruction not in available:
                raise ValueError(f"Unknown post-increment instruction: {m.instruction}")
            instruction_metadata(m, available[m.instruction])
            entries.append((m, predicate))
    if not entries:
        return {}
    entries.sort(key=lambda item: item[0].offset_kind != "simm12")
    cases = []
    actions = set()
    guards = set()
    for m, predicate in entries:
        guard = "ST." + predicate[0].lower() + predicate[1:] + "()"
        guards.add(guard)
        actions.add((guard, m.kind, m.memory_bits))
        condition = f"{guard} && Mem->getMemoryVT() == MVT::i{m.memory_bits}"
        if m.kind == "load":
            condition += " && Load && Load->getValueType(0) == MVT::i32"
            if m.extension == "sign":
                condition += " && Load->getExtensionType() == ISD::SEXTLOAD"
            elif m.extension == "zero":
                condition += " && Load->getExtensionType() != ISD::SEXTLOAD"
        else:
            condition += " && Store && Store->getValue().getValueType() == MVT::i32"
        if m.offset_kind == "simm12":
            condition += " && Imm && isInt<12>(Imm->getSExtValue())"
        cases.append(f"  if ({condition}) return RISCV::{m.instruction};")
    helper = (
        """// Generated from explicit post-increment memory contracts.
static unsigned getSeal5PostIncOpcode(const RISCVSubtarget &ST,
                                     const LSBaseSDNode *Mem, SDValue Offset) {
  if (ST.is64Bit()) return 0;
  auto *Load = dyn_cast<LoadSDNode>(Mem);
  auto *Store = dyn_cast<StoreSDNode>(Mem);
  auto *Imm = dyn_cast<ConstantSDNode>(Offset);
"""
        + "\n".join(cases)
        + "\n  return 0;\n}\n"
    )
    legal = (
        "\n".join(
            f"  if (!Subtarget.is64Bit() && {guard.replace('ST.', 'Subtarget.')})\n"
            f"    setIndexed{'Load' if kind == 'load' else 'Store'}Action(ISD::POST_INC, MVT::i{bits}, Legal);"
            for guard, kind, bits in sorted(actions)
        )
        + "\n"
    )
    address = """  if (Op->getOpcode() == ISD::ADD) {
    if (auto *Mem = dyn_cast<LSBaseSDNode>(N)) {
      SDValue CandidateBase = Mem->getBasePtr(), CandidateOffset;
      if (CandidateBase == Op->getOperand(0)) CandidateOffset = Op->getOperand(1);
      else if (CandidateBase == Op->getOperand(1)) CandidateOffset = Op->getOperand(0);
      if (CandidateOffset && getSeal5PostIncOpcode(Subtarget, Mem, CandidateOffset)) {
        Base = CandidateBase;
        Offset = CandidateOffset;
        AM = ISD::POST_INC;
        return true;
      }
    }
  }
"""
    select = """  if (Node->getOpcode() == ISD::LOAD || Node->getOpcode() == ISD::STORE) {
    auto *Mem = cast<LSBaseSDNode>(Node);
    if (Mem->getAddressingMode() == ISD::POST_INC) {
      SDValue Offset = Mem->getOffset();
      unsigned Opcode = getSeal5PostIncOpcode(*Subtarget, Mem, Offset);
      if (Opcode) {
        SDLoc DL(Node);
        // The instruction's operand class decides whether to select a constant
        // as an immediate or to materialize it in a register.
        if (auto *Imm = dyn_cast<ConstantSDNode>(Offset)) {
          switch (Opcode) {
IMMEDIATE_CASES
            Offset = CurDAG->getSignedTargetConstant(Imm->getSExtValue(), DL, MVT::i32);
            break;
          default: break;
          }
        }
        MachineSDNode *Selected;
        if (auto *Store = dyn_cast<StoreSDNode>(Mem))
          Selected = CurDAG->getMachineNode(Opcode, DL, CurDAG->getVTList(MVT::i32, MVT::Other),
              {Store->getValue(), Mem->getBasePtr(), Offset, Mem->getChain()});
        else
          Selected = CurDAG->getMachineNode(Opcode, DL, CurDAG->getVTList(MVT::i32, MVT::i32, MVT::Other),
              {Mem->getBasePtr(), Offset, Mem->getChain()});
        CurDAG->setNodeMemRefs(Selected, {Mem->getMemOperand()});
        ReplaceNode(Node, Selected);
        return;
      }
    }
  }
"""
    imm_cases = "\n".join(f"          case RISCV::{m.instruction}:" for m, _ in entries if m.offset_kind == "simm12")
    # No immediate opcodes: avoid a switch body containing unreachable statements.
    if not imm_cases:
        start = select.index("        if (auto *Imm")
        end = select.index("        MachineSDNode", start)
        select = select[:start] + select[end:]
    else:
        select = select.replace("IMMEDIATE_CASES", imm_cases)
    preference = (
        "  if (!ST->is64Bit() && ("
        + " || ".join(g.replace("ST.", "ST->") for g in sorted(guards))
        + "))\n    return TTI::AMK_PostIndexed;\n"
    )
    from seal5.post_increment_gisel import generate as generate_gisel

    return dict(
        helper=helper, legal=legal, address=address, select=select, preference=preference, **generate_gisel(entries)
    )


def insert(source, function, content, tag, at_end=False):
    begin, end = f"// SEAL5_POST_INC_{tag}_BEGIN", f"// SEAL5_POST_INC_{tag}_END"
    block = begin + "\n" + content + end
    if begin in source:
        return re.sub(re.escape(begin) + r".*?" + re.escape(end), lambda _: block, source, flags=re.S)
    masked = mask_cpp(source)
    if masked.count(function) != 1:
        raise ValueError(f"Expected exactly one {function}; LLVM source preserved")
    start = masked.index("{", masked.index(function))
    pos = closing(masked, start) if at_end else start + 1
    return source[:pos] + "\n" + block + "\n" + source[pos:]


def patched_files(root, payload):
    prefix = "llvm/lib/Target/RISCV/"
    files = {prefix + "seal5/Seal5PostIncrement.inc": payload["helper"]}
    specs = [
        ("RISCVISelLowering.cpp", "RISCVTargetLowering::RISCVTargetLowering(", "legal", True),
        ("RISCVISelLowering.cpp", "RISCVTargetLowering::getPostIndexedAddressParts(", "address", False),
        ("RISCVISelDAGToDAG.cpp", "RISCVDAGToDAGISel::Select(SDNode *Node)", "select", False),
        ("RISCVTargetTransformInfo.cpp", "RISCVTTIImpl::getPreferredAddressingMode(", "preference", False),
    ]
    for basename, function, key, at_end in specs:
        path = prefix + basename
        src = files.get(path, (root / path).read_text())
        if key in ("legal", "select"):
            inc = '#include "seal5/Seal5PostIncrement.inc"'
            if inc not in src:
                anchor = "using namespace llvm;"
                if src.count(anchor) != 1:
                    raise ValueError("Unrecognized LLVM namespace layout")
                src = src.replace(anchor, anchor + "\n\n" + inc, 1)
        files[path] = insert(src, function, payload[key], key, at_end)
    if "gisel_helper" in payload:
        from seal5.post_increment_gisel import integrate

        integrate(root, files, payload, insert)
    return files


def materialize(index, root, output):
    payload = yaml.safe_load(Path(index).read_text())["post_increment"]
    diffs = []
    for path, updated in patched_files(Path(root), payload).items():
        file = Path(root) / path
        original = file.read_text() if file.exists() else ""
        diffs.extend(
            difflib.unified_diff(
                original.splitlines(True),
                updated.splitlines(True),
                fromfile="a/" + path if file.exists() else "/dev/null",
                tofile="b/" + path,
            )
        )
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text("".join(diffs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yaml", required=True)
    parser.add_argument("--index", required=True)
    args = parser.parse_args()
    payload = generate(Seal5Settings.from_yaml_file(args.yaml))
    path = Path(args.index)
    if payload:
        path.write_text(yaml.safe_dump({"artifacts": [], "extensions": [], "post_increment": payload}))
    elif path.exists():
        path.unlink()


if __name__ == "__main__":
    main()
