; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd,+xcorevalu,+xcorevbitmanip -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevbitmanip -verify-machineinstrs %s -o - | FileCheck %s --check-prefix=OFF --implicit-check-not=cv.extract.b --implicit-check-not=cv.extract.h --implicit-check-not=cv.extractu.b
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+xcorevsimd,+xcorevalu,+xcorevbitmanip -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s
; RUN: llc -O3 -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevbitmanip -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %s -o - | FileCheck %s --check-prefix=OFF --implicit-check-not=cv.extract.b --implicit-check-not=cv.extract.h --implicit-check-not=cv.extractu.b
; OFF: .text

; CHECK-LABEL: ext8_0_u:
; CHECK: seal5.cv.extractu.b a0, a0, 0
; CHECK-NEXT: ret
define i32 @ext8_0_u(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 0
%z = zext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_1_u:
; CHECK: seal5.cv.extractu.b a0, a0, 1
; CHECK-NEXT: ret
define i32 @ext8_1_u(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 1
%z = zext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_2_u:
; CHECK: seal5.cv.extractu.b a0, a0, 2
; CHECK-NEXT: ret
define i32 @ext8_2_u(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 2
%z = zext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_3_u:
; CHECK: seal5.cv.extractu.b a0, a0, 3
; CHECK-NEXT: ret
define i32 @ext8_3_u(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 3
%z = zext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_0_s:
; CHECK: seal5.cv.extract.b a0, a0, 0
; CHECK-NEXT: ret
define i32 @ext8_0_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 0
%z = sext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_1_s:
; CHECK: seal5.cv.extract.b a0, a0, 1
; CHECK-NEXT: ret
define i32 @ext8_1_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 1
%z = sext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_2_s:
; CHECK: seal5.cv.extract.b a0, a0, 2
; CHECK-NEXT: ret
define i32 @ext8_2_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 2
%z = sext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext8_3_s:
; CHECK: seal5.cv.extract.b a0, a0, 3
; CHECK-NEXT: ret
define i32 @ext8_3_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <4 x i8>
%e = extractelement <4 x i8> %v, i32 3
%z = sext i8 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext16_0_s:
; CHECK: seal5.cv.extract.h a0, a0, 0
; CHECK-NEXT: ret
define i32 @ext16_0_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <2 x i16>
%e = extractelement <2 x i16> %v, i32 0
%z = sext i16 %e to i32
ret i32 %z
}

; CHECK-LABEL: ext16_1_s:
; CHECK: seal5.cv.extract.h a0, a0, 1
; CHECK-NEXT: ret
define i32 @ext16_1_s(i32 %a,i32 %b) {
%v = bitcast i32 %a to <2 x i16>
%e = extractelement <2 x i16> %v, i32 1
%z = sext i16 %e to i32
ret i32 %z
}

; CHECK-LABEL: unaligned_field:
; CHECK: {{slli|srli}} a0, a0, {{17|7}}
; CHECK: ret
define i32 @unaligned_field(i32 %x) {
  %s = lshr i32 %x, 7
  %r = and i32 %s, 255
  ret i32 %r
}

; CHECK-LABEL: narrow_field:
; CHECK-NOT: cv.extractu.b
; CHECK: ret
define i32 @narrow_field(i32 %x) {
  %s = lshr i32 %x, 8
  %r = and i32 %s, 127
  ret i32 %r
}
