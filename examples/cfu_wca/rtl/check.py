# SPDX-License-Identifier: Apache-2.0
"""Check the WCA command interface with Clang-built opcodes and a scalar reference."""

import argparse
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from generate import commands  # noqa: E402


def compile_commands(bin_dir, ops, selector, out):
    """Compile one leaf per command. Check the ABI before driving the RTL directly."""
    src = out / "commands.c"
    obj = out / f"{selector}.o"
    wrappers = []
    for op in ops:
        params = ", ".join(["unsigned a", "unsigned b"][: op.sources]) or "void"
        args = ", ".join(["a", "b"][: op.sources])
        wrappers.append(f"int {op.name}({params}) {{ return {op.builtin}({args}); }}")
    src.write_text("\n".join(wrappers) + "\n")
    subprocess.run(
        [
            bin_dir / "clang",
            "--target=riscv32-unknown-elf",
            "-march=rv32im_xcfuwca",
            "-mabi=ilp32",
            "-O3",
            "-mllvm",
            "-verify-machineinstrs",
            "-mllvm",
            f"-global-isel={int(selector == 'gisel')}",
            "-mllvm",
            "-global-isel-abort=1",
            "-c",
            src,
            "-o",
            obj,
        ],
        check=True,
    )
    dis = subprocess.check_output([bin_dir / "llvm-objdump", "-d", "--mattr=+xcfuwca", obj], text=True)
    (out / f"{selector}.dis").write_text(dis)
    words = {}
    for op in ops:
        match = re.search(rf"<{op.name}>:\s*[0-9a-f]+:\s+([0-9a-f]{{8}})\s+{re.escape(op.mnemonic)}\s", dis)
        # a0 is both the first input and the result, a1 is the second input.
        if not match or int(match[1], 16) != op.encode(10, 10, 11):
            raise ValueError(f"{selector}: unexpected register mapping or encoding for {op.name}")
        words[op.name] = int(match[1], 16)
    return words


def pack(values):
    return sum((x & 255) << (8 * i) for i, x in enumerate(values))


def vectors(banks, seed):
    """Generate command arguments and expected responses without using RTL internals."""
    rng = random.Random(seed)
    all_lanes = "0123" if banks == 4 else "0"
    groups = ["0", "1", "2", "3", "01", "23", "0123"] if banks == 4 else ["0"]
    for size in (2, 4, 16):
        book = [-128, 127, -1, 0] + [rng.randrange(-127, 127) for _ in range(12)]
        if size == 16:
            yield "set_codebook_16b_lo", pack(book[:4]), pack(book[4:8]), 0xAABB16A0
            yield "set_codebook_16b_hi", pack(book[8:12]), pack(book[12:]), 0xAABB16B1
        else:
            yield f"set_codebook_{size}b", pack(book[:size]), 0, 0xAABB2202 if size == 2 else 0xAABB4404
        weights = []
        loads = []
        bits = (size - 1).bit_length()
        count = 16 if size == 16 else 32
        for lane in range(banks):
            indices = list(range(size)) + [rng.randrange(size) for _ in range(count - size)]
            rng.shuffle(indices)
            packed = sum(k << (bits * i) for i, k in enumerate(indices))
            weights.append([book[k] for k in indices])
            loads.append((f"push_weights_lane{lane}", packed & 0xFFFFFFFF, packed >> 32, 0xDEAD0000))
            yield loads[-1]
            for i in range(32):
                yield f"debug_dump_lane{lane}", i, 0, weights[lane][i] if i < count else 0

        sums = [0] * banks
        offsets = [0] * banks
        yield "alu_rst_lane" + all_lanes, 0, 0, 0
        # Exercise wraparound, partially overlapping groups, signed extremes,
        # non-destructive reads, and both ways to reset the accumulator.
        for step, group in enumerate([all_lanes] * 5 + groups * 2):
            acts = [-128, 127, -1, 0] + [rng.randrange(-128, 128) for _ in range(4)]
            yield "alu_mac_lane" + group, pack(acts[:4]), pack(acts[4:]), 0xABCD0001
            for lane in map(int, group):
                start = offsets[lane]
                sums[lane] += sum(a * w for a, w in zip(acts, weights[lane][start : start + 8]))
                offsets[lane] = (start + 8) % count
            for lane in range(banks):
                yield f"mac_read_no_reset_lane{lane}", 0, 0, sums[lane]
            if step == 0:
                # Reload just one lane. Its weight position restarts but the
                # sum and the other lanes' positions must be preserved.
                yield loads[0]
                offsets[0] = 0
            if step >= 5 + len(groups):
                yield "alu_rst_lane" + group, 0, 0, 0
                for lane in map(int, group):
                    sums[lane] = offsets[lane] = 0
                for lane in range(banks):
                    yield f"mac_read_no_reset_lane{lane}", 0, 0, sums[lane]
            elif step == 4:
                for lane in range(banks):
                    yield f"mac_read_lane{lane}", 0, 0, sums[lane]
                    sums[lane] = offsets[lane] = 0
                    yield f"mac_read_no_reset_lane{lane}", 0, 0, 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm", type=Path, required=True, help="Compiler installation prefix")
    parser.add_argument("--rtl", type=Path, required=True, help="WCA Verilog source defining Cfu")
    parser.add_argument("--banks", type=int, choices=[1, 4], required=True)
    parser.add_argument("--out", type=Path, default=None, help="Parent for a fresh run directory")
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="wca-rtl-", dir=args.out)).resolve()
    print("RTL run directory", out, flush=True)
    tb = Path(__file__).with_name("commands_tb.sv")
    subprocess.run(["iverilog", "-g2012", "-s", "commands_tb", "-o", out / "sim", args.rtl, tb], check=True)
    ops = list(commands(args.banks == 4))
    cases = [v for seed in range(8) for v in vectors(args.banks, seed)]
    for selector in ("sdag", "gisel"):
        words = compile_commands(args.llvm / "bin", ops, selector, out)
        if set(words) != {v[0] for v in cases}:
            raise ValueError("RTL tests must exercise every compiler command")
        path = out / f"{selector}.txt"
        with path.open("w") as stream:
            for name, a, b, expected in cases:
                print(f"{words[name]:08x} {a:08x} {b:08x} {expected & 0xFFFFFFFF:08x}", file=stream)
        print(f"{selector}: {len(ops)} opcodes, {len(cases)} commands", flush=True)
        subprocess.run(["vvp", out / "sim", f"+vectors={path}", f"+count={len(cases)}"], check=True, timeout=60)


if __name__ == "__main__":
    main()
