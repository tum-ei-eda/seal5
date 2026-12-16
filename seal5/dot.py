# SPDX-License-Identifier: Apache-2.0
"""Explicit packed-dot contracts and generated SelectionDAG support.

No instruction name, encoding or vendor predicate is built into this module.
"""

import argparse
import difflib
import re
from pathlib import Path

import yaml

from seal5.backends.riscv_legalizer.patch import closing, mask_cpp
from seal5.backends.riscv_legalizer.writer import identifier
from seal5.settings import Seal5Settings


def validate_dot(mapping):
    if mapping.type != "i32" or (mapping.lanes, mapping.lane_width) not in ((4, 8), (2, 16)):
        raise ValueError("Packed dot currently requires i32 with 4x8 or 2x16 lanes")
    if not mapping.selectors or set(mapping.selectors) - {"dagisel", "gisel"}:
        raise ValueError("Packed dot selectors must be dagisel and/or gisel")
    if not mapping.signedness or len(mapping.signedness) != 2 or set(mapping.signedness) - {"signed", "unsigned"}:
        raise ValueError("dot signedness requires two entries: signed or unsigned")
    if not mapping.operands or len(mapping.operands) != 2 or len(set(mapping.operands)) != 2:
        raise ValueError("dot operands must name two distinct packed GPR inputs")
    for value in [mapping.instruction, mapping.set_name, *mapping.operands]:
        identifier(value)
    if bool(mapping.accumulating_instruction) != bool(mapping.accumulator):
        raise ValueError("Specify both accumulating_instruction and accumulator, or neither")
    if mapping.accumulating_instruction:
        identifier(mapping.accumulating_instruction)
        identifier(mapping.accumulator)
        if mapping.accumulating_instruction == mapping.instruction or mapping.accumulator in mapping.operands:
            raise ValueError("Accumulating dot needs a distinct instruction and accumulator operand")


def signature(mapping):
    return f"{mapping.lanes}X{mapping.lane_width}_" + "".join(s[0].upper() for s in mapping.signedness)


def node_name(mapping):
    return "seal5_dot_" + signature(mapping).lower()


def node_opcode(mapping):
    # Append to the generated enum after existing nodes (ZIP is currently last).
    return "ZZ_SEAL5_DOT_" + signature(mapping)


def validate_instruction(mapping, instr):
    validate_dot(mapping)
    accumulated = instr.name == mapping.accumulating_instruction
    expected = set(mapping.operands + ([mapping.accumulator] if accumulated else []))
    reads = instr.llvm_ins_str.split(", ")
    if set(reads) != {f"GPR:${name}" for name in expected} or len(reads) != len(expected):
        raise ValueError(f"{instr.name}: dot inputs must be exactly the configured GPR operands")
    if len(instr.llvm_writes) != 1 or not re.fullmatch(r"GPR:\$\w+", instr.llvm_outs_str):
        raise ValueError(f"{instr.name}: dot requires one GPR output")
    ties = instr.llvm_constraints
    constraints = (", ".join(ties) if isinstance(ties, list) else ties).replace(" ", "")
    if constraints:
        output = instr.llvm_outs_str.split("$", 1)[1]
        if not accumulated or constraints not in (
            f"${mapping.accumulator}=${output}",
            f"${output}=${mapping.accumulator}",
        ):
            raise ValueError(f"{instr.name}: unsupported dot operand ties")
    for flag in ("mayLoad", "mayStore", "isBranch", "isCall", "isReturn", "isTerminator", "Uses", "Defs"):
        if instr.llvm_attributes.get(flag, 0) not in (0, False, "0", None, [], ""):
            raise ValueError(f"{instr.name}: pure dot conflicts with {flag}")


def instruction_pattern(mapping, instr):
    if "dagisel" not in mapping.selectors:
        return ""
    accumulated = instr.name == mapping.accumulating_instruction
    a, b = [f"GPR:${name}" for name in mapping.operands]
    dot = f"({node_name(mapping)}{'_oneuse' if accumulated else ''} {a}, {b})"
    expr = f"(add GPR:${mapping.accumulator}, {dot})" if accumulated else dot
    return f"def : Pat<(i32 {expr}), ({instr.name} {instr.llvm_ins_str})> {{ bit GISelShouldIgnore = 1; }}"


def collect(settings):
    entries = []
    used = set()
    for model in (settings.models or {}).values():
        for mapping in (model.riscv.operations or []) if model.riscv else []:
            if mapping.operation != "dot":
                continue
            validate_dot(mapping)
            ext = (model.extensions or {}).get(mapping.set_name)
            if ext is None:
                raise ValueError(f"Dot mapping requires declared extension {mapping.set_name}")
            for name in filter(None, [mapping.instruction, mapping.accumulating_instruction]):
                if name in used:
                    raise ValueError(f"Multiple dot mappings for instruction {name}")
                used.add(name)
            entries.append((mapping, "Has" + ext.get_predicate(name=mapping.set_name)))
    return entries


def generate(settings, instructions=None):
    entries = collect(settings)
    nodes = []
    cases = []
    seen = set()
    for mapping, predicate in entries:
        name, opcode = node_name(mapping), node_opcode(mapping)
        if name not in seen:
            properties = "[SDNPCommutative]" if mapping.signedness[0] == mapping.signedness[1] else "[]"
            nodes.append(
                f"""def {name} : SDNode<"RISCVISD::{opcode}",
  SDTypeProfile<1, 2, [SDTCisVT<0, i32>, SDTCisSameAs<0, 1>, SDTCisSameAs<0, 2>]>, {properties}>;
def {name}_oneuse : PatFrag<(ops node:$lhs, node:$rhs),
  ({name} node:$lhs, node:$rhs), [{{ return N->hasOneUse(); }}]>;
"""
            )
            seen.add(name)
        if "dagisel" not in mapping.selectors:
            continue
        exts = ["ISD::SIGN_EXTEND" if sign == "signed" else "ISD::ZERO_EXTEND" for sign in mapping.signedness]
        lanes, width = mapping.lanes, mapping.lane_width
        condition = f"Subtarget.{predicate[0].lower() + predicate[1:]}()"
        cases.append(
            f"""    if ({condition} && Product.getValueType() == MVT::v{lanes}i32) {{
      SDValue A = Product.getOperand(0), B = Product.getOperand(1);
      // Multiplication is commutative even for a mixed signedness contract.
      for (unsigned Order = 0; Order != 2; ++Order) {{
        if (A.getOpcode() == {exts[0]} && B.getOpcode() == {exts[1]} &&
            A.getOperand(0).getValueType() == MVT::v{lanes}i{width} &&
            B.getOperand(0).getValueType() == MVT::v{lanes}i{width}) {{
          SelectionDAG &DAG = DCI.DAG;
          SDLoc DL(N);
          return DAG.getNode(RISCVISD::{opcode}, DL, MVT::i32,
                             DAG.getBitcast(MVT::i32, A.getOperand(0)),
                             DAG.getBitcast(MVT::i32, B.getOperand(0)));
        }}
        std::swap(A, B);
      }}
    }}"""
        )
    if not entries:
        return {}
    combine = (
        """  // Generated semantic dot recognition; keep ADD visible to TableGen.
  if (N->getOpcode() == ISD::VECREDUCE_ADD && DCI.isBeforeLegalize() &&
      N->getValueType(0) == MVT::i32 && !Subtarget.is64Bit() &&
      Subtarget.hasGPR32V() && !Subtarget.hasVInstructions()) {
    SDValue Product = N->getOperand(0);
    if (Product.getOpcode() == ISD::MUL && Product.hasOneUse()) {
"""
        + "\n".join(cases)
        + """
    }
  }
"""
    )
    from seal5.dot_gisel import generate as generate_gisel, instruction_map

    gisel_entries = [(m, p) for m, p in entries if "gisel" in m.selectors]
    gisel = generate_gisel(gisel_entries, instructions if instructions is not None else instruction_map(settings))
    from seal5.dot_tti import generate as generate_tti

    return {
        "tti": generate_tti(entries),
        "gisel": gisel,
        "nodes": "\n".join(nodes),
        "combine": combine,
        "constructor": "  setTargetDAGCombine(ISD::VECREDUCE_ADD);\n",
    }


def insert_body(source, function, content, at_end=False):
    """Use braces, not line numbers, to locate the selected LLVM function."""
    masked = mask_cpp(source)
    if masked.count(function) != 1:
        raise ValueError(f"Expected exactly one {function}; LLVM source preserved")
    start = masked.index("{", masked.index(function))
    pos = closing(masked, start) if at_end else start + 1
    tag = "constructor" if at_end else "combine"
    begin, end = f"// SEAL5_DOT_{tag}_BEGIN", f"// SEAL5_DOT_{tag}_END"
    if begin in source:
        pattern = re.escape(begin) + r".*?" + re.escape(end)
        return re.sub(pattern, lambda _: begin + "\n" + content + end, source, flags=re.S)
    return source[:pos] + "\n" + begin + "\n" + content + end + "\n" + source[pos:]


def patched_files(root, payload):
    target = "llvm/lib/Target/RISCV/"
    header = root / (target + "RISCVSelectionDAGInfo.h")
    if not header.exists() or "GET_SDNODE_ENUM" not in header.read_text():
        raise ValueError("Semantic dot support requires LLVM's generated RISC-V SDNode enum (modern LLVM 22/23)")
    cpp_path = target + "RISCVISelLowering.cpp"
    cpp = (root / cpp_path).read_text()
    cpp = insert_body(cpp, "RISCVTargetLowering::RISCVTargetLowering(", payload["constructor"], at_end=True)
    cpp = insert_body(cpp, "RISCVTargetLowering::PerformDAGCombine(", payload["combine"])
    td_path = target + "RISCVInstrInfo.td"
    td = (root / td_path).read_text()
    include = 'include "seal5/Seal5DotNodes.td"'
    if include not in td:
        # Definitions must precede the generated per-instruction patterns.
        pos = td.index("// RISCVInstrInfo.td - riscv_instr_info_includes - INSERTION_START")
        td = td[:pos] + include + "\n" + td[pos:]
    files = {cpp_path: cpp, td_path: td, target + "seal5/Seal5DotNodes.td": payload["nodes"]}
    if payload.get("gisel"):
        files[target + "seal5/Seal5DotGISel.inc"] = payload["gisel"]
        for basename in ("RISCVPreLegalizerCombiner", "RISCVO0PreLegalizerCombiner"):
            path = target + "GISel/" + basename + ".cpp"
            src = (root / path).read_text()
            include = '#include "seal5/Seal5DotGISel.inc"'
            if include not in src:
                src = src.replace("#define GET_GICOMBINER_DEPS", include + "\n\n#define GET_GICOMBINER_DEPS", 1)
                anchor = "  if (MF.getProperties().hasFailedISel())\n    return false;"
                if src.count(anchor) != 1 or src.count("return Impl.combineMachineInstrs();") != 1:
                    raise ValueError("Unrecognized GlobalISel combiner layout")
                src = src.replace(anchor, anchor + "\n  bool Seal5Changed = selectSeal5Dots(MF);")
                src = src.replace(
                    "return Impl.combineMachineInstrs();",
                    "bool Combined = Impl.combineMachineInstrs();\n  constrainSeal5Dots(MF);\n"
                    "  return Combined || Seal5Changed;",
                )
                cse_anchor = "  auto *CSEInfo = &Wrapper.get(TPC.getCSEConfig());"
                if basename == "RISCVPreLegalizerCombiner":
                    if cse_anchor not in src:
                        raise ValueError("Unrecognized GlobalISel CSE initialization")
                    src = src.replace(cse_anchor, "  if (Seal5Changed) Wrapper.setComputed(false);\n" + cse_anchor)
                    src = src.replace(
                        "  constrainSeal5Dots(MF);",
                        "  constrainSeal5Dots(MF);\n  if (Seal5Changed) Wrapper.setComputed(false);",
                    )
            files[path] = src
        path = target + "GISel/RISCVLegalizerInfo.cpp"
        src = (root / path).read_text()
        marker = "// SEAL5_DOT_REDUCTION_FALLBACK"
        if marker not in src:
            if re.search(r"getActionDefinitionsBuilder\([^)]*\bG_VECREDUCE_ADD\b", src):
                raise ValueError("Existing reduction rules require explicit reconciliation")
            src = insert_body(
                src,
                "RISCVLegalizerInfo::RISCVLegalizerInfo(",
                marker + "\n  getActionDefinitionsBuilder(TargetOpcode::G_VECREDUCE_ADD)\n"
                "      .scalarizeIf([](const LegalityQuery &Q) {\n"
                "        return Q.Types[1].isFixedVector() &&\n"
                "               Q.Types[0] == Q.Types[1].getElementType();\n"
                "      }, 1).lower();\n",
            )
        files[path] = src
    from seal5.dot_tti import patched_files as tti_files

    files.update(tti_files(root, payload.get("tti", [])))
    return files


def materialize(index, root, output):
    payload = yaml.safe_load(Path(index).read_text())["dot"]
    diffs = []
    for path, updated in patched_files(root, payload).items():
        file = root / path
        original = file.read_text() if file.exists() else ""
        diffs.extend(
            difflib.unified_diff(
                original.splitlines(True),
                updated.splitlines(True),
                fromfile="a/" + path if file.exists() else "/dev/null",
                tofile="b/" + path,
            )
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(diffs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yaml", required=True)
    parser.add_argument("--index", required=True)
    args = parser.parse_args()
    payload = generate(Seal5Settings.from_yaml_file(args.yaml))
    path = Path(args.index)
    if payload:
        path.write_text(yaml.safe_dump({"artifacts": [], "extensions": [], "dot": payload}))
    elif path.exists():
        path.unlink()


if __name__ == "__main__":
    main()
