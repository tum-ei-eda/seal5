# SPDX-License-Identifier: Apache-2.0
"""Generate packed construction/insertion from explicit, vendor-neutral contracts."""

import argparse
import difflib
import re
from pathlib import Path

import yaml

from seal5.backends.riscv_legalizer.writer import identifier
from seal5.model_utils import load_model
from seal5.post_increment import insert
from seal5.settings import Seal5Settings


def validate_step(step, lanes, instructions, insertion=False):
    identifier(step.instruction)
    if step.instruction not in instructions:
        raise ValueError(f"Unknown packed-lane instruction: {step.instruction}")
    if not step.operands or len(set(step.operands.values())) != len(step.operands):
        raise ValueError("Packed-lane operands must name distinct destination lanes")
    if any(type(i) is not int or i < 0 or i >= lanes for i in step.operands.values()):
        raise ValueError("Packed-lane position out of range")
    names = list(step.operands) + list(filter(None, [step.preserve, step.index]))
    for name in names:
        identifier(name)
    if len(set(names)) != len(names):
        raise ValueError("Packed-lane operand names must be distinct")
    if insertion:
        if list(step.operands.values()) != [0] or not step.preserve or not step.index:
            raise ValueError("Insertion needs one value operand mapped to 0, preserve and index")
    elif step.index or (len(step.operands) != lanes and not step.preserve):
        raise ValueError("Partial packs must preserve all unwritten lanes; build steps cannot have an index")
    instr = instructions[step.instruction]
    if not re.fullmatch(r"GPR:\$\w+", instr.llvm_outs_str):
        raise ValueError("Packed-lane instructions need exactly one GPR output")
    fields = instr.llvm_ins_str.split(", ")
    inputs = dict(part.split(":$", 1)[::-1] for part in fields)
    if len(inputs) != len(fields) or set(inputs) != set(names):
        raise ValueError(f"{step.instruction}: incompatible packed-lane input operands")
    for name, cls in inputs.items():
        if name == step.index:
            # The full valid lane-index range must be representable, with no
            # relocation or signed-immediate ambiguity.
            if cls != f"seal5_uimm{(lanes - 1).bit_length()}":
                raise ValueError("Insertion requires a matching unsigned lane-index immediate")
        elif cls != "GPR":
            raise ValueError("Packed-lane values must use GPR operands")
    ties = instr.llvm_constraints
    ties = (", ".join(ties) if isinstance(ties, list) else ties).replace(" ", "")
    output = instr.llvm_outs_str.split("$")[1]
    expected = f"${step.preserve}=${output}" if step.preserve else ""
    if ties not in ({expected, f"${output}=${step.preserve}"} if step.preserve else {""}):
        raise ValueError("Packed-lane preservation must be tied to the output")
    for flag in (
        "mayLoad",
        "mayStore",
        "isBranch",
        "isCall",
        "isReturn",
        "isTerminator",
        "Uses",
        "Defs",
        "hasSideEffects",
    ):
        if instr.llvm_attributes.get(flag, 0) not in (0, False, "0", None, [], ""):
            raise ValueError(f"{step.instruction}: pure packed-lane contract conflicts with {flag}")
    return list(inputs)


def collect(settings, instructions=None):
    entries, seen = [], set()
    for name, model in (settings.models or {}).items():
        rules = (model.riscv.packed_lanes or []) if model.riscv else []
        if not rules:
            continue
        obj = load_model(settings.models_dir / (name + ".seal5model")) if instructions is None else None
        for rule in rules:
            if (rule.lanes, rule.lane_width) not in ((4, 8), (2, 16)):
                raise ValueError("Packed lanes require 4x8 or 2x16")
            if not rule.build and not rule.insert:
                raise ValueError("Packed lanes require a build recipe or insertion contract")
            ext = (model.extensions or {}).get(rule.set_name)
            if ext is None:
                raise ValueError("Packed-lane contract requires a declared extension")
            if obj is not None and obj.sets[rule.set_name].xlen != 32:
                raise ValueError("Packed lanes currently require RV32")
            guard = "has" + ext.get_predicate(name=rule.set_name)
            identifier(guard)
            key = guard, rule.lanes
            if key in seen:
                raise ValueError("Duplicate packed-lane shape for extension")
            seen.add(key)
            available = (
                instructions
                if instructions is not None
                else {i.name: i for i in obj.sets[rule.set_name].instructions.values()}
            )
            order = {}
            written = set()
            for step in rule.build or []:
                order[step.instruction] = validate_step(step, rule.lanes, available)
                if written.intersection(step.operands.values()):
                    raise ValueError("Build recipe writes a lane more than once")
                written.update(step.operands.values())
            if rule.build and written != set(range(rule.lanes)):
                raise ValueError("Build recipe must cover every lane")
            if rule.insert:
                order[rule.insert.instruction] = validate_step(rule.insert, rule.lanes, available, insertion=True)
            entries.append((rule, guard, order))
    return entries


def generate(settings, instructions=None):
    entries = collect(settings, instructions)
    if not entries:
        return {}
    dag, gis, names = [], [], set()
    for rule, guard, order in entries:
        n, bits = rule.lanes, rule.lane_width
        condition = f"ST.{guard}()"
        if rule.build:
            d, g = [], []
            for step in rule.build:
                names.add(step.instruction)
                args, gargs = [], []
                for name in order[step.instruction]:
                    if name == step.preserve:
                        args.append("Packed")
                        gargs.append("Packed")
                    else:
                        i = step.operands[name]
                        args.append(f"DAG.getAnyExtOrTrunc(Op.getOperand({i}), DL, MVT::i32)")
                        gargs.append(f"Inputs[{i}]")
                d.append(
                    f"      Packed = SDValue(DAG.getMachineNode(RISCV::{step.instruction}, DL, MVT::i32, "
                    + ", ".join(args)
                    + "), 0);"
                )
                g.append(f"      Packed = Emit(RISCV::{step.instruction}, {{{', '.join(gargs)}}});")
            dag.append(
                f"""  if ({condition} && Op.getOpcode() == ISD::BUILD_VECTOR &&
      Op.getValueType() == MVT::v{n}i{bits}) {{
    // Constant vectors keep LLVM's constant-materialization path.
    bool AllConstants = true;
    for (const SDUse &U : Op->ops())
      AllConstants &= U.get().isUndef() || isa<ConstantSDNode>(U.get());
    bool Reconstructed = false;
    for (const SDUse &U : Op->ops())
      Reconstructed |= U.get().getOpcode() == ISD::EXTRACT_VECTOR_ELT;
    if (!AllConstants && !Reconstructed && !cast<BuildVectorSDNode>(Op)->getSplatValue()) {{
      SDValue Packed = DAG.getUNDEF(MVT::i32);
{chr(10).join(d)}
      return DAG.getBitcast(Op.getValueType(), Packed);
    }}
  }}"""
            )
            gis.append(
                f"""    if ({condition} && MI.getOpcode() == TargetOpcode::G_BUILD_VECTOR &&
        Ty == LLT::fixed_vector({n}, {bits})) {{
      bool AllConstants = true;
      for (unsigned I = 1; I != MI.getNumOperands(); ++I)
        AllConstants &= bool(getIConstantVRegValWithLookThrough(MI.getOperand(I).getReg(), MRI)) ||
                        MRI.getVRegDef(MI.getOperand(I).getReg())->getOpcode() == TargetOpcode::G_IMPLICIT_DEF;
      if (AllConstants) return false;
      bool Splat = true, Reconstructed = false;
      Register First;
      for (unsigned I = 1; I != MI.getNumOperands(); ++I) {{
        Register Src = MI.getOperand(I).getReg();
        auto *Def = MRI.getVRegDef(Src);
        if (Def && Def->getOpcode() == TargetOpcode::G_IMPLICIT_DEF) continue;
        if (!First) First = Src;
        Splat &= Src == First;
        Reconstructed |= Def && (Def->getOpcode() == TargetOpcode::G_EXTRACT_VECTOR_ELT ||
                                 Def->getOpcode() == TargetOpcode::G_UNMERGE_VALUES);
      }}
      if (Splat || Reconstructed) return false;
      SmallVector<Register, {n}> Inputs;
      for (unsigned I = 1; I != MI.getNumOperands(); ++I)
        Inputs.push_back(ToGPR(B.buildAnyExtOrTrunc(WordTy, MI.getOperand(I).getReg()).getReg(0)));
      Register Packed = ToGPR(B.buildUndef(WordTy).getReg(0));
{chr(10).join(g)}
      B.buildBitcast(Dst, B.buildCopy(WordTy, Packed).getReg(0));
      return true;
    }}"""
            )
        if rule.insert:
            step = rule.insert
            names.add(step.instruction)
            args, gargs = [], []
            for name in order[step.instruction]:
                if name == step.preserve:
                    args.append("DAG.getBitcast(MVT::i32, Op.getOperand(0))")
                    gargs.append(".addUse(Original)")
                elif name == step.index:
                    args.append("DAG.getTargetConstant(Index->getZExtValue(), DL, MVT::i32)")
                    gargs.append(".addImm(Index->Value.getZExtValue())")
                else:
                    args.append("DAG.getAnyExtOrTrunc(Op.getOperand(1), DL, MVT::i32)")
                    gargs.append(".addUse(Value)")
            dag.append(
                f"""  if ({condition} && Op.getOpcode() == ISD::INSERT_VECTOR_ELT &&
      Op.getValueType() == MVT::v{n}i{bits}) {{
    auto *Index = dyn_cast<ConstantSDNode>(Op.getOperand(2));
    if (Index && Index->getAPIntValue().ult({n})) {{
      SDValue Packed = SDValue(DAG.getMachineNode(RISCV::{step.instruction}, DL, MVT::i32,
          {', '.join(args)}), 0);
      return DAG.getBitcast(Op.getValueType(), Packed);
    }}
  }}"""
            )
            gis.append(
                f"""    if ({condition} && MI.getOpcode() == TargetOpcode::G_INSERT_VECTOR_ELT &&
        Ty == LLT::fixed_vector({n}, {bits})) {{
      auto Index = getIConstantVRegValWithLookThrough(MI.getOperand(3).getReg(), MRI);
      if (!Index || !Index->Value.ult({n})) return false;
      Register Original = ToGPR(B.buildBitcast(WordTy, MI.getOperand(1).getReg()).getReg(0));
      Register Value = ToGPR(B.buildAnyExtOrTrunc(WordTy, MI.getOperand(2).getReg()).getReg(0));
      Register Packed = NewGPR();
      B.buildInstr(RISCV::{step.instruction}).addDef(Packed){''.join(gargs)};
      B.buildBitcast(Dst, B.buildCopy(WordTy, Packed).getReg(0));
      return true;
    }}"""
            )
    dag_text = (
        """// Generated packed-lane contracts. Unmatched operations retain the existing fallback.
static SDValue lowerSeal5PackedLanes(SDValue Op, SelectionDAG &DAG,
                                    const RISCVSubtarget &ST) {
  if (ST.is64Bit() || !ST.hasGPR32V() || ST.hasVInstructions()) return SDValue();
  SDLoc DL(Op);
"""
        + "\n".join(dag)
        + "\n  return SDValue();\n}\n"
    )
    gis_text = (
        """// Generated packed-lane contracts. Keep register classes off generic values.
#include "RISCVInstrInfo.h"
#include "RISCVRegisterInfo.h"
#include "llvm/CodeGen/GlobalISel/Utils.h"
namespace llvm {
static bool selectSeal5PackedLanes(MachineFunction &MF) {
  const auto &ST = MF.getSubtarget<RISCVSubtarget>();
  if (ST.is64Bit() || !ST.hasGPR32V() || ST.hasVInstructions()) return false;
  MachineRegisterInfo &MRI = MF.getRegInfo();
  const LLT WordTy = LLT::scalar(32);
  auto Try = [&](MachineInstr &MI) {
    if (MI.getOpcode() != TargetOpcode::G_BUILD_VECTOR &&
        MI.getOpcode() != TargetOpcode::G_INSERT_VECTOR_ELT) return false;
    Register Dst = MI.getOperand(0).getReg();
    LLT Ty = MRI.getType(Dst);
    MachineIRBuilder B(MI);
    auto NewGPR = [&]() {
      Register R = MRI.createVirtualRegister(&RISCV::GPRRegClass);
      MRI.setType(R, WordTy);
      return R;
    };
    auto ToGPR = [&](Register Src) {
      Register R = NewGPR();
      B.buildCopy(R, Src);
      return R;
    };
    auto Emit = [&](unsigned Opcode, ArrayRef<Register> Args) {
      Register R = NewGPR();
      auto Inst = B.buildInstr(Opcode).addDef(R);
      for (Register Arg : Args) Inst.addUse(Arg);
      return R;
    };
    (void)Emit;
"""
        + "\n".join(gis)
        + """
    return false;
  };
  bool Changed = false;
  for (auto &MBB : MF)
    for (auto &MI : make_early_inc_range(MBB))
      if (Try(MI)) { MI.eraseFromParent(); Changed = true; }
  if (Changed)
    for (auto &MBB : MF)
      for (auto &MI : MBB)
        switch (MI.getOpcode()) {
"""
        + "\n".join("        case RISCV::" + name + ":" for name in sorted(names))
        + """
          constrainSelectedInstRegOperands(MI, *ST.getInstrInfo(),
                                          *ST.getRegisterInfo(), *ST.getRegBankInfo());
          break;
        default: break;
        }
  return Changed;
}
} // namespace llvm
"""
    )
    actions, tti_insert, tti_build = [], [], []
    for rule, guard, _ in entries:
        vt = f"MVT::v{rule.lanes}i{rule.lane_width}"
        condition = f"ST->{guard}() && !ST->is64Bit() && ST->hasGPR32V() && !ST->hasVInstructions()"
        shape = f"Val == FixedVectorType::get(Type::getIntNTy(Val->getContext(), {rule.lane_width}), {rule.lanes})"
        for opcode, enabled in [("BUILD_VECTOR", rule.build), ("INSERT_VECTOR_ELT", rule.insert)]:
            if enabled:
                actions.append(
                    f"  if (Subtarget.{guard}() && !Subtarget.is64Bit() && "
                    f"Subtarget.hasGPR32V() && !Subtarget.hasVInstructions())\n"
                    f"    setOperationAction(ISD::{opcode}, {vt}, Custom);"
                )
        if rule.insert:
            tti_insert.append(
                f"  if ({condition} && Opcode == Instruction::InsertElement &&\n"
                f"      Index < {rule.lanes} && {shape}) return 1;"
            )
        if rule.build:
            shape = shape.replace("Val", "Ty")
            tti_build.append(
                f"  if ({condition} && Insert && !Extract && ForPoisonSrc &&\n"
                f"      DemandedElts.isAllOnes() && {shape} && VL.size() == {rule.lanes} &&\n"
                "      llvm::all_of(VL, [](const Value *V) {\n"
                "        return !isa<Constant>(V) && !isa<ExtractElementInst>(V); }) &&\n"
                "      llvm::all_of(VL, [&](const Value *V) { return llvm::count(VL, V) == 1; }))\n"
                f"    return {len(rule.build)};"
            )
    return {
        "actions": "\n".join(actions),
        "tti_insert": "\n".join(tti_insert),
        "tti_build": "\n".join(tti_build),
        "dag": dag_text,
        "gisel": gis_text,
        "owners": [
            {
                "set": r.set_name,
                "extension": r.set_name,
                "instructions": [s.instruction for s in r.build or []] + ([r.insert.instruction] if r.insert else []),
            }
            for r, _, _ in entries
        ],
    }


def patched_files(root, payload):
    target = "llvm/lib/Target/RISCV/"
    files = {
        target + "seal5/Seal5PackedLanesDAG.inc": payload["dag"],
        target + "seal5/Seal5PackedLanesGISel.inc": payload["gisel"],
    }
    path = target + "RISCVISelLowering.cpp"
    src = (root / path).read_text()
    anchor = "SDValue RISCVTargetLowering::LowerOperation("
    include = '#include "seal5/Seal5PackedLanesDAG.inc"'
    if include not in src:
        if src.count(anchor) != 1:
            raise ValueError("Unrecognized DAG lowering layout")
        src = src.replace(anchor, include + "\n\n" + anchor, 1)
    src = insert(
        src,
        "RISCVTargetLowering::LowerOperation(",
        "  if (SDValue V = lowerSeal5PackedLanes(Op, DAG, Subtarget)) return V;\n",
        "packed_lanes",
        False,
    )
    src = insert(src, "RISCVTargetLowering::RISCVTargetLowering(", payload["actions"], "packed_lane_actions", True)
    files[path] = src
    path = target + "RISCVTargetTransformInfo.cpp"
    src = (root / path).read_text()
    for function, key in [
        ("RISCVTTIImpl::getVectorInstrCost(", "tti_insert"),
        ("RISCVTTIImpl::getScalarizationOverhead(", "tti_build"),
    ]:
        src = insert(src, function, payload[key], "packed_lanes_" + key, False)
    files[path] = src
    for basename in ("RISCVPreLegalizerCombiner", "RISCVO0PreLegalizerCombiner"):
        path = target + "GISel/" + basename + ".cpp"
        src = (root / path).read_text()
        include = '#include "seal5/Seal5PackedLanesGISel.inc"'
        if include not in src:
            anchor = "#define GET_GICOMBINER_DEPS"
            if src.count(anchor) != 1:
                raise ValueError("Unrecognized GlobalISel includes")
            src = src.replace(anchor, include + "\n" + anchor, 1)
            # Run after generic combines have formed BUILD_VECTOR from insert chains.
            if "return Impl.combineMachineInstrs();" in src:
                src = src.replace(
                    "return Impl.combineMachineInstrs();",
                    "bool Seal5LaneCombined = Impl.combineMachineInstrs();\n"
                    "  bool Seal5LaneChanged = selectSeal5PackedLanes(MF);\n"
                    "  return Seal5LaneCombined || Seal5LaneChanged;",
                )
            elif "return Combined || Seal5Changed;" in src:
                src = src.replace(
                    "return Combined || Seal5Changed;",
                    "bool Seal5LaneChanged = selectSeal5PackedLanes(MF);\n"
                    "  return Combined || Seal5Changed || Seal5LaneChanged;",
                )
            else:
                raise ValueError("Unrecognized GlobalISel combiner return")
            if basename == "RISCVPreLegalizerCombiner":
                if "auto *CSEInfo = &Wrapper.get(TPC.getCSEConfig());" not in src:
                    raise ValueError("Unrecognized GlobalISel CSE initialization")
                src = src.replace(
                    "bool Seal5LaneChanged = selectSeal5PackedLanes(MF);",
                    "bool Seal5LaneChanged = selectSeal5PackedLanes(MF);\n"
                    "  if (Seal5LaneChanged) Wrapper.setComputed(false);",
                )
        files[path] = src
    return files


def materialize(index, root, output):
    payload = yaml.safe_load(Path(index).read_text())["packed_lanes"]
    diffs = []
    for path, text in patched_files(Path(root), payload).items():
        original = Path(root) / path
        diffs.extend(
            difflib.unified_diff(
                original.read_text().splitlines(True) if original.exists() else [],
                text.splitlines(True),
                fromfile="a/" + path if original.exists() else "/dev/null",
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
        path.write_text(yaml.safe_dump({"artifacts": [], "extensions": [], "packed_lanes": payload}))
    elif path.exists():
        path.unlink()


if __name__ == "__main__":
    main()
