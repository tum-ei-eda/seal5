; RUN: opt -passes=instcombine %s | llc -O3 -mtriple=riscv32 -mattr=+m,+xopenasipdiss -global-isel=1 -global-isel-abort=1 -verify-machineinstrs | FileCheck %s

define i32 @aes283xorb(i32 %x) {
; CHECK-LABEL: aes283xorb:
; CHECK: seal5.oa.aes283xorb a0, a0
; CHECK-NEXT: ret
  %high = lshr i32 %x, 8
  %reduce = icmp eq i32 %high, 1
  %doubled = shl i32 %x, 1
  %reduced = xor i32 %doubled, 283
  %result = select i1 %reduce, i32 %reduced, i32 %doubled
  ret i32 %result
}
