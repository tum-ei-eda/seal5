; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -verify-machineinstrs %s -o - | FileCheck %s
; CHECK-NOT: seal5.cv.{{s?dot(sp|up)}}
; Narrow products wrap before extension; mixed signedness needs a separate contract.
define i32 @wrapped8(i32 %a, i32 %b, i32 %acc) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %p = mul <4 x i8> %av, %bv
 %wide = sext <4 x i8> %p to <4 x i32>
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %wide)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}
define i32 @mixed8(i32 %a, i32 %b, i32 %acc) {
 %av = bitcast i32 %a to <4 x i8>
 %bv = bitcast i32 %b to <4 x i8>
 %ae = sext <4 x i8> %av to <4 x i32>
 %be = zext <4 x i8> %bv to <4 x i32>
 %p = mul <4 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %p)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}
declare i32 @llvm.vector.reduce.add.v4i32(<4 x i32>)
define i32 @wrapped16(i32 %a, i32 %b, i32 %acc) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %p = mul <2 x i16> %av, %bv
 %wide = sext <2 x i16> %p to <2 x i32>
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %wide)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}
define i32 @mixed16(i32 %a, i32 %b, i32 %acc) {
 %av = bitcast i32 %a to <2 x i16>
 %bv = bitcast i32 %b to <2 x i16>
 %ae = sext <2 x i16> %av to <2 x i32>
 %be = zext <2 x i16> %bv to <2 x i32>
 %p = mul <2 x i32> %ae, %be
 %dot = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %p)
 %sum = add i32 %dot, %acc
 ret i32 %sum
}
declare i32 @llvm.vector.reduce.add.v2i32(<2 x i32>)
