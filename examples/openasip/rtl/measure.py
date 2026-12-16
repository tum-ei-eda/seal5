# SPDX-License-Identifier: Apache-2.0
"""Run the ETISS benchmark ELFs on Verilated CV32E40P and check instruction counts."""
import argparse
import csv
import hashlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def measure(row, args, image):
    elf = args.inputs / row["elf"]
    if hashlib.sha256(elf.read_bytes()).hexdigest() != row["sha256"]:
        raise ValueError(f"{elf}: ELF hash mismatch")
    nm = subprocess.check_output([args.bin / "llvm-nm", elf], text=True)
    symbols = {name: int(pc, 16) for pc, _, name in (line.split() for line in nm.splitlines())}
    if symbols["_start"] != 0x1000 or symbols["semihost"] != 0x1040:
        raise ValueError(f"{elf}: unexpected startup code")
    subprocess.run([args.bin / "llvm-objcopy", "-O", "binary", elf, image], check=True)
    result = subprocess.check_output([args.runner, image, hex(symbols["main"])], text=True, timeout=120)
    cycles, issued, custom = map(int, result.split())
    # bench/start.S occupies 0x1000..0x104f. Both engines count only main and
    # its callees, including runtime functions and the correctness check.
    expected = sum(
        int(count)
        for pc, _, count in (line.split() for line in elf.with_suffix(".pc").read_text().splitlines())
        if int(pc.rstrip(":"), 16) >= 0x1050
    )
    if issued != expected or custom != int(row["openasip"]):
        raise ValueError(f"{elf}: RTL issued {issued}/{custom} vs ETISS {expected}/{row['openasip']}")
    return cycles, issued, custom


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runner", type=Path)
    parser.add_argument("bin", type=Path, help="LLVM bin directory")
    parser.add_argument("inputs", type=Path, help="ETISS directory with runs.csv, .elf and .pc files")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    pairs = {}
    with TemporaryDirectory() as tmp, (args.inputs / "runs.csv").open() as f:
        for row in csv.DictReader(f):
            key = row["workload"], row["selector"]
            measurements = pairs.setdefault(key, {})
            if row["passed"] != "True" or row["isa"] in measurements:
                raise ValueError(f"Bad reference row: {row}")
            measurements[row["isa"]] = measure(row, args, Path(tmp) / "image.bin")
            print(row["elf"], measurements[row["isa"]], flush=True)

    with args.output.open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["workload", "selector", "base_cycles", "diss_cycles", "cycle_reduction_pct",
                         "baseline_over_diss", "base_issued", "diss_issued", "diss_custom"])
        for (workload, selector), by_isa in pairs.items():
            base, n_base, _ = by_isa["rv32im"]
            diss, n_diss, custom = by_isa["rv32im_xopenasipdiss"]
            writer.writerow([workload, selector, base, diss, round(100 * (1 - diss / base), 3),
                             round(base / diss, 4), n_base, n_diss, custom])


if __name__ == "__main__":
    main()
