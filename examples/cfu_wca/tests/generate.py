# SPDX-License-Identifier: Apache-2.0
"""Build per-instruction LLVM lit tests from the WCA command interface."""

from typing import NamedTuple


class Command(NamedTuple):
    name: str
    funct7: int
    funct3: int
    sources: int

    @property
    def mnemonic(self):
        return "cfu0." + self.name

    @property
    def builtin(self):
        return "__builtin_riscv_xcfuwca_cfu0_" + self.name

    @property
    def intrinsic(self):
        return "@llvm.riscv.xcfuwca.cfu0." + self.name.replace("_", ".")

    @property
    def opcode(self):
        return "CFU0_" + self.name.upper()

    def encode(self, rd, rs1, rs2):
        return (
            (self.funct7 << 25)
            | ((rs2 if self.sources == 2 else 0) << 20)
            | ((rs1 if self.sources else 0) << 15)
            | (self.funct3 << 12)
            | (rd << 7)
            | 0x0B
        )


def commands(multi):
    # Independent reference, including the canonical zero fields for unused inputs.
    yield Command("set_codebook_2b", 0x20, 0, 1)
    yield Command("set_codebook_4b", 0x28, 0, 1)
    yield Command("set_codebook_16b_lo", 0x38, 0, 2)
    yield Command("set_codebook_16b_hi", 0x38, 1, 2)
    for lane in range(4 if multi else 1):
        yield Command(f"push_weights_lane{lane}", 0x10, lane, 2)
        yield Command(f"mac_read_lane{lane}", 0x50, lane, 0)
        yield Command(f"mac_read_no_reset_lane{lane}", 0x54, lane, 0)
        yield Command(f"debug_dump_lane{lane}", 0x52, lane, 1)
    for code, lanes in enumerate(("0", "1", "2", "3", "01", "23", "0123") if multi else ("0",)):
        yield Command(f"alu_mac_lane{lanes}", 0x40, code, 2)
        yield Command(f"alu_rst_lane{lanes}", 0x48, code, 0)


MC = "llvm-mc -triple=riscv32 -mattr=+xcfuwca"
LLC = "llc -mtriple=riscv32 -mattr=+xcfuwca -verify-machineinstrs"
CLANG = "clang --target=riscv32-unknown-elf -march=rv32im_xcfuwca -mabi=ilp32 -O3"
SELECTORS = ("-global-isel=0", "-global-isel=1 -global-isel-abort=1")


def mc_tests(cmd):
    lines = [
        f"# RUN: {MC} -show-encoding %s | FileCheck %s --check-prefix=ENC",
        f"# RUN: {MC} -filetype=obj %s -o %t",
        "# RUN: llvm-objdump -d --mattr=+xcfuwca %t | FileCheck %s --check-prefix=DIS",
        "# RUN: llvm-objdump -d --mattr=-xcfuwca %t | FileCheck %s --check-prefix=OFF",
        "# RUN: not llvm-mc -triple=riscv32 %s 2>&1 | FileCheck %s --check-prefix=NOEXT",
        "# NOEXT: instruction requires the following: 'XCFUWCA'",
    ]
    for regs, names in [((10, 11, 12), ("a0", "a1", "a2")), ((0, 31, 1), ("zero", "t6", "ra"))]:
        word = cmd.encode(*regs)
        asm = cmd.mnemonic + " " + ", ".join(names[: cmd.sources + 1])
        encoding = ",".join(f"0x{byte:02x}" for byte in word.to_bytes(4, "little"))
        lines.extend(
            [
                "",
                asm,
                f"# ENC: {asm}",
                f"# ENC-SAME: encoding: [{encoding}]",
                f"# DIS: {word:08x} {asm}",
                f"# OFF: {word:08x} <unknown>",
            ]
        )
    yield "mc.s", "\n".join(lines)

    operands = ["a0", "a1", "a2"][: cmd.sources + 1]
    invalid = [
        (operands[:-1], "too few operands"),
        (operands + ["a3"], "{{(invalid operand|unexpected extra operand)}}"),
        (operands[:-1] + ["42"], "invalid operand"),
    ]
    lines = [f"# RUN: not {MC} %s 2>&1 | FileCheck %s"]
    # Dropped operands are fixed to zero. An otherwise valid encoding with
    # even one bit set in either reserved register field must not decode.
    for bit in (15, 20)[cmd.sources :]:
        word = cmd.encode(10, 11, 12) | (1 << bit)
        raw = " ".join(f"0x{byte:02x}" for byte in word.to_bytes(4, "little"))
        lines.append(f'# RUN: echo "{raw}" | {MC} -disassemble 2>&1 | FileCheck %s --check-prefix=RESERVED')
    if cmd.sources < 2:
        lines.append("# RESERVED: warning: invalid instruction encoding")
    for args, error in invalid:
        lines.extend(["", (cmd.mnemonic + " " + ", ".join(args)).rstrip(), f"# CHECK: error: {error} for instruction"])
    yield "mc-invalid.s", "\n".join(lines)


def ir_tests(cmd):
    params = ", ".join(f"i32 %a{i}" for i in range(cmd.sources))
    types = ", ".join(["i32"] * cmd.sources)
    call = f"call i32 {cmd.intrinsic}({params})"
    proto = f"declare i32 {cmd.intrinsic}({types})"
    # Two equal calls with unused results must survive both DCE and CSE.
    yield "intrin.ll", f"""; RUN: opt -S -O3 %s | FileCheck %s

{proto}
define void @repeat({params}) {{
; CHECK-LABEL: define void @repeat(
; CHECK-COUNT-2: call i32 {cmd.intrinsic}(
; CHECK: ret void
  {call}
  {call}
  ret void
}}"""
    operands = ", ".join(["a0", "a0", "a1"][: cmd.sources + 1])
    for selector, flags in zip(("sdag", "gisel"), SELECTORS):
        yield f"cg-{selector}.ll", f"""; RUN: {LLC} {flags} %s -o - | FileCheck %s
; RUN: {LLC} {flags} -stop-after=finalize-isel %s -o - | FileCheck %s --check-prefix=MIR

{proto}
define i32 @select_command({params}) {{
; CHECK-LABEL: select_command:
; CHECK: {cmd.mnemonic} {operands}{{{{$}}}}
; MIR: = {cmd.opcode} {{{{.*}}}}implicit-def {{{{(dead )?}}}}$wcastate, implicit $wcastate
  %result = {call}
  ret i32 %result
}}"""

    copies = "".join(f"    %{i}:_(s32) = G_IMPLICIT_DEF\n" for i in range(cmd.sources))
    args = "".join(f", %{i}(s32)" for i in range(cmd.sources))
    legalize = "-verify-machineinstrs -run-pass=legalizer -global-isel-abort=0 %s -o - | FileCheck %s"
    yield "legalizer.mir", f"""# RUN: llc -mtriple=riscv32 -mattr=+xcfuwca {legalize}
# RUN: llc -mtriple=riscv32 -mattr=-xcfuwca {legalize} --check-prefix=REJECT
# RUN: llc -mtriple=riscv64 -mattr=+xcfuwca {legalize} --check-prefix=REJECT
# CHECK: legalized: true
# CHECK: failedISel: false
# CHECK: G_INTRINSIC_W_SIDE_EFFECTS intrinsic({cmd.intrinsic})
# REJECT: failedISel: true
---
name: legalize_command
tracksRegLiveness: true
body: |
  bb.0:
{copies}    %2:_(s32) = G_INTRINSIC_W_SIDE_EFFECTS intrinsic({cmd.intrinsic}){args}
    PseudoRET
..."""


def inline_asm(cmd):
    params = ", ".join(f"unsigned arg{i}" for i in range(cmd.sources)) or "void"
    operands = ", ".join(f"%{i}" for i in range(cmd.sources + 1))
    inputs = ", ".join(f'"r"(arg{i})' for i in range(cmd.sources))
    return f"""// RUN: {CLANG} -c %s -o %t
// RUN: llvm-objdump -d --mattr=+xcfuwca %t | FileCheck %s
// CHECK: {cmd.mnemonic} {', '.join(['a0', 'a0', 'a1'][:cmd.sources+1])}

unsigned emit({params}) {{
  unsigned result;
  __asm__ volatile ("{cmd.mnemonic} {operands}" : "=r"(result){' : ' + inputs if inputs else ''});
  return result;
}}"""


def ordering(multi):
    """Expose scheduling across independent lanes and discarded return values."""
    lines = [
        f"// RUN: {CLANG} -mllvm -verify-machineinstrs -mllvm {flags.replace(' ', ' -mllvm ')} "
        "-S %s -o - | FileCheck %s"
        for flags in SELECTORS
    ]
    lines.extend(["", "int sequence(unsigned a, unsigned b) {", "  // CHECK-LABEL: sequence:"])
    cmds = {c.name: c for c in commands(multi)}
    seq = ["set_codebook_4b", "push_weights_lane0"]
    if multi:
        seq.extend(
            [
                "push_weights_lane1",
                "push_weights_lane2",
                "push_weights_lane3",
                "alu_rst_lane0123",
                "alu_mac_lane01",
                "alu_mac_lane23",
                "alu_mac_lane0123",
            ]
        )
    else:
        seq.extend(["alu_rst_lane0", "alu_mac_lane0"])
    seq.extend(["alu_mac_lane0", "mac_read_no_reset_lane0", "mac_read_lane0", "mac_read_lane0"])
    for idx, name in enumerate(seq):
        cmd = cmds[name]
        args = ", ".join(["a", "b"][: cmd.sources])
        ret = "return " if idx == len(seq) - 1 else ""
        lines.extend(
            ["  // CHECK-NOT: cfu0.", f"  // CHECK: {cmd.mnemonic} {{{{[a-z]}}}}", f"  {ret}{cmd.builtin}({args});"]
        )
    lines.extend(["  // CHECK-NOT: cfu0.", "  // CHECK: ret", "}"])
    return "\n".join(lines)


def generate(directory, multi):
    """Return concrete test paths for Seal5 to copy into the build."""
    directory.mkdir(exist_ok=True, parents=True)
    files = []
    for cmd in commands(multi):
        for kind, body in [*mc_tests(cmd), *ir_tests(cmd), ("inline-asm.c", inline_asm(cmd))]:
            path = directory / f"{cmd.opcode}.test-{kind}"
            path.write_text(body + "\n")
            files.append(path)
    path = directory / "xcfuwca.test-order.c"
    path.write_text(ordering(multi) + "\n")
    return files + [path]
