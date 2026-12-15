# SPDX-License-Identifier: Apache-2.0
"""Generate GlobalISel hooks from validated scalar memory contracts.

Uses LLVM's indexed-memory combines, as the AArch64 backend does. Operand
positions here are the generic opcode ABI, not vendor instruction names.
"""


def generate(entries):
    cases = []
    rules = {op: set() for op in ("LOAD", "SEXTLOAD", "ZEXTLOAD", "STORE")}
    for m, predicate in entries:
        guard = "ST." + predicate[0].lower() + predicate[1:] + "()"
        ops = ["STORE"] if m.kind == "store" else ["LOAD"]
        if m.extension == "sign":
            ops += ["SEXTLOAD"]
        elif m.extension == "zero":
            ops += ["ZEXTLOAD"]
        for op in ops:
            rules[op].add((guard, m.memory_bits))
        cond = " || ".join(f"Opc == TargetOpcode::G_{op}" for op in ops)
        cond = f"{guard} && Bits == {m.memory_bits} && ({cond})"
        if m.offset_kind == "simm12":
            cond += " && Imm && isInt<12>(Imm->Value.getSExtValue())"
        cases.append(
            f'  if ({cond}) {{ Immediate = {str(m.offset_kind == "simm12").lower()}; '
            f"return RISCV::{m.instruction}; }}"
        )
    helper = (
        """// Generated from explicit post-increment memory contracts.
static unsigned getSeal5GISelPostIncOpcode(const RISCVSubtarget &ST,
    const MachineInstr &MI, Register Offset, const MachineRegisterInfo &MRI,
    bool &Immediate) {
  if (ST.is64Bit() || MI.hasOrderedMemoryRef() || MI.memoperands().size() != 1)
    return 0;
  unsigned Opc = MI.getOpcode();
  bool Indexed = false, Store = false;
  switch (Opc) {
  case TargetOpcode::G_INDEXED_LOAD: Opc = TargetOpcode::G_LOAD; Indexed = true; break;
  case TargetOpcode::G_INDEXED_SEXTLOAD: Opc = TargetOpcode::G_SEXTLOAD; Indexed = true; break;
  case TargetOpcode::G_INDEXED_ZEXTLOAD: Opc = TargetOpcode::G_ZEXTLOAD; Indexed = true; break;
  case TargetOpcode::G_INDEXED_STORE: Opc = TargetOpcode::G_STORE; Indexed = true; break;
  case TargetOpcode::G_LOAD: case TargetOpcode::G_SEXTLOAD:
  case TargetOpcode::G_ZEXTLOAD: case TargetOpcode::G_STORE: break;
  default: return 0;
  }
  Store = Opc == TargetOpcode::G_STORE;
  if (Indexed && MI.getOperand(4).getImm() != 0) return 0;
  unsigned ValueIdx = Indexed && Store ? 1 : 0;
  unsigned BaseIdx = Indexed ? 2 : 1;
  LLT ValueTy = MRI.getType(MI.getOperand(ValueIdx).getReg());
  bool ValidValue = ValueTy == LLT::scalar(32) ||
      (Store && (ValueTy == LLT::scalar(8) || ValueTy == LLT::scalar(16)));
  if (!ValidValue ||
      MRI.getType(MI.getOperand(BaseIdx).getReg()) != LLT::pointer(0, 32) ||
      MRI.getType(Offset) != LLT::scalar(32)) return 0;
  // Generic dominance treats an instruction as dominating itself. A register
  // increment produced by this load is not available as an input to the load.
  if (MRI.getVRegDef(Offset) == &MI) return 0;
  auto MemTy = (*MI.memoperands_begin())->getMemoryType();
  if (!MemTy.isScalar()) return 0;
  unsigned Bits = MemTy.getSizeInBits();
  if (Bits > ValueTy.getSizeInBits()) return 0;
  auto Imm = getIConstantVRegValWithLookThrough(Offset, MRI);
"""
        + "\n".join(cases)
        + "\n  return 0;\n}\n"
    )
    legal = []
    for op, allowed in rules.items():
        conditions = (
            " || ".join(f"({g} && Q.MMODescrs[0].MemoryTy == LLT::scalar({bits}))" for g, bits in sorted(allowed))
            or "false"
        )
        value_idx, ptr_idx = (1, 0) if op == "STORE" else (0, 1)
        value_condition = f"Q.Types[{value_idx}] == LLT::scalar(32)"
        if op == "STORE":
            value_condition = (
                "(" + value_condition + " || Q.Types[1] == LLT::scalar(16) || Q.Types[1] == LLT::scalar(8))"
            )

        # CombinerHelper's indexed-store query repeats the value type in its
        # offset slot. The matching hook checks the actual offset register type.
        legal.append(
            f"""  getActionDefinitionsBuilder(TargetOpcode::G_INDEXED_{op})
      .legalIf([&ST](const LegalityQuery &Q) {{
        return !ST.is64Bit() && Q.Types.size() >= 2 && Q.MMODescrs.size() == 1 &&
            {value_condition} && Q.Types[{ptr_idx}] == LLT::pointer(0, 32) &&
            Q.MMODescrs[0].MemoryTy.getSizeInBits() <= Q.Types[{value_idx}].getSizeInBits() &&
            Q.MMODescrs[0].Ordering == AtomicOrdering::NotAtomic && ({conditions});
      }}).unsupported();"""
        )
    select = """  switch (MI.getOpcode()) {
  case TargetOpcode::G_INDEXED_LOAD:
  case TargetOpcode::G_INDEXED_SEXTLOAD:
  case TargetOpcode::G_INDEXED_ZEXTLOAD:
  case TargetOpcode::G_INDEXED_STORE: {
    bool Immediate = false;
    Register Offset = MI.getOperand(3).getReg();
    unsigned Opcode = getSeal5GISelPostIncOpcode(STI, MI, Offset, *MRI, Immediate);
    if (!Opcode) return false;
    // The configured ABI has load outputs (value, writeback) and store
    // outputs (writeback), followed by value/base/offset inputs.
    auto Selected = BuildMI(*MI.getParent(), MI, MI.getDebugLoc(), TII.get(Opcode));
    for (unsigned I = 0; I != 3; ++I) Selected.add(MI.getOperand(I));
    if (Immediate)
      Selected.addImm(getIConstantVRegValWithLookThrough(Offset, *MRI)->Value.getSExtValue());
    else
      Selected.add(MI.getOperand(3));
    Selected.cloneMemRefs(MI);
    constrainSelectedInstRegOperands(*Selected, TII, TRI, RBI);
    MI.eraseFromParent();
    return true;
  }
  default: break;
  }
"""
    bank = """  switch (MI.getOpcode()) {
  case TargetOpcode::G_INDEXED_LOAD:
  case TargetOpcode::G_INDEXED_SEXTLOAD:
  case TargetOpcode::G_INDEXED_ZEXTLOAD:
  case TargetOpcode::G_INDEXED_STORE: {
    const auto &MRI = MI.getMF()->getRegInfo();
    SmallVector<const ValueMapping *, 5> Mappings;
    for (const auto &MO : MI.operands()) {
      if (MO.isReg() && MRI.getType(MO.getReg()).getSizeInBits() > 32)
        return getInvalidInstructionMapping();
      Mappings.push_back(MO.isReg() ? &RISCV::ValueMappings[RISCV::GPRB32Idx] : nullptr);
    }
    return getInstructionMapping(DefaultMappingID, 1, getOperandsMapping(Mappings), MI.getNumOperands());
  }
  default: break;
  }
"""
    return dict(gisel_helper=helper, gisel_legal="\n".join(legal) + "\n", gisel_select=select, gisel_bank=bank)


def integrate(root, files, payload, insert):
    prefix = "llvm/lib/Target/RISCV/"
    files[prefix + "seal5/Seal5GISelPostIncrement.inc"] = payload["gisel_helper"]
    specs = [
        ("GISel/RISCVLegalizerInfo.cpp", "RISCVLegalizerInfo::RISCVLegalizerInfo(", "gisel_legal"),
        ("GISel/RISCVRegisterBankInfo.cpp", "RISCVRegisterBankInfo::getInstrMapping(", "gisel_bank"),
        ("GISel/RISCVInstructionSelector.cpp", "RISCVInstructionSelector::select(MachineInstr &MI)", "gisel_select"),
    ]
    for basename, function, key in specs:
        path = prefix + basename
        source = (root / path).read_text()
        if key == "gisel_select":
            source = add_include(source)
        files[path] = insert(source, function, payload[key], key)
    path = prefix + "RISCVISelLowering.cpp"
    source = add_include(files[path])
    definition = """
bool RISCVTargetLowering::isIndexingLegal(MachineInstr &MI, Register Base,
    Register Offset, bool IsPre, MachineRegisterInfo &MRI) const {
  bool Immediate = false;
  return !IsPre && getSeal5GISelPostIncOpcode(Subtarget, MI, Offset, MRI, Immediate);
}
"""
    # Separate marker because this hook adds a new virtual override.
    files[path] = block(source, "indexing_override", definition)
    path = prefix + "RISCVISelLowering.h"
    source = (root / path).read_text()
    declaration = """  bool isIndexingLegal(MachineInstr &MI, Register Base, Register Offset,
                       bool IsPre, MachineRegisterInfo &MRI) const override;
"""
    anchor = "  bool getPostIndexedAddressParts("
    if anchor not in source:
        raise ValueError("Missing post-indexed lowering declaration")
    files[path] = block(source, "indexing_declaration", declaration, anchor)
    path = prefix + "RISCVCombine.td"
    source = (root / path).read_text()
    anchor = "[sub_to_add,"
    if "combine_indexed_load_store" not in source:
        if source.count(anchor) != 1:
            raise ValueError("Unrecognized RISC-V post-legalizer combines")
        source = source.replace(anchor, "[combine_indexed_load_store, sub_to_add,")
    files[path] = source


def add_include(source):
    anchor = "using namespace llvm;"
    if source.count(anchor) != 1:
        raise ValueError("Unrecognized LLVM namespace layout")
    for inc in ("llvm/CodeGen/GlobalISel/Utils.h", "llvm/CodeGen/MachineRegisterInfo.h"):
        line = f'#include "{inc}"'
        if line not in source:
            source = source.replace(anchor, line + "\n" + anchor)
    line = '#include "seal5/Seal5GISelPostIncrement.inc"'
    if line not in source:
        source = source.replace(anchor, anchor + "\n" + line)
    return source


def block(source, tag, content, anchor=None):
    import re

    begin, end = f"// SEAL5_POST_INC_{tag}_BEGIN", f"// SEAL5_POST_INC_{tag}_END"
    text = begin + "\n" + content + end + "\n"
    if begin in source:
        return re.sub(re.escape(begin) + r".*?" + re.escape(end) + "\n", lambda _: text, source, flags=re.S)
    if anchor:
        return source.replace(anchor, text + anchor, 1)
    if "RISCVTargetLowering::isIndexingLegal(" in source:
        raise ValueError("Existing indexing override requires explicit integration")
    return source + "\n" + text
