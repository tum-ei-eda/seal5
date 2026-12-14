; RUN: llc -mtriple=riscv32 -mattr=+d,+gpr32v -global-isel -global-isel-abort=1 -verify-machineinstrs < %s | FileCheck %s

define void @uitofp_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: uitofp_s_2:
; CHECK-COUNT-2: fcvt.s.wu
  %x = load <2 x i32>, ptr %src
  %r = uitofp <2 x i32> %x to <2 x float>
  store <2 x float> %r, ptr %dst
  ret void
}

define void @sitofp_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: sitofp_s_2:
; CHECK-COUNT-2: fcvt.s.w
  %x = load <2 x i32>, ptr %src
  %r = sitofp <2 x i32> %x to <2 x float>
  store <2 x float> %r, ptr %dst
  ret void
}

define void @fptoui_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fptoui_s_2:
; CHECK-COUNT-2: fcvt.wu.s
  %x = load <2 x float>, ptr %src
  %r = fptoui <2 x float> %x to <2 x i32>
  store <2 x i32> %r, ptr %dst
  ret void
}

define void @fptosi_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fptosi_s_2:
; CHECK-COUNT-2: fcvt.w.s
  %x = load <2 x float>, ptr %src
  %r = fptosi <2 x float> %x to <2 x i32>
  store <2 x i32> %r, ptr %dst
  ret void
}

define void @fneg_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fneg_s_2:
; CHECK-COUNT-2: fneg.s
  %x = load <2 x float>, ptr %src
  %r = fneg <2 x float> %x
  store <2 x float> %r, ptr %dst
  ret void
}

define void @fabs_s_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fabs_s_2:
; CHECK-COUNT-2: fabs.s
  %x = load <2 x float>, ptr %src
  %r = call <2 x float> @llvm.fabs.v2f32(<2 x float> %x)
  store <2 x float> %r, ptr %dst
  ret void
}

declare <2 x float> @llvm.fabs.v2f32(<2 x float>)

define void @fcmp_s_2(ptr %dst, ptr %a, ptr %b) {
; CHECK-LABEL: fcmp_s_2:
; CHECK-COUNT-2: flt.s
  %x = load <2 x float>, ptr %a
  %y = load <2 x float>, ptr %b
  %cmp = fcmp olt <2 x float> %x, %y
  %r = select <2 x i1> %cmp, <2 x float> %x, <2 x float> %y
  store <2 x float> %r, ptr %dst
  ret void
}

define void @uitofp_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: uitofp_d_2:
; CHECK-COUNT-2: fcvt.d.wu
  %x = load <2 x i32>, ptr %src
  %r = uitofp <2 x i32> %x to <2 x double>
  store <2 x double> %r, ptr %dst
  ret void
}

define void @sitofp_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: sitofp_d_2:
; CHECK-COUNT-2: fcvt.d.w
  %x = load <2 x i32>, ptr %src
  %r = sitofp <2 x i32> %x to <2 x double>
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fptoui_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fptoui_d_2:
; CHECK-COUNT-2: fcvt.wu.d
  %x = load <2 x double>, ptr %src
  %r = fptoui <2 x double> %x to <2 x i32>
  store <2 x i32> %r, ptr %dst
  ret void
}

define void @fptosi_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fptosi_d_2:
; CHECK-COUNT-2: fcvt.w.d
  %x = load <2 x double>, ptr %src
  %r = fptosi <2 x double> %x to <2 x i32>
  store <2 x i32> %r, ptr %dst
  ret void
}

define void @fneg_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fneg_d_2:
; CHECK-COUNT-2: fneg.d
  %x = load <2 x double>, ptr %src
  %r = fneg <2 x double> %x
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fabs_d_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fabs_d_2:
; CHECK-COUNT-2: fabs.d
  %x = load <2 x double>, ptr %src
  %r = call <2 x double> @llvm.fabs.v2f64(<2 x double> %x)
  store <2 x double> %r, ptr %dst
  ret void
}

declare <2 x double> @llvm.fabs.v2f64(<2 x double>)

define void @fcmp_d_2(ptr %dst, ptr %a, ptr %b) {
; CHECK-LABEL: fcmp_d_2:
; CHECK-COUNT-2: flt.d
  %x = load <2 x double>, ptr %a
  %y = load <2 x double>, ptr %b
  %cmp = fcmp olt <2 x double> %x, %y
  %r = select <2 x i1> %cmp, <2 x double> %x, <2 x double> %y
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fpext_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fpext_2:
; CHECK-COUNT-2: fcvt.d.s
  %x = load <2 x float>, ptr %src
  %r = fpext <2 x float> %x to <2 x double>
  store <2 x double> %r, ptr %dst
  ret void
}

define void @fptrunc_2(ptr %dst, ptr %src) {
; CHECK-LABEL: fptrunc_2:
; CHECK-COUNT-2: fcvt.s.d
  %x = load <2 x double>, ptr %src
  %r = fptrunc <2 x double> %x to <2 x float>
  store <2 x float> %r, ptr %dst
  ret void
}

define void @uitofp_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: uitofp_s_4:
; CHECK-COUNT-4: fcvt.s.wu
  %x = load <4 x i32>, ptr %src
  %r = uitofp <4 x i32> %x to <4 x float>
  store <4 x float> %r, ptr %dst
  ret void
}

define void @sitofp_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: sitofp_s_4:
; CHECK-COUNT-4: fcvt.s.w
  %x = load <4 x i32>, ptr %src
  %r = sitofp <4 x i32> %x to <4 x float>
  store <4 x float> %r, ptr %dst
  ret void
}

define void @fptoui_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fptoui_s_4:
; CHECK-COUNT-4: fcvt.wu.s
  %x = load <4 x float>, ptr %src
  %r = fptoui <4 x float> %x to <4 x i32>
  store <4 x i32> %r, ptr %dst
  ret void
}

define void @fptosi_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fptosi_s_4:
; CHECK-COUNT-4: fcvt.w.s
  %x = load <4 x float>, ptr %src
  %r = fptosi <4 x float> %x to <4 x i32>
  store <4 x i32> %r, ptr %dst
  ret void
}

define void @fneg_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fneg_s_4:
; CHECK-COUNT-4: fneg.s
  %x = load <4 x float>, ptr %src
  %r = fneg <4 x float> %x
  store <4 x float> %r, ptr %dst
  ret void
}

define void @fabs_s_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fabs_s_4:
; CHECK-COUNT-4: fabs.s
  %x = load <4 x float>, ptr %src
  %r = call <4 x float> @llvm.fabs.v4f32(<4 x float> %x)
  store <4 x float> %r, ptr %dst
  ret void
}

declare <4 x float> @llvm.fabs.v4f32(<4 x float>)

define void @fcmp_s_4(ptr %dst, ptr %a, ptr %b) {
; CHECK-LABEL: fcmp_s_4:
; CHECK-COUNT-4: flt.s
  %x = load <4 x float>, ptr %a
  %y = load <4 x float>, ptr %b
  %cmp = fcmp olt <4 x float> %x, %y
  %r = select <4 x i1> %cmp, <4 x float> %x, <4 x float> %y
  store <4 x float> %r, ptr %dst
  ret void
}

define void @uitofp_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: uitofp_d_4:
; CHECK-COUNT-4: fcvt.d.wu
  %x = load <4 x i32>, ptr %src
  %r = uitofp <4 x i32> %x to <4 x double>
  store <4 x double> %r, ptr %dst
  ret void
}

define void @sitofp_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: sitofp_d_4:
; CHECK-COUNT-4: fcvt.d.w
  %x = load <4 x i32>, ptr %src
  %r = sitofp <4 x i32> %x to <4 x double>
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fptoui_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fptoui_d_4:
; CHECK-COUNT-4: fcvt.wu.d
  %x = load <4 x double>, ptr %src
  %r = fptoui <4 x double> %x to <4 x i32>
  store <4 x i32> %r, ptr %dst
  ret void
}

define void @fptosi_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fptosi_d_4:
; CHECK-COUNT-4: fcvt.w.d
  %x = load <4 x double>, ptr %src
  %r = fptosi <4 x double> %x to <4 x i32>
  store <4 x i32> %r, ptr %dst
  ret void
}

define void @fneg_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fneg_d_4:
; CHECK-COUNT-4: fneg.d
  %x = load <4 x double>, ptr %src
  %r = fneg <4 x double> %x
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fabs_d_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fabs_d_4:
; CHECK-COUNT-4: fabs.d
  %x = load <4 x double>, ptr %src
  %r = call <4 x double> @llvm.fabs.v4f64(<4 x double> %x)
  store <4 x double> %r, ptr %dst
  ret void
}

declare <4 x double> @llvm.fabs.v4f64(<4 x double>)

define void @fcmp_d_4(ptr %dst, ptr %a, ptr %b) {
; CHECK-LABEL: fcmp_d_4:
; CHECK-COUNT-4: flt.d
  %x = load <4 x double>, ptr %a
  %y = load <4 x double>, ptr %b
  %cmp = fcmp olt <4 x double> %x, %y
  %r = select <4 x i1> %cmp, <4 x double> %x, <4 x double> %y
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fpext_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fpext_4:
; CHECK-COUNT-4: fcvt.d.s
  %x = load <4 x float>, ptr %src
  %r = fpext <4 x float> %x to <4 x double>
  store <4 x double> %r, ptr %dst
  ret void
}

define void @fptrunc_4(ptr %dst, ptr %src) {
; CHECK-LABEL: fptrunc_4:
; CHECK-COUNT-4: fcvt.s.d
  %x = load <4 x double>, ptr %src
  %r = fptrunc <4 x double> %x to <4 x float>
  store <4 x float> %r, ptr %dst
  ret void
}

