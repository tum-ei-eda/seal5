# CV32E40P cycle measurements

[cv32e40p.patch](cv32e40p.patch) adds the 14 encodings from
[OpenASIP_diss.core_desc](../cdsl/OpenASIP_diss.core_desc) to
[CV32E40P at b353438](https://github.com/openhwfoundation/cv32e40p/tree/b353438ff469c030c89f6804f3b24a2852880e8b).
The patch is specific to the configuration with `COREV_PULP=0`. The PULP
instructions occupy the same opcode space. SHA256SUM0B uses custom-0, the
other 13 encodings use custom-1. The four equivalent SHA pairs share logic.
The decoder sends the operations through the ordinary single-cycle ALU path.

## Run

From the Seal5 repository root, use a checkout containing the pinned revision,
a DISS LLVM installation, Python 3, Git, patch, GNU Make, a C++ compiler and
Verilator (tested with 5.020). The script exports files from the pinned commit
into a new directory and leaves the checkout unchanged.

```bash
bundle="$PWD/build/openasip-diss"
export OA_LLVM="$bundle/rotates/install"
rtl=examples/openasip/rtl
out=$(mktemp -d "$bundle/cv32e40p.XXXXXXXX")
bash "$rtl/build.sh" "$bundle/rtl/upstream" "$out/core"
for suite in etiss diagnostics; do
  python3 "$rtl/measure.py" "$out/core/obj_dir/Vrunner" "$OA_LLVM/bin" \
    "$bundle/results/$suite" "$out/$suite.csv"
done
```

The local bundle also has a built `$bundle/rtl/Vrunner`. Use that in place
of `$out/core/obj_dir/Vrunner` to skip rebuilding. A fresh
[`bench/run.sh`](../bench/run.sh) run in `bench`, `diagnose` or `rotate` mode
produces another valid input directory. Supply a new CSV path for each run.

[check.py](check.py) emits 74 deterministic cases per opcode, including all
32 rotate counts and counts with the upper bits set. The build runs these
1,036 checks and verifies the dynamic custom instruction count.

## Measurement boundary

* [runner.sv](runner.sv) instantiates the core without PULP, cluster or FPU.
  [sim.cpp](sim.cpp) supplies 1 MiB of memory with separate instruction
  and data ports, immediate grants and one-cycle responses.
* Both binaries run on the same patched RTL. Timing starts at the first
  accepted instruction of `main` and ends at the first instruction back in
  [start.S](../bench/start.S). This includes callees and correctness checks.
  The program must subsequently report success via semihosting.
* [measure.py](measure.py) checks ELF hashes and compares the total and
  custom instruction counts with the ETISS PC histogram over that interval.
  Whole-ELF ETISS totals also include startup and exit.
* Cycle reduction is `1 - extended / baseline`. Throughput at equal clock
  frequency scales by `baseline / extended`. The ALU and decoder changes
  can affect the critical path. Actual runtime requires timing both designs
  under the same synthesis constraints. The
  [OpenASIP paper](https://zenodo.org/records/6670559/files/OpenASIP_RISC_V_ASAP_2022_.pdf#page=5)
  used a different pipeline and accounted for clock frequency.

## Results with the original 14-instruction compiler

All 40 ELFs passed. Each entry gives the baseline cycles, extended cycles
and percentage saved for the corresponding selector.

| Workload | SelectionDAG | GlobalISel |
| --- | ---: | ---: |
| CHStone AES, stock | 27,807 → 27,807 (0%) | 27,978 → 27,978 (0%) |
| CHStone AES, C `xtime` | 27,114 → 21,543 (20.5%) | 27,922 → 21,024 (24.7%) |
| CHStone AES, shared explicit `xtime` | 26,214 → 19,329 (26.3%) | unavailable |
| Barr CRC-32, 9 bytes | 10,811 → 10,525 (2.6%) | 10,025 → 9,621 (4.0%) |
| Barr CRC-32, 4 KiB | 333,677 → 231,216 (30.7%) | 371,592 → 215,882 (41.9%) |
| Nettle SHA-256 | 4,939,642 → 2,341,392 (52.6%) | 5,233,652 → 2,586,002 (50.6%) |

The short CRC run spends most of its time building the table. Stock AES
does not match the word-level `xtime` pattern. See the [benchmark notes](../README.md)
for workload adaptations and ETISS results.

## Effect of legalizing both rotate directions

The original compiler and the new one produced identical cycle counts for
the workloads in the table. The new rules changed one of the 40 existing
workload binaries per selector, both for Embench `nettle-aes`. The separate
constant rotate loop shows the benefit when rotates dominate. Each entry
compares the two compilers with XOpenASIPdiss enabled.

| Workload | SelectionDAG | GlobalISel |
| --- | ---: | ---: |
| Constant rotate loop | 13,325 → 9,231 (30.7%) | 13,327 → 9,233 (30.7%) |
| Embench nettle-aes | 3,695,737 → 3,672,883 (0.62%) | 3,992,449 → 3,966,631 (0.65%) |
