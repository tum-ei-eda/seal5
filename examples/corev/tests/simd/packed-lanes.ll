; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O0 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o /dev/null
; RUN: opt -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -passes='print<cost-model>' -disable-output %s 2>&1 | FileCheck %s --check-prefix=COST
; RUN: llc -mtriple=riscv32 -mattr=+m -O3 -verify-machineinstrs %s -o - | FileCheck %s --check-prefix=OFF
; OFF-NOT: seal5.cv.
; Packed-lane recipes use the low bits of each scalar, in LLVM lane order.
; CHECK-LABEL: build4:
; CHECK: packlo.b a0, a1, a0
; CHECK: packhi.b a0, a3, a2
; CHECK: ret
define i32 @build4(i8 %a0, i8 %a1, i8 %a2, i8 %a3) {
 %v0 = insertelement <4 x i8> poison, i8 %a0, i32 0
 %v1 = insertelement <4 x i8> %v0, i8 %a1, i32 1
 %v2 = insertelement <4 x i8> %v1, i8 %a2, i32 2
 %v3 = insertelement <4 x i8> %v2, i8 %a3, i32 3
 %r = bitcast <4 x i8> %v3 to i32
 ret i32 %r
}
; CHECK-LABEL: insert4_0:
; CHECK: insert.b a0, a1, 0
; CHECK: ret
define i32 @insert4_0(i32 %a, i8 %b) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 0
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
; COST-LABEL: function 'insert4_1':
; COST: estimated cost of 1 for instruction: {{.*}}insertelement
; CHECK-LABEL: insert4_1:
; CHECK: insert.b a0, a1, 1
; CHECK: ret
define i32 @insert4_1(i32 %a, i8 %b) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 1
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
; CHECK-LABEL: insert4_2:
; CHECK: insert.b a0, a1, 2
; CHECK: ret
define i32 @insert4_2(i32 %a, i8 %b) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 2
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
; CHECK-LABEL: insert4_3:
; CHECK: insert.b a0, a1, 3
; CHECK: ret
define i32 @insert4_3(i32 %a, i8 %b) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 3
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
; CHECK-LABEL: live4:
; CHECK: insert.b
; CHECK: xor
define i32 @live4(i32 %a, i8 %b) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 1
 %r = bitcast <4 x i8> %w to i32
 %s = xor i32 %a, %r
 ret i32 %s
}
; CHECK-LABEL: build2:
; CHECK: pack a0, a1, a0
; CHECK: ret
define i32 @build2(i16 %a0, i16 %a1) {
 %v0 = insertelement <2 x i16> poison, i16 %a0, i32 0
 %v1 = insertelement <2 x i16> %v0, i16 %a1, i32 1
 %r = bitcast <2 x i16> %v1 to i32
 ret i32 %r
}
; CHECK-LABEL: insert2_0:
; CHECK: insert.h a0, a1, 0
; CHECK: ret
define i32 @insert2_0(i32 %a, i16 %b) {
 %v = bitcast i32 %a to <2 x i16>
 %w = insertelement <2 x i16> %v, i16 %b, i32 0
 %r = bitcast <2 x i16> %w to i32
 ret i32 %r
}
; CHECK-LABEL: insert2_1:
; CHECK: insert.h a0, a1, 1
; CHECK: ret
define i32 @insert2_1(i32 %a, i16 %b) {
 %v = bitcast i32 %a to <2 x i16>
 %w = insertelement <2 x i16> %v, i16 %b, i32 1
 %r = bitcast <2 x i16> %w to i32
 ret i32 %r
}
; CHECK-LABEL: live2:
; CHECK: insert.h
; CHECK: xor
define i32 @live2(i32 %a, i16 %b) {
 %v = bitcast i32 %a to <2 x i16>
 %w = insertelement <2 x i16> %v, i16 %b, i32 1
 %r = bitcast <2 x i16> %w to i32
 %s = xor i32 %a, %r
 ret i32 %s
}

; CHECK-LABEL: splat:
; CHECK-NOT: packlo
; CHECK-NOT: packhi
; CHECK: ret
define i32 @splat(i8 %a) {
 %v = insertelement <4 x i8> poison, i8 %a, i32 0
 %w = shufflevector <4 x i8> %v, <4 x i8> poison, <4 x i32> zeroinitializer
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}

; CHECK-LABEL: constant:
; CHECK-NOT: packlo
; CHECK-NOT: packhi
; CHECK-NOT: insert.b
; CHECK: ret
define i32 @constant() {
 %r = bitcast <4 x i8> <i8 1,i8 2,i8 3,i8 4> to i32
 ret i32 %r
}
; CHECK-LABEL: dynamic:
; CHECK-NOT: packlo
; CHECK-NOT: packhi
; CHECK-NOT: insert.b
; CHECK: ret
define i32 @dynamic(i32 %a, i8 %b, i32 %idx) {
 %v = bitcast i32 %a to <4 x i8>
 %w = insertelement <4 x i8> %v, i8 %b, i32 %idx
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
; CHECK-LABEL: reverse:
; CHECK-NOT: packlo
; CHECK-NOT: packhi
; CHECK-NOT: insert.b
; CHECK: ret
define i32 @reverse(i32 %a) {
 %v = bitcast i32 %a to <4 x i8>
 %w = shufflevector <4 x i8> %v, <4 x i8> poison, <4 x i32> <i32 3,i32 2,i32 1,i32 0>
 %r = bitcast <4 x i8> %w to i32
 ret i32 %r
}
