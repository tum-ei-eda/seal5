// RUN: clang --target=riscv32 -march=rv32im_xcorevsimd -O3 -mno-scalar-strict-align -Rpass=loop-vectorize -S -emit-llvm %s -o /dev/null 2>&1 | FileCheck %s --check-prefix=OFF --allow-empty
// RUN: clang --target=riscv32 -march=rv32im_xcorevsimd -O3 -mno-scalar-strict-align -mllvm -riscv-cv32e40p-speed-tuning -Rpass=loop-vectorize -S -emit-llvm %s -o /dev/null 2>&1 | FileCheck %s --check-prefix=ON
// RUN: clang --target=riscv32 -march=rv32im -O3 -mno-scalar-strict-align -mllvm -riscv-cv32e40p-speed-tuning -Rpass=loop-vectorize -S -emit-llvm %s -o /dev/null 2>&1 | FileCheck %s --check-prefix=OFF --allow-empty

// ON: remark: interleaved loop (interleaved count: 4)
// OFF-NOT: interleaved count: 4
void gather(unsigned n, signed char *restrict dst, const signed char *a,
            const signed char *b) {
  for (unsigned i = 0; i < n / 2; ++i)
    dst[i] = a[2 * i] + b[2 * i];
}
