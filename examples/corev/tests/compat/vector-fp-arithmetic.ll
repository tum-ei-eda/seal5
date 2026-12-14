; RUN: llc -mtriple=riscv32 -mattr=+d,+gpr32v -global-isel -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

define void @fadd_v2f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fadd_v2f32:
; CHECK-COUNT-2: fadd.s
  %x = load <2 x float>, ptr %a
  %y = load <2 x float>, ptr %b
  %r = fadd <2 x float> %x, %y
  store <2 x float> %r, ptr %dst
  ret void
}

define void @fmul_v2f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fmul_v2f32:
; CHECK-COUNT-2: fmul.s
  %x = load <2 x float>, ptr %a
  %y = load <2 x float>, ptr %b
  %r = fmul <2 x float> %x, %y
  store <2 x float> %r, ptr %dst
  ret void
}

define void @fdiv_v2f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fdiv_v2f32:
; CHECK-COUNT-2: fdiv.s
  %x = load <2 x float>, ptr %a
  %y = load <2 x float>, ptr %b
  %r = fdiv <2 x float> %x, %y
  store <2 x float> %r, ptr %dst
  ret void
}

define void @fma_v2f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fma_v2f32:
; CHECK-COUNT-2: fmadd.s
  %x = load <2 x float>, ptr %a
  %y = load <2 x float>, ptr %b
  %z = load <2 x float>, ptr %c
  %r = call <2 x float> @llvm.fma.v2f32(<2 x float> %x, <2 x float> %y, <2 x float> %z)
  store <2 x float> %r, ptr %dst
  ret void
}

declare <2 x float> @llvm.fma.v2f32(<2 x float>, <2 x float>, <2 x float>)

define void @fadd_v4f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fadd_v4f32:
; CHECK-COUNT-4: fadd.s
  %x = load <4 x float>, ptr %a
  %y = load <4 x float>, ptr %b
  %r = fadd <4 x float> %x, %y
  store <4 x float> %r, ptr %dst
  ret void
}

define void @fmul_v4f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fmul_v4f32:
; CHECK-COUNT-4: fmul.s
  %x = load <4 x float>, ptr %a
  %y = load <4 x float>, ptr %b
  %r = fmul <4 x float> %x, %y
  store <4 x float> %r, ptr %dst
  ret void
}

define void @fdiv_v4f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fdiv_v4f32:
; CHECK-COUNT-4: fdiv.s
  %x = load <4 x float>, ptr %a
  %y = load <4 x float>, ptr %b
  %r = fdiv <4 x float> %x, %y
  store <4 x float> %r, ptr %dst
  ret void
}

define void @fma_v4f32(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fma_v4f32:
; CHECK-COUNT-4: fmadd.s
  %x = load <4 x float>, ptr %a
  %y = load <4 x float>, ptr %b
  %z = load <4 x float>, ptr %c
  %r = call <4 x float> @llvm.fma.v4f32(<4 x float> %x, <4 x float> %y, <4 x float> %z)
  store <4 x float> %r, ptr %dst
  ret void
}

declare <4 x float> @llvm.fma.v4f32(<4 x float>, <4 x float>, <4 x float>)

define void @fadd_v2f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fadd_v2f64:
; CHECK-COUNT-2: fadd.d
  %x = load <2 x double>, ptr %a
  %y = load <2 x double>, ptr %b
  %r = fadd <2 x double> %x, %y
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fmul_v2f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fmul_v2f64:
; CHECK-COUNT-2: fmul.d
  %x = load <2 x double>, ptr %a
  %y = load <2 x double>, ptr %b
  %r = fmul <2 x double> %x, %y
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fdiv_v2f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fdiv_v2f64:
; CHECK-COUNT-2: fdiv.d
  %x = load <2 x double>, ptr %a
  %y = load <2 x double>, ptr %b
  %r = fdiv <2 x double> %x, %y
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fma_v2f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fma_v2f64:
; CHECK-COUNT-2: fmadd.d
  %x = load <2 x double>, ptr %a
  %y = load <2 x double>, ptr %b
  %z = load <2 x double>, ptr %c
  %r = call <2 x double> @llvm.fma.v2f64(<2 x double> %x, <2 x double> %y, <2 x double> %z)
  store <2 x double> %r, ptr %dst
  ret void
}

declare <2 x double> @llvm.fma.v2f64(<2 x double>, <2 x double>, <2 x double>)

define void @fadd_v4f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fadd_v4f64:
; CHECK-COUNT-4: fadd.d
  %x = load <4 x double>, ptr %a
  %y = load <4 x double>, ptr %b
  %r = fadd <4 x double> %x, %y
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fmul_v4f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fmul_v4f64:
; CHECK-COUNT-4: fmul.d
  %x = load <4 x double>, ptr %a
  %y = load <4 x double>, ptr %b
  %r = fmul <4 x double> %x, %y
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fdiv_v4f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fdiv_v4f64:
; CHECK-COUNT-4: fdiv.d
  %x = load <4 x double>, ptr %a
  %y = load <4 x double>, ptr %b
  %r = fdiv <4 x double> %x, %y
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fma_v4f64(ptr %dst, ptr %a, ptr %b, ptr %c) {
; CHECK-LABEL: fma_v4f64:
; CHECK-COUNT-4: fmadd.d
  %x = load <4 x double>, ptr %a
  %y = load <4 x double>, ptr %b
  %z = load <4 x double>, ptr %c
  %r = call <4 x double> @llvm.fma.v4f64(<4 x double> %x, <4 x double> %y, <4 x double> %z)
  store <4 x double> %r, ptr %dst
  ret void
}

declare <4 x double> @llvm.fma.v4f64(<4 x double>, <4 x double>, <4 x double>)

