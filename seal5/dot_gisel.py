# SPDX-License-Identifier: Apache-2.0
"""Generate early GlobalISel selection from explicit packed-dot contracts."""
from seal5.model_utils import load_model


def instruction_map(settings):
    result = {}
    for name, model in (settings.models or {}).items():
        if not model.riscv or not any(
            m.operation == "dot" and "gisel" in m.selectors for m in (model.riscv.operations or [])
        ):
            continue
        obj = load_model(settings.models_dir / (name + ".seal5model"))
        for mapping in model.riscv.operations:
            if mapping.operation != "dot" or "gisel" not in mapping.selectors:
                continue
            instrs = {i.name: i for i in obj.sets[mapping.set_name].instructions.values()}
            for instr_name in filter(None, [mapping.instruction, mapping.accumulating_instruction]):
                if instr_name not in instrs:
                    raise ValueError(f"Missing dot instruction {instr_name} in {mapping.set_name}")
                result[instr_name] = instrs[instr_name]
    return result


def generate(entries, instructions):
    from seal5.dot import validate_instruction

    cases = []
    for m, predicate in entries:
        if "gisel" not in m.selectors:
            continue
        names = [m.instruction] + ([m.accumulating_instruction] if m.accumulating_instruction else [])
        emit = []
        for name in names:
            instr = instructions[name]
            validate_instruction(m, instr)
            operands = dict(zip(m.operands, ["PackedA", "PackedB"]))
            operands[m.accumulator] = "PackedAcc"
            args = "".join(".addUse(" + operands[x.split("$")[1]] + ")" for x in instr.llvm_ins_str.split(", "))
            emit.append(f"B.buildInstr(RISCV::{name}).addDef(Dst){args}")
        if len(emit) == 2:
            emit_code = f"auto Selected = Acc ? {emit[1]} : {emit[0]};"
        else:
            emit_code = f"auto Selected = {emit[0]};"
        ext = ["TargetOpcode::G_SEXT" if s == "signed" else "TargetOpcode::G_ZEXT" for s in m.signedness]
        guard = predicate[0].lower() + predicate[1:]
        cases.append(
            f"""    if (ST.{guard}() && MRI.getType(ProductReg) == LLT::fixed_vector({m.lanes}, 32)) {{
      Register A = Product->getOperand(1).getReg(), C = Product->getOperand(2).getReg();
      for (unsigned Order = 0; Order != 2; ++Order, std::swap(A, C)) {{
        MachineInstr *EA = MRI.getVRegDef(A), *EB = MRI.getVRegDef(C);
        if (!EA || !EB || EA->getOpcode() != {ext[0]} || EB->getOpcode() != {ext[1]})
          continue;
        Register VA = EA->getOperand(1).getReg(), VB = EB->getOperand(1).getReg();
        if (MRI.getType(VA) != LLT::fixed_vector({m.lanes}, {m.lane_width}) ||
            MRI.getType(VB) != LLT::fixed_vector({m.lanes}, {m.lane_width}))
          continue;
        {"if (Acc) continue;" if len(emit) == 1 else ""}
        MachineIRBuilder B(Root);
        // Keep classes off generic values: later combines may replace their defs.
        Register BitsA = B.buildBitcast(LLT::scalar(32), VA).getReg(0);
        Register BitsB = B.buildBitcast(LLT::scalar(32), VB).getReg(0);
        Register PackedA = MRI.createVirtualRegister(&RISCV::GPRRegClass);
        Register PackedB = MRI.createVirtualRegister(&RISCV::GPRRegClass);
        Register PackedAcc;
        // LLVM 22 copy selection also requires LLTs on classed virtual registers.
        MRI.setType(PackedA, LLT::scalar(32));
        MRI.setType(PackedB, LLT::scalar(32));
        B.buildCopy(PackedA, BitsA);
        B.buildCopy(PackedB, BitsB);
        if (Acc) {{
          PackedAcc = MRI.createVirtualRegister(&RISCV::GPRRegClass);
          MRI.setType(PackedAcc, LLT::scalar(32));
          B.buildCopy(PackedAcc, Acc);
        }}
        Register Dst = MRI.createVirtualRegister(&RISCV::GPRRegClass);
        MRI.setType(Dst, LLT::scalar(32));
        {emit_code}
        (void)Selected;
        B.buildCopy(Root.getOperand(0).getReg(), Dst);
        Root.eraseFromParent();
        return true;
      }}
    }}"""
        )
    if not cases:
        return ""
    constrain_cases = "\n".join(
        f"      case RISCV::{name}:"
        for m, _ in entries
        if "gisel" in m.selectors
        for name in filter(None, [m.instruction, m.accumulating_instruction])
    )
    return (
        """// Generated from Seal5 operation contracts. No vendor-specific matching logic.
#include "RISCVInstrInfo.h"
#include "RISCVRegisterInfo.h"
#include "llvm/CodeGen/GlobalISel/Utils.h"

namespace llvm {
static bool selectSeal5Dots(MachineFunction &MF) {
  const auto &ST = MF.getSubtarget<RISCVSubtarget>();
  if (ST.is64Bit() || !ST.hasGPR32V() || ST.hasVInstructions())
    return false;
  MachineRegisterInfo &MRI = MF.getRegInfo();
  auto Try = [&](MachineInstr &Root, MachineInstr &Reduce, Register Acc) {
    if (MRI.getType(Root.getOperand(0).getReg()) != LLT::scalar(32))
      return false;
    if (Acc) {
      MachineInstr *Def = MRI.getVRegDef(Acc);
      if (Def && Def->getOpcode() == TargetOpcode::G_CONSTANT &&
          Def->getOperand(1).getCImm()->isZero())
        return false; // Keep a zero accumulator as a plain dot.
    }
    Register ProductReg = Reduce.getOperand(1).getReg();
    MachineInstr *Product = MRI.getVRegDef(ProductReg);
    if (!Product || Product->getOpcode() != TargetOpcode::G_MUL ||
        !MRI.hasOneNonDBGUse(ProductReg))
      return false;
"""
        + "\n".join(cases)
        + """
    return false;
  };
  bool Changed = false;
  // Visit additions first so the plain dot does not hide accumulation.
  for (auto &MBB : MF)
    for (auto &MI : make_early_inc_range(MBB)) {
      if (MI.getOpcode() != TargetOpcode::G_ADD)
        continue;
      for (unsigned Op = 1; Op <= 2; ++Op) {
        Register R = MI.getOperand(Op).getReg();
        MachineInstr *Reduce = MRI.getVRegDef(R);
        if (Reduce && Reduce->getOpcode() == TargetOpcode::G_VECREDUCE_ADD &&
            MRI.hasOneNonDBGUse(R) && Try(MI, *Reduce, MI.getOperand(3-Op).getReg())) {
          MRI.markUsesInDebugValueAsUndef(R);
          Reduce->eraseFromParent();
          Changed = true;
          break;
        }
      }
    }
  for (auto &MBB : MF)
    for (auto &MI : make_early_inc_range(MBB))
      if (MI.getOpcode() == TargetOpcode::G_VECREDUCE_ADD)
        Changed |= Try(MI, MI, Register());
  return Changed;
}
static void constrainSeal5Dots(MachineFunction &MF) {
  const auto &ST = MF.getSubtarget<RISCVSubtarget>();
  for (auto &MBB : MF)
    for (auto &MI : MBB)
      switch (MI.getOpcode()) {
"""
        + constrain_cases
        + """
        constrainSelectedInstRegOperands(MI, *ST.getInstrInfo(),
                                        *ST.getRegisterInfo(), *ST.getRegBankInfo());
        break;
      default: break;
      }
}
} // namespace llvm
"""
    )
