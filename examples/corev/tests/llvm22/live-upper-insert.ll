; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd -verify-machineinstrs -global-isel=0 -global-isel-abort=1 -riscv-corev-live-upper-insert %s -o - | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd -verify-machineinstrs -global-isel=1 -global-isel-abort=1 -riscv-corev-live-upper-insert %s -o - | FileCheck %s

; CHECK-LABEL: wide:
; CHECK: seal5.cv.pack
; CHECK-NEXT: xor
define i32 @wide(i32 %old, i32 %arg) {
  %part = trunc i32 %arg to i16
  %lanes = bitcast i32 %old to <2 x i16>
  %new = insertelement <2 x i16> %lanes, i16 %part, i32 1
  %word = bitcast <2 x i16> %new to i32
  %out = xor i32 %word, %old
  ret i32 %out
}

; CHECK-LABEL: narrow:
; CHECK: seal5.cv.pack
; CHECK-NEXT: xor
define i32 @narrow(i32 %old, i16 %arg) {
  %lanes = bitcast i32 %old to <2 x i16>
  %new = insertelement <2 x i16> %lanes, i16 %arg, i32 1
  %word = bitcast <2 x i16> %new to i32
  %out = xor i32 %word, %old
  ret i32 %out
}

; CHECK-LABEL: dead:
; CHECK: seal5.cv.insert.h
define i32 @dead(i32 %old, i16 %arg) {
  %lanes = bitcast i32 %old to <2 x i16>
  %new = insertelement <2 x i16> %lanes, i16 %arg, i32 1
  %word = bitcast <2 x i16> %new to i32
  ret i32 %word
}

; CHECK-LABEL: low:
; CHECK: seal5.cv.insert.h
; CHECK-NEXT: xor
define i32 @low(i32 %old, i32 %arg) {
  %part = trunc i32 %arg to i16
  %lanes = bitcast i32 %old to <2 x i16>
  %new = insertelement <2 x i16> %lanes, i16 %part, i32 0
  %word = bitcast <2 x i16> %new to i32
  %out = xor i32 %word, %old
  ret i32 %out
}

