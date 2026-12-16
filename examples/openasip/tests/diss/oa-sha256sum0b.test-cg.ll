; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=0 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=1 -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

; Embench nettle-sha256 uses left rotations. Both encodings compute the same result.
declare i32 @llvm.fshl.i32(i32, i32, i32)

define i32 @sha256sum0b(i32 %x) {
; CHECK-LABEL: sha256sum0b:
; CHECK: seal5.oa.sha256sum0{{b?}} a0, a0
; CHECK-NEXT: ret
  %a = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 30)
  %b = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 19)
  %ab = xor i32 %a, %b
  %c = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 10)
  %result = xor i32 %ab, %c
  ret i32 %result
}

; The old shift by 12 does not complement the left shift by 10.
define i32 @not_sha256sum0(i32 %x) {
; CHECK-LABEL: not_sha256sum0:
; CHECK-NOT: seal5.oa.sha256sum0
; CHECK: ret
  %a = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 30)
  %b = call i32 @llvm.fshl.i32(i32 %x, i32 %x, i32 19)
  %ab = xor i32 %a, %b
  %lo = shl i32 %x, 10
  %hi = lshr i32 %x, 12
  %c = or i32 %lo, %hi
  %result = xor i32 %ab, %c
  ret i32 %result
}
