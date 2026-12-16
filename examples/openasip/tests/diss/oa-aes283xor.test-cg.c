// RUN: clang -target riscv32-unknown-elf -march=rv32im_xopenasipdiss -O3 -mllvm -global-isel=0 -S %s -o - | FileCheck %s
// RUN: clang -target riscv32-unknown-elf -march=rv32im_xopenasipdiss -O3 -mllvm -global-isel=1 -mllvm -global-isel-abort=1 -S %s -o - | FileCheck %s
// RUN: clang -target riscv32-unknown-elf -march=rv32im -O3 -S %s -o - | FileCheck %s --check-prefix=BASE --implicit-check-not=seal5.oa.

// OpenASIP 2.0, Fig. 6. The comparison tests all bits above bit 6.
unsigned aes283xor(unsigned x) {
  // BASE-LABEL: aes283xor:
  // CHECK-LABEL: aes283xor:
  // CHECK: seal5.oa.aes283xor a0, a0
  // CHECK-NEXT: ret
  unsigned doubled = x << 1;
  if ((x >> 7) == 1)
    doubled ^= 0x11b;
  return doubled;
}

// Testing only bit 7 also reduces values such as 0x180. The word operation cannot.
unsigned reduce_if_bit7(unsigned x) {
  // CHECK-LABEL: reduce_if_bit7:
  // CHECK-NOT: seal5.oa.aes283xor
  // CHECK: ret
  return (x << 1) ^ ((x & 0x80) ? 0x11b : 0);
}
