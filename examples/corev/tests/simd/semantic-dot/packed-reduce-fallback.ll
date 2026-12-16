; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,-xcorevsimd -O3 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s
; Generic fixed-vector reductions must also work without a matching dot contract.
; CHECK-LABEL: sum2:
; CHECK: ret
define i32 @sum2(i32 %a, i32 %b) {
 %v0 = insertelement <2 x i32> poison, i32 %a, i32 0
 %v1 = insertelement <2 x i32> %v0, i32 %b, i32 1
 %s = call i32 @llvm.vector.reduce.add.v2i32(<2 x i32> %v1)
 ret i32 %s
}
declare i32 @llvm.vector.reduce.add.v2i32(<2 x i32>)
; CHECK-LABEL: sum3:
; CHECK: ret
define i32 @sum3(i32 %a, i32 %b) {
 %v0 = insertelement <3 x i32> poison, i32 %a, i32 0
 %v1 = insertelement <3 x i32> %v0, i32 %b, i32 1
 %v2 = insertelement <3 x i32> %v1, i32 %a, i32 2
 %s = call i32 @llvm.vector.reduce.add.v3i32(<3 x i32> %v2)
 ret i32 %s
}
declare i32 @llvm.vector.reduce.add.v3i32(<3 x i32>)
; CHECK-LABEL: sum4:
; CHECK: ret
define i32 @sum4(i32 %a, i32 %b) {
 %v0 = insertelement <4 x i32> poison, i32 %a, i32 0
 %v1 = insertelement <4 x i32> %v0, i32 %b, i32 1
 %v2 = insertelement <4 x i32> %v1, i32 %a, i32 2
 %v3 = insertelement <4 x i32> %v2, i32 %b, i32 3
 %s = call i32 @llvm.vector.reduce.add.v4i32(<4 x i32> %v3)
 ret i32 %s
}
declare i32 @llvm.vector.reduce.add.v4i32(<4 x i32>)
; CHECK-LABEL: sum5:
; CHECK: ret
define i32 @sum5(i32 %a, i32 %b) {
 %v0 = insertelement <5 x i32> poison, i32 %a, i32 0
 %v1 = insertelement <5 x i32> %v0, i32 %b, i32 1
 %v2 = insertelement <5 x i32> %v1, i32 %a, i32 2
 %v3 = insertelement <5 x i32> %v2, i32 %b, i32 3
 %v4 = insertelement <5 x i32> %v3, i32 %a, i32 4
 %s = call i32 @llvm.vector.reduce.add.v5i32(<5 x i32> %v4)
 ret i32 %s
}
declare i32 @llvm.vector.reduce.add.v5i32(<5 x i32>)
