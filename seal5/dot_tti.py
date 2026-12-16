# SPDX-License-Identifier: Apache-2.0
"""Generate opt-in packed-dot vectorization policy from semantic contracts."""

import re

from seal5.backends.riscv_legalizer.patch import mask_cpp


def generate(entries):
    """Keep TTI selector-independent: only contracts supported by both qualify."""
    result = []
    for mapping, predicate in entries:
        if not mapping.vectorize:
            continue
        if set(mapping.selectors) != {"dagisel", "gisel"}:
            raise ValueError("dot vectorize requires both dagisel and gisel mappings")
        if mapping.signedness[0] != mapping.signedness[1]:
            raise ValueError("dot vectorize currently requires matching operand signedness")
        result.append(
            dict(
                guard=predicate[0].lower() + predicate[1:],
                lanes=mapping.lanes,
                width=mapping.lane_width,
                unsigned=mapping.signedness[0] == "unsigned",
            )
        )
    return result


def block(source, tag, content, position):
    begin, end = f"// SEAL5_DOT_TTI_{tag}_BEGIN", f"// SEAL5_DOT_TTI_{tag}_END"
    text = begin + "\n" + content + "\n" + end
    if begin in source:
        return re.sub(re.escape(begin) + r".*?" + re.escape(end), lambda _: text, source, flags=re.S)
    return source[:position] + text + "\n" + source[position:]


def patched_files(root, entries):
    if not entries:
        return {}
    target = "llvm/lib/Target/RISCV/"
    hp = target + "RISCVTargetTransformInfo.h"
    cp = target + "RISCVTargetTransformInfo.cpp"
    h, cpp = (root / hp).read_text(), (root / cp).read_text()
    basic = (root / "llvm/include/llvm/CodeGen/BasicTTIImpl.h").read_text()
    signature = re.search(r"getMulAccReductionCost\((.*?)\) const", basic, re.S)
    if not signature:
        raise ValueError("Unrecognized LLVM multiply-accumulate reduction cost API")
    has_opcode = "RedOpcode" in signature[1]
    opcode_arg = "unsigned RedOpcode, " if has_opcode else ""
    opcode_forward = "RedOpcode, " if has_opcode else ""
    opcode_check = "RedOpcode == Instruction::Add && " if has_opcode else ""
    declarations = f"""  bool hasSeal5DotVectorization() const;
  bool isSeal5DotReduction(const RecurrenceDescriptor &Rdx, ElementCount VF) const;
  bool preferInLoopReduction(RecurKind Kind, Type *Ty) const override;
  InstructionCost getMulAccReductionCost(bool IsUnsigned, {opcode_arg}Type *ResTy,
      VectorType *Ty, TTI::TargetCostKind CostKind) const override;"""
    if "// SEAL5_DOT_TTI_DECL_BEGIN" not in h and re.search(
        r"\b(?:preferInLoopReduction|getMulAccReductionCost)\s*\(", h
    ):
        raise ValueError("Existing reduction policy requires explicit reconciliation")
    h = block(h, "DECL", declarations, h.index("public:") + len("public:\n"))
    function = "isLegalToVectorizeReduction("
    masked = mask_cpp(h)
    if masked.count(function) != 1:
        raise ValueError("Unrecognized LLVM reduction legality hook")
    pos = masked.index("{", masked.index(function)) + 1
    h = block(
        h,
        "LEGAL",
        """
    // The placement hook has no descriptor. Restrict its i32 ADD preference
    // to supported single-word dot recurrences at their exact vector width.
    if (!VF.isScalable() && !VF.isScalar() && hasSeal5DotVectorization() &&
        RdxDesc.getRecurrenceKind() == RecurKind::Add &&
        RdxDesc.getRecurrenceType()->isIntegerTy(32))
      return isSeal5DotReduction(RdxDesc, VF);
""",
        pos,
    )
    guards = " || ".join(dict.fromkeys(f"ST->{e['guard']}()" for e in entries))
    match_cases, cost_cases = [], []
    for e in entries:
        ext = "ZExt" if e["unsigned"] else "SExt"
        match_cases.append(
            f"""    if (ST->{e['guard']}() && VF == ElementCount::getFixed({e['lanes']}) &&
        A->getOpcode() == Instruction::{ext} && B->getOpcode() == Instruction::{ext} &&
        A->getSrcTy()->isIntegerTy({e['width']}) && B->getSrcTy() == A->getSrcTy())
      return true;"""
        )
        cost_cases.append(
            f"""    if (ST->{e['guard']}() && IsUnsigned == {str(e['unsigned']).lower()} &&
        Ty->getElementType()->isIntegerTy({e['width']}) &&
        Ty->getElementCount() == ElementCount::getFixed({e['lanes']}))
      return 2; // Conservative instruction count: dot plus scalar accumulation."""
        )
    generated = """// Generated from opt-in Seal5 packed-dot contracts.
#include "llvm/Analysis/IVDescriptors.h"
#include "llvm/IR/Instructions.h"

namespace llvm {
bool RISCVTTIImpl::hasSeal5DotVectorization() const {
  return ST->hasGPR32V() && !ST->is64Bit() && !ST->hasVInstructions() &&
         (GUARDS);
}
bool RISCVTTIImpl::preferInLoopReduction(RecurKind Kind, Type *Ty) const {
  if (hasSeal5DotVectorization() && Kind == RecurKind::Add && Ty->isIntegerTy(32))
    return true;
  return BaseT::preferInLoopReduction(Kind, Ty);
}
bool RISCVTTIImpl::isSeal5DotReduction(const RecurrenceDescriptor &Rdx,
                                      ElementCount VF) const {
  if (Rdx.getRecurrenceKind() != RecurKind::Add ||
      !Rdx.getRecurrenceType()->isIntegerTy(32))
    return false;
  const auto *Add = dyn_cast_or_null<BinaryOperator>(Rdx.getLoopExitInstr());
  if (!Add || Add->getOpcode() != Instruction::Add)
    return false;
  for (unsigned I : {0u, 1u}) {
    const auto *Phi = dyn_cast<PHINode>(Add->getOperand(I));
    if (!Phi || !llvm::is_contained(Phi->incoming_values(), Add))
      continue;
    const auto *Mul = dyn_cast<BinaryOperator>(Add->getOperand(1 - I));
    if (!Mul || Mul->getOpcode() != Instruction::Mul || !Mul->hasOneUse())
      continue;
    const auto *A = dyn_cast<CastInst>(Mul->getOperand(0));
    const auto *B = dyn_cast<CastInst>(Mul->getOperand(1));
    if (!A || !B || !A->getDestTy()->isIntegerTy(32) ||
        !B->getDestTy()->isIntegerTy(32))
      continue;
MATCH_CASES
  }
  return false;
}
InstructionCost RISCVTTIImpl::getMulAccReductionCost(
    bool IsUnsigned, OPCODE_ARGType *ResTy, VectorType *Ty,
    TTI::TargetCostKind CostKind) const {
  if (hasSeal5DotVectorization() && OPCODE_CHECKResTy->isIntegerTy(32)) {
COST_CASES
  }
  return BaseT::getMulAccReductionCost(IsUnsigned, OPCODE_FORWARDResTy, Ty, CostKind);
}
} // namespace llvm
"""
    for key, value in {
        "GUARDS": guards,
        "MATCH_CASES": "\n".join(match_cases),
        "COST_CASES": "\n".join(cost_cases),
        "OPCODE_ARG": opcode_arg,
        "OPCODE_CHECK": opcode_check,
        "OPCODE_FORWARD": opcode_forward,
    }.items():
        generated = generated.replace(key, value)
    cpp = block(cpp, "IMPL", '#include "seal5/Seal5DotTTI.inc"', len(cpp))
    vp = "llvm/lib/Transforms/Vectorize/LoopVectorize.cpp"
    source = (root / vp).read_text()
    # LLVM 23 renamed the builder and removed the legacy cost-model helper.
    functions = [
        "LoopVectorizationPlanner::tryToBuildVPlanWithVPRecipes(",
        "LoopVectorizationPlanner::tryToBuildVPlan(",
    ]
    masked = mask_cpp(source)
    found = [f for f in functions if masked.count(f) == 1]
    if not found:
        raise ValueError("Unrecognized LLVM VPlan builder; cannot enforce reduction legality")
    pos = masked.index("{", masked.index(found[0])) + 1
    # Do not change scalable-vector policies, which may have nonmonotone VF legality.
    source = block(
        source,
        "VPLAN",
        """
  // Keep fixed-width candidates consistent with descriptor-aware TTI legality.
  if (!getDecisionAndClampRange(
          [this](ElementCount VF) {
            return VF.isScalar() || VF.isScalable() ||
                   llvm::all_of(Legal->getReductionVars(), [&](const auto &R) {
                     return TTI.isLegalToVectorizeReduction(R.second, VF);
                   });
          }, Range))
    return nullptr;
""",
        pos,
    )
    return {hp: h, cp: cpp, target + "seal5/Seal5DotTTI.inc": generated, vp: source}
