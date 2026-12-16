# CFU WCA

The RV32 `xcfuwca` extension exposes a weight-clustering accelerator through
Clang builtins. The single-bank model has 10 instructions. The four-bank
model adds individual lanes and commands for lane groups 01, 23 and 0123,
for a total of 34 instructions. Both use a shared `WCAState` register so
commands remain ordered even when their return values are discarded.

## Build and test

Run from the Seal5 repository root with its Python environment activated.
The demo defaults to LLVM 22.1.8. Each variant needs a separate destination
because they share the extension name.

```bash
git submodule update --init examples/common/cdsl/rv_base
for multi in 0 1; do
  out="$PWD/build/wca-$multi"
  mkdir -p "$out"
  MULTI="$multi" DEST="$out/llvm" INSTALL_DIR="$out/install" REPORT_DIR="$out/report" \
    BUILD_CONFIG=release_assertions PREPATCHED=0 TEST=1 IGNORE_ERROR=0 \
    TEST_THREADS=4 INSTALL=1 REPORT=1 DEPLOY=0 EXPORT=0 \
    python examples/cfu_wca_demo.py
done
```

[The test generator](tests/generate.py) uses a command table independent of
the CoreDSL input. The demo passes the selected cases to Seal5, which copies
them into `$out/llvm/.seal5/tests`. The two variants share the same checks.

- Check assembly bytes and disassembly, with and without the feature.
  Verify operand counts and reject nonzero bits in unused register fields.
- Check C builtins, inline assembly and IR intrinsics. Repeated commands
  with discarded results must survive optimization.
- Run SelectionDAG and GlobalISel separately with machine verification.
  Check the selected opcode, operand order and implicit use and definition
  of `WCAState`. Disable fallback for GlobalISel.
- Exercise the MIR legalizer on RV32 with and without the feature and
  reject the RV32-only intrinsics on RV64.
- Check the command sequence at `-O3` through both selectors.

Each instruction has eight tests across seven Seal5 coverage categories.
With the two generated extension tests and one ordering test, expect 83
tests for one bank and 275 for four. Compare `report/test_results.csv`
with `report/test_coverage_compact.csv`. The latter measures which test
categories ran. It does not measure source or RTL line coverage.

## Check the RTL

Use Icarus Verilog with a WCA source defining the `Cfu` module, supporting
2-, 4- and 16-entry codebooks and the indicated bank count. The Verilog
implementation is an external input. For example, set `WCA_RTL` to the
directory containing the generated WCA configurations.

```bash
for banks in 1 4; do
  multi=$((banks == 4))
  for mul in dsp lut; do
    for cycles in 1 2 4 8; do
      python examples/cfu_wca/rtl/check.py --banks "$banks" \
        --llvm "$PWD/build/wca-$multi/install" --out "$PWD/build/wca-$multi" \
        --rtl "$WCA_RTL/cfu_wca_2416_${banks}w_${mul}_${cycles}c.v"
    done
  done
done
```

[The checker](rtl/check.py) compiles one builtin wrapper per instruction
with each selector and checks its encoding and argument registers. The
[testbench](rtl/commands_tb.sv) drives the function bits from those machine
words and inputs from eight deterministic seeds into the actual CFU.
A scalar reference checks every response, including signed dot products,
weight reloads and wraparound, lane isolation, read/reset behavior and
response backpressure. Each run saves its disassembly, vectors and simulator
in a new directory. This exercises the accelerator interface directly.
CPU execution, memory ordering outside the CFU and end-to-end application
performance remain separate concerns.
