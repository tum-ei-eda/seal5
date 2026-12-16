// RUN: clang -target riscv32-unknown-elf -march=rv32im_xopenasipdiss -O3 -mllvm -global-isel=0 -S %s -o - | FileCheck %s
// RUN: clang -target riscv32-unknown-elf -march=rv32im_xopenasipdiss -O3 -mllvm -global-isel=1 -mllvm -global-isel-abort=1 -S %s -o - | FileCheck %s
// RUN: clang -target riscv32-unknown-elf -march=rv32im -O3 -S %s -o - | FileCheck %s --check-prefix=BASE --implicit-check-not=seal5.oa.

unsigned reflect32(unsigned x) {
  // BASE-LABEL: reflect32:
  // CHECK-LABEL: reflect32:
  // CHECK: seal5.oa.reflect32 a0, a0
  // CHECK-NEXT: ret
  unsigned result = 0;
  for (unsigned i = 0; i < 32; ++i) {
    result = (result << 1) | (x & 1);
    x >>= 1;
  }
  return result;
}
