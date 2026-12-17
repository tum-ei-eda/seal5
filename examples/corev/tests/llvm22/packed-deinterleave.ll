; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd -verify-machineinstrs -global-isel=0 -global-isel-abort=1 %s -o - | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd -verify-machineinstrs -global-isel=1 -global-isel-abort=1 %s -o - | FileCheck %s

; CHECK-LABEL: even_bytes:
; CHECK: seal5.cv.shuffle2.b
define i32 @even_bytes(ptr %addr) {
  %w = load <8 x i8>, ptr %addr, align 4
  %even = shufflevector <8 x i8> %w, <8 x i8> poison, <4 x i32> <i32 0, i32 2, i32 4, i32 6>
  %result = bitcast <4 x i8> %even to i32
  ret i32 %result
}

; CHECK-LABEL: even_halves:
; CHECK: seal5.cv.pack
define i32 @even_halves(ptr %addr) {
  %w = load <4 x i16>, ptr %addr, align 4
  %even = shufflevector <4 x i16> %w, <4 x i16> poison, <2 x i32> <i32 0, i32 2>
  %result = bitcast <2 x i16> %even to i32
  ret i32 %result
}
