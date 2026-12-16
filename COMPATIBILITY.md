# Compatibility

## Supported LLVM Versions

| **Seal5**             | **LLVM 17**                           | **LLVM 18**                               | **LLVM 19**                           | **LLVM 20**        | **LLVM 21**        | **LLVM 22**        | **LLVM 23**                           | **Comment**                        |
|-----------------------|---------------------------------------|-------------------------------------------|---------------------------------------|--------------------|--------------------|--------------------|---------------------------------------|------------------------------------|
| `v0.1.0`              | :white_check_mark: (`llvmorg-17.0.6`) | :x:                                       | :x:                                   | :x:                | :x:                | :x:                | :x:                                   | Limited support!                   |
| `v0.1.1` ... `v0.1.4` | :question:                            | :white_check_mark: (`llvmorg-18.1.0-rc3`) | :x:                                   | :x:                | :x:                | :x:                | :x:                                   |                                    |
| `v0.2.0`              | :question:                            | :white_check_mark: (limited)              | :white_check_mark:                    | :x:                | :x:                | :x:                | :x:                                   |                                    |
| `v0.3.0` ... `v0.3.1` | :question:                            | :white_check_mark: (limited)              | :white_check_mark:                    | :white_check_mark: | :x:                | :x:                | :x:                                   | NEW: Intrinsics & Builtins         |
| `v0.3.2`              | :x:                                   | :x:                                       | :white_check_mark:                    | :white_check_mark: | :x:                | :x:                | :x:                                   | NEW: Fixes, drop LLVM18 & Py3.8 support    |
| `v0.3.3`              | :x:                                   | :x:                                       | :white_check_mark:                    | :white_check_mark: | :white_check_mark: | :x:                | :x:                                   | NEW: LLVM21 support                |
| (unreleased)          | :x:                                   | :x:                                       | :white_check_mark:                    | :white_check_mark: | :white_check_mark: | :white_check_mark: (`llvmorg-22.1.8`) | :white_check_mark: (`llvmorg-23.1.3`) | NEW: Memory/branch codegen, LLVM22/23, RV32 register pairs |

_(Last updated: 03.12.2026)_

## Python

The current development version requires Python 3.10 or newer. The minimal-build
CI matrix covers Python 3.10 through 3.15; LLVM demo builds run with Python 3.10.

## Supported Instructions

The LLVM version matrix above describes general Seal5 support. The full CORE-V
and RV32 register-pair integrations below use version-specific dependency branches
and patches supplied by their example configurations. Their validation applies to
LLVM `llvmorg-22.1.8` and `llvmorg-23.1.3`, not automatically to older releases.

### CORE-V extensions

The [full CORE-V example](examples/corev/README.md) supports XCoreVAlu,
XCoreVBitmanip, XCoreVMac, XCoreVSimd, XCoreVMem and XCoreVBranchImmediate
on LLVM 22 and LLVM 23. Hardware loops are not included. Assembly, intrinsics
and selectable patterns have different coverage:

| Instruction group | Current support and limitations |
| --- | --- |
| ALU and MAC | Assembly and intrinsics, with patterns for arithmetic, clipping, rounded/normalized operations and rotate-right. Upstream disables `CV_CLB`; its intrinsic mapping and assembly/intrinsic checks are disabled too. |
| Bit manipulation | Assembly and intrinsic coverage; pattern extraction remains partial, including a signed immediate EXTRACT legalization limitation. |
| Immediate branches | Both immediate-branch forms have codegen tests. |
| Ordinary register-offset memory | All eight load/store operations have codegen tests. |
| Post-increment memory | Assembly uses `value, (base), increment`. Address writeback needs multiple outputs, which the TableGen pattern path does not yet support. |
| Packed SIMD | Assembly and intrinsic coverage, with partial pattern extraction and selection. Packed byte/halfword add/sub and 40 comparison forms have codegen tests. Enabling `xcorevsimd` does not make every SIMD operation legal for autovectorization. |

Memory, immediate-branch, packed add/sub and packed-comparison codegen tests cover
SelectionDAG and GlobalISel, with GlobalISel fallback disabled. Successful pattern
extraction alone does not establish importer acceptance or instruction selection.

The [recorded LLVM 22/23 validation](examples/corev/results/llvm23-validation.md)
reports the same results for both versions:

| Validation category | LLVM 22 | LLVM 23 |
| --- | ---: | ---: |
| Checked-in assembly/intrinsic/builtin/codegen tests | 651 passed, 2 unsupported | 651 passed, 2 unsupported |
| Generated opcode-selection tests | 124 passed, 14 failed | 124 passed, 14 failed |
| Successfully extracted instruction descriptions | 183 | 183 |
| Skipped / failed extraction descriptions | 26 / 101 | 26 / 101 |

These are recorded integration results, not a fully passing pattern-selection
suite. Remaining failures include unsupported SIMD extraction and exact-opcode
expectations; they must not all be interpreted as semantic failures. See the
linked validation report for model/dependency revisions and reproduction details.

### RV32 even/odd register pairs

The [register-pair example](examples/regpairs/README.md) supports LLVM 22 and
LLVM 23, using the existing `GPRPair` register class without enabling P or RVV.
Both explicit `XP` views marked `[[is_regpair]]` and inferred adjacent `X`
register pairs are supported. Pair views and metadata currently require RV32.

| Instructions | Behavior |
| --- | --- |
| `pair.add64`, `pair.sub64` | 64-bit addition/subtraction with carry/borrow between words |
| `pair.add.2x32`, `pair.sub.2x32`, `pair.mul.2x32` | Two independent 32-bit lane operations |
| `pair.xor64`, `pair.and64` | 64-bit bitwise operations |
| `pair.slli64`, `pair.srli64`, `pair.srai64`, `pair.rori64` | Immediate shifts and rotate-right |

The example supplies assembly/disassembly, typed Clang builtins, LLVM intrinsics,
and SelectionDAG codegen tests, plus an independent Spike execution model.
GlobalISel pair code generation is not supported. Scalar `i64` remains illegal
on RV32; custom legalization handles supported pair operations, while scalar
`i64` multiplication still expands.

Pairs use even encoded register IDs; odd IDs are rejected. Pair zero reads as
64-bit zero and discards both output words, without accessing `x1`. The custom-0
encodings must not be combined with another ISA using overlapping encodings.

### Multiple outputs

General multi-output TableGen patterns remain unsupported, including
post-increment memory address writeback. A register-pair destination uses a
single LLVM pair operand and does not provide general multi-output support.
