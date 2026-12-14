; RUN: llc -mtriple=riscv32 -mattr=+d -O0 -global-isel -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

define i32 @low_word(ptr %p) {
; CHECK-LABEL: low_word:
; CHECK: fld [[FP:[a-z]+[0-9]+]],
; CHECK: fmv.x.w a0, [[FP]]
  %x = load volatile i64, ptr %p, align 8
  %r = trunc i64 %x to i32
  ret i32 %r
}
