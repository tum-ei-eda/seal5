#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build in a fresh directory. The supplied CV32E40P checkout remains untouched.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(realpath "${1:?provide the cv32e40p Git checkout}")
out=$(realpath -m "${2:?provide a new build directory}")
revision=b353438ff469c030c89f6804f3b24a2852880e8b
mkdir "$out"
cd "$out"
git -C "$src" archive "$revision" rtl bhv sva cv32e40p_manifest.flist LICENSE | tar -xf -
patch -p1 --batch < "$here/cv32e40p.patch"
export DESIGN_RTL_DIR="$out/rtl"
# Verilator 5.020 reports BLKANDNBLK for disjoint counter fields in the
# upstream CSR file. The harness counts cycles externally.
verilator --cc --exe --build -j "${JOBS:-4}" --top-module runner \
  -Wno-fatal -Wno-BLKANDNBLK -f cv32e40p_manifest.flist "$here/runner.sv" "$here/sim.cpp"
bin="${OA_LLVM:-$here/../../../build/openasip-diss/install}/bin"
python3 "$here/check.py" > check.s
"$bin/clang" --target=riscv32-unknown-elf -mabi=ilp32 -march=rv32im_xopenasipdiss \
  -c check.s -o check.o
"$bin/clang" --target=riscv32-unknown-elf -mabi=ilp32 -march=rv32im \
  -c "$here/../bench/start.S" -o start.o
"$bin/ld.lld" -m elf32lriscv -T "$here/../bench/link.ld" start.o check.o -o check.elf
"$bin/llvm-objcopy" -O binary check.elf check.bin
main=$("$bin/llvm-nm" check.elf | awk '$3=="main"{print $1}')
obj_dir/Vrunner check.bin "$main" | tee check.log
test "$(awk '{print $3}' check.log)" = "$(grep -c 'seal5\.oa\.' check.s)"
echo "Verified all 14 custom instructions. Simulator is $out/obj_dir/Vrunner"
