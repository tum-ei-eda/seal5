# SPDX-License-Identifier: Apache-2.0
"""Canonicalize constant word rotates for patterns derived from optimized IR."""

import re

from seal5.index import NamedPatch

PATHS = {
    "dagisel": "llvm/lib/Target/RISCV/RISCVISelDAGToDAG.cpp",
    "gisel": "llvm/lib/Target/RISCV/RISCVCombine.td",
}
KEY = "seal5_constant_rotate"

DAG = """    case ISD::ROTR: {
      MVT Word = Subtarget->getXLenVT();
      if (!(@ENABLED@) || N->getValueType(0) != Word)
        break;
      auto *Count = dyn_cast<ConstantSDNode>(N->getOperand(1));
      if (!Count)
        break;
      SDLoc DL(N);
      unsigned Left = -Count->getZExtValue() & (Subtarget->getXLen() - 1);
      Result = CurDAG->getNode(ISD::ROTL, DL, Word, N->getOperand(0),
                               CurDAG->getConstant(Left, DL, Word));
      break;
    }
"""

GISEL = """def seal5_rotate_count : GIDefMatchData<"unsigned">;
def seal5_constant_rotate : GICombineRule<
  (defs root:$root, seal5_rotate_count:$left),
  (match (wip_match_opcode G_ROTR, G_ROTL):$root, [{
    MachineInstr &MI = *${root};
    unsigned Width = STI.getXLen();
    if (!(@ENABLED@) || MRI.getType(MI.getOperand(0).getReg()) != LLT::scalar(Width))
      return false;
    auto C = getIConstantVRegValWithLookThrough(MI.getOperand(2).getReg(), MRI);
    if (!C)
      return false;
    uint64_t N = C->Value.getZExtValue();
    bool Right = MI.getOpcode() == TargetOpcode::G_ROTR;
    ${left} = (Right ? -N : N) & (Width - 1);
    return Right || N == 0 || N >= Width;
  }]),
  (apply [{
    MachineInstr &MI = *${root};
    Register Dst = MI.getOperand(0).getReg(), Src = MI.getOperand(1).getReg();
    if (${left} == 0)
      Helper.replaceRegWith(MRI, Dst, Src);
    else {
      auto Amount = B.buildConstant(MRI.getType(Dst), ${left});
      B.buildInstr(TargetOpcode::G_ROTL, {Dst}, {Src, Amount});
    }
    MI.eraseFromParent();
  }])>;
"""


def artifact(selector, conditions):
    template = DAG if selector == "dagisel" else GISEL
    enabled = " || ".join(f"({condition})" for condition in conditions)
    return NamedPatch(PATHS[selector], key=KEY, content=template.replace("@ENABLED@", enabled))


def install(source, content, selector):
    """Update an existing block, or install once at a known LLVM anchor."""
    from .patch import closing, mask_cpp

    begin, end = "// SEAL5_CONSTANT_ROTATE_BEGIN", "// SEAL5_CONSTANT_ROTATE_END"
    block = begin + "\n" + content + end
    if begin in source or end in source:
        if source.count(begin) != 1 or source.count(end) != 1 or source.index(begin) >= source.index(end):
            raise ValueError("Invalid constant rotate markers")
        return source[: source.index(begin)] + block + source[source.index(end) + len(end) :]
    if selector == "dagisel":
        masked = mask_cpp(source)
        name = "RISCVDAGToDAGISel::PreprocessISelDAG()"
        if masked.count(name) != 1:
            raise ValueError("Expected one PreprocessISelDAG function")
        body = masked.index("{", masked.index(name))
        switch = masked.index("switch (N->getOpcode()) {", body, closing(masked, body))
        start = masked.index("{", switch)
        if re.search(r"case\s+ISD::ROTR\s*:", masked[start : closing(masked, start)]):
            raise ValueError("PreprocessISelDAG already handles ROTR")
        pos = start + 1
        return source[:pos] + "\n" + block + source[pos:]

    anchor = r'def\s+RISCVPostLegalizerCombiner\s*:\s*GICombiner<\s*"RISCVPostLegalizerCombinerImpl",\s*\['
    matches = list(re.finditer(anchor, source))
    if len(matches) != 1 or KEY in source:
        raise ValueError("Expected one unmodified RISCVPostLegalizerCombiner")
    start, pos = matches[0].span()
    return source[:start] + block + "\n\n" + source[start:pos] + KEY + ", " + source[pos:]
