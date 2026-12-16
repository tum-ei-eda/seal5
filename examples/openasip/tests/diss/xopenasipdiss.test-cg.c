// RUN: clang -target riscv32-unknown-elf -march=rv32im -O3 -fno-discard-value-names -S -emit-llvm %s -o - | FileCheck %s --check-prefix=IR
// RUN: clang -target riscv32-unknown-elf -march=rv32im_xopenasipdiss -O3 -mllvm -global-isel=1 -mllvm -global-isel-abort=1 -S %s -o - | FileCheck %s

static inline unsigned rotl32(unsigned x, unsigned n) {
  return (x << (n & 31)) | (x >> (-n & 31));
}

// Embench nettle-sha256 message schedule, with the four input words in registers.
unsigned expand(unsigned w16, unsigned w15, unsigned w7, unsigned w2) {
  // IR-LABEL: @expand(
  // IR-DAG: @llvm.fshl.i32(i32 %w2, i32 %w2, i32 15)
  // IR-DAG: @llvm.fshl.i32(i32 %w2, i32 %w2, i32 13)
  // IR-DAG: lshr i32 %w2, 10
  // IR-DAG: @llvm.fshl.i32(i32 %w15, i32 %w15, i32 25)
  // IR-DAG: @llvm.fshl.i32(i32 %w15, i32 %w15, i32 14)
  // IR-DAG: lshr i32 %w15, 3
  // CHECK-LABEL: expand:
  // CHECK-DAG: seal5.oa.sha256sig1{{b?}} {{[a-z0-9]+}}, a3
  // CHECK-DAG: seal5.oa.sha256sig0{{b?}} {{[a-z0-9]+}}, a1
  // CHECK: ret
  unsigned s1 = rotl32(w2, 15) ^ rotl32(w2, 13) ^ (w2 >> 10);
  unsigned s0 = rotl32(w15, 25) ^ rotl32(w15, 14) ^ (w15 >> 3);
  return w16 + s1 + w7 + s0;
}

// The round uses the same left-rotate idiom for the two capital sigmas.
unsigned round_sums(unsigned a, unsigned e) {
  // IR-LABEL: @round_sums(
  // IR-DAG: @llvm.fshl.i32(i32 %e, i32 %e, i32 26)
  // IR-DAG: @llvm.fshl.i32(i32 %e, i32 %e, i32 21)
  // IR-DAG: @llvm.fshl.i32(i32 %e, i32 %e, i32 7)
  // IR-DAG: @llvm.fshl.i32(i32 %a, i32 %a, i32 30)
  // IR-DAG: @llvm.fshl.i32(i32 %a, i32 %a, i32 19)
  // IR-DAG: @llvm.fshl.i32(i32 %a, i32 %a, i32 10)
  // CHECK-LABEL: round_sums:
  // CHECK-DAG: seal5.oa.sha256sum1{{b?}} {{[a-z0-9]+}}, a1
  // CHECK-DAG: seal5.oa.sha256sum0{{b?}} {{[a-z0-9]+}}, a0
  // CHECK: ret
  unsigned sum1 = rotl32(e, 26) ^ rotl32(e, 21) ^ rotl32(e, 7);
  unsigned sum0 = rotl32(a, 30) ^ rotl32(a, 19) ^ rotl32(a, 10);
  return sum1 + sum0;
}
