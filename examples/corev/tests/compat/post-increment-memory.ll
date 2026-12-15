; SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
; Adapted from LLVM CodeGen/RISCV/xcvmem.ll.
; RUN: llc -O3 -mtriple=riscv32 -mattr=+xcorevmem -verify-machineinstrs < %s | FileCheck %s -DPFX=seal5.
; RUN: llc -O3 -mtriple=riscv32 -mattr=+xcvmem -verify-machineinstrs < %s | FileCheck %s -DPFX=""
; RUN: llc -O3 -mtriple=riscv32 -verify-machineinstrs < %s | FileCheck %s --check-prefix=BASE
; RUN: llc -O3 -mtriple=riscv64 -mattr=+xcorevmem -verify-machineinstrs < %s | FileCheck %s --check-prefix=BASE
; BASE-NOT: cv.
; BASE: ret
; BASE-NOT: cv.

define <2 x i32> @lb_ri_inc(ptr %a) {
; CHECK-LABEL: lb_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lb a1, (a0), 42
; CHECK-NEXT:    ret
  %1 = load i8, ptr %a
  %2 = sext i8 %1 to i32
  %3 = getelementptr i8, ptr %a, i32 42
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lb_rr_inc(ptr %a, i32 %b) {
; CHECK-LABEL: lb_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lb a1, (a0), a1
; CHECK-NEXT:    ret
  %1 = load i8, ptr %a
  %2 = sext i8 %1 to i32
  %3 = getelementptr i8, ptr %a, i32 %b
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lbu_ri_inc(ptr %a) {
; CHECK-LABEL: lbu_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lbu a1, (a0), 42
; CHECK-NEXT:    ret
  %1 = load i8, ptr %a
  %2 = zext i8 %1 to i32
  %3 = getelementptr i8, ptr %a, i32 42
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lbu_rr_inc(ptr %a, i32 %b) {
; CHECK-LABEL: lbu_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lbu a1, (a0), a1
; CHECK-NEXT:    ret
  %1 = load i8, ptr %a
  %2 = zext i8 %1 to i32
  %3 = getelementptr i8, ptr %a, i32 %b
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lh_ri_inc(ptr %a) {
; CHECK-LABEL: lh_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lh a1, (a0), 84
; CHECK-NEXT:    ret
  %1 = load i16, ptr %a
  %2 = sext i16 %1 to i32
  %3 = getelementptr i16, ptr %a, i32 42
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lh_rr_inc(ptr %a, i32 %b) {
; CHECK-LABEL: lh_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    slli a1, a1, 1
; CHECK-NEXT:    [[PFX]]cv.lh a1, (a0), a1
; CHECK-NEXT:    ret
  %1 = load i16, ptr %a
  %2 = sext i16 %1 to i32
  %3 = getelementptr i16, ptr %a, i32 %b
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lhu_ri_inc(ptr %a) {
; CHECK-LABEL: lhu_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lhu a1, (a0), 84
; CHECK-NEXT:    ret
  %1 = load i16, ptr %a
  %2 = zext i16 %1 to i32
  %3 = getelementptr i16, ptr %a, i32 42
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lhu_rr_inc(ptr %a, i32 %b) {
; CHECK-LABEL: lhu_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    slli a1, a1, 1
; CHECK-NEXT:    [[PFX]]cv.lhu a1, (a0), a1
; CHECK-NEXT:    ret
  %1 = load i16, ptr %a
  %2 = zext i16 %1 to i32
  %3 = getelementptr i16, ptr %a, i32 %b
  %4 = ptrtoint ptr %3 to i32
  %5 = insertelement <2 x i32> poison, i32 %4, i32 0
  %6 = insertelement <2 x i32> %5, i32 %2, i32 1
  ret <2 x i32> %6
}

define <2 x i32> @lw_ri_inc(ptr %a) {
; CHECK-LABEL: lw_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.lw a1, (a0), 168
; CHECK-NEXT:    ret
  %1 = load i32, ptr %a
  %2 = getelementptr i32, ptr %a, i32 42
  %3 = ptrtoint ptr %2 to i32
  %4 = insertelement <2 x i32> poison, i32 %3, i32 0
  %5 = insertelement <2 x i32> %4, i32 %1, i32 1
  ret <2 x i32> %5
}

define <2 x i32> @lw_rr_inc(ptr %a, i32 %b) {
; CHECK-LABEL: lw_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    slli a1, a1, 2
; CHECK-NEXT:    [[PFX]]cv.lw a1, (a0), a1
; CHECK-NEXT:    ret
  %1 = load i32, ptr %a
  %2 = getelementptr i32, ptr %a, i32 %b
  %3 = ptrtoint ptr %2 to i32
  %4 = insertelement <2 x i32> poison, i32 %3, i32 0
  %5 = insertelement <2 x i32> %4, i32 %1, i32 1
  ret <2 x i32> %5
}

define ptr @sb_ri_inc(ptr %a, i8 %b) {
; CHECK-LABEL: sb_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.sb a1, (a0), 42
; CHECK-NEXT:    ret
  store i8 %b, ptr %a
  %1 = getelementptr i8, ptr %a, i32 42
  ret ptr %1
}

define ptr @sb_rr_inc(ptr %a, i8 %b, i32 %c) {
; CHECK-LABEL: sb_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.sb a1, (a0), a2
; CHECK-NEXT:    ret
  store i8 %b, ptr %a
  %1 = getelementptr i8, ptr %a, i32 %c
  ret ptr %1
}

define ptr @sh_ri_inc(ptr %a, i16 %b) {
; CHECK-LABEL: sh_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.sh a1, (a0), 84
; CHECK-NEXT:    ret
  store i16 %b, ptr %a
  %1 = getelementptr i16, ptr %a, i32 42
  ret ptr %1
}

define ptr @sh_rr_inc(ptr %a, i16 %b, i32 %c) {
; CHECK-LABEL: sh_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    slli a2, a2, 1
; CHECK-NEXT:    [[PFX]]cv.sh a1, (a0), a2
; CHECK-NEXT:    ret
  store i16 %b, ptr %a
  %1 = getelementptr i16, ptr %a, i32 %c
  ret ptr %1
}

define ptr @sw_ri_inc(ptr %a, i32 %b) {
; CHECK-LABEL: sw_ri_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    [[PFX]]cv.sw a1, (a0), 168
; CHECK-NEXT:    ret
  store i32 %b, ptr %a
  %1 = getelementptr i32, ptr %a, i32 42
  ret ptr %1
}

define ptr @sw_rr_inc(ptr %a, i32 %b, i32 %c) {
; CHECK-LABEL: sw_rr_inc:
; CHECK:       # %bb.0:
; CHECK-NEXT:    slli a2, a2, 2
; CHECK-NEXT:    [[PFX]]cv.sw a1, (a0), a2
; CHECK-NEXT:    ret
  store i32 %b, ptr %a
  %1 = getelementptr i32, ptr %a, i32 %c
  ret ptr %1
}
