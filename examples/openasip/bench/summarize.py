# SPDX-License-Identifier: Apache-2.0
"""Check ETISS execution histograms against the linked images and compare pairs."""
import sys
from pathlib import Path
from collections import Counter
import csv, subprocess, re, os, hashlib

tools = Path(os.environ["INSTALL_DIR"]) / "bin"
workloads = {
    "aes3": "CHStone AES (stock)",
    "aes_word3": "CHStone AES (xtime)",
    "crc323": "Barr CRC-32",
    "sha2563": "Nettle SHA-256",
    "aes_crc": "MixColumns + CRC demo",
    "nettle-aes": "Embench nettle-aes",
    "crc_32": "Embench crc32",
}
if sys.argv[1:] == ["rotate"]:
    workloads = {"rotate": "Constant rotates"}
elif sys.argv[1:] == ["diagnose"]:
    workloads = {
        "aes_direct": "CHStone AES (explicit xtime)",
        "aes_shared": "CHStone AES (shared explicit xtime)",
        "aes_shared_c": "CHStone AES (shared C xtime)",
        "crc_long": "Barr CRC-32 (4096 bytes)",
    }
if not __debug__:
    raise RuntimeError("Run without -O so validation checks remain enabled")
results = {}


def write(name, rows):
    with open(name, "w") as f:
        out = csv.DictWriter(f, fieldnames=rows[0].keys())
        out.writeheader()
        out.writerows(rows)


runs = []
instructions = []
symbols = []
for workload, label in workloads.items():
    for gisel, selector in enumerate(("SelectionDAG", "GlobalISel")):
        if gisel and workload in {"aes_direct", "aes_shared"}:
            continue
        for arch in ("rv32im", "rv32im_xopenasipdiss"):
            name = f"{workload}-{arch}-{gisel}"
            elf = Path(name + ".elf")
            log = Path(name + ".log").read_text()
            assert log.count("DISS-CHECK-PASS") == 1 and "Finished cpu execution" in log, name
            assert not re.search("forbidden|illegal instruction|DISS-CHECK-FAIL|Error:", log, re.I), name
            nm = subprocess.check_output([tools / "llvm-nm", "-n", "-S", "--defined-only", elf], text=True)
            funcs = {}
            for a, size, fn in re.findall(r"^(\w+) (\w+) [tT] (\S+)", nm, re.M):
                for pc in range(int(a, 16), int(a, 16) + int(size, 16), 4):
                    funcs[pc] = fn
            asm = subprocess.check_output([tools / "llvm-objdump", "-d", "--mattr=+xopenasipdiss", elf], text=True)
            decoded = {int(a, 16): op for a, op in re.findall(r"^\s*([0-9a-f]+):\s+[0-9a-f]{8}\s+(\S+)", asm, re.M)}
            counts = Counter()
            opcodes = Counter()
            specials = Counter()
            pcs = set()
            for row in Path(name + ".pc").read_text().splitlines():
                addr, op, count = row.split()
                pc = int(addr[:-1], 16)
                n = int(count)
                assert pc in decoded and decoded[pc] != "<unknown>" and pc not in pcs, (name, addr, op)
                pcs.add(pc)
                symbol = funcs.get(pc, "_startup_and_semihost" if 0x1000 <= pc < 0x1050 else None)
                assert symbol, (name, addr)
                counts[symbol] += n
                opcodes[op] += n
                if decoded[pc].startswith("seal5.oa."):
                    assert decoded[pc] == "seal5.oa." + op and arch != "rv32im", (name, addr, op)
                    specials[op] += n
            total = sum(counts.values())
            assert total == int(re.search("Dynamic instructions: (\\d+)", log)[1]), name
            common = dict(workload=label, selector=selector, isa=arch)
            runs.append(
                dict(
                    **common,
                    executed=total,
                    openasip=sum(specials.values()),
                    passed=True,
                    elf=elf,
                    sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
                )
            )
            for op, n in sorted(opcodes.items()):
                instructions.append(dict(**common, mnemonic=op, executed=n, openasip=op in specials))
            for fn, n in sorted(counts.items()):
                symbols.append(dict(**common, function=fn, executed=n))
            scopes = {"whole ELF": total}
            if workload in ("crc323", "crc_long"):
                scopes.update({fn: counts[fn] for fn in ("crcInit", "crcSlow", "crcFast")})
            if workload == "aes_crc":
                scopes.update({fn: counts[fn] for fn in ("aes_mix_column", "crc32")})
            results.setdefault((label, selector), []).append((scopes, specials))
write("runs.csv", runs)
write("by_instruction.csv", instructions)
write("by_function.csv", symbols)
summary = []
for (label, selector), ((base, _), (ext, ops)) in results.items():
    for scope, b in base.items():
        e = ext[scope]
        assert e > 0 and b > 0
        pct = 100 * (b - e) / b
        summary.append(
            dict(
                workload=label,
                scope=scope,
                selector=selector,
                rv32im=b,
                rv32im_xopenasipdiss=e,
                saved=b - e,
                reduction_pct=round(pct, 4),
                custom_executed=sum(ops.values()) if scope == "whole ELF" else "",
            )
        )
        print(label, scope, selector, b, e, round(pct, 2), sum(ops.values()) if scope == "whole ELF" else "")
write("comparison.csv", summary)
