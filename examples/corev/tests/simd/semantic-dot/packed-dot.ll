; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,-xcorevsimd -O3 -verify-machineinstrs %s -o - | FileCheck %s --check-prefix=OFF
; RUN: llc -mtriple=riscv64 -mattr=+m,+gpr32v,+xcorevsimd -O3 -verify-machineinstrs %s -o - | FileCheck %s --check-prefix=OFF
; OFF-NOT: seal5.cv.
; Semantic packed-dot mappings are enabled by the modern CORE-V demo's dot.yml.
; Shared results must remain plain DOT; a live accumulator must survive the tied destination.

; CHECK-LABEL: s8_acc:
; CHECK: seal5.cv.sdotsp.b
define i32 @s8_acc(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = sext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s8_reverse:
; CHECK: seal5.cv.sdotsp.b
define i32 @s8_reverse(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = sext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %acc, %dot
 ret i32 %sum
}

; CHECK-LABEL: s8_shared:
; CHECK-NOT: seal5.cv.sdot
; CHECK: seal5.cv.dotsp.b
; CHECK-NOT: seal5.cv.sdot
define i32 @s8_shared(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = sext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 store volatile i32 %dot, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s8_live:
; CHECK: seal5.cv.sdotsp.b
define i32 @s8_live(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = sext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 store volatile i32 %acc, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s8_zero:
; CHECK: seal5.cv.dotsp.b
define i32 @s8_zero(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = sext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %dot, 0
 ret i32 %sum
}

; CHECK-LABEL: u8_acc:
; CHECK: seal5.cv.sdotup.b
define i32 @u8_acc(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = zext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u8_reverse:
; CHECK: seal5.cv.sdotup.b
define i32 @u8_reverse(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = zext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %acc, %dot
 ret i32 %sum
}

; CHECK-LABEL: u8_shared:
; CHECK-NOT: seal5.cv.sdot
; CHECK: seal5.cv.dotup.b
; CHECK-NOT: seal5.cv.sdot
define i32 @u8_shared(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = zext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 store volatile i32 %dot, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u8_live:
; CHECK: seal5.cv.sdotup.b
define i32 @u8_live(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = zext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 store volatile i32 %acc, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u8_zero:
; CHECK: seal5.cv.dotup.b
define i32 @u8_zero(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = zext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %mul = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %mul)
 %sum = add i32 %dot, 0
 ret i32 %sum
}

; CHECK-LABEL: s16_acc:
; CHECK: seal5.cv.sdotsp.h
define i32 @s16_acc(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = sext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s16_reverse:
; CHECK: seal5.cv.sdotsp.h
define i32 @s16_reverse(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = sext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %acc, %dot
 ret i32 %sum
}

; CHECK-LABEL: s16_shared:
; CHECK-NOT: seal5.cv.sdot
; CHECK: seal5.cv.dotsp.h
; CHECK-NOT: seal5.cv.sdot
define i32 @s16_shared(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = sext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 store volatile i32 %dot, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s16_live:
; CHECK: seal5.cv.sdotsp.h
define i32 @s16_live(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = sext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 store volatile i32 %acc, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: s16_zero:
; CHECK: seal5.cv.dotsp.h
define i32 @s16_zero(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = sext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %dot, 0
 ret i32 %sum
}

; CHECK-LABEL: u16_acc:
; CHECK: seal5.cv.sdotup.h
define i32 @u16_acc(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = zext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u16_reverse:
; CHECK: seal5.cv.sdotup.h
define i32 @u16_reverse(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = zext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %acc, %dot
 ret i32 %sum
}

; CHECK-LABEL: u16_shared:
; CHECK-NOT: seal5.cv.sdot
; CHECK: seal5.cv.dotup.h
; CHECK-NOT: seal5.cv.sdot
define i32 @u16_shared(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = zext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 store volatile i32 %dot, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u16_live:
; CHECK: seal5.cv.sdotup.h
define i32 @u16_live(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = zext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 store volatile i32 %acc, ptr %out
 %sum = add i32 %dot, %acc
 ret i32 %sum
}

; CHECK-LABEL: u16_zero:
; CHECK: seal5.cv.dotup.h
define i32 @u16_zero(i32 %a, i32 %b, i32 %acc, ptr %out) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = zext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %mul = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %mul)
 %sum = add i32 %dot, 0
 ret i32 %sum
}
declare i32 @llvm.vector.reduce.add.v2i32(<2 x i32>)
declare i32 @llvm.vector.reduce.add.v4i32(<4 x i32>)
