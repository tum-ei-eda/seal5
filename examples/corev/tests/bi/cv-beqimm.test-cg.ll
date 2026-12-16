; Branch-immediate patterns currently support SelectionDAG only.
; RUN: llc -O0 -mtriple=riscv32 -mattr=+m,+xcorevbi -verify-machineinstrs -global-isel=0 %s -o - | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevbi -verify-machineinstrs -global-isel=0 %s -o - | FileCheck %s

define i32 @beqimm(i32 %a) {
; CHECK-LABEL: beqimm:
; CHECK: seal5.cv.beqimm {{[a-z0-9]+}}, 5,
; CHECK: ret
; CHECK: ret
  %condition = icmp eq i32 %a, 5
  br i1 %condition, label %taken, label %other
other:
  ret i32 0
taken:
  ret i32 1
}
