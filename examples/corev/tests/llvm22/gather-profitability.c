// RUN: clang --target=riscv32 -march=rv32im_xcorevsimd -O3 -mno-scalar-strict-align -mllvm -riscv-cv32e40p-speed-tuning -mllvm -byte-deinterleave-min-trip-count=64 -mllvm -riscv-corev-aligned-half-gather -S -emit-llvm %s -o - | FileCheck %s

// The scalar epilogue for a gapped load needs one more iteration. The trip
// count is n/2, so the first vector entry with a floor of 64 is n=130.
// CHECK-LABEL: @bytes(
// CHECK: icmp ult i32 {{.*}}, 130
// CHECK: load <8 x i8>
void bytes(unsigned n, signed char *restrict d, const signed char *a,
           const signed char *b) {
  for (unsigned i = 0; i < n/2; ++i)
    d[i] = a[2*i] + b[2*i];
}

// CHECK-LABEL: @halves(
// CHECK-NOT: load <4 x i16>
// CHECK: ret void
void halves(unsigned n, short *restrict d, const short *a, const short *b) {
  for (unsigned i = 0; i < n/2; ++i)
    d[i] = a[2*i] + b[2*i];
}

typedef short aligned_half __attribute__((aligned(4)));
// CHECK-LABEL: @aligned_halves(
// CHECK: load <4 x i16>, ptr {{.*}}, align 4
void aligned_halves(unsigned n, short *restrict d, const short *a, const short *b) {
  for (unsigned i = 0; i < n/2; ++i)
    d[i] = *(const aligned_half *)(a+2*i) + *(const aligned_half *)(b+2*i);
}
