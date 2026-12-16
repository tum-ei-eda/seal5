; RUN: opt -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -passes='default<O3>' -S %s -o %t.ll
; RUN: FileCheck %s --check-prefix=IR < %t.ll
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -verify-machineinstrs %t.ll -o - | FileCheck %s --check-prefix=ASM
; RUN: llc -mtriple=riscv32 -mattr=+m,+gpr32v,+xcorevsimd -O3 -global-isel=1 -global-isel-abort=1 -verify-machineinstrs %t.ll -o - | FileCheck %s --check-prefix=ASM
; Start from scalar loops, with no forced vector width or reduction placement.
; align 4 removes memory alignment profitability from this policy regression.

; IR-LABEL: define i32 @dot_s8(
; IR: call i32 @llvm.vector.reduce.add.v4i32
; ASM-LABEL: dot_s8:
; ASM: {{(s)?}}dotsp.b
define i32 @dot_s8(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i8, ptr %a, i32 %i
  %bp = getelementptr i8, ptr %b, i32 %i
  %av = load i8, ptr %ap, align 1
  %bv = load i8, ptr %bp, align 1
  %ae = sext i8 %av to i32
  %be = sext i8 %bv to i32
  %product = mul i32 %ae, %be
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @dot_s16(
; IR: call i32 @llvm.vector.reduce.add.v2i32
; ASM-LABEL: dot_s16:
; ASM: {{(s)?}}dotsp.h
define i32 @dot_s16(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i16, ptr %a, i32 %i
  %bp = getelementptr i16, ptr %b, i32 %i
  %av = load i16, ptr %ap, align 2
  %bv = load i16, ptr %bp, align 2
  %ae = sext i16 %av to i32
  %be = sext i16 %bv to i32
  %product = mul i32 %ae, %be
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @dot_u8(
; IR: call i32 @llvm.vector.reduce.add.v4i32
; ASM-LABEL: dot_u8:
; ASM: {{(s)?}}dotup.b
define i32 @dot_u8(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i8, ptr %a, i32 %i
  %bp = getelementptr i8, ptr %b, i32 %i
  %av = load i8, ptr %ap, align 1
  %bv = load i8, ptr %bp, align 1
  %ae = zext i8 %av to i32
  %be = zext i8 %bv to i32
  %product = mul i32 %ae, %be
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @dot_u16(
; IR: call i32 @llvm.vector.reduce.add.v2i32
; ASM-LABEL: dot_u16:
; ASM: {{(s)?}}dotup.h
define i32 @dot_u16(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i16, ptr %a, i32 %i
  %bp = getelementptr i16, ptr %b, i32 %i
  %av = load i16, ptr %ap, align 2
  %bv = load i16, ptr %bp, align 2
  %ae = zext i16 %av to i32
  %be = zext i16 %bv to i32
  %product = mul i32 %ae, %be
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; Unsupported i32 ADD recurrences must stay scalar under this opt-in policy.
; IR-LABEL: define i32 @plain_sum(
; IR-NOT: llvm.vector.reduce
; IR: ret i32
; ASM-LABEL: plain_sum:
; ASM-NOT: dot
; ASM: ret
define i32 @plain_sum(ptr readonly align 4 %a) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i32, ptr %a, i32 %i
  %av = load i32, ptr %ap, align 4
  %sum = add i32 %acc, %av
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @mixed_sign(
; IR-NOT: llvm.vector.reduce
; IR: ret i32
; ASM-LABEL: mixed_sign:
; ASM-NOT: dot
; ASM: ret
define i32 @mixed_sign(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i8, ptr %a, i32 %i
  %bp = getelementptr i8, ptr %b, i32 %i
  %av = load i8, ptr %ap, align 1
  %bv = load i8, ptr %bp, align 1
  %ae = sext i8 %av to i32
  %be = zext i8 %bv to i32
  %product = mul i32 %ae, %be
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @narrow_wrap(
; IR-NOT: llvm.vector.reduce
; IR: ret i32
; ASM-LABEL: narrow_wrap:
; ASM-NOT: dot
; ASM: ret
define i32 @narrow_wrap(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i8, ptr %a, i32 %i
  %bp = getelementptr i8, ptr %b, i32 %i
  %av = load i8, ptr %ap, align 1
  %bv = load i8, ptr %bp, align 1
  %ae = sext i8 %av to i32
  %be = sext i8 %bv to i32
  %narrow = mul i8 %av, %bv
  %product = sext i8 %narrow to i32
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}

; IR-LABEL: define i32 @shared_product(
; IR-NOT: llvm.vector.reduce
; IR: ret i32
; ASM-LABEL: shared_product:
; ASM-NOT: dot
; ASM: ret
define i32 @shared_product(ptr noalias readonly align 4 %a, ptr noalias readonly align 4 %b, ptr %out) {
entry:
  br label %loop
loop:
  %i = phi i32 [0, %entry], [%next, %loop]
  %acc = phi i32 [0, %entry], [%sum, %loop]
  %ap = getelementptr i8, ptr %a, i32 %i
  %bp = getelementptr i8, ptr %b, i32 %i
  %av = load i8, ptr %ap, align 1
  %bv = load i8, ptr %bp, align 1
  %ae = sext i8 %av to i32
  %be = sext i8 %bv to i32
  %product = mul i32 %ae, %be
  %op = getelementptr i32, ptr %out, i32 %i
  store i32 %product, ptr %op, align 4
  %sum = add i32 %acc, %product
  %next = add nuw nsw i32 %i, 1
  %done = icmp eq i32 %next, 1024
  br i1 %done, label %exit, label %loop
exit:
  ret i32 %sum
}
