; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=0 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=1 -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

; Embench nettle-sha256 uses left rotations. Both encodings compute the same result.
declare i32 @llvm.fshl.i32(i32, i32, i32)

define i32 @sha256sig1b(i32 %x) {
; CHECK-LABEL: sha256sig1b:
; CHECK: seal5.oa.sha256sig1{{b?}} a0, a0
; CHECK-NEXT: ret
  %a = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 15)
  %b = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 13)
  %ab = xor i32 %a, %b
  %c = lshr i32 %x, 10
  %result = xor i32 %ab, %c
  ret i32 %result
}
