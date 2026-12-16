#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
bundle=$(realpath "${OA_BUNDLE:-$repo/build/openasip-diss}")
default_install="$bundle/install"
if [[ -x "$bundle/rotates/install/bin/clang" ]]; then
  default_install="$bundle/rotates/install"
fi
INSTALL_DIR=$(realpath "${OA_LLVM:-$default_install}")
ETISS_ROOT=$(realpath "${OA_ETISS:-$bundle/etiss}")
export INSTALL_DIR ETISS_ROOT
for tool in "$INSTALL_DIR"/bin/{clang,ld.lld,llvm-objdump,llvm-nm} "$ETISS_ROOT/bin/run_helper.sh"; do
  if [[ ! -x "$tool" ]]; then echo "Missing executable $tool" >&2; exit 1; fi
done
export PATH="$INSTALL_DIR/bin:$bundle/tooling:$PATH"
mode=${1:-bench}
case "$mode" in
  test|bench|replay|diagnose|rotate) ;;
  *) echo "Usage: $0 [test|bench|replay|diagnose|rotate]" >&2; exit 2 ;;
esac
out=$(mktemp -d "$bundle/$mode.XXXXXXXX")
echo "Output directory $out"
cd "$out"
export TMPDIR="$out"
cp "$here/trace.ini" .
if [[ $mode == replay ]]; then
  cp "$bundle/results/etiss/"*.elf .
  bash "$here/trace.sh" *.elf
  python3 "$here/summarize.py" "$mode"
  for report in runs.csv comparison.csv by_instruction.csv by_function.csv; do
    cmp "$bundle/results/etiss/$report" "$report"
  done
  exit
fi

target=(--target=riscv32-unknown-elf -mabi=ilp32)
base=("${target[@]}" -march=rv32im)
ldflags=(-m elf32lriscv -T "$here/link.ld" start.o runtime.o)
clang "${base[@]}" -c "$here/start.S" -o start.o
clang "${base[@]}" -O2 -ffreestanding -c "$here/runtime.c" -o runtime.o

if [[ $mode == test ]]; then
  mkdir lit
  tests="$bundle/seal5"
  if [[ -d "$INSTALL_DIR/../seal5/generated-tests" ]]; then
    tests="$INSTALL_DIR/../seal5"
  fi
  cp "$tests/tests/lit.cfg.py" "$tests/generated-tests/generated/"* \
     "$here/../tests/diss/"*.{ll,s,c} lit/
  python3 "$bundle/tooling/lit/lit.py" -sv -j 4 lit
  clang "${target[@]}" -march=rv32im_xopenasipdiss -O1 -ffreestanding -Wall -Werror \
    -c "$here/opcodes.c" -o opcodes.o
  ld.lld "${ldflags[@]}" opcodes.o -o opcodes.elf
  bash "$here/trace.sh" opcodes.elf
  for op in aes283xor reflect8 reflect32; do
    grep " $op " opcodes.pc
  done
  exit
fi

build_workloads() {
  sw="$bundle/software"
  embench="$sw/embench"
  headers=(-isystem "$sw/sysroot/include" -DCPU_MHZ=1)

  build_case() {
    local name="$1-$arch-$gisel" src=$2
    shift 2
    clang "${target[@]}" -march="$arch" -O3 -mllvm -global-isel="$gisel" \
      -mllvm -global-isel-abort=1 "${headers[@]}" "${extra[@]}" -c "$src" -o "$name.o"
    ld.lld "${ldflags[@]}" "$name.o" "$@" -o "$name.elf"
  }

  if [[ $mode == rotate ]]; then
    headers=()
    extra=(-ffreestanding)
    for gisel in 0 1; do
      for arch in rv32im rv32im_xopenasipdiss; do
        build_case rotate "$here/rotate.c"
      done
    done
    return
  elif [[ $mode == diagnose ]]; then
    python3 "$here/variants.py" "$sw"
    clang "${base[@]}" -O3 -ffreestanding -I"$sw/crc32" -c long.c -o long.o
  else
    clang "${base[@]}" -O3 -ffreestanding -c "$here/sha-main.c" -o verify.o
    clang "${base[@]}" -O3 -ffreestanding -I"$sw/crc32" -c "$here/crc-main.c" -o crc-main.o
    clang "${base[@]}" "${headers[@]}" -I"$embench/support" -O3 -ffunction-sections \
      -fdata-sections -DNDEBUG -c "$embench/support/beebsc.c" -o beebsc.o
  fi
  for gisel in 0 1; do
    for arch in rv32im rv32im_xopenasipdiss; do
      extra=(-I"$sw/sw-tests/sha256")
      if [[ $mode == diagnose ]]; then
        build_case aes_shared_c aes_shared/aes.c
        # LLVM 22 GlobalISel rejects this inline assembly with fallback disabled.
        if [[ $gisel == 0 ]]; then
          if [[ $arch == rv32im_xopenasipdiss ]]; then extra+=(-DEXPLICIT_AES); fi
          build_case aes_direct aes_direct/aes.c
          build_case aes_shared aes_shared/aes.c
        fi
        build_case crc_long "$sw/crc32/crc.c" long.o
        continue
      fi
      build_case aes3 "$sw/sw-tests/aes/aes.c"
      build_case aes_word3 "$sw/aes_word/aes.c"
      build_case crc323 "$sw/crc32/crc.c" crc-main.o
      build_case sha2563 "$sw/sw-tests/sha256/nettle-sha256.c" verify.o
      extra=(-I"$embench/support" -DNDEBUG)
      build_case aes_crc "$here/../aes_crc.c"
      build_case nettle-aes "$embench/src/nettle-aes/nettle-aes.c" verify.o --gc-sections
      build_case crc_32 "$embench/src/crc32/crc_32.c" verify.o beebsc.o --gc-sections
    done
  done
}
build_workloads
bash "$here/trace.sh" *.elf
python3 "$here/summarize.py" "$mode"
