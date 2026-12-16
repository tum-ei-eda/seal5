# OpenASIP DISS

The [Seal5 demo](../openasip_diss_demo.py) uses the 14 instructions in
[`OpenASIP_diss.core_desc`](cdsl/OpenASIP_diss.core_desc). The AES and CRC
operations follow [OpenASIP 2.0, Figure 6](https://zenodo.org/records/6670559/files/OpenASIP_RISC_V_ASAP_2022_.pdf#page=5).
The paper used intrinsics. [`aes_crc.c`](aes_crc.c) uses ordinary C so that
the compiler has to recognize the operations.

| Instruction | Operation |
| --- | --- |
| `oa.aes283xor` | Double a word and XOR the result with `0x11b` if `(x >> 7) == 1`. For an AES byte this computes `xtime`. |
| `oa.reflect8` | Reverse the low eight bits and zero-extend the result. |
| `oa.reflect32` | Reverse all 32 bits. |

The two reflection instructions support input and output reflection. The CRC
polynomial update still runs in software. Rebuild the simulator with the same
CoreDSL before executing binaries that use either reflection instruction.

## Build the demo

From the Seal5 repository root with the Seal5 environment activated, initialize
the CoreDSL submodules and run the demo. It defaults to LLVM 22.1.8. Set
`LLVM_REF` to override the revision.

```bash
git submodule update --init --recursive examples/openasip/cdsl examples/common/cdsl/rv_base
mkdir -p build/openasip-diss-demo
export OA_LLVM="$PWD/build/openasip-diss-demo/install"
DEST="$PWD/build/openasip-diss-demo/llvm" INSTALL_DIR="$OA_LLVM" python examples/openasip_diss_demo.py
```

## Check the examples

Run these commands from the Seal5 repository root. The host test returns 0 on
success, 1 for an incorrect AES MixColumns result and 2 for an incorrect
CRC-32/ISO-HDLC check value for `123456789`.

```sh
out=$(mktemp -d)
cc -std=c11 -O3 examples/openasip/aes_crc.c -o "$out/aes_crc"
"$out/aes_crc"
```

Set `OA_LLVM` to the install prefix from the DISS demo. Inspect both selectors
with GlobalISel fallback disabled. Repeat with `-march=rv32im` for the baseline.

```sh
for gisel in 0 1; do
  "$OA_LLVM/bin/clang" --target=riscv32-unknown-elf -mabi=ilp32 \
    -march=rv32im_xopenasipdiss -O3 -ffreestanding \
    -mllvm -global-isel="$gisel" -mllvm -global-isel-abort=1 \
    -c examples/openasip/aes_crc.c -o "$out/kernel-$gisel.o"
  "$OA_LLVM/bin/llvm-objdump" -d --mattr=+xopenasipdiss "$out/kernel-$gisel.o" |
    grep 'seal5\.oa\.'
done
```

Clang 22 at `-O3` recognizes the fixed-width loops as `llvm.bitreverse.i8`
and `llvm.bitreverse.i32`. The [demo configuration](cfg/OpenASIP_diss.yml)
keeps 32-bit reversal legal for RV32 with the extension. The
`gisel_min_scalar` option widens narrow reversals so
that Seal5 can match a word reversal followed by a 24-bit right shift.
At `-O2` the 32-iteration loop may remain a loop.

## Rotate legalization

The shared rule in [OpenASIP_diss.yml](cfg/OpenASIP_diss.yml) makes `ROTL`
and `ROTR` legal only on RV32 with XOpenASIPdiss. GlobalISel checks both
the value and count types. SelectionDAG checks the value type. The two
variable-count instructions avoid negating the count in a separate
instruction. For a constant count, `rotr(x, n) = rotl(x, (-n) & 31)`.
The [generated combine](../../seal5/backends/riscv_legalizer/rotates.py)
uses this identity when `canonicalize_rotates` is enabled so that both right and left rotate
expressions match the generated SHA-256 patterns. A rotate by a multiple
of 32 is the identity. A funnel shift of two distinct words is not a rotate.

The [rotate microbenchmark](bench/rotate.c) makes two constant rotations
per iteration outside a SHA expression. It checks both final words after
1,024 iterations. Use the updated compiler for the current tests and this
measurement, or use the original compiler at `$PWD/build/openasip-diss/install`
to reproduce the earlier microbenchmark baseline.

```bash
export OA_LLVM="$PWD/build/openasip-diss/generic/install"
bash examples/openasip/bench/run.sh test
bash examples/openasip/bench/run.sh rotate
```

With LLVM 22.1.8 at `-O3`, both selectors went from zero to 2,048 custom
rotates in this loop. Whole-program ETISS counts fell from 11,297 to 7,203
for SelectionDAG and from 11,299 to 7,205 for GlobalISel. Embench
`nettle-aes` gained 13,260 custom rotates during key setup and inversion,
saving 0.63% and 0.66% of instructions respectively. Nettle SHA-256 kept
all 212,800 fused operations with both selectors.

The [CV32E40P experiment](rtl/README.md) runs the same ELFs on Verilated
RTL and checks issued instructions against the ETISS traces.

## Larger workloads

The [openasip-sw-tests sources](https://github.com/PhilippvK/openasip-sw-tests/tree/38c2e2dc10400ddd8df4befbf8faa16adc438cae)
include CHStone AES, Barr CRC and Nettle SHA-256. Keep a stock build for comparison.

* In a copy of `crc/crc.h`, replace `#define CRC_CCITT` with `#define CRC32`.
  Adding `-DCRC32` alone leaves the first branch active and disables both
  reflections. Compile `crc/crc.c` for RV32, where `unsigned long` is 32 bits.
  Check both `crcSlow` and `crcFast` against `0xcbf43926`. The upstream driver
  prints the values without checking them.
* Compile `aes/aes.c` alone. It includes the other AES sources. CHStone tests
  the doubled value with `(doubled >> 8) == 1`. For unrestricted words this
  discards the original top bit. For example, `0x80000080u` doubles to
  `0x100u` and triggers that reduction, while the instruction leaves
  `0x100u` unchanged. For a separate byte-domain experiment, use the
  `xtime` helper from `aes_crc.c` at the doubling and reduction sites.
  Report this source change when comparing results.
* Embench `nettle-aes` and `crc32` use tables that hide these operations.
  They are useful controls. Check the disassembly before interpreting timings.

### Observed selection

These are static instruction counts in RV32IM objects with `XOpenASIPdiss`,
Clang 22.1.8 and `-O3`. GlobalISel fallback was disabled. The corresponding
RV32IM baseline objects contained no OpenASIP instructions.

| Workload | SelectionDAG | GlobalISel |
| --- | --- | --- |
| CHStone AES as supplied | 0 | 0 |
| CHStone AES with 16 doubling and reduction sites rewritten using `xtime` | 26 `aes283xor` | 52 `aes283xor` |
| Barr CRC-32, slow and fast combined | 4 `reflect32` | 2 `reflect8`, 2 `reflect32` |
| Nettle SHA-256 | 80 SHA instructions | 80 SHA instructions |

Reversing a zero-extended byte as a word places the reversed byte in the
high eight bits. SelectionDAG can use this directly when the CRC step needs
the byte in that position. The standalone low-byte test still requires
`reflect8` with both selectors.

## Reproduce the ETISS measurements

Use [the benchmark driver](bench/run.sh) from the Seal5 repository root with the
saved local bundle in `build/openasip-diss`. The bundle is outside version
control. It contains the compiler, ETISS, workload snapshots, generated tests
and reference measurements. Each command creates a new run directory and
prints its location. The saved results remain unchanged.

```bash
bash examples/openasip/bench/run.sh test
bash examples/openasip/bench/run.sh replay
bash examples/openasip/bench/run.sh bench
bash examples/openasip/bench/run.sh diagnose
```

* `test` runs the 74 LLVM tests and checks the custom instructions on ETISS.
* `rotate` isolates constant rotate selection with a self-checking C loop.
* `replay` traces the saved 28 ELFs and compares all four CSVs with the originals.
* `bench` recompiles each benchmark using the saved sources and runs both
  selectors on RV32IM and RV32IM with the extension.
* `diagnose` tests explicit AES calls, a second AES rewrite using the identity
  `3*x = x ^ xtime(x)` for AES bytes, and both Barr CRC functions on a
  4 KiB input checked against Python's zlib. Explicit AES uses inline assembly
  with SelectionDAG. LLVM 22 GlobalISel rejects this assembly with fallback
  disabled, so only the plain C variants run with both selectors.

Without `OA_LLVM`, the driver prefers the previous `rotates/install` when present.
The original bundle's
frozen driver and tests remain available in `inputs/repo/examples/openasip`.
Set `OA_BUNDLE`, `OA_LLVM` or `OA_ETISS` to override the local bundle,
compiler prefix or simulator prefix. The bundle layout is documented in its
`README.md`. The driver uses Bash, Python 3, LLVM and ETISS with TCCJIT.
The bundled ETISS plugin registry contains installation paths and needs
updating if the bundle is relocated.

### Interpreting the results

`comparison.csv` gives the percentage of executed instructions saved from
each selector's own baseline. `runs.csv` records ELF hashes and totals.
`by_instruction.csv` and `by_function.csv` break down the execution counts.
ETISS's PrintInstruction plugin supplies one event per executed instruction.
The driver keeps a histogram per PC and checks it against the ELF. Whole
program counts include startup, input preparation, result checks and semihost
exit. Function counts cover only instructions in that symbol. Formatted
output is stubbed. GlobalISel fallback is disabled for workload compilation.

The [paper's Section V and Figure 7](https://zenodo.org/records/6670559/files/OpenASIP_RISC_V_ASAP_2022_.pdf#page=5)
report a 44% average reduction in runtime. The authors used explicit
intrinsics, RTL cycle counts and separate clock frequencies. The following
percentages measure executed instructions with Clang 22.1.8 at `-O3` on
the same ETISS CPU model for each pair.

| Workload | SelectionDAG | GlobalISel |
| --- | ---: | ---: |
| CHStone AES, stock | 0.0% | 0.0% |
| CHStone AES, C `xtime` | 23.9% | 20.9% |
| CHStone AES, explicit `xtime` | 28.8% | unavailable |
| Barr CRC-32, 9 bytes | 2.8% | 5.3% |
| Barr CRC-32, 4 KiB | 32.8% | 49.1% |
| Nettle SHA-256 | 53.6% | 52.3% |

The CRC driver calls `crcSlow`, `crcInit` and `crcFast` once each.
Table generation is unchanged. It accounts for 92.3% and 89.5% of the
nine-byte baseline counts. The 4 KiB run tests the effect of amortizing that
cost. The paper does not specify enough input and harness details to
identify its exact CRC measurement boundary.
