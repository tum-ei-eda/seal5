; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=0 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=1 -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

; Embench nettle-sha256 uses left rotations. Both encodings compute the same result.
declare i32 @llvm.fshl.i32(i32, i32, i32)

define i32 @sha256sum1b(i32 %x) {
; CHECK-LABEL: sha256sum1b:
; CHECK: seal5.oa.sha256sum1{{b?}} a0, a0
; CHECK-NEXT: ret
  %a = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 26)
  %b = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 21)
  %ab = xor i32 %a, %b
  %c = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 7)
  %result = xor i32 %ab, %c
  ret i32 %result
}
