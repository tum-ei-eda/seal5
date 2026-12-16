; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=0 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=1 -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m -global-isel=0 -verify-machineinstrs < %s | FileCheck %s --check-prefix=BASE --implicit-check-not=seal5.oa.
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m -global-isel=1 -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s --check-prefix=BASE --implicit-check-not=seal5.oa.

declare i32 @llvm.fshr.i32(i32, i32, i32)

define i32 @rotr32(i32 %x, i32 %n) {
; CHECK-LABEL: rotr32:
; CHECK: seal5.oa.rotr32 a0, a0, a1
; CHECK-NEXT: ret
  %result = call i32 @llvm.fshr.i32(i32 %x, i32 %x, i32 %n)
  ret i32 %result
}

; A constant right rotate by 7 is a left rotate by 25 on RV32.
define i32 @rotr32_const(i32 %x) {
; CHECK-LABEL: rotr32_const:
; CHECK: li [[AMT:[a-z0-9]+]], 25
; CHECK-NEXT: seal5.oa.rotl32 a0, a0, [[AMT]]
; CHECK-NEXT: ret
; BASE-LABEL: rotr32_const:
; BASE: ret
  %result = call i32 @llvm.fshr.i32(i32 %x, i32 %x, i32 7)
  ret i32 %result
}

; Rotating by a whole word is the identity.
define i32 @rotr32_word(i32 %x) {
; CHECK-LABEL: rotr32_word:
; CHECK-NOT: seal5.oa.rot
; CHECK-NOT: sll
; CHECK-NOT: srl
; CHECK: ret
  %result = call i32 @llvm.fshr.i32(i32 %x, i32 %x, i32 32)
  ret i32 %result
}

; A funnel shift of two distinct words cannot be replaced by a rotate.
define i32 @fshr_distinct(i32 %x, i32 %y, i32 %n) {
; CHECK-LABEL: fshr_distinct:
; CHECK-NOT: seal5.oa.rot
; CHECK: ret
  %result = call i32 @llvm.fshr.i32(i32 %x, i32 %y, i32 %n)
  ret i32 %result
}
