; SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
; RUN: llc -O3 -mtriple=riscv32 -mattr=+xcorevmem -global-isel -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -global-isel -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s --check-prefix=BASE
; BASE-NOT: seal5.cv.
; BASE: ret
; BASE-NOT: seal5.cv.

; Register increments must be available before the memory operation.
; Scaled offsets defined after the access remain separate with LLVM's generic combine.

define ptr @lb_ri_inc(ptr %a, ptr %out) {
; CHECK-LABEL: lb_ri_inc:
; CHECK: seal5.cv.lb {{.*}}, ({{.*}}), 42
  %v1 = load i8, ptr %a
  %v2 = sext i8 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 42
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lb_rr_inc(ptr %a, i32 %b, ptr %out) {
; CHECK-LABEL: lb_rr_inc:
; CHECK: seal5.cv.lb {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %v1 = load i8, ptr %a
  %v2 = sext i8 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 %b
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lbu_ri_inc(ptr %a, ptr %out) {
; CHECK-LABEL: lbu_ri_inc:
; CHECK: seal5.cv.lbu {{.*}}, ({{.*}}), 42
  %v1 = load i8, ptr %a
  %v2 = zext i8 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 42
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lbu_rr_inc(ptr %a, i32 %b, ptr %out) {
; CHECK-LABEL: lbu_rr_inc:
; CHECK: seal5.cv.lbu {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %v1 = load i8, ptr %a
  %v2 = zext i8 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 %b
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lh_ri_inc(ptr %a, ptr %out) {
; CHECK-LABEL: lh_ri_inc:
; CHECK: seal5.cv.lh {{.*}}, ({{.*}}), 84
  %v1 = load i16, ptr %a
  %v2 = sext i16 %v1 to i32
  %v3 = getelementptr i16, ptr %a, i32 42
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lh_rr_inc(ptr %a, i32 %b, ptr %out) {
; CHECK-LABEL: lh_rr_inc:
; CHECK: seal5.cv.lh {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %byteoffset = mul i32 %b, 2
  %v1 = load i16, ptr %a
  %v2 = sext i16 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 %byteoffset
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lhu_ri_inc(ptr %a, ptr %out) {
; CHECK-LABEL: lhu_ri_inc:
; CHECK: seal5.cv.lhu {{.*}}, ({{.*}}), 84
  %v1 = load i16, ptr %a
  %v2 = zext i16 %v1 to i32
  %v3 = getelementptr i16, ptr %a, i32 42
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lhu_rr_inc(ptr %a, i32 %b, ptr %out) {
; CHECK-LABEL: lhu_rr_inc:
; CHECK: seal5.cv.lhu {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %byteoffset = mul i32 %b, 2
  %v1 = load i16, ptr %a
  %v2 = zext i16 %v1 to i32
  %v3 = getelementptr i8, ptr %a, i32 %byteoffset
  store i32 %v2, ptr %out
  ret ptr %v3
}

define ptr @lw_ri_inc(ptr %a, ptr %out) {
; CHECK-LABEL: lw_ri_inc:
; CHECK: seal5.cv.lw {{.*}}, ({{.*}}), 168
  %v1 = load i32, ptr %a
  %v2 = getelementptr i32, ptr %a, i32 42
  store i32 %v1, ptr %out
  ret ptr %v2
}

define ptr @lw_rr_inc(ptr %a, i32 %b, ptr %out) {
; CHECK-LABEL: lw_rr_inc:
; CHECK: seal5.cv.lw {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %byteoffset = mul i32 %b, 4
  %v1 = load i32, ptr %a
  %v2 = getelementptr i8, ptr %a, i32 %byteoffset
  store i32 %v1, ptr %out
  ret ptr %v2
}

define ptr @sb_ri_inc(ptr %a, i8 %b) {
; CHECK-LABEL: sb_ri_inc:
; CHECK: seal5.cv.sb {{.*}}, ({{.*}}), 42
  store i8 %b, ptr %a
  %v1 = getelementptr i8, ptr %a, i32 42
  ret ptr %v1
}

define ptr @sb_rr_inc(ptr %a, i8 %b, i32 %c) {
; CHECK-LABEL: sb_rr_inc:
; CHECK: seal5.cv.sb {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  store i8 %b, ptr %a
  %v1 = getelementptr i8, ptr %a, i32 %c
  ret ptr %v1
}

define ptr @sh_ri_inc(ptr %a, i16 %b) {
; CHECK-LABEL: sh_ri_inc:
; CHECK: seal5.cv.sh {{.*}}, ({{.*}}), 84
  store i16 %b, ptr %a
  %v1 = getelementptr i16, ptr %a, i32 42
  ret ptr %v1
}

define ptr @sh_rr_inc(ptr %a, i16 %b, i32 %c) {
; CHECK-LABEL: sh_rr_inc:
; CHECK: seal5.cv.sh {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %byteoffset = mul i32 %c, 2
  store i16 %b, ptr %a
  %v1 = getelementptr i8, ptr %a, i32 %byteoffset
  ret ptr %v1
}

define ptr @sw_ri_inc(ptr %a, i32 %b) {
; CHECK-LABEL: sw_ri_inc:
; CHECK: seal5.cv.sw {{.*}}, ({{.*}}), 168
  store i32 %b, ptr %a
  %v1 = getelementptr i32, ptr %a, i32 42
  ret ptr %v1
}

define ptr @sw_rr_inc(ptr %a, i32 %b, i32 %c) {
; CHECK-LABEL: sw_rr_inc:
; CHECK: seal5.cv.sw {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  %byteoffset = mul i32 %c, 4
  store i32 %b, ptr %a
  %v1 = getelementptr i8, ptr %a, i32 %byteoffset
  ret ptr %v1
}

; Do not turn pre-indexing into post-indexing.
define ptr @pre_index(ptr %p, i32 %v) {
; CHECK-LABEL: pre_index:
; CHECK-NOT: seal5.cv.
; CHECK: ret
  %next = getelementptr i8, ptr %p, i32 4
  store i32 %v, ptr %next
  ret ptr %next
}

define ptr @volatile_store(ptr %p, i32 %v) {
; CHECK-LABEL: volatile_store:
; CHECK-NOT: seal5.cv.
; CHECK: ret
  store volatile i32 %v, ptr %p
  %next = getelementptr i8, ptr %p, i32 4
  ret ptr %next
}

define ptr @atomic_store(ptr %p, i32 %v) {
; CHECK-LABEL: atomic_store:
; CHECK-NOT: seal5.cv.
; CHECK: ret
  store atomic i32 %v, ptr %p monotonic, align 4
  %next = getelementptr i8, ptr %p, i32 4
  ret ptr %next
}

; The increment depends on the loaded value: it cannot be an input to that load.
define ptr @dependent_offset(ptr %p) {
; CHECK-LABEL: dependent_offset:
; CHECK-NOT: seal5.cv.
; CHECK: ret
  %v = load i32, ptr %p
  %next = getelementptr i8, ptr %p, i32 %v
  ret ptr %next
}

define void @unused_update(ptr %p, i32 %v) {
; CHECK-LABEL: unused_update:
; CHECK-NOT: seal5.cv.
; CHECK: ret
  store i32 %v, ptr %p
  ret void
}

define ptr @negative_boundary(ptr %p, i32 %v) {
; CHECK-LABEL: negative_boundary:
; CHECK: seal5.cv.sw {{.*}}, ({{.*}}), -2048
  store i32 %v, ptr %p
  %next = getelementptr i8, ptr %p, i32 -2048
  ret ptr %next
}

define ptr @positive_boundary(ptr %p, i32 %v) {
; CHECK-LABEL: positive_boundary:
; CHECK: seal5.cv.sw {{.*}}, ({{.*}}), 2047
  store i32 %v, ptr %p
  %next = getelementptr i8, ptr %p, i32 2047
  ret ptr %next
}

define ptr @large_offset(ptr %p, i32 %v) {
; CHECK-LABEL: large_offset:
; CHECK: seal5.cv.sw {{.*}}, ({{.*}}), {{[a-z][a-z0-9]*}}
  store i32 %v, ptr %p
  %next = getelementptr i8, ptr %p, i32 2048
  ret ptr %next
}
