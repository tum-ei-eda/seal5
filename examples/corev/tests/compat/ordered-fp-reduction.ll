; RUN: llc -mtriple=riscv32 -mattr=+d,+gpr32v -global-isel -global-isel-abort=1 -verify-machineinstrs < %s -o /dev/null
; RUN: llc -mtriple=riscv32 -mattr=+d,+gpr32v -global-isel -global-isel-abort=1 -stop-after=legalizer -verify-machineinstrs < %s | FileCheck %s

; The start value participates in the first addition; lanes are accumulated
; strictly left-to-right, without reassociation or a tree reduction.
; CHECK-LABEL: name: ordered_sum
; CHECK: %[[START32:[0-9]+]]:_(s32) = COPY $f10_f
; CHECK-NEXT: %[[A32:[0-9]+]]:_(s32) = COPY $f11_f
; CHECK-NEXT: %[[B32:[0-9]+]]:_(s32) = COPY $f12_f
; CHECK-NEXT: %[[C32:[0-9]+]]:_(s32) = COPY $f13_f
; CHECK-NEXT: %[[D32:[0-9]+]]:_(s32) = COPY $f14_f
; CHECK-NEXT: %[[SUM32_0:[0-9]+]]:_(s32) = G_FADD %[[START32]], %[[A32]]
; CHECK-NEXT: %[[SUM32_1:[0-9]+]]:_(s32) = G_FADD %[[SUM32_0]], %[[B32]]
; CHECK-NEXT: %[[SUM32_2:[0-9]+]]:_(s32) = G_FADD %[[SUM32_1]], %[[C32]]
; CHECK-NEXT: %[[SUM32_3:[0-9]+]]:_(s32) = G_FADD %[[SUM32_2]], %[[D32]]
define float @ordered_sum(float %start, float %a, float %b, float %c, float %d) {
  %v0 = insertelement <4 x float> poison, float %a, i32 0
  %v1 = insertelement <4 x float> %v0, float %b, i32 1
  %v2 = insertelement <4 x float> %v1, float %c, i32 2
  %v3 = insertelement <4 x float> %v2, float %d, i32 3
  %sum = call float @llvm.vector.reduce.fadd.v4f32(float %start, <4 x float> %v3)
  ret float %sum
}

; CHECK-LABEL: name: ordered_sum_double
; CHECK: %[[START64:[0-9]+]]:_(s64) = COPY $f10_d
; CHECK-NEXT: %[[A64:[0-9]+]]:_(s64) = COPY $f11_d
; CHECK-NEXT: %[[B64:[0-9]+]]:_(s64) = COPY $f12_d
; CHECK-NEXT: %[[C64:[0-9]+]]:_(s64) = COPY $f13_d
; CHECK-NEXT: %[[D64:[0-9]+]]:_(s64) = COPY $f14_d
; CHECK-NEXT: %[[SUM64_0:[0-9]+]]:_(s64) = G_FADD %[[START64]], %[[A64]]
; CHECK-NEXT: %[[SUM64_1:[0-9]+]]:_(s64) = G_FADD %[[SUM64_0]], %[[B64]]
; CHECK-NEXT: %[[SUM64_2:[0-9]+]]:_(s64) = G_FADD %[[SUM64_1]], %[[C64]]
; CHECK-NEXT: %[[SUM64_3:[0-9]+]]:_(s64) = G_FADD %[[SUM64_2]], %[[D64]]
define double @ordered_sum_double(double %start, double %a, double %b, double %c, double %d) {
  %v0 = insertelement <4 x double> poison, double %a, i32 0
  %v1 = insertelement <4 x double> %v0, double %b, i32 1
  %v2 = insertelement <4 x double> %v1, double %c, i32 2
  %v3 = insertelement <4 x double> %v2, double %d, i32 3
  %sum = call double @llvm.vector.reduce.fadd.v4f64(double %start, <4 x double> %v3)
  ret double %sum
}
declare float @llvm.vector.reduce.fadd.v4f32(float, <4 x float>)
declare double @llvm.vector.reduce.fadd.v4f64(double, <4 x double>)
