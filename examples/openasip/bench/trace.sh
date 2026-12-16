#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Aggregate the stream as it arrives. Retain the simulator diagnostics separately.
set -euo pipefail
export LC_ALL=C
for elf in "$@"; do
  name=${elf%.elf}
  echo "Tracing $name"
  timeout 180 "$ETISS_ROOT/bin/run_helper.sh" "$PWD/$elf" -i"$PWD/trace.ini" 2>&1 |
    awk -v file="$name.pc" '
      /^0x[0-9a-f]+: / { hits[$1 " " $2]++; n++; next }
      { print }
      END {
        if (!n) exit 1
        for (pc in hits) print pc, hits[pc] > file
        print "Dynamic instructions:", n
      }' > "$name.log" || { tail -20 "$name.log" >&2; exit 1; }
  grep -q '^DISS-CHECK-PASS' "$name.log"
  grep -q 'Finished cpu execution' "$name.log"
  if grep -Ei 'forbidden|illegal instruction|DISS-CHECK-FAIL|Error:|^0x' "$name.log"; then exit 1; fi
  tail -1 "$name.log"
done
